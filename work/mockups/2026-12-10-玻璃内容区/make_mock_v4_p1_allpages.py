"""P1 方案（内容纸 = 筛选栏同款 80% + blur24）在全部主界面的论证样张。

只做样式覆盖，不动生产代码。覆盖：素材库 / 框架库 / 音乐库 / 任务后台 + 抽屉；
另给「任务页内容 86%」对照、深色对照、滚动性能采样。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "work" / "mockups" / "2026-12-10-玻璃内容区"
SHOTS = OUT / "shots-p1-allpages"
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


def snap(browser, theme: str, css: str, page: str, scroll: int = 90) -> Path:
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    ctx.add_init_script(INIT % theme)
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1400)
    if css:
        pg.add_style_tag(content=css); pg.wait_for_timeout(300)
    label = {"lib": "素材库", "fw": "框架库", "music": "音乐库", "task": "任务后台"}[page]
    pg.locator(f".rail [aria-label='{label}']").click(); pg.wait_for_timeout(900)
    if page in ("lib", "fw", "task"):
        try:
            pg.locator(f'.page[data-page="{page}"] .content-body').evaluate(f"el => el.scrollTop = {scroll}")
        except Exception:
            pass
        pg.wait_for_timeout(220)
    name = f"{theme}-{page}-{('p1' if css == P1 else 'p1-86' if css == P1_86 else 'p1-dark' if css == P1_DARK else 'v0')}.png"
    fp = SHOTS / name
    pg.screenshot(path=str(fp))
    if errs:
        print("warn", name, errs[:2])
    ctx.close()
    return fp


PROBE = r"""
async () => {
  const el = document.querySelector('.page[data-page="lib"] .content-body')
          || document.querySelector('.page[data-page="task"] .content-body');
  if (!el) return null;
  el.scrollTop = 0;
  const f=[]; let last=performance.now(); const t0=last;
  await new Promise(r => { const step=t => { f.push(t-last); last=t; el.scrollTop+=9;
    if (t-t0<1400) requestAnimationFrame(step); else r(); }; requestAnimationFrame(step); });
  f.shift(); const s=[...f].sort((a,b)=>a-b);
  return {frames:f.length, avg:f.reduce((a,b)=>a+b,0)/Math.max(1,f.length),
          p95:s[Math.floor(s.length*.95)]||0, max:Math.max(...f)};
}
"""


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    perf = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            # 浅色：V0 与 P1 各四页
            for page, _ in PAGES:
                snap(browser, "light", "", page)
                snap(browser, "light", P1, page)
            # 任务页 86% 对照 / 抽屉 / 深色
            snap(browser, "light", P1_86, "task")
            snap(browser, "dark", P1_DARK, "lib")
            snap(browser, "dark", P1_DARK, "task")
            # 抽屉（P1）：打开任务页抽屉截图
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
            ctx.add_init_script(INIT % "light")
            pg = ctx.new_page()
            pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1400)
            pg.add_style_tag(content=P1); pg.wait_for_timeout(250)
            pg.locator(".rail [aria-label='任务后台']").click(); pg.wait_for_timeout(700)
            pg.locator(".task-next").click(); pg.wait_for_timeout(800)
            pg.screenshot(path=str(SHOTS / "light-task-drawer-p1.png"))
            ctx.close()
            # 性能：素材库 / 任务页，V0 vs P1
            for page in ("lib", "task"):
                for key, css in (("V0", ""), ("P1", P1)):
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
                    ctx.add_init_script(INIT % "light")
                    pg = ctx.new_page()
                    pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1300)
                    if css:
                        pg.add_style_tag(content=css); pg.wait_for_timeout(250)
                    pg.locator(".rail [aria-label='" + ("素材库" if page == "lib" else "任务后台") + "']").click()
                    pg.wait_for_timeout(700)
                    d = pg.evaluate(PROBE)
                    if d:
                        d.update(page=page, variant=key); perf.append(d)
                        print(page, key, {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()})
                    ctx.close()
        finally:
            browser.close()
    (OUT / "data-p1-allpages.json").write_text(json.dumps(perf, ensure_ascii=False, indent=2), encoding="utf-8")
    print("shots", len(list(SHOTS.glob('*.png'))))


if __name__ == "__main__":
    main()
