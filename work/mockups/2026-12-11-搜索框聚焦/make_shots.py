"""搜索框「聚焦态」样张（2026-12-11 · 产品反馈：聚焦后的大黑框太丑，想换选中样式）。

现状：全局 `:focus-visible { outline:2px solid var(--focus-ring); outline-offset:2px }` 落在
页头搜索框内部的 `<input>` 上（透明底、34px 高、8px 圆角）——在 220×36 的玻璃胶囊里画出
一个深色圆角大框（见 V0 对照）。

做法：起临时实例 → Playwright 打开真实页面 → 只注入样式覆盖（不碰生产代码）→ 聚焦搜索框截图。
候选（焦点环改落在整个胶囊 `.search-wrap:focus-within` 上，形状 pill）：
  V0 现状      input 黑框（对照）
  A 胶囊墨环    胶囊 outline 2px 墨环，offset 2
  B 墨环+品牌绿柔光  胶囊 1.5px 墨环 + 4px 绿光晕（rail/dock 同款）
  C 淡墨细环+玻璃提亮  胶囊 1.5px --line-3 细环 + 玻璃 55%→68% 提亮
  D 冷光外扩    胶囊描边改墨色（--text-2）+ 3px accent-bg 外扩

背景两种：plain = 普通客户端；window = `?window=1` 模拟桌面壁纸（与产品截图同款）。
用法：.venv/bin/python work/mockups/2026-12-11-搜索框聚焦/make_shots.py
输出：shots/*.png、compare-*.png、index.html、README.md（本脚本写 README 由人工后续补充）。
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
D = ROOT / "work" / "mockups" / "2026-12-11-搜索框聚焦"
SHOTS = D / "shots"
CACHE = ROOT / "work" / ".cache" / "search-focus"
BACKEND = ROOT / "backend"
PY = sys.executable
FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
BASE = ""

INIT = ("try { localStorage.setItem('wamx-nav','rail'); localStorage.setItem('wamx-side','open');"
        " localStorage.setItem('wamx-motion','normal'); localStorage.setItem('wamx-transparency','glass');"
        " localStorage.setItem('wamx-theme','%s'); } catch (e) {}")

SEL = ".page .content-head > .search-wrap"

SCHEMES = [
    ("V0", "现状（对照）", "input 上 2px 墨色大框（全局 :focus-visible）", ""),
    ("A", "胶囊墨环", "焦点环落在整个搜索胶囊（2px 墨环、offset 2）", f"""
      {SEL}:focus-within {{
        outline: 2px solid var(--focus-ring) !important; outline-offset: 2px !important;
      }}
    """),
    ("B", "墨环 + 品牌绿柔光", "胶囊 1.5px 墨环 + 4px 品牌绿光晕（rail / dock 同款）", f"""
      {SEL}:focus-within {{
        outline: 1.5px solid var(--focus-ring) !important; outline-offset: 1px !important;
        box-shadow: var(--sh-float-chip), var(--sh-chip-inset), 0 0 0 4px rgba(201,244,91,.28) !important;
      }}
    """),
    ("C", "淡墨细环 + 玻璃提亮", "胶囊 1.5px --line-3 细环 + 玻璃 55%→68%（聚焦更实）", f"""
      {SEL}:focus-within {{
        outline: 1.5px solid var(--line-3) !important; outline-offset: 1px !important;
        background: rgba(255,255,255,.68) !important;
        box-shadow: var(--sh-float-chip), var(--sh-chip-inset) !important;
      }}
    """),
    ("D", "冷光外扩", "胶囊描边改墨色（--text-2）+ 3px accent-bg 外扩（无 outline）", f"""
      {SEL}:focus-within {{
        outline: none !important;
        border-color: var(--text-2) !important;
        box-shadow: 0 0 0 3px var(--accent-bg), var(--sh-float-chip), var(--sh-chip-inset) !important;
      }}
    """),
]

# 让焦点环从 input 移到胶囊：所有候选都先清掉 input 自身的 outline
NO_INPUT_RING = " .page .content-head > .search-wrap input:focus-visible { outline: none !important; } "

DARK_EXTRA = {
    "V0": "",
    "A": "",
    "B": "",
    "C": f"""
      {SEL}:focus-within {{ background: rgba(26,26,31,.70) !important; }}
    """,
    "D": "",
}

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
                 (i, "样张素材 %02d" % i, "/tmp/wamx_sf_%d.mp4" % i, ratio, w, h))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'样张框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (1,1,1,'a',0)")
conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
             "(1,'样张音乐','/tmp/wamx_sf_m1.mp3',120.0,1048576,44100,2)")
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
    raise SystemExit("临时服务启动失败")


def font(sz: int):
    return ImageFont.truetype(FONT, sz)


def label_img(width: int, height: int, scheme) -> Image.Image:
    im = Image.new("RGB", (width, height), (238, 240, 242))
    d = ImageDraw.Draw(im)
    d.text((18, max(6, height // 2 - 34)), scheme[0], font=font(28), fill=(29, 29, 31))
    d.text((18, max(6, height // 2)) , scheme[1], font=font(16), fill=(29, 29, 31))
    return im


def wait_splash(pg) -> None:
    for _ in range(50):
        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                       " return !s || getComputedStyle(s).display === 'none' || getComputedStyle(s).opacity === '0'; }"):
            return
        pg.wait_for_timeout(100)


def capture(browser, scheme, theme: str, bg: str) -> Path:
    key, name, desc, css = scheme
    ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=2)
    ctx.add_init_script(INIT % theme)
    pg = ctx.new_page()
    url = BASE + ("/?window=1" if bg == "window" else "/")
    pg.goto(url, wait_until="networkidle")
    pg.wait_for_timeout(1200)
    wait_splash(pg)
    if css:
        extra = NO_INPUT_RING + css.replace("{SEL}", SEL)
        if theme == "dark" and DARK_EXTRA.get(key):
            extra += DARK_EXTRA[key].replace("{SEL}", SEL)
        pg.add_style_tag(content=extra)
    pg.wait_for_timeout(300)
    # 聚焦素材库搜索框（输入框内点击，显示真实聚焦态）
    inp = pg.locator(".page[data-page='lib'] .content-head .search-wrap input")
    inp.click()
    pg.wait_for_timeout(350)
    head = pg.locator(".page[data-page='lib'] .content-head").bounding_box()
    clip = {"x": 78, "y": max(0, head["y"] - 10), "width": 1366 - 78 - 12, "height": head["height"] + 20}
    out = SHOTS / f"{key}-{theme}-{bg}.png"
    pg.screenshot(path=str(out), clip=clip)
    ctx.close()
    return out


def build_compare(theme: str, bg: str, paths: list[Path]) -> Path:
    ims = [Image.open(p).convert("RGB") for p in paths]
    w, h = ims[0].size
    lw = 210
    canvas = Image.new("RGB", (w + lw, h * len(ims)), (238, 240, 242))
    for i, p in enumerate(paths):
        canvas.paste(Image.open(p).convert("RGB"), (lw, i * h))
        canvas.paste(label_img(lw, h, SCHEMES[i]), (0, i * h))
        ImageDraw.Draw(canvas).rectangle([lw, i * h, lw + w, i * h + h - 1], outline=(222, 224, 228))
    out = D / f"compare-{theme}-{bg}.png"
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
                    for bg in ("plain", "window"):
                        paths = [capture(browser, s, theme, bg) for s in SCHEMES]
                        out = build_compare(theme, bg, paths)
                        print("compare", out.name)
            finally:
                browser.close()
    finally:
        proc.kill(); time.sleep(0.3)
    print("DONE")


if __name__ == "__main__":
    main()
