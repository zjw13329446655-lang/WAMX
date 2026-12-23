"""选中成片的本机工程队列。进程退出不恢复派发，不清理已经写好的包。"""
from __future__ import annotations

import logging
import os
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, StrictBool, StrictInt

from . import db, edit_record, media_paths, naming, otio_timeline, otioz, selection
from .utils import DATA_ROOT

router = APIRouter()
_log = logging.getLogger(__name__)
ROOT = DATA_ROOT / "jianying"
# 桌面壳生成的进程级随机值。不传给 FFmpeg 等后续子进程。
_SESSION = os.environ.pop("WAMX_JY_SESSION", "")


class Selection(BaseModel):
    ids: list[StrictInt]


class Start(Selection):
    token: str


class Claim(BaseModel):
    retry: StrictBool = False


class Finish(BaseModel):
    sent: StrictBool


@dataclass
class Item:
    id: int
    name: str = ""
    size: int = 0
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    state: str = "queued"
    fingerprint: str = ""
    path: Path | None = None
    identity: dict | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)
    claimed_at: float = 0

    def refresh_dispatch(self):
        if self.state == "dispatching" and time.monotonic() - self.claimed_at > 60:
            # 系统可能已接收，禁止客户端自动再发一次。UI 对此状态标「待核对」。
            self.state = "sent"
            self.error = "未收到系统回执，请先检查剪映任务列表"

    def public(self):
        self.refresh_dispatch()
        return dict(id=self.id, name=self.name, state=self.state, bytes=self.size,
                    warnings=self.warnings, error=self.error, path=str(self.path or ""))


@dataclass
class Job:
    task_id: int
    items: dict[int, Item]
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created: float = field(default_factory=time.monotonic)
    previous_packages: dict[int, str] = field(default_factory=dict)

    def public(self):
        return dict(job_id=self.job_id, task_id=self.task_id,
                    items=[item.public() for item in self.items.values()])

    def required(self):
        return sum(i.size for i in self.items.values() if not i.error)


# 不在锁内读素材或构造工程。预检只留摘要，避免同时保留一百条完整字幕。
_lock = threading.Lock()
_previews: dict[str, Job] = {}
_jobs: dict[str, Job] = {}
_queue: queue.Queue[Job] = queue.Queue()
_worker: threading.Thread | None = None


def using_sources() -> bool:
    with _lock:
        for job in _jobs.values():
            for item in job.items.values():
                item.refresh_dispatch()
                if item.state in ("queued", "packing", "dispatching"):
                    return True
    return False


def _history(job: Job) -> tuple[dict[int, str], bool]:
    """锁内查本次进程中每条可用成片最近的工程。页面重载后旧批次可能已无人轮询。"""
    packages, busy = {}, False
    for old in _jobs.values():
        if old.task_id != job.task_id:
            continue
        for rid, item in old.items.items():
            if rid not in job.items or job.items[rid].state != "queued":
                continue
            item.refresh_dispatch()
            if item.path:
                packages[rid] = old.job_id
            if item.state in {"queued", "packing", "dispatching"}:
                busy = True
    return packages, busy


def _ids(body: Selection) -> list[int]:
    if not body.ids or len(body.ids) > 100:
        raise HTTPException(400, "请选择 1–100 条成片")
    return list(dict.fromkeys(body.ids))


def _space() -> int:
    try:
        disk = ROOT if ROOT.exists() else DATA_ROOT
        otioz.check_local(disk)
        if not disk.is_dir() or not os.access(disk, os.W_OK):
            raise OSError
        return shutil.disk_usage(disk).free
    except (OSError, ValueError):
        raise HTTPException(400, "无法使用工程包目录，请检查本机数据盘与写入权限") from None


def _prepare(tid: int, item: Item):
    if not 0 < item.id < 2**63:
        raise ValueError("成片 ID 无效")
    with closing(db.connect()) as conn:
        conn.execute("BEGIN")
        result = conn.execute("SELECT * FROM results WHERE task_id=? AND id=?",
                              (tid, item.id)).fetchone()
        if not result:
            raise ValueError("成片已删除或不属于本次任务")
        if result["status"] != "done":
            raise ValueError("该成片尚未完成")
        name = result["name"]
        if not name or name != naming.sanitize_stem(name):
            raise ValueError("成片名不适合作为工程文件名，请重命名后重试")
        if not item.fingerprint:
            item.name = name
        record = edit_record.load(conn, result)
    fingerprint = selection.digest([name, record])
    if item.fingerprint and item.fingerprint != fingerprint:
        raise ValueError("预检后成片或素材有变化，请重新检查")
    bundle = otioz.Bundle()
    content, warnings = otio_timeline.build(name, record, bundle)
    size = bundle.estimate(content)
    if not item.fingerprint:
        item.fingerprint, item.size, item.warnings = fingerprint, size, warnings
    return bundle, content


def _reason(exc: Exception) -> str:
    # 文件系统异常、SQL、第三方错误均不向外返回绝对路径或堆栈。
    if type(exc) is ValueError:
        return str(exc)
    if isinstance(exc, OSError):
        return "无法读写工程文件，请检查磁盘、路径长度和目录权限"
    return "无法还原剪辑记录或生成工程，请检查素材后重试"


@router.post("/api/tasks/{tid}/jianying/preview")
def preview(tid: int, body: Selection):
    ids = _ids(body)
    if not 0 < tid < 2**63:
        raise HTTPException(400, "任务 ID 无效")
    job = Job(tid, {rid: Item(rid) for rid in ids})
    for item in job.items.values():
        try:
            _prepare(tid, item)
        except Exception as exc:
            item.state, item.error = "failed", _reason(exc)
    data = dict(items=[i.public() for i in job.items.values()], total_bytes=job.required(),
                free_bytes=_space(), token=job.job_id)
    with _lock:
        job.previous_packages, _ = _history(job)
        data["repeat"] = bool(job.previous_packages)
        for key, old in list(_previews.items()):
            if time.monotonic() - old.created > 1800 or len(_previews) >= 64:
                del _previews[key]
        _previews[job.job_id] = job
    return dict(ok=True, data=data)


def _pack(job: Job, item: Item):
    with _lock:
        if item.cancelled.is_set():
            return
        item.state = "packing"
    try:
        bundle, content = _prepare(job.task_id, item)
        if item.cancelled.is_set():
            raise InterruptedError
        ROOT.mkdir(exist_ok=True)
        otioz.check_local(ROOT)
        parent = ROOT / job.job_id
        parent.mkdir(exist_ok=True)
        otioz.check_local(parent)
        folder = parent / str(item.id)
        folder.mkdir()
        otioz.check_local(folder)
        if shutil.disk_usage(folder).free < item.size:
            raise ValueError("工作盘空间不足，已停止本条打包")
        dest = folder / (item.name + ".otioz")
        bundle.write(content, dest, item.cancelled.is_set)
        identity = edit_record.identity(dest)
        if not identity["size"]:
            raise ValueError("工程包写入后无法读取，请检查目录权限")
        with _lock:
            item.path, item.identity, item.size = dest, identity, identity["size"]
            item.state = "cancelled" if item.cancelled.is_set() else "ready"
    except Exception as exc:
        with _lock:
            if item.cancelled.is_set():
                item.state = "cancelled"
            else:
                item.state, item.error = "failed", _reason(exc)


def _run():
    while True:
        job = _queue.get()
        try:
            for item in job.items.values():
                if item.state == "queued":
                    _pack(job, item)
        finally:
            _queue.task_done()


@router.post("/api/tasks/{tid}/jianying/start")
def start(tid: int, body: Start):
    global _worker
    ids = _ids(body)
    free = _space()
    with media_paths.SOURCE_LOCK, _lock:
        token = body.token
        job = _jobs.get(token) or _previews.get(token)
        if not job or job.task_id != tid or list(job.items) != ids:
            raise HTTPException(409, "预检已失效，请重新选择成片")
        if token in _jobs:  # 同一个确认请求重试只返回已有队列
            return dict(ok=True, data=job.public())
        if time.monotonic() - job.created > 1800:
            raise HTTPException(409, "预检已过期，请重新检查")
        if not job.required():
            raise HTTPException(400, "没有可生成的工程")
        if job.required() > free:
            raise HTTPException(409, "工作盘空间不足，请减少选择后重试")
        previous, busy = _history(job)
        if busy:
            raise HTTPException(409, "已有选中的成片正在处理，请查看剪映队列")
        # 另一个预检可能已先确认并完成打包，即使不再忙，也要先告知重复风险。
        if previous != job.previous_packages:
            raise HTTPException(409, "预检后已有选中的成片生成了工程包，请重新检查以免重复")
        if not _worker or not _worker.is_alive():
            _worker = threading.Thread(target=_run, daemon=True, name="wamx-otioz")
            _worker.start()
        _jobs[token] = _previews.pop(token)
        # 只记录本机排障所需的计数和结果编号，不写会话、预检令牌、文件名或路径。
        _log.info("JY start task=%d count=%d estimate=%d", tid, len(ids), job.required())
        _queue.put(job)
        return dict(ok=True, data=job.public())


def _job(job_id: str) -> Job:
    if job_id not in _jobs:
        raise HTTPException(404, "未找到该批工程，请检查本机工程包目录")
    return _jobs[job_id]


def _item(job_id: str, rid: int) -> Item:
    item = _job(job_id).items.get(rid)
    if not item:
        raise HTTPException(404, "该成片不在此队列中")
    return item


@router.get("/api/jianying/{job_id}")
def status(job_id: str):
    with _lock:
        return dict(ok=True, data=_job(job_id).public())


@router.post("/api/jianying/{job_id}/{rid}/cancel")
def cancel(job_id: str, rid: int):
    with _lock:
        item = _item(job_id, rid)
        if item.state not in ("queued", "packing", "ready", "cancelled"):
            raise HTTPException(409, "已发起导入或处理结束，无法撤回")
        item.cancelled.set()
        # 写入中的条目保持轮询，直到工作线程移除临时文件或返回已完成包的位置。
        if item.state != "packing":
            item.state = "cancelled"
        item.error = ""
    return dict(ok=True, data=None)


def _verified(item: Item) -> Path:
    if not item.path:
        raise HTTPException(409, "工程包尚未生成")
    try:
        otioz.check_local(item.path)
        if item.identity != edit_record.identity(item.path):
            raise ValueError
    except (OSError, ValueError):
        raise HTTPException(409, "工程包已移动或被替换，请重新生成") from None
    return item.path


@router.post("/api/jianying/{job_id}/{rid}/open")
def open_folder(job_id: str, rid: int):
    with _lock:
        folder = _verified(_item(job_id, rid)).parent
    command = "explorer" if sys.platform == "win32" else "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.Popen([command, str(folder)])
    except OSError:
        raise HTTPException(400, "无法打开文件夹，请按工程包路径查看") from None
    return dict(ok=True, data=None)


def _shell(session: str):
    if not _SESSION or not session.isascii() or not secrets.compare_digest(_SESSION, session):
        raise HTTPException(403, "仅当前桌面客户端可发起导入")


@router.post("/api/jianying/{job_id}/{rid}/claim")
def claim(job_id: str, rid: int, body: Claim, x_wamx_jy_session: str = Header(default="")):
    _shell(x_wamx_jy_session)
    with media_paths.SOURCE_LOCK, _lock:
        item = _item(job_id, rid)
        if not (item.state == "ready" and not item.error
                or body.retry and item.state in ("ready", "sent")):
            raise HTTPException(409, "该工程已取消、未就绪或已发送，请检查队列")
        path = _verified(item)
        item.state, item.error, item.claimed_at = "dispatching", "", time.monotonic()
        _log.info("JY claim rid=%d retry=%s bytes=%d", rid, body.retry, item.size)
        return dict(ok=True, data=dict(path=str(path), bytes=item.size))


@router.post("/api/jianying/{job_id}/{rid}/finish")
def finish(job_id: str, rid: int, body: Finish, x_wamx_jy_session: str = Header(default="")):
    _shell(x_wamx_jy_session)
    with _lock:
        item = _item(job_id, rid)
        if item.state != "dispatching":
            raise HTTPException(409, "工程状态已改变，请先核对剪映任务列表")
        item.state = "sent" if body.sent else "ready"
        _log.info("JY finish rid=%d sent=%s elapsed_ms=%.1f", rid, body.sent,
                  (time.monotonic() - item.claimed_at) * 1000)
        item.error = "" if body.sent else "未能发起导入，可重试或手动导入现有工程包"
    return dict(ok=True, data=None)
