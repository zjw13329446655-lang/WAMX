"""Isolated connector protocol. No private credential, HTTP route or model account."""
import hashlib
import hmac
import json
import gc
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


class Peer:
    def __init__(self, c, secret, role=b"M"):
        self.sock = socket.create_connection(c.server.server_address, 3)
        self.stream = self.sock.makefile("rb")
        hello = role + secrets.token_bytes(32)
        self.sock.sendall(hello)
        reply = self.stream.read(64)
        if len(reply) != 64:
            self.close()
            raise EOFError
        self.auth = hmac.compare_digest(reply[32:], hmac.digest(secret.encode(), hello + reply[:32], "sha256"))
        self.key = hmac.digest(secret.encode(), b"session" + hello + reply[:32], "sha256")
        self.seq = 0

    def call(self, method, **params):
        self.seq += 1
        count = self.seq.to_bytes(8, "big")
        data = json.dumps(dict(jsonrpc="2.0", method=method, id=self.seq, params=params)).encode()
        tag = hmac.digest(self.key, b"Q" + count + data, "sha256")
        self.last = len(data).to_bytes(4, "big") + tag + data
        self.sock.sendall(self.last)
        header = self.stream.read(36)
        if not header:
            raise EOFError
        body = self.stream.read(int.from_bytes(header[:4], "big"))
        assert hmac.compare_digest(header[4:], hmac.digest(self.key, b"R" + count + body, "sha256"))
        return json.loads(body)

    def tool(self, op, **args):
        r = self.call("tools/call", name=op, arguments=args)["result"]
        return json.loads(r["content"][0]["text"])

    def close(self):
        self.stream.close()
        self.sock.close()


def denied(fn, *args):
    try:
        fn(*args)
    except (ConnectionError, EOFError, ValueError):
        return
    raise AssertionError("expected rejection")


def run(root):
    os.environ.update(QCMIX_DATA_ROOT=str(root), QCMIX_LIBRARY_DIR=str(root / "library"),
                      QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_UPDATE_DISABLE="1")
    from qcmix import agent, db, library
    from qcmix.api import app
    db.init_db()
    library.migrate()
    db.set_schema_version()
    assert not any("agent" in r.path for r in app.routes if hasattr(r, "path"))
    admin = secrets.token_hex(32)
    controls = dict(permissions=["read", "organize"], roots=[])
    first_id = None
    for index in range(2):
        c = agent.Connector(root / "中文 空格", Path(__file__), admin)
        c.start()
        try:
            denied(c.manage, "pair", controls)
            c.manage("license", {"until": int(time.time()) + 60})
            if not index:
                assert c.manage("status", {})["state"] == "unpaired"
                denied(c.manage, "pair", {"permissions": ["read", "import"], "roots": [str(root)]})
                config = c.manage("pair", controls)
                assert config["state"] == "waiting"
                secret = json.loads(config["config"])["mcpServers"]["WAMX"]["env"]["WAMX_AGENT_TOKEN"]
                if os.name != "nt":
                    assert c.path.stat().st_mode & 0o077 == 0
            assert "config" not in c.manage("status", {})
            for wrong, role in [(secret, b"A"), (admin, b"M"), (secrets.token_hex(32), b"M")]:
                bad = Peer(c, wrong, role)
                assert not bad.auth
                denied(bad.call, "initialize")
                bad.close()
            a, b = Peer(c, secret), Peer(c, secret)
            for peer in (a, b):
                assert peer.auth and peer.call("tools/list")["error"]["code"] == -32002
                assert peer.call("initialize")["result"]["serverInfo"]["name"] == "WAMX"
                listed = {s["name"]: s for s in peer.call("tools/list")["result"]["tools"]}
                assert "media_original" not in listed and "task_submit" not in listed
                assert "request_id" in listed["collection_edit"]["inputSchema"]["required"]
                assert peer.tool("media_original", media_id=1)["code"] == 403
                assert peer.tool("task_submit", request_id="no", plan_id="a"*32)["code"] == 403
                assert peer.tool("collection_edit")["code"] == 400
                data = peer.tool("collection_edit", kind="folder", action="create",
                                 request_id="same", name="去重测试")
                assert data.get("id"), data
                first_id = first_id or data["id"]
                assert first_id == data["id"]
                assert peer.tool("collection_edit", kind="folder", action="create",
                                 request_id="same", name="其他")["code"] == 409
            assert c.manage("status", {})["state"] == "connected"
            assert secret not in json.dumps(c.manage("status", {}))
            a.sock.sendall(a.last)
            assert not a.stream.read(1)
            a.close()
            if not index:
                c.manage("pause", {})
                denied(b.call, "ping")
                denied(Peer, c, secret)
                c.manage("resume", {})
            else:
                c.manage("save", dict(permissions=["read"]))
                denied(b.call, "ping")
                link = Peer(c, secret)
                link.call("initialize")
                assert link.tool("collection_edit", request_id="same")["code"] == 403
                c.manage("license", {"until": 0})
                denied(link.call, "ping")
                link.close()
                c.manage("revoke", {})
                c.manage("license", {"until": int(time.time()) + 60})
                denied(Peer, c, secret)
                c.manage("pair", controls)
                old = Peer(c, secret)
                assert not old.auth
                old.close()
            b.close()
        finally:
            c.stop()
    print("PASS independent roles, authentication, replay, revocation, license, reconnect and persistent idempotency")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp).resolve())
        gc.collect()
