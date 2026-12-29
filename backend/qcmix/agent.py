"""WAMX desktop connector. A private authenticated channel, separate from the Web API."""
from __future__ import annotations

from collections import deque
from contextlib import closing
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import socketserver
import tempfile
import threading
import time

from . import db
from .agent_rpc import Dispatcher, PERMISSIONS, encode, error

MAX_REQUEST = 512 * 1024
PAIRING_ID = "agent.library_id"


def _install(dest, *, content=None, source=None):
    """Atomic replacement with private permissions, including the executable on first pair."""
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        if source is not None:
            shutil.copyfile(source, pending)
            pending.chmod(0o700)
        else:
            pending.write_text(content, encoding="utf-8")
        os.replace(pending, dest)
    finally:
        pending.unlink(missing_ok=True)


def _same_file(a, b):
    if not a.is_file() or a.is_symlink() or a.stat().st_size != b.stat().st_size:
        return False
    with a.open("rb") as x, b.open("rb") as y:
        return hashlib.file_digest(x, "sha256").digest() == hashlib.file_digest(y, "sha256").digest()


def _validate(payload, private_dir):
    perms = payload.get("permissions")
    if (not isinstance(perms, list) or "read" not in perms or not all(isinstance(p, str)
            and p in PERMISSIONS for p in perms)):
        raise ValueError("请检查授权选项")
    roots = payload.get("roots", []) if "import" in perms else []
    if not isinstance(roots, list) or len(roots) > 32 or ("import" in perms and not roots):
        raise ValueError("请指定 1 到 32 个允许导入的文件夹")
    resolved = []
    for raw in roots:
        if (not isinstance(raw, str) or not Path(raw).is_absolute() or raw.startswith(("//", "\\\\"))
                or "\0" in raw):
            raise ValueError("请使用本机文件夹")
        p = Path(raw).resolve()
        if (not p.is_dir() or p == p.parent or p == Path.home().resolve()
                or p.is_relative_to(private_dir) or private_dir.is_relative_to(p)):
            raise ValueError("请选择具体素材目录，不能授权整个磁盘、用户目录或连接程序目录")
        if str(p) not in resolved:
            resolved.append(str(p))
    return dict(permissions=sorted(set(perms)), roots=resolved)


def _library_id(create=False):
    with closing(db.connect()) as con, con:
        if create:
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)", (PAIRING_ID, secrets.token_hex(16)))
        row = con.execute("SELECT value FROM settings WHERE key=?", (PAIRING_ID,)).fetchone()
        return row[0] if row else None


class Connector:
    def __init__(self, folder: Path, executable: Path, admin: str):
        self.folder = folder
        self.executable = executable
        self.binary = folder / ("wamx-mcp.exe" if os.name == "nt" else "wamx-mcp")
        self.path = folder / "pair.json"
        self.admin = admin
        self.lock = threading.RLock()
        self.lease = 0
        self.generation = 0
        self.connections = set()
        self.logs = deque(maxlen=60)
        self.pair = {}
        self.problem = ""
        self._dispatcher = None

    @property
    def dispatcher(self):
        if self._dispatcher is None:
            self._dispatcher = Dispatcher(self.folder)
        return self._dispatcher

    def _refresh_binary(self):
        if not _same_file(self.binary, self.executable):
            try:
                _install(self.binary, source=self.executable)
            except PermissionError:
                # Windows may have a live relay. Never overwrite an in-use image.
                # The versioned transport remains compatible until Vora exits.
                if os.name != "nt" or not self.binary.is_file() or self.binary.is_symlink():
                    raise
                self.problem = "请先在 Vora 断开连接，随后重新复制配置以更新连接程序"

    def start(self):
        if not re.fullmatch("[a-f0-9]{64}", self.admin) or self.folder.is_symlink():
            raise ValueError("无效的桌面会话")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "nt":
            self.folder.chmod(0o700)
        if self.path.exists():
            try:
                if self.path.is_symlink():
                    raise ValueError
                pairing = json.loads(self.path.read_text("utf-8"))
                if pairing:
                    if (not re.fullmatch("[a-f0-9]{64}", pairing["secret"])
                            or pairing["library"] != _library_id()
                            or not isinstance(pairing["paused"], bool)
                            or not re.fullmatch("[a-f0-9]{32}", pairing["owner"])
                            or "read" not in pairing["permissions"]
                            or not set(pairing["permissions"]) <= PERMISSIONS
                            or not isinstance(pairing["roots"], list)
                            or any(not isinstance(p, str) or not Path(p).is_absolute() for p in pairing["roots"])):
                        raise ValueError
                    self._refresh_binary()
                    self.pair = pairing
            except (ValueError, TypeError, KeyError, OSError):
                self.problem = "资料库或连接程序已变化，请重新授权"
        self.server = _Server(("127.0.0.1", 0), _Handler)
        self.server.connector = self
        try:
            _install(self.folder / "port", content=str(self.server.server_address[1]))
        except Exception:
            self.server.server_close()
            raise
        threading.Thread(target=self.server.serve_forever, daemon=True, name="wamx-agent").start()

    def _disconnect(self):
        self.generation += 1
        for sock in self.connections:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.connections.clear()
        if self.pair and self._dispatcher is not None:
            from . import agent_library, agent_media
            agent_library.cancel_imports(self.pair["owner"])
            agent_media.cancel_samples(self.pair["owner"])

    def stop(self):
        with self.lock:
            self._disconnect()
            self.lease = 0
        self.server.shutdown()
        self.server.server_close()

    def log(self, name, status):
        self.logs.appendleft(dict(time=time.strftime("%H:%M:%S"), tool=name, status=status))

    def _status(self):
        p = self.pair
        problem = self.problem
        if p and not p["paused"] and self.lease <= time.time():
            problem = "请在 WAMX 检查激活或试用状态"
        state = ("error" if problem else "unpaired" if not p else "paused" if p["paused"]
                 else "connected" if self.connections else "offline" if p.get("seen") else "waiting")
        return dict(state=state, paired=bool(p), permissions=p.get("permissions", ["read"]),
                    roots=p.get("roots", []), logs=list(self.logs), error=problem)

    def _save(self, value):
        try:
            _install(self.path, content=encode(value))
        except OSError:
            if self.pair:
                self.pair["paused"] = True
                self._disconnect()
            self.problem = "无法保存授权，已停止本次访问。请检查磁盘，在重启前重新撤销"
            raise ValueError(self.problem) from None
        self.pair = value

    def _ctx(self):
        return dict(owner=self.pair["owner"], roots=list(self.pair["roots"]),
                    permissions=set(self.pair["permissions"]))

    def _authorized(self):
        return bool(self.pair and not self.pair["paused"] and self.lease > time.time()
                    and self.pair["library"] == _library_id())

    def manage(self, action, payload):
        with self.lock:
            if not isinstance(payload, dict):
                raise ValueError("参数无效")
            if action == "license":
                self.lease = int(payload["until"])
                if self.lease <= time.time():
                    self._disconnect()
                return {}
            if action == "status":
                return self._status()
            if action == "revoke":
                self._disconnect()
                self._save({})
                self.problem = ""
                self.log("撤销授权", "成功")
                return self._status()
            if self.lease <= time.time() and action != "pause":
                raise ValueError("请先在 WAMX 检查激活或试用状态")
            if action == "pair":
                if self.pair:
                    raise ValueError("已经配对，若需更换配置请先撤销")
                settings = _validate(payload, self.folder)
                self.problem = ""
                self._refresh_binary()
                self._save(dict(settings, owner=secrets.token_hex(16), secret=secrets.token_hex(32),
                                paused=False, library=_library_id(True)))
                self.log("本机授权", "成功")
            if not self.pair:
                raise ValueError("请先配对")
            if action in ("pair", "config"):
                if action == "config":
                    self.problem = ""
                    self._refresh_binary()
                if self.problem:
                    raise ValueError(self.problem)
                launch = dict(command=str(self.binary), args=["--wamx-mcp"],
                              env={"WAMX_AGENT_TOKEN": self.pair["secret"]})
                return dict(self._status(), config=json.dumps({"mcpServers": {"WAMX": launch}},
                                                              ensure_ascii=False, indent=2))
            if action in ("save", "pause", "resume"):
                settings = _validate(payload, self.folder) if action == "save" else dict(paused=action == "pause")
                self._disconnect()
                self._save(dict(self.pair, **settings))
                self.log({"save": "修改权限", "pause": "暂停", "resume": "恢复"}[action], "成功，请在 Vora 重连")
                return self._status()
            if action in ("drafts", "draft_save", "plan_preview", "task_submit"):
                if not self._authorized():
                    raise ValueError("请先恢复连接授权")
                # A separate interactive review, never a write into the open task form.
                ctx = self._ctx()
                ctx["permissions"] = {"read", "edit", "render"}
                if action in ("draft_save", "task_submit"):
                    key = hashlib.sha256(encode([action, payload]).encode()).hexdigest()
                    payload = dict(payload, request_id="manual-" + key)
                return self.dispatcher.execute(action, payload, ctx)[0]
            raise ValueError("未知管理操作")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 24

    def __init__(self, *args):
        self.capacity = threading.BoundedSemaphore(24)
        super().__init__(*args)

    def process_request(self, request, address):
        if not self.capacity.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.capacity.release()


class _Handler(socketserver.BaseRequestHandler):
    def _read(self, size):
        buf = bytearray()
        while len(buf) < size:
            data = self.request.recv(size - len(buf))
            if not data:
                raise EOFError
            buf.extend(data)
        return bytes(buf)

    def handle(self):
        c = self.server.connector
        try:
            self.request.settimeout(5)
            hello = self._read(33)
            admin = hello[:1] == b"A"
            with c.lock:
                if not admin and (hello[:1] != b"M" or not c._authorized()):
                    return
                secret = (c.admin if admin else c.pair["secret"]).encode()
                generation = c.generation
            nonce = secrets.token_bytes(32)
            self.request.sendall(nonce + hmac.digest(secret, hello + nonce, "sha256"))
            key = hmac.digest(secret, b"session" + hello + nonce, "sha256")
            initialized = False
            seq = 0
            while True:
                self.request.settimeout(None if initialized else 5)
                header = self._read(36)
                size = int.from_bytes(header[:4], "big")
                if not 0 < size <= MAX_REQUEST:
                    return
                self.request.settimeout(8)
                body = self._read(size)
                seq += 1
                count = seq.to_bytes(8, "big")
                if not hmac.compare_digest(header[4:], hmac.digest(key, b"Q" + count + body, "sha256")):
                    return
                with c.lock:
                    if not admin and (generation != c.generation or not c._authorized()):
                        return
                    try:
                        req = json.loads(body)
                        if admin:
                            result = c.manage(req["action"], req["payload"])
                        else:
                            result = c.dispatcher.respond(req, c._ctx(), c.log, initialized)
                            if result and "result" in result and req.get("method") == "initialize":
                                initialized = True
                                c.connections.add(self.request)
                                if not c.pair.get("seen"):
                                    c._save(dict(c.pair, seen=True))
                        reply = encode(result).encode() if result is not None else b""
                    except Exception as exc:
                        if admin:
                            reply = encode({"error_message": error(exc)[1]}).encode()
                        else:
                            reply = b'{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Invalid request"}}'
                if len(reply) > 2 * 1024 * 1024:
                    return
                tag = hmac.digest(key, b"R" + count + reply, "sha256")
                self.request.sendall(len(reply).to_bytes(4, "big") + tag + reply)
                if admin:
                    return
        except (EOFError, OSError):
            pass
        finally:
            with c.lock:
                c.connections.discard(self.request)


def start_desktop():
    admin = os.environ.pop("WAMX_AGENT_ADMIN", "")
    exe = os.environ.pop("WAMX_AGENT_EXE", "")
    path = os.environ.pop("WAMX_AGENT_PATH", "")
    if not all((admin, exe, path)):
        return
    try:
        service = Connector(Path(path), Path(exe), admin)
        service.start()
        parent = os.getppid()

        def watchdog():
            while True:
                time.sleep(1)
                if os.name == "posix" and (parent <= 1 or os.getppid() != parent):
                    service.stop()
                    return
                with service.lock:
                    if service.lease and service.lease <= time.time():
                        service.lease = 0
                        service._disconnect()

        threading.Thread(target=watchdog, daemon=True, name="wamx-agent-watch").start()
    except Exception as exc:
        print("Vora Agent 连接服务不可用", type(exc).__name__)
