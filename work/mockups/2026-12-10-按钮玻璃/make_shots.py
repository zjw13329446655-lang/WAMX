"""按钮玻璃方案样张（2026-12-10 · 产品反馈：页头悬浮按钮想做成透明玻璃/毛玻璃质感）。

做法：起临时实例 → Playwright 打开真实素材库页（1366×768）→ 只注入样式覆盖
（内容纸/卡片沿用生产 v4.72 的玻璃；按钮浮片叠加 4 套候选玻璃）→ 截图特写 + 拼对比图。
**生产代码未改**，本脚本只读页面 + 注入样式。

背景两种：
  plain = 普通客户端（不透明窗口，玻璃后面就是应用底色 `--bg-0`）
  vivid = 终态模拟（Phase B 透明窗口，玻璃后面是真实桌面壁纸；取 iMac Pink 鲜艳壁纸
          vivid.jpg——玻璃差异在彩色壁纸上最明显）

方案：
  V0 现状：--glass-chip-bg rgba(255,255,255,.84) + blur(18px) saturate(140%)（对照）
  B 薄雾玻璃：白 55% + blur(24px) saturate(150%) + 内高光，边界更柔
  C 超薄玻璃：白 34% + blur(30px) saturate(165%) + 内高光，最透
  D 薄雾+描边：白 62% + blur(24px) saturate(150%) + --line-2 描边，边界最清晰

用法：.venv/bin/python work/mockups/2026-12-10-按钮玻璃/make_shots.py
输出：shots/*.png（特写/整页）、compare-*.png（4 方案拼图）、index.html、README.md 由本脚本写入。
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

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "work" / "mockups" / "2026-12-10-按钮玻璃"
SHOTS = D / "shots"
WALL = ROOT / "work" / "mockups" / "2026-12-10-玻璃内容区" / "壁纸"
CACHE = ROOT / "work" / ".cache" / "btn-glass"
BACKEND = ROOT / "backend"
PY = sys.executable
FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
BASE = ""

INIT = ("try { localStorage.setItem('wamx-nav','rail'); localStorage.setItem('wamx-side','open');"
        " localStorage.setItem('wamx-motion','normal'); localStorage.setItem('wamx-transparency','glass');"
        " localStorage.setItem('wamx-theme','%s'); } catch (e) {}")

# 页头工具浮片（主按钮 .btn-primary 保持墨黑实心，不参与玻璃）
CHIPS = (".page .content-head > .search-wrap, .page .content-head > .seg,"
         ".page .content-head > .head-line, .page .content-head > .collapsed-title,"
         ".page .content-head > .auto-rule, .page .content-head > .btn:not(.btn-primary)")

# 方案：key, 名称, 说明, CSS 覆盖
SCHEMES = [
    ("V0", "现状（对照）", "白 84% + blur18 saturate140（v4.72 现状）", ""),
    ("B", "薄雾玻璃（推荐试）", "白 55% + blur24 saturate150 + 内高光", """
      background: rgba(255,255,255,.55) !important;
      -webkit-backdrop-filter: blur(24px) saturate(150%) !important;
      backdrop-filter: blur(24px) saturate(150%) !important;
      border-color: rgba(255,255,255,.55) !important;
      box-shadow: 0 8px 24px rgba(0,0,0,.10), inset 0 1px 0 rgba(255,255,255,.55) !important;
    """),
    ("C", "超薄玻璃（最透）", "白 34% + blur30 saturate165 + 内高光", """
      background: rgba(255,255,255,.34) !important;
      -webkit-backdrop-filter: blur(30px) saturate(165%) !important;
      backdrop-filter: blur(30px) saturate(165%) !important;
      border-color: rgba(255,255,255,.65) !important;
      box-shadow: 0 8px 24px rgba(0,0,0,.10), inset 0 1px 0 rgba(255,255,255,.65) !important;
    """),
    ("D", "薄雾 + 描边（边界清晰）", "白 62% + blur24 saturate150 + line-2 描边", """
      background: rgba(255,255,255,.62) !important;
      -webkit-backdrop-filter: blur(24px) saturate(150%) !important;
      backdrop-filter: blur(24px) saturate(150%) !important;
      border-color: rgba(0,0,0,.18) !important;
      box-shadow: 0 8px 24px rgba(0,0,0,.10) !important;
    """),
]

DARK = {
    "V0": "",
    "B": """
      background: rgba(26,26,31,.55) !important;
      -webkit-backdrop-filter: blur(24px) saturate(150%) !important;
      backdrop-filter: blur(24px) saturate(150%) !important;
      border-color: rgba(255,255,255,.18) !important;
      box-shadow: 0 8px 24px rgba(0,0,0,.45), inset 0 1px 0 rgba(255,255,255,.12) !important;
    """,
    "C": """
      background: rgba(26,26,31,.34) !important;
      -webkit-backdrop-filter: blur(30px) saturate(165%) !important;
      backdrop-filter: blur(30px) saturate(165%) !important;
      border-color: rgba(255,255,255,.26) !important;
      box-shadow: 0 8px 24px rgba(0,0,0,.45), inset 0 1px 0 rgba(255,255,255,.20) !important;
    """,
    "D": """
      background: rgba(26,26,31,.62) !important;
      -webkit-backdrop-filter: blur(24px) saturate(150%) !important;
      backdrop-filter: blur(24px) saturate(150%) !important;
      border-color: rgba(255,255,255,.22) !important;
      box-shadow: 0 8px 24px rgba(0,0,0,.45) !important;
    """,
}

WALL_CSS = """
html,body{
  background: url("http://wallpaper.local/vivid.jpg") center/cover no-repeat fixed !important;
}
.app-shell{ background:transparent !important; }
.page .content-sheet{
  background:rgba(255,255,255,.80) !important;
  -webkit-backdrop-filter:blur(24px) saturate(140%);
  backdrop-filter:blur(24px) saturate(140%);
  border:1px solid rgba(255,255,255,.50) !important;
}
"""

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
                 (i, "样张素材 %02d" % i, "/tmp/wamx_btn_%d.mp4" % i, ratio, w, h))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'样张框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
for i in range(1, 5):
    conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (?,1,?,?,?)",
                 (i, i, 'a', i))
conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
             "(1,'样张音乐','/tmp/wamx_btn_m1.mp3',120.0,1048576,44100,2)")
conn.commit()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start_server() -> subprocess.Popen:
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True); lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']);"
                              " from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    port = free_port()
    env2 = dict(env, QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env2)
    global BASE
    BASE = f"http://127.0.0.1:{port}"
    for _ in range(90):
        try:
            with urllib.request.urlopen(BASE + "/api/health") as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("样张临时服务启动失败")


def font(sz: int):
    return ImageFont.truetype(FONT, sz)


def label_img(width: int, height: int, scheme: dict) -> Image.Image:
    im = Image.new("RGB", (width, height), (238, 240, 242))
    d = ImageDraw.Draw(im)
    d.text((18, 14), scheme[0], font=font(30), fill=(29, 29, 31))
    d.text((18, 52), scheme[1], font=font(17), fill=(29, 29, 31))
    # 说明换行
    words = scheme[2]
    lines, cur = [], ""
    for ch in words:
        cur += ch
        if d.textlength(cur, font=font(13)) > width - 36:
            lines.append(cur[:-1]); cur = ch
    lines.append(cur)
    y = 78
    for ln in lines[:3]:
        d.text((18, y), ln, font=font(13), fill=(110, 110, 115)); y += 20
    return im


def capture(browser, scheme, theme: str, backdrop: str) -> Path:
    key, name, desc, css = scheme
    ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=2)
    ctx.add_init_script(INIT % theme)

    def route(r):
        r.fulfill(status=200, content_type="image/jpeg", body=(WALL / "vivid.jpg").read_bytes())

    if backdrop == "vivid":
        ctx.route("http://wallpaper.local/*", route)
    pg = ctx.new_page()
    pg.goto(BASE + "/", wait_until="networkidle")
    pg.wait_for_timeout(1400)
    # 等开屏动画消失
    for _ in range(40):
        if pg.evaluate("!document.querySelector('#splash') || getComputedStyle(document.querySelector('#splash')).display === 'none'"):
            break
        pg.wait_for_timeout(100)
    if backdrop == "vivid":
        pg.add_style_tag(content=WALL_CSS)
    body_css = css if theme == "light" else DARK[key]
    if body_css:
        pg.add_style_tag(content=CHIPS + "{" + body_css + "}")
    pg.wait_for_timeout(400)
    head = pg.locator(".page[data-page='lib'] .content-head").bounding_box()
    clip = {"x": 78, "y": 0, "width": 1366 - 78 - 12, "height": min(300, head["y"] + head["height"] + 170)}
    out = SHOTS / f"{key}-{theme}-{backdrop}.png"
    pg.screenshot(path=str(out), clip=clip)
    # 页头工具行特写（2x，看清按钮玻璃边界/内高光/透明度）
    pg.screenshot(path=str(SHOTS / f"close-{key}-{theme}-{backdrop}.png"),
                  clip={"x": 78, "y": max(0, head["y"] - 8), "width": 1366 - 78 - 12, "height": head["height"] + 16})
    if backdrop == "vivid" and theme == "light":
        pg.screenshot(path=str(SHOTS / f"full-{key}-light-vivid.png"))
    ctx.close()
    return out


def build_compare(theme: str, backdrop: str, paths: list[Path]) -> Path:
    ims = [Image.open(p).convert("RGB") for p in paths]
    w, h = ims[0].size
    lw = 190
    canvas = Image.new("RGB", (w + lw, h * len(ims)), (238, 240, 242))
    for i, (p, s) in enumerate(zip(paths, SCHEMES)):
        canvas.paste(Image.open(p).convert("RGB"), (lw, i * h))
        canvas.paste(label_img(lw, h, s), (0, i * h))
    out = D / f"compare-{theme}-{backdrop}.png"
    canvas.save(out)
    return out


def main() -> None:
    D.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    proc = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                for theme in ("light", "dark"):
                    for backdrop in ("plain", "vivid"):
                        paths = [capture(browser, s, theme, backdrop) for s in SCHEMES]
                        out = build_compare(theme, backdrop, paths)
                        print("compare", out.name)
                        closepaths = [SHOTS / f"close-{s[0]}-{theme}-{backdrop}.png" for s in SCHEMES]
                        ims = [Image.open(p).convert("RGB") for p in closepaths]
                        w, h = ims[0].size
                        lw = 150
                        canvas = Image.new("RGB", (w + lw, h * len(ims)), (238, 240, 242))
                        for i, (cp, sg) in enumerate(zip(closepaths, SCHEMES)):
                            canvas.paste(Image.open(cp).convert("RGB"), (lw, i * h))
                            d = ImageDraw.Draw(canvas)
                            d.text((14, i * h + h // 2 - 18), sg[0], font=font(26), fill=(29, 29, 31))
                            d.text((14, i * h + h // 2 + 12), "现状" if sg[0] == "V0" else "候选", font=font(14), fill=(110, 110, 115))
                        cpath = D / f"compare-close-{theme}-{backdrop}.png"
                        canvas.save(cpath)
                        print("compare-close", cpath.name)
            finally:
                browser.close()
    finally:
        proc.kill(); time.sleep(0.3)
    print("DONE")


if __name__ == "__main__":
    main()
