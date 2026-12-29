"""Agent 的长任务。扫描仅接收已授权根编号和相对位置，不公开本机文件列表。"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
import os
from pathlib import Path, PureWindowsPath
import stat
import subprocess
import threading
import uuid

from fastapi import HTTPException, UploadFile

from . import assets, clip_export, db, library, material_drop, media_paths, music, results_ops, selection, tasks, utils

_MAX_FILES = 2000
_MAX_ENTRIES = 50000
_MAX_RECORDS = 64
_VIDEO = "mov,matroska,avi,flv,mpegts,mpeg"
_CONTAINERS = {"music": "mov,mp3,wav,aac,flac", "asset": "png_pipe,jpeg_pipe,webp_pipe"}
_EXTS = {"music": music.AUDIO_EXTS, "asset": assets.IMAGE_EXTS}
_INVALID = "请在 WAMX 授权本地素材目录，使用最新的 root_id 及其下的相对路径"
_FAILED = "未能读取素材，请检查文件格式、磁盘权限和原文件状态"
_ACTIVE = ("running", "queued", "cancelling")


@dataclass
class _Job:
    owner: str
    kind: str
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = "running"
    total: int = 0
    done: int = 0
    skipped: int = 0
    ids: list[int] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event)


_lock = threading.RLock()
_jobs: dict[str, _Job] = {}


def cancel_imports(owner):
    with _lock:
        for job in _jobs.values():
            if job.owner == owner and job.kind in ("scan", "results") and job.state in _ACTIVE:
                job.cancel.set()


def _refresh_export(job):
    try:
        data = clip_export.status(job.job_id)["data"]
    except HTTPException:
        job.state = "expired"
        return {}
    job.state = data["state"]
    return data


def _reserve(job):
    with _lock:
        active = 0
        for key, other in list(_jobs.items()):
            if other.kind == "export" and other.state in _ACTIVE:
                _refresh_export(other)
            if other.state in _ACTIVE:
                active += other.kind == job.kind
            elif len(_jobs) >= _MAX_RECORDS:
                del _jobs[key]
        if active >= {"scan": 1, "split": 2, "export": 8, "results": 2}[job.kind]:
            raise HTTPException(409, "同类任务仍在进行中，请稍后重试")
        _jobs[job.job_id] = job


def _query(req, owner, action):
    with _lock:
        job = _jobs.get(req.job_id)
        if not job or job.owner != owner:
            raise HTTPException(404, "没有找到该任务，重启后请直接检查素材库或输出目录")
        if action == "scan_cancel":
            if job.kind != "scan":
                raise ValueError("请选择扫描任务")
            job.cancel.set()
            return dict(job_id=job.job_id, stopping=job.state in _ACTIVE)
        if action == "clip_export_cancel":
            if job.kind != "export":
                raise ValueError("请选择导出任务")
            clip_export.cancel(job.job_id)
        result = dict(job_id=job.job_id, kind=job.kind)
        if job.kind == "export":
            data = _refresh_export(job)
            return dict(result, state=job.state, percent=data.get("percent", 0),
                        name=Path(data.get("path") or "").name, size=data.get("bytes", 0),
                        failure_stage=data.get("failure_stage", ""))
        end = req.offset + req.limit
        return dict(result, state=job.state, total=job.total, done=job.done,
                    added=len(job.ids)-job.skipped, skipped=job.skipped, failed=len(job.errors),
                    media_ids=job.ids[req.offset:end], errors=job.errors[req.offset:end],
                    next_offset=end if max(len(job.ids), len(job.errors)) > end else None)


def _root_id(path, owner):
    return selection.digest([owner, str(path), media_paths._directory_id(path)])[:32]


def _authorized(ctx):
    if "import" not in ctx["permissions"]:
        return
    for raw in ctx["roots"]:
        path = Path(raw)
        if (not path.is_absolute() or path.drive.startswith("\\\\") or path.anchor == "//"
                or path == Path(path.anchor) or ".." in path.parts):
            continue
        try:
            if path.resolve(strict=True) != path or path.is_relative_to(db.LIBRARY_ROOT.resolve()):
                continue
            yield _root_id(path, ctx["owner"]), path
        except (OSError, ValueError, RuntimeError):
            continue


def roots(ctx):
    return [dict(root_id=rid, name=p.name) for rid, p in _authorized(ctx)]


def _check(path, root):
    """不跟随任何一级符号链接、重解析点或多重硬链接。"""
    if not path.is_relative_to(root) or path.is_relative_to(db.LIBRARY_ROOT.resolve()):
        raise ValueError(_INVALID)
    info = path.lstat()
    if media_paths._linked(info) or path.resolve(strict=True) != path:
        raise ValueError(_INVALID)
    if stat.S_ISDIR(info.st_mode):
        return True
    if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
        raise ValueError(_INVALID)
    return False


def _part(value):
    return (value and not value.startswith(".") and not value.endswith((" ", "."))
            and all(ord(c) >= 32 and c not in ':*?"<>|\\/' for c in value)
            and not PureWindowsPath(value).is_reserved())


def _location(req, ctx):
    root = next((p for rid, p in _authorized(ctx) if rid == req.root_id), None)
    if root is None:
        raise ValueError(_INVALID)
    path = root
    directory = True
    relative = req.relative.replace("\\", "/")
    if relative not in ("", "."):
        for part in relative.split("/"):
            if not directory or not _part(part):
                raise ValueError(_INVALID)
            path /= part
            directory = _check(path, root)
    if directory and (req.kind in _EXTS or req.copy_file):
        raise ValueError("复制入库、音乐和包装图片只支持指定单个文件")
    if not directory and path.suffix.lower() not in _EXTS.get(req.kind, library.VIDEO_EXTS):
        raise ValueError("请选择受支持的素材类型")
    if req.kind in _EXTS and req.folder_id:
        raise ValueError("音乐和包装图片不使用视频文件夹")
    return root, path, directory


def _files(job, root, directory):
    todo = [directory]
    files = []
    seen = 0
    while todo and not job.cancel.is_set():
        current = todo.pop()
        if not _check(current, root):
            raise ValueError(_INVALID)
        with os.scandir(current) as entries:
            for entry in entries:
                if job.cancel.is_set():
                    return []
                seen += 1
                if seen > _MAX_ENTRIES:
                    raise ValueError("目录过大，请分子目录扫描")
                path = Path(entry.path)
                if not _part(path.name):
                    continue
                try:
                    child = _check(path, root)
                except (ValueError, OSError, RuntimeError):
                    continue
                if child:
                    todo.append(path)
                elif path.suffix.lower() in library.VIDEO_EXTS:
                    if len(files) >= _MAX_FILES:
                        raise ValueError("目录过大，请分子目录扫描")
                    files.append(path)
    return sorted(files)


def _check_container(path, kind):
    # 外来文件即使改成受支持的后缀也不能以播放列表形式间接访问其他位置。
    test = utils.run_media_tool(
        [utils.ffprobe(), "-v", "error", "-protocol_whitelist", "file",
         "-format_whitelist", _CONTAINERS.get(kind, _VIDEO), "-show_entries", "format=format_name",
         "-of", "csv=p=0", str(path)], timeout=30)
    if test.returncode or not test.stdout.strip():
        raise ValueError(_FAILED)


def _import_one(conn, job, req, root, path):
    if _root_id(root, job.owner) != req.root_id or _check(path, root):
        raise ValueError(_INVALID)
    identity = media_paths.snapshot(path, hash_file=False)
    if req.kind not in _EXTS and not req.copy_file:
        existing = conn.execute("SELECT id,status FROM media WHERE abs_path=?", (str(path),)).fetchone()
        if existing:
            if media_paths.readable(conn, existing["id"], path, existing["status"]):
                return existing["id"], True
            raise ValueError(_FAILED)
    _check_container(path, req.kind)
    if job.cancel.is_set() or not media_paths.matches(path, identity):
        raise ValueError(_FAILED)
    if req.kind in _EXTS or req.copy_file:
        # 单个文件才允许复制，严格沿用 WAMX 各自的入库校验及大小限制。
        with path.open("rb") as stream:
            if media_paths._version(os.fstat(stream.fileno())) != {k: identity[k] for k in media_paths.FILE_FIELDS}:
                raise ValueError(_FAILED)
            if req.kind not in _EXTS:
                db.check_space(db.LIBRARY_ROOT, identity["size"] + (8 << 20), "素材库")
                file = UploadFile(file=stream, filename=path.name)
                result = material_drop.upload([file], req.kind, req.folder_id, None, None)
                if not result["ids"]:
                    raise ValueError(_FAILED)
                return result["ids"][0], False
            is_music = req.kind == "music"
            dest = db.MUSIC_DIR if is_music else db.ASSET_DIR
            if dest.resolve() != db.LIBRARY_ROOT.resolve() / dest.name:
                raise ValueError(_INVALID)
            limit = music.MAX_MUSIC_BYTES if is_music else assets.MAX_ASSET_BYTES
            data = stream.read(limit+1)
            if len(data) > limit or job.cancel.is_set() or not media_paths.matches(path, identity):
                raise ValueError(_FAILED)
            save = music.save_music if is_music else assets.save_asset
            return save(conn, path.name, data)["id"], False
    if db.THUMB_DIR.resolve() != db.LIBRARY_ROOT.resolve() / db.THUMB_DIR.name:
        raise ValueError(_INVALID)
    meta = library.probe_only(path)
    if not media_paths.same_file(identity, meta["identity"]) or not meta["width"] or not meta["height"]:
        raise ValueError(_FAILED)
    with media_paths.writing(conn):
        if job.cancel.is_set() or _root_id(root, job.owner) != req.root_id or _check(path, root):
            raise ValueError(_INVALID)
        material_drop._target(conn, req.folder_id, None)
        old = conn.execute("SELECT id,status FROM media WHERE abs_path=?", (str(path),)).fetchone()
        if old and old["status"] != "ok":
            raise ValueError(_FAILED)
        mid = library.persist_media(conn, path, meta, folder_id=req.folder_id, kind=req.kind)
        return mid, old is not None


def _scan(conn, job, req, root, path, directory):
    try:
        paths = _files(job, root, path) if directory else [path]
    except ValueError as exc:
        with _lock:
            job.errors.append(dict(reason=str(exc)))
            job.state = "failed"
        return
    _collect(conn, job, paths, lambda source: _import_one(conn, job, req, root, source))


def _collect(conn, job, items, ingest):
    with _lock:
        job.total = len(items)
    for pos, source in enumerate(items):
        if job.cancel.is_set():
            break
        try:
            mid, skipped = ingest(source)
        except Exception:
            conn.rollback()
            with _lock:
                if not job.cancel.is_set():
                    job.errors.append(dict(index=pos, reason=_FAILED))
                job.done += 1
        else:
            with _lock:
                job.ids.append(mid)
                job.skipped += int(skipped)
                job.done += 1
    with _lock:
        job.state = ("canceled" if job.cancel.is_set() else "done" if not job.errors
                     else "partial" if job.ids else "failed")


def _result(conn, job, root, task_id, rid):
    def current():
        task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        rows = results_ops._fetch(conn, [rid], task_id)
        default = tasks.setting_get(conn, tasks.SETTING_OUTPUT_ROOT) or str(tasks.OUTPUT_ROOT)
        if (job.cancel.is_set() or len(rows) != 1 or not task
                or task["status"] in ("running", "pending", "cancelling")
                or Path(default).resolve() != root or tasks.task_output_root(task).resolve() != root):
            raise ValueError(_FAILED)
        path = Path(rows[0]["abs_path"])
        if (path.parent != tasks.checked_task_folder(root, task_id) or path.suffix.lower() != ".mp4"
                or _check(path, root) or db.THUMB_DIR.resolve() != db.LIBRARY_ROOT.resolve() / db.THUMB_DIR.name):
            raise ValueError(_FAILED)
        return path, rows[0]["name"]

    path, name = current()
    identity = media_paths.snapshot(path, hash_file=False)
    _check_container(path, "video")
    meta = library.probe_only(path)
    with media_paths.writing(conn):
        if current() != (path, name) or not media_paths.same_file(identity, meta["identity"]):
            raise ValueError(_FAILED)
        old = conn.execute("SELECT id,status FROM media WHERE abs_path=?", (str(path),)).fetchone()
        if old and old["status"] != "ok":
            raise ValueError(_FAILED)
        mid = library.persist_media(conn, path, meta, kind="video", name=name)
        return mid, old is not None


def enqueue_results(ctx, ids, root, task_id):
    """调用方已按任务做预检。探测在锁外执行，再持锁复核归属和输出位置。"""
    if "results" not in ctx["permissions"] or not 1 <= len(ids) <= 100:
        raise HTTPException(403, "请检查回传权限和数量")
    return _start(_Job(ctx["owner"], "results"), list(ids), (Path(root), task_id))


def _background(job, req, location):
    try:
        with closing(db.connect()) as conn:
            if job.kind == "scan":
                _scan(conn, job, req, *location)
                return
            if job.kind == "results":
                _collect(conn, job, req, lambda rid: _result(conn, job, *location, rid))
                return
            # 只做首次拆条。重复请求复用已有片段，避免重拆时清除草稿关联的旧镜头。
            with media_paths.writing(conn):
                old = conn.execute("SELECT 1 FROM media WHERE parent_id=?", (req.media_id,)).fetchone()
                if not old:
                    library.begin_split(conn, req.media_id)
            if not old:
                library.split_to_clips(conn, req.media_id, claimed=True)
            children = [r[0] for r in conn.execute(
                "SELECT id FROM media WHERE parent_id=? ORDER BY tc_start,id", (req.media_id,))]
            with _lock:
                job.ids = children
                job.skipped = len(children) if old else 0
                job.total = job.done = len(children)
                job.state = "done"
    except Exception:
        with _lock:
            job.errors.append(dict(reason=_FAILED))
            job.state = "failed"


def _export(req, owner, directory):
    folder = Path(directory)
    if (not folder.is_absolute() or folder.drive.startswith("\\\\") or folder.anchor == "//"
            or ".." in folder.parts or folder.resolve() != folder or folder.is_relative_to(db.LIBRARY_ROOT.resolve())):
        raise ValueError("请在 WAMX 选择本机输出目录")
    if tasks.default_output_root().resolve() != folder:
        raise HTTPException(409, "默认输出位置已改变，请重新核对")
    if tasks.validate_output_root(str(folder)) != folder:
        raise ValueError("输出目录已改变")
    preview = clip_export.preview(clip_export.Preview(media_id=req.media_id, name=req.name,
                                                      directory=str(folder)))["data"]
    if not preview["enough"]:
        raise ValueError("导出磁盘空间不足")
    job = _Job(owner, "export", preview["token"])
    _reserve(job)
    try:
        clip_export.start(clip_export.Start(token=job.job_id))
    except Exception:
        with _lock:
            _jobs.pop(job.job_id, None)
        raise
    return {"job_id": job.job_id}


def _start(job, req, location):
    _reserve(job)
    try:
        threading.Thread(target=_background, args=(job, req, location), daemon=True,
                         name="wamx-agent-" + job.kind).start()
    except Exception:
        with _lock:
            _jobs.pop(job.job_id, None)
        raise
    return {"job_id": job.job_id}


def call(name, req, ctx):
    owner = ctx["owner"]
    if name in ("library_job", "scan_cancel", "clip_export_cancel"):
        return _query(req, owner, name)
    try:
        if name == "clip_export":
            return _export(req, owner, ctx["output_root"])
        location = None
        if name == "scan":
            location = _location(req, ctx)
            with closing(db.connect()) as conn:
                material_drop._target(conn, req.folder_id, None)
        return _start(_Job(owner, "scan" if name == "scan" else "split"), req, location)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise ValueError(_INVALID if name == "scan" else _FAILED) from None
