#!/usr/bin/env python3
"""截图本地 Web 应用页面；可选点击元素后截图；输出 screenshot 路径、标题、console 错误与正文摘要。

用法:
  .venv/bin/python scripts/shot.py --url http://127.0.0.1:8765 --out work/ui-shots
  .venv/bin/python scripts/shot.py --url http://127.0.0.1:8765 --click "text=爆款框架" --name fw --console
"""
import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", default="work/ui-shots")
    ap.add_argument("--name", default="page")
    ap.add_argument("--width", type=int, default=1366)
    ap.add_argument("--height", type=int, default=768)
    ap.add_argument("--wait", type=int, default=800, help="networkidle 后额外等待毫秒")
    ap.add_argument("--click", default="", help="进入页面后点击的元素（如 text=爆款框架）")
    ap.add_argument("--clicks", default="", help="依次点击，逗号分隔")
    ap.add_argument("--full-page", action="store_true")
    ap.add_argument("--console", action="store_true", help="收集 console 日志与页面错误")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    logs: list[str] = []
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": args.width, "height": args.height})
        if args.console:
            page.on("console", lambda m: logs.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.url, wait_until="load")
        page.wait_for_load_state("networkidle")
        time.sleep(args.wait / 1000)
        for sel in [s.strip() for s in (args.clicks or args.click).split(",") if s.strip()]:
            page.click(sel, timeout=8000)
            page.wait_for_timeout(600)
        path = out / f"{args.name}.png"
        page.screenshot(path=str(path), full_page=args.full_page)
        title = page.title()
        try:
            text = page.locator("body").inner_text()[:800]
        except Exception:
            text = ""
        print(json.dumps(
            {
                "screenshot": str(path),
                "title": title,
                "console": logs[-20:],
                "errors": errors[-10:],
                "text_head": text,
            },
            ensure_ascii=False,
            indent=2,
        ))
        browser.close()


if __name__ == "__main__":
    main()
