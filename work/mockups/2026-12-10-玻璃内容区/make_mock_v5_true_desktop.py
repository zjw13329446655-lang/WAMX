"""终态论证：真桌面透显（模拟真实桌面壁纸）+ 小字清理样张。只做样式覆盖，不动生产代码。

原理：Mac 客户端最终用「透明窗口 + 页面背景透明」，让真实桌面壁纸透进窗口；
样张用真实 macOS 壁纸作为窗口后面的桌面来模拟（calm=Sonoma Horizon；vivid=iMac Pink；
busy=用素材缩略图拼的花哨壁纸），并验证「应用级柔化层（wash）」对可读性的作用。
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "work" / "mockups" / "2026-12-10-玻璃内容区"
WALL = D / "壁纸"
OUT = D / "真桌面样张"
BASE = os.environ.get("WAMX_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
INIT = ("try { localStorage.setItem('wamx-theme','light'); localStorage.setItem('wamx-nav','rail');"
        " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")
FONT = '/System/Library/Fonts/Supplemental/Arial Unicode.ttf'


def font(sz):
    return ImageFont.truetype(FONT, sz)


def p1_css(wall: str, wash: float) -> str:
    wash_css = f"linear-gradient(rgba(245,245,247,{wash}),rgba(245,245,247,{wash}))," if wash > 0 else ""
    return f"""
html,body{{
  background: {wash_css} url("http://wallpaper.local/{wall}") center/cover no-repeat fixed !important;
}}
.app-shell{{ background:transparent !important; }}
.content-sheet{{
  background:rgba(255,255,255,.80) !important;
  -webkit-backdrop-filter:blur(24px) saturate(140%);
  backdrop-filter:blur(24px) saturate(140%);
  border:1px solid rgba(255,255,255,.50) !important;
}}
.page .card{{
  background:rgba(255,255,255,.93) !important;
  border-color:rgba(255,255,255,.60) !important;
  box-shadow:0 6px 20px rgba(0,0,0,.09) !important;
}}
.page .card:hover{{ box-shadow:0 14px 34px rgba(0,0,0,.15) !important; transform:translateY(-2px); }}
"""


def shot(browser, name: str, wall: str, wash: float, page: str = "lib", hide_sub: bool = False, dsf: int = 2) -> Path:
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=dsf)
    ctx.add_init_script(INIT)

    def route(r):
        f = WALL / wall
        r.fulfill(status=200, content_type="image/jpeg", body=f.read_bytes())

    ctx.route("http://wallpaper.local/*", route)
    pg = ctx.new_page()
    pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1500)
    pg.add_style_tag(content=p1_css(wall, wash)); pg.wait_for_timeout(350)
    label = {"lib": "素材库", "fw": "框架库", "music": "音乐库", "task": "任务后台"}[page]
    pg.locator(f".rail [aria-label='{label}']").click(); pg.wait_for_timeout(950)
    if hide_sub:
        pg.evaluate("document.querySelectorAll('.content-sub').forEach(el => el.style.display='none')")
        pg.wait_for_timeout(150)
    fp = OUT / name
    pg.screenshot(path=str(fp))
    ctx.close()
    return fp


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            shot(browser, "01-真桌面-素色壁纸-素材库.png", "calm.jpg", 0)
            shot(browser, "02-真桌面-素色壁纸-任务后台.png", "calm.jpg", 0, page="task")
            shot(browser, "03-真桌面-鲜艳壁纸-素材库.png", "vivid.jpg", 0)
            shot(browser, "04-真桌面-花哨壁纸-素材库.png", "busy.jpg", 0)
            shot(browser, "05-真桌面-花哨壁纸+柔化40%-素材库.png", "busy.jpg", 0.40)
            shot(browser, "06-真桌面-鲜艳壁纸+柔化40%-素材库.png", "vivid.jpg", 0.40)
            # 小字清理（素色壁纸下最容易看清对比）
            shot(browser, "07-小字-任务页-清理前.png", "calm.jpg", 0, page="task")
            shot(browser, "08-小字-任务页-清理后.png", "calm.jpg", 0, page="task", hide_sub=True)
            shot(browser, "09-小字-音乐库-清理前.png", "calm.jpg", 0, page="music")
            shot(browser, "10-小字-音乐库-清理后.png", "calm.jpg", 0, page="music", hide_sub=True)
        finally:
            browser.close()

    def crop(im_path: Path, box, size):
        im = Image.open(im_path).convert("RGB")
        # 大图是 2880×1800，先按比例换算 box（1440 基准）
        sx = im.width / 1440
        return im.crop(tuple(round(v * sx) for v in box)).resize(size, Image.LANCZOS)

    # 对比图：素色 / 鲜艳 / 花哨 / 花哨+柔化
    panels = [("素色壁纸（Sonoma Horizon）· P1", OUT / "01-真桌面-素色壁纸-素材库.png", (150, 60, 60)),
              ("鲜艳壁纸（iMac Pink）· P1", OUT / "03-真桌面-鲜艳壁纸-素材库.png", (150, 110, 30)),
              ("花哨壁纸（素材拼贴）· P1", OUT / "04-真桌面-花哨壁纸-素材库.png", (150, 60, 60)),
              ("花哨壁纸 + 应用柔化层 40% · P1", OUT / "05-真桌面-花哨壁纸+柔化40%-素材库.png", (40, 120, 70))]
    W = 1280
    ims = []
    for title, path, color in panels:
        im = Image.open(path).convert("RGB").resize((W, round(900 * W / 1440)), Image.LANCZOS)
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, W, 46], fill=(255, 255, 255))
        d.text((12, 8), title, font=font(22), fill=color)
        ims.append(im)
    h = ims[0].height
    sheet = Image.new("RGB", (W * 2 + 16, (h + 8) * 2 + 16), (232, 232, 236))
    for i, im in enumerate(ims):
        sheet.paste(im, ((i % 2) * (W + 16), (i // 2) * (h + 8)))
    sheet.save(D / "真桌面透显-四种壁纸对比.png")

    # 小字对比图（任务页 + 音乐库）
    task_b = crop(OUT / "07-小字-任务页-清理前.png", (330, 60, 1100, 106), (1540, 92))
    task_a = crop(OUT / "08-小字-任务页-清理后.png", (330, 60, 1100, 106), (1540, 92))
    music_b = crop(OUT / "09-小字-音乐库-清理前.png", (330, 60, 1000, 106), (1340, 92))
    music_a = crop(OUT / "10-小字-音乐库-清理后.png", (330, 60, 1000, 106), (1340, 92))
    for im in (task_b, task_a, music_b, music_a):
        ImageDraw.Draw(im).rectangle([2, 2, im.width - 3, im.height - 3], outline=(200, 50, 40), width=4)
    s2 = Image.new("RGB", (1600, 470), (232, 232, 236)); dd = ImageDraw.Draw(s2)
    dd.text((14, 10), "「落在玻璃上的小字」清理示例（P1 + 素色壁纸）", font=font(22), fill=(30, 30, 35))
    dd.text((14, 44), "任务页：删「单任务合计 ≤ 100 条 / 当前任务：xxx」；音乐库：删「全部音乐 · 共 N 首 · 总长」。", font=font(15), fill=(110, 110, 115))
    dd.text((14, 68), "空态/错误态文案不能删（它们是唯一出口），可保留并加标题/工具栏兜底。", font=font(15), fill=(110, 110, 115))
    dd.text((14, 100), "清理前", font=font(15), fill=(150, 60, 60)); s2.paste(task_b, (14, 124))
    dd.text((14, 222), "清理后", font=font(15), fill=(40, 120, 70)); s2.paste(task_a, (14, 246))
    dd.text((1040, 100), "音乐库·前", font=font(15), fill=(150, 60, 60)); s2.paste(music_b, (1014, 124))
    dd.text((1040, 222), "音乐库·后", font=font(15), fill=(40, 120, 70)); s2.paste(music_a, (1014, 246))
    s2.save(D / "小字清理-前后对比.png")
    print("done", D)


if __name__ == "__main__":
    main()
