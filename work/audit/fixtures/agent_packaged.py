"""离线检查已装程序的实际 stdio 及随包服务，不依赖 Vora 或源码包。

在新建的临时资料库内充当测试管理客户端。短期授权是隔离测试夹具，
不连接激活服务，不读取用户资料，不代表真实用户完成了授权或配对。
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time


def require(cond, message):
    if not cond:
        raise RuntimeError(message)


def _read(sock, size):
    buf = bytearray()
    while len(buf) < size:
        body = sock.recv(size - len(buf))
        require(body, "连接器提前断开")
        buf.extend(body)
    return bytes(buf)


def admin(folder, secret, action, payload=None):
    """单次管理请求。只使用调用方为这轮独立服务生成的内存密钥。"""
    port = int((Path(folder) / "port").read_text("utf-8"))
    with socket.create_connection(("127.0.0.1", port), timeout=15) as sock:
        hello = b"A" + secrets.token_bytes(32)
        sock.sendall(hello)
        nonce, proof = _read(sock, 32), _read(sock, 32)
        key = secret.encode("ascii")
        require(hmac.compare_digest(proof, hmac.digest(key, hello + nonce, "sha256")), "服务端身份校验失败")
        session = hmac.digest(key, b"session" + hello + nonce, "sha256")
        data = json.dumps(dict(action=action, payload=payload or {}), ensure_ascii=False).encode()
        seq = (1).to_bytes(8, "big")
        tag = hmac.digest(session, b"Q" + seq + data, "sha256")
        sock.sendall(len(data).to_bytes(4, "big") + tag + data)
        size = int.from_bytes(_read(sock, 4), "big")
        require(0 < size <= 2 * 1024 * 1024, "管理回执大小错误")
        tag, reply = _read(sock, 32), _read(sock, size)
        require(hmac.compare_digest(tag, hmac.digest(session, b"R" + seq + reply, "sha256")), "无效管理回执")
        return json.loads(reply)


def _environment(data):
    clean = {k: v for k, v in os.environ.items()
             if not k.startswith(("QCMIX_", "WAMX_", "PYTHON", "FONTCONFIG_", "GH_", "GITHUB_", "ACTIONS_"))}
    return dict(clean, WAMX_UPDATE_DISABLE="1", WAMX_SKIP_SINGLE_INSTANCE="1", HF_HUB_OFFLINE="1",
                WAMX_DATA_ROOT=str(data), QCMIX_DATA_ROOT=str(data), QCMIX_LIBRARY_DIR=str(data / "library"),
                QCMIX_OUTPUT_DIR=str(data / "output"), WEBVIEW2_USER_DATA_FOLDER=str(data / "wv2"))


def _api(port, path):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
        conn.request("GET", "/api/" + path)
        response = conn.getresponse()
        require(response.status == 200, "随包服务不可用")
        return json.loads(response.read())["data"]


@contextmanager
def _server(exe, resources, data, private, version, commit):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    server = resources / "server" / ("wamx-server.exe" if os.name == "nt" else "wamx-server")
    env = dict(_environment(data), WAMX_SIDECAR="1", QCMIX_PORT=str(port), QCMIX_PROJECT_ROOT=str(resources),
               WAMX_AGENT_ADMIN=key, WAMX_AGENT_PATH=str(private), WAMX_AGENT_EXE=str(exe))
    proc = subprocess.Popen([server], cwd=resources, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 90
        while True:
            require(proc.poll() is None and time.monotonic() < deadline, "隔离服务启动失败或超时")
            try:
                info = _api(port, "version")
                break
            except (OSError, http.client.HTTPException):
                time.sleep(.2)
        require(info["version"] == version and info["build_commit"] == commit, "连接器测试的构建身份不符")
        require(Path(_api(port, "library/info")["root"]).resolve() == data / "library", "未指向全新临时库")
        yield lambda action, payload=None: admin(private, key, action, payload)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=15)


def _relay(binary, data, token, messages, *, denied=False):
    env = _environment(data)
    if token:
        env["WAMX_AGENT_TOKEN"] = token
    wire = b"".join(json.dumps(dict(jsonrpc="2.0", **msg)).encode() + b"\n" for msg in messages)
    result = subprocess.run([binary, "--wamx-mcp"], input=wire, cwd=data, env=env,
                            capture_output=True, timeout=45)
    if token:
        require(token.encode() not in result.stdout + result.stderr, "stdio 泄露测试凭据")
    if denied:
        require(result.returncode == 1 and not result.stdout, "未拒绝无效的 MCP 会话")
        return
    require(result.returncode == 0, "随包连接器启动失败")
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    require([r["id"] for r in replies] == [m["id"] for m in messages if "id" in m], "stdio 回执编号不符")
    require(all(r.get("jsonrpc") == "2.0" and "result" in r for r in replies), "协议回执异常")
    return [r["result"] for r in replies]


def _sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _exercise(exe, resources, data, version, commit):
    private = data / "中文 空格" / "Agent-v1"
    init = [dict(id=1, method="initialize", params=dict(protocolVersion="2025-11-25",
                  capabilities={}, clientInfo=dict(name="WAMX offline package test", version="1"))),
            dict(method="notifications/initialized")]
    discover = dict(id=2, method="tools/list")
    overview = dict(id=3, method="tools/call", params=dict(name="library_overview", arguments={}))
    create = dict(id=4, method="tools/call", params=dict(name="collection_edit", arguments=dict(
        request_id="package-fixture", action="create", kind="folder", name="临时测试")))
    _relay(exe, data, None, init, denied=True)
    with _server(exe, resources, data, private, version, commit) as manage:
        require(manage("status")["state"] == "unpaired", "初始状态应未配对")
        require("error_message" in manage("pair", {"permissions": ["read"]}), "未获授权时不应配对")
        manage("license", {"until": int(time.time()) + 300})
        paired = manage("pair", {"permissions": ["read"]})
        require(paired["state"] == "waiting", "测试配对未进入等待状态")
        config = json.loads(paired["config"])["mcpServers"]["WAMX"]
        binary = Path(config["command"])
        require(binary.resolve(strict=True).parent == private and not binary.is_symlink()
                and config["args"] == ["--wamx-mcp"] and _sha(binary) == _sha(exe), "连接器不来自本次安装")
        token = config["env"]["WAMX_AGENT_TOKEN"]
        _relay(binary, data, secrets.token_hex(32), init, denied=True)
        hello, tools, counts, blocked = _relay(binary, data, token, [*init, discover, overview, create])
        require(hello["serverInfo"]["version"] == version and hello["protocolVersion"] == "2025-11-25",
                "MCP 版本不符")
        names = {t["name"] for t in tools["tools"]}
        require("library_overview" in names and "collection_edit" not in names, "只读权限未生效")
        require(json.loads(counts["content"][0]["text"])["counts"]["folders"] == 0
                and blocked["isError"] and json.loads(blocked["content"][0]["text"])["code"] == 403,
                "只读调用或越权拦截失败")
        manage("save", {"permissions": ["read", "organize"]})
        _, created = _relay(binary, data, token, [*init, create])
        require(not created["isError"], "授权后未能写入临时库")
        require(manage("pause")["state"] == "paused", "无法暂停")
        _relay(binary, data, token, init, denied=True)
        manage("resume")
    # 同一测试库重启后，测试许可须重新取得，Vora 配置和写入幂等性应继续有效。
    with _server(exe, resources, data, private, version, commit) as manage:
        _relay(binary, data, token, init, denied=True)
        manage("license", {"until": int(time.time()) + 300})
        _, repeated, counts = _relay(binary, data, token, [*init, create, overview])
        require(created == repeated and json.loads(counts["content"][0]["text"])["counts"]["folders"] == 1,
                "重启丢失配对或同一 request_id 重复写入")
        require(manage("revoke")["state"] == "unpaired", "无法撤销")
        _relay(binary, data, token, init, denied=True)
    result = dict(version=version, commit=commit, sha256=_sha(exe), fixture="isolated temporary license",
                  checks=["stdio", "tools", "permissions", "pause", "restart", "idempotency", "revoke"])
    print("PASS packaged MCP (offline fixture only)", json.dumps(result), flush=True)
    return result


def run(app, data, version, commit):
    app = Path(app).resolve(strict=True)
    data = Path(data).resolve()
    data.mkdir(mode=0o700)
    resources = app if os.name == "nt" else app / "Contents/Resources"
    exe = app / ("WAMX.exe" if os.name == "nt" else "Contents/MacOS/WAMX")
    return _exercise(exe, resources, data, version, commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("version")
    parser.add_argument("commit")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="wamx-packaged-agent-") as tmp:
        run(args.app, Path(tmp) / "isolated", args.version, args.commit)
