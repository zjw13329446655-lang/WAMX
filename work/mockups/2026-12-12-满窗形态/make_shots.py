"""满窗形态 v2（窗口 = 红框内的圆角卡片本身，不要外圈底）· 样张脚本（只读 + 注入，不改生产代码）。

产品澄清：不要「应用外面那层底」，只保留截图红框圈选的卡片部分。
→ 窗口尺寸缩到卡片大小（1366×800），卡片铺满窗口、**保留圆角**（四角透桌面），
  外面那圈 12/26px 留缝（透 Mica 的底）直接不存在；窗口按钮移进卡片内部顶部标题带，
  导航/筛选/内容整体下移 32px。

变体：
  V0  现状（1390×838：留缝 + 圆角卡片 + 拖拽条按钮）——对照
  N1  窗口=卡片（圆角保留）+ 32px 玻璃标题带 + macOS 红黄绿（左上）【推荐】
  N2  同上 + 单色玻璃三枚（右上，Windows 习惯）
  N3  同上 + 实底标题带（--bg-0）+ 玻璃三枚（右上）
  N4  无标题带，玻璃三枚悬浮左上
深色：N1 / N3。

用法：.venv/bin/python work/mockups/2026-12-12-满窗形态/make_shots.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MOCK = ROOT / "work" / "mockups" / "2026-12-12-满窗形态"
SHOTS = MOCK / "shots"
sys.path.insert(0, str(ROOT / "work" / "mockups" / "2026-12-11-最后6项"))
from _common import start_server  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

WALL_LIGHT = """
radial-gradient(760px 560px at 10% 6%, #7fd3c0 0%, rgba(127,211,192,0) 62%),
radial-gradient(700px 520px at 92% 12%, #ffd08a 0%, rgba(255,208,138,0) 58%),
radial-gradient(860px 620px at 82% 92%, #b39ddb 0%, rgba(179,157,219,0) 62%),
linear-gradient(135deg, #8fb7b0 0%, #e9e3d6 46%, #b9b3cc 100%)
"""
WALL_DARK = """
radial-gradient(1100px 700px at 20% 10%, #1b2c20 0%, rgba(27,44,32,0) 62%),
radial-gradient(900px 600px at 85% 90%, #1e2130 0%, rgba(30,33,48,0) 58%),
linear-gradient(135deg, #0b100e 0%, #10141a 60%, #0a0d10 100%)
"""


def wall_css(theme: str) -> str:
    wall = WALL_LIGHT if theme == "light" else WALL_DARK
    return f"""html, body {{ background: {wall} !important; background-attachment: fixed !important; }}"""


CARD_CSS = """
/* 窗口 = 卡片：去掉 12/26 留缝，但保留圆角与描边（四角透桌面，外面没有那层底） */
html[data-frame="frameless"] .frame-chrome { display: none !important; }
html[data-frame="frameless"] #app {
  top: 0 !important; right: 0 !important; bottom: 0 !important; left: 0 !important;
  border-radius: var(--r-6) !important;
  border: 1px solid var(--frame-line) !important;
  box-shadow: none !important;
}
html[data-frame="frameless"] .glass-wash {
  top: 0 !important; right: 0 !important; bottom: 0 !important; left: 0 !important;
  border-radius: var(--r-6) !important;
}
html[data-frame="frameless"] .app-shell {
  background: transparent !important;
  padding: var(--shell-pad) !important;
  padding-top: calc(var(--shell-pad) + 32px) !important;
}
html[data-frame="frameless"] .app-shell > .side-panel {
  top: calc(var(--shell-pad) + 32px) !important;
  bottom: var(--shell-pad) !important;
}
/* 应用内标题带（卡片内部顶部 32px；卡片 overflow:hidden 自动裁圆角） */
.demo-tb {
  position: absolute; top: 0; left: 0; right: 0; height: 32px; z-index: 96;
  display: flex; align-items: center; gap: 10px; padding: 0 14px;
  border-bottom: 1px solid var(--line-1);
}
.demo-tb.glass {
  background: rgba(255,255,255,.55);
  -webkit-backdrop-filter: blur(24px) saturate(150%); backdrop-filter: blur(24px) saturate(150%);
}
html[data-theme="dark"] .demo-tb.glass { background: rgba(26,26,31,.55); }
.demo-tb.solid { background: var(--bg-0); }
.demo-dots { display: flex; gap: 8px; align-items: center; }
.demo-dots i { width: 12px; height: 12px; border-radius: 50%; display: block; }
.demo-dots .d-close { background: #ff5f57; }
.demo-dots .d-min { background: #febc2e; }
.demo-dots .d-max { background: #28c840; }
.demo-tb-title { font-size: var(--fs-12); color: var(--text-2); letter-spacing: .02em; }
.demo-tb-drag { flex: 1; height: 100%; }
.demo-btns { display: flex; gap: 2px; margin-left: auto; }
.demo-btns b, .demo-float-btns b {
  width: 30px; height: 20px; display: grid; place-items: center; cursor: default;
  border: 1px solid var(--line-2); border-radius: 8px; color: var(--text-1);
  background: var(--glass-chip-bg);
}
.demo-btns b svg, .demo-float-btns b svg { width: 10px; height: 10px; }
.demo-float-btns { position: absolute; top: 6px; left: 14px; z-index: 96; display: flex; gap: 2px; }
"""

BTN_SVG = {
    "min": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M5 12h14"/></svg>',
    "max": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>',
    "close": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
}


def apply_variant(pg, variant: str, theme: str) -> None:
    pg.add_style_tag(content=wall_css(theme))
    if variant != "V0":
        pg.add_style_tag(content=CARD_CSS)
    pg.wait_for_timeout(250)
    if variant == "V0":
        return
    if variant == "N1":
        dots = ('<span class="demo-dots"><i class="d-close"></i><i class="d-min"></i>'
                '<i class="d-max"></i></span>')
        tb = dots + '<span class="demo-tb-title">WAMX</span><span class="demo-tb-drag"></span>'
        pg.evaluate("""(inner) => {
          const app = document.querySelector('#app');
          const el = document.createElement('div');
          el.className = 'demo-tb glass'; el.setAttribute('aria-hidden', 'true');
          el.innerHTML = inner; app.prepend(el);
        }""", tb)
    elif variant in ("N2", "N3"):
        btns = "".join(f'<b aria-label="{k}" title="{k}">{v}</b>' for k, v in BTN_SVG.items())
        tb = ('<span class="demo-tb-title">WAMX</span><span class="demo-tb-drag"></span>'
              f'<span class="demo-btns">{btns}</span>')
        cls = "demo-tb solid" if variant == "N3" else "demo-tb glass"
        pg.evaluate("""(args) => {
          const app = document.querySelector('#app');
          const el = document.createElement('div');
          el.className = args.cls; el.setAttribute('aria-hidden', 'true');
          el.innerHTML = args.inner; app.prepend(el);
        }""", {"cls": cls, "inner": tb})
    elif variant == "N4":
        btns = "".join(f'<b aria-label="{k}" title="{k}">{v}</b>' for k, v in BTN_SVG.items())
        pg.evaluate("""(inner) => {
          const app = document.querySelector('#app');
          const el = document.createElement('div');
          el.className = 'demo-float-btns'; el.setAttribute('aria-hidden', 'true');
          el.innerHTML = inner; app.prepend(el);
        }""", btns)
    pg.wait_for_timeout(350)


VARIANTS = [
    ("V0", 1390, 838, ["light"]),
    ("N1", 1366, 800, ["light", "dark"]),
    ("N2", 1366, 800, ["light"]),
    ("N3", 1366, 800, ["light", "dark"]),
    ("N4", 1366, 800, ["light"]),
]


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    proc, base = start_server()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            try:
                for variant, w, h, themes in VARIANTS:
                    for theme in themes:
                        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2)
                        ctx.add_init_script(
                            "try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
                            " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
                            " localStorage.setItem('wamx-transparency','glass'); } catch (e) {}" % theme)
                        pg = ctx.new_page()
                        pg.goto(base + "/?frame=frameless", wait_until="networkidle")
                        pg.wait_for_timeout(1100)
                        for _ in range(60):
                            if pg.evaluate("() => { const s = document.querySelector('#splash');"
                                           " return !s || getComputedStyle(s).display === 'none'; }"):
                                break
                            pg.wait_for_timeout(100)
                        pg.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
                        pg.wait_for_timeout(200)
                        apply_variant(pg, variant, theme)
                        out = SHOTS / f"{variant}-1366-{theme}.png"
                        pg.screenshot(path=str(out), clip={"x": 0, "y": 0, "width": w, "height": h})
                        print("shot", out.name)
                        ctx.close()
            finally:
                b.close()
    finally:
        proc.kill()
        print("DONE")


if __name__ == "__main__":
    main()
