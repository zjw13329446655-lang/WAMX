"""复制式投递。文件先在私有目录探测，每个视频及其归类分别原子提交。"""
from __future__ import annotations

import errno
import os
import re
import sqlite3
import tempfile
import threading
import uuid
from collections import OrderedDict
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from . import db, library, media_paths, utils


class BatchConflict(ValueError):
    pass


class Uncertain(Exception):
    """无法证明没有落库，不能提示重新上传。"""


# 只在本进程保存最近批次的查询回执，不以文件名、内容或路径去重。
_lock = threading.Lock()
_processing: set[str] = set()
_receipts: OrderedDict[str, dict] = OrderedDict()


def status(batch_id: str) -> dict:
    with _lock:
        if batch_id in _processing:
            return {"batchId": batch_id, "status": "processing"}
        return _receipts.get(batch_id, {"batchId": batch_id, "status": "unknown"})


def _target(conn, folder, tag_id):
    if folder is not None and tag_id is not None:
        raise ValueError("请只选择一个文件夹或素材标签")
    if folder is not None and not (0 < folder < 2**63 and conn.execute(
            "SELECT 1 FROM folders WHERE id=?", (folder,)).fetchone()):
        raise ValueError("文件夹已失效，请重新选择")
    if tag_id is not None and not (0 < tag_id < 2**63 and conn.execute(
            "SELECT 1 FROM tags WHERE id=? AND scope='media'", (tag_id,)).fetchone()):
        raise ValueError("素材标签已失效，请重新选择")


def _stage(file, directory):
    name = (file.filename or "").strip()
    if not name or "/" in name or "\\" in name or ":" in name or "\0" in name:
        raise ValueError("请投递视频文件，文件夹请使用原位扫描")
    if Path(name).suffix.lower() not in library.VIDEO_EXTS:
        if not (file.content_type or "").lower().startswith("video/"):
            raise ValueError("请选择视频文件，音乐请在音乐库导入")
        # 保留 video/* 的其他容器，不直接落盘为任意非视频后缀。
        if Path(name).suffix.lower() not in {".mpg", ".mpeg", ".mts", ".m2ts", ".wmv", ".3gp", ".ogv", ".vob"}:
            name += ".mp4"
    temp = directory / "source.part"
    with temp.open("xb") as out:
        while chunk := file.file.read(1024 * 1024):
            out.write(chunk)
    meta = library.probe_only(temp, want_thumb=False)
    if not meta["width"] or not meta["height"]:
        raise ValueError("没有可用的视频画面")
    thumb = directory / "cover.jpg"
    try:
        library.make_thumb(temp, meta["duration"], output=thumb)
        if not thumb.stat().st_size:
            raise ValueError("没有缩略图")
    except (OSError, RuntimeError, ValueError):
        # 无法保存封面或定位到中间帧时，验证首帧可解码。不能把只有容器头的坏文件当作成功。
        frame = utils.run_media_tool([utils.ffmpeg(), "-nostdin", "-v", "error", "-i", str(temp),
                                      "-map", "0:V:0", "-frames:v", "1", "-vf", "scale=2:2",
                                      "-f", "rawvideo", "-"])
        if frame.returncode or not frame.stdout:
            raise ValueError("无法解码视频画面，请检查文件是否完整") from None
        thumb = None
    return name, temp, thumb, meta


def _publish(src, dst, owned):
    before = src.lstat()
    library.publish_exclusive(src, dst)
    owned[dst] = before
    # Linux 的独占落盘通过硬链接完成。先解除临时链接，之后才记录最终 ctime。
    src.unlink(missing_ok=True)


class _Location(NamedTuple):
    root: Path
    database: Path
    device: int
    inode: int


def _location():
    # 整批固定到打开时的实体库。允许库根用相对路径或链接，拒绝中途改指向其他库。
    root = db.LIBRARY_ROOT.resolve(strict=True)
    path = db.DB_PATH.resolve(strict=True)
    info = path.stat()
    return _Location(root, path, info.st_dev, info.st_ino)


def _check_location(location):
    if _location() != location:
        raise ValueError("资源库路径已变化，请核对后再投递")


def _cleanup(owned, location):
    """回滚后重新获取写锁。若提交已生效、文件已替换或无法核对，保留文件。"""
    uncertain = False
    try:
        _check_location(location)
        with closing(db.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            _check_location(location)
            for path, before in owned.items():
                # 入库保存的是解析后的绝对媒体路径和相对封面路径，核查必须使用相同口径。
                canonical = path.resolve()
                if canonical != path or not location.inode:
                    uncertain = True
                    continue
                if conn.execute(
                    "SELECT 1 FROM media WHERE abs_path=? COLLATE NOCASE OR thumb=? COLLATE NOCASE "
                    "UNION ALL SELECT 1 FROM media_pending_paths WHERE target=? COLLATE NOCASE "
                    "UNION ALL SELECT 1 FROM results WHERE abs_path=? COLLATE NOCASE LIMIT 1",
                    (str(canonical), str(path.relative_to(location.root)), str(canonical), str(canonical)),
                ).fetchone():
                    uncertain = True
                    continue
                try:
                    now = path.lstat()
                except FileNotFoundError:
                    continue
                if (not before.st_ino or not os.path.samestat(before, now)
                        or before.st_size != now.st_size or before.st_mtime_ns != now.st_mtime_ns):
                    uncertain = True
                    continue
                _check_location(location)
                path.unlink()
        if uncertain:
            raise Uncertain
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        raise Uncertain from exc


def _store(file, kind, folder, tag_id, location):
    _check_location(location)
    root = location.root
    uploads = root / db.UPLOAD_DIR.relative_to(db.LIBRARY_ROOT)
    thumbs = root / db.THUMB_DIR.relative_to(db.LIBRARY_ROOT)
    uploads.mkdir(parents=True, exist_ok=True)
    if uploads.resolve() != uploads or thumbs.resolve() != thumbs:
        raise ValueError("素材或封面目录包含链接，请核对资源库")
    owned = {}
    with tempfile.TemporaryDirectory(prefix=".upload-", dir=uploads, ignore_cleanup_errors=True) as staging:
        name, temp, thumb, meta = _stage(file, Path(staging))
        try:
            _check_location(location)
            with closing(db.connect()) as conn, media_paths.writing(conn):
                _check_location(location)
                _target(conn, folder, tag_id)
                for _ in range(10):
                    dest = library.unique_media_path(uploads, name, conn)
                    try:
                        _publish(temp, dest, owned)
                        break
                    except FileExistsError:
                        continue
                else:
                    raise ValueError("目标文件名持续被占用，请修改文件名")
                final = media_paths.snapshot(dest, hash_file=False)
                if not media_paths.same_file(final, meta["identity"]):
                    raise ValueError("探测期间文件已变化，请核对原件")
                meta["identity"].update(final)
                if thumb:
                    cover = thumbs / (uuid.uuid4().hex + ".jpg")
                    _publish(thumb, cover, owned)
                    meta["thumb"] = str(cover.relative_to(root))
                mid = library.persist_media(conn, dest, meta, kind=kind, folder_id=folder,
                                            name=Path(name).stem, require_new=True)
                if tag_id is not None:
                    conn.execute("INSERT INTO media_tags(media_id, tag_id) VALUES (?, ?)", (mid, tag_id))
                _check_location(location)
        except Exception:
            if owned:
                _cleanup(owned, location)
            raise
    return mid


def _reason(exc):
    if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EFBIG, getattr(errno, "EDQUOT", -1)):
        return "磁盘空间不足或文件过大，请检查素材库所在磁盘"
    if isinstance(exc, PermissionError):
        return "没有读写权限，请检查文件和素材库目录"
    if isinstance(exc, sqlite3.Error) and "locked" not in str(exc).lower():
        return "素材或归类信息保存失败，请检查素材库和磁盘"
    if isinstance(exc, RuntimeError) and "命令失败" in str(exc):
        return "无法解析视频，请检查文件是否损坏或编码是否受支持"
    return library._human_error(exc)


def upload(files, kind, folder, tag_id, batch_id):
    if kind not in ("video", "clip"):
        raise ValueError("kind 只能是 video（成片）或 clip（片段）")
    if batch_id is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", batch_id):
        raise ValueError("无效的投递批次")
    location = _location()
    with closing(db.connect()) as conn:
        _check_location(location)
        _target(conn, folder, tag_id)
    if batch_id:
        with _lock:
            if batch_id in _processing or batch_id in _receipts:
                raise BatchConflict("该批次已收到，请查询导入结果")
            _processing.add(batch_id)
    try:
        ids, errors, items = [], [], []
        for index, file in enumerate(files):
            item = {"index": index, "name": file.filename or ""}
            try:
                mid = _store(file, kind, folder, tag_id, location)
            except Exception as exc:
                if isinstance(exc, Uncertain):
                    item.update(status="unknown", reason="投递结果待核对，请刷新素材库后确认")
                else:
                    item.update(status="failed", reason=_reason(exc))
                errors.append(item)
            else:
                # 到这里写事务已经提交，媒体和标签不会出现部分成功。
                ids.append(mid)
                item.update(status="done", mediaId=mid)
            items.append(item)
        failed = sum(item["status"] == "failed" for item in errors)
        state = ("unknown" if failed != len(errors) else "done" if not errors else
                 "partial" if ids else "failed")
        reply = dict(ids=ids, errors=errors, items=items, batchId=batch_id, status=state,
                     total=len(items), succeeded=len(ids), failed=failed)
        if batch_id:
            with _lock:
                _receipts[batch_id] = reply
                if len(_receipts) > 128:
                    _receipts.popitem(last=False)
        return reply
    finally:
        if batch_id:
            with _lock:
                _processing.discard(batch_id)
