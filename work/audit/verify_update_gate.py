"""v0.9.4 强制更新 · 页面阻塞层验收（Playwright，fake 授权 + 拦截 /api/update/check）。

覆盖：
  [A] mandatory=true：页面出现全屏阻塞层（主界面 inert、无关闭入口、只能「去下载」）
  [B] mandatory=false：不出现阻塞层（只保留原生弹窗提示）
  [C] 断网 / 服务端异常（offline / error）：不出现阻塞层（离线用户不被锁死）
  [D] up_to_date：不出现阻塞层
  [E] 阻塞层交互：Esc 关不掉、无关闭按钮、「去下载」调用壳命令 show_update_dialog(mandatory=true)
  [F] 无 console / pageerror

用法：.venv/bin/python work/audit/verify_update_gate.py
临时端口 + 临时库，不碰 8765 / 真实 library；截图在 work/ui-shots/v0.9.4/。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from qcmix.version import __version__ as CODE_VERSION  # noqa: E402

CACHE = ROOT / "work" / ".cache" / "update-gate"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v0.9.4"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
BASE = ""

SERVER_BOOT = r"""
import os, sys, uvicorn
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""

# 假壳 IPC + 假授权（licensed 才能渲染主界面）
INIT_SCRIPT = r"""
window.__WAMX_LICENSE_FAKE__ = {
  status: () => ({status: 'licensed', ends_at: null, reason: null, detail: null}),
  activate: () => ({ok: true, seats: 1, failure: null, manage_url: null}),
  meta: () => ({device_name: '测试机', trial_days: 1, last_code: null, checks_online: false}),
};
// v0.9.5 W1：先标记「引导已看过」，否则首次启动引导浮层会遮挡要点的按钮
try { localStorage.setItem('wamx-onboarded-v1', '1'); } catch (e) {}
window.__WAMX_TAURI_CALLS__ = [];
window.__TAURI__ = { core: { invoke: function (cmd, args) {
  window.__WAMX_TAURI_CALLS__.push({cmd: cmd, args: args || null});
  return Promise.resolve("dismissed");
} } };
"""


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_server() -> subprocess.Popen:
    lib = CACHE / "library"
    out = CACHE / "output"
    lib.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    port = free_port()
    global BASE
    BASE = f"http://127.0.0.1:{port}"
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_OUTPUT_DIR=str(out),
               QCMIX_BACKEND=str(BACKEND), QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    for _ in range(150):
        try:
            with urllib.request.urlopen(f"{BASE}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("测试服务启动失败")


def data(**over) -> dict:
    base = {
        "status": "up_to_date", "reason": "", "current": CODE_VERSION, "channel": "stable",
        "latest": "0.9.4", "notes": "", "published_at": "", "download_url": "",
        "sha256": "", "size": 0, "mandatory": False, "checked_at": "2026-12-13T20:00:00+08:00",
        "cached": False,
    }
    base.update(over)
    return {"ok": True, "data": base}


MANDATORY = data(status="update_available", latest="0.9.99", notes="强制更新测试：此版本必须更新",
                 download_url="https://example.com/WAMX_0.9.99_x64-setup.exe",
                 sha256="a" * 64, size=1, mandatory=True)
# v0.9.5 平台适配（2026-12-14）：Mac 客户端拿到的下载地址是 .dmg，阻塞层必须原样透传给壳
MANDATORY_MAC = data(status="update_available", latest="0.9.99", notes="Mac 强制更新测试",
                     download_url="https://example.com/WAMX-0.9.99-arm64.dmg",
                     sha256="b" * 64, size=2, mandatory=True)
OPTIONAL = data(status="update_available", latest="0.9.99", notes="可选更新",
                download_url="https://example.com/WAMX_0.9.99_x64-setup.exe", mandatory=False)
OFFLINE = data(status="offline", reason="网络不可用：测试", latest=None, download_url="")


def open_page(ctx, payload) -> object:
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/update/check*", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(payload, ensure_ascii=False)))
    page.add_init_script(INIT_SCRIPT)
    page.goto(BASE + "/?shell=tauri&probe=1", wait_until="domcontentloaded")
    page.wait_for_timeout(600)
    page._wamx_errors = errors  # type: ignore[attr-defined]
    return page


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    proc = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 800}, device_scale_factor=2)

            # ── A 强制更新：阻塞层出现 ──
            print("[A] mandatory=true → 全屏阻塞层")
            page = open_page(ctx, MANDATORY)
            page.wait_for_selector(".update-gate", timeout=8000)
            page.wait_for_timeout(300)
            gate = page.locator(".update-gate")
            check("阻塞层出现", gate.is_visible())
            check("标题 = WAMX 需要更新", page.locator(".update-title").inner_text().strip() == "WAMX 需要更新")
            body = page.locator(".update-card").inner_text()
            check("显示当前/最新版本", CODE_VERSION in body and "0.9.99" in body, body.replace("\n", " ")[:80])
            check("显示强制说明", "更新后才能继续使用" in body)
            check("显示更新说明（notes）", "强制更新测试" in body)
            inert = page.eval_on_selector(".app-shell", "el => !!el && el.inert === true")
            check("主界面 inert（不可操作）", inert)
            check("阻塞层无关闭按钮", page.locator(".update-gate .license-close").count() == 0)
            check("阻塞层无「稍后」按钮", page.get_by_text("稍后", exact=True).count() == 0)
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            check("Esc 关不掉阻塞层", gate.is_visible())
            # 点击「去下载」→ 调用壳命令
            page.get_by_role("button", name="去下载").click()
            page.wait_for_timeout(300)
            calls = page.evaluate("() => window.__WAMX_TAURI_CALLS__ || []")
            hits = [c for c in calls if c.get("cmd") == "show_update_dialog"]
            check("点「去下载」调用壳命令 show_update_dialog", bool(hits), str(calls)[:160])
            args = hits[0].get("args") if hits else {}
            check("命令参数：mandatory=true + 下载 URL 正确",
                  isinstance(args, dict) and args.get("mandatory") is True
                  and args.get("url") == "https://example.com/WAMX_0.9.99_x64-setup.exe", str(args)[:160])
            check("点击后阻塞层仍在（不能绕过）", gate.is_visible())
            check("A 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.screenshot(path=str(SHOTS / "update-gate-light.png"))
            # 深色主题再截一张
            page.evaluate("() => localStorage.setItem('wamx-theme', 'dark')")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector(".update-gate", timeout=8000)
            page.wait_for_timeout(300)
            page.screenshot(path=str(SHOTS / "update-gate-dark.png"))
            page.close()

            # ── A2 平台适配：Mac dmg 下载地址原样透传（不被改写成 .exe） ──
            print("[A2] Mac 平台：阻塞层「去下载」透传 .dmg 地址")
            page = open_page(ctx, MANDATORY_MAC)
            page.wait_for_selector(".update-gate", timeout=8000)
            page.wait_for_timeout(300)
            page.get_by_role("button", name="去下载").click()
            page.wait_for_timeout(300)
            calls = page.evaluate("() => window.__WAMX_TAURI_CALLS__ || []")
            hits = [c for c in calls if c.get("cmd") == "show_update_dialog"]
            args = hits[0].get("args") if hits else {}
            check("Mac 平台：下载 URL 是 .dmg 且未被改写",
                  isinstance(args, dict)
                  and args.get("url") == "https://example.com/WAMX-0.9.99-arm64.dmg",
                  str(args)[:160])
            check("Mac 平台：强制更新阻塞层仍在", page.locator(".update-gate").is_visible())
            check("A2 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            # ── B 可选更新：不阻塞 ──
            print("[B] mandatory=false → 不阻塞")
            page = open_page(ctx, OPTIONAL)
            page.wait_for_timeout(1200)
            check("可选更新不出现阻塞层", page.locator(".update-gate").count() == 0)
            calls = page.evaluate("() => window.__WAMX_TAURI_CALLS__ || []")
            check("可选更新仍走原生弹窗命令",
                  any(c.get("cmd") == "show_update_dialog" for c in calls), str(calls)[:120])
            page.close()

            # ── C 断网/异常：不阻塞 ──
            print("[C] offline → 不阻塞")
            page = open_page(ctx, OFFLINE)
            page.wait_for_timeout(1200)
            check("断网不出现阻塞层", page.locator(".update-gate").count() == 0)
            calls = page.evaluate("() => window.__WAMX_TAURI_CALLS__ || []")
            check("断网不调用弹窗", not any(c.get("cmd") == "show_update_dialog" for c in calls),
                  str(calls)[:120])
            page.close()

            # ── D 无更新：不阻塞 ──
            print("[D] up_to_date → 不阻塞")
            page = open_page(ctx, data())
            page.wait_for_timeout(1200)
            check("无更新不出现阻塞层", page.locator(".update-gate").count() == 0)
            page.close()

            browser.close()
    finally:
        proc.kill()

    total = len(RESULTS)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("  FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
