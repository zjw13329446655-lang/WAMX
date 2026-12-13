#!/usr/bin/env python3
"""列出页面上可交互元素（按钮/链接/输入框/下拉），用于选择器侦察。

用法: .venv/bin/python scripts/inspect.py --url http://127.0.0.1:8765
"""
import argparse
import json
import time

from playwright.sync_api import sync_playwright


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    args = ap.parse_args()
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page(viewport={"width": 1366, "height": 768})
        page.goto(args.url, wait_until="load")
        page.wait_for_load_state("networkidle")
        time.sleep(0.8)
        items = page.evaluate(
            """() => {
            const out = [];
            document.querySelectorAll('button, a, input, select, [role=button]').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width < 2 || r.height < 2) return;
                out.push({
                    tag: el.tagName.toLowerCase(),
                    text: (el.innerText || el.getAttribute('placeholder') || '').trim().slice(0, 40),
                    cls: el.className ? String(el.className).slice(0, 60) : '',
                    x: Math.round(r.x), y: Math.round(r.y),
                });
            });
            return out;
        }"""
        )
        print(json.dumps(items, ensure_ascii=False, indent=1))
        b.close()


if __name__ == "__main__":
    main()
