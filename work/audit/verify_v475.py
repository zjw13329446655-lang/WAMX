"""v4.75 · 搜索框聚焦态（D 冷光外扩）· 验收脚本。

背景：产品拍板 D 方案——搜索框聚焦不再用 outline 画「大黑框」，改「描边变 --text-2 +
3px --accent-bg 外扩」；页头焦点环落在玻璃胶囊 `.search-wrap:focus-within` 上（保留浮片阴影
与内高光），弹窗内搜索框（选材 / 选音乐）落在 input 上，两处焦点语言一致。
见样张 `work/mockups/2026-12-11-搜索框聚焦/` 与报告 `work/audit/v4.75-search-focus-report.md`。

覆盖：
1) 页头搜索框（素材库 / 音乐库）：聚焦前边框 = 玻璃线（--glass-chip-line）；聚焦后
   outline none、边框 = --text-2、box-shadow 含 `0 0 0 3px` 外扩 + 浮片阴影 + 内高光；input 无 outline；
2) 失焦后边框恢复玻璃线；
3) 键盘 Tab 聚焦同样出现该聚焦态（焦点可见性）；
4) 弹窗内搜索框（选材弹窗）：聚焦后 input 无 outline、边框 = --text-2、box-shadow 含 3px 外扩；
5) 搜索框图标/文字不重叠（v4.73 回归）；
6) 1366×768 / 1024×700 × 浅/深 × 四页：无横向滚动、console 0 报错；
7) `?window=1` 下页头搜索框聚焦态同样生效（终态模拟）。

用法：.venv/bin/python work/audit/verify_v475.py
测试库建在 work/.cache/v475/，不碰真实 library；截图写到 work/ui-shots/v4.75/。
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v475"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.75"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','glass'); } catch (e) {}")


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
for i in range(1, 13):
    ratio, w, h = ("9:16", 720, 1280) if i % 3 else ("16:9", 1280, 720)
    conn.execute("INSERT INTO media(id,kind,name,abs_path,ratio,width,height,duration,status) "
                 "VALUES (?, 'video', ?, ?, ?, ?, ?, 6, 'ok')",
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v475_%d.mp4" % i, ratio, w, h))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
for i in range(1, 9):
    conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (?,1,?,?,?)",
                 (i, i, 'a', i))
conn.execute("INSERT INTO folders(id,name,sort_order) VALUES (1,'验收文件夹',1)")
conn.execute("INSERT INTO tags(id,name,scope,sort_order) VALUES (1,'验收标签','media',1)")
conn.execute("INSERT INTO tasks(id,name,config,status,total,done,progress) VALUES "
             "(1,'验收任务','[{\"swap_mode\":\"fixed\",\"ratios\":[\"9:16\"],\"count\":8,\"framework_id\":1}]',"
             "'done',8,8,100)")
for i in range(1, 9):
    conn.execute("INSERT INTO results(id,task_id,index_num,name,abs_path,duration,width,height,ratio,framework_id,status) "
                 "VALUES (?,1,?,?,?,6,720,1280,'9:16',1,'done')",
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v475_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v475_m%d.mp3" % i, 120.0, 1024 * 1024))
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


def new_ctx(browser, width: int, height: int, theme: str):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % theme)
    return ctx


def parse_color(c: str) -> tuple[float, float, float, float]:
    c = c.strip()
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0
    m = re.match(r"rgba?\(([^)]+)\)", c)
    if not m:
        return 0.0, 0.0, 0.0, 0.0
    parts = [p.strip() for p in m.group(1).replace("/", ",").split(",")]
    r, g, b = (float(parts[0]), float(parts[1]), float(parts[2]))
    a = float(parts[3]) if len(parts) > 3 else 1.0
    return r, g, b, a


def wait_splash(pg) -> None:
    for _ in range(50):
        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                       " return !s || getComputedStyle(s).display === 'none' || getComputedStyle(s).opacity === '0'; }"):
            return
        pg.wait_for_timeout(100)


def no_hscroll(pg) -> dict:
    return pg.evaluate("""() => {
      const d = document.documentElement;
      return { doc: d.scrollWidth - d.clientWidth, body: document.body.scrollWidth - document.body.clientWidth };
    }""")


def head_search_style(pg, key: str) -> dict:
    return pg.evaluate("""(key) => {
      const wrap = document.querySelector('.page[data-page="' + key + '"] .content-head > .search-wrap');
      if (!wrap) return null;
      const inp = wrap.querySelector('input');
      const ws = getComputedStyle(wrap), is_ = getComputedStyle(inp);
      return { border: ws.borderTopColor, outline: ws.outlineStyle, shadow: ws.boxShadow,
               inputOutline: is_.outlineStyle + ' ' + is_.outlineWidth,
               active: document.activeElement === inp };
    }""", key)


def check_search(pg, tag: str, key: str) -> None:
    label = {"lib": "素材库", "music": "音乐库"}[key]
    d = pg.evaluate("""(key) => {
      const wrap = document.querySelector('.page[data-page="' + key + '"] .content-head .search-wrap');
      if (!wrap) return null;
      const svg = wrap.querySelector('svg'), inp = wrap.querySelector('input');
      const s = svg.getBoundingClientRect(), i = inp.getBoundingClientRect();
      return { svgRight: +s.right.toFixed(1), inputLeft: +i.left.toFixed(1) };
    }""", key)
    check(f"{tag} {label}搜索框：放大镜与文字不重叠", d and d["inputLeft"] > d["svgRight"] + 2, str(d))


def check_focus_states(pg, tag: str, theme: str) -> None:
    # 聚焦前：边框为玻璃线
    before = head_search_style(pg, "lib")
    ring_line = (255, 255, 255) if theme == "light" else (255, 255, 255)
    check(f"{tag} 页头搜索框：聚焦前边框为玻璃线（白 55%/18%）",
          before is not None and parse_color(before["border"])[:3] == ring_line
          and abs(parse_color(before["border"])[3] - (0.55 if theme == "light" else 0.18)) < 0.02,
          before and before["border"])

    # 鼠标聚焦
    inp = pg.locator(".page[data-page='lib'] .content-head .search-wrap input")
    inp.click()
    pg.wait_for_timeout(300)
    after = head_search_style(pg, "lib")
    check(f"{tag} 页头搜索框：聚焦后 outline = none", after is not None and after["outline"] == "none",
          after and after["outline"])
    check(f"{tag} 页头搜索框：聚焦后边框 = --text-2",
          after is not None and parse_color(after["border"])[:3] == (93, 97, 105) if theme == "light"
          else after is not None and parse_color(after["border"])[:3] == (177, 181, 188),
          after and after["border"])
    check(f"{tag} 页头搜索框：聚焦后 3px 淡墨外扩 + 保留浮片阴影/内高光",
          after is not None and "0px 0px 0px 3px" in after["shadow"] and "inset" in after["shadow"],
          after and after["shadow"])
    check(f"{tag} 页头搜索框：聚焦后 input 无 outline",
          after is not None and after["inputOutline"].startswith("none"), after and after["inputOutline"])
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"head-focus-{tag}.png"))

    # 失焦恢复
    pg.locator(".page[data-page='lib'] .content-body").click(position={"x": 20, "y": 20})
    pg.wait_for_timeout(300)
    blur = head_search_style(pg, "lib")
    check(f"{tag} 页头搜索框：失焦后边框恢复玻璃线",
          blur is not None and parse_color(blur["border"])[:3] == (255, 255, 255)
          and abs(parse_color(blur["border"])[3] - (0.55 if theme == "light" else 0.18)) < 0.02,
          blur and blur["border"])

    # 键盘 Tab 也触发（焦点可见性）：聚焦搜索框 → Tab 离开 → Shift+Tab 键盘回到搜索框
    inp.focus()
    pg.wait_for_timeout(200)
    pg.keyboard.press("Tab")
    pg.wait_for_timeout(200)
    pg.keyboard.press("Shift+Tab")
    pg.wait_for_timeout(300)
    tab_after = head_search_style(pg, "lib")
    check(f"{tag} 键盘 Tab 往返后聚焦搜索框同样出现聚焦态",
          tab_after is not None and tab_after["active"] and "0px 0px 0px 3px" in tab_after["shadow"],
          tab_after and tab_after["shadow"])
    pg.evaluate("document.activeElement && document.activeElement.blur()")
    pg.wait_for_timeout(200)


def check_modal_search(pg, tag: str, theme: str) -> None:
    pg.locator(".rail [aria-label='框架库']").click()
    pg.wait_for_timeout(700)
    add = pg.locator(".page[data-page='fw'] .content-head button", has_text="添加候选")
    if add.count() == 0:
        check(f"{tag} 弹窗搜索框：找不到「添加候选」入口", False)
        return
    add.first.click()
    pg.wait_for_timeout(800)
    wrap = pg.locator(".modal .picker-filters .search-wrap")
    if wrap.count() == 0:
        check(f"{tag} 弹窗搜索框：选材弹窗未打开", False)
        return
    inp = wrap.first.locator("input")
    # 选材弹窗 data-autofocus：打开即聚焦 → 应直接呈现 D 方案
    auto = inp.evaluate("""el => { const s = getComputedStyle(el);
      return { border: s.borderTopColor, outline: s.outlineStyle, shadow: s.boxShadow,
               active: document.activeElement === el }; }""")
    check(f"{tag} 弹窗搜索框：打开即自动聚焦并呈现 D 聚焦态",
          auto["active"] and auto["outline"] == "none" and "0px 0px 0px 3px" in auto["shadow"],
          str(auto))
    # 失焦后：边框回到透明（.input 基础态）
    inp.evaluate("el => el.blur()")
    pg.wait_for_timeout(250)
    blur = inp.evaluate("""el => { const s = getComputedStyle(el);
      return { border: s.borderTopColor, outline: s.outlineStyle, shadow: s.boxShadow }; }""")
    check(f"{tag} 弹窗搜索框：失焦后边框回归透明",
          parse_color(blur["border"])[3] < 0.05, blur["border"])
    inp.click()
    pg.wait_for_timeout(300)
    after = inp.evaluate("""el => { const s = getComputedStyle(el);
      return { border: s.borderTopColor, outline: s.outlineStyle, shadow: s.boxShadow }; }""")
    check(f"{tag} 弹窗搜索框：聚焦后 outline = none", after["outline"] == "none", after["outline"])
    check(f"{tag} 弹窗搜索框：聚焦后边框 = --text-2",
          (theme == "light" and parse_color(after["border"])[:3] == (93, 97, 105)) or
          (theme == "dark" and parse_color(after["border"])[:3] == (177, 181, 188)),
          after["border"])
    check(f"{tag} 弹窗搜索框：聚焦后 3px 淡墨外扩",
          "0px 0px 0px 3px" in after["shadow"], after["shadow"])
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"modal-focus-{tag}.png"))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(400)


def run_page_theme(browser, width: int, height: int, theme: str) -> None:
    tag = f"{width}-{theme}"
    ctx = new_ctx(browser, width, height, theme)
    pg = ctx.new_page()
    watch(pg, tag)
    pg.goto(BASE + "/", wait_until="networkidle")
    pg.wait_for_timeout(900)
    wait_splash(pg)

    for key, label in PAGES:
        if key != "lib":
            pg.locator(f".rail [aria-label='{label}']").click()
            pg.wait_for_timeout(700)
        hs = no_hscroll(pg)
        check(f"{tag} {label}：无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
        if key in ("lib", "music"):
            check_search(pg, tag, key)
        SHOTS.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(SHOTS / f"{key}-{tag}.png"))

    pg.locator(".rail [aria-label='素材库']").click(); pg.wait_for_timeout(600)
    check_focus_states(pg, tag, theme)
    check_modal_search(pg, tag, theme)
    ctx.close()


def run_win_preview(browser) -> None:
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page()
        watch(pg, f"win-{theme}")
        pg.goto(BASE + "/?window=1", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        wait_splash(pg)
        pg.locator(".page[data-page='lib'] .content-head .search-wrap input").click()
        pg.wait_for_timeout(300)
        st = head_search_style(pg, "lib")
        check(f"win-preview {theme}：页头搜索框聚焦态生效（3px 外扩 + 无 outline）",
              st is not None and st["outline"] == "none" and "0px 0px 0px 3px" in st["shadow"],
              st and st["shadow"])
        SHOTS.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(SHOTS / f"win-preview-focus-1366-{theme}.png"))
        ctx.close()


def main() -> None:
    global BASE
    SHOTS.mkdir(parents=True, exist_ok=True)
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
                run_page_theme(browser, 1366, 768, "light")
                run_page_theme(browser, 1366, 768, "dark")
                run_page_theme(browser, 1024, 700, "light")
                run_page_theme(browser, 1024, 700, "dark")
                run_win_preview(browser)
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
