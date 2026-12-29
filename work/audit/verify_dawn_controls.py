"""Dawn UI 05.20 / 01.34。用独立临时库、合成文件和 Chromium 实测拖放与计数器。"""
from __future__ import annotations

import argparse
import base64
import os
import re
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as tasks


def transfer(page, *files):
    """在浏览器内构造 File；拖入、移出和投递共用同一份 DataTransfer。"""
    payload = [(src.name, mime, base64.b64encode(src.read_bytes()).decode()) for src, mime in files]
    return page.evaluate_handle("""files => {
        const dt = new DataTransfer();
        for (const [name,type,body] of files) {
            const bytes = Uint8Array.from(atob(body), ch => ch.charCodeAt(0));
            dt.items.add(new File([bytes],name,{type}));
        }
        return dt;
    }""", payload)


def drag(target, data, *events):
    for name in events:
        target.dispatch_event(name, {"dataTransfer": data})


def drop_icon(target, active=False):
    icon = target.locator(".e8-dz.in" if active else ".e8-dz:not(.in)")
    expect(icon).to_be_visible()
    rect = icon.locator("rect")
    if active:
        expect(rect).to_have_css("stroke-dasharray", "none", timeout=3500)
        expect(icon.locator(".f")).to_have_css("opacity", "1")
    else:
        expect(rect).to_have_css("stroke-dasharray", re.compile(r"\d+px, \d+px"))
    rect.evaluate("e => Promise.all(e.getAnimations().map(a => a.finished))")
    # 渐变变量不能用于 SVG fill，否则实际渲染成不透明黑块。
    expect(rect).not_to_have_css("fill", "rgb(0, 0, 0)")
    symbol = icon.locator(".f > svg" if active else ".u > svg")
    expect(symbol).to_have_css("opacity", "1")
    expect(symbol).to_have_css("width", "30px" if active else "24px")


def library(page, root, shot):
    body = page.locator(".lib-sheet .content-body")
    zone = body.locator(".ui-dropzone")
    overlay = body.locator(".ui-ingest-overlay")
    panel = body.locator(".ui-ingest-panel")
    cards = body.locator(".media-collection .card")
    drop_icon(zone)
    shot("01-空素材库")
    with page.expect_file_chooser() as picker:
        zone.locator(".btn-primary").press("Enter")
    picker.value.set_files([])
    expect(panel).to_be_hidden()
    for index, name in enumerate(("竖屏.mp4", "横屏.mp4"), 1):
        data = transfer(page, (root / name, "video/mp4"))
        target = zone if index == 1 else body
        drag(target, data, "dragenter", "dragover")
        if index == 1:
            expect(zone).to_have_class(re.compile(r"\bis-hover\b"))
            expect(overlay).to_be_hidden()
            drop_icon(zone, active=True)
            shot("02-空库拖入")
        else:
            drop_icon(overlay, active=True)
            shot("03-非空库拖入")
            drag(body, data, "dragleave")
            expect(overlay).to_be_hidden()
            expect(cards).to_have_count(1)
            drag(body, data, "dragenter", "dragover")
        drag(target, data, "drop")
        expect(overlay).to_be_hidden()
        expect(panel.locator(".ui-ingest-item.is-ok")).to_contain_text(name, timeout=15000)
        panel.get_by_role("button", name="关闭", exact=True).click()
        expect(cards).to_have_count(index)
        expect(zone).to_be_hidden()
        data.dispose()
    print("PASS 05.20 空库键盘选择取消、拖入、非空库移出及重新投递，两条视频均已入临时库")


def music(page, root, shot):
    page.locator(".rail [aria-label=音乐库]").click()
    page.locator(".music-upload-btn").click()
    dialog = page.locator("[aria-labelledby=music-upload-title]")
    zone = dialog.locator(".music-drop-zone")
    drop_icon(zone)
    with page.expect_file_chooser() as picker:
        zone.press("Space")
    picker.value.set_files([])
    data = transfer(page, (root / "静音.wav", "audio/wav"), (root / "无效.txt", "text/plain"))
    drag(zone, data, "dragover")
    expect(zone).to_have_class(re.compile(r"\bover\b"))
    drop_icon(zone, active=True)
    shot("05-配乐拖入")
    drag(zone, data, "dragleave")
    expect(zone).not_to_have_class(re.compile(r"\bover\b"))
    drop_icon(zone)
    drag(zone, data, "dragover", "drop")
    expect(dialog.locator(".music-up-row.ready")).to_contain_text("静音.wav")
    expect(dialog.locator(".music-up-row.err")).to_contain_text("无效.txt")
    dialog.get_by_role("button", name="开始导入").click()
    expect(dialog.locator(".music-up-row.ok")).to_contain_text("静音.wav", timeout=15000)
    expect(dialog.locator(".music-up-row.err")).to_have_count(1)
    dialog.get_by_role("button", name="关闭", exact=True).click()
    expect(dialog).to_be_hidden()
    data.dispose()
    print("PASS 05.20 配乐键盘选取、移出、混合投递，WAV 导入成功、错误项保留")


def edit(field, value, key="Enter"):
    field.click()
    field.fill(str(value))
    field.press(key)


def wheel(page, field, delta):
    # 两次独立滚动，避开触控板连续事件的限速区间。
    field.hover()
    page.wait_for_timeout(200)
    page.mouse.wheel(0, delta)


def digits(control, value):
    """按屏幕位置读取滚轮中心的数字，避免只验证透明输入框的值。"""
    expect(control.locator("input")).to_have_css("opacity", "0")
    expect(control.locator(".od-num")).to_have_css("opacity", "1")
    rendered = control.evaluate("""async e => {
        const reel = e.querySelector('.od-num');
        await Promise.all(reel.getAnimations({subtree:true}).map(anim => anim.finished));
        const center = node => {
            const r = node.getBoundingClientRect();
            return r.y + r.height / 2;
        };
        return Array.from(reel.querySelectorAll('.od-col'), col =>
            [...col.firstElementChild.children].find(n => Math.abs(center(n) - center(col)) < 1)?.textContent
        ).join('');
    }""")
    assert rendered == str(value), (rendered, value)


def counter(page, control, low, high, step, value):
    field = control.locator("input")
    buttons = control.get_by_role("button")
    expect(control).to_be_in_viewport()
    expect(control.locator(".od-col").first).to_be_visible()
    expect(buttons).to_have_count(2)
    minus, plus = buttons.first, buttons.last
    edit(field, low)
    expect(field).to_have_value(str(low))
    expect(minus).to_be_disabled()
    plus.click()
    expect(field).to_have_value(str(low + step))
    digits(control, low + step)
    minus.click()
    expect(field).to_have_value(str(low))
    edit(field, high, "Tab")
    expect(field).to_have_value(str(high))
    expect(plus).to_be_disabled()
    digits(control, high)
    edit(field, value)
    expect(field).to_have_value(str(value))
    field.click()
    expect(field).to_have_css("opacity", "1")
    expect(control.locator(".od-num")).to_be_hidden()
    edit(field, high, "Escape")
    expect(field).to_have_value(str(value))
    wheel(page, field, -100)
    expect(field).to_have_value(str(value + step))
    digits(control, value + step)
    wheel(page, field, 100)
    expect(field).to_have_value(str(value))
    rect = field.bounding_box()
    x, y = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        page.mouse.move(x + 38, y, steps=6)
        expect(field).not_to_have_value(str(value))
        page.keyboard.press("Escape")
    finally:
        page.mouse.up()
    expect(field).to_have_value(str(value))
    return field


def grid(page, shot):
    footer = page.locator(".lib-footer")
    ratio = footer.get_by_label("缩略图比例")
    expect(ratio).to_have_value("9/16")
    control = footer.locator(".od")
    field = counter(page, control, 108, 244, 4, 196)
    for value in ("16/9", "1/1"):
        wheel(page, ratio, 100)
        expect(ratio).to_have_value(value)
        expect(field).to_have_value("196")
    ratio.select_option("9/16")
    for raw, size in ((60, 108), (999, 244), (169, 168)):
        edit(field, raw)
        expect(field).to_have_value(str(size))
    page.wait_for_function("JSON.parse(localStorage.getItem('wamx-library-view'))?.size === 168")
    page.reload()
    page.locator("#splash").wait_for(state="hidden")
    expect(ratio).to_have_value("9/16")
    expect(field).to_have_value("168")
    expect(page.locator(".lib-sheet")).to_have_css("--tile-min", "168px")
    shot("04-竖屏网格")
    print("PASS 01.34 竖屏网格 108–244、步长 4、滚轮、手输、撤回、上下限、重载与实际尺寸")


def framework(page, shot):
    page.locator(".rail [aria-label=任务后台]").click()
    create = page.locator("[data-page=task] .content-head button", has_text="创建任务")
    if create.is_visible():
        create.click()
    row = page.locator(".framework-panel .fw-row", has_text="验收框架")
    checked = row.get_by_role("checkbox")
    field = counter(page, row.locator(".od"), 0, 100, 1, 9)
    expect(checked).to_be_checked()
    edit(field, 0)
    expect(checked).not_to_be_checked()
    # 原行为保留超限输入并阻断创建，不悄悄把 101 条变为 100 条。
    edit(field, 101)
    expect(field).to_have_value("101")
    expect(page.locator(".check-card", has_text="单任务最多生成 100 条")).to_be_visible()
    edit(field, 100)
    expect(page.locator(".check-plan b")).to_have_text("100")
    digits(row.locator(".od"), 100)
    shot("06-框架条数")
    print("PASS 01.34 框架 0–100、步长 1、滚轮、键入、撤回、勾选联动与 101 条阻断")


def exercise(page, base, root, shots):
    def shot(name):
        if shots:
            page.screenshot(path=shots / f"{name}.png", animations="disabled")

    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    page.set_default_timeout(10000)
    page.add_init_script("localStorage.setItem('wamx-nav','rail'); localStorage.setItem('wamx-side','open')")
    tasks.open_fixture_page(page, base)
    page.locator("#splash").wait_for(state="hidden")
    theme = page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'")
    expect(page.locator("html")).to_have_attribute("data-theme", theme)
    library(page, root, shot)
    grid(page, shot)
    music(page, root, shot)
    framework(page, shot)
    assert not errors, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--compact-dark", action="store_true", help="1024×700、深色、减少动效")
    args = parser.parse_args()
    shots = args.shots
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="wamx-dawn-") as tmp:
        root = tasks.CACHE = Path(tmp).resolve()
        lib = root / "library"
        lib.mkdir()
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), WAMX_DATA_ROOT=str(root / "data"),
                          QCMIX_LIBRARY_DIR=str(lib), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="", PYTHONDONTWRITEBYTECODE="1")
        tasks.make_video(root / "竖屏.mp4", 72, 128)
        tasks.make_video(root / "横屏.mp4", 128, 72)
        with wave.open(str(root / "静音.wav"), "wb") as wav:
            wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(2 * 44100))
        (root / "无效.txt").write_text("invalid", encoding="utf-8")
        port = tasks.free_port()
        with tasks.clip_server(lib, port), sync_playwright() as pw, pw.chromium.launch() as browser:
            status, body = tasks.req(port, "POST", "/api/frameworks", {"name": "验收框架"})
            assert status == 200 and body["data"]["id"], body
            width, height = (1024, 700) if args.compact_dark else (1366, 800)
            page = browser.new_page(viewport={"width": width, "height": height}, service_workers="block",
                                    color_scheme="dark" if args.compact_dark else "light",
                                    reduced_motion="reduce" if args.compact_dark else "no-preference")
            exercise(page, f"http://127.0.0.1:{port}", root, shots)


if __name__ == "__main__":
    main()
