"""v0.9.5 W1 · 首次启动引导验收（Playwright，fake 授权，不联网）。

覆盖：
  [A] 浏览器/开发形态（无 ?shell=tauri）不显示引导（不干扰开发与既有 UI 验收）
  [B] 桌面客户端首次启动（?shell=tauri + localStorage 空）→ 引导浮层出现、主界面 inert
  [C] 点「开始使用」→ 引导关闭、写 localStorage 标记
  [D] 刷新后不再出现（记忆生效）
  [E] 清掉标记后再次出现（可重放）
  [F] 无 console / pageerror；截图 work/ui-shots/v0.9.5/onboarding.png

用法：.venv/bin/python work/audit/verify_onboarding.py
临时端口 + 临时库，不碰 8765 / 真实 library。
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
CACHE = ROOT / "work" / ".cache" / "onboarding"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v0.9.5"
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

INIT = r"""
// v0.9.5 W1：引导只在真 Tauri 壳显示（data-shell=tauri + __TAURI__ IPC），测试里补一个 fake
window.__TAURI__ = { core: { invoke: () => Promise.resolve(null) } };
window.__WAMX_LICENSE_FAKE__ = {
  status: () => ({status: 'licensed', ends_at: null, reason: null, detail: null}),
  activate: () => ({ok: true, seats: 1, failure: null, manage_url: null}),
  meta: () => ({device_name: '测试机', trial_days: 1, last_code: null, checks_online: false}),
};
"""


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    return port


def start_server() -> subprocess.Popen:
    lib = CACHE / "library"; out = CACHE / "output"
    lib.mkdir(parents=True, exist_ok=True); out.mkdir(parents=True, exist_ok=True)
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


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    proc = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 800}, device_scale_factor=2)
            errors: list[str] = []

            # A. 浏览器形态不显示
            print("[A] 浏览器/开发形态不显示引导")
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script(INIT)
            page.goto(BASE + "/", wait_until="domcontentloaded")
            page.wait_for_timeout(1200)
            check("浏览器形态无引导", page.locator(".onboard-modal").count() == 0)
            page.close()

            # B. 桌面形态首次显示
            print("[B] 桌面客户端首次启动显示引导")
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script(INIT)
            page.goto(BASE + "/?shell=tauri", wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            gone_before = page.evaluate("() => localStorage.getItem('wamx-onboarded-v1')")
            if gone_before:
                page.evaluate("() => localStorage.removeItem('wamx-onboarded-v1')")
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(1500)
            gate = page.locator(".onboard-modal")
            check("首次出现引导浮层", gate.is_visible())
            check("标题 = 欢迎使用 WAMX", page.locator(".onboard-title").inner_text().strip() == "欢迎使用 WAMX")
            body = page.locator(".onboard-card").inner_text()
            check("含三步说明", "素材库" in body and "框架库" in body and "任务后台" in body, body.replace("\n", " ")[:80])
            inert = page.eval_on_selector(".app-shell", "el => !!el && el.inert === true")
            check("主界面 inert", inert)
            check("有「开始使用」按钮", page.get_by_role("button", name="开始使用").count() == 1)
            page.screenshot(path=str(SHOTS / "onboarding.png"))

            # C. 点开始使用 → 关闭 + 记忆
            print("[C] 点「开始使用」关闭并记忆")
            page.get_by_role("button", name="开始使用").click()
            page.wait_for_timeout(400)
            check("点击后引导消失", page.locator(".onboard-modal").count() == 0)
            flag = page.evaluate("() => localStorage.getItem('wamx-onboarded-v1')")
            check("写入 localStorage 标记", flag == "1", str(flag))

            # D. 刷新不再出现
            print("[D] 刷新后不再出现")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            check("刷新后不出现引导", page.locator(".onboard-modal").count() == 0)

            # E. 清标记后可重放
            print("[E] 清标记后再次出现")
            page.evaluate("() => localStorage.removeItem('wamx-onboarded-v1')")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            check("清标记后重新出现", page.locator(".onboard-modal").is_visible())
            check("无 console 错误", not errors, str(errors)[:160])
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
