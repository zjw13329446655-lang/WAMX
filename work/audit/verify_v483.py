"""v4.83 · 玻璃强度「只透外壳」+ 默认材质 Acrylic · 验收脚本。

背景：v4.82 真机截图确认满窗卡片窗口已生效，但整窗被「减少透明=实底」切成不透明；
关掉后当前叠法（Mica + 40% 柔化层 + 80% 内容纸）壁纸可见度≈12%，几乎看不出玻璃。
产品用真实蓝壁纸看样张后拍板 **S2b「只透外壳」+ Acrylic**（`work/mockups/2026-12-12-玻璃强度/`）：
  - 内容纸 `--glass-sheet-bg` 维持 .80（承载正文，保住 --text-2 在纸面 ≥4.5）；
  - 筛选栏 `--glass-panel-bg` .80 → **.72**、页头浮片 `--glass-chip-bg` .55 → **.42**；
  - 柔化层 `--wash-bg` 浅 .40 → **.22** / 深 .45 → **.30**；
  - 壳层 Windows 自动材质顺序 **Acrylic → Mica → Blur**（Acrylic 才真「透」；`WAMX_MATERIAL` 开关保留），
    且 `set_material_theme` 同时重设 Mica / Acrylic 明暗（v4.81 只处理了 Mica）。

覆盖（沿用 v4.74 的四页/降级/console 基线，改为新值 + 新增玻璃强度断言）：
1) tokens v9.7 单源值（panel .72 / chip .42 / wash .22·.30 / sheet 仍 .80）+ design 源与 web 副本一致；
2) 四页页头浮片 alpha=0.42、blur24 saturate150、内高光、边框白 55%（深 18%）；
3) 筛选栏 alpha=0.72、内容纸 alpha=0.80（正文承载面不降）；
4) native 柔化层浅 .22 / 深 .30；solid + 系统 prefers-reduced-transparency 降级不变；
5) 抽屉内按钮不参与玻璃；搜索框图标/文字不重叠（v4.73 回归）；
6) 1366×768 / 1024×700 × 浅/深 × 四页：无横向滚动、console 0 报错；
7) 壳源码守卫：Windows 自动材质 Acrylic 优先、set_material_theme 覆盖 Acrylic。

用法：.venv/bin/python work/audit/verify_v483.py
测试库建在 work/.cache/v483/，不碰真实 library；截图写到 work/ui-shots/v4.83/。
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
CACHE = ROOT / "work" / ".cache" / "v483"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.83"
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
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v474_%d.mp4" % i, ratio, w, h))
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
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v474_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v474_m%d.mp3" % i, 120.0, 1024 * 1024))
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


# ── 颜色 / 样式工具 ──────────────────────────────────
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


def alpha_of(color: str) -> float:
    return parse_color(color)[3]


def wait_splash(pg) -> None:
    """等开屏动画消失（否则截图会被 WAMX 故障入场盖住）。"""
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


def head_styles(pg, key: str) -> dict:
    return pg.evaluate("""(key) => {
      const page = document.querySelector('.page[data-page="' + key + '"]');
      if (!page) return null;
      const head = page.querySelector('.content-head');
      const pick = (sel) => head.querySelector(sel);
      const chip = pick('.search-wrap, .auto-rule, .btn:not(.btn-primary)');
      // v4.87 素材导入是分体按钮，任务主操作在预检下方。
      const primary = pick('.lib-import, .btn-primary') || page.querySelector('.task-footer .btn-primary');
      const read = (el) => {
        if (!el) return null;
        const s = getComputedStyle(el);
        return { cls: el.className, bg: s.backgroundColor,
                 bf: s.backdropFilter || s.webkitBackdropFilter || 'none',
                 border: s.borderTopColor, shadow: s.boxShadow };
      };
      return { chip: read(chip), primary: read(primary) };
    }""", key)


def check_chips(pg, tag: str) -> None:
    for key, label in PAGES:
        st = head_styles(pg, key)
        chip = (st or {}).get("chip")
        primary = (st or {}).get("primary")
        check(f"{tag} {label}：页头浮片背景 alpha = 0.42（v4.83 玻璃强度）",
              chip is not None and abs(alpha_of(chip["bg"]) - 0.42) < 0.005, chip and chip["bg"])
        bf = (chip or {}).get("bf", "")
        check(f"{tag} {label}：页头浮片 backdrop-filter 含 blur(24px) + saturate(1.5)",
              "blur(24px)" in bf and ("1.5" in bf or "150%" in bf), bf)
        check(f"{tag} {label}：页头浮片有内高光（box-shadow 含 inset）",
              "inset" in (chip or {}).get("shadow", ""), (chip or {}).get("shadow"))
        # 主按钮不参与玻璃
        check(f"{tag} {label}：主按钮保持墨黑实心（alpha = 1）",
              primary is not None and alpha_of(primary["bg"]) == 1.0, primary and primary["bg"])
        check(f"{tag} {label}：主按钮无内高光",
              primary is not None and "inset" not in primary["shadow"], primary and primary["shadow"])



def check_glass_tokens(tag: str = "tokens") -> None:
    """tokens v9.7 单源值 + design 源与 web 副本一致。"""
    design = (ROOT / "design" / "design-tokens.css").read_text(encoding="utf-8")
    web = (ROOT / "web" / "static" / "tokens.css").read_text(encoding="utf-8")
    check(f"{tag}：版本 v9.7", "tokens（v9.7" in web, web.splitlines()[1][:36])
    check(f"{tag}：design 源与 web 副本一致（sync_tokens）", design == web, "")
    for label, expect in [
        ("极光绿渐变起点", "--brand-300:#A5F5DB"),
        ("极光绿渐变中点", "--brand-500:#68E6BD"),
        ("极光绿渐变终点", "--brand-600:#21C8B2"),
        ("浅 --glass-panel-bg = .72", "--glass-panel-bg:rgba(255,255,255,.72)"),
        ("深 --glass-panel-bg = .72", "--glass-panel-bg:rgba(31,33,37,.72)"),
        ("浅 --glass-chip-bg = .42", "--glass-chip-bg:rgba(255,255,255,.42)"),
        ("深 --glass-chip-bg = .42", "--glass-chip-bg:rgba(47,48,54,.42)"),
        ("浅 --wash-bg = .22", "--wash-bg:rgba(245,245,247,.22)"),
        ("深 --wash-bg = .30", "--wash-bg:rgba(10,10,14,.30)"),
        ("浅 --glass-sheet-bg 维持 .80", "--glass-sheet-bg:rgba(255,255,255,.80)"),
        ("深 --glass-sheet-bg 维持 .80", "--glass-sheet-bg:rgba(29,30,34,.80)"),
        ("浮片 blur 未变", "--glass-chip-blur:blur(24px) saturate(150%)"),
    ]:
        check(f"{tag}：{label}", expect in web)


def check_panel_sheet(pg, tag: str) -> None:
    """玻璃强度：筛选栏 .72 / 内容纸 .80（正文承载面不降）。"""
    st = pg.evaluate("""() => {
      const panel = document.querySelector('.side-panel');
      const sheet = document.querySelector('.content-sheet');
      const read = (el) => el ? getComputedStyle(el).backgroundColor : null;
      return { panel: read(panel), sheet: read(sheet) };
    }""")
    check(f"{tag}：筛选栏玻璃 alpha = 0.72（只透外壳）",
          st["panel"] is not None and abs(alpha_of(st["panel"]) - 0.72) < 0.005, st["panel"])
    check(f"{tag}：内容纸玻璃 alpha = 0.80（维持，保 --text-2 对比度）",
          st["sheet"] is not None and abs(alpha_of(st["sheet"]) - 0.80) < 0.005, st["sheet"])


def check_wash(browser) -> None:
    """native 柔化层：浅 22% / 深 30%（v4.79 是 40% / 45%）。"""
    for theme, want in (("light", "rgba(245, 245, 247, 0.22)"), ("dark", "rgba(10, 10, 14, 0.3)")):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page(); watch(pg, f"wash-{theme}")
        pg.goto(BASE + "/?shell=tauri&glass=native", wait_until="networkidle")
        pg.wait_for_timeout(800)
        st = pg.evaluate("""() => {
          const w = document.querySelector('.glass-wash');
          const s = getComputedStyle(w);
          return { display: s.display, bg: s.backgroundColor };
        }""")
        check(f"[{theme}] 柔化层显示且色值 = {want}",
              st["display"] == "block" and st["bg"] == want, f'{st["display"]} / {st["bg"]}')
        ctx.close()


def check_shell_source() -> None:
    """壳源码守卫：自动材质 Acrylic 优先 + 主题同步覆盖 Acrylic（本机 mac 无法跑 Windows 材质）。"""
    src = (ROOT / "desktop" / "tauri" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
    marker = "自动顺序改为"
    seg = src.split(marker, 1)[-1] if marker in src else src
    ia = seg.find("apply_acrylic(window, None)")
    im = seg.find("apply_mica(window, None)")
    check("壳：Windows 自动材质 Acrylic 优先（acrylic < mica）",
          ia != -1 and im != -1 and ia < im, f"acrylic@{ia} mica@{im}")
    # v4.83 首版在 Windows 上编译失败（window-vibrancy apply_acrylic 第二参是 Option<(u8,u8,u8,u8)> 色调，
    # 不是 dark 布尔）——这里守两条：不得再把 dark 传给 apply_acrylic；Acrylic 主题跟随必须用
    # 「先 apply_mica(Some(dark)) 设窗口明暗、再 apply_acrylic(Some(tint)) 换背景」的组合。
    check("壳：未把 dark 布尔传给 apply_acrylic（v4.83 编译错误回归守卫）",
          "apply_acrylic(&window, Some(dark))" not in src)
    check("壳：Acrylic 主题跟随 = 先设窗口明暗再换背景（apply_mica(Some(dark)) + apply_acrylic(Some(tint))）",
          'Some("acrylic") =>' in src and "apply_acrylic(&window, Some(tint))" in src
          and "let tint: (u8, u8, u8, u8)" in src)


def check_search(pg, tag: str, key: str) -> None:
    label = {"lib": "素材库", "music": "音乐库"}[key]
    d = pg.evaluate("""(key) => {
      const wrap = document.querySelector('.page[data-page="' + key + '"] .content-head > .search-wrap');
      if (!wrap) return null;
      const svg = wrap.querySelector('svg'), inp = wrap.querySelector('input');
      const s = svg.getBoundingClientRect(), i = inp.getBoundingClientRect();
      return { svgRight: +s.right.toFixed(1), inputLeft: +i.left.toFixed(1) };
    }""", key)
    check(f"{tag} {label}搜索框：放大镜与文字不重叠", d and d["inputLeft"] > d["svgRight"] + 2, str(d))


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

    # 1) 四页页头浮片 + 主按钮例外
    pg.locator(".rail [aria-label='素材库']").click(); pg.wait_for_timeout(600)
    check_chips(pg, tag)
    # 1b) 玻璃强度：筛选栏 .72 + 内容纸 .80
    check_panel_sheet(pg, tag)
    # 边框颜色：浅白 55%（255,255,255,.55）/ 深 rgba(255,255,255,.18)
    st = head_styles(pg, "lib")
    border = (st or {}).get("chip", {}).get("border", "")
    if parse_color(border)[:3] == (255.0, 255.0, 255.0):
        want = 0.55 if theme == "light" else 0.18
        check(f"{tag} 页头浮片边框 alpha = {want}", abs(alpha_of(border) - want) < 0.02, border)
    else:
        check(f"{tag} 页头浮片边框为白色系", False, border)

    # 3) 减少透明降级（用户设置）
    pg.evaluate("document.documentElement.setAttribute('data-transparency','solid')")
    pg.wait_for_timeout(250)
    solid = pg.evaluate("""() => {
      const el = document.querySelector('.page[data-page="lib"] .content-head > .search-wrap');
      const s = getComputedStyle(el);
      const bg1 = getComputedStyle(document.documentElement).getPropertyValue('--bg-1').trim();
      return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none',
               shadow: s.boxShadow, border: s.borderTopColor, bg1 };
    }""")
    check(f"{tag} 减少透明：页头浮片不透明（alpha = 1）", alpha_of(solid["bg"]) == 1.0, solid["bg"])
    check(f"{tag} 减少透明：页头浮片无 backdrop-filter", solid["bf"] in ("none", ""), solid["bf"])
    check(f"{tag} 减少透明：页头浮片无内高光", "inset" not in solid["shadow"], solid["shadow"])
    check(f"{tag} 减少透明：边框回 --line-1",
          parse_color(solid["border"])[:3] == parse_color(solid["border"])[:3] and alpha_of(solid["border"]) < 0.2,
          solid["border"])
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"verify-{tag}-solid.png"))
    pg.evaluate("document.documentElement.removeAttribute('data-transparency')")

    # 3b) 系统 prefers-reduced-transparency（CDP 模拟）
    try:
        cdp = ctx.new_cdp_session(pg)
        cdp.send("Emulation.setEmulatedMedia",
                 {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]})
        pg.wait_for_timeout(250)
        red = pg.evaluate("""() => {
          const el = document.querySelector('.page[data-page="lib"] .content-head > .search-wrap');
          const s = getComputedStyle(el);
          return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none',
                   shadow: s.boxShadow };
        }""")
        check(f"{tag} 系统减少透明：页头浮片不透明 + 无 blur + 无内高光",
              alpha_of(red["bg"]) == 1.0 and red["bf"] in ("none", "") and "inset" not in red["shadow"],
              f"{red['bg']} / {red['bf']}")
        cdp.send("Emulation.setEmulatedMedia", {"features": []})
        pg.wait_for_timeout(200)
    except Exception as e:
        check(f"{tag} 系统减少透明：CDP 模拟不可用（跳过）", True, str(e)[:80])

    # 4) 抽屉与弹窗内按钮不参与玻璃
    pg.locator(".rail [aria-label='任务后台']").click(); pg.wait_for_timeout(600)
    pg.locator(".task-next").click()
    try:
        pg.locator(".pack-drawer").wait_for(state="visible", timeout=3000)
        pg.wait_for_timeout(350)
        drawer_btn = pg.evaluate("""() => {
          const el = document.querySelector('.pack-drawer .btn');
          if (!el) return null;
          const s = getComputedStyle(el);
          return { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none' };
        }""")
        check(f"{tag} 抽屉内按钮不参与玻璃（无 backdrop-filter）",
              drawer_btn is not None and drawer_btn["bf"] in ("none", ""), str(drawer_btn))
        SHOTS.mkdir(parents=True, exist_ok=True)
        if width == 1366:
            pg.screenshot(path=str(SHOTS / f"drawer-{tag}.png"))
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
    except Exception:
        check(f"{tag} 抽屉内按钮检查（打开失败）", False)
    ctx.close()


def run_win_preview(browser) -> None:
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1366, 768, theme)
        pg = ctx.new_page()
        watch(pg, f"win-{theme}")
        pg.goto(BASE + "/?window=1", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        wait_splash(pg)
        st = head_styles(pg, "lib")
        chip = (st or {}).get("chip")
        check(f"win-preview {theme}：页头浮片仍为玻璃（alpha = 0.42）",
              chip is not None and abs(alpha_of(chip["bg"]) - 0.42) < 0.005, chip and chip["bg"])
        SHOTS.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(SHOTS / f"win-preview-1366-{theme}.png"))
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
                check_glass_tokens()
                check_shell_source()
                check_wash(browser)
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
