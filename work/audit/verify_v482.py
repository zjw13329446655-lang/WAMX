"""v4.82 · 满窗卡片窗口（窗口 = 红框卡片本身）· 验收脚本。

背景：v4.80 的 frameless 是「透明窗口 + 26/12 留缝 + 圆角卡片」，真机上留缝透出 Mica/桌面，
像「应用外面还套了一层底」。v4.82 改为满窗形态：
  · 窗口尺寸 = 内容尺寸（1366×800 / 最小 1024×700），不再有留缝；
  · #app 铺满窗口但保留 30 圆角 + 1px 描边（窗口四角透桌面），无投影；
  · v4.87 起，顶部 64px 由拖拽区、窗口按钮、授权更新组与页面工具栏共用。
  · 最大化：贴屏、圆角/描边取消、标题带实底；减少透明：整窗实底。

覆盖：
1) URL 参数 → html[data-frame]（含 ?shell/?glass 组合）；无参数不落（浏览器 / Mac pywebview 不变）；
2) 窗口=卡片：#app 固定铺满（0,0,1366,800）+ 圆角 30 + 1px 描边 + 无投影 + transform 包含块；body 透明；
3) 64px 共享标题带透明，拖拽层覆盖全宽，控件能独立命中。
4) 侧栏、导航轨与内容纸从标题带下沿开始。
5) 窗口按钮：Windows 30×20 玻璃三枚右上、mac 12×12 红黄绿圆点左上（tokens --framectl-*、顺序 close/min/max）；
   aria-label 正确；浏览器无 IPC → 禁用 + data-frame-ipc=fail；
6) 最大化：圆角/描边取消、标题带实底、按钮切「还原」；
7) 减少透明（设置项 solid + 系统 prefers-reduced-transparency）：整窗实底、圆角取消、标题带实底无 blur；
8) 默认工作台背景（glass=brand）：背景渐变画在 #app 上；
9) 抽屉 / 弹窗仍落在卡片内；
10) 1366×800 / 1024×700 × 浅/深 × 四页：无横向滚动、console 0；截图 work/ui-shots/v4.82/；
11) 非 frameless（浏览器默认）：窗口 chrome 隐藏、#app 不固定、body 实底。

用法：.venv/bin/python work/audit/verify_v482.py
测试库建在 work/.cache/v482/，临时端口起服务，不碰真实 library，也不影响 8765。
"""
from __future__ import annotations

import json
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
CACHE = ROOT / "work" / ".cache" / "v482"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.82"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','%s'); } catch (e) {}")
WIN_PLATFORM_JS = "Object.defineProperty(navigator, 'platform', { get: () => 'Win32' });"
MAC_PLATFORM_JS = "Object.defineProperty(navigator, 'platform', { get: () => 'MacIntel' });"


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
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v482_%d.mp4" % i, ratio, w, h))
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
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v482_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v482_m%d.mp3" % i, 120.0 + i * 30, 1024 * 1024))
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


def new_ctx(browser, width: int, height: int, theme: str, transparency: str = "glass",
            platform: str | None = None):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % (theme, transparency))
    if platform == "win":
        ctx.add_init_script(WIN_PLATFORM_JS)
    elif platform == "mac":
        ctx.add_init_script(MAC_PLATFORM_JS)
    return ctx


def wait_ready(pg) -> None:
    pg.wait_for_timeout(900)
    for _ in range(60):
        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                       " return !s || getComputedStyle(s).display === 'none' || getComputedStyle(s).opacity === '0'; }"):
            return
        pg.wait_for_timeout(100)


def shot(pg, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"{name}.png"))


def no_hscroll(pg) -> dict:
    return pg.evaluate("() => { const d = document.documentElement;"
                       " return { doc: d.scrollWidth - d.clientWidth, body: document.body.scrollWidth - document.body.clientWidth }; }")


def app_geom(pg) -> dict:
    return pg.evaluate("""() => {
      const el = document.querySelector('#app');
      const cs = getComputedStyle(el); const r = el.getBoundingClientRect();
      return { pos: cs.position, x: r.x, y: r.y, w: r.width, h: r.height,
               radius: cs.borderTopLeftRadius, border: cs.borderTopWidth,
               shadow: cs.boxShadow, bg: cs.backgroundColor, transform: cs.transform };
    }""")


def rect(pg, sel: str):
    return pg.evaluate("""(sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
      return { x: r.x, y: r.y, w: r.width, h: r.height, display: cs.display,
               bg: cs.backgroundColor, radius: cs.borderTopLeftRadius, blur: cs.backdropFilter };
    }""", sel)


def test_attr(browser) -> None:
    print("[A] URL 参数 → data-frame")
    for query, expect in (("?frame=frameless", "frameless"),
                          ("?shell=tauri&glass=native&frame=frameless", "frameless"),
                          ("", None)):
        ctx = new_ctx(browser, 1366, 800, "light")
        pg = ctx.new_page()
        pg.goto(BASE + "/" + query, wait_until="domcontentloaded")
        wait_ready(pg)
        got = pg.evaluate("() => document.documentElement.getAttribute('data-frame')")
        check(f"{query or '无参数'}：data-frame={expect}", got == expect, str(got))
        if "shell=tauri" in query:
            glass = pg.evaluate("() => document.documentElement.getAttribute('data-glass')")
            check("?shell=tauri&glass=native：data-glass=native", glass == "native", str(glass))
        ctx.close()


def test_layout(browser) -> None:
    print("[B] 窗口=卡片：铺满 / 圆角 30 / 描边 / 无投影 / 64px 共享标题带")
    ctx = new_ctx(browser, 1366, 800, "light")
    pg = ctx.new_page()
    watch(pg, "layout")
    pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
    wait_ready(pg)
    app = app_geom(pg)
    check("#app 固定定位", app and app["pos"] == "fixed", app and app["pos"])
    check("窗口=卡片：#app 铺满 1366×800（无留缝）",
          app and abs(app["x"]) < 1 and abs(app["y"]) < 1 and abs(app["w"] - 1366) < 1 and abs(app["h"] - 800) < 1,
          app and f'{app["x"]:.0f},{app["y"]:.0f} {app["w"]:.0f}×{app["h"]:.0f}')
    check("#app 圆角 30（保留卡片圆角）", app and app["radius"] == "30px", app and app["radius"])
    check("#app 1px 描边", app and app["border"] == "1px", app and app["border"])
    check("#app 无投影（窗口边缘裁切）", app and app["shadow"] in ("none", ""), app and app["shadow"])
    check("#app 建立包含块（transform）", app and app["transform"] not in ("none", ""), app and app["transform"][:30])
    body = pg.evaluate("() => getComputedStyle(document.body).backgroundColor")
    check("body 透明（四角透桌面）", body == "rgba(0, 0, 0, 0)", body)
    tb = rect(pg, ".frame-chrome")
    check("标题带显示、高 64、位置贴卡片顶",
          tb and tb["display"] == "flex" and abs(tb["h"] - 64) < 1 and abs(tb["y"] - 1) < 1.5,
          tb and f'{tb["display"]} h={tb["h"]:.0f} y={tb["y"]:.0f}')
    check("共享标题带不叠加第二层玻璃",
          tb and tb["bg"] == "rgba(0, 0, 0, 0)" and tb["blur"] == "none", str(tb))
    search = rect(pg, '.page[data-page="lib"] .search-wrap')
    check("共享标题带内的搜索框保持 42% 玻璃与 24px 模糊",
          search and "0.42" in search["bg"] and "blur(24px)" in search["blur"], str(search))
    bar = pg.evaluate("""() => { const b = document.querySelector('.frame-bar'); const t = document.querySelector('.frame-chrome');
      if (!b || !t) return null; const r = b.getBoundingClientRect(), tr = t.getBoundingClientRect();
      return { drag: b.getAttribute('data-tauri-drag-region'), same: Math.abs(r.width - tr.width) < 1 && Math.abs(r.height - tr.height) < 1 }; }""")
    check("拖拽区覆盖整个标题带（data-tauri-drag-region=deep）",
          bar and bar["drag"] == "deep" and bar["same"], bar and str(bar))
    hits = pg.evaluate("""() => {
      const atCenter = sel => {
        const el = document.querySelector(sel), r = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
      };
      const hit = document.elementFromPoint(innerWidth/2, 6);
      return { drag: hit.matches('.frame-bar'),
               actions: ['.access-license','.access-update','.page[data-page="lib"] .search-wrap input',
                         '.lib-import button'].every(atCenter) };
    }""")
    check("标题带空白处可拖拽，授权、更新、搜索与导入入口不被遮挡", all(hits.values()), str(hits))
    tools = rect(pg, ".access-tools")
    check("授权与更新组在标题带内垂直居中",
          abs(tools["y"] + tools["h"]/2 - tb["y"] - tb["h"]/2) < 1, str(tools))
    pad = pg.evaluate("() => getComputedStyle(document.querySelector('.app-shell')).paddingTop")
    check("44px 工具栏居中，顶部留 10px", pad == "10px", pad)
    for sel in (".app-shell > .side-panel", ".app-shell > .rail", '.page[data-page="lib"] .content-sheet'):
        box = rect(pg, sel)
        check(f"{sel} 顶部对齐标题带下沿", box and abs(box["y"] - tb["y"] - tb["h"]) < 1, str(box))
    shot(pg, "frameless-mac-light")
    ctx.close()


def test_buttons(browser) -> None:
    print("[C] 窗口按钮：mac 红黄绿左上 / Windows 玻璃三枚右上")
    # macOS 形态
    ctx = new_ctx(browser, 1366, 800, "light", platform="mac")
    pg = ctx.new_page()
    pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
    wait_ready(pg)
    mac = pg.evaluate("""() => {
      const os = document.documentElement.getAttribute('data-frame-os');
      const btns = [...document.querySelectorAll('.frame-btn')];
      return {
        os,
        list: btns.map(b => { const r = b.getBoundingClientRect(); const cs = getComputedStyle(b);
          return { act: b.getAttribute('data-frame-act'), x: r.x, w: r.width, h: r.height,
                   radius: cs.borderRadius, bg: cs.backgroundColor, aria: b.getAttribute('aria-label') }; }),
        tools: document.querySelector('.access-tools').getBoundingClientRect().toJSON(),
      };
    }""")
    check("mac：data-frame-os=mac", mac["os"] == "mac", str(mac["os"]))
    check("mac：三枚 12×12 圆点", all(abs(b["w"] - 12) < 1 and abs(b["h"] - 12) < 1 and b["radius"] == "50%" for b in mac["list"]),
          str([(b["w"], b["h"], b["radius"]) for b in mac["list"]]))
    colors = {b["act"]: b["bg"] for b in mac["list"]}
    check("mac：红黄绿三色 = tokens --framectl-*",
          colors.get("close") == "rgb(255, 95, 87)" and colors.get("min") == "rgb(254, 188, 46)"
          and colors.get("max") == "rgb(40, 200, 64)", str(colors))
    xs = {b["act"]: b["x"] for b in mac["list"]}
    check("mac：按钮在左、顺序 关闭→最小化→最大化",
          xs["close"] < xs["min"] < xs["max"] < 80, str(xs))
    check("mac：授权与更新组避开红黄绿和页面工具栏",
          mac["tools"]["x"] >= max(xs.values()) + 12 and
          mac["tools"]["right"] <= rect(pg, '.page[data-page="lib"] .content-head')["x"], str(mac["tools"]))
    aria_ok = all(b["aria"] in ("最小化", "最大化", "关闭") for b in mac["list"])
    check("mac：aria-label 三个齐全", aria_ok, str([b["aria"] for b in mac["list"]]))
    shot(pg, "frameless-mac-buttons")
    ctx.close()

    # Windows 形态
    ctx = new_ctx(browser, 1366, 800, "light", platform="win")
    pg = ctx.new_page()
    pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
    wait_ready(pg)
    win = pg.evaluate("""() => {
      const os = document.documentElement.getAttribute('data-frame-os');
      const btns = [...document.querySelectorAll('.frame-btn')];
      const tb = document.querySelector('.frame-chrome').getBoundingClientRect();
      return {
        os,
        list: btns.map(b => { const r = b.getBoundingClientRect(); const cs = getComputedStyle(b);
          const svg = b.querySelector('svg'); return { act: b.getAttribute('data-frame-act'), x: r.x, right: r.right,
                   w: r.width, h: r.height, radius: cs.borderRadius, bg: cs.backgroundColor,
                   svg: svg ? getComputedStyle(svg).display : null }; }),
        tbRight: tb.right, tools: document.querySelector('.access-tools').getBoundingClientRect().toJSON(),
      };
    }""")
    check("win：无 data-frame-os（默认 Windows 形态）", win["os"] is None, str(win["os"]))
    check("win：三枚 30×20 玻璃按钮", all(abs(b["w"] - 30) < 1 and abs(b["h"] - 20) < 1 for b in win["list"]),
          str([(b["w"], b["h"]) for b in win["list"]]))
    check("win：按钮组贴标题带右侧（右缘 ≈ 卡片右 - 12）",
          all(b["right"] <= win["tbRight"] - 11 for b in win["list"]), f'{max(b["right"] for b in win["list"]):.0f} / {win["tbRight"]:.0f}')
    check("win：按钮图标显示", all(b["svg"] == "block" for b in win["list"]), str([b["svg"] for b in win["list"]]))
    head = rect(pg, '.page[data-page="lib"] .content-head')
    check("win：授权与更新组、页面工具栏、窗口控件从左向右不重叠",
          win["tools"]["right"] <= head["x"] and head["x"] + head["w"] <= min(b["x"] for b in win["list"]), str(head))
    ipc = pg.evaluate("() => document.getElementById('frameChrome').getAttribute('data-frame-ipc')")
    check("浏览器内 IPC 不可用标记 data-frame-ipc=fail", ipc == "fail", ipc)
    disabled = pg.evaluate("() => Array.from(document.querySelectorAll('.frame-btn')).every(b => b.disabled)")
    check("IPC 不可用时按钮禁用（不误点）", disabled, str(disabled))
    shot(pg, "frameless-win-buttons")
    ctx.close()


def test_maximized(browser) -> None:
    print("[D] 最大化：贴满、圆角/描边取消、标题带实底、按钮切「还原」")
    ctx = new_ctx(browser, 1366, 800, "light", platform="win")
    pg = ctx.new_page()
    pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
    wait_ready(pg)
    pg.evaluate("() => document.documentElement.setAttribute('data-maximized', '')")
    pg.wait_for_timeout(300)
    app = app_geom(pg)
    check("最大化：#app 仍铺满、圆角取消", app and app["radius"] == "0px", app and app["radius"])
    tb = rect(pg, ".frame-chrome")
    check("最大化：标题带实底 --bg-0、无 blur", tb and tb["bg"] not in ("rgba(0, 0, 0, 0)", "transparent")
          and tb["blur"] in ("none", ""), tb and f'{tb["bg"]} / {tb["blur"]}')
    restore = pg.evaluate("""() => { const el = document.querySelector('[data-frame-act="max"] .ico-restore');
      if (!el) return null; return getComputedStyle(el).display; }""")
    check("最大化：「还原」图标显示", restore == "block", str(restore))
    shot(pg, "frameless-maximized")
    ctx.close()


def test_downgrade(browser) -> None:
    print("[E] 减少透明：整窗实底、圆角取消、标题带实底")
    for mode in ("solid", "system"):
        ctx = new_ctx(browser, 1366, 800, "light", "solid" if mode == "solid" else "glass")
        pg = ctx.new_page()
        pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
        wait_ready(pg)
        if mode == "system":
            cdp = ctx.new_cdp_session(pg)
            cdp.send("Emulation.setEmulatedMedia", {"features": [
                {"name": "prefers-reduced-transparency", "value": "reduce"}]})
            pg.wait_for_timeout(300)
        app = app_geom(pg)
        tb = rect(pg, ".frame-chrome")
        bg0 = pg.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--bg-0').trim()")
        check(f"[{mode}] 减少透明：#app 实底（--bg-0）",
              app and app["bg"] not in ("rgba(0, 0, 0, 0)", "transparent"), app and app["bg"])
        check(f"[{mode}] 减少透明：圆角取消", app and app["radius"] == "0px", app and app["radius"])
        check(f"[{mode}] 减少透明：标题带实底无 blur",
              tb and tb["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and tb["blur"] in ("none", ""),
              tb and f'{tb["bg"]} / {tb["blur"]}')
        if mode == "solid":
            shot(pg, "frameless-solid")
        ctx.close()


def test_brand_card(browser) -> None:
    print("[F] 品牌浅底降级：渐变画在 #app 上")
    ctx = new_ctx(browser, 1366, 800, "light")
    pg = ctx.new_page()
    pg.goto(BASE + "/?shell=tauri&glass=brand&frame=frameless", wait_until="networkidle")
    wait_ready(pg)
    img = pg.evaluate("() => getComputedStyle(document.querySelector('#app')).backgroundImage")
    check("品牌浅底画在 #app 上（渐变）", "gradient" in img, img[:60])
    ctx.close()


def test_overlays_inside_card(browser) -> None:
    print("[G] 抽屉 / 弹窗落在卡片内")
    ctx = new_ctx(browser, 1366, 800, "light")
    pg = ctx.new_page()
    pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
    wait_ready(pg)
    pg.locator(".rail [aria-label='任务后台']").click()
    pg.wait_for_timeout(700)
    pg.locator(".config-col .fw-row").first.click()
    pg.wait_for_timeout(200)
    pg.locator(".task-next").click()
    pg.locator(".pack-drawer").wait_for(state="visible", timeout=3000)
    # visible 可能仍处于进场首帧。等动画结束且连续两帧位置和尺寸相同，再按原边界测量。
    pg.locator(".pack-drawer").evaluate("""el => new Promise((resolve, reject) => {
        let previous;
        const start = performance.now();
        const timeout = () => reject(new Error("5 秒内抽屉进场未结束或几何未稳定"));
        const timer = setTimeout(timeout, 5000);
        requestAnimationFrame(function frame() {
            if (performance.now() - start >= 5000) return timeout();
            if (!el.isConnected) return reject(new Error("抽屉在测量前被移除"));
            if (el.classList.contains("packdrawer-enter-active") ||
                el.getAnimations().some(a => a.playState !== "finished")) {
                previous = null;
            } else {
                const r = el.getBoundingClientRect();
                const current = [r.x, r.y, r.width, r.height];
                if (previous && current.every((n, i) => n === previous[i])) {
                    clearTimeout(timer);
                    return resolve();
                }
                previous = current;
            }
            requestAnimationFrame(frame);
        });
    })""")
    drawer = rect(pg, ".pack-drawer")
    inside = drawer and drawer["x"] >= -1 and drawer["y"] >= -1 and drawer["x"] + drawer["w"] <= 1367 and drawer["y"] + drawer["h"] <= 801
    check("输出与包装抽屉在卡片内", inside, drawer and f'{drawer["x"]:.0f},{drawer["y"]:.0f} {drawer["w"]:.0f}×{drawer["h"]:.0f}')
    check("包装抽屉打开时授权组不会覆盖抽屉", not pg.locator(".access-tools").is_visible())
    shot(pg, "frameless-drawer")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(400)
    # 素材详情弹窗
    pg.locator(".rail [aria-label='素材库']").click()
    pg.wait_for_timeout(600)
    pg.locator('.page[data-page="lib"] .card').first.click()
    check("单击只选择，不自动打开审片", not pg.locator(".review").count())
    pg.keyboard.press("Space")
    pg.locator(".review").wait_for(state="visible")
    modal = rect(pg, ".review")
    inside2 = modal and modal["x"] >= -1 and modal["y"] >= -1 and modal["x"] + modal["w"] <= 1367 and modal["y"] + modal["h"] <= 801
    check("素材详情弹窗在卡片内", inside2, modal and f'{modal["x"]:.0f},{modal["y"]:.0f} {modal["w"]:.0f}×{modal["h"]:.0f}')
    shot(pg, "frameless-modal")
    for selector in (".access-license", ".access-update"):
        pg.locator(selector).click(timeout=5000)
        pg.locator(".access-modal").wait_for(state="visible", timeout=3000)
        check(f"审片时 {selector} 可用，审片层暂停接收输入", pg.locator(".review").evaluate("el => el.inert"))
        pg.keyboard.press("Escape")
        pg.locator(".access-modal").wait_for(state="hidden", timeout=3000)
        check(f"关闭 {selector} 后返回审片", pg.locator(".review").evaluate("el => !el.inert"))

    ctx.close()


def test_material_corners(browser) -> None:
    """实测四角像素并核对页面交给 Mac 的逻辑点，避免只检查 #app 而漏掉底层。"""
    import io
    from PIL import Image

    print("[G2] 原生材质半径、柔化层和品牌背景同步")
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1024, 700, theme, platform="mac")
        ctx.add_init_script("""window.radii = [];
            window.__TAURI__ = {core:{invoke:async (cmd, args) => {
                if (cmd === 'license_status') return {status:'licensed'};
                if (cmd === 'set_material_theme') window.radii.push(args.radius);
            }}};""")
        pg = ctx.new_page()
        for glass in ("native", "brand"):
            pg.goto(BASE + "/?frame=frameless&glass=" + glass, wait_until="networkidle")
            wait_ready(pg)
            pg.locator("#splash").wait_for(state="hidden", timeout=10000)
            for mode, radius in (("normal", 30), ("max", 0), ("restore", 30), ("solid", 0), ("custom", 23)):
                pg.evaluate("""m => {
                    const root = document.documentElement;
                    root.toggleAttribute("data-maximized", m === "max");
                    root.dataset.transparency = m === "solid" ? "solid" : "glass";
                    if (m === "custom") root.style.setProperty("--r-6","23px");
                }""", mode)
                vals = pg.evaluate("""() => ['#app','.glass-wash'].map(sel =>
                    parseFloat(getComputedStyle(document.querySelector(sel)).borderTopLeftRadius))""")
                if glass == "native":
                    vals.append(pg.evaluate("window.radii.at(-1)"))
                else:
                    surface = pg.evaluate("""() => {
                        const style = (s, pseudo) => getComputedStyle(document.querySelector(s), pseudo);
                        return {
                            gradient: style('#app').backgroundImage.includes('radial-gradient'),
                            wash: style('.glass-wash').display,
                            title: style('.frame-chrome').backgroundColor,
                            mark: style('.rail .nav-pill','::before').backgroundImage,
                            icon: style('.rail-btn.active svg').stroke
                        };
                    }""")
                    check(f"{theme}/{mode}：固定背景贯穿标题栏，关闭桌面柔化层",
                          surface["gradient"] == (mode != "solid") and surface["wash"] == "none"
                          and (surface["title"] == "rgba(0, 0, 0, 0)") == (mode != "solid"),
                          str(surface))
                    if mode == "normal":
                        check(f"{theme}：导航指示与图标使用极光渐变",
                              "linear-gradient" in surface["mark"] and "wamx-aurora" in surface["icon"],
                              str(surface))
                # 截取切换完成后的稳态，避免把从实色过渡到透明时的帧当作漏底。
                img = Image.open(io.BytesIO(pg.screenshot(omit_background=True, animations="disabled"))).convert("RGBA")
                alpha = [img.getpixel((x, y))[3] for x in (2, img.width-3) for y in (2, img.height-3)]
                check(f"{theme}/{glass}/{mode}：半径与四角透明度",
                      all(v == radius for v in vals) and all((a == 0) == bool(radius) for a in alpha),
                      f"radius={vals}, alpha={alpha}")
        ctx.close()


def test_four_pages(browser) -> None:
    print("[H] 四页 × 1366×800 / 1024×700 × 浅深：无横向滚动")
    for w, h in ((1366, 800), (1024, 700)):
        for theme in ("light", "dark"):
            ctx = new_ctx(browser, w, h, theme)
            pg = ctx.new_page()
            watch(pg, f"{w}-{theme}")
            pg.goto(BASE + "/?frame=frameless", wait_until="networkidle")
            wait_ready(pg)
            bad = []
            overlaps = []
            for key, label in PAGES:
                if key != "lib":
                    pg.locator(f".rail [aria-label='{label}']").click()
                    pg.wait_for_timeout(600)
                tools = rect(pg, ".access-tools")
                head = rect(pg, f'.page[data-page="{key}"] .content-head')
                if not tools or not head or tools["x"] + tools["w"] > head["x"] + 1:
                    overlaps.append(label)
                hs = no_hscroll(pg)
                if hs["doc"] > 0 or hs["body"] > 0:
                    bad.append(f"{label}:{hs}")
                if w == 1366 and theme == "light":
                    shot(pg, f"frameless-{key}-1366")
            check(f"{w}×{h} {theme}：四页无横向滚动", not bad, ",".join(bad))
            check(f"{w}×{h} {theme}：四页授权与更新组均避开页面操作", not overlaps, ",".join(overlaps))
            if w == 1024:
                shot(pg, f"frameless-1024-{theme}")
            ctx.close()


def test_non_frameless(browser) -> None:
    print("[I] 非 frameless（浏览器默认）不变")
    ctx = new_ctx(browser, 1366, 800, "light")
    pg = ctx.new_page()
    pg.goto(BASE + "/", wait_until="networkidle")
    wait_ready(pg)
    chrome = pg.evaluate("() => getComputedStyle(document.querySelector('.frame-chrome')).display")
    check("非 frameless：窗口 chrome 隐藏", chrome == "none", chrome)
    check("浏览器开发预览保留授权与更新入口", pg.locator(".access-tools button:visible").count() == 2)
    app = app_geom(pg)
    check("非 frameless：#app 不固定定位", app and app["pos"] == "static", app and app["pos"])
    body = pg.evaluate("() => getComputedStyle(document.body).backgroundColor")
    check("非 frameless：body 仍是 --bg-0 实底", body not in ("rgba(0, 0, 0, 0)", "transparent"), body)
    ctx.close()


def main() -> int:
    print("v4.82 满窗卡片窗口验收")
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
    global BASE
    BASE = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                test_attr(browser)
                test_layout(browser)
                test_buttons(browser)
                test_maximized(browser)
                test_downgrade(browser)
                test_brand_card(browser)
                test_overlays_inside_card(browser)
                test_material_corners(browser)
                test_four_pages(browser)
                test_non_frameless(browser)
            finally:
                browser.close()
        check("console / pageerror 共 0 条", not ERRORS, "; ".join(ERRORS[:3]))
    finally:
        proc.kill()
        time.sleep(0.3)
    total = len(RESULTS); passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
