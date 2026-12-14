"""v4.80 · 无边框圆角窗口（frameless）· 验收脚本。

**DEPRECATED（v4.82，2026-12-12）**：v4.82 起窗口改为满窗卡片形态（窗口 = 卡片、无留缝、
标题带在卡片内），本脚本断言的「26/12 留缝 / 投影 / 留缝拖拽条」已不存在。
新验收脚本 = `work/audit/verify_v482.py`（51/51）。本文件仅作历史留档，不再纳入回归。
-----------------------------------------------------------------------------


背景：产品要「窗口像一张悬浮的圆角卡片」——玻璃（v4.79）已真机生效，剩下窗口外壳：去系统标题栏 +
自绘圆角/投影/留缝 + 自绘窗口按钮。壳层 `decorations(false)` 后在导航 URL 追加 `&frame=frameless`，
页面据 `html[data-frame="frameless"]` 把 #app 变成圆角卡片（顶部 26 / 左右下 12 留缝透桌面），
顶部留缝是拖拽条 + 窗口按钮（web/static/frame.js 接 Tauri IPC）。

覆盖：
1) URL 参数 → html[data-frame]；无参数不落（浏览器 / Mac 客户端行为不变）；
2) frameless：body 透明、#app 固定定位 + 留缝 26/12/12/12 + 圆角 30 + 外投影 + `transform`（让内部
   fixed 抽屉/弹窗以卡片为包含块）；.glass-wash 与 .splash 收进卡片；
3) 窗口按钮：3 个 30×20、可聚焦、aria-label 正确；浏览器（无 Tauri IPC）下自动禁用并标 data-frame-ipc=fail；
4) 最大化态（html[data-maximized]）：卡片贴满（留缝只剩顶部）、圆角/投影取消、按钮图标切「还原」；
5) 减少透明（设置项 + 系统 prefers-reduced-transparency）：整窗实底、圆角/投影取消；
6) 品牌浅底降级（glass=brand）：浅底画在卡片上（#app 有渐变），留缝仍透明；
7) 抽屉 / 弹窗在 frameless 下仍落在卡片内（不被留缝裁掉、不溢出卡片）；
8) 1390×838（= 1366×800 内容 + 留缝）与 1048×738（= 1024×700 + 留缝）× 浅/深 × 四页：无横向滚动、console 0；
9) 截图：work/ui-shots/v4.80/（frameless 浅/深、抽屉、最大化、品牌浅底、1024）。

用法：.venv/bin/python work/audit/verify_v480.py
测试库建在 work/.cache/v480/，临时端口起服务，不碰真实 library，也不影响 8765。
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
CACHE = ROOT / "work" / ".cache" / "v480"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.80"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','%s'); } catch (e) {}")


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
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v480_%d.mp4" % i, ratio, w, h))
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
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v480_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v480_m%d.mp3" % i, 120.0, 1024 * 1024))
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


def new_ctx(browser, width: int, height: int, theme: str, transparency: str = "glass"):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % (theme, transparency))
    return ctx


def px(v: str) -> float:
    m = re.match(r"([0-9.]+)px", (v or "").strip())
    return float(m.group(1)) if m else -1.0


def rect(pg, sel: str) -> dict | None:
    return pg.evaluate("""(sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const b = el.getBoundingClientRect(), s = getComputedStyle(el);
      return {x: b.x, y: b.y, w: b.width, h: b.height,
              radius: s.borderTopLeftRadius, shadow: s.boxShadow, pos: s.position,
              display: s.display, bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || "",
              transform: s.transform, visibility: s.visibility};
    }""", sel)


def shot(pg, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / name))


def test_attr(browser) -> None:
    print("[A] URL 参数 → data-frame")
    for query, expect, label in [
        ("", None, "无参数（浏览器 / Mac 客户端形态）"),
        ("?shell=tauri&glass=native&frame=frameless", "frameless", "壳传入 frame=frameless"),
        ("?frame=other", None, "未知值不落属性"),
    ]:
        ctx = new_ctx(browser, 1390, 838, "light")
        pg = ctx.new_page(); watch(pg, "attr")
        pg.goto(BASE + "/" + query, wait_until="networkidle"); pg.wait_for_timeout(500)
        got = pg.evaluate("() => document.documentElement.getAttribute('data-frame')")
        check(f"{label}：data-frame={expect}", got == expect, str(got))
        ctx.close()


def test_layout(browser) -> None:
    print("[B] frameless 布局：卡片留缝 / 圆角 / 投影 / 包含块")
    ctx = new_ctx(browser, 1390, 838, "light")
    pg = ctx.new_page(); watch(pg, "layout")
    pg.goto(BASE + "/?shell=tauri&glass=native&frame=frameless", wait_until="networkidle")
    pg.wait_for_timeout(900)
    app = rect(pg, "#app")
    check("#app 固定定位（position:fixed）", app and app["pos"] == "fixed", app and app["pos"])
    check("#app 留缝 26/12/12/12",
          app and abs(app["x"] - 12) < 1 and abs(app["y"] - 26) < 1
          and abs(app["w"] - 1366) < 1 and abs(app["h"] - 800) < 1,
          app and f'{app["x"]:.0f},{app["y"]:.0f} {app["w"]:.0f}×{app["h"]:.0f}')
    check("#app 圆角 30", app and abs(px(app["radius"]) - 30) < 1, app and app["radius"])
    check("#app 有外投影", app and app["shadow"] not in ("none", ""), app and app["shadow"][:40])
    check("#app 建立包含块（transform）", app and app["transform"] not in ("none", ""), app and app["transform"][:30])
    body = pg.evaluate("() => getComputedStyle(document.body).backgroundColor")
    check("body 透明（留缝透桌面）", body == "rgba(0, 0, 0, 0)", body)
    check("frame-chrome 显示", (rect(pg, ".frame-chrome") or {}).get("display") == "block")
    check("顶部拖拽条 26 高、带 data-tauri-drag-region",
          pg.evaluate("() => { const b = document.querySelector('.frame-bar'); return !!b && b.getAttribute('data-tauri-drag-region') === 'deep' && Math.abs(b.getBoundingClientRect().height - 26) < 1; }"))
    wash = rect(pg, ".glass-wash")
    check("柔化层收进卡片（与 #app 同留缝）",
          wash and abs(wash["x"] - 12) < 1 and abs(wash["y"] - 26) < 1,
          wash and f'{wash["x"]:.0f},{wash["y"]:.0f} {wash["w"]:.0f}×{wash["h"]:.0f}')
    ctx.close()


def test_buttons(browser) -> None:
    print("[C] 自绘窗口按钮（浏览器下 IPC 不可用 → 禁用降级）")
    ctx = new_ctx(browser, 1390, 838, "light")
    pg = ctx.new_page(); watch(pg, "buttons")
    pg.goto(BASE + "/?shell=tauri&glass=native&frame=frameless", wait_until="networkidle")
    pg.wait_for_timeout(900)
    for act, label in (("min", "最小化"), ("max", "最大化"), ("close", "关闭")):
        r = rect(pg, f'[data-frame-act="{act}"]')
        ok = r and abs(r["w"] - 30) < 1 and abs(r["h"] - 20) < 1
        aria = pg.evaluate(f"() => document.querySelector('[data-frame-act=\"{act}\"]').getAttribute('aria-label')")
        check(f"{label}按钮 30×20 + aria-label={label}", ok and aria == label, r and f'{r["w"]:.0f}×{r["h"]:.0f} {aria}')
    ipc = pg.evaluate("() => document.getElementById('frameChrome').getAttribute('data-frame-ipc')")
    check("浏览器内 IPC 不可用标记 data-frame-ipc=fail", ipc == "fail", ipc)
    disabled = pg.evaluate("() => Array.from(document.querySelectorAll('.frame-btn')).every(b => b.disabled)")
    check("IPC 不可用时按钮禁用（不误点）", disabled, str(disabled))
    shot(pg, "01-frameless-浅色-1390.png")
    ctx.close()


def test_maximized(browser) -> None:
    print("[D] 最大化态：卡片贴满、留缝只剩顶部、按钮切「还原」")
    ctx = new_ctx(browser, 1390, 838, "light")
    pg = ctx.new_page(); watch(pg, "max")
    pg.goto(BASE + "/?shell=tauri&glass=native&frame=frameless", wait_until="networkidle")
    pg.wait_for_timeout(800)
    pg.evaluate("() => document.documentElement.setAttribute('data-maximized','')")
    pg.wait_for_timeout(200)
    app = rect(pg, "#app")
    check("最大化：卡片贴满（左/右/下 0，顶部留 26）",
          app and abs(app["x"]) < 1 and abs(app["y"] - 26) < 1
          and abs(app["w"] - 1390) < 1 and abs(app["h"] - 812) < 1,
          app and f'{app["x"]:.0f},{app["y"]:.0f} {app["w"]:.0f}×{app["h"]:.0f}')
    check("最大化：圆角/投影取消", app and px(app["radius"]) < 1 and app["shadow"] in ("none", ""),
          app and f'{app["radius"]} / {app["shadow"][:20]}')
    restore = pg.evaluate("""() => { const el = document.querySelector('[data-frame-act="max"] .ico-restore');
      return el ? getComputedStyle(el).display : 'missing'; }""")
    check("最大化：按钮图标切「还原」", restore not in ("none", "missing"), str(restore))
    bar = pg.evaluate("() => getComputedStyle(document.querySelector('.frame-bar')).backgroundColor")
    check("最大化：顶部按钮带实底（不透明）", bar not in ("rgba(0, 0, 0, 0)", "transparent"), bar)
    shot(pg, "02-frameless-最大化-1390.png")
    ctx.close()


def test_downgrade(browser) -> None:
    print("[E] 减少透明降级（设置项 / 系统）")
    for mode, cdp in (("设置", False), ("系统", True)):
        ctx = new_ctx(browser, 1390, 838, "light", "solid")
        pg = ctx.new_page()
        if cdp:
            sess = ctx.new_cdp_session(pg)
            sess.send("Emulation.setEmulatedMedia", {"features": [
                {"name": "prefers-reduced-transparency", "value": "reduce"}]})
        watch(pg, f"solid-{mode}")
        pg.goto(BASE + "/?shell=tauri&glass=native&frame=frameless", wait_until="networkidle")
        pg.wait_for_timeout(700)
        app = rect(pg, "#app")
        check(f"[{mode}] 实底：卡片贴满（无留缝）",
              app and abs(app["x"]) < 1 and abs(app["y"] - 26) < 1 and abs(app["w"] - 1390) < 1,
              app and f'{app["x"]:.0f},{app["y"]:.0f} {app["w"]:.0f}×{app["h"]:.0f}')
        check(f"[{mode}] 实底：圆角/投影取消", app and px(app["radius"]) < 1 and app["shadow"] in ("none", ""),
              app and f'{app["radius"]} / {app["shadow"][:20]}')
        ctx.close()


def test_brand_card(browser) -> None:
    print("[F] 品牌浅底降级：浅底画在卡片上，留缝仍透桌面")
    ctx = new_ctx(browser, 1390, 838, "light")
    pg = ctx.new_page(); watch(pg, "brand")
    pg.goto(BASE + "/?shell=tauri&glass=brand&frame=frameless", wait_until="networkidle")
    pg.wait_for_timeout(900)
    img = pg.evaluate("() => getComputedStyle(document.getElementById('app')).backgroundImage")
    check("品牌浅底画在 #app 上（radial/linear）", "radial-gradient" in img and "linear-gradient" in img, img[:60])
    body = pg.evaluate("() => getComputedStyle(document.body).backgroundColor")
    check("留缝仍透明（body 透明）", body == "rgba(0, 0, 0, 0)", body)
    shot(pg, "03-frameless-品牌浅底-1390.png")
    ctx.close()


def test_overlays_inside_card(browser) -> None:
    print("[G] 抽屉 / 弹窗 / 通知落在卡片内（不被留缝裁掉）")
    ctx = new_ctx(browser, 1390, 838, "light")
    pg = ctx.new_page(); watch(pg, "overlay")
    pg.goto(BASE + "/?shell=tauri&glass=native&frame=frameless", wait_until="networkidle")
    pg.wait_for_timeout(900)
    app = rect(pg, "#app")
    # 素材详情弹窗
    pg.locator('.page[data-page="lib"] .card').first.click(); pg.wait_for_timeout(600)
    box = rect(pg, ".modal-box")
    inside = box and box["x"] >= app["x"] - 1 and box["y"] >= app["y"] - 1 \
        and box["x"] + box["w"] <= app["x"] + app["w"] + 1 \
        and box["y"] + box["h"] <= app["y"] + app["h"] + 1
    check("素材详情弹窗在卡片内", inside, box and f'{box["x"]:.0f},{box["y"]:.0f} {box["w"]:.0f}×{box["h"]:.0f}')
    pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
    # C 全屏抽屉
    pg.locator('.rail [aria-label="任务后台"]').click(); pg.wait_for_timeout(700)
    pg.locator("text=下一步：输出与包装").first.click(); pg.wait_for_timeout(700)
    drawer = rect(pg, ".pack-drawer")
    inside2 = drawer and drawer["x"] >= app["x"] - 1 and drawer["y"] >= app["y"] - 1 \
        and drawer["x"] + drawer["w"] <= app["x"] + app["w"] + 1 \
        and drawer["y"] + drawer["h"] <= app["y"] + app["h"] + 1
    check("输出与包装抽屉在卡片内", inside2, drawer and f'{drawer["x"]:.0f},{drawer["y"]:.0f} {drawer["w"]:.0f}×{drawer["h"]:.0f}')
    shot(pg, "04-frameless-抽屉-1390.png")
    ctx.close()


def test_four_pages(browser) -> None:
    print("[H] 两档窗口尺寸 × 浅深 × 四页：无横向滚动、console 0")
    for w, h in ((1390, 838), (1048, 738)):
        for theme in ("light", "dark"):
            ctx = new_ctx(browser, w, h, theme)
            pg = ctx.new_page(); watch(pg, f"{w}-{theme}")
            pg.goto(BASE + "/?shell=tauri&glass=native&frame=frameless", wait_until="networkidle")
            pg.wait_for_timeout(700)
            bad = []
            for key, label in PAGES:
                pg.locator(f'.rail [aria-label="{label}"]').click(); pg.wait_for_timeout(600)
                hs = pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                if hs > 0:
                    bad.append(f"{label}+{hs}")
            check(f"{w}×{h} {theme}：四页无横向滚动", not bad, ",".join(bad))
            if w == 1390 and theme == "light":
                shot(pg, "05-frameless-四页-素材库-1390.png")
            if w == 1048:
                shot(pg, f"06-frameless-1048-{theme}-任务后台.png")
            ctx.close()


def test_non_frameless_unchanged(browser) -> None:
    print("[I] 非 frameless（浏览器 / Mac 客户端形态）不受影响")
    ctx = new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page(); watch(pg, "plain")
    pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(700)
    chrome = pg.evaluate("() => getComputedStyle(document.querySelector('.frame-chrome')).display")
    check("非 frameless：窗口 chrome 隐藏", chrome == "none", chrome)
    app = rect(pg, "#app")
    check("非 frameless：#app 不固定定位（浏览器默认流）", app and app["pos"] == "static", app and app["pos"])
    body = pg.evaluate("() => getComputedStyle(document.body).backgroundColor")
    check("非 frameless：body 仍是 --bg-0 实底", body not in ("rgba(0, 0, 0, 0)", "transparent"), body)
    ctx.close()


def main() -> int:
    print("v4.80 无边框圆角窗口（frameless）验收")
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "library"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True, exist_ok=True)
    port = free_port()
    global BASE
    BASE = f"http://127.0.0.1:{port}"
    srv = start_server(lib, port)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            test_attr(browser)
            test_layout(browser)
            test_buttons(browser)
            test_maximized(browser)
            test_downgrade(browser)
            test_brand_card(browser)
            test_overlays_inside_card(browser)
            test_four_pages(browser)
            test_non_frameless_unchanged(browser)
            browser.close()
    finally:
        srv.kill()

    check("console / pageerror 共 0 条", not ERRORS, "; ".join(ERRORS[:3]))
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    total = len(RESULTS)
    print(f"\n结果：{passed}/{total} 通过")
    (CACHE / "result.json").write_text(json.dumps(
        {"passed": passed, "total": total,
         "fails": [{"label": l, "detail": d} for ok, l, d in RESULTS if not ok]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
