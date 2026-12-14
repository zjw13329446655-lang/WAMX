"""6 项待定样张 · 公共工具（只读页面 + 样式注入，不改生产代码）。

用途：`work/mockups/2026-12-11-最后6项/` 下的各项样张脚本复用——起临时实例（带种子数据）、
打开真实页面、等待开屏、打开抽屉/切分区、截图。

用法：
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _common import start_server, new_ctx, wait_splash, shot, open_drawer, open_pack_section

注意：临时库在 work/.cache/last6/，不碰真实 library；别改 web/ 下任何文件。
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

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
MOCK = ROOT / "work" / "mockups" / "2026-12-11-最后6项"
SHOTS = MOCK / "shots"
CACHE = ROOT / "work" / ".cache" / "last6"
PY = sys.executable

# 种子数据：12 素材 + 1 框架 1 槽 8 候选 + 文件夹/标签 + 1 完成任务 8 成片 + 4 音乐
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
                 (i, "样张素材 %02d" % i, "/tmp/wamx_last6_%d.mp4" % i, ratio, w, h))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'样张框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
for i in range(1, 9):
    conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (?,1,?,?,?)",
                 (i, i, 'a', i))
conn.execute("INSERT INTO folders(id,name,sort_order) VALUES (1,'样张文件夹',1)")
conn.execute("INSERT INTO tags(id,name,scope,sort_order) VALUES (1,'样张标签','media',1)")
conn.execute("INSERT INTO tasks(id,name,config,status,total,done,progress) VALUES "
             "(1,'样张任务','[{\"swap_mode\":\"fixed\",\"ratios\":[\"9:16\"],\"count\":8,\"framework_id\":1}]',"
             "'done',8,8,100)")
for i in range(1, 9):
    conn.execute("INSERT INTO results(id,task_id,index_num,name,abs_path,duration,width,height,ratio,framework_id,status) "
                 "VALUES (?,1,?,?,?,6,720,1280,'9:16',1,'done')",
                 (i, i, "样张成片 %02d" % i, "/tmp/wamx_last6_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "样张音乐 %02d" % i, "/tmp/wamx_last6_m%d.mp3" % i, 120.0 + i * 30, 1024 * 1024))
conn.commit()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start_server():
    """起临时实例 → (proc, base_url)。用前先调，用完 proc.kill()。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True); lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']);"
                              " from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    port = free_port()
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


INIT = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
        " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
        " localStorage.setItem('wamx-transparency','glass'); } catch (e) {}")


def new_ctx(browser, width: int = 1366, height: int = 768, theme: str = "light"):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
    ctx.add_init_script(INIT % theme)
    return ctx


def wait_splash(pg) -> None:
    for _ in range(60):
        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                       " return !s || getComputedStyle(s).display === 'none' || getComputedStyle(s).opacity === '0'; }"):
            return
        pg.wait_for_timeout(100)


def goto(pg, base: str, page: str = "lib", query: str = "") -> None:
    """打开页面并切到指定页（lib/fw/music/task）。"""
    pg.goto(base + "/" + query, wait_until="networkidle")
    pg.wait_for_timeout(1100)
    wait_splash(pg)
    label = {"lib": "素材库", "fw": "框架库", "music": "音乐库", "task": "任务后台"}[page]
    if page != "lib":
        pg.locator(f".rail [aria-label='{label}']").click()
        pg.wait_for_timeout(800)


def select_framework(pg, n: int = 4) -> None:
    """任务页第一步：勾选第一个框架并分配 n 条（纯前端状态）。"""
    pg.locator(".config-col .fw-row").first.click()
    pg.wait_for_timeout(250)
    for _ in range(n):
        pg.locator(".config-col .fw-row .stepper button").nth(1).click()
    pg.wait_for_timeout(300)


def open_drawer(pg) -> None:
    pg.locator(".task-next").click()
    pg.locator(".pack-drawer").wait_for(state="visible", timeout=3000)
    pg.wait_for_timeout(450)


def open_pack_section(pg, key: str) -> None:
    """抽屉分区：spec / visual / audio / subtitle / package。"""
    labels = {"spec": "输出规格", "visual": "画面", "audio": "音频 BGM", "subtitle": "字幕", "package": "包装"}
    pg.locator(".pd-nav-item", has_text=labels[key]).first.click()
    pg.wait_for_timeout(450)


def close_drawer(pg) -> None:
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(350)


def shot(pg, name: str, clip=None) -> Path:
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / name
    if clip:
        pg.screenshot(path=str(path), clip=clip)
    else:
        pg.screenshot(path=str(path))
    print("shot", path.name)
    return path


def inject(pg, css: str) -> None:
    pg.add_style_tag(content=css)
    pg.wait_for_timeout(300)


def clip_of(pg, selector: str, pad: int = 12):
    """返回某元素的截图区域（含外扩 padding，便于截面板特写）。"""
    b = pg.locator(selector).first.bounding_box()
    return {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad),
            "width": b["width"] + pad * 2, "height": b["height"] + pad * 2}
