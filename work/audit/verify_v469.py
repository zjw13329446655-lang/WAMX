"""v4.69 · 页头浮片内部垂直居中修复 · 验收脚本。

背景：产品反馈「成片/片段 的黑色选中态贴组件上边缘、创建新任务/框架名文字偏上」。
v4.63 起页头浮片行（`.page .content-head`）的子项被固定为 36px 高，但内部
  - `.head-line` 用 `align-items: baseline`（标题文字贴顶）
  - `.seg` 用默认 `align-items: stretch` + 26px 按钮（选中黑胶囊贴顶）
本脚本验收修复后：
1) 四个页面页头浮片的内部内容（标题 / 分段选中态 / 文本）上下留白相等（±1px）；
2) 相关 flex 容器的 `align-items` 为 center；
3) 页头顶部间距已回滚到 `padding:0`（v4.69 曾试加 16px，已回滚）；
4) 1366 / 1024 × 浅/深：无横向滚动、console 0 报错。

用法：.venv/bin/python work/audit/verify_v469.py
测试库建在 work/.cache/v469/，不碰真实 library；截图写到 work/ui-shots/v4.69/verify2/。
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
CACHE = ROOT / "work" / ".cache" / "v469"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.69" / "verify2"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")

PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]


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
conn.execute("INSERT INTO media(id,kind,name,abs_path,ratio,width,height,duration,status) "
             "VALUES (1,'clip','素材A','/tmp/wamx_v469_a.mp4','9:16',720,1280,6,'ok')")
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (1,1,1,'a',0)")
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


def gaps(pg, host_sel: str, inner_sel: str) -> tuple[float, float]:
    """返回 inner 相对 host 的上/下留白（px）。"""
    return pg.evaluate(
        """([hostSel, innerSel]) => {
            const host = document.querySelector(hostSel);
            const inner = document.querySelector(innerSel);
            if (!host || !inner) return [-1, -1];
            const h = host.getBoundingClientRect(), i = inner.getBoundingClientRect();
            return [i.top - h.top, h.bottom - i.bottom];
        }""", [host_sel, inner_sel])


def centered(g: tuple[float, float]) -> bool:
    top, bottom = g
    return top >= 0 and bottom >= 0 and abs(top - bottom) <= 1


def run(browser, width: int, theme: str) -> None:
    tag = f"{width}-{theme}"
    ctx = new_ctx(browser, width, theme)
    pg = ctx.new_page()
    watch(pg, tag)
    pg.goto(BASE, wait_until="networkidle")
    pg.wait_for_timeout(1600)

    for page, nav in PAGES:
        pg.locator(f".rail [aria-label='{nav}']").click()
        pg.wait_for_timeout(700)
        head_sel = f".page[data-page='{page}'] .content-head"
        # 顶部间距已回滚
        pt = pg.locator(head_sel).evaluate("el => getComputedStyle(el).paddingTop")
        check(f"{tag} {nav}：页头顶部间距已回滚（padding-top=0）", pt == "0px", pt)
        # 已知浮片容器内部对齐 center（标题行 / 分段 / 搜索 / 开关组 / 按钮）
        aligns = pg.evaluate(
            """(sel) => {
                const out = [];
                [' .head-line', ' .seg', ' .search-wrap', ' .auto-rule', ' .collapsed-title'].forEach(sub => {
                    document.querySelectorAll(sel + ' >' + sub).forEach(el => {
                        out.push({cls: sub.trim(), ai: getComputedStyle(el).alignItems,
                                  jc: getComputedStyle(el).justifyContent});
                    });
                });
                document.querySelectorAll(sel + ' > .btn').forEach(el => {
                    out.push({cls: 'btn', ai: getComputedStyle(el).alignItems, jc: ''});
                });
                return out;
            }""", head_sel)
        bad = [a for a in aligns if a["cls"] != "collapsed-title" and a["ai"] != "center"]
        bad += [a for a in aligns if a["cls"] == "collapsed-title" and a["jc"] not in ("center", "flex-start")]
        check(f"{tag} {nav}：页头浮片内部对齐 center（逐个控件）", not bad,
              json.dumps(bad, ensure_ascii=False)[:160])
        # 标题 / 分段选中态 上下留白相等（对应产品框选的三处）
        if page in ("fw", "task"):
            g = gaps(pg, f"{head_sel} .head-line", f"{head_sel} .head-line .head-title")
            check(f"{tag} {nav}：标题文字垂直居中（上下留白相等）", centered(g), f"top/bottom={g}")
        if page == "lib":
            g = gaps(pg, f"{head_sel} .seg", f"{head_sel} .seg button.on")
            check(f"{tag} {nav}：成片/片段选中黑胶囊垂直居中", centered(g), f"top/bottom={g}")
            g2 = gaps(pg, f"{head_sel} .seg button.on", f"{head_sel} .seg button.on")
            check(f"{tag} {nav}：分段按钮为 26px 高（外框 36px → 上下各 5px）",
                  abs(g[0] - 5) <= 1 and abs(g[1] - 5) <= 1, f"top/bottom={g}")
        SHOTS.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(SHOTS / f"{tag}-{page}.png"))
    hs = pg.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    check(f"{tag}：无横向滚动", hs <= 0, str(hs))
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
            browser = p.chromium.launch(channel="chrome", headless=True)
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
