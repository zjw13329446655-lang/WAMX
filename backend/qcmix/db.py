"""SQLite 数据层：素材 / 文件夹 / 标签 / 片段 / 扫描根目录。

数据库文件放在资源库根目录 library/library.db，纯本地。
"""
from __future__ import annotations

import os
import sqlite3
import shutil
import time
import uuid
from pathlib import Path
from contextlib import closing

from .utils import DATA_ROOT

LIBRARY_ROOT = Path(os.environ.get("QCMIX_LIBRARY_DIR", str(DATA_ROOT / "library")))
DB_PATH = LIBRARY_ROOT / "library.db"
THUMB_DIR = LIBRARY_ROOT / ".thumbs"
CLIP_DIR = LIBRARY_ROOT / ".segments"   # 方案B：拆条片段放隐藏系统目录
COVER_DIR = LIBRARY_ROOT / ".covers"    # C1-4：成片封面帧（按 result id 存 jpg）
ASSET_DIR = LIBRARY_ROOT / "assets"     # C2：包装图片资产（水印 / 片尾 CTA，用户可见目录）
MUSIC_DIR = LIBRARY_ROOT / "music"      # 音乐库：上传的 BGM 音频（用户可见目录，随库备份）
UPLOAD_DIR = LIBRARY_ROOT / "media"
BACKUP_DIR = LIBRARY_ROOT / "backups"
BACKUP_KEEP = 5
# PRAGMA user_version 迁移基线：
# v2 = 基础剪辑第二批（candidates.trim_* / results.cover / assets）
# v3 = 音乐库（music / music_tags 表 + library/music/）
#      v3 内还顺带补了任务级配置列：tasks.music（S5 BGM）、tasks.subtitle（S6/S7 字幕）
# v4 = 标签分域（tags.scope = media | music；音乐标签与素材标签互不相通）
# v5 = 任务状态如实（P0-A2）：tasks.planned（计划数，提交后不变）、skipped、failed
#      total 语义 = 计划数；实际产出看 results 行数 / 收尾计数
# v6 = 按 result_id 保存实际出片时的剪辑记录，按需读取
# v7 = 素材文件身份、重定位记录、归并存档及人工改类保护
# v8 = 独立引用片段与选材写入回执，物理源的路径唯一约束不变
SCHEMA_VERSION = 8

# 仅删除库内记录，不涉及已保存的工程包或外部客户端的草稿。
# 现有连接没有全局开启 foreign_keys，用触发器保证所有删除入口一致。
EDIT_TABLE = """
CREATE TABLE IF NOT EXISTS result_edits(
  result_id INTEGER PRIMARY KEY,
  payload TEXT NOT NULL
);
"""
EDIT_DELETE = """
CREATE TRIGGER IF NOT EXISTS results_delete_edit AFTER DELETE ON results
BEGIN
  DELETE FROM result_edits WHERE result_id = OLD.id;
END;
"""

MEDIA_IDENTITY = """
CREATE INDEX IF NOT EXISTS media_unresolved ON media(status)
  WHERE status IN ('missing','offline','review');
CREATE TABLE IF NOT EXISTS media_identity(
  media_id INTEGER PRIMARY KEY,
  file_key TEXT NOT NULL,
  snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS media_file_key ON media_identity(file_key);
CREATE TABLE IF NOT EXISTS media_pending_paths(
  media_id INTEGER PRIMARY KEY,
  target TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pending_path ON media_pending_paths(target);
CREATE TRIGGER IF NOT EXISTS media_delete_identity AFTER DELETE ON media
BEGIN
  DELETE FROM media_identity WHERE media_id = OLD.id;
  DELETE FROM media_pending_paths WHERE media_id = OLD.id;
END;
CREATE TABLE IF NOT EXISTS media_archive(
  media_id INTEGER PRIMARY KEY,
  original_id INTEGER NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
"""

# media 的 AUTOINCREMENT 序列是两类素材共用的 ID 分配器。
# 不用 m.*，旧库 ALTER 增加列的顺序与新建库不同。
CLIPS = """
CREATE TABLE IF NOT EXISTS clips(
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL REFERENCES media(id) ON DELETE RESTRICT,
  start_us INTEGER NOT NULL CHECK(start_us>=0),
  end_us INTEGER NOT NULL CHECK(end_us-start_us>=500000),
  folder_id INTEGER,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'clip',
  kind_manual INTEGER NOT NULL DEFAULT 0,
  rating INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime')),
  UNIQUE(source_id,start_us,end_us)
);
CREATE TRIGGER IF NOT EXISTS check_clip_source BEFORE INSERT ON clips
WHEN NOT EXISTS (SELECT 1 FROM media WHERE id=NEW.source_id)
     OR EXISTS (SELECT 1 FROM media WHERE id=NEW.id)
BEGIN
  SELECT RAISE(ABORT, '片段来源或素材编号无效');
END;
CREATE TABLE IF NOT EXISTS clip_numbers(
  source_id INTEGER PRIMARY KEY, last_number INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS clip_recent ON clips(created_at DESC,id DESC);
CREATE TRIGGER IF NOT EXISTS keep_clip_source BEFORE DELETE ON media
WHEN EXISTS (SELECT 1 FROM clips WHERE source_id=OLD.id)
BEGIN
  SELECT RAISE(ABORT, '原片仍有引用片段');
END;
CREATE TRIGGER IF NOT EXISTS prevent_clip_collision AFTER INSERT ON media
WHEN EXISTS (SELECT 1 FROM clips WHERE id=NEW.id)
BEGIN
  SELECT RAISE(ABORT, '素材编号冲突');
END;
CREATE INDEX IF NOT EXISTS candidate_slot ON candidates(slot_id, position, id);
CREATE INDEX IF NOT EXISTS candidate_media ON candidates(media_id);
CREATE TABLE IF NOT EXISTS selection_receipts(
  token TEXT PRIMARY KEY, digest TEXT NOT NULL, reply TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS media_items AS
 SELECT m.id,m.folder_id,m.name,m.abs_path,m.kind,m.kind_manual,m.parent_id,m.tc_start,m.tc_end,
        m.duration,m.width,m.height,m.fps,m.has_audio,m.size_bytes,m.ratio,m.rating,m.note,m.thumb,
        m.status,m.split_status,m.created_at,m.id AS source_id,m.duration AS source_duration,
        NULL AS clip_in,NULL AS clip_out,m.name AS source_name
 FROM media m
 UNION ALL
 SELECT c.id,c.folder_id,c.name,m.abs_path,c.kind,c.kind_manual,m.parent_id,m.tc_start,m.tc_end,
        (c.end_us-c.start_us)/1000000.0,m.width,m.height,m.fps,m.has_audio,m.size_bytes,m.ratio,
        c.rating,c.note,NULL,m.status,m.split_status,c.created_at,m.id,m.duration,
        c.start_us/1000000.0,c.end_us/1000000.0,m.name
 FROM clips c JOIN media m ON m.id=c.source_id;
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  parent_id INTEGER,
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS media(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  folder_id INTEGER,
  name TEXT NOT NULL,
  abs_path TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL DEFAULT 'video',
  kind_manual INTEGER NOT NULL DEFAULT 0,
  parent_id INTEGER,
  tc_start REAL,
  tc_end REAL,
  duration REAL,
  width INTEGER,
  height INTEGER,
  fps REAL,
  has_audio INTEGER,
  size_bytes INTEGER,
  ratio TEXT DEFAULT '',
  rating INTEGER DEFAULT 0,
  note TEXT DEFAULT '',
  thumb TEXT,
  status TEXT DEFAULT 'ok',
  split_status TEXT DEFAULT 'idle',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tags(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  color TEXT DEFAULT '#3b82f6',
  sort_order INTEGER NOT NULL DEFAULT 0,
  scope TEXT NOT NULL DEFAULT 'media',
  UNIQUE(scope, name)
);
CREATE TABLE IF NOT EXISTS media_tags(
  media_id INTEGER NOT NULL,
  tag_id INTEGER NOT NULL,
  PRIMARY KEY(media_id, tag_id)
);
CREATE TABLE IF NOT EXISTS scan_roots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dir TEXT NOT NULL UNIQUE,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS frameworks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS slots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  framework_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  position INTEGER NOT NULL,
  auto_rule TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS candidates(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slot_id INTEGER NOT NULL,
  media_id INTEGER NOT NULL,
  letter TEXT NOT NULL,
  position INTEGER NOT NULL,
  trim_in REAL,
  trim_out REAL,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  config TEXT NOT NULL,
  status TEXT DEFAULT 'pending',
  progress REAL DEFAULT 0,
  total INTEGER DEFAULT 0,
  planned INTEGER DEFAULT 0,
  skipped INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  done INTEGER DEFAULT 0,
  log TEXT DEFAULT '',
  output_dir TEXT,
  music TEXT,
  subtitle TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime')),
  finished_at TEXT
);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS results(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL,
  index_num INTEGER NOT NULL,
  name TEXT NOT NULL,
  abs_path TEXT NOT NULL,
  duration REAL,
  width INTEGER,
  height INTEGER,
  ratio TEXT,
  framework_id INTEGER,
  segments TEXT,
  cover TEXT DEFAULT '',
  status TEXT DEFAULT 'done',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  path TEXT NOT NULL,
  kind TEXT DEFAULT 'image',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS music(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  path TEXT NOT NULL UNIQUE,
  duration REAL,
  size_bytes INTEGER,
  sample_rate INTEGER,
  channels INTEGER,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS music_tags(
  music_id INTEGER NOT NULL,
  tag_id INTEGER NOT NULL,
  PRIMARY KEY(music_id, tag_id)
);
CREATE TABLE IF NOT EXISTS music_favorites(
  music_id INTEGER PRIMARY KEY
);
""" + EDIT_TABLE + EDIT_DELETE + MEDIA_IDENTITY + CLIPS


def connect() -> sqlite3.Connection:
    LIBRARY_ROOT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    # WAL：读不挡写、写不挡读；扫描期间仍可浏览/导入（unslop C）
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=30000")
    except sqlite3.Error:
        pass
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def schema_version(conn: sqlite3.Connection | None = None) -> int:
    """当前库的 schema 版本（PRAGMA user_version；旧库没有这个值，读出来是 0）。"""
    own = conn is None
    if own:
        conn = connect()
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)
    finally:
        if own:
            conn.close()


def set_schema_version(version: int = SCHEMA_VERSION) -> None:
    with connect() as conn:
        conn.execute(f"PRAGMA user_version = {int(version)}")
        conn.commit()


def check_space(folder: Path, required: int, label: str) -> int:
    try:
        free = shutil.disk_usage(folder).free
    except OSError as exc:
        raise OSError(f"无法读取{label}所在磁盘 {folder}，请检查连接和读写权限后重试") from exc
    if free < required or not os.access(folder, os.W_OK):
        raise OSError(f"{label}所在磁盘 {folder} 仅余 {free // 1048576} MB 或不可写，"
                      "请检查写入权限或释放空间后重试")
    return free


def backup_if_due(force: bool = False) -> Path | None:
    """日常热备份滚动保留 5 份。迁移前的快照单独保存，不参与日常轮换。"""
    if not DB_PATH.is_file():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    today = time.strftime("%Y%m%d")
    if not force and (any(BACKUP_DIR.glob(f"library-{today}-*.db")) or
                      any(BACKUP_DIR.glob(f"before-upgrade-{today}-*.db"))):
        return None
    size = DB_PATH.stat().st_size
    wal = DB_PATH.with_name(DB_PATH.name + "-wal")
    size += wal.stat().st_size if wal.exists() else 0
    if force:
        check_space(LIBRARY_ROOT, 2 * size + (16 << 20), "素材库升级")
    check_space(BACKUP_DIR, size + (8 << 20), "升级备份" if force else "日常备份")
    prefix = "before-upgrade" if force else "library"
    dest = BACKUP_DIR / f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex}.db"
    tmp = dest.with_suffix(".partial")
    try:
        with closing(sqlite3.connect(DB_PATH)) as src, closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("素材库备份校验失败，已保留原库")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    if not force:
        others = sorted((p for p in BACKUP_DIR.glob("library-*.db") if p != dest), reverse=True)
        for old in others[BACKUP_KEEP-1:]:
            try:
                old.unlink()
            except OSError:
                pass
    return dest


def backup_before_merge(conn: sqlite3.Connection) -> Path:
    """归并事务持有写锁。独立读连接备份已提交的原库，失败时禁止归并。"""
    source = conn.execute("PRAGMA database_list").fetchone()["file"]
    if not source:
        raise ValueError("无法备份当前素材库，已保留原记录")
    folder = Path(source).parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"before-merge-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex}.db"
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("素材库备份校验失败，已保留原记录")
    return dest


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None
