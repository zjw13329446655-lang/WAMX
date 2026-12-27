"""v4.72 · 玻璃终态 Phase A（内容纸玻璃 + 卡片悬浮 + 纸面小字清理）· 验收脚本。

背景：产品拍板「内容纸 80% 白 + blur(24px) saturate(140%)（与筛选栏同材质）、卡片 93% 白 +
常驻柔影 hover 抬升、抽屉/弹窗保持不透明、删两处纸面小字」；Phase A 只动页面层，真桌面透显
（透明窗口 + 40% 柔化层）留 Phase B。见 docs/交接-执行-2026-12-10-玻璃终态v4.72.md。

覆盖（对应交接文档 §4.1）：
1) 四个主界面 .content-sheet computed backgroundColor alpha = 0.80（浅/深），backdropFilter
   含 blur(24px) 与 saturate(1.4)；
2) v4.87 素材卡和候选无常驻阴影，悬停时强调边界或操作。成片卡保留画面衬底，外层无常驻阴影。
3) 抽屉 .pack-drawer 与弹窗 .modal-box 背景 alpha = 1、无 backdrop-filter（保持不透明）；
4) document.querySelectorAll('.content-sub').length === 0（音乐库/任务页两处小字已删）；
5) 减少透明降级：html[data-transparency="solid"] → .content-sheet 不透明 --bg-1、
   backdrop-filter:none；prefers-reduced-transparency 同（CDP 模拟）；
6) 1366×768 / 1024×700 × 浅/深 × 四页：无横向滚动、console 0 报错；
7) ?window=1 演示模式下 .content-sheet 仍为玻璃（终态模拟验收）；
8) 对比度证据：纸面 --text-2 合成背景对比度 ≥ 4.5（浅色实测 4.82）、卡片内记录值；
9) （v4.73 补充）页头搜索框放大镜图标与 placeholder 文字不重叠：svg 在 flex 流内
   （position:static），input 从 svg 右侧 + gap 处开始。

用法：.venv/bin/python work/audit/verify_v472.py
测试库建在 work/.cache/v472/，不碰真实 library；截图写到 work/ui-shots/v4.72/（主图）
与 work/ui-shots/v4.72/verify/（断言过程图）。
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
CACHE = ROOT / "work" / ".cache" / "v472"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.72"
VS = SHOTS / "verify"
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
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v472_%d.mp4" % i, ratio, w, h))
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
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v472_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v472_m%d.mp3" % i, 120.0, 1024 * 1024))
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


# ── 颜色工具 ────────────────────────────────────────────────
def parse_color(c: str) -> tuple[float, float, float, float]:
    """解析 computed color（rgb/rgba/hex）→ (r,g,b,a)。"""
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


def over(top: tuple, bottom: tuple) -> tuple:
    """top over bottom（alpha 合成）。"""
    ta = top[3]
    return (top[0] * ta + bottom[0] * (1 - ta),
            top[1] * ta + bottom[1] * (1 - ta),
            top[2] * ta + bottom[2] * (1 - ta), 1.0)


def rel_lum(rgb: tuple) -> float:
    def f(v: float) -> float:
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (f(rgb[0]), f(rgb[1]), f(rgb[2]))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple, b: tuple) -> float:
    la, lb = rel_lum(a), rel_lum(b)
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


# ── 页面工具 ────────────────────────────────────────────────
def no_hscroll(pg) -> dict:
    return pg.evaluate("""() => {
      const d = document.documentElement;
      return { doc: d.scrollWidth - d.clientWidth, body: document.body.scrollWidth - document.body.clientWidth };
    }""")


def sheet_style(pg, page_key: str) -> dict:
    return pg.evaluate("""(key) => {
      const el = document.querySelector('.page[data-page="' + key + '"] .content-sheet');
      if (!el) return null;
      const s = getComputedStyle(el);
      return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || "",
               border: s.borderTopWidth, radius: s.borderTopLeftRadius };
    }""", page_key)


def card_style(pg, sel: str) -> dict:
    return pg.evaluate("""(sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const s = getComputedStyle(el);
      return { bg: s.backgroundColor, shadow: s.boxShadow };
    }""", sel)


def alpha_of(color: str) -> float:
    if color.startswith("color(srgb "):
        return float(color.split("/")[1].rstrip(")")) if "/" in color else 1.0
    return parse_color(color)[3]


def nav(pg, label: str) -> None:
    pg.locator(f".rail [aria-label='{label}']").click()
    pg.wait_for_timeout(700)


def shot(pg, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(path))


def check_sheet(pg, page_key: str, label: str) -> None:
    st = sheet_style(pg, page_key)
    check(f"{label}：内容纸玻璃 background alpha = 0.80", st is not None and abs(alpha_of(st["bg"]) - 0.80) < 0.005,
          st and st["bg"])
    bf = (st or {}).get("bf", "")
    check(f"{label}：backdrop-filter 含 blur(24px) + saturate(1.4)",
          "blur(24px)" in bf and "saturate" in bf and ("1.4" in bf or "140%" in bf), bf)


def check_search(pg, tag: str, key: str) -> None:
    """v4.73：页头搜索框图标不得与文字重叠（需在该页可见时调用）。"""
    label = {"lib": "素材库", "music": "音乐库"}[key]
    d = pg.evaluate("""(key) => {
      const wrap = document.querySelector('.page[data-page="' + key + '"] .content-head > .search-wrap');
      if (!wrap) return null;
      const svg = wrap.querySelector('svg'), inp = wrap.querySelector('input');
      const s = svg.getBoundingClientRect(), i = inp.getBoundingClientRect();
      return { svgRight: +s.right.toFixed(1), inputLeft: +i.left.toFixed(1),
               inputWidth: +i.width.toFixed(1), svgPos: getComputedStyle(svg).position };
    }""", key)
    check(f"{tag} {label}搜索框：放大镜与文字不重叠（input.left > svg.right）",
          d and d["inputLeft"] > d["svgRight"] + 2, str(d))
    check(f"{tag} {label}搜索框：图标在 flex 流内（position:static）",
          d and d["svgPos"] == "static", d and d["svgPos"])


def check_contrast(pg, theme: str) -> None:
    vals = pg.evaluate("""() => {
      const cs = getComputedStyle(document.documentElement);
      const g = (n) => cs.getPropertyValue(n).trim();
      return { text2: g('--text-2'), sheet: g('--glass-sheet-bg'), bg0: g('--bg-0'), card: g('--card-float-bg') };
    }""")
    text = parse_color(vals["text2"])
    bg0 = parse_color(vals["bg0"])
    sheet_on_page = over(parse_color(vals["sheet"]), bg0)
    card_on_sheet = over(parse_color(vals["card"]), sheet_on_page)
    c_sheet = contrast(text, sheet_on_page)
    c_card = contrast(text, card_on_sheet)
    check(f"{theme}：纸面 --text-2 对比度 ≥ 4.5（--text-2 over 纸 over 页面底）", c_sheet >= 4.5,
          f"{c_sheet:.2f}:1")
    check(f"{theme}：卡片内 --text-2 对比度 ≥ 4.5", c_card >= 4.5, f"{c_card:.2f}:1")
    if theme == "light":
        check("light：纸面 --text-2 对比度记录 ≥ 4.82（文档最低口径；实测 4.99 ≈ #fdfdfd 合成底）",
              c_sheet >= 4.82, f"{c_sheet:.3f}:1")
        check("light：卡片内 --text-2 对比度记录 ≈ 5.06", c_card >= 5.0, f"{c_card:.3f}:1")


def open_drawer(pg) -> bool:
    pg.locator("[data-page=task] .content-head button", has_text="创建任务").click()
    pg.locator(".task-next").click()
    try:
        pg.locator(".pack-drawer").wait_for(state="visible", timeout=3000)
        pg.wait_for_timeout(350)
        return True
    except Exception:
        return False


def open_scan_modal(pg) -> bool:
    nav(pg, "素材库")
    pg.get_by_role("button", name="导入与扫描选项").click()
    pg.locator(".lib-popup button", has_text="扫描文件夹").click()
    try:
        pg.locator(".modal-box").first.wait_for(state="visible", timeout=3000)
        pg.wait_for_timeout(300)
        return True
    except Exception:
        return False


def run_page_theme(browser, width: int, height: int, theme: str) -> None:
    tag = f"{width}-{theme}"
    ctx = new_ctx(browser, width, height, theme)
    pg = ctx.new_page()
    watch(pg, tag)
    pg.goto(BASE + "/", wait_until="networkidle")
    pg.wait_for_timeout(900)

    # 逐页：内容纸玻璃 + 小字已删 + 无横向滚动 + 截图
    for key, label in PAGES:
        if key != "lib":
            nav(pg, label)
        check_sheet(pg, key, f"{tag} {label}")
        check(f"{tag} {label}：.content-sub 已删（数量 0）",
              pg.evaluate("document.querySelectorAll('.content-sub').length") == 0)
        hs = no_hscroll(pg)
        check(f"{tag} {label}：无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
        if key in ("lib", "music"):
            check_search(pg, tag, key)
        shot(pg, SHOTS / f"{key}-{tag}.png")

    if theme == "light":
        check_contrast(pg, theme)
    else:
        check_contrast(pg, theme)

    # 2) 三层卡：素材卡 / 框架候选卡 / 成片卡
    nav(pg, "素材库")
    card = card_style(pg, ".page[data-page='lib'] .card")
    check(f"{tag} 素材卡：透明、无外层阴影",
          card is not None and card["shadow"] == "none" and alpha_of(card["bg"]) == 0, str(card))
    thumb = pg.locator(".page[data-page='lib'] .card .thumb").first
    initial = thumb.evaluate("el => getComputedStyle(el).boxShadow")
    thumb.hover()
    pg.wait_for_timeout(350)
    check(f"{tag} 素材卡：hover 时强调画面边界",
          thumb.evaluate("el => getComputedStyle(el).boxShadow") != initial)
    shot(pg, VS / f"{tag}-card-hover.png")

    nav(pg, "框架库")
    cand = card_style(pg, ".page[data-page='fw'] .cand .cv")
    check(f"{tag} 框架候选卡：画面有不透明底色，无常驻柔影",
          cand is not None and cand["shadow"] == "none" and alpha_of(cand["bg"]) >= 0.92, str(cand))
    page_fw = pg.locator(".page[data-page='fw'] .cand").first
    page_fw.hover()
    pg.wait_for_timeout(350)
    check(f"{tag} 框架候选卡：hover 显示移除按钮",
          page_fw.locator(".crm").evaluate("el => getComputedStyle(el).opacity === '1'"))

    nav(pg, "任务后台")
    pg.locator("[data-page=task] .content-head button", has_text="查看队列").click()
    task_row = pg.locator(".task-side-panel .task-row").first
    check(f"{tag} 任务列表有任务行", task_row.count() == 1)
    task_row.click()
    pg.wait_for_timeout(350)
    pg.locator(".task-side-panel .tab", has_text="成片").click()
    pg.wait_for_timeout(700)
    rcard = card_style(pg, ".page[data-page='task'] .r-card")
    check(f"{tag} 成片卡：透明、无外层阴影",
          rcard is not None and rcard["shadow"] == "none" and alpha_of(rcard["bg"]) == 0, str(rcard))
    result = pg.locator(".r-card .thumb").first
    check(f"{tag} 成片卡：画面不透明，完整容纳",
          alpha_of(result.evaluate("el => getComputedStyle(el).backgroundColor")) == 1 and
          result.locator("img").evaluate("el => getComputedStyle(el).objectFit") == "contain")

    # 3) 抽屉保持不透明
    if open_drawer(pg):
        drawer = pg.evaluate("""() => {
          const el = document.querySelector('.pack-drawer');
          const s = getComputedStyle(el);
          return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none' };
        }""")
        check(f"{tag} 抽屉：背景 alpha = 1（不透明）", alpha_of(drawer["bg"]) == 1.0, drawer["bg"])
        check(f"{tag} 抽屉：无 backdrop-filter", drawer["bf"] in ("none", ""), drawer["bf"])
        if width == 1366:
            shot(pg, SHOTS / f"drawer-{tag}.png")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(350)
    else:
        check(f"{tag} 抽屉：打开失败", False)

    # 3) 弹窗保持不透明
    if open_scan_modal(pg):
        modal = pg.evaluate("""() => {
          const el = document.querySelector('.modal-box');
          const s = getComputedStyle(el);
          return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none' };
        }""")
        check(f"{tag} 弹窗：卡片背景 alpha = 1（不透明）", alpha_of(modal["bg"]) == 1.0, modal["bg"])
        check(f"{tag} 弹窗：卡片无 backdrop-filter", modal["bf"] in ("none", ""), modal["bf"])
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
    else:
        check(f"{tag} 弹窗：打开失败", False)

    # 5) 减少透明降级（用户设置）：不透明 --bg-1 + 无 blur
    pg.evaluate("document.documentElement.setAttribute('data-transparency','solid')")
    pg.wait_for_timeout(250)
    solid = pg.evaluate("""() => {
      const el = document.querySelector('.page[data-page="music"] .content-sheet') || document.querySelector('.content-sheet');
      const s = getComputedStyle(el);
      const bg1 = getComputedStyle(document.documentElement).getPropertyValue('--bg-1').trim();
      return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none', bg1 };
    }""")
    check(f"{tag} 减少透明：内容纸不透明（alpha = 1）", alpha_of(solid["bg"]) == 1.0, solid["bg"])
    check(f"{tag} 减少透明：backdrop-filter = none", solid["bf"] in ("none", ""), solid["bf"])
    check(f"{tag} 减少透明：背景 = --bg-1", parse_color(solid["bg"])[:3] == parse_color(solid["bg1"])[:3],
          f"{solid['bg']} vs {solid['bg1']}")
    shot(pg, VS / f"{tag}-solid.png")
    pg.evaluate("document.documentElement.setAttribute('data-transparency','glass')")

    # 5b) 只用系统媒体特性触发降级。模拟或读取失败时让用例失败。
    cdp = ctx.new_cdp_session(pg)
    cdp.send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]})
    pg.wait_for_timeout(250)
    red = pg.evaluate("""() => {
      const el = document.querySelector('.page[data-page="lib"] .content-sheet');
      const s = getComputedStyle(el);
      return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none',
               stored: localStorage.getItem('wamx-transparency'),
               app: document.documentElement.dataset.transparency,
               reduce: matchMedia('(prefers-reduced-transparency: reduce)').matches };
    }""")
    check(f"{tag} 系统减少透明：应用保持 glass 且系统 reduce 生效",
          red["stored"] == red["app"] == "glass" and red["reduce"], str(red))
    check(f"{tag} 系统减少透明：内容纸不透明 + 无 blur", alpha_of(red["bg"]) == 1.0 and red["bf"] in ("none", ""),
          f"{red['bg']} / {red['bf']}")

    ctx.close()


def run_win_preview(browser) -> None:
    """7) ?window=1 演示模式：模拟桌面壁纸下内容纸仍是玻璃（终态演示验收）。"""
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page()
        watch(pg, f"win-{theme}")
        pg.goto(BASE + "/?window=1", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        check(f"win-preview {theme}：html.win-preview 生效",
              pg.evaluate("document.documentElement.classList.contains('win-preview')"))
        st = sheet_style(pg, "lib")
        check(f"win-preview {theme}：内容纸仍为玻璃（alpha = 0.80）",
              st is not None and abs(alpha_of(st["bg"]) - 0.80) < 0.005, st and st["bg"])
        check(f"win-preview {theme}：backdrop-filter 含 blur(24px)",
              "blur(24px)" in (st or {}).get("bf", ""), (st or {}).get("bf"))
        shot(pg, SHOTS / f"win-preview-1366-{theme}.png")
        ctx.close()


def main() -> None:
    global BASE
    SHOTS.mkdir(parents=True, exist_ok=True)
    VS.mkdir(parents=True, exist_ok=True)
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
