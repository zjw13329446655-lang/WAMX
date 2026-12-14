"""玻璃强度三档 × Mica/Acrylic 模拟样张（生产代码零改动）

背景：v4.82 真机截图确认「满窗卡片窗口」已生效，但整窗处于「减少透明=实底」分支，
      玻璃被 CSS 关掉；同时当前叠法（Mica + 40% 柔化层 + 80% 内容纸）壁纸可见度≈12%，
      即使恢复玻璃也很淡。本样张用用户真实蓝壁纸模拟材质，比较 3 档玻璃强度的观感。

做法（只读 + 注入）：
  1. simulate_materials.py 把壁纸处理成 mica-light.jpg / acrylic-light.jpg（近似材质，非真机 DWM）；
  2. Playwright 打开真实页面 ?shell=tauri&glass=native&frame=frameless（临时端口 + 临时空库）；
  3. 注入：材质图做 #app 背景（被 30 圆角裁切）+ 卡片内柔化层 + 4 个玻璃 token 的档位值；
  4. 无背景截图（圆角外透明）→ 叠到壁纸桌面上 → 输出单窗/桌面/对比网格；
  5. 采样纸面/浮片像素，算 --text-1/--text-2 对比度，写进 README/报告。

档位（浅色）：            S0 现状   S1 保守   S2 明显   S3 很强
  --glass-sheet-bg   .80      .72      .65      .58
  --glass-panel-bg   .80      .72      .65      .58
  --glass-chip-bg    .55      .48      .42      .35
  --wash-bg          .40      .30      .22      .12

用法：.venv/bin/python work/mockups/2026-12-12-玻璃强度/make_shots.py
"""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
MOCK = Path(__file__).resolve().parent
SHOTS = MOCK / "shots"
MAT = MOCK / "materials"
WALL = MOCK / "wallpaper-blue.jpg"
CACHE = ROOT / "work" / ".cache" / "glass-strength"
BACKEND = ROOT / "backend"
PY = sys.executable

FONT_CN = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_BOLD = "/System/Library/Fonts/STHeiti Medium.ttc"

TEXT1 = (29, 29, 31)      # --text-1 #1d1d1f
TEXT2 = (110, 110, 115)   # --text-2 #6e6e73

# 档位：名称 → (sheet, panel, chip, wash)
LEVELS = [
    ("S0 现状", 0.80, 0.80, 0.55, 0.40),
    ("S1 保守", 0.72, 0.72, 0.48, 0.30),
    ("S2 明显", 0.65, 0.65, 0.42, 0.22),
    ("S3 很强", 0.58, 0.58, 0.35, 0.12),
    # 补充方案：内容纸维持 0.80（正文/副标对比度不降），只把外壳/侧栏/浮片做透
    ("S2b 只透外壳", 0.80, 0.72, 0.42, 0.22),
]
MATERIALS = [
    ("mica", "mica-light.jpg", "Mica（Win11：近不透明淡色面）"),
    ("acrylic", "acrylic-light.jpg", "Acrylic（模糊窗后桌面：更透）"),
]
RECOMMENDED = {"level": "S2 明显", "material": "acrylic"}

SERVER_BOOT = r"""
import os, sys, uvicorn
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""

INIT_JS = ("try { localStorage.setItem('wamx-theme','light'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','glass'); } catch (e) {}")


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start_server():
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True); lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']);"
                              " from qcmix import db, library; db.init_db(); library.migrate(); db.set_schema_version()"],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    port = free_port()
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=dict(env, QCMIX_PORT=str(port)))
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            with urllib.request.urlopen(base + "/api/health") as r:
                if r.status == 200:
                    return proc, base
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("临时服务启动失败")


def level_css(level, material_url: str) -> str:
    name, sheet, panel, chip, wash = level
    return f"""
html, body {{ background: transparent !important; }}
html[data-glass="native"] .glass-wash {{ display: none !important; }}
#app {{
  background-image: url("{material_url}") !important;
  background-size: cover !important; background-position: center !important;
  background-repeat: no-repeat !important;
}}
:root {{
  --glass-sheet-bg: rgba(255,255,255,{sheet:.2f});
  --glass-panel-bg: rgba(255,255,255,{panel:.2f});
  --glass-chip-bg: rgba(255,255,255,{chip:.2f});
  --wash-bg: rgba(245,245,247,{wash:.2f});
}}
/* 卡片内柔化层（替代 .glass-wash：必须画在 #app 里才能被 30 圆角裁切） */
#wamx-demo-wash {{
  position:absolute; inset:0; z-index:-1; pointer-events:none;
  background:var(--wash-bg); border-radius:var(--r-6);
}}
"""


def apply_level(pg, level, material_file: str) -> None:
    pg.add_style_tag(content=level_css(level, "/__mock__/" + material_file))
    pg.evaluate("""() => {
      const app = document.querySelector('#app');
      let w = document.getElementById('wamx-demo-wash');
      if (!w) { w = document.createElement('div'); w.id = 'wamx-demo-wash';
                w.setAttribute('aria-hidden', 'true'); app.prepend(w); }
    }""")
    pg.wait_for_timeout(420)


def apply_solid(pg) -> None:
    """现状实底：减少透明=开（对齐真机截图）——无材质、无圆角、纸/浮片全实底。"""
    pg.evaluate("""() => {
      const app = document.querySelector('#app');
      app.style.backgroundImage = 'none';
      const w = document.getElementById('wamx-demo-wash');
      if (w) w.remove();
      document.documentElement.setAttribute('data-transparency', 'solid');
    }""")
    pg.wait_for_timeout(320)


def boxes(pg) -> dict:
    return pg.evaluate("""() => {
      const b = (s) => { const el = document.querySelector(s); if (!el) return null;
        const r = el.getBoundingClientRect();
        return {x:r.x, y:r.y, w:r.width, h:r.height}; };
      return {sheet:b('.content-sheet'), search:b('.content-head .search-wrap'),
              head:b('.content-head'), panel:b('.side-panel'), app:b('#app')};
    }""")


def shot_rgba(pg) -> Image.Image:
    raw = pg.screenshot(omit_background=True)
    return Image.open(io.BytesIO(raw)).convert("RGBA")


def wallpaper_bg(size) -> Image.Image:
    return ImageOps.fit(Image.open(WALL).convert("RGB"), size, method=Image.LANCZOS)


def flatten(img: Image.Image) -> Image.Image:
    """单窗图：圆角外补壁纸（用于对比网格）。"""
    bg = wallpaper_bg(img.size)
    bg.paste(img, (0, 0), img)
    return bg


def desktop_hero(img: Image.Image) -> Image.Image:
    """桌面图：整张壁纸（2x）居中放窗口，圆角外透真实桌面。"""
    wall = Image.open(WALL).convert("RGB")
    canvas = wall.resize((wall.width * 2, wall.height * 2), Image.LANCZOS)
    x = (canvas.width - img.width) // 2
    y = (canvas.height - img.height) // 2
    canvas.paste(img, (x, y), img)
    return canvas


def hero_crop(img: Image.Image, aspect: float = 640 / 384) -> Image.Image:
    """桌面裁切：窗口居中 + 四周留壁纸边距，让 30 圆角卡片与桌面边界看得见。"""
    hero = desktop_hero(img)
    W2, H2 = img.size
    cw = min(hero.width, int(round(H2 * aspect)) + 0)
    cw = max(W2 + 240, cw)
    ch = int(round(cw / aspect))
    if ch < H2 + 200:
        ch = H2 + 200
        cw = int(round(ch * aspect))
    cx, cy = hero.width // 2, hero.height // 2
    return hero.crop((cx - cw // 2, cy - ch // 2, cx + cw // 2, cy + ch // 2))


def lum(c) -> float:
    def f(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def ratio(a, b) -> float:
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def avg(im: Image.Image, x: int, y: int, r: int = 8):
    px = im.load()
    tot = [0, 0, 0]; n = 0
    for dx in range(-r, r + 1, 2):
        for dy in range(-r, r + 1, 2):
            xx = max(0, min(im.width - 1, x + dx)); yy = max(0, min(im.height - 1, y + dy))
            c = px[xx, yy]
            tot[0] += c[0]; tot[1] += c[1]; tot[2] += c[2]; n += 1
    return tuple(round(t / n) for t in tot)


def block_color(im: Image.Image, box: dict, lo: float = 0.55, hi: float = 0.95):
    """鲁棒取「底色」：在元素框内切小块取均值，按亮度排序后取 lo~hi 分位（避开文字/图标/描边）。"""
    px = im.load()
    x0 = int(box["x"] * 2); y0 = int(box["y"] * 2)
    w = int(box["w"] * 2); h = int(box["h"] * 2)
    step = max(8, min(w, h) // 22)
    patches = []
    for y in range(y0 + step, y0 + h - step, step):
        for x in range(x0 + step, x0 + w - step, step):
            c = avg(im, x, y, r=max(2, step // 2 - 1))
            patches.append(c)
    patches.sort(key=lambda c: lum(c))
    if not patches:
        return (255, 255, 255)
    a = int(len(patches) * lo); b = max(a + 1, int(len(patches) * hi))
    sel = patches[a:b]
    return tuple(round(sum(c[i] for c in sel) / len(sel)) for i in range(3))


def measure(flat: Image.Image, bx: dict) -> dict:
    """在 2x 合成图上取纸面 / 浮片底色，算 text-1 / text-2 对比度（合成图坐标 = CSS×2）。"""
    paper = block_color(flat, bx["sheet"])
    chip = block_color(flat, bx["search"])
    return {
        "paper": paper,
        "chip": chip,
        "paper_text1": round(ratio(TEXT1, paper), 2),
        "paper_text2": round(ratio(TEXT2, paper), 2),
        "chip_text1": round(ratio(TEXT1, chip), 2),
    }


# ── 对比网格 ──────────────────────────────────────────────────────────────
def build_grid(cells: dict, out: Path) -> None:
    """cells[(level_name, mat_key)] = 桌面裁切图（窗口 + 边距）"""
    CW, CH = 640, 384
    LBL = 300
    M, GAP, HEAD = 48, 22, 84
    cols = len(MATERIALS)
    rows = len(LEVELS)
    total_w = M * 2 + LBL + cols * CW + (cols - 1) * GAP
    total_h = M + 116 + HEAD + rows * (CH + GAP) + 70
    canvas = Image.new("RGB", (total_w, total_h), (246, 246, 248))
    d = ImageDraw.Draw(canvas)
    f_title = ImageFont.truetype(FONT_BOLD, 40)
    f_sub = ImageFont.truetype(FONT_CN, 22)
    f_head = ImageFont.truetype(FONT_BOLD, 24)
    f_lbl = ImageFont.truetype(FONT_BOLD, 26)
    f_lbl2 = ImageFont.truetype(FONT_CN, 20)
    f_note = ImageFont.truetype(FONT_CN, 19)

    d.text((M, M - 6), "WAMX 玻璃强度三档 × 材质模拟（浅色主题）", font=f_title, fill=(26, 26, 28))
    d.text((M, M + 52), "底 = 用户真实蓝壁纸；Mica / Acrylic 为近似模拟（非真机 DWM 实拍）；生产代码零改动",
           font=f_sub, fill=(90, 90, 96))

    top = M + 116
    x0 = M + LBL
    for i, (key, _f, label) in enumerate(MATERIALS):
        cx = x0 + i * (CW + GAP)
        d.text((cx, top + 18), label, font=f_head, fill=(26, 26, 28))
    top += HEAD

    for r, (lname, sheet, panel, chip, wash) in enumerate(LEVELS):
        y = top + r * (CH + GAP)
        star = (" ★推荐" if lname == RECOMMENDED["level"]
                else (" · 正文最稳" if lname.startswith("S2b") else ""))
        d.text((M, y + 12), f"{lname}{star}", font=f_lbl, fill=(26, 26, 28))
        d.text((M, y + 48), f"纸 {sheet:.2f} · 栏 {panel:.2f}", font=f_lbl2, fill=(96, 96, 102))
        d.text((M, y + 74), f"浮片 {chip:.2f} · 柔化 {wash:.2f}", font=f_lbl2, fill=(96, 96, 102))
        for c, (mkey, _f, _lbl) in enumerate(MATERIALS):
            cx = x0 + c * (CW + GAP)
            im = cells[(lname, mkey)].resize((CW, CH), Image.LANCZOS)
            canvas.paste(im, (cx, y))
            if (lname, mkey) == (RECOMMENDED["level"], RECOMMENDED["material"]):
                d.rectangle([cx, y, cx + CW - 1, y + CH - 1], outline=(201, 106, 63), width=4)

    note = ("真机核对：① 设置浮层「减少透明」关闭（localStorage wamx-transparency）；② Windows「透明效果」开启；"
            "③ 材质档位用 WAMX_MATERIAL=acrylic / mica 对比实拍。")
    d.text((M, total_h - 52), note, font=f_note, fill=(120, 120, 126))
    canvas.save(out, quality=92)
    print("grid ->", out.name, canvas.size)


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    if not (MAT / "mica-light.jpg").exists():
        subprocess.run([PY, str(MOCK / "simulate_materials.py")], check=True)
    proc, base = start_server()
    results = {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                def new_page():
                    ctx = browser.new_context(viewport={"width": 1366, "height": 800},
                                              device_scale_factor=2)
                    ctx.add_init_script(INIT_JS)
                    pg = ctx.new_page()
                    pg.route("**/__mock__/*", lambda route: route.fulfill(
                        status=200, content_type="image/jpeg",
                        body=(MAT / route.request.url.rsplit("/", 1)[-1]).read_bytes()))
                    pg.goto(base + "/?shell=tauri&glass=native&frame=frameless",
                            wait_until="networkidle")
                    pg.wait_for_timeout(1000)
                    for _ in range(60):
                        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                                       " return !s || getComputedStyle(s).display === 'none'; }"):
                            break
                        pg.wait_for_timeout(100)
                    # 真机是 Windows：强制 Windows 窗口按钮（右上玻璃三枚），并解除浏览器下的 IPC 禁用态
                    pg.evaluate("""() => {
                      const h = document.documentElement;
                      h.removeAttribute('data-frame-os');
                      const c = document.getElementById('frameChrome');
                      if (c) { c.removeAttribute('data-frame-ipc');
                        c.querySelectorAll('.frame-btn').forEach(b => { b.disabled = false; }); }
                    }""")
                    pg.wait_for_timeout(150)
                    return ctx, pg

                # 0) 现状实底（减少透明=开）——对齐真机截图
                ctx, pg = new_page()
                apply_solid(pg)
                img = shot_rgba(pg)
                desktop_hero(img).save(SHOTS / "00-现状-实底.png")
                print("shot 00-现状-实底.png")
                ctx.close()

                # 1) 档位 × 材质
                cells = {}
                for lname, sheet, panel, chip, wash in LEVELS:
                    for mkey, mfile, _mlabel in MATERIALS:
                        ctx, pg = new_page()
                        apply_level(pg, (lname, sheet, panel, chip, wash), mfile)
                        bx = boxes(pg)
                        img = shot_rgba(pg)
                        flat = flatten(img)
                        cell = hero_crop(img)
                        tag = lname.split()[0]
                        flat.save(SHOTS / f"w-{tag}-{mkey}.png")
                        results[f"{lname}|{mkey}"] = measure(flat, bx)
                        cells[(lname, mkey)] = cell
                        hero = desktop_hero(img)
                        hero.save(SHOTS / f"hero-{tag}-{mkey}.png")
                        if lname == RECOMMENDED["level"] and mkey == RECOMMENDED["material"]:
                            flat.crop((0, 0, 1180, 760)).save(SHOTS / "detail-S2-acrylic.png")
                        hero.crop((hero.width // 2 - 1500, hero.height // 2 - 900,
                                   hero.width // 2 + 1500, hero.height // 2 + 900)) \
                            .save(SHOTS / f"cell-{tag}-{mkey}.png")
                        print("shot", f"w-{tag}-{mkey}.png")
                        ctx.close()

                build_grid(cells, SHOTS / "compare-3档-材质.png")
            finally:
                browser.close()
    finally:
        proc.kill()

    (MOCK / "measure.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
    print("measure ->", MOCK / "measure.json")


if __name__ == "__main__":
    main()
