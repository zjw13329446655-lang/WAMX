"""v0.9.2 Margin 授权 · 壳层真实链路验收（debug 壳 + 本地假授权服务，不联网）。

检查：debug 壳启动 → 拉起 sidecar → 页面加载 → 页面调 `license_status`（Tauri IPC/ACL 真链路）
      → 壳里 SDK 访问本地假授权服务（返回 503）→ 判为 Unlicensed → 壳日志出现 `[license]` 行
      → 冒烟自动退出、sidecar 清理。

为什么用 debug 壳：发布版（release）按设计忽略 `WAMX_LICENSE_*` 环境变量，无法指向本地假服务；
debug 壳才允许用 `WAMX_LICENSE_SERVER` / `WAMX_LICENSE_DATA_DIR` 联调（与 licensing.rs 一致）。

用法：.venv/bin/python work/audit/verify_license_shell.py
"""
from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "license-shell"
PY = sys.executable
TOOLCHAIN = ROOT / "work" / ".toolchain"
TARGET = ROOT / "desktop" / "tauri" / "src-tauri" / "target" / "debug" / "wamx-shell"
RESULTS: list[tuple[bool, str, str]] = []


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def free_port_after(port: int, timeout: float = 15.0) -> bool:
    """端口无监听即视为已释放（用 connect 判断，避免 TIME_WAIT 下 bind 误判）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                time.sleep(0.2)
                continue
        except OSError:
            return True
    return False


class FakeLicense(http.server.BaseHTTPRequestHandler):
    """任何 POST 都回 503（SDK 视为连不上 → 走离线/未授权分支，不真正调用 Margin）。"""

    def do_POST(self):  # noqa: N802
        self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"code":25005,"message":"fake unavailable"}')

    def log_message(self, *args):
        pass


def ensure_debug_shell() -> bool:
    if TARGET.is_file():
        return True
    print("  构建 debug 壳（cargo build）…")
    env = dict(os.environ)
    env["RUSTUP_HOME"] = str(TOOLCHAIN / "rustup")
    env["CARGO_HOME"] = str(TOOLCHAIN / "cargo")
    env["PATH"] = str(TOOLCHAIN / "cargo" / "bin") + ":" + env.get("PATH", "")
    r = subprocess.run(["cargo", "build"], cwd=str(ROOT / "desktop" / "tauri" / "src-tauri"),
                       capture_output=True, text=True, env=env)
    if r.returncode != 0:
        print((r.stderr or r.stdout)[-1500:])
    return TARGET.is_file()


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    print("[A] 真实 IPC 链路：页面 license_status → 壳 SDK → 本地假授权服务(503) → 门禁")
    if not ensure_debug_shell():
        print("SKIP debug 壳构建失败")
        return 1

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeLicense)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fake_url = f"http://127.0.0.1:{srv.server_address[1]}"

    tmp = Path(tempfile.mkdtemp(prefix="lic-shell-", dir=str(CACHE)))
    port = free_port()
    env = dict(os.environ)
    env.update({
        "WAMX_SHELL_SMOKE": "1",
        "WAMX_DATA_ROOT": str(tmp / "data"),
        "WAMX_PORT": str(port),
        "WAMX_DEV_PYTHON": PY,
        "WAMX_DEV_ROOT": str(ROOT),
        "QCMIX_LIBRARY_DIR": str(tmp / "library"),
        "QCMIX_OUTPUT_DIR": str(tmp / "output"),
        # 仅 debug 生效：指向本地假服务，避免真联网/消耗真实试用
        "WAMX_LICENSE_SERVER": fake_url,
        "WAMX_LICENSE_DATA_DIR": str(tmp / "license-data"),
    })
    log_path = tmp / "shell.log"
    handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen([str(TARGET)], cwd=str(ROOT), env=env,
                            stdout=handle, stderr=subprocess.STDOUT)
    try:
        code = proc.wait(timeout=180)
        text = log_path.read_text(errors="replace")
        check("壳正常退出（冒烟 exit=0）", code == 0, f"exit={code}")
        check("页面真实加载完成", "页面加载完成: http://127.0.0.1" in text)
        check("授权模块初始化（SDK 配置可解析）", "[license] 授权模块就绪" in text)
        check("启动校验走通（页面 → IPC → 壳 SDK）", "[license] 启动校验：" in text,
              next((l for l in text.splitlines() if "启动校验" in l), ""))
        check("假服务 503 被当作未授权（不崩溃）", "unlicensed（" in text,
              next((l for l in text.splitlines() if "unlicensed" in l), ""))
        check("sidecar 已清理、端口释放", free_port_after(port), f"port={port}")
        # 冒烟状态文件（壳写 <data_root>/logs/shell-smoke.json）
        smoke = tmp / "data" / "logs" / "shell-smoke.json"
        check("冒烟状态文件存在且 page_loaded=true",
              smoke.is_file() and json.loads(smoke.read_text()).get("page_loaded") is True,
              str(smoke))
    finally:
        if proc.poll() is None:
            proc.kill()
        try:
            handle.close()
        except Exception:
            pass
        srv.shutdown()
        srv.server_close()

    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
