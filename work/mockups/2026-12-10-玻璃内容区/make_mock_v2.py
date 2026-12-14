"""玻璃内容区 + 悬浮卡片 · 论证样张（v2：加入「内置底」对照，只做样式覆盖，不动生产代码）。

关键结论先行：只把内容纸调透明、卡片加阴影，在没有「底」的普通客户端里几乎看不出玻璃；
必须同时决定「底」怎么来（内置浅底 / 演示壁纸 / 保持无底），所以样张按这个维度拆开。

变体：
V0 现状
A  只悬浮卡（纸仍 96%，卡片常驻阴影 + hover 抬升）
B  内置「品牌浅底」+ 内容纸玻璃 88% + 悬浮卡      ← 稳妥推荐
C  内置「演示壁纸」+ 内容纸玻璃 78% + 悬浮卡      ← 最接近 v4.1 视频观感
D  只玻璃内容纸（不内置底，普通窗口）             ← 对照：几乎看不出
E  深色版：内置暗底 + 内容纸玻璃 + 悬浮卡（浅色页给 1 张深色对照）
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "work" / "mockups" / "2026-12-10-玻璃内容区"
SHOTS = OUT / "shots"
BASE = os.environ.get("WAMX_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
INIT = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
        " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")

LIGHT_BG_BRAND = """
html,body{
  background:
    radial-gradient(900px 640px at 12% 6%, rgba(212,232,222,.85), transparent 62%),
    radial-gradient(820px 560px at 92% 10%, rgba(246,229,210,.85), transparent 58%),
    linear-gradient(135deg,#f7f7f9 0%,#eff0f2 100%) !important;
  background-attachment:fixed !important;
}
.app-shell{ background:transparent !important; }
"""
LIGHT_BG_WALL = """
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


def sheet(alpha: float, blur: int) -> str:
    return f"""
    .content-sheet{{
      background:rgba(255,255,255,{alpha}) !important;
      -webkit-backdrop-filter:blur({blur}px) saturate(140%);
      backdrop-filter:blur({blur}px) saturate(140%);
      border:1px solid rgba(255,255,255,.55) !important;
    }}
    html[data-theme="dark"] .content-sheet{{
      background:rgba(19,19,23,{min(0.95, alpha + 0.06)}) !important;
      border-color:rgba(255,255,255,.12) !important;
    }}
    """


def cards(bg: str, shadow: str, hover: str) -> str:
    return f"""
    .page .card{{
      background:{bg} !important;
      border-color:rgba(255,255,255,.60) !important;
      box-shadow:{shadow} !important;
      transition:transform 160ms ease, box-shadow 160ms ease;
    }}
    .page .card:hover{{ box-shadow:{hover} !important; transform:translateY(-2px); }}
    html[data-theme="dark"] .page .card{{
      background:rgba(28,28,34,.92) !important;
      border-color:rgba(255,255,255,.10) !important;
      box-shadow:0 10px 28px rgba(0,0,0,.45) !important;
    }}
    """


VARIANTS: dict[str, dict] = {
    "V0": {"label": "V0 现状（对照）", "css": "", "desc": "内容纸 96% 不透明，卡片平层描边，无阴影。"},
    "A": {"label": "A 只悬浮卡（内容纸不动）", "css": cards("rgba(255,255,255,.97)", "0 8px 24px rgba(0,0,0,.10)", "0 16px 38px rgba(0,0,0,.16)"),
          "desc": "隔离变量：只让卡片「浮起来」，内容纸仍近不透明。"},
    "B": {"label": "B 内置品牌浅底 + 内容纸玻璃 88% + 悬浮卡（稳妥推荐）",
          "css": LIGHT_BG_BRAND + sheet(0.88, 20) + cards("rgba(255,255,255,.94)", "0 6px 20px rgba(0,0,0,.09)", "0 14px 34px rgba(0,0,0,.15)"),
          "desc": "底是一层极淡的灰绿/暖灰渐变（接近无彩），内容纸 88% 白 + 20px 模糊；卡片 94% 白 + 柔影。"},
    "C": {"label": "C 内置演示壁纸 + 内容纸玻璃 78% + 悬浮卡",
          "css": LIGHT_BG_WALL + sheet(0.78, 28) + cards("rgba(255,255,255,.93)", "0 10px 28px rgba(0,0,0,.12)", "0 18px 42px rgba(0,0,0,.18)"),
          "desc": "底是 v4.1 预览那套青/橙/紫渐变壁纸（磨砂玻璃最明显），内容纸 78% + 28px 模糊。"},
    "D": {"label": "D 只玻璃内容纸（不内置底）", "css": sheet(0.86, 20),
          "desc": "对照：普通窗口/正式客户端没有壁纸，只调透明几乎看不出玻璃；说明「底」是前提。"},
}


def css_for(key: str, theme: str) -> str:
    css = VARIANTS[key]["css"]
    if not css:
        return ""
    if theme == "dark":
        if key in ("B", "C"):
            css = DARK_BG + css
        elif key == "D":
            css = sheet(0.80, 24)
    return css


PROBE_JS = r"""
async () => {
  const el = document.querySelector('.page[data-page="lib"] .content-body');
  if (!el) return null;
  el.scrollTop = 0;
  const frames = [];
  let last = performance.now(); const t0 = last;
  await new Promise(resolve => {
    function step(t) {
      frames.push(t - last); last = t;
      el.scrollTop += 9;
      if (t - t0 < 1400) requestAnimationFrame(step); else resolve();
    }
    requestAnimationFrame(step);
  });
  frames.shift();
  const sorted = [...frames].sort((a, b) => a - b);
  const avg = frames.reduce((a, b) => a + b, 0) / Math.max(1, frames.length);
  return {frames: frames.length, avg, p95: sorted[Math.floor(sorted.length * .95)] || 0,
          max: Math.max(...frames), bf: [...document.querySelectorAll('*')].filter(e => {
            const s = getComputedStyle(e); return s.backdropFilter && s.backdropFilter !== 'none';
          }).length};
}
"""


def capture(browser, shots: list, perf: list) -> None:
    # 主样张：普通客户端模式（无 ?window=1）——这才是用户日常看到的
    for key in VARIANTS:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        ctx.add_init_script(INIT % "light")
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1500)
        if css_for(key, "light"):
            pg.add_style_tag(content=css_for(key, "light")); pg.wait_for_timeout(350)
        pg.locator('.page[data-page="lib"] .content-body').evaluate("el => el.scrollTop = 90")
        pg.wait_for_timeout(250)
        fp = SHOTS / f"{key}-light-normal.png"
        pg.screenshot(path=str(fp)); shots.append(("light-normal", key, fp))
        ctx.close()
    # 桌面窗预览（只给 B / C 一张，说明「有真壁纸时」上限）
    for key in ("B", "C"):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        ctx.add_init_script(INIT % "light")
        pg = ctx.new_page()
        pg.goto(BASE + "/?window=1", wait_until="networkidle"); pg.wait_for_timeout(1400)
        if css_for(key, "light"):
            pg.add_style_tag(content=css_for(key, "light")); pg.wait_for_timeout(300)
        pg.locator('.page[data-page="lib"] .content-body').evaluate("el => el.scrollTop = 90")
        pg.wait_for_timeout(220)
        fp = SHOTS / f"{key}-light-window.png"
        pg.screenshot(path=str(fp)); shots.append(("light-window", key, fp))
        ctx.close()
    # 深色：V0 / B
    for key in ("V0", "B"):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        ctx.add_init_script(INIT % "dark")
        pg = ctx.new_page()
        pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1400)
        if css_for(key, "dark"):
            pg.add_style_tag(content=css_for(key, "dark")); pg.wait_for_timeout(300)
        fp = SHOTS / f"{key}-dark-normal.png"
        pg.screenshot(path=str(fp)); shots.append(("dark-normal", key, fp))
        ctx.close()
    # 性能：普通模式，每个变体程序化滚动
    for key in VARIANTS:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        ctx.add_init_script(INIT % "light")
        pg = ctx.new_page()
        pg.goto(BASE + "/", wait_until="networkidle"); pg.wait_for_timeout(1300)
        if css_for(key, "light"):
            pg.add_style_tag(content=css_for(key, "light")); pg.wait_for_timeout(250)
        d = pg.evaluate(PROBE_JS)
        if d:
            d.update(key=key, label=VARIANTS[key]["label"])
            perf.append(d)
            print(key, "perf", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()})
        ctx.close()


def build_gallery(shots, perf) -> None:
    def find(mode, key):
        for m, k, p in shots:
            if m == mode and k == key:
                return p
        return None
    rel = lambda p: html.escape(str(Path(p).relative_to(OUT)))

    cards_html = ""
    for key, info in VARIANTS.items():
        img = find("light-normal", key)
        cards_html += f"""
        <section class="v">
          <h2>{html.escape(info['label'])}</h2>
          <p class="note">{html.escape(info['desc'])}</p>
          <img src="{rel(img)}" alt="{html.escape(info['label'])}">
        </section>"""

    window_html = ""
    for key in ("B", "C"):
        img = find("light-window", key)
        if img:
            window_html += f'<figure><img src="{rel(img)}"><figcaption>{html.escape(VARIANTS[key]["label"])} · 桌面窗预览（真壁纸）</figcaption></figure>'

    dark_html = ""
    for key in ("V0", "B"):
        img = find("dark-normal", key)
        if img:
            dark_html += f'<figure><img src="{rel(img)}"><figcaption>{html.escape(VARIANTS[key]["label"])} · 深色</figcaption></figure>'

    perf_rows = "".join(
        f"<tr><td>{html.escape(p['label'])}</td><td>{p['frames']}</td><td>{p['avg']:.1f} ms</td>"
        f"<td>{p['p95']:.1f} ms</td><td>{p['max']:.1f} ms</td><td>{p['bf']}</td></tr>"
        for p in perf)

    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>WAMX · 玻璃内容区 + 悬浮卡 样张 v2</title>
<style>
 body{{margin:0;padding:32px 40px 64px;background:#eef0f2;color:#1d1d1f;
      font:14px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",Arial,sans-serif}}
 h1{{font-size:24px;margin:0 0 6px}} h2{{font-size:17px;margin:30px 0 6px}}
 p.note{{color:#6e6e73;margin:0 0 10px}}
 img{{width:100%;max-width:1440px;display:block;border-radius:14px;box-shadow:0 12px 34px rgba(0,0,0,.12);border:1px solid rgba(0,0,0,.05)}}
 .row{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px}}
 figure{{margin:0}} figcaption{{color:#6e6e73;font-size:12px;margin-top:6px}}
 table{{border-collapse:collapse;background:#fff;border-radius:10px;overflow:hidden}}
 th,td{{padding:8px 14px;border-bottom:1px solid rgba(0,0,0,.08);text-align:left;font-size:13px}}
 th{{background:rgba(0,0,0,.04);font-weight:600}}
</style></head><body>
<h1>玻璃内容区 + 悬浮卡片 · 样张 v2</h1>
<p class="note">2026-12-10 · 只做样式覆盖（生产代码未改）· 1440×900 · 普通浏览器窗口为主（= 正式客户端默认观感）。
玻璃有没有效果，取决于「内容纸后面有没有东西可透」——所以样张按「底」拆分；详见同目录 README.md。</p>

<h2>主样张（普通客户端模式，浅色）</h2>
{cards_html}

<h2>桌面窗预览（有真壁纸时，玻璃上限）</h2>
<div class="row">{window_html}</div>

<h2>深色主题对照</h2>
<div class="row">{dark_html}</div>

<h2>滚动性能采样（本机 Chromium headless，仅相对参考）</h2>
<p class="note">程序化滚动素材库 1.4s，统计 rAF 帧间隔；bf = 带 backdrop-filter 的元素数。
headless 无 GPU，数值只做横向比较；Windows 集显真机需另测。</p>
<table><tr><th>变体</th><th>采样帧数</th><th>平均帧间隔</th><th>P95</th><th>最大</th><th>bf 元素</th></tr>
{perf_rows}</table>

<h2>讨论与建议</h2>
<p class="note">见 README.md：前提、风险、DESIGN 规则冲突、推荐方案与需要拍板的问题。</p>
</body></html>"""
    (OUT / "index.html").write_text(page, encoding="utf-8")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True); SHOTS.mkdir(parents=True, exist_ok=True)
    shots: list = []; perf: list = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            capture(browser, shots, perf)
        finally:
            browser.close()
    build_gallery(shots, perf)
    (OUT / "data.json").write_text(json.dumps(
        {"perf": perf, "shots": [[m, k, str(Path(p).relative_to(ROOT))] for m, k, p in shots]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print("gallery", OUT / "index.html")


if __name__ == "__main__":
    main()
