"""v4.79 · 原生透明窗口（系统材质透桌面 + 内置品牌浅底降级）· 验收脚本。

背景：v4.72 Phase A 只落了「内容纸玻璃」CSS，真桌面透显（窗口层）一直挂起；v4.79 让
Tauri 壳（Win11 Mica / Win10 Acrylic / macOS Vibrancy）真正透明、页面根透明并叠加柔化层，
材质不可用时降级为「内置品牌浅底」（产品 2026-12-12 拍板）。见 DESIGN v4.78 / tokens v9.2。

覆盖：
1) URL 参数 → 属性：?shell=tauri|pywebview 落 data-shell；?glass=native|brand 落 data-glass；
   无参数（浏览器形态）两者都不落，页面仍 --bg-0 实底；
2) native：html/body/.app-shell/.main-col 背景透明（alpha 0），.glass-wash 显示且浅色
   浅色 22%、深色 30%（v4.83 起），内容纸仍为 80%。
3) brand：页面根铺 --glass-brand-base（近无彩浅渐变），.glass-wash 不显示，app-shell 透明，
   玻璃仍叠在浅底上；brand 浅底 × --text-2 对比度 ≥ 4.5；
4) 轨（.rail）在两种形态下都保持黑面（背景 alpha=1，不因桌面透显掉成中灰）；
5) 减少透明降级：data-transparency=solid 与 CDP prefers-reduced-transparency → 根回 --bg-0、
   wash 隐藏、内容纸回 --bg-1 且无 blur；
6) 抽屉 / 弹窗在 native 形态下仍不透明（alpha=1、无 backdrop-filter）；
7) ?window=1&glass=native（终态预览）→ 模拟壁纸保留 + wash 出现 + 纸面仍玻璃；
   ?window=1 单独使用（旧演示口径）不出现 wash，回归不破；
8) 1366×768 / 1024×700 × 浅/深 × 四页 × native/brand：无横向滚动、console 0 报错；
9) 截图：work/ui-shots/v4.79/（终态预览 浅/深、品牌浅底 浅/深、抽屉、1024 窄屏）。

用法：.venv/bin/python work/audit/verify_v479.py
测试库建在 work/.cache/v479/，不碰真实 library；临时端口起服务，不影响 8765。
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
CACHE = ROOT / "work" / ".cache" / "v479"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.79"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','%s'); } catch (e) {}")

# 品牌浅底（tokens --glass-brand-base）的三个端点色，用于对比度最坏情况计算
BRAND_LIGHT_ENDS = [(247, 247, 249), (239, 240, 242), (215, 234, 224), (247, 231, 213)]
BRAND_DARK_ENDS = [(8, 9, 12), (20, 21, 26), (34, 52, 42), (52, 40, 34)]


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
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v479_%d.mp4" % i, ratio, w, h))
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
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v479_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v479_m%d.mp3" % i, 120.0, 1024 * 1024))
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


def parse_color(c: str) -> tuple[float, float, float, float]:
    c = (c or "").strip()
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0
    m = re.match(r"rgba?\(([^)]+)\)", c)
    if not m:
        return 0.0, 0.0, 0.0, 0.0
    parts = [p.strip() for p in m.group(1).replace("/", ",").split(",")]
    return float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3]) if len(parts) > 3 else 1.0


def has_blur(value: str) -> bool:
    return bool((value or "").strip()) and (value or "").strip() != "none"


def over(top: tuple, bottom: tuple) -> tuple:
    a = top[3]
    return (top[0] * a + bottom[0] * (1 - a),
            top[1] * a + bottom[1] * (1 - a),
            top[2] * a + bottom[2] * (1 - a), 1.0)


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


def page_state(pg) -> dict:
    return pg.evaluate("""() => {
      const root = document.documentElement, body = document.body;
      const shell = document.querySelector('.app-shell');
      const main = document.querySelector('.main-col');
      const wash = document.querySelector('.glass-wash');
      const rail = document.querySelector('.rail');
      const sheet = document.querySelector('.content-sheet');
      const cs = (el, k) => el ? getComputedStyle(el)[k] : null;
      return {
        shell: root.getAttribute('data-shell'),
        glass: root.getAttribute('data-glass'),
        winPreview: root.classList.contains('win-preview'),
        htmlBg: cs(root, 'backgroundColor'),
        bodyBg: cs(body, 'backgroundColor'),
        bodyImg: (cs(body, 'backgroundImage') || '').slice(0, 200),
        shellBg: cs(shell, 'backgroundColor'),
        mainBg: cs(main, 'backgroundColor'),
        washDisplay: cs(wash, 'display'),
        washBg: cs(wash, 'backgroundColor'),
        railBg: cs(rail, 'backgroundColor'),
        sheetBg: cs(sheet, 'backgroundColor'),
        sheetBlur: cs(sheet, 'backdropFilter') || cs(sheet, 'webkitBackdropFilter'),
        hscroll: root.scrollWidth - root.clientWidth,
      };
    }""")


def open_modal(pg) -> bool:
    """打开素材详情弹窗（.modal-box 不透明断言用）。"""
    try:
        pg.locator('.page[data-page="lib"] .card').first.dblclick()
        pg.locator('.review .review-box').wait_for(state="visible", timeout=5000)
        return True
    except Exception:
        return False


def shot(pg, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / name))


def test_attrs(browser) -> None:
    print("[A] URL 参数 → data-shell / data-glass")
    cases = [
        ("", None, None, "无参数（浏览器形态）"),
        ("?glass=native&shell=tauri", "tauri", "native", "壳 + 原生材质"),
        ("?glass=brand&shell=tauri", "tauri", "brand", "壳 + 品牌浅底"),
        ("?glass=native&shell=pywebview", "pywebview", "native", "Mac 客户端 + 原生材质"),
        ("?glass=inline", None, None, "未知值不落属性"),
    ]
    for query, shell, glass, label in cases:
        ctx = new_ctx(browser, 1366, 768, "light")
        pg = ctx.new_page(); watch(pg, f"attrs{query}")
        pg.goto(BASE + "/" + query, wait_until="networkidle"); pg.wait_for_timeout(600)
        st = page_state(pg)
        ok = st["shell"] == shell and st["glass"] == glass
        check(f"{label}：data-shell={shell} data-glass={glass}", ok, f'{st["shell"]}/{st["glass"]}')
        ctx.close()


def test_native(browser) -> None:
    print("[B] native：页面根透明 + 柔化层（v4.83：浅 22% / 深 30%），内容纸/筛选栏玻璃不变")
    for theme, wash in (("light", "rgba(245, 245, 247, 0.22)"), ("dark", "rgba(10, 10, 14, 0.3)")):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page(); watch(pg, f"native-{theme}")
        pg.goto(BASE + "/?shell=tauri&glass=native", wait_until="networkidle"); pg.wait_for_timeout(900)
        st = page_state(pg)
        check(f"[{theme}] html 背景透明", parse_color(st["htmlBg"])[3] == 0, st["htmlBg"])
        check(f"[{theme}] body 背景透明", parse_color(st["bodyBg"])[3] == 0, st["bodyBg"])
        check(f"[{theme}] .app-shell 背景透明", parse_color(st["shellBg"])[3] == 0, st["shellBg"])
        check(f"[{theme}] .main-col 背景透明", parse_color(st["mainBg"])[3] == 0, st["mainBg"])
        check(f"[{theme}] .glass-wash 显示", st["washDisplay"] == "block", st["washDisplay"])
        check(f"[{theme}] 柔化层色值 = {wash}", st["washBg"] == wash, st["washBg"])
        check(f"[{theme}] 内容纸仍 80% 玻璃 + blur24",
              abs(parse_color(st["sheetBg"])[3] - 0.80) < 0.02 and "blur(24px)" in (st["sheetBlur"] or ""),
              f'{st["sheetBg"]} / {st["sheetBlur"]}')
        check(f"[{theme}] 左轨保持黑面（不透明）", parse_color(st["railBg"])[3] == 1, st["railBg"])
        check(f"[{theme}] 无横向滚动", st["hscroll"] <= 0, str(st["hscroll"]))
        ctx.close()


def test_brand(browser) -> None:
    print("[C] brand：内置品牌浅底降级（玻璃仍成立 + 可读性）")
    for theme, ends in (("light", BRAND_LIGHT_ENDS), ("dark", BRAND_DARK_ENDS)):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page(); watch(pg, f"brand-{theme}")
        pg.goto(BASE + "/?shell=tauri&glass=brand", wait_until="networkidle"); pg.wait_for_timeout(900)
        st = page_state(pg)
        img = st["bodyImg"]
        check(f"[{theme}] 页面根铺品牌浅底渐变（radial + linear）",
              "radial-gradient" in img and "linear-gradient" in img, img[:60])
        check(f"[{theme}] 柔化层不显示（品牌底本身就是不透明底）", st["washDisplay"] == "none", st["washDisplay"])
        check(f"[{theme}] app-shell 透明（浅底透到纸缝）", parse_color(st["shellBg"])[3] == 0, st["shellBg"])
        check(f"[{theme}] 内容纸仍 80% 玻璃", abs(parse_color(st["sheetBg"])[3] - 0.80) < 0.02, st["sheetBg"])
        check(f"[{theme}] 无横向滚动", st["hscroll"] <= 0, str(st["hscroll"]))
        # 落纸文字对比度：--text-2 对品牌底最亮/最暗端点取最小值
        text2 = pg.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--text-2').trim()")
        # 主题变量在 :root / [data-theme=dark] 上，直接读计算值
        probe = pg.evaluate("""() => {
          const d = document.createElement('div');
          d.style.color = 'var(--text-2)'; document.body.appendChild(d);
          const c = getComputedStyle(d).color; d.remove(); return c;
        }""")
        t2 = parse_color(probe)
        # 文字实际落在玻璃上：取页面真实玻璃色（内容纸 / 侧栏），叠到品牌底各端点
        glass = pg.evaluate("""() => {
          const sheet = document.querySelector('.content-sheet');
          const side = document.querySelector('.side-panel');
          const f = (el) => { if (!el) return null; const s = getComputedStyle(el);
            return { bg: s.backgroundColor, img: (s.backgroundImage || '').slice(0, 40) }; };
          return { sheet: f(sheet), side: f(side) };
        }""")
        sheet_c = parse_color(glass["sheet"]["bg"]) if glass["sheet"] else (255, 255, 255, 0.8)
        side_c = parse_color(glass["side"]["bg"]) if glass["side"] else (255, 255, 255, 0.5)
        worst = min(contrast((t2[0], t2[1], t2[2]), over(sheet_c, (e[0], e[1], e[2], 1.0))) for e in ends)
        worst_side = min(contrast((t2[0], t2[1], t2[2]), over(side_c, (e[0], e[1], e[2], 1.0))) for e in ends)
        raw = min(contrast((t2[0], t2[1], t2[2]), e) for e in ends)
        check(f"[{theme}] 落纸 --text-2 对品牌底最坏对比度 ≥ 4.5", min(worst, worst_side) >= 4.5,
              f"纸 {worst:.2f}:1（{glass['sheet']['bg'] if glass['sheet'] else '-'}）/ 侧栏 {worst_side:.2f}:1"
              f"（{glass['side']['bg'] if glass['side'] else '-'}）（裸底 {raw:.2f}:1 仅信息）")
        ctx.close()


def test_downgrade(browser) -> None:
    print("[D] 减少透明降级：设置项 + 系统偏好")
    for mode, cdp in (("设置", False), ("系统", True)):
        ctx = new_ctx(browser, 1366, 768, "light", "glass" if cdp else "solid")
        pg = ctx.new_page()
        cdp_sess = ctx.new_cdp_session(pg)
        cdp_sess.send("Emulation.setEmulatedMedia", {"features": [
            {"name": "prefers-reduced-transparency", "value": "reduce" if cdp else "no-preference"}]})
        watch(pg, f"solid-{mode}")
        pg.goto(BASE + "/?shell=tauri&glass=native", wait_until="networkidle"); pg.wait_for_timeout(800)
        st = page_state(pg)
        pref = pg.evaluate("""() => [localStorage.getItem('wamx-transparency'),
          document.documentElement.dataset.transparency,
          matchMedia('(prefers-reduced-transparency: reduce)').matches]""")
        check(f"[{mode}] 应用设置与系统减少透明分别生效",
              pref == (["glass", "glass", True] if cdp else ["solid", "solid", False]), str(pref))
        check(f"[{mode}] 根回 --bg-0 实底", parse_color(st["htmlBg"])[3] == 1, st["htmlBg"])
        check(f"[{mode}] 柔化层隐藏", st["washDisplay"] == "none", st["washDisplay"])
        check(f"[{mode}] 内容纸回不透明 + 无 blur",
              parse_color(st["sheetBg"])[3] == 1 and not has_blur(st["sheetBlur"]),
              f'{st["sheetBg"]} / {st["sheetBlur"]}')
        ctx.close()


def test_opaque_overlays(browser) -> None:
    print("[E] 抽屉 / 弹窗在 native 形态下仍不透明")
    ctx = new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page(); watch(pg, "overlay")
    pg.goto(BASE + "/?shell=tauri&glass=native", wait_until="networkidle"); pg.wait_for_timeout(900)
    opened = open_modal(pg)
    check("素材详情弹窗可打开", opened)
    if opened:
        box = pg.evaluate("""() => {
          const el = document.querySelector('.review-box'); const s = getComputedStyle(el);
          return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || '' };
        }""")
        check("弹窗卡片不透明（alpha=1）", parse_color(box["bg"])[3] == 1, box["bg"])
        check("弹窗无 backdrop-filter", not has_blur(box["bf"]), box["bf"])
        shot(pg, "01-native-弹窗-浅色-1366.png")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
    # 任务页 C 全屏抽屉（输出与包装）
    pg.locator('.rail [aria-label="任务后台"]').click(); pg.wait_for_timeout(800)
    try:
        pg.locator(".task-footer .task-next").click()
        pg.locator(".pack-drawer").wait_for(state="visible", timeout=5000)
        pg.wait_for_timeout(400)
        drawer = pg.evaluate("""() => {
          const el = document.querySelector('.pack-drawer');
          if (!el) return null; const s = getComputedStyle(el);
          return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || '' };
        }""")
        check("输出与包装抽屉可打开", drawer is not None, str(drawer)[:60])
        if drawer:
            check("抽屉面板不透明（alpha=1）", parse_color(drawer["bg"])[3] == 1, drawer["bg"])
            check("抽屉无 backdrop-filter", not has_blur(drawer["bf"]), drawer["bf"])
            shot(pg, "02-native-抽屉-浅色-1366.png")
    except Exception as e:
        check("输出与包装抽屉可打开", False, str(e)[:90])
    ctx.close()


def test_preview_and_legacy(browser) -> None:
    print("[F] ?window=1 预览：终态（glass=native 带柔化层）与旧口径（单独 window=1 不出现柔化层）")
    ctx = new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page(); watch(pg, "preview")
    pg.goto(BASE + "/?window=1&glass=native", wait_until="networkidle"); pg.wait_for_timeout(900)
    st = page_state(pg)
    check("?window=1&glass=native：仍是预览模式", st["winPreview"], str(st["winPreview"]))
    check("?window=1&glass=native：模拟壁纸保留", "radial-gradient" in st["bodyImg"], st["bodyImg"][:50])
    check("?window=1&glass=native：柔化层出现", st["washDisplay"] == "block", st["washDisplay"])
    shot(pg, "03-终态预览-浅色-1366.png")
    ctx.close()
    ctx = new_ctx(browser, 1366, 768, "dark")
    pg = ctx.new_page(); watch(pg, "preview-dark")
    pg.goto(BASE + "/?window=1&glass=native", wait_until="networkidle"); pg.wait_for_timeout(1200)
    shot(pg, "04-终态预览-深色-1366.png")
    stale = page_state(pg)
    check("?window=1&glass=native 深色：柔化层深色值（v4.83 起 .30）", stale["washBg"] == "rgba(10, 10, 14, 0.3)", stale["washBg"])
    ctx.close()

    ctx = new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page(); watch(pg, "legacy")
    pg.goto(BASE + "/?window=1", wait_until="networkidle"); pg.wait_for_timeout(900)
    st = page_state(pg)
    check("旧口径 ?window=1：不落 data-glass", st["glass"] is None, str(st["glass"]))
    check("旧口径 ?window=1：不显示柔化层", st["washDisplay"] == "none", st["washDisplay"])
    ctx.close()

    # 品牌浅底截图（浅/深）
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page(); watch(pg, f"brandshot-{theme}")
        pg.goto(BASE + "/?shell=tauri&glass=brand", wait_until="networkidle"); pg.wait_for_timeout(1000)
        shot(pg, f"05-品牌浅底-{'浅色' if theme == 'light' else '深色'}-1366.png")
        ctx.close()


def test_pages_four(browser) -> None:
    print("[G] 四页 × 浅深 × 1366/1024 × native/brand：无横向滚动、console 0")
    for width, height in ((1366, 768), (1024, 700)):
        for theme in ("light", "dark"):
            for glass in ("native", "brand"):
                ctx = new_ctx(browser, width, height, theme)
                pg = ctx.new_page(); watch(pg, f'{width}-{theme}-{glass}')
                pg.goto(BASE + f"/?shell=tauri&glass={glass}", wait_until="networkidle"); pg.wait_for_timeout(700)
                bad = []
                for key, label in PAGES:
                    pg.locator(f'.rail [aria-label="{label}"]').click(); pg.wait_for_timeout(650)
                    hs = pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    if hs > 0:
                        bad.append(f"{label}+{hs}")
                check(f"{width}×{height} {theme} {glass}：四页无横向滚动", not bad, ",".join(bad))
                if width == 1024 and glass == "native":
                    shot(pg, f"06-1024-native-{theme}-任务后台.png")
                ctx.close()


def main() -> int:
    print("v4.79 原生透明窗口（材质透桌面 + 品牌浅底降级）验收")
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
            test_attrs(browser)
            test_native(browser)
            test_brand(browser)
            test_downgrade(browser)
            test_opaque_overlays(browser)
            test_preview_and_legacy(browser)
            test_pages_four(browser)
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
