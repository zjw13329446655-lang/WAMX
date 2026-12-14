#!/usr/bin/env python3
"""样张截图矩阵（1366/1024 × 浅/深）+ 04 分区/范围变体 + 06 样式滚动。
用法（在项目根执行）：
  .venv/bin/python work/mockups/2026-12-10-新功能/_tools/shot_matrix.py [--out work/ui-shots/mockups]
依赖：playwright（.venv 已装）。用 channel="chrome" 以支持视频解码，无视频的样张也可用内置 chromium。
"""
import argparse, json, time
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent.parent
PAGES = [
    ("00-index.html", {"full": True}),
    ("01-music-library.html", {}),
    ("02-task-step1.html", {}),
    ("03-pack-B.html", {}),
    ("04-pack-C.html", {}),
    ("05-bgm-apply.html", {"full": True}),
    ("06-subtitle.html", {}),
    ("07-states.html", {"full": True}),
]
SECTIONS = [("spec", None), ("visual", None), ("subtitle", None), ("package", None),
            ("audio", "batch"), ("audio", "single"), ("audio", "clip")]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="work/ui-shots/mockups")
    ap.add_argument("--chrome", action="store_true", default=True)
    a = ap.parse_args()
    OUT = Path(a.out).resolve(); OUT.mkdir(parents=True, exist_ok=True)
    report = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, channel="chrome")
        for f, opt in PAGES:
            for theme in ("light", "dark"):
                for w, h in ((1366, 768), (1024, 768)):
                    ctx = b.new_context(viewport={"width": w, "height": h})
                    pg = ctx.new_page(); errs = []
                    pg.on("console", lambda m: errs.append(f"{m.type}:{m.text}") if m.type == "error" else None)
                    pg.on("pageerror", lambda e: errs.append(f"pageerror:{e}"))
                    pg.add_init_script(f"try{{localStorage.setItem('wamx-theme','{theme}')}}catch(e){{}}")
                    pg.goto(f"file://{BASE}/{f}?bare=1", wait_until="load")
                    pg.wait_for_load_state("networkidle"); time.sleep(0.65)
                    name = f"{Path(f).stem}-{w}-{theme}.png"
                    pg.screenshot(path=str(OUT / name), full_page=bool(opt.get("full")))
                    report.append({"shot": name, "err": errs[:3],
                                   "ovf": pg.evaluate("document.documentElement.scrollWidth > innerWidth")})
                    ctx.close()
        for sec, scope in SECTIONS:
            ctx = b.new_context(viewport={"width": 1366, "height": 768}); pg = ctx.new_page()
            pg.add_init_script("try{localStorage.setItem('wamx-theme','light')}catch(e){}")
            q = f"sec={sec}" + (f"&scope={scope}" if scope else "")
            pg.goto(f"file://{BASE}/04-pack-C.html?bare=1&{q}", wait_until="load")
            pg.wait_for_load_state("networkidle"); time.sleep(0.6)
            name = f"04-pack-C-{sec}" + (f"-{scope}" if scope else "") + "-1366-light.png"
            pg.screenshot(path=str(OUT / name)); report.append({"shot": name}); ctx.close()
        ctx = b.new_context(viewport={"width": 1366, "height": 768}); pg = ctx.new_page()
        pg.add_init_script("try{localStorage.setItem('wamx-theme','light')}catch(e){}")
        pg.goto(f"file://{BASE}/06-subtitle.html?bare=1", wait_until="load")
        pg.wait_for_load_state("networkidle"); time.sleep(0.6)
        pg.evaluate("document.querySelector('.mk-form').scrollTop = 520"); time.sleep(0.4)
        pg.screenshot(path=str(OUT / "06-subtitle-style-1366-light.png"))
        report.append({"shot": "06-subtitle-style-1366-light.png"})
        ctx.close(); b.close()
    bad = [x for x in report if x.get("err") or x.get("ovf")]
    print(json.dumps({"shots": len(report), "problems": bad}, ensure_ascii=False, indent=0))

if __name__ == "__main__":
    main()
