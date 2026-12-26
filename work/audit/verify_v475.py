"""WAMX 0.9.13 · 搜索框聚焦态回归（沿用 v4.75 验收入口）。

检查素材库、音乐库、选材和选曲四处搜索的鼠标、键盘和弹窗自动聚焦。
聚焦须可辨识，输入框与外胶囊不能叠加焦点圈，也不能出现黑白硬边。
覆盖 1366×768 / 1024×700、浅深主题、四页溢出及 ?window=1 窗口模拟。

用法：.venv/bin/python work/audit/verify_v475.py
测试库建在 work/.cache/v475/，不碰真实 library；截图写到 work/ui-shots/v4.75/。
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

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


def search_state(field) -> dict:
    """等搜索框自身的过渡结束再取样，不依赖固定动画时长。"""
    return field.evaluate(r"""async input => {
      const wrap = input.closest('.search-wrap');
      await new Promise(requestAnimationFrame);
      const animations = wrap.getAnimations({subtree:true});
      await Promise.allSettled(animations.filter(a => a.effect.getTiming().iterations !== Infinity)
                                         .map(a => a.finished));
      const ws = getComputedStyle(wrap), inputStyle = getComputedStyle(input);
      // 将透明色和 color-mix 合成到当前主题的底色上，防止把浅色玻璃边误判为白框。
      const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently:true});
      const rgb = (...layers) => {
        ctx.clearRect(0, 0, 1, 1);
        for (const c of layers) { ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1); }
        return Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3);
      };
      const base = [ws.getPropertyValue('--bg-1').trim(), ws.backgroundColor];
      const surface = (style, layers) => {
        const bg = rgb(...layers);
        const hardEdge = color => {
          const edge = rgb(...layers, color);
          // 仅拦截与表面反差大的近黑白描边。品牌色提示及柔和分隔线可以保留。
          return Math.max(...edge) - Math.min(...edge) < 32 &&
                 edge.every((value, i) => Math.abs(value - bg[i]) > 90);
        };
        const edges = ['Top', 'Right', 'Bottom', 'Left'].filter(side =>
          parseFloat(style['border' + side + 'Width']) > 0 &&
          hardEdge(style['border' + side + 'Color']));
        if (style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0 &&
            hardEdge(style.outlineColor)) edges.push('outline');
        // 零偏移、零模糊、正扩散的 shadow 才是环。忽略浮片投影和内高光。
        const rings = Array.from(style.boxShadow.matchAll(
          /([a-z]+\([^()]*\))\s+0px 0px 0px ([\d.]+)px/g
        )).filter(m => parseFloat(m[2]) > 0);
        if (rings.some(m => hardEdge(m[1]))) edges.push('box-shadow');
        return {edges, ring: rings.length > 0,
                paint: {bg, color:style.color, border:style.borderTop,
                        outline:style.outline, shadow:style.boxShadow}};
      };
      const inside = [...base, inputStyle.backgroundColor];
      const inner = surface(inputStyle, inside);
      return {active: document.activeElement === input,
              caret: rgb(...inside, inputStyle.caretColor).some((v, i) => v !== inner.paint.bg[i]),
              outer: surface(ws, base), inner,
              icon: getComputedStyle(wrap.querySelector('svg')).color,
              widths: [wrap.offsetWidth, input.offsetWidth]};
    }""")


def check_focused(tag: str, state: dict, idle: dict) -> None:
    outer, inner = state["outer"], state["inner"]
    check(f"{tag} 输入框持有焦点且光标可见", state["active"] and state["caret"])
    check(f"{tag} 内外无黑白硬边", not outer["edges"] and not inner["edges"],
          [outer["edges"], inner["edges"]])
    check(f"{tag} 输入框与胶囊不叠加焦点圈", not (outer["ring"] and inner["ring"]),
          [outer["paint"]["shadow"], inner["paint"]["shadow"]])
    check(f"{tag} 聚焦有视觉反馈",
          any(state[k]["paint"] != idle[k]["paint"] for k in ("outer", "inner"))
          or state["icon"] != idle["icon"] or state["widths"] != idle["widths"])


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


def check_focus_states(pg, field, tag: str, shot: str, *, autofocus: bool = False) -> None:
    # 避开悬停效果，确保测到的差异来自聚焦。
    pg.mouse.move(0, 0)
    if autofocus:
        expect(field).to_be_focused()
        auto = search_state(field)
    field.blur()
    idle = search_state(field)
    if autofocus:
        check_focused(f"{tag} 自动聚焦", auto, idle)
    field.click()
    pg.mouse.move(0, 0)
    check_focused(f"{tag} 点击", search_state(field), idle)
    pg.screenshot(path=str(SHOTS / shot))

    pg.keyboard.press("Tab")
    blur = search_state(field)
    check(f"{tag} Tab 移走焦点并恢复原样",
          not blur["active"] and all(blur[k]["paint"] == idle[k]["paint"] for k in ("outer", "inner")))
    pg.keyboard.press("Shift+Tab")
    check_focused(f"{tag} Shift+Tab 返回", search_state(field), idle)
    field.blur()


def check_modal_search(pg, tag: str) -> None:
    pg.locator(".rail [aria-label='框架库']").click()
    pg.locator(".page[data-page='fw'] .content-head button", has_text="添加候选").first.click()
    picker = pg.locator(".modal .picker-filters .search-wrap input")
    check_focus_states(pg, picker, f"{tag} 选材", f"modal-focus-{tag}.png", autofocus=True)
    pg.keyboard.press("Escape")
    picker.wait_for(state="hidden")

    pg.locator(".rail [aria-label='任务后台']").click()
    pg.locator(".task-next").click()
    pg.locator(".pd-nav [data-sec='audio']").click()
    pg.get_by_role("button", name="选择音乐…").click()
    music = pg.locator(".modal .music-pick-tools .search-wrap input")
    check_focus_states(pg, music, f"{tag} 选曲", f"music-modal-focus-{tag}.png", autofocus=True)
    pg.keyboard.press("Escape")
    music.wait_for(state="hidden")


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
        pg.screenshot(path=str(SHOTS / f"{key}-{tag}.png"))

        if key in ("lib", "music"):
            check_search(pg, tag, key)
            field = pg.locator(f".page[data-page='{key}'] .content-head .search-wrap input")
            shot = "head" if key == "lib" else "music-head"
            check_focus_states(pg, field, f"{tag} {label}", f"{shot}-focus-{tag}.png")

    check_modal_search(pg, tag)
    ctx.close()


def run_win_preview(browser) -> None:
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page()
        watch(pg, f"win-{theme}")
        pg.goto(BASE + "/?window=1", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        wait_splash(pg)
        field = pg.locator(".page[data-page='lib'] .content-head .search-wrap input")
        check_focus_states(pg, field, f"win-preview {theme}", f"win-preview-focus-1366-{theme}.png")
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
