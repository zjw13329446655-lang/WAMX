"""P1 论证 · 大图样张（2x / 2880×1800），只做样式覆盖、不动生产代码。

产物：
  大图/01-素材库-V0现状@2x.png      大图/01-素材库-P1@2x.png
  ...（框架库 / 音乐库 / 任务后台）
  大图/05-深色-素材库-P1@2x.png    大图/05-深色-任务后台-P1@2x.png
  大图/06-任务后台-内容86%-P1@2x.png
  大图/07-任务后台-抽屉-P1@2x.png
  大图/对比-<页面>-V0左-P1右.png   （每张 2880 宽，两屏并排）
  大图.html                          （索引页，点开即看大图）
"""
from __future__ import annotations

import html
import os
from pathlib import Path

from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "work" / "mockups" / "2026-12-10-玻璃内容区"
BIG = OUT / "大图"
BASE = os.environ.get("WAMX_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
INIT = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
        " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")

BRAND_BG = """
html,body{
  background:
    radial-gradient(900px 640px at 12% 6%, rgba(212,232,222,.85), transparent 62%),
    radial-gradient(820px 560px at 92% 10%, rgba(246,229,210,.85), transparent 58%),
    linear-gradient(135deg,#f7f7f9 0%,#eff0f2 100%) !important;
  background-attachment:fixed !important;
}
.app-shell{ background:transparent !important; }
"""
DARK_BG = """
html[data-theme="dark"],html[data-theme="dark"] body{
  background:
    radial-gradient(900px 640px at 12% 6%, rgba(34,52,42,.9), transparent 62%),
    radial-gradient(820px 560px at 92% 10%, rgba(52,40,34,.75), transparent 58%),
    linear-gradient(135deg,#08090c 0%,#14151a 100%) !important;
  background-attachment:fixed !important;
}
.app-shell{ background:transparent !important; }
"""
CARD = """
.page .card{
  background:rgba(255,255,255,.93) !important;
  border-color:rgba(255,255,255,.60) !important;
  box-shadow:0 6px 20px rgba(0,0,0,.09) !important;
  transition:transform 160ms ease, box-shadow 160ms ease;
}
.page .card:hover{ box-shadow:0 14px 34px rgba(0,0,0,.15) !important; transform:translateY(-2px); }
html[data-theme="dark"] .page .card{
  background:rgba(28,28,34,.92) !important;
  border-color:rgba(255,255,255,.10) !important;
  box-shadow:0 10px 28px rgba(0,0,0,.45) !important;
}
"""


def sheet(alpha: float) -> str:
    return f"""
    .content-sheet{{
      background:rgba(255,255,255,{alpha}) !important;
      -webkit-backdrop-filter:blur(24px) saturate(140%);
      backdrop-filter:blur(24px) saturate(140%);
      border:1px solid rgba(255,255,255,.50) !important;
    }}
    html[data-theme="dark"] .content-sheet{{ background:rgba(19,19,23,{alpha}) !important; }}
    """


P1 = BRAND_BG + sheet(.80) + CARD
P1_86 = BRAND_BG + sheet(.86) + CARD
P1_DARK = DARK_BG + sheet(.80) + CARD
PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]


def capture(browser, theme: str, css: str, page: str, name: str, drawer: bool = False, scroll: int = 90) -> Path:
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    ctx.add_init_script(INIT % theme)
    pg = ctx.new_page()
    pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1500)
    if css:
        pg.add_style_tag(content=css); pg.wait_for_timeout(320)
    label = {"lib": "素材库", "fw": "框架库", "music": "音乐库", "task": "任务后台"}[page]
    pg.locator(f".rail [aria-label='{label}']").click(); pg.wait_for_timeout(950)
    if drawer:
        pg.locator(".task-next").click(); pg.wait_for_timeout(900)
    elif page in ("lib", "fw", "task"):
        try:
            pg.locator(f'.page[data-page="{page}"] .content-body').evaluate(f"el => el.scrollTop = {scroll}")
        except Exception:
            pass
        pg.wait_for_timeout(250)
    fp = BIG / name
    pg.screenshot(path=str(fp))
    ctx.close()
    return fp


def main() -> None:
    BIG.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            for idx, (key, label) in enumerate(PAGES, start=1):
                capture(browser, "light", "", key, f"{idx:02d}-{label}-V0现状@2x.png")
                capture(browser, "light", P1, key, f"{idx:02d}-{label}-P1@2x.png")
            capture(browser, "dark", P1_DARK, "lib", "05-深色-素材库-P1@2x.png")
            capture(browser, "dark", P1_DARK, "task", "05-深色-任务后台-P1@2x.png")
            capture(browser, "light", P1_86, "task", "06-任务后台-内容86%-P1@2x.png")
            capture(browser, "light", P1, "task", "07-任务后台-抽屉-P1@2x.png", drawer=True)
        finally:
            browser.close()

    # 并排对比大图：每张 2880 宽（左 V0 / 右 P1，各按 1440 原生像素贴上）
    f = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Unicode.ttf', 22)
    for idx, (key, label) in enumerate(PAGES, start=1):
        a = Image.open(BIG / f"{idx:02d}-{label}-V0现状@2x.png").convert("RGB").resize((1440, 900), Image.LANCZOS)
        b = Image.open(BIG / f"{idx:02d}-{label}-P1@2x.png").convert("RGB").resize((1440, 900), Image.LANCZOS)
        sheet_img = Image.new("RGB", (2880, 944), (232, 232, 236))
        d = ImageDraw.Draw(sheet_img)
        d.rectangle([0, 0, 2880, 40], fill=(255, 255, 255))
        d.text((12, 9), f"{label} · 左：V0 现状", font=f, fill=(150, 60, 60))
        d.text((1452, 9), f"{label} · 右：P1（内容纸 80% + blur24，与筛选栏同款）", font=f, fill=(40, 120, 70))
        sheet_img.paste(a, (0, 44)); sheet_img.paste(b, (1440, 44))
        sheet_img.save(BIG / f"对比-{label}-V0左-P1右.png")

    # 索引页
    imgs = sorted(BIG.glob("*.png"), key=lambda x: x.name)
    cards = "".join(
        f'<figure><a href="大图/{html.escape(p.name)}"><img src="大图/{html.escape(p.name)}" loading="lazy"></a>'
        f'<figcaption>{html.escape(p.name)}</figcaption></figure>' for p in imgs)
    page_html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>WAMX · P1 大图样张</title>
<style>
 body{{margin:0;padding:28px 36px 60px;background:#eef0f2;color:#1d1d1f;
      font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",Arial,sans-serif}}
 h1{{font-size:22px;margin:0 0 6px}} p{{color:#6e6e73;margin:0 0 20px}}
 figure{{margin:0 0 26px}} img{{width:100%;display:block;border-radius:12px;box-shadow:0 10px 30px rgba(0,0,0,.12)}}
 figcaption{{color:#6e6e73;font-size:12px;margin-top:6px}}
</style></head><body>
<h1>P1 · 大图样张（2880×1800）</h1>
<p>点击图片可看原尺寸。左/右并排对比图宽度 2880。仅样式覆盖，生产代码未改。原则：四页内容纸统一 80% + blur24；卡片 93% 白；抽屉/弹窗不透明。</p>
{cards}
</body></html>"""
    (OUT / "大图.html").write_text(page_html, encoding="utf-8")
    total = sum(p.stat().st_size for p in imgs)
    print(f"big images {len(imgs)}  total {total/1024/1024:.1f} MB")
    print("index", OUT / "大图.html")


if __name__ == "__main__":
    main()
