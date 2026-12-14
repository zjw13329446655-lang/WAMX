"""玻璃内容区 · 一致性论证（内容纸 vs 筛选栏 同材质/同透明度）样张，只做样式覆盖。

对照：
V0 现状（内容纸 96%，筛选栏 80% + blur24）
P1 完全一致 80%：内容纸 = 筛选栏同款（80% + blur24）
P2 同材质、内容略密 86%（筛选栏 80% + 内容 86%，同 blur24）      ← 倾向推荐
P3 双向统一 84%：筛选栏与内容纸都 84% + blur24
P4 参照（上一轮 B）：内容纸 88% + blur20
底统一用「品牌浅底」（近无彩浅渐变），另给 P1/P2 各一张「演示壁纸」底对照。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "work" / "mockups" / "2026-12-10-玻璃内容区"
SHOTS = OUT / "shots-consistent"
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
WALL_BG = """
html,body{
  background:
    radial-gradient(760px 560px at 10% 6%, #bfe3d3 0%, rgba(191,227,211,0) 62%),
    radial-gradient(700px 520px at 92% 10%, #f6d3b8 0%, rgba(246,211,184,0) 58%),
    radial-gradient(900px 700px at 70% 90%, #d9c9ea 0%, rgba(217,201,234,0) 60%),
    linear-gradient(135deg,#dfe8e1 0%,#f1e6db 60%,#e8dfee 100%) !important;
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


def sheet_css(alpha: float, blur: int = 24) -> str:
    return f"""
    .content-sheet{{
      background:rgba(255,255,255,{alpha}) !important;
      -webkit-backdrop-filter:blur({blur}px) saturate(140%);
      backdrop-filter:blur({blur}px) saturate(140%);
      border:1px solid rgba(255,255,255,.50) !important;
    }}
    html[data-theme="dark"] .content-sheet{{
      background:rgba(19,19,23,{alpha}) !important;
    }}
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

SIDEBAR = lambda alpha: f"""
.side-panel{{
  background:rgba(255,255,255,{alpha}) !important;
  -webkit-backdrop-filter:blur(24px) saturate(140%);
  backdrop-filter:blur(24px) saturate(140%);
}}
html[data-theme="dark"] .side-panel{{ background:rgba(22,22,27,{alpha}) !important; }}
"""

VARIANTS = {
    "V0": {"label": "V0 现状（内容纸 96% / 筛选栏 80%）", "css": "", "desc": "内容纸近不透明，和筛选栏是两种材质。"},
    "P1": {"label": "P1 完全一致 80%（内容纸 = 筛选栏）", "css": BRAND_BG + sheet_css(.80), "desc": "同材质同透明度，最「一体」；文字区略显透。"},
    "P2": {"label": "P2 同材质、内容略密 86%（推荐）", "css": BRAND_BG + sheet_css(.86), "desc": "同一个 blur 24、筛选栏 80%、内容纸 86%——材质一致，内容略厚一点保可读。"},
    "P3": {"label": "P3 双向统一 84%（筛选栏也 84）", "css": BRAND_BG + sheet_css(.84) + SIDEBAR(.84), "desc": "把筛选栏也提到 84%，两边完全同值。"},
    "P4": {"label": "P4 参照：内容 88% + blur20（上一轮 B）", "css": BRAND_BG + sheet_css(.88, 20), "desc": "上一轮的推荐值，作对照。"},
}
WALL = {"P1", "P2"}
DARK = {"V0", "P2"}


def css_for(key: str, theme: str, bg: str = "brand") -> str:
    css = VARIANTS[key]["css"]
    if not css:
        return ""
    if bg == "wall":
        css = css.replace(BRAND_BG, WALL_BG)
    if theme == "dark":
        css = css.replace(BRAND_BG, DARK_BG)
    return css


PROBE = r"""
async () => {
  const el = document.querySelector('.page[data-page="lib"] .content-body');
  if (!el) return null;
  el.scrollTop = 0;
  const frames=[]; let last=performance.now(); const t0=last;
  await new Promise(r => { const step=t => { frames.push(t-last); last=t; el.scrollTop+=9;
    if (t-t0<1400) requestAnimationFrame(step); else r(); }; requestAnimationFrame(step); });
  frames.shift(); const s=[...frames].sort((a,b)=>a-b);
  return {frames: frames.length, avg: frames.reduce((a,b)=>a+b,0)/Math.max(1,frames.length),
          p95: s[Math.floor(s.length*.95)]||0, max: Math.max(...frames)};
}
"""


def shot(browser, key, theme, bg, page="lib", scroll=90):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    ctx.add_init_script(INIT % theme)
    pg = ctx.new_page()
    pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1400)
    c = css_for(key, theme, bg)
    if c:
        pg.add_style_tag(content=c); pg.wait_for_timeout(300)
    if page != "lib":
        pg.locator(".rail [aria-label='" + ("任务后台" if page == "task" else "框架库") + "']").click()
        pg.wait_for_timeout(900)
    else:
        pg.locator('.page[data-page="lib"] .content-body').evaluate(f"el => el.scrollTop = {scroll}")
        pg.wait_for_timeout(220)
    suffix = f"{key}-{'dark' if theme == 'dark' else bg}-{page}"
    fp = SHOTS / f"{suffix}.png"
    pg.screenshot(path=str(fp))
    ctx.close()
    return fp


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    perf = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            for key in VARIANTS:
                shot(browser, key, "light", "brand")
            for key in WALL:
                shot(browser, key, "light", "wall")
            shot(browser, "P2", "light", "brand", page="task")
            for key in DARK:
                shot(browser, key, "dark", "brand")
            for key in VARIANTS:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
                ctx.add_init_script(INIT % "light")
                pg = ctx.new_page()
                pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1300)
                c = css_for(key, "light")
                if c:
                    pg.add_style_tag(content=c); pg.wait_for_timeout(250)
                d = pg.evaluate(PROBE)
                if d:
                    d.update(key=key, label=VARIANTS[key]["label"])
                    perf.append(d)
                    print(key, {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()})
                ctx.close()
        finally:
            browser.close()
    (OUT / "data-consistent.json").write_text(json.dumps(perf, ensure_ascii=False, indent=2), encoding="utf-8")
    print("shots", len(list(SHOTS.glob('*.png'))))


if __name__ == "__main__":
    main()
