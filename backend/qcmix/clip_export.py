"""单条选段的独立 MP4。只读素材库，目录选择仅在本次确认中有效。"""
from __future__ import annotations

import errno
import math
import os
import queue
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictInt

from . import cut, db, library, media_paths, naming, utils
from .library import publish_exclusive as _publish


class Preview(BaseModel):
    media_id: StrictInt
    directory: str
    name: str


class Start(BaseModel):
    token: str


@dataclass(frozen=True)
class Source:
    path: Path
    source_id: int
    version: tuple
    start: float
    end: float
    width: int
    height: int
    fps: float
    audio: bool

    @property
    def duration(self) -> float:
        return self.end - self.start

    def estimate(self) -> int:
        # 变码率只作预估。保留封装和音频开销，另在实际写入时处理磁盘耗尽。
        video = max(500_000, self.width * self.height * self.fps * 0.16)
        return math.ceil((video + (160_000 if self.audio else 0)) / 8 * self.duration) + 256 * 1024


@dataclass
class Export:
    media_id: int
    source: Source
    directory: Path
    disk_id: tuple
    name: str
    token: str = field(default_factory=lambda: uuid.uuid4().hex)
    created: float = field(default_factory=time.monotonic)
    state: str = "queued"
    percent: int = 0
    error: str = ""
    warning: str = ""
    failure_stage: str = ""
    _stage: str = field(default="source", init=False, repr=False)
    path: Path | None = None
    size: int = 0
    process: subprocess.Popen | None = None

    def public(self):
        return dict(job_id=self.token, state=self.state, percent=self.percent,
                    path=str(self.path or ""), bytes=self.size, error=self.error, warning=self.warning, failure_stage=self.failure_stage)


_RESERVE = 16 * 1024 * 1024
_ACTIVE = ("queued", "running", "cancelling")
_lock = threading.Lock()
_previews: dict[str, Export] = {}
_jobs: dict[str, Export] = {}
_queue: queue.Queue[Export] = queue.Queue()
_worker: threading.Thread | None = None


def using_sources() -> bool:
    with _lock:
        return any(job.state in _ACTIVE for job in _jobs.values())


def _source(conn, mid: int) -> Source:
    if not 0 < mid < 2**63:
        raise ValueError("请选择一条已保存的片段")
    row = conn.execute("SELECT * FROM media_items WHERE id=?", (mid,)).fetchone()
    if not row:
        raise ValueError("素材已移除，请返回素材库重新选择")
    library._check_not_splitting(conn, row)
    path = Path(row["abs_path"])
    if not media_paths.readable(conn, row["source_id"], path, row["status"]):
        raise ValueError("来源已变化或不可用，请检查原文件并重新关联")
    start = float(row["clip_in"] or 0)
    duration = float(row["source_duration"] or 0)
    end = float(row["clip_out"] if row["clip_out"] is not None else duration)
    if (not 0 <= start < end <= duration or not math.isfinite(duration)
            or not row["width"] or not row["height"]):
        raise ValueError("来源时长与选段不符，请重新检查素材")
    info = path.stat()
    version = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    return Source(path, row["source_id"], version, start, end, row["width"], row["height"],
                  float(row["fps"] or 30), bool(row["has_audio"]))


def _disk_id(path: Path) -> tuple:
    try:
        info = path.stat()
    except OSError:
        raise ValueError("导出目录不可用，请检查磁盘连接或更换目录") from None
    if not stat.S_ISDIR(info.st_mode) or not os.access(path, os.W_OK | os.X_OK):
        raise ValueError("目标目录不可写，请检查权限或更换目录")
    return info.st_dev, info.st_ino


def _check(job: Export, *, check_space=True):
    job._stage = "source"
    with closing(db.connect()) as conn:
        if _source(conn, job.media_id) != job.source:
            raise ValueError("来源或选段已变化，请核对后重试")
    job._stage = "destination"
    if _disk_id(job.directory) != job.disk_id:
        raise ValueError("目标目录已移动或磁盘已更换，请重新选择")
    if check_space and shutil.disk_usage(job.directory).free < job.source.estimate() + _RESERVE:
        raise ValueError("导出盘空间不足，请释放空间或更换目录后重试")


def _reason(exc: Exception) -> str:
    if type(exc) is ValueError:
        return str(exc)
    if isinstance(exc, OSError):
        if exc.errno in (errno.ENOSPC, errno.EFBIG, getattr(errno, "EDQUOT", -1)):
            return "导出盘空间不足或单个文件过大，请更换目标目录"
        return "无法读写本次文件，请检查素材、目标目录、权限和路径长度"
    return "无法导出 MP4，请检查原片是否可播放，并确认目标磁盘可写"


class EncodingError(Exception):
    """定位失败或成品验收不通过，可关闭快速定位后重试一次。"""


def _encode(job: Export, output, args: list[str], offset: float):
    s = job.source
    video, audio = cut.trim_filters(s.start, s.end, offset)
    cmd = [utils.ffmpeg(), "-nostdin", "-hide_banner", "-nostats", "-v", "error", "-xerror",
           "-progress", "pipe:2", *args, "-map", "0:V:0",
           "-vf", video + "pad=ceil(iw/2)*2:ceil(ih/2)*2",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
           "-fps_mode", "vfr", "-enc_time_base:v", "1/90000"]
    if s.audio:
        cmd.extend(["-map", "0:a:0", "-af", audio.rstrip(","), "-c:a", "aac", "-b:a", "160k"])
    # fd: 直接写独占创建的临时文件句柄，避免 FFmpeg 再按路径打开并覆盖文件。
    cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1", "-f", "mp4", "fd:"])
    with _lock:
        if job.state == "cancelling":
            raise InterruptedError
        proc = job.process = subprocess.Popen(
            cmd, stdout=output, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    disk_error = False
    try:
        for line in proc.stderr:
            if line.startswith(b"out_time_us="):
                value = line.split(b"=", 1)[1].strip()
                if value.isdigit():
                    with _lock:
                        job.percent = min(99, int(int(value) / (s.duration * 10_000)))
            if b"No space left" in line or b"Disk quota exceeded" in line or b"File too large" in line:
                disk_error = True
        rc = proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stderr.close()
        with _lock:
            job.process = None
    if job.state == "cancelling":
        raise InterruptedError
    if disk_error:
        raise OSError(errno.ENOSPC, "导出盘空间不足")
    if rc:
        raise EncodingError
    job._stage = "write"
    output.flush()
    os.fsync(output.fileno())


def _verify(path: Path, source: Source):
    """核对实际画面和轨道。按帧间距留容差，不能把百分秒输入当成帧率。"""
    try:
        streams = utils.probe(path)["streams"]
        video = next(s for s in streams if s["codec_type"] == "video")
        audio = next((s for s in streams if s["codec_type"] == "audio"), None)
        tolerance = max(0.08, 2 / max(1, source.fps))
        # FFmpeg 对带旋转矩阵的竖拍视频会交换宽高，奇数边缘补到 4:2:0 要求的偶数。
        expected = sorted(n + n % 2 for n in (source.width, source.height))
        if (video["codec_name"] != "h264" or int(video.get("nb_frames", 0)) < 1
                or sorted((video["width"], video["height"])) != expected
                or abs(float(video["duration"]) - source.duration) > tolerance
                or bool(audio) != source.audio
                or audio and (audio["codec_name"] != "aac"
                              or abs(float(audio["duration"]) - source.duration) > tolerance)):
            raise EncodingError
        utils.run([utils.ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-i", str(path),
                   "-frames:v", "1", "-f", "null", "-"])
    except (RuntimeError, StopIteration, KeyError, ValueError) as exc:
        raise EncodingError from exc


def _process(job: Export):
    with _lock:
        if job.state != "queued":
            return
        job.state = "running"
    temp = None
    identity = None
    error = ""
    try:
        _check(job)
        job._stage = "write"
        with tempfile.NamedTemporaryFile(prefix=".wamx-", suffix=".part", dir=job.directory,
                                         delete=False) as output:
            temp = Path(output.name)
            identity = os.fstat(output.fileno())
            for fast in (True, False):
                job._stage = "encode"
                args, offset = cut.seek_input(job.source.path, job.source.start, fast=fast)
                try:
                    _encode(job, output, args, offset)
                    job._stage = "verify"
                    _verify(temp, job.source)
                    break
                except EncodingError:
                    if not offset:
                        raise
                    output.seek(0)
                    output.truncate()
                    _check(job)
            final = os.fstat(output.fileno())
        with media_paths.SOURCE_LOCK, closing(db.connect()) as conn:
            _check(job, check_space=False)
            job._stage = "publish"
            current = temp.lstat()
            if not os.path.samestat(final, current) or current.st_size != final.st_size:
                raise ValueError("导出临时文件发生变化，请更换目录重试")
            for _ in range(10):
                dest = library.unique_media_path(job.directory, job.name, conn)
                with _lock:
                    if job.state == "cancelling":
                        raise InterruptedError
                    try:
                        _publish(temp, dest)
                    except FileExistsError:
                        continue
                    job.path, job.size, job.percent = dest, final.st_size, 100
                    break
            else:
                raise ValueError("目标文件名持续被占用，请修改文件名")
    except Exception as exc:
        error = _reason(exc)
        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EFBIG, getattr(errno, "EDQUOT", -1)):
            job._stage = "write"
    finally:
        if temp:
            try:
                if identity and os.path.samestat(identity, temp.lstat()):
                    temp.unlink()
            except FileNotFoundError:
                if not job.path:
                    job.warning = f"临时文件已移走，请检查原位置 {temp}"
            except OSError:
                job.warning = f"未能清理本次临时文件，请检查 {temp}"
        with _lock:
            if job.path:
                job.state = "done"
            elif job.state == "cancelling":
                job.state = "cancelled"
            else:
                job.state, job.error, job.failure_stage = "failed", error, job._stage


def _run():
    while True:
        job = _queue.get()
        try:
            _process(job)
        finally:
            _queue.task_done()


def _cancel(job: Export):
    if job.state == "queued":
        job.state = "cancelled"
    elif job.state == "running" and not job.path:
        job.state = "cancelling"
        if job.process and job.process.poll() is None:
            job.process.kill()


@asynccontextmanager
async def _lifespan(app):
    try:
        yield
    finally:
        with _lock:
            for job in _jobs.values():
                _cancel(job)
        _queue.join()


router = APIRouter(prefix="/api/clip-exports", lifespan=_lifespan)


@router.post("/preview")
def preview(body: Preview):
    raw = body.directory.strip()
    folder = Path(raw)
    if (not folder.is_absolute() or ".." in folder.parts or folder.drive.startswith("\\\\")
            or folder.anchor == "//" or "\0" in raw):
        raise HTTPException(400, "请选择本机文件夹或填写完整目录路径")
    stem = body.name[:-4] if body.name.lower().endswith(".mp4") else body.name
    if (not stem or stem != naming.sanitize_stem(stem) or stem.startswith(".")
            or PureWindowsPath(stem + ".mp4").is_reserved()
            or len(stem.encode("utf-8")) > 240):
        raise HTTPException(400, "请缩短文件名，并避开保留名、前后空格、点和路径符号")
    try:
        folder = folder.resolve(strict=True)
        disk = _disk_id(folder)
        with closing(db.connect()) as conn:
            source = _source(conn, body.media_id)
            scanned = any(folder.is_relative_to(Path(r[0])) for r in conn.execute("SELECT dir FROM scan_roots"))
            name = library.unique_media_path(folder, stem + ".mp4", conn).name
        free = shutil.disk_usage(folder).free
    except Exception as exc:
        raise HTTPException(400, _reason(exc)) from None
    job = Export(body.media_id, source, folder, disk, stem + ".mp4")
    estimate = source.estimate()
    with _lock:
        while len(_previews) >= 64:
            del _previews[next(iter(_previews))]
        _previews[job.token] = job
    return dict(ok=True, data=dict(token=job.token, name=name, path=str(folder / name),
                                   renamed=name != job.name, in_scan=scanned,
                                   duration=source.duration, audio=source.audio, estimate=estimate,
                                   free=free, enough=free >= estimate + _RESERVE, reserve=_RESERVE))


@router.post("/start")
def start(body: Start):
    global _worker
    with media_paths.SOURCE_LOCK, _lock:
        if body.token in _jobs:
            return dict(ok=True, data=_jobs[body.token].public())
        job = _previews.get(body.token)
        if not job or time.monotonic() - job.created > 1800:
            raise HTTPException(409, "预检已过期，请重新检查")
        for key, old in list(_jobs.items()):
            if old.state in _ACTIVE:
                if old.media_id == job.media_id:
                    raise HTTPException(409, "该素材已在导出中，请等待完成")
            elif len(_jobs) >= 128:
                del _jobs[key]
        if len(_jobs) >= 128:
            raise HTTPException(409, "导出队列已满，请稍后重试")
        if not _worker or not _worker.is_alive():
            _worker = threading.Thread(target=_run, daemon=True, name="wamx-clip-export")
            _worker.start()
        _jobs[body.token] = _previews.pop(body.token)
        _queue.put(job)
        return dict(ok=True, data=job.public())


def _job(job_id: str):
    if job_id not in _jobs:
        raise HTTPException(404, "本次导出记录已过期，请检查目标目录")
    return _jobs[job_id]


@router.get("/{job_id}")
def status(job_id: str):
    with _lock:
        return dict(ok=True, data=_job(job_id).public())


@router.post("/{job_id}/cancel")
def cancel(job_id: str):
    with _lock:
        job = _job(job_id)
        _cancel(job)
        return dict(ok=True, data=job.public())


@router.post("/{job_id}/open")
def open_folder(job_id: str):
    with _lock:
        job = _job(job_id)
        if not job.path:
            raise HTTPException(409, "导出尚未完成")
    command = "explorer" if sys.platform == "win32" else "open" if sys.platform == "darwin" else "xdg-open"
    try:
        if _disk_id(job.directory) != job.disk_id:
            raise OSError
        subprocess.Popen([command, str(job.directory)])
    except (OSError, ValueError):
        raise HTTPException(400, "无法打开文件夹，请按导出路径查看") from None
    return dict(ok=True, data=None)
