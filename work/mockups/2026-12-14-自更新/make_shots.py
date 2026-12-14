"""应用内自更新 · 静态样张截图（1366×800 @2x，浅色 + 深色关键态）。"""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
SHOTS = ROOT / "shots"
SHOTS.mkdir(exist_ok=True)
URL = (ROOT / "index.html").resolve().as_uri()

STATES = [
    ("01-available", "available", "发现新版（强制）"),
    ("02-downloading", "downloading", "下载中"),
    ("03-verifying", "verifying", "校验中"),
    ("04-installing", "installing", "安装中"),
    ("05-failed", "failed", "失败（可重试）"),
    ("06-optional", "optional", "可选更新"),
]


def shoot(page, name, theme):
    page.wait_for_timeout(150)
    page.screenshot(path=str(SHOTS / f"{name}.png"))
    print("shot", name)


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1366, "height": 800}, device_scale_factor=2)
    page = ctx.new_page()
    for name, state, _label in STATES:
        page.goto(f"{URL}?state={state}", wait_until="load")
        page.evaluate("() => { document.documentElement.setAttribute('data-theme','light'); }")
        shoot(page, name, "light")
    for name, state, _label in STATES:
        if state not in ("available", "downloading", "failed"):
            continue
        page.goto(f"{URL}?state={state}", wait_until="load")
        page.evaluate("() => { document.documentElement.setAttribute('data-theme','dark'); }")
        page.evaluate("() => { document.body.style.background = '#111'; }")
        page.evaluate("() => { document.querySelector('.mock-stage').style.background = 'var(--bg-1)'; }")
        shoot(page, name.replace("-", "-dark-"), "dark")
    browser.close()
print("done ->", SHOTS)
