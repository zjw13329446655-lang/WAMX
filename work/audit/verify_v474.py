"""v4.74 · 页头工具浮片玻璃化（B 薄雾玻璃）· 验收脚本。

背景：产品拍板「页头那几个单独悬浮的按钮做成透明玻璃/毛玻璃」的 B 方案（薄雾玻璃）：
浅 `rgba(255,255,255,.55)`（**v4.83 起 .42**）/ 深 `rgba(26,26,31,.55)`（**v4.83 起 .42**）+ `blur(24px) saturate(150%)` +
边框白 55%（深 18%）+ 内高光 `inset 0 1px 0 rgba(255,255,255,.55)`（深 .12）；
主按钮（导入文件/上传音乐/添加候选/下一步）保持墨黑实心不参与玻璃。
见样张 `work/mockups/2026-12-10-按钮玻璃/` 与报告 `work/audit/v4.74-chip-glass-report.md`。

覆盖：
1) 四页页头工具浮片（搜索框 / 分段 / 标题浮片 / auto-rule / 幽灵按钮）背景 alpha=0.55、
   backdrop-filter 含 blur(24px) saturate(1.5)、边框白 55%（深 18%）、box-shadow 含 inset 内高光；
2) 主按钮 `.btn-primary` 保持墨黑实心（alpha=1）且不带内高光；
3) 减少透明（html[data-transparency="solid"]）与系统 prefers-reduced-transparency：页头浮片回
   不透明 `--bg-1`、无 backdrop-filter、无内高光、边框回 `--line-1`；
4) 抽屉内按钮不参与玻璃（保持不透明、无 backdrop-filter）；
5) 页头搜索框图标/文字不重叠（v4.73 回归）；
6) 1366×768 / 1024×700 × 浅/深 × 四页：无横向滚动、console 0 报错；
7) `?window=1` 演示模式下按钮玻璃（终态模拟，截图）。

用法：.venv/bin/python work/audit/verify_v474.py
测试库建在 work/.cache/v474/，不碰真实 library；截图写到 work/ui-shots/v4.74/。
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
CACHE = ROOT / "work" / ".cache" / "v474"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.74"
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


def settled_chip(pg) -> dict:
    """样式变更后，等待自身过渡结束及连续两帧一致，不以期望颜色为等待条件。"""
    probe = pg.evaluate_handle("""() => {
      const el = document.querySelector('.page[data-page="lib"] .content-head > .search-wrap');
      let previous, armed = false;
      return () => {
        if (!armed) { armed = true; return false; }
        if (!el || !el.isConnected) throw new Error("页头搜索浮片不存在或已被移除");
        const s = getComputedStyle(el);
        const value = { bg: s.backgroundColor, bf: s.backdropFilter || s.webkitBackdropFilter || 'none',
          shadow: s.boxShadow, border: s.borderTopColor,
          line: getComputedStyle(document.documentElement).getPropertyValue('--line-1').trim(),
          solid: document.documentElement.dataset.transparency === 'solid',
          reduced: matchMedia('(prefers-reduced-transparency: reduce)').matches };
        if (el.getAnimations().some(a => a.playState !== 'finished')) {
          previous = null;
          return false;
        }
        const current = JSON.stringify(value);
        if (current === previous) return value;
        previous = current;
        return false;
      };
    }""")
    try:
        sample = pg.wait_for_function("next => next()", arg=probe, polling="raf", timeout=5000)
        try:
            return sample.json_value()
        finally:
            sample.dispose()
    finally:
        probe.dispose()


def line_border(chip: dict) -> bool:
    expected = chip["line"]
    return (bool(re.fullmatch(r"rgba?\([^)]+\)|#[0-9a-fA-F]{3,6}", expected))
            and parse_color(chip["border"]) == parse_color(expected) and alpha_of(chip["border"]) < 0.2)


def ordinary_glass(chip: dict, theme: str) -> bool:
    return (not chip["solid"] and not chip["reduced"] and abs(alpha_of(chip["bg"]) - 0.42) < 0.005
            and "blur(24px)" in chip["bf"] and ("1.5" in chip["bf"] or "150%" in chip["bf"])
            and "inset" in chip["shadow"]
            and abs(alpha_of(chip["border"]) - (0.55 if theme == "light" else 0.18)) < 0.02)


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
    solid = settled_chip(pg)
    check(f"{tag} 减少透明：页头浮片不透明（alpha = 1）", solid["solid"] and alpha_of(solid["bg"]) == 1.0, solid["bg"])
    check(f"{tag} 减少透明：页头浮片无 backdrop-filter", solid["bf"] in ("none", ""), solid["bf"])
    check(f"{tag} 减少透明：页头浮片无内高光", "inset" not in solid["shadow"], solid["shadow"])
    check(f"{tag} 减少透明：边框回 --line-1", line_border(solid), f"{solid['border']} vs {solid['line']}")
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"verify-{tag}-solid.png"))
    pg.evaluate("document.documentElement.removeAttribute('data-transparency')")
    glass = settled_chip(pg)
    check(f"{tag} 系统模拟前恢复普通玻璃", ordinary_glass(glass, theme), glass)

    # 3b) 系统偏好必须独立生效。CDP 或测量异常直接保留原始异常并失败。
    cdp = ctx.new_cdp_session(pg)
    cdp.send("Emulation.setEmulatedMedia",
             {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]})
    red = settled_chip(pg)
    check(f"{tag} 系统减少透明：页头浮片不透明 + 无 blur + 无内高光",
          red["reduced"] and not red["solid"] and alpha_of(red["bg"]) == 1.0
          and red["bf"] in ("none", "") and "inset" not in red["shadow"] and line_border(red), red)
    cdp.send("Emulation.setEmulatedMedia", {"features": []})
    restored = settled_chip(pg)
    check(f"{tag} 清除系统模拟后恢复普通玻璃", ordinary_glass(restored, theme), restored)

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
