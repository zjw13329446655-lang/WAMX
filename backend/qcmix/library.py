"""资源库业务层：入库 / 扫描 / 缩略图 / 拆条 / 重扫。

- 扫描入库采用"引用式"：文件保持原位，库只记录路径与元数据；
- 网页上传采用"复制式"：文件复制到 library/media 内；
- 成片可一键拆条：拆出的片段物理存放在 library/clips/<成片id>/ 下，
  并在库里登记为"片段"实体（kind=clip，带时间码与父成片关联）。
"""
from __future__ import annotations

import concurrent.futures

import hashlib
import json
import sqlite3
from pathlib import Path

from . import db, segmentation, utils

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".flv", ".webm", ".ts"}


def ratio_str(w: int, h: int) -> str:
    if not w or not h:
        return ""
    from math import gcd

    d = gcd(w, h)
    return f"{w // d}:{h // d}"

MEDIA_FIELDS = [
    "id", "folder_id", "name", "abs_path", "kind", "parent_id",
    "tc_start", "tc_end", "duration", "width", "height", "fps",
    "has_audio", "size_bytes", "ratio", "rating", "note", "thumb", "status",
    "split_status", "created_at",
]


# ---------- 元数据与缩略图 ----------

def probe_media(path: Path) -> dict:
    info = utils.probe(path)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v is None:
        raise ValueError(f"没有视频流: {path}")
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps = 0.0
    try:
        parts = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1").split("/")
        if len(parts) == 2 and float(parts[1]) > 0:
            fps = round(float(parts[0]) / float(parts[1]), 3)
    except (ValueError, ZeroDivisionError):
        pass
    return {
        "duration": round(float(info.get("format", {}).get("duration") or 0), 3),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "fps": fps,
        "has_audio": 1 if a else 0,
        "size_bytes": int(info.get("format", {}).get("size") or path.stat().st_size),
    }


def _thumb_path_for(path: Path) -> Path:
    digest = hashlib.md5(str(path.resolve()).encode()).hexdigest()[:16]
    return db.THUMB_DIR / f"{digest}.jpg"


def make_thumb(path: Path, duration: float | None = None) -> Path:
    """从视频 1 秒处抽一帧做缩略图。

    duration 已知时直接传入，省掉一次 ffprobe 子进程（扫描时每个文件省 1/3 的进程启动）。
    """
    db.THUMB_DIR.mkdir(parents=True, exist_ok=True)
    out = _thumb_path_for(path)
    if duration is None:
        duration = utils.duration(Path(path))
    t = min(1.0, max(0.0, duration / 2))
    cmd = [
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{t:.2f}", "-i", str(path),
        "-frames:v", "1", "-vf", "scale=320:-2",
        "-q:v", "4", str(out),
    ]
    utils.run(cmd)
    return out


# ---------- 入库 ----------

def probe_only(abs_path: Path, want_thumb: bool = True) -> dict:
    """只做探测 + 缩略图，不碰数据库（扫描的并发阶段调用，可在多个线程里跑）。"""
    abs_path = Path(abs_path).resolve()
    meta = probe_media(abs_path)
    thumb = ""
    if want_thumb:
        try:
            thumb = str(make_thumb(abs_path, meta["duration"]).relative_to(db.LIBRARY_ROOT))
        except Exception:
            thumb = ""
    return {**meta, "thumb": thumb}


def persist_media(
    conn: sqlite3.Connection,
    abs_path: Path,
    meta: dict,
    folder_id: int | None = None,
    kind: str | None = None,
    parent_id: int | None = None,
    tc_start: float | None = None,
    tc_end: float | None = None,
    name: str | None = None,
) -> int:
    """把 probe_only 的结果写进库；同路径已存在则更新。返回 media id。"""
    abs_path = Path(abs_path).resolve()
    existing = conn.execute(
        "SELECT id FROM media WHERE abs_path = ?", (str(abs_path),)
    ).fetchone()
    values = {
        "folder_id": folder_id,
        "name": name or abs_path.stem,
        "abs_path": str(abs_path),
        "kind": kind or "video",
        "parent_id": parent_id,
        "tc_start": tc_start,
        "tc_end": tc_end,
        "duration": meta["duration"],
        "width": meta["width"],
        "height": meta["height"],
        "fps": meta["fps"],
        "has_audio": meta["has_audio"],
        "size_bytes": meta["size_bytes"],
        "ratio": ratio_str(meta["width"], meta["height"]),
        "thumb": meta.get("thumb", ""),
        "status": "ok",
    }
    if existing:
        fields = (
            "folder_id=:folder_id, name=:name, "
            "parent_id=:parent_id, tc_start=:tc_start, tc_end=:tc_end, "
            "duration=:duration, width=:width, height=:height, fps=:fps, "
            "has_audio=:has_audio, size_bytes=:size_bytes, ratio=:ratio, "
            "thumb=:thumb, status='ok'"
        )
        if kind is not None:
            fields = "kind=:kind, " + fields
        # 注意：sqlite3 的 execute 只接受 (sql, params) 两个位置参数；旧实现传了第三个参数，
        # 导致「同路径重新收录（扫描更新 / 回传素材库已存在）」直接 TypeError（B 批验收发现）。
        values["id"] = existing["id"]
        conn.execute(f"UPDATE media SET {fields} WHERE id = :id", values)
        return existing["id"]
    cur = conn.execute(
        "INSERT INTO media (folder_id, name, abs_path, kind, parent_id, tc_start, tc_end, "
        "duration, width, height, fps, has_audio, size_bytes, ratio, thumb, status) "
        "VALUES (:folder_id, :name, :abs_path, :kind, :parent_id, :tc_start, :tc_end, "
        ":duration, :width, :height, :fps, :has_audio, :size_bytes, :ratio, :thumb, :status)",
        values,
    )
    return cur.lastrowid


def import_file(
    conn: sqlite3.Connection,
    abs_path: Path,
    folder_id: int | None = None,
    kind: str | None = None,
    parent_id: int | None = None,
    tc_start: float | None = None,
    tc_end: float | None = None,
    name: str | None = None,
    make_thumb_img: bool = True,
) -> int:
    """登记一个媒体文件（探测 + 写库，单文件路径；上传接口用）。"""
    abs_path = Path(abs_path).resolve()
    if not abs_path.is_file():
        raise FileNotFoundError(f"文件不存在: {abs_path}")
    meta = probe_only(abs_path, want_thumb=make_thumb_img)
    return persist_media(
        conn, abs_path, meta,
        folder_id=folder_id, kind=kind, parent_id=parent_id,
        tc_start=tc_start, tc_end=tc_end, name=name,
    )


def unique_media_path(dir_path: Path, filename: str) -> Path:
    """在 ``dir_path`` 下给上传文件分配一个不冲突的落盘路径（A1）。

    同名不复用、不覆盖：``名字.mp4`` → ``名字_2.mp4`` → ``名字_3.mp4`` …
    判断按**大小写不敏感**（macOS/Windows 默认文件系统不区分大小写；Linux 上也保持
    行为一致，避免同一素材换机器后互相覆盖）。``conn`` 不参与判断：文件名唯一之后
    ``media.abs_path`` 自然唯一，同名再次导入会得到新行、新文件。
    """
    dir_path = Path(dir_path)
    name = Path(filename or "").name.strip() or "视频.mp4"
    stem = Path(name).stem or "视频"
    suffix = Path(name).suffix or ".mp4"
    existing: set[str] = set()
    if dir_path.is_dir():
        try:
            existing = {p.name.lower() for p in dir_path.iterdir()}
        except OSError:
            existing = set()
    n = 1
    while True:
        candidate = dir_path / (f"{stem}{suffix}" if n == 1 else f"{stem}_{n}{suffix}")
        if candidate.name.lower() not in existing:
            return candidate
        n += 1
        if n > 999:
            raise ValueError("同名文件过多，请先整理资源库 media 目录")


def _human_error(e: Exception) -> str:
    """把底层异常翻译成用户能看懂的一句话。"""
    msg = str(e).strip() or e.__class__.__name__
    low = msg.lower()
    if isinstance(e, FileNotFoundError):
        return "文件不存在或已被移动"
    if "no video stream" in low or "没有视频流" in msg:
        return "这个文件里没有视频流（可能是音频或图片）"
    if "invalid data" in low or "could not open" in low or "moov atom" in low:
        return "无法解析（文件损坏、下载不完整或编码不受支持）"
    if "database is locked" in low or "locked" in low:
        return "资源库正忙（另一项操作还没结束），稍后重试"
    if "permission" in low or "拒绝访问" in msg:
        return "没有读取权限"
    return msg[:180]


SCAN_WORKERS = 4


def scan_dir(
    conn: sqlite3.Connection,
    dir_path: Path,
    folder_id: int | None = None,
    kind: str | None = None,
    cancel_event=None,
    progress=None,
    workers: int = SCAN_WORKERS,
    skip_unchanged: bool = True,
) -> dict:
    """递归收录目录下的视频。

    三阶段：① 读库筛掉未变更文件（B）② 线程池并发探测（E）③ 主线程逐条写库并提交（C）。
    cancel_event 置位后在下一个检查点停止；已提交的结果保留。
    progress(report) 每次进度变化时回调。
    返回 {total, done, added, updated, skipped, errors, canceled}
    """
    dir_path = Path(dir_path).expanduser().resolve()
    if not dir_path.is_dir():
        raise NotADirectoryError(f"不是文件夹: {dir_path}")

    report = {"total": 0, "done": 0, "written": 0, "added": 0, "updated": 0,
              "skipped": 0, "errors": [], "current": "", "canceled": False}

    def emit() -> None:
        if progress:
            progress(dict(report))

    files = []
    for p in dir_path.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in VIDEO_EXTS:
            continue
        if db.LIBRARY_ROOT in p.parents:
            continue
        files.append(p)
    report["total"] = len(files)
    emit()

    todo: list[tuple[Path, bool, int | None]] = []
    for p in files:
        if cancel_event is not None and cancel_event.is_set():
            report["canceled"] = True
            break
        row = conn.execute(
            "SELECT id, size_bytes, status, thumb FROM media WHERE abs_path = ?",
            (str(p),),
        ).fetchone()
        try:
            size = p.stat().st_size
        except OSError:
            size = -1
        if (
            skip_unchanged
            and row is not None
            and row["status"] == "ok"
            and int(row["size_bytes"] or -1) == size
            and (row["thumb"] or "")
        ):
            report["skipped"] += 1
            report["done"] += 1
            emit()
            continue
        todo.append((p, row is None, row["id"] if row is not None else None))

    # 阶段 2+3：并发探测，谁先完成就先写库（一边扫一边入库，进度/取消都更即时）
    if todo and not report["canceled"]:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = {pool.submit(probe_only, p): (p, is_new) for p, is_new, _mid in todo}
            for fut in concurrent.futures.as_completed(futs):
                p, is_new = futs[fut]
                if cancel_event is not None and cancel_event.is_set():
                    for f in futs:
                        f.cancel()
                    report["canceled"] = True
                    break
                try:
                    meta = fut.result()
                except Exception as e:
                    report["errors"].append({"name": p.name, "reason": _human_error(e)})
                    report["done"] += 1
                    emit()
                    continue
                try:
                    persist_media(conn, p, meta, folder_id=folder_id, kind=kind)
                    conn.commit()
                    if is_new:
                        report["added"] += 1
                    else:
                        report["updated"] += 1
                    report["written"] += 1
                except Exception as e:
                    conn.rollback()
                    report["errors"].append({"name": p.name, "reason": _human_error(e)})
                report["done"] += 1
                report["current"] = p.name
                emit()

    report["current"] = ""
    emit()
    return report


def split_to_clips(conn: sqlite3.Connection, media_id: int) -> None:
    """把成片拆条，片段登记为 kind=clip 并带时间码。"""
    row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
    if row is None:
        raise ValueError(f"素材不存在: {media_id}")
    src = Path(row["abs_path"])
    if not src.is_file():
        conn.execute("UPDATE media SET status='missing', split_status='error' WHERE id = ?", (media_id,))
        return
    try:
        conn.execute("UPDATE media SET split_status='processing' WHERE id = ?", (media_id,))
        conn.commit()
        scenes = segmentation.detect_scenes(src)
        out_dir = db.CLIP_DIR / str(media_id)
        clips = segmentation.split_clips(src, scenes, out_dir)
        conn.execute("DELETE FROM media WHERE parent_id = ? AND kind = 'clip'", (media_id,))
        for sc, clip_path in zip(scenes, clips):
            conn.execute(
                "INSERT INTO media (name, abs_path, kind, parent_id, tc_start, tc_end, "
                "duration, width, height, fps, has_audio, size_bytes, ratio, thumb, status, split_status) "
                "VALUES (?, ?, 'clip', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'ok', 'idle')",
                (
                    f"{row['name']} #{sc.index:03d}",
                    str(clip_path.resolve()),
                    media_id,
                    sc.start,
                    sc.end,
                    round(sc.end - sc.start, 3),
                    row["width"],
                    row["height"],
                    row["fps"],
                    row["has_audio"],
                    int(clip_path.stat().st_size),
                    ratio_str(row["width"], row["height"]),
                ),
            )
        # 片段缩略图
        for c in conn.execute(
            "SELECT id, abs_path FROM media WHERE parent_id = ? AND kind = 'clip'", (media_id,)
        ).fetchall():
            try:
                thumb = make_thumb(Path(c["abs_path"])).relative_to(db.LIBRARY_ROOT)
                conn.execute("UPDATE media SET thumb = ? WHERE id = ?", (str(thumb), c["id"]))
            except Exception:
                pass
        conn.execute("UPDATE media SET split_status='done' WHERE id = ?", (media_id,))
        conn.commit()
    except Exception:
        conn.execute("UPDATE media SET split_status='error' WHERE id = ?", (media_id,))
        conn.commit()
        raise


# ---------- 迁移 ----------

def migrate() -> None:
    """旧版 library/clips 迁移到 .segments（方案B：隐藏目录），并修正数据库路径。"""
    old = db.LIBRARY_ROOT / "clips"
    new = db.CLIP_DIR
    if old.is_dir() and not new.exists():
        import shutil

        shutil.move(str(old), str(new))
    with db.connect() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(media)").fetchall()]
        if "ratio" not in cols:
            conn.execute("ALTER TABLE media ADD COLUMN ratio TEXT DEFAULT ''")
            for m in conn.execute("SELECT id, width, height FROM media").fetchall():
                conn.execute(
                    "UPDATE media SET ratio = ? WHERE id = ?",
                    (ratio_str(m["width"], m["height"]), m["id"]),
                )
        # v4.36：任务可指定输出目录（旧任务为空 → 用默认根目录）
        tcols = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "output_dir" not in tcols:
            conn.execute("ALTER TABLE tasks ADD COLUMN output_dir TEXT")
        # v4.35：文件夹 / 标签支持手动排序（sort_order；旧库按原字母序初始化）
        for table in ("folders", "tags"):
            tcols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            if "sort_order" not in tcols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
                rows = conn.execute(f"SELECT id FROM {table} ORDER BY name, id").fetchall()
                for i, r in enumerate(rows):
                    conn.execute(f"UPDATE {table} SET sort_order = ? WHERE id = ?", (i, r["id"]))
        if new.is_dir():
            old_s = str(old)
            for m in conn.execute(
                "SELECT id, abs_path FROM media WHERE kind = 'clip'"
            ).fetchall():
                s = str(m["abs_path"])
                if s.startswith(old_s):
                    rel = s[len(old_s):].lstrip("/\\")
                    conn.execute(
                        "UPDATE media SET abs_path = ? WHERE id = ?",
                        (str(new / rel), m["id"]),
                    )
        # ---- v2（基础剪辑第二批）：候选裁剪点 + 成片封面 + 包装资产表 ----
        # 幂等：旧库靠 ALTER 补列；新库 SCHEMA 已带这些列，这里不会命中。
        ccols = [r["name"] for r in conn.execute("PRAGMA table_info(candidates)").fetchall()]
        for col, ddl in (("trim_in", "REAL"), ("trim_out", "REAL")):
            if col not in ccols:
                conn.execute(f"ALTER TABLE candidates ADD COLUMN {col} {ddl}")
        rcols = [r["name"] for r in conn.execute("PRAGMA table_info(results)").fetchall()]
        if "cover" not in rcols:
            conn.execute("ALTER TABLE results ADD COLUMN cover TEXT DEFAULT ''")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS assets("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
            "path TEXT NOT NULL, kind TEXT DEFAULT 'image', "
            "created_at TEXT DEFAULT (datetime('now','localtime')))"
        )
        # ---- v3（音乐库）：music / music_tags 表 + library/music/ 用户可见目录 ----
        # 新库由 db.SCHEMA 直接建表，旧库靠这里幂等补建；两处 DDL 保持一致。
        conn.execute(
            "CREATE TABLE IF NOT EXISTS music("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
            "path TEXT NOT NULL UNIQUE, duration REAL, size_bytes INTEGER, "
            "sample_rate INTEGER, channels INTEGER, "
            "created_at TEXT DEFAULT (datetime('now','localtime')))"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS music_tags("
            "music_id INTEGER NOT NULL, tag_id INTEGER NOT NULL, "
            "PRIMARY KEY(music_id, tag_id))"
        )
        db.MUSIC_DIR.mkdir(parents=True, exist_ok=True)
        # ---- v3 内补列：任务级 BGM 配置（JSON；空串/NULL = 未启用）----
        # 音乐库迁移（SCHEMA_VERSION=3）先落地，BGM 应用在 v3 内补列，升级 user_version。
        tcols = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "music" not in tcols:
            conn.execute("ALTER TABLE tasks ADD COLUMN music TEXT")
        # ---- v3 内补列：任务级字幕配置（JSON；S6 原片遮挡 + S7 生成字幕）----
        # 真实库（v2）重启应用后走这里补列；新库 SCHEMA 已带列，ALTER 不会命中。
        tcols = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "subtitle" not in tcols:
            conn.execute("ALTER TABLE tasks ADD COLUMN subtitle TEXT")
        # ---- v4（标签分域）：素材标签 / 音乐标签分开 ----
        # 旧库 tags.name 全局唯一（音乐与素材共用同一批标签）；v4 改为 (scope, name) 唯一。
        # 迁移规则：只被音乐引用 → 原行改 scope='music'（保 id）；
        #           素材与音乐都引用 → 素材保留原行，另建 music 副本并把 music_tags 指过去；
        #           只被素材引用或没人用 → 保持 scope='media'。
        tcols = [r["name"] for r in conn.execute("PRAGMA table_info(tags)").fetchall()]
        if "scope" not in tcols:
            media_used = {r["tag_id"] for r in conn.execute("SELECT DISTINCT tag_id FROM media_tags")}
            music_used = {r["tag_id"] for r in conn.execute("SELECT DISTINCT tag_id FROM music_tags")}
            conn.execute(
                "CREATE TABLE tags_v4("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                "color TEXT DEFAULT '#3b82f6', sort_order INTEGER NOT NULL DEFAULT 0, "
                "scope TEXT NOT NULL DEFAULT 'media', UNIQUE(scope, name))"
            )
            for r in conn.execute("SELECT id, name, color, sort_order FROM tags ORDER BY id").fetchall():
                conn.execute(
                    "INSERT INTO tags_v4 (id, name, color, sort_order, scope) VALUES (?, ?, ?, ?, 'media')",
                    (r["id"], r["name"], r["color"], r["sort_order"]),
                )
            for tid in sorted(music_used - media_used):
                conn.execute("UPDATE tags_v4 SET scope='music' WHERE id = ?", (tid,))
            for tid in sorted(music_used & media_used):
                row = conn.execute(
                    "SELECT name, color, sort_order FROM tags_v4 WHERE id = ?", (tid,)
                ).fetchone()
                if row is None:
                    continue
                cur = conn.execute(
                    "INSERT INTO tags_v4 (name, color, sort_order, scope) VALUES (?, ?, ?, 'music')",
                    (row["name"], row["color"], row["sort_order"]),
                )
                conn.execute("UPDATE music_tags SET tag_id = ? WHERE tag_id = ?", (cur.lastrowid, tid))
            # 清掉指向不存在标签的脏关联（防御；正常库不会有）
            conn.execute("DELETE FROM music_tags WHERE tag_id NOT IN (SELECT id FROM tags_v4)")
            conn.execute("DELETE FROM media_tags WHERE tag_id NOT IN (SELECT id FROM tags_v4)")
            conn.execute("DROP TABLE tags")
            conn.execute("ALTER TABLE tags_v4 RENAME TO tags")
            # 每个域单独重排 sort_order，保持迁移前的相对顺序
            for scope in ("media", "music"):
                rows = conn.execute(
                    "SELECT id FROM tags WHERE scope = ? ORDER BY sort_order, name, id", (scope,)
                ).fetchall()
                for i, r in enumerate(rows):
                    conn.execute("UPDATE tags SET sort_order = ? WHERE id = ?", (i, r["id"]))
        # ---- v5（P0-A2）：任务计划数 + 跳过/失败计数 ----
        # planned = 提交时算出的计划产出（total 同义保持兼容）；旧任务只能拿 total 回填
        # （旧版收尾会把 total 改成实际产出，历史行无法还原原计划数，不谎称能还原）。
        tcols = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        for col, ddl in (
            ("planned", "INTEGER"),
            ("skipped", "INTEGER NOT NULL DEFAULT 0"),
            ("failed", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col not in tcols:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} {ddl}")
        if "planned" not in tcols:
            conn.execute("UPDATE tasks SET planned = total WHERE planned IS NULL")
        conn.commit()


# ---------- 重扫 ----------

def rescan(conn: sqlite3.Connection) -> dict:
    """1) 标记失效文件；2) 重新收录各扫描根目录下的新文件。"""
    missing = 0
    for m in conn.execute("SELECT id, abs_path FROM media WHERE status != 'missing'").fetchall():
        if not Path(m["abs_path"]).is_file():
            conn.execute("UPDATE media SET status='missing' WHERE id = ?", (m["id"],))
            missing += 1
    added = 0
    for r in conn.execute("SELECT dir FROM scan_roots").fetchall():
        try:
            added += scan_dir(conn, Path(r["dir"]))["added"]
        except Exception as e:
            print(f"[rescan] {r['dir']}: {e}")
    conn.commit()
    return {"missing": missing, "added": added}


# ---------- 查询 ----------

def list_media(
    conn: sqlite3.Connection,
    folder_id: int | None = None,
    kind: str | None = None,
    tag_id: int | None = None,
    q: str | None = None,
    status: str | None = None,
    ratio: str | None = None,
    unfiled: bool = False,
    offset: int = 0,
    limit: int = 60,
    favorites: bool = False,
    sort: str = "recent",
) -> tuple[list[dict], int]:
    where, params = [], []
    if folder_id is not None:
        where.append("m.folder_id = ?")
        params.append(folder_id)
    if unfiled:
        where.append("m.folder_id IS NULL")
    if kind:
        where.append("m.kind = ?")
        params.append(kind)
    if status:
        where.append("m.status = ?")
        params.append(status)
    if ratio:
        where.append("m.ratio = ?")
        params.append(ratio)
    if tag_id is not None:
        where.append("m.id IN (SELECT media_id FROM media_tags WHERE tag_id = ?)")
        params.append(tag_id)
    if favorites:
        where.append("m.rating = 5")
    if q:
        where.append(
            "(m.name LIKE ? OR m.id IN (SELECT mt.media_id FROM media_tags mt "
            "JOIN tags t ON t.id = mt.tag_id WHERE t.scope = 'media' AND t.name LIKE ?))"
        )
        params.extend([f"%{q}%"] * 2)
    # 排序先于分页，使用稳定的次序处理同名、同一秒导入等情况。
    order = {
        "name": "m.name COLLATE NOCASE ASC",
        "duration": "m.duration DESC",
        "size": "m.size_bytes DESC",
        "rating": "m.rating DESC",
    }.get(sort, "m.created_at DESC")
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS c FROM media m {w}", params).fetchone()["c"]
    rows = conn.execute(
        f"SELECT {', '.join('m.' + f for f in MEDIA_FIELDS)} FROM media m {w} "
        f"ORDER BY {order}, m.id DESC LIMIT ? OFFSET ?",
        params + [limit, offset],
    ).fetchall()
    items = [dict(r) for r in rows]
    _attach_tags(conn, items)
    return items, total


def _attach_tags(conn: sqlite3.Connection, items: list[dict]) -> None:
    if not items:
        return
    ids = [i["id"] for i in items]
    marks = ",".join("?" * len(ids))
    tag_rows = conn.execute(
        f"SELECT mt.media_id AS mid, t.id, t.name, t.color FROM media_tags mt "
        f"JOIN tags t ON t.id = mt.tag_id WHERE mt.media_id IN ({marks}) ORDER BY t.name",
        ids,
    ).fetchall()
    by_media: dict[int, list] = {}
    for r in tag_rows:
        by_media.setdefault(r["mid"], []).append({"id": r["id"], "name": r["name"], "color": r["color"]})
    for i in items:
        i["tags"] = by_media.get(i["id"], [])


def get_media(conn: sqlite3.Connection, media_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {', '.join(MEDIA_FIELDS)} FROM media WHERE id = ?", (media_id,)
    ).fetchone()
    if row is None:
        return None
    item = dict(row)
    _attach_tags(conn, [item])
    return item


def delete_media(conn: sqlite3.Connection, media_id: int, remove_file: bool = False) -> None:
    row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
    if row is None:
        return
    if row["kind"] == "video":
        for c in conn.execute(
            "SELECT id, abs_path FROM media WHERE parent_id = ? AND kind = 'clip'", (media_id,)
        ).fetchall():
            if remove_file:
                try:
                    Path(c["abs_path"]).unlink(missing_ok=True)
                except OSError:
                    pass
            conn.execute("DELETE FROM media WHERE id = ?", (c["id"],))
        if remove_file:
            try:
                Path(row["abs_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        clips_dir = db.CLIP_DIR / str(media_id)
        if clips_dir.is_dir():
            import shutil

            shutil.rmtree(clips_dir, ignore_errors=True)
    elif row["kind"] == "clip" and remove_file:
        try:
            Path(row["abs_path"]).unlink(missing_ok=True)
        except OSError:
            pass
    conn.execute("DELETE FROM media_tags WHERE media_id = ?", (media_id,))
    conn.execute("DELETE FROM media WHERE id = ?", (media_id,))
    conn.commit()
