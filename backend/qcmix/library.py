"""资源库业务层：入库 / 扫描 / 缩略图 / 拆条 / 重扫。

- 扫描入库采用"引用式"：文件保持原位，库只记录路径与元数据；
- 网页上传采用"复制式"：文件复制到 library/media 内；
- 成片可一键拆条：拆出的片段物理存放在 library/.segments/<成片id>/ 下，
  并在库里登记为"片段"实体（kind=clip，带时间码与父成片关联）。
- 手动裁剪保留独立卡片，存放物理源编号和范围，详情见 clips.py。
"""
from __future__ import annotations

import concurrent.futures

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unicodedata
from pathlib import Path

from . import db, media_paths, segmentation, utils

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
    "split_status", "created_at", "source_id", "source_duration", "source_name", "clip_in", "clip_out",
]


# ---------- 元数据与缩略图 ----------

def probe_media(path: Path) -> dict:
    info = utils.probe(path)
    streams = info.get("streams", [])
    # FFprobe 也会把音频封面、单张图片报告为 video。
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    fmt = info.get("format", {}).get("format_name", "")
    if v is None or fmt.endswith("_pipe") or fmt in {"image2", "image2pipe", "gif", "apng", "ico"}:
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
        "duration": round(float(info.get("format", {}).get("duration") or 0), 6),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "fps": fps,
        "has_audio": 1 if a else 0,
        "size_bytes": int(info.get("format", {}).get("size") or path.stat().st_size),
    }


def _thumb_path_for(path: Path, content: str = "") -> Path:
    # 不能让同名替换物在入库校验前覆盖原卡（含旧库）的缩略图。
    digest = hashlib.md5((str(path.resolve()) + content).encode()).hexdigest()[:16]
    return db.THUMB_DIR / f"{digest}.jpg"


def make_thumb(path: Path, duration: float | None = None, *, content: str = "",
               output: Path | None = None) -> Path:
    """从视频 1 秒处抽一帧做缩略图。

    duration 已知时直接传入，省掉一次 ffprobe 子进程（扫描时每个文件省 1/3 的进程启动）。
    """
    db.THUMB_DIR.mkdir(parents=True, exist_ok=True)
    out = output or _thumb_path_for(path, content)
    if content and out.is_file() and out.stat().st_size:
        return out
    if duration is None:
        duration = utils.duration(Path(path))
    t = min(1.0, max(0.0, duration / 2))
    cmd = [
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{t:.2f}", "-i", str(path),
        "-map", "0:V:0", "-frames:v", "1", "-vf", "scale=320:-2",
        "-q:v", "4", str(out),
    ]
    utils.run(cmd)
    return out


# ---------- 入库 ----------

def probe_only(abs_path: Path, want_thumb: bool = True) -> dict:
    """只做探测 + 缩略图，不碰数据库（扫描的并发阶段调用，可在多个线程里跑）。"""
    abs_path = Path(abs_path).resolve()
    identity = media_paths.snapshot(abs_path)
    meta = probe_media(abs_path)
    thumb = ""
    if want_thumb:
        try:
            image = make_thumb(abs_path, meta["duration"], content=identity["sha256"])
            thumb = str(image.relative_to(db.LIBRARY_ROOT))
        except Exception:
            thumb = ""
    return {**meta, "thumb": thumb, "identity": identity}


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
    *,
    require_new: bool = False,
) -> int:
    """把 probe_only 的结果写进库；同路径已存在则更新。返回 media id。"""
    abs_path = Path(abs_path).resolve()
    identity = meta.get("identity") or media_paths.snapshot(abs_path)
    if not media_paths.matches(abs_path, identity) or identity["size"] != meta["size_bytes"]:
        raise ValueError("探测期间文件发生变化，请稍后重试")
    existing = media_paths.existing_or_renamed(conn, abs_path, identity)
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
        if require_new:
            raise ValueError("目标已属于其他素材，请核对后重试")
        # 收录同一路径只刷新探测结果。名称、分组、人工分类与拆条关系均归用户所有。
        fields = (
            "duration=:duration, width=:width, height=:height, fps=:fps, "
            "has_audio=:has_audio, size_bytes=:size_bytes, ratio=:ratio, "
            "thumb=COALESCE(NULLIF(:thumb,''),thumb), status='ok'"
        )
        values["id"] = existing["id"]
        # 旧库物理时长仅精确到毫秒。再探测不得移动已保存引用的真实末尾。
        if conn.execute("SELECT 1 FROM clips WHERE source_id=?", (existing["id"],)).fetchone():
            values["duration"] = existing["duration"]
        conn.execute(f"UPDATE media SET {fields} WHERE id = :id", values)
        media_paths.remember(conn, existing["id"], {**json.loads(existing["snapshot"] or "{}"), **identity})
        return existing["id"]
    cur = conn.execute(
        "INSERT INTO media (folder_id, name, abs_path, kind, parent_id, tc_start, tc_end, "
        "duration, width, height, fps, has_audio, size_bytes, ratio, thumb, status) "
        "VALUES (:folder_id, :name, :abs_path, :kind, :parent_id, :tc_start, :tc_end, "
        ":duration, :width, :height, :fps, :has_audio, :size_bytes, :ratio, :thumb, :status)",
        values,
    )
    media_paths.remember(conn, cur.lastrowid, identity)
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


def publish_exclusive(temp: Path, dest: Path):
    """单步发布，系统必须在提交时检查重名。普通 POSIX rename 会覆盖同名文件。"""
    if sys.platform == "win32":
        temp.rename(dest)
    elif sys.platform == "darwin":
        # RENAME_EXCL。移动磁盘的文件系统未必支持硬链接。
        import ctypes
        rename = ctypes.CDLL(None, use_errno=True).renamex_np
        if rename(os.fsencode(temp), os.fsencode(dest), 0x00000004):
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
    else:
        os.link(temp, dest)


def unique_media_path(dir_path: Path, filename: str, conn=None) -> Path:
    """在 ``dir_path`` 下给上传文件分配一个不冲突的落盘路径（A1）。

    同名不复用、不覆盖：``名字.mp4`` → ``名字_2.mp4`` → ``名字_3.mp4`` …
    判断按**大小写不敏感**（macOS/Windows 默认文件系统不区分大小写；Linux 上也保持
    行为一致，避免同一素材换机器后互相覆盖）。失效记录和待核对位置也要保留。
    """
    dir_path = Path(dir_path)
    name = Path(filename or "").name.strip() or "视频.mp4"
    stem = Path(name).stem or "视频"
    suffix = Path(name).suffix or ".mp4"
    def key(value: str) -> str:
        return unicodedata.normalize("NFC", os.path.normcase(value).casefold())

    existing = {key(p.name) for p in dir_path.iterdir()} if dir_path.is_dir() else set()
    if conn is not None:
        # SQLite 的 NOCASE 仅折叠 ASCII。失效、待关联和成片路径即使文件不在盘上，
        # 也要把 É/é 及组合字符等价名一起保留。只遍历一次，避免每次加后缀重复查表。
        prefix = key(os.path.join(str(dir_path.resolve()), ""))
        for row in conn.execute("SELECT abs_path FROM media UNION ALL "
                                "SELECT target FROM media_pending_paths UNION ALL SELECT abs_path FROM results"):
            stored = key(row[0])
            if stored.startswith(prefix):
                existing.add(stored[len(prefix):])
    n = 1
    while True:
        candidate = dir_path / (f"{stem}{suffix}" if n == 1 else f"{stem}_{n}{suffix}")
        if key(candidate.name) not in existing:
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
    check_paths: bool = True,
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
    changes = media_paths.check(conn) if check_paths else {}
    last_id = conn.execute("SELECT COALESCE(MAX(id),0) FROM media").fetchone()[0]

    report = {"total": 0, "done": 0, "written": 0, "added": 0, "updated": 0,
              "skipped": 0, "errors": [], "current": "", "canceled": False,
              "merged": changes.get("merged", {})}

    def emit() -> None:
        if progress:
            progress(dict(report))

    files = []
    for p in dir_path.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in VIDEO_EXTS:
            continue
        if db.LIBRARY_ROOT in p.parents or p.is_symlink() or not p.resolve().is_relative_to(dir_path):
            continue
        files.append(p.resolve())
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
        if row and row["status"] != "ok":
            report["errors"].append({"name": p.name, "reason": "原文件待核对，已保留原卡"})
            report["done"] += 1
            emit()
            continue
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
                    mid = persist_media(conn, p, meta, folder_id=folder_id, kind=kind)
                    conn.commit()
                    if is_new and mid > last_id:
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


def _check_not_splitting(conn, row) -> None:
    if row["split_status"] == "processing" or (row["parent_id"] and conn.execute(
        "SELECT 1 FROM media WHERE id=? AND split_status='processing'", (row["parent_id"],)
    ).fetchone()):
        raise ValueError("素材或母片正在拆条，请稍后重试")


def change_kind(conn: sqlite3.Connection, ids: list[int], kind: str) -> dict:
    """仅变更人工分类。子片往返改类后仍受保护，不更换文件或候选 ID。"""
    if kind not in ("video", "clip"):
        raise ValueError("请选择改为成片或片段")
    if not ids or any(type(mid) is not int or not 0 < mid < 2**63 for mid in ids):
        raise ValueError("请选择有效素材")
    ids = list(dict.fromkeys(ids))
    changed = []
    with media_paths.writing(conn):
        for mid in ids:
            row = conn.execute("SELECT * FROM media_items WHERE id=?", (mid,)).fetchone()
            if not row:
                raise ValueError("部分素材已被移出，请刷新后重试")
            if row["kind"] == kind:
                continue
            _check_not_splitting(conn, row)
            table = "clips" if row["clip_in"] is not None else "media"
            conn.execute(f"UPDATE {table} SET kind=?,kind_manual=1 WHERE id=?", (kind, mid))
            changed.append(mid)
    return dict(kind=kind, changed=len(changed), skipped=len(ids)-len(changed))


def _disposable_children(conn, parent_id: int):
    """已改类、已整理或在用的子片继续独立存在，即使原成片已移出。"""
    children = conn.execute(
        "SELECT m.* FROM media m JOIN media p ON p.id=m.parent_id "
        "WHERE m.parent_id=? AND m.kind='clip' AND m.kind_manual=0 AND m.status='ok' "
        "AND substr(m.name,1,length(p.name)+2)=p.name||' #' "
        "AND substr(m.name,length(p.name)+3) NOT GLOB '*[^0-9]*' "
        "AND length(m.name)>=length(p.name)+5 "
        "AND COALESCE(m.rating,0)=0 AND COALESCE(m.note,'')='' AND m.folder_id IS NULL "
        "AND NOT EXISTS(SELECT 1 FROM clips WHERE source_id=m.id) "
        "AND NOT EXISTS(SELECT 1 FROM candidates c WHERE c.media_id=m.id) "
        "AND NOT EXISTS(SELECT 1 FROM media_tags t WHERE t.media_id=m.id) "
        "AND NOT EXISTS(SELECT 1 FROM media child WHERE child.parent_id=m.id)",
        (parent_id,)).fetchall()
    if not children:
        return []
    history = media_paths.history_ids(conn)
    if history is None:
        return []
    return [r for r in children if r["id"] not in history
            and Path(r["abs_path"]).is_relative_to(db.CLIP_DIR / str(parent_id))
            and media_paths.readable(conn, r["id"], Path(r["abs_path"]), r["status"])]


def begin_split(conn, media_id: int):
    with media_paths.writing(conn):
        row = conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
        if row is None:
            raise ValueError("素材不存在")
        _check_not_splitting(conn, row)
        if row["kind"] != "video" or row["parent_id"] is not None:
            raise ValueError("请选择原始成片，自动拆出的素材不能再次拆条")
        if not media_paths.readable(conn, media_id, Path(row["abs_path"]), row["status"]):
            raise ValueError("原片不可用，请先重新检查或关联文件夹")
        conn.execute("UPDATE media SET split_status='processing' WHERE id=?", (media_id,))


def split_to_clips(conn: sqlite3.Connection, media_id: int, *, claimed=False) -> None:
    """重拆复用同一时间段的完整子片，其余仅写到全新目录，最后一起切换记录。"""
    if not claimed:
        begin_split(conn, media_id)
        conn.commit()
    row = conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
    if not row or row["split_status"] != "processing":
        raise ValueError("拆条任务状态已改变")
    src = Path(row["abs_path"])
    out_dir = None
    try:
        if not media_paths.readable(conn, media_id, src, row["status"]):
            raise ValueError("原片已发生变化")
        scenes = segmentation.detect_scenes(src)
        if not scenes:
            raise ValueError("未检测到可用镜头，保留原片段")
        keep, ranges = set(), set()
        wanted = {(sc.start, sc.end) for sc in scenes}
        for child in conn.execute("SELECT * FROM media WHERE parent_id=?", (media_id,)):
            if media_paths.readable(conn, child["id"], Path(child["abs_path"]), child["status"]):
                key = (child["tc_start"], child["tc_end"])
                if key in wanted:
                    keep.add(child["id"])
                    ranges.add(key)
        todo = [sc for sc in scenes if (sc.start, sc.end) not in ranges]
        outputs = []
        if todo:
            parent = db.CLIP_DIR / str(media_id)
            parent.mkdir(parents=True, exist_ok=True)
            if parent.resolve() != db.LIBRARY_ROOT.resolve() / db.CLIP_DIR.name / str(media_id):
                raise ValueError("拆条目录异常")
            out_dir = Path(tempfile.mkdtemp(prefix="split-", dir=parent))
            clips = segmentation.split_clips(src, todo, out_dir, overwrite=False)
            for sc, path in zip(todo, clips, strict=True):
                outputs.append((sc, path, probe_only(path)))
        with media_paths.writing(conn):
            if not media_paths.readable(conn, media_id, src, row["status"]):
                raise ValueError("拆条过程中原片已变化，已保留旧片段")
            for child in _disposable_children(conn, media_id):
                if child["id"] not in keep:
                    conn.execute("DELETE FROM media WHERE id=?", (child["id"],))
            for sc, path, meta in outputs:
                persist_media(conn, path, meta, kind="clip", name=f"{row['name']} #{sc.index:03d}",
                              parent_id=media_id, tc_start=sc.start, tc_end=sc.end)
            conn.execute("UPDATE media SET split_status='done' WHERE id=?", (media_id,))
    except Exception:
        # 失败时仅撤回本次新建的输出，绝不递归清空母片目录。
        conn.rollback()
        conn.execute("UPDATE media SET split_status='error' WHERE id=?", (media_id,))
        conn.commit()
        if out_dir is not None:
            for sc in todo:
                try:
                    (out_dir / f"clip_{sc.index:04d}.mp4").unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                out_dir.rmdir()
            except OSError:
                pass
        raise


# ---------- 迁移 ----------

def migrate(*, prepare=False) -> None:
    """只迁移索引。保留旧版 clips 实体目录，避免数据库回滚后旧路径失效。"""
    old = db.LIBRARY_ROOT / "clips"
    new = db.CLIP_DIR
    with db.connect() as conn:
        # executescript 会先提交已有事务，故 BEGIN 放在脚本内。建表、旧库补列、
        # 旧源校验和版本最后一次性提交。包括首次启动，异常由连接上下文回滚。
        conn.executescript("BEGIN IMMEDIATE;\n" + db.SCHEMA)
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(media)").fetchall()]
        if "kind_manual" not in cols:
            conn.execute("ALTER TABLE media ADD COLUMN kind_manual INTEGER NOT NULL DEFAULT 0")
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
        if new.is_dir() and db.schema_version(conn) < 7:
            for m in conn.execute(
                "SELECT id, abs_path FROM media WHERE parent_id IS NOT NULL"
            ).fetchall():
                path = Path(m["abs_path"])
                if path.is_relative_to(old) and not path.exists():
                    rel = path.relative_to(old)
                    if not (new / rel).is_file() or ".." in rel.parts:
                        continue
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
        # v6 不回填历史任务，用户选中成片时才尝试恢复旧主轨。
        conn.execute(db.EDIT_TABLE)
        conn.execute(db.EDIT_DELETE)
        media_paths.seed_legacy(conn)
        if prepare and db.schema_version(conn) < db.SCHEMA_VERSION:
            conn.execute("SELECT * FROM media_items LIMIT 0")
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("升级校验失败，请从升级前备份恢复")
            conn.execute(f"PRAGMA user_version={db.SCHEMA_VERSION}")
        conn.commit()


# ---------- 重扫 ----------

def rescan(conn: sqlite3.Connection) -> dict:
    """先跟随改名并重新检查失效项，再从修正后的根收录。"""
    result = media_paths.check(conn)
    added = 0
    for r in conn.execute("SELECT dir FROM scan_roots").fetchall():
        try:
            added += scan_dir(conn, Path(r["dir"]), check_paths=False)["added"]
        except Exception as e:
            print(f"[rescan] {r['dir']}: {e}")
    conn.commit()
    return dict(result, added=added)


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
    origin: str = "",
    usage=None,
    added: str = "",
    counts: dict | None = None,
) -> tuple[list[dict], int]:
    where, params = [], []
    origins = {"manual": "m.clip_in IS NOT NULL",
               "split": "m.clip_in IS NULL AND m.parent_id IS NOT NULL",
               "file": "m.clip_in IS NULL AND m.parent_id IS NULL"}
    if origin in origins:
        where.append(origins[origin])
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
    if usage is not None:
        conn.create_function("slot_used", 1, usage.ids.__contains__)
        full, used = conn.execute(
            f"SELECT COUNT(*),COALESCE(SUM(slot_used(m.id)),0) FROM media_items m {w}", params
        ).fetchone()
        if counts is not None:
            counts.update(all=full, added=used, fresh=full-used)
        if added in ("added", "fresh"):
            w += (" AND " if w else "WHERE ") + ("NOT " if added == "fresh" else "") + "slot_used(m.id)"
        total = {"added": used, "fresh": full-used}.get(added, full)
    else:
        total = conn.execute(f"SELECT COUNT(*) FROM media_items m {w}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT {', '.join('m.' + f for f in MEDIA_FIELDS)} FROM media_items m {w} "
        f"ORDER BY {order}, m.id DESC LIMIT ? OFFSET ?",
        params + [limit, offset],
    ).fetchall()
    items = [dict(r) for r in rows]
    _attach_tags(conn, items)
    if usage is not None:
        usage.attach(conn, items)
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
        f"SELECT {', '.join(MEDIA_FIELDS)} FROM media_items WHERE id = ?", (media_id,)
    ).fetchone()
    if row is None:
        return None
    item = dict(row)
    _attach_tags(conn, [item])
    return item


def _remove_record(conn, media_id, remove_file, files):
    row = conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
    if row is None:
        if conn.execute("SELECT 1 FROM clips WHERE id=?", (media_id,)).fetchone():
            if remove_file:
                raise ValueError("引用片段只能移除记录，不能删除原文件")
            conn.execute("DELETE FROM media_tags WHERE media_id=?", (media_id,))
            conn.execute("DELETE FROM candidates WHERE media_id=?", (media_id,))
            conn.execute("DELETE FROM clips WHERE id=?", (media_id,))
        return
    count = conn.execute("SELECT COUNT(*) FROM clips WHERE source_id=?", (media_id,)).fetchone()[0]
    if count:
        raise ValueError(f"原片仍有 {count} 个引用片段，请先导出或整理这些片段")
    _check_not_splitting(conn, row)
    path = Path(row["abs_path"])
    if remove_file and path.exists():
        identity = media_paths.stored(conn, media_id)
        if (not identity or row["status"] != "ok" or not media_paths.matches(path, identity)
                or identity.get("sha256") and media_paths.fingerprint(path) != identity["sha256"]):
            raise ValueError("文件身份已变化，未删除。请先核对素材")
        files.append((path, identity))
    conn.execute("DELETE FROM media_tags WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM candidates WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM media WHERE id=?", (media_id,))


def removal_preview(conn, ids):
    """确认时再查一次。混选源和片段时不允许先删引用再绕过保护。"""
    from .selection import digest
    references, sources, dependents, bindings = 0, 0, 0, []
    identity = []
    selected = set(ids)
    children = {}
    for mid in dict.fromkeys(ids):
        row = conn.execute("SELECT id,source_id,clip_in,clip_out,name,abs_path,status FROM media_items WHERE id=?",
                           (mid,)).fetchone()
        if not row:
            raise ValueError("已有素材被移出，请刷新后再操作")
        identity.append((tuple(row), media_paths.stored(conn, row["source_id"])))
        if row["clip_in"] is not None:
            references += 1
        else:
            sources += 1
            dependents += conn.execute("SELECT count(*) FROM clips WHERE source_id=?", (mid,)).fetchone()[0]
            for child in _disposable_children(conn, mid):
                if child["id"] not in selected:
                    children[child["id"]] = (child["abs_path"], child["name"], media_paths.stored(conn, child["id"]))
        bindings.extend(dict(r) for r in conn.execute(
            "SELECT c.id,c.media_id,c.letter,s.name AS slot,f.name AS framework FROM candidates c "
            "JOIN slots s ON s.id=c.slot_id JOIN frameworks f ON f.id=s.framework_id "
            "WHERE c.media_id=? ORDER BY c.id", (mid,)))
    return dict(references=references, sources=sources, children=list(children), dependents=dependents,
                bindings=bindings, token=digest([identity, dependents, bindings, children]))


def remove_many(conn, ids, *, token=None, remove_file=False):
    files = []
    with media_paths.writing(conn):
        if remove_file and media_paths.busy(conn):
            raise ValueError("正在使用素材，请等待出片、拆条或导出完成后重试")
        data = removal_preview(conn, ids)
        if data["dependents"]:
            raise ValueError(f"原片仍有 {data['dependents']} 个引用片段，请先单独导出或整理片段")
        if token is not None and data["token"] != token:
            raise ValueError("素材或候选已变化，请重新确认移除范围")
        # 不能先移出引用，再把刚失去引用的子片判定为可清理。
        for mid in dict.fromkeys([*data["children"], *ids]):
            _remove_record(conn, mid, remove_file, files)
    for path, identity in files:
        if media_paths.matches(path, identity):
            try:
                path.unlink()
            except OSError:
                raise ValueError("素材已移出，原文件未能删除，请检查使用状态") from None


def delete_media(conn: sqlite3.Connection, media_id: int, remove_file: bool = False) -> None:
    """按来源处理子片，绝不按当前分类删除整个拆条目录。"""
    remove_many(conn, [media_id], remove_file=remove_file)
