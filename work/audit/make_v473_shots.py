"""v4.73 搜索框图标/文字重叠修复 · 前后对比截图（自起临时实例，只读页面）。

- before：注入修复前的样式（svg 绝对定位 + input padding 归零）
- after：当前生产样式（svg 在 flex 流内、input flex:1）
输出：work/ui-shots/v4.73/搜索框-修复前vs后.png、素材库-1366-light.png、音乐库-1366-light.png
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

ROOT = Path("/Users/zhoujiawen/Documents/deepseek-harness/ai自动混剪")
BACKEND = ROOT / "backend"
PY = sys.executable
CACHE = ROOT / "work" / ".cache" / "v473"
OUT = ROOT / "work" / "ui-shots" / "v4.73"
FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"

OLD_CSS = """
.page .content-head > .search-wrap svg { position:absolute !important; left:12px !important; }
.page .content-head > .search-wrap .input { padding:0 !important; flex:0 1 auto !important; width:auto !important; }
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
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v473_%d.mp4" % i, ratio, w, h))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
for i in range(1, 5):
    conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (?,1,?,?,?)", (i, i, 'a', i))
conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
             "(1,'验收音乐','/tmp/wamx_v473_m1.mp3',120.0,1048576,44100,2)")
conn.commit()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def start_server() -> tuple[subprocess.Popen, str]:
    lib = CACHE / "lib2"
    shutil.rmtree(lib, ignore_errors=True); lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']);"
                              " from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env2 = dict(env, QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env2)
    base = f"http://127.0.0.1:{port}"
    for _ in range(90):
        try:
            with urllib.request.urlopen(base + "/api/health") as r:
                if r.status == 200:
                    return proc, base
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("临时服务启动失败")


def clip_head(pg, page_key: str):
    head = pg.locator(f".page[data-page='{page_key}'] .content-head").bounding_box()
    return {"x": 78, "y": max(0, head["y"] - 6), "width": 1366 - 78 - 12, "height": head["height"] + 12}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    proc, base = start_server()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            try:
                rows = []
                for key, label in (("lib", "素材库"), ("music", "音乐库")):
                    for mode, css in (("before", OLD_CSS), ("after", "")):
                        ctx = b.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=2)
                        ctx.add_init_script("localStorage.setItem('wamx-theme','light');"
                                            " localStorage.setItem('wamx-nav','rail');"
                                            " localStorage.setItem('wamx-side','open');")
                        pg = ctx.new_page()
                        pg.goto(base + "/", wait_until="networkidle")
                        pg.wait_for_timeout(1400)
                        if key != "lib":
                            pg.locator(f".rail [aria-label='{label}']").click(); pg.wait_for_timeout(800)
                        if css:
                            pg.add_style_tag(content=css); pg.wait_for_timeout(250)
                        fp = OUT / f"{key}-{mode}-head.png"
                        pg.screenshot(path=str(fp), clip=clip_head(pg, key))
                        if mode == "after":
                            pg.screenshot(path=str(OUT / f"{key}-1366-light.png"))
                        rows.append((label, mode, fp))
                        ctx.close()
                # 拼图：2 页 × before/after
                ims = [(lab, mode, Image.open(fp).convert("RGB")) for lab, mode, fp in rows]
                w = max(im.width for _, _, im in ims)
                h = ims[0][2].height
                lw, rh = 220, h + 46
                canvas = Image.new("RGB", (w + lw, rh * len(ims)), (238, 240, 242))
                d = ImageDraw.Draw(canvas)
                for i, (lab, mode, im) in enumerate(ims):
                    y = i * rh
                    canvas.paste(im, (lw, y + 40))
                    d.text((18, y + 40 + h // 2 - 22), lab, font=ImageFont.truetype(FONT, 20), fill=(29, 29, 31))
                    d.text((18, y + 40 + h // 2 + 6), "修复前" if mode == "before" else "修复后",
                           font=ImageFont.truetype(FONT, 15), fill=(200, 60, 60) if mode == "before" else (60, 140, 60))
                    d.rectangle([lw, y + 40, lw + w, y + 40 + h], outline=(220, 222, 226))
                canvas.save(OUT / "搜索框-修复前vs后.png")
                print("saved", OUT / "搜索框-修复前vs后.png")
            finally:
                b.close()
    finally:
        proc.kill(); time.sleep(0.3)


if __name__ == "__main__":
    main()
