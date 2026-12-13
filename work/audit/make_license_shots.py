"""v0.9.2 Margin 授权界面截图（work/ui-shots/v4.84/）。

用 fake bridge 渲染各状态（不联网），截图供产品/设计走查：
  门禁激活页（浅/深/1024/错误态）、试用提示胶囊（浅/深）、试用激活浮层（浅/深）、激活成功态。

用法：.venv/bin/python work/audit/make_license_shots.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import verify_license_ui as v  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = ROOT / "work" / "ui-shots" / "v4.84"
THEME_JS = ("try { localStorage.setItem('wamx-theme', %s);"
            " localStorage.setItem('wamx-transparency', 'glass'); } catch (e) {}")
META = {"device_name": "zhoujiawen 的 MacBook Pro", "trial_days": 1,
        "last_code": None, "checks_online": True}


def theme_js(mode: str) -> str:
    return THEME_JS % repr(mode)


def shot(page, name: str) -> None:
    page.screenshot(path=str(SHOTS / name))
    print("  shot", name)


def wait_splash(page) -> None:
    for _ in range(60):
        if page.evaluate("() => { const s = document.querySelector('#splash');"
                         " return !s || getComputedStyle(s).display === 'none'"
                         " || getComputedStyle(s).opacity === '0'; }"):
            return
        time.sleep(0.1)


def open_state(browser, fake_js: str, theme: str = "light", width: int = 1366, height: int = 800):
    init = theme_js(theme) + fake_js
    ctx, page = v.open_page(browser, init_script=init, width=width, height=height)
    return ctx, page


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    server = v.start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            # 1) 启动门禁（激活页）：浅 / 深 / 1024 / 带错误态
            for theme in ("light", "dark"):
                ctx, page = open_state(browser, v.fake_script(
                    status={"status": "unlicensed", "reason": "no_code"},
                    meta={**META, "last_code": None}), theme)
                v.wait_gate(page)
                wait_splash(page)
                shot(page, f"license-gate-1366-{theme}.png")
                ctx.close()

            ctx, page = open_state(browser, v.fake_script(
                status={"status": "unlicensed", "reason": "trial_ended"}, meta=META), "light")
            v.wait_gate(page)
            wait_splash(page)
            shot(page, "license-gate-error-trial-ended-1366-light.png")
            ctx.close()

            ctx, page = open_state(browser, v.fake_script(
                status={"status": "unlicensed", "reason": "invalid_code"},
                meta={**META, "last_code": "ABCDE-FGHJK-MNPQR-STVWX"}, ), "light",
                width=1024, height=700)
            v.wait_gate(page)
            wait_splash(page)
            shot(page, "license-gate-1024-light.png")
            ctx.close()

            # 2) 试用提示胶囊：浅 / 深（剩 23 小时，警示态）
            for theme in ("light", "dark"):
                ctx, page = open_state(browser, v.fake_script(
                    status_raw=v.trial_status(23 * 3600), meta=META), theme)
                v.wait_app(page)
                wait_splash(page)
                shot(page, f"license-trial-pill-1366-{theme}.png")
                ctx.close()

            # 3) 试用浮层：浅 / 深
            for theme in ("light", "dark"):
                ctx, page = open_state(browser, v.fake_script(
                    status_raw=v.trial_status(23 * 3600), meta=META), theme)
                v.wait_app(page)
                wait_splash(page)
                page.locator(".trial-pill").click()
                page.wait_for_selector(".license-modal .license-card", state="visible", timeout=3000)
                page.wait_for_timeout(320)  # 等遮罩/卡片入场动画结束再截图
                shot(page, f"license-trial-overlay-1366-{theme}.png")
                ctx.close()

            # 4) 激活成功态（门禁里）
            ctx, page = open_state(browser, v.fake_script(
                status={"status": "unlicensed", "reason": "no_code"},
                meta=META,
                activate="{ ok: true, seats: 3, failure: null, manage_url: null }"), "light")
            v.wait_gate(page)
            wait_splash(page)
            page.locator(".license-code").fill("abcde-fghjk-mnpqr-stvwx")
            page.locator(".license-submit").click()
            page.wait_for_selector(".license-done", timeout=3000)
            shot(page, "license-gate-success-1366-light.png")
            ctx.close()

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()
    print("完成：", SHOTS)


if __name__ == "__main__":
    main()
