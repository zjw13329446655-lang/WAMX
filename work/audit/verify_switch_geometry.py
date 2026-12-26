"""离线抽取产品开关和样式，测量开关到位后的四边间距。无需启动服务或读取素材库。

运行 python work/audit/verify_switch_geometry.py，保存标准输出可对比修改前后的逐项数据。
"""
from itertools import product
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


WEB = Path(__file__).resolve().parents[2] / "web"

# 仅解析模板，保留每个开关的实际标签和直接父层，避免执行应用脚本。
EXTRACT = """html => {
    const source = document.createElement('template');
    source.innerHTML = html;
    const links = [...source.content.querySelectorAll('link[rel=stylesheet]')];
    function collect(root) {
        for (const node of root.querySelectorAll('template, .switch')) {
            if (node.tagName === 'TEMPLATE') {
                collect(node.content);
                continue;
            }
            const parent = node.parentElement?.cloneNode(false) || document.createElement('div');
            parent.append(node.cloneNode(true));
            document.body.append(parent);
        }
    }
    collect(source.content);
    return links.map(link => link.getAttribute('href'));
}"""

# 与 uiTriggerSwitchStretch 使用相同的动效类。分别测量关键帧终点和移除动效类后的静态位置。
MEASURE = """async ({theme, motion, checked, disabled}) => {
    const switches = [...document.querySelectorAll('.switch')];
    const settled = async () => {
        await new Promise(requestAnimationFrame);
        const effects = switches.flatMap(el => el.getAnimations({subtree: true}));
        await Promise.all(effects.map(a => a.finished));
    };
    function read(phase) {
        return switches.map(el => {
            const track = el.querySelector('.track').getBoundingClientRect();
            const knob = el.querySelector('.knob').getBoundingClientRect();
            return {phase, name: el.querySelector('input').getAttribute('aria-label'),
                    track: [track.width, track.height], knob: [knob.width, knob.height],
                    top: knob.top-track.top, bottom: track.bottom-knob.bottom,
                    left: knob.left-track.left, right: track.right-knob.right};
        });
    }
    const animated = motion === 'normal' && !disabled;
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.motion = motion;
    for (const el of switches) {
        const input = el.querySelector('input[type=checkbox]');
        input.disabled = disabled;
        input.checked = checked;
        if (animated) el.classList.add(checked ? 'ui-sw-on' : 'ui-sw-off');
    }
    await settled();
    const result = animated ? read('animation-end') : [];
    if (animated) {
        for (const el of switches) el.classList.remove('ui-sw-on', 'ui-sw-off');
        await settled();
    }
    return result.concat(read('rest'));
}"""


def centered(row):
    width, height = row["track"]
    kw, kh = row["knob"]
    end = row["right"] if row["checked"] else row["left"]
    # CSS 像素。圆点应与轨道对应端的半圆同心，容许亚像素舍入。
    return (width > height >= kh > 0 and kw > 0 and abs(kw - kh) < 0.1
            and min(row["top"], row["bottom"], end) >= 0
            and abs(row["top"] - row["bottom"]) < 0.1
            and abs(end - (height - kw) / 2) < 0.1)


def main():
    total = failed = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True, reduced_motion="no-preference")
        page.set_content("<!doctype html><html lang='zh-CN'><body></body></html>")
        links = page.evaluate(EXTRACT, (WEB / "index.html").read_text(encoding="utf-8"))
        count = page.locator(".switch").count()
        assert count >= 16 and links, (count, links)
        for link in links:
            url = urlsplit(link)
            path = (WEB / url.path.lstrip("/")).resolve()
            assert not url.netloc and path.is_relative_to(WEB / "static"), link
            page.add_style_tag(path=path)
        print(f"Chromium {browser.version} switches={count} stylesheets={len(links)}")
        for theme, motion, checked, disabled in product(
                ("light", "dark"), ("normal", "reduce"), (False, True), (False, True)):
            state = dict(theme=theme, motion=motion, checked=checked, disabled=disabled)
            rows = page.evaluate(MEASURE, state)
            assert sum(r["phase"] == "rest" for r in rows) == count
            for row in rows:
                row.update(state)
                row["centered"] = centered(row)
                print(json.dumps(row, ensure_ascii=False))
                total += 1
                failed += not row["centered"]
        browser.close()
    print(f"measured={total} centered={total - failed} failed={failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
