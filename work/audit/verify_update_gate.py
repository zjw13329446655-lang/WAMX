"""v0.9.5 · 更新 UX 验收（应用内自更新进度卡 / 可选浮层 / 失败兜底 / 原生弹窗回退）。

覆盖：
  [A] 强制 + 自更新：全屏进度卡（主界面 inert、无关闭/无稍后）→ 点「立即更新」→
      下载进度（42% → 100%）→ 校验 → 调 apply_update → 安装态 → 调 quit_app
  [B] 强制 + 不支持自更新（macOS / probe）：保留「去下载」→ 调 show_update_dialog(mandatory=true)
  [C] 可选 + 自更新：浮层「立即更新 / 稍后」；「稍后」写 localStorage；「立即更新」转成进度卡
  [D] 失败：下载报错 → 失败态 + 「重试更新 / 打开下载页」；重试重新发起下载；下载页走原生弹窗
  [E] 断网 / 无更新：不阻塞、无进度卡
  [F] 无 console / pageerror
  [G] 源码/ACL 守卫：apply_update 命令、helper 脚本关键步骤、下载/取消 API

用法：.venv/bin/python work/audit/verify_update_gate.py
临时端口 + 临时库，不碰 8765 / 真实 library；截图在 work/ui-shots/v0.9.5/。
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
CACHE = ROOT / "work" / ".cache" / "update-gate"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v0.9.5"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
BASE = ""
PROGRAM = b"PK\x03\x04fake-program-zip-for-ui-test" * 1000


def code_version() -> str:
    sys.path.insert(0, str(BACKEND))
    from qcmix.version import __version__
    return __version__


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
window.__WAMX_APPLY_ARGS__ = [];
window.__TAURI__ = { core: { invoke: function (cmd, args) {
  window.__WAMX_TAURI_CALLS__.push({cmd: cmd, args: args || null});
  if (cmd === 'apply_update' && args) {
    window.__WAMX_APPLY_ARGS__.push(args);
    if (window.__WAMX_HOLD_HELPER__) {
      return new Promise((resolve, reject) => {window.__failHelper = () => reject('助手未就绪');});
    }
  }
  return Promise.resolve("ok");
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
        "status": "up_to_date", "reason": "", "current": code_version(), "channel": "stable",
        "latest": code_version(), "notes": "", "published_at": "", "download_url": "",
        "sha256": "", "size": 0, "mandatory": False, "checked_at": "2026-12-14T10:00:00+08:00",
        "cached": False, "program_url": "", "program_sha256": "", "program_size": 0,
        "program_name": "", "can_self_update": False,
    }
    base.update(over)
    return {"ok": True, "data": base}


def payload_self(**over) -> dict:
    p = dict(
        status="update_available", latest="9.9.9", notes="本次更新：修复退出卡顿；应用内自更新。",
        download_url="https://example.com/WAMX-9.9.9-arm64.dmg",
        program_url="https://example.com/wamx-program-9.9.9.zip",
        program_sha256="a" * 64, program_size=40 * 1024 * 1024,
        program_name="wamx-program-9.9.9.zip", can_self_update=True, mandatory=True,
    )
    p.update(over)
    return data(**p)


class Routes:
    """按页面维护下载状态机：前两次轮询 42%，之后 ready。"""

    def __init__(self):
        self.status_calls = 0

    def download(self, route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "data": {
                          "status": "downloading", "percent": 0, "downloaded": 0,
                          "total": 40 * 1024 * 1024, "speed": 0, "path": "", "version": "9.9.9",
                      }}, ensure_ascii=False))

    def status(self, route):
        self.status_calls += 1
        if self.status_calls <= 2:
            body = {"status": "downloading", "percent": 42, "downloaded": 16 * 1024 * 1024,
                    "total": 40 * 1024 * 1024, "speed": 2500000, "path": "", "version": "9.9.9"}
        else:
            body = {"status": "ready", "percent": 100, "downloaded": 40 * 1024 * 1024,
                    "total": 40 * 1024 * 1024, "speed": 0,
                    "path": str(CACHE / "updates" / "wamx-program-9.9.9.zip"), "version": "9.9.9"}
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "data": body}, ensure_ascii=False))

    def error(self, route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "data": {
                          "status": "error", "error": "下载中断：网络连接在 62% 处断开",
                          "percent": 62, "downloaded": 0, "total": 40 * 1024 * 1024,
                          "path": "", "version": "9.9.9",
                      }}, ensure_ascii=False))


def open_page(ctx, payload, routes: Routes | None = None, query: str = "?shell=tauri&probe=1"):
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/update/check*", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(payload, ensure_ascii=False)))
    r = routes or Routes()
    page.route("**/api/update/download", lambda route: r.download(route))
    page.route("**/api/update/download/status", lambda route: r.status(route))
    page.route("**/api/update/download/cancel", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"ok": True, "data": {"status": "cancelled"}})))
    page.add_init_script(INIT_SCRIPT)
    page.goto(BASE + "/" + query, wait_until="domcontentloaded")
    page.wait_for_timeout(700)
    page._wamx_errors = errors  # type: ignore[attr-defined]
    return page


def calls(page) -> list[dict]:
    return page.evaluate("() => window.__WAMX_TAURI_CALLS__ || []")


def test_manual_checks(browser) -> None:
    """模拟桌面 IPC 和已验签的结果，不访问更新源或真实授权服务。"""
    print("[F] 标题带、设置与到期门禁的主动检查")
    ctx = browser.new_context(viewport={"width": 1024, "height": 700},
                              color_scheme="dark", reduced_motion="reduce")
    for expired in (False, True):
        page = ctx.new_page()
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        license_state = ({"status": "unlicensed", "reason": "trial_ended"} if expired else
                         {"status": "licensed", "seats": 3, "offline_until": 1859999999})
        page.add_init_script(INIT_SCRIPT + """
            window.__WAMX_LICENSE_FAKE__.status = () => (%s);
            window.__TAURI__.core.invoke = cmd => Promise.resolve(
                cmd === "show_update_dialog" ? "download" : "ok");
            localStorage.setItem("wamx-update-skip", "9.9.9");
        """ % json.dumps(license_state))
        checks = []

        def respond(route):
            if "force=1" in route.request.url:
                checks.append(route.request.url)
                payload = {
                    1: data(status="offline"),
                    2: payload_self(can_self_update=False, mandatory=False, platform="macos-aarch64"),
                }.get(len(checks), data())
            else:
                payload = data()
            route.fulfill(json=payload)

        page.route("**/api/update/check*", respond)
        page.goto(BASE + "/?shell=tauri&frame=frameless")
        page.locator(".access-update").wait_for()
        if expired:
            check("到期页只保留更新入口", page.locator(".access-license, .app-shell").count() == 0)
            page.locator(".license-code").fill("ABCDE")
            page.locator(".access-update").click()
        else:
            page.locator(".access-license").click()
            account = page.locator(".license-modal")
            check("授权详情来自 SDK", "3 个席位" in account.inner_text() and "可离线使用至" in account.inner_text())
            check("授权详情不回显激活码", account.locator("input").count() == 0)
            page.keyboard.press("Escape")
            page.locator('.rail-btn[aria-label="设置"]').click()
            page.locator(".set-access button").first.click()
            check("从设置查看授权", account.is_visible() and not page.locator("#settingsPop").count())
            page.keyboard.press("Escape")
            page.locator('.rail-btn[aria-label="设置"]').click()
            page.locator(".set-access", has_text="在线热更新").get_by_role("button", name="检查更新").click()
        page.get_by_text("无法连接更新服务", exact=True).wait_for()
        check("主动检查失败可见", len(checks) == 1)
        page.get_by_text("重新检查", exact=True).click()
        page.locator(".update-download").wait_for()
        check("刷新忽略稍后记忆并显示新版标记", page.locator(".access-new").count() == 1)
        page.locator(".update-download").click()
        page.get_by_text("已打开下载页", exact=True).wait_for()
        check("Mac 下载后有 DMG 安装指引", "DMG" in page.locator(".update-card").inner_text())
        page.keyboard.press("Escape")
        page.locator(".access-update").click()
        page.get_by_text("已是最新版本", exact=True).wait_for()
        check("更新至最新时去掉新版标记", not page.locator(".access-new").count())
        page.keyboard.press("Escape")
        if expired:
            check("到期门禁未绕过，原输入仍保留",
                  not page.locator(".app-shell").count() and page.locator(".license-code").input_value() == "ABCDE")
        else:
            check("关闭面板恢复工作台", page.locator(".app-shell").evaluate("el => !el.inert"))
        check("主动检查没有页面异常", not errors, str(errors))
        page.close()
    ctx.close()


def test_boot_recovery(browser) -> None:
    """模拟首次渲染失败后 v-cloak 已移除、工作台仍为空的情况。"""
    ctx = browser.new_context(reduced_motion="reduce")
    try:
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.add_init_script(INIT_SCRIPT)
        page.route("**/api/update/check*", lambda route: route.fulfill(json=data()))
        # 未带版本的旧地址会一直命中坏脚本。新版地址仅在首次加载时模拟失败。
        def blank(route):
            route.fulfill(content_type="application/javascript", body="""
                const root = document.getElementById("app");
                root.removeAttribute("v-cloak");
                root.replaceChildren(document.createComment("render failed"));
            """)

        version = code_version()
        page.route(BASE + "/static/app.js", blank)
        page.route(BASE + "/static/app.js?v=" + version, blank, times=1)
        page.goto(BASE + "/?shell=tauri&glass=brand&frame=frameless&v=" + version)
        retry = page.locator(".boot-fail button")
        retry.wait_for()
        check("渲染空节点时提示重新加载", retry.is_visible())
        retry.click()
        page.locator(".app-shell").wait_for()
        check("刷新后新版工作台、授权入口和窗口按钮可见",
              all(page.locator(s).is_visible() for s in (".app-shell", ".access-tools", "#frameChrome"))
              and not page.locator(".boot-fail").count())
    finally:
        ctx.close()


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    version = code_version()
    print("当前版本：", version)
    proc = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 800}, device_scale_factor=2)

            # ── A 强制 + 自更新：进度卡全流程 ──
            print("[A] 强制更新 + 应用内自更新：进度卡全流程")
            page = open_page(ctx, payload_self())
            page.wait_for_selector(".update-gate", timeout=8000)
            page.wait_for_timeout(300)
            gate = page.locator(".update-gate")
            check("阻塞层出现", gate.is_visible())
            check("标题 = WAMX 需要更新", page.locator(".update-title").inner_text().strip() == "WAMX 需要更新")
            body = page.locator(".update-card").inner_text()
            check("显示当前/最新版本", version in body and "9.9.9" in body, body.replace("\n", " ")[:80])
            check("显示强制说明", "强制更新" in body)
            check("显示更新说明", "修复退出卡顿" in body)
            check("主界面 inert", page.eval_on_selector(".app-shell", "el => !!el && el.inert === true"))
            check("无「稍后」按钮", page.get_by_text("稍后", exact=True).count() == 0)
            cta = page.locator(".update-download").inner_text().strip()
            check("主按钮 = 立即更新（带体积）", cta.startswith("立即更新") and "MB" in cta, cta)
            page.screenshot(path=str(SHOTS / "update-self-available.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)
            check("Esc 关不掉阻塞层", gate.is_visible())

            page.locator(".update-download").click()
            page.wait_for_selector(".upd-bar", timeout=8000)
            page.wait_for_timeout(900)
            check("下载中出现进度条", page.locator(".upd-bar").count() == 1)
            meta = page.locator(".upd-meta").inner_text()
            check("进度/大小/速度显示", "%" in meta and "MB" in meta, meta.replace("\n", " "))
            page.screenshot(path=str(SHOTS / "update-self-downloading.png"))
            # 等状态机走到 ready → apply_update → installing → quit_app
            page.wait_for_timeout(3500)
            apply_args = page.evaluate("() => window.__WAMX_APPLY_ARGS__ || []")
            check("ready 后调用 apply_update", bool(apply_args), str(apply_args)[:140])
            if apply_args:
                a = apply_args[0]
                check("apply_update 参数：zipPath 在 updates 目录",
                      "updates" in str(a.get("zipPath", "")) and str(a.get("zipPath", "")).endswith(".zip"),
                      str(a.get("zipPath"))[:100])
                check("apply_update 参数：version = 9.9.9", str(a.get("version")) == "9.9.9", str(a.get("version")))
            check("安装态文案出现", "正在替换程序文件" in page.locator(".update-card").inner_text(),
                  page.locator(".update-card").inner_text().replace("\n", " ")[:80])
            page.screenshot(path=str(SHOTS / "update-self-installing.png"))
            page.wait_for_timeout(1200)
            cmds = [c.get("cmd") for c in calls(page)]
            check("安装后调用 quit_app 退出", "quit_app" in cmds, str(cmds))
            check("A 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            # 达到 100% 仍必须等待助手确认，助手失败时允许下载完整安装包。
            page = open_page(ctx, payload_self())
            page.wait_for_selector(".update-gate", timeout=8000)
            page.evaluate("window.__WAMX_HOLD_HELPER__ = true")
            page.locator(".update-download").click()
            page.wait_for_function("typeof window.__failHelper === 'function'", timeout=10000)
            page.wait_for_timeout(1200)
            check("助手尚未就绪，主程序不退出", not any(c["cmd"] == "quit_app" for c in calls(page)))
            page.evaluate("window.__failHelper()")
            page.wait_for_timeout(1200)
            check("助手失败，保留窗口和错误说明", "助手未就绪" in page.locator(".update-card").inner_text()
                  and not any(c["cmd"] == "quit_app" for c in calls(page)))
            page.close()

            # ── B 强制 + 不支持自更新（macOS/probe）：原生弹窗回退 ──
            print("[B] 强制 + 不支持自更新：去下载（原生弹窗）")
            page = open_page(ctx, payload_self(can_self_update=False))
            page.wait_for_selector(".update-gate", timeout=8000)
            page.wait_for_timeout(300)
            cta = page.locator(".update-download").inner_text().strip()
            check("主按钮 = 去下载", cta == "去下载", cta)
            page.locator(".update-download").click()
            page.wait_for_timeout(300)
            hits = [c for c in calls(page) if c.get("cmd") == "show_update_dialog"]
            check("点击后调 show_update_dialog", bool(hits), str(hits)[:120])
            check("参数 mandatory=true", bool(hits) and (hits[0].get("args") or {}).get("mandatory") is True)
            check("B 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            # ── C 可选更新：浮层「立即更新 / 稍后」 ──
            print("[C] 可选更新：浮层与「稍后」记忆")
            page = open_page(ctx, payload_self(mandatory=False))
            page.wait_for_selector(".upd-optional", timeout=8000)
            page.wait_for_timeout(300)
            check("可选更新出浮层（不是阻塞门）", page.locator(".upd-optional").count() == 1 and page.locator(".update-gate").count() == 0)
            check("浮层有「稍后」", page.locator(".update-later").count() == 1)
            page.screenshot(path=str(SHOTS / "update-optional.png"))
            page.locator(".update-later").click()
            page.wait_for_timeout(200)
            skip = page.evaluate("() => localStorage.getItem('wamx-update-skip')")
            check("「稍后」写入 localStorage 记忆", skip == "9.9.9", str(skip))
            check("浮层关闭", page.locator(".upd-optional").count() == 0)
            check("C 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            # C2 可选 → 立即更新 → 转成强制进度卡
            print("[C2] 可选更新点「立即更新」→ 转强制进度卡（?update=1 忽略「稍后」记忆）")
            page = open_page(ctx, payload_self(mandatory=False), query="?shell=tauri&probe=1&update=1")
            page.wait_for_selector(".upd-optional", timeout=8000)
            page.locator(".update-download").first.click()
            page.wait_for_timeout(1200)
            check("点立即更新后出现全屏进度卡", page.locator(".update-gate").count() == 1)
            check("浮层消失", page.locator(".upd-optional").count() == 0)
            check("C2 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            print("[C3] 下载和安装前分别核对任务，不打断排队或出片")
            routes = Routes()
            page = open_page(ctx, payload_self(mandatory=False), routes, query="?shell=tauri&probe=1&update=1")
            activity = {"running": 1}
            page.route("**/api/tasks/summary", lambda r: r.fulfill(json={"ok": True, "data": activity}))
            page.locator(".update-download").click()
            notice = page.get_by_text("仍有出片任务未结束", exact=False)
            notice.wait_for(timeout=4000)
            check("队列忙时保留稍后更新选项", page.locator(".update-later").is_visible() and not routes.status_calls)
            activity["running"] = 0
            page.locator(".update-download").click()
            page.locator(".upd-progress").wait_for(timeout=4000)
            activity["running"] = 1
            notice.wait_for(timeout=5500)
            check("下载期间新增任务，阻止安装和自动退出", routes.status_calls >= 3 and not
                  any(c["cmd"] in ("apply_update", "quit_app") for c in calls(page)))
            activity.clear()
            page.locator(".update-download").click()
            page.get_by_text("暂时无法确认出片队列状态", exact=False).wait_for(timeout=4000)
            check("队列状态未知时不触发安装", not page.evaluate("window.__WAMX_APPLY_ARGS__.length"))
            activity["running"] = 0
            page.locator(".update-download").click()
            page.get_by_text("正在替换程序文件", exact=False).wait_for(timeout=5500)
            check("队列清空后可重新更新，仅触发一次安装", page.evaluate("window.__WAMX_APPLY_ARGS__.length") == 1)
            check("C3 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            # ── D 失败：重试 + 打开下载页兜底 ──
            print("[D] 下载失败：失败态 + 重试 + 下载页兜底")

            class FailingRoutes(Routes):
                def status(self, route):
                    self.status_calls += 1
                    if self.status_calls == 1:
                        return Routes.status(self, route)
                    route.fulfill(status=200, content_type="application/json",
                                  body=json.dumps({"ok": True, "data": {
                                      "status": "error",
                                      "error": "下载中断：网络连接在 62% 处断开",
                                      "percent": 62, "downloaded": 0,
                                      "total": 40 * 1024 * 1024, "path": "", "version": "9.9.9",
                                  }}, ensure_ascii=False))

            page = open_page(ctx, payload_self(), routes=FailingRoutes())
            page.wait_for_selector(".update-gate", timeout=8000)
            page.locator(".update-download").click()
            page.wait_for_timeout(2500)
            card = page.locator(".update-card").inner_text()
            check("失败态文案出现", "没有完成" in card, card.replace("\n", " ")[:100])
            check("失败原因显示", "下载中断" in card)
            check("失败态有「重试更新」", page.get_by_text("重试更新", exact=True).count() >= 1)
            check("失败态有「打开下载页」", page.get_by_text("打开下载页", exact=True).count() >= 1)
            page.screenshot(path=str(SHOTS / "update-failed.png"))
            page.get_by_text("打开下载页", exact=True).first.click()
            page.wait_for_timeout(300)
            hits = [c for c in calls(page) if c.get("cmd") == "show_update_dialog"]
            check("打开下载页 → show_update_dialog", bool(hits), str(hits)[:100])
            check("D 场景无 console 错误", not page._wamx_errors, str(page._wamx_errors)[:160])
            page.close()

            # ── E 断网 / 无更新：不阻塞 ──
            print("[E] 断网 / 无更新：不阻塞")
            for name, pl in (("断网", data(status="offline", reason="网络不可用：测试", latest=None)),
                             ("无更新", data())):
                page = open_page(ctx, pl)
                page.wait_for_timeout(1200)
                check(f"{name}：不出现阻塞层", page.locator(".update-gate").count() == 0)
                check(f"{name}：不出现可选浮层", page.locator(".upd-optional").count() == 0)
                page.close()

            test_manual_checks(browser)
            test_boot_recovery(browser)
            browser.close()
    finally:
        proc.kill()

    # ── G 源码/ACL 守卫 ──
    print("[G] 源码 / ACL 守卫")
    root = ROOT / "desktop" / "tauri" / "src-tauri"
    main_src = (root / "src" / "main.rs").read_text(encoding="utf-8")
    build_rs = (root / "build.rs").read_text(encoding="utf-8")
    caps = (root / "capabilities" / "default.json").read_text(encoding="utf-8")
    update_py = (ROOT / "backend" / "qcmix" / "update.py").read_text(encoding="utf-8")
    api_py = (ROOT / "backend" / "qcmix" / "api.py").read_text(encoding="utf-8")
    js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
    check("壳命令 apply_update 存在", "fn apply_update(" in main_src)
    check("apply_update 校验更新包路径在 updates 目录", "更新包路径不合法" in main_src)
    native = (root / "src/windows_update.rs").read_text(encoding="utf-8")
    check("Windows 不再生成 PowerShell 文件", "powershell" not in main_src.lower() and ".ps1" not in native)
    check("助手等待指定进程和明确确认", "WaitForSingleObject" in native and '"COMMIT"' in native)
    check("助手独立预检、回滚和启动确认", "--prepare-windows-update" in native
          and "swap_and_start" in native and "confirm_startup" in native)
    check("build.rs 声明 apply_update", "apply_update" in build_rs)
    check("capabilities 放行 allow-apply-update", "allow-apply-update" in caps)
    check("后端：下载器（进度/校验/取消）", "def start_download(" in update_py and "sha256 校验失败" in update_py)
    check("后端：program 挑选 + can_self_update", "_program_entry" in update_py and "can_self_update" in update_py)
    check("API：下载/进度/取消端点", "/api/update/download" in api_py
          and "/api/update/download/status" in api_py and "/api/update/download/cancel" in api_py)
    check("页面：进度卡状态机（downloading/verifying/installing/failed）",
          "applyDownloadState" in js and "applyReadyUpdate" in js and "updateFailed" in js)

    total = len(RESULTS)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("  FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
