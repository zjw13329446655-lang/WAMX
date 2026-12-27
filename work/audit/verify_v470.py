"""v4.70 · 全局滚动条「滚动时出现、停手隐藏」· 验收脚本。

覆盖：
1) 任意滚动容器滚动时给 <html> 加 .is-scrolling，对应 ::-webkit-scrollbar-thumb 不透明；
2) 停手 900ms 后 class 移除、thumb 回到 transparent（半隐藏）；
3) 内容区 clientWidth 在显示/隐藏前后不变（不产生布局抖动）；
4) 内容纸 / 筛选栏 / 抽屉表单 三类容器都能触发；
5) 1366 / 1024 × 浅/深：无 console 报错，滚动条视觉截图（关闭 Playwright 默认 --hide-scrollbars）。

用法：.venv/bin/python work/audit/verify_v470.py
测试库建在 work/.cache/v470/，不碰真实 library；截图写到 work/ui-shots/v4.70/verify/。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v470"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.70" / "verify"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


SERVER_BOOT = r"""
import os, sys, sqlite3, uvicorn
root = os.environ["QCMIX_LIBRARY_DIR"]
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
conn = sqlite3.connect(os.path.join(root, "library.db"))
for i in range(1, 25):
    ratio, w, h = ("9:16", 720, 1280) if i % 3 else ("16:9", 1280, 720)
    conn.execute("INSERT INTO media(id,kind,name,abs_path,ratio,width,height,duration,status) "
                 "VALUES (?, 'video', ?, ?, ?, ?, ?, 6, 'ok')",
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v470_%d.mp4" % i, ratio, w, h))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (1,1,1,'a',0)")
for i in range(1, 19):
    conn.execute("INSERT INTO folders(id,name,sort_order) VALUES (?, ?, ?)", (i, "文件夹 %02d" % i, i))
for i in range(1, 19):
    conn.execute("INSERT INTO tags(id,name,scope,sort_order) VALUES (?, ?, 'media', ?)", (i, "标签 %02d" % i, i))
conn.commit()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def start_server(lib: Path, port: int) -> subprocess.Popen:
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND), QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("测试服务启动失败")


def watch(page, tag: str) -> None:
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" and "Failed to load resource" not in m.text else None)


def new_ctx(browser, width: int, theme: str):
    ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % theme)
    return ctx


def thumb_bg(pg, sel: str = ".page[data-page='lib'] .content-body") -> str:
    return pg.evaluate(
        """(sel) => { const el = document.querySelector(sel); return getComputedStyle(el, '::-webkit-scrollbar-thumb').backgroundColor; }""",
        sel)


def alpha(bg: str) -> float:
    # rgba(r, g, b, a) / rgb(r, g, b)
    try:
        if bg.startswith("rgba"):
            return float(bg.split(",")[3].strip().rstrip(")"))
        return 1.0
    except Exception:
        return 0.0


def cls_on(pg) -> bool:
    return pg.evaluate("document.documentElement.classList.contains('is-scrolling')")


def wheel_sample(pg, target, dy: int, delay: int) -> tuple[bool, str]:
    """从目标收到真实滚轮事件时计时，同一帧采集 class 和滑块颜色。"""
    target.hover(timeout=8000)
    probe = target.evaluate_handle("""(el, delay) => ({ sample: new Promise(resolve => {
        const armed = performance.now();
        const missing = () => {
            el.removeEventListener("wheel", onWheel, true);
            resolve("8 秒内目标未收到可信滚轮事件");
        };
        const late = () => resolve("滚轮已到达，900ms 内未取得有效显示帧");
        const arrival = setTimeout(missing, 8000);
        function onWheel(event) {
            if (!event.isTrusted || event.deltaY <= 0) return;
            const start = performance.now();
            clearTimeout(arrival);
            if (start - armed >= 8000) return missing();
            el.removeEventListener("wheel", onWheel, true);
            const frame = setTimeout(late, 900);
            requestAnimationFrame(function read() {
                const elapsed = performance.now() - start;
                if (elapsed < delay) return requestAnimationFrame(read);
                clearTimeout(frame);
                if (elapsed >= 900) return late();
                if (!el.isConnected) return resolve("滚轮已到达，但目标已卸载");
                resolve([document.documentElement.classList.contains("is-scrolling"),
                         getComputedStyle(el, "::-webkit-scrollbar-thumb").backgroundColor]);
            });
        }
        el.addEventListener("wheel", onWheel, {capture: true, passive: true});
    }) })""", delay)
    try:
        pg.mouse.wheel(0, dy)
        sample = probe.evaluate("p => p.sample")
        if isinstance(sample, str):
            raise RuntimeError(f"{target} {sample}")
        return sample[0], sample[1]
    finally:
        probe.dispose()


def run(browser, width: int, theme: str) -> None:
    tag = f"{width}-{theme}"
    ctx = new_ctx(browser, width, theme)
    pg = ctx.new_page()
    watch(pg, tag)
    pg.goto(BASE, wait_until="networkidle")
    pg.wait_for_timeout(1400)
    # 等列表真正渲染出可滚动高度（首个用例常因数据加载慢而没有内容可滚）
    pg.wait_for_function(
        "() => { const el = document.querySelector('.page[data-page=lib] .content-body');"
        " return el && el.scrollHeight > el.clientHeight + 40; }", timeout=15000)
    pg.wait_for_timeout(300)
    body = pg.locator(".page[data-page='lib'] .content-body")
    w0 = body.evaluate("el => el.clientWidth")
    # 0) 滚动条宽度 6px（v4.71：由 10px 收细）
    sbw = body.evaluate("el => getComputedStyle(el, '::-webkit-scrollbar').width")
    check(f"{tag}：滚动条宽度 6px（细条）", sbw == "6px", sbw)
    # 1) 空闲：隐藏
    check(f"{tag}：空闲时滚动条滑块透明", alpha(thumb_bg(pg)) == 0, thumb_bg(pg))
    # 2) 滚动中：出现
    active, bg = wheel_sample(pg, body, 700, 150)
    check(f"{tag}：滚动时 html.is-scrolling 出现", active)
    check(f"{tag}：滚动时滑块不透明（alpha ≥ 0.2）", alpha(bg) >= 0.2, bg)
    w1 = body.evaluate("el => el.clientWidth")
    check(f"{tag}：滚动条显示不引起布局抖动（clientWidth 不变）", w0 == w1, f"{w0} → {w1}")
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"{tag}-scrolling.png"))
    # 3) 停手 1.2s：隐藏
    pg.wait_for_timeout(1250)
    check(f"{tag}：停手后 .is-scrolling 移除", not cls_on(pg))
    check(f"{tag}：停手后滑块回到透明", alpha(thumb_bg(pg)) == 0, thumb_bg(pg))
    w2 = body.evaluate("el => el.clientWidth")
    check(f"{tag}：隐藏后 clientWidth 不变", w0 == w2, f"{w0} → {w2}")
    pg.screenshot(path=str(SHOTS / f"{tag}-idle.png"))
    # 4) 筛选栏 / 抽屉表单也触发
    side = pg.locator(".side-scroll")
    active, _ = wheel_sample(pg, side, 260, 120)
    check(f"{tag}：筛选栏滚动触发 is-scrolling", active)
    pg.wait_for_timeout(1200)
    pg.locator(".rail [aria-label='任务后台']").click(); pg.wait_for_timeout(600)
    pg.locator(".task-next").click(); pg.wait_for_timeout(700)
    form = pg.locator(".pack-drawer .pd-form")
    drawer_cls, drawer_bg = wheel_sample(pg, form, 420, 120)
    check(f"{tag}：抽屉表单滚动触发并显示滑块", drawer_cls and alpha(drawer_bg) >= 0.2, f"{drawer_cls} {drawer_bg}")
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
    ctx.close()


def main() -> None:
    global BASE
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']);"
                              " from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env)
    port = free_port()
    proc = start_server(lib, port)
    BASE = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            # 关掉 Playwright 默认的 --hide-scrollbars，才能截图验证原生滚动条
            browser = p.chromium.launch(channel="chrome", headless=True,
                                        ignore_default_args=["--hide-scrollbars"])
            try:
                run(browser, 1366, "light")
                run(browser, 1366, "dark")
                run(browser, 1024, "light")
            finally:
                browser.close()
        check("UI 无 console/pageerror", not ERRORS, ERRORS[:5])
    finally:
        proc.kill()
        time.sleep(0.3)
    total = len(RESULTS); passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
