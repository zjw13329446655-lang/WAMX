"""G2 07–10。真实库分页、异常封面恢复、视图与导入选项、卡片和快速查看就地编辑。"""
import hashlib
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from fixtures.seed_library import seed_minimal_library


def seed(lib):
    seed_minimal_library(lib)
    with closing(sqlite3.connect(lib / "library.db")) as db, db:
        db.execute("UPDATE media SET name='海边-'||id")
        for n in range(3, 126):
            db.execute("""INSERT INTO media(name,abs_path,kind,thumb,status,width,height,ratio,duration)
                SELECT ?, ?,kind,thumb,'missing',width,height,ratio,? FROM media WHERE id=1""",
                       (f"海边-{n:03}", str(lib / f"missing-{n}.mp4"), n))
        db.execute("UPDATE media SET name='海边-001' WHERE id=1")
        db.execute("UPDATE media SET name='海边-002' WHERE id=2")


def shot(p, name):
    if folder := os.environ.get("WAMX_CONTROLS_SHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        p.screenshot(path=Path(folder) / f'{p.viewport_size["width"]}-{name}.png')


def geometry(rows):
    return rows.evaluate_all("""rows=>rows.slice(0,8).map(e=>{
      const rect=e.getBoundingClientRect(), body=e.closest('.content-body').getBoundingClientRect();
      return [rect.x-body.x, rect.y-body.y, rect.width, rect.height].map(Math.round)
    })""")


def wait_for_intercept(p, routes, name):
    # The skeleton can paint before Playwright delivers the route callback.
    # Keep dispatching page events until the request is actually held.
    deadline = time.monotonic() + 5
    while not routes and time.monotonic() < deadline:
        p.wait_for_timeout(20)
    assert routes, f"未截获{name}请求"


def skeleton(p, change, mode):
    held = []
    media = re.compile(r"/api/media\?")
    # 先监听，再触发导航或搜索。首页就绪与等待业务请求各自有界，二者可以交叠。
    started = time.monotonic()
    events = []
    requested = []

    def trace(label, value):
        events.append((round(time.monotonic() - started, 3), label, value))

    def hold(route):
        held.append(route)
        trace("held", route.request.method)

    def observe(request):
        if media.search(request.url):
            requested.append(request)
        trace("request", request.url.split("?", 1)[0].rsplit("/", 1)[-1])

    def failed(request):
        trace("failed", request.failure)

    p.on("request", observe)
    p.on("requestfailed", failed)
    p.route(media, hold, times=1)
    try:
        change()
        trace("changed", mode)
        deadline = time.monotonic() + 30
        while not held and time.monotonic() < deadline:
            p.wait_for_timeout(25)
        assert len(held) == 1, "未捕获唯一素材请求"
        request = held[0].request
        assert requested and requested[0] == request and request.method == "GET" and request.frame == p.main_frame
        loader = p.locator(".loading-grid .sk-card" if mode == "grid" else ".ui-sk-row")
        expect(loader.first).to_be_visible()
        before = geometry(loader)
        shot(p, mode)
    except Exception:
        print("素材请求失败", mode, events[-40:], flush=True)
        raise
    finally:
        p.remove_listener("request", observe)
        p.remove_listener("requestfailed", failed)
        if held:
            held[0].continue_()
        p.unroute(media, hold)
    print("素材请求", mode, "耗时", round(time.monotonic() - started, 3), flush=True)
    cards = p.locator(".media-collection .card")
    expect(cards).to_have_count(60)
    # 卡片错峰入场。第 1 张结束时，第 7、8 张仍可能因 transform 相差一个屏幕像素。
    # 只等被测卡片自身的动画，缩略图的加载动画和被扣住的请求不应阻塞取样。
    cards.evaluate_all("""rows=>Promise.allSettled(rows.slice(0,8).flatMap(
      e=>e.getAnimations().map(a=>a.finished)))""")
    after = geometry(cards)
    assert all(abs(a-b) <= 1 for row1, row2 in zip(before, after)
               for a, b in zip(row1, row2)), (mode, before, after)
    print("PASS 07", mode, "骨架与前 8 张真实卡片位置、尺寸一致", before[0])


def loading_and_views(p, base):
    cards = p.locator(".media-collection .card")
    query = p.locator('[aria-label="搜索素材或标签"]')
    first = cards.nth(0).locator(".thumb")
    second = cards.nth(1).locator(".thumb")
    delayed = []
    p.route(base + "/api/thumb/125", lambda r: delayed.append(r))
    p.route(base + "/api/thumb/124", lambda r: r.fulfill(status=404))
    # This case intentionally holds the media response and first thumbnail.
    # The full load event can depend on them. Release both before waiting for it.
    def navigate():
        response = p.goto(base + "/?frame=frameless&glass=brand",
                          wait_until="domcontentloaded", timeout=30000)
        assert response is not None and response.status == 200, "素材库测试首页响应异常"

    skeleton(p, navigate, "grid")
    p.locator("#splash").wait_for(state="hidden")
    expect(first).to_have_class(re.compile("ui-thumb-loading"))
    expect(second).to_have_class(re.compile("ui-thumb-err"))
    assert second.evaluate("e=>getComputedStyle(e,'::before').animationName") == "none"
    rects = geometry(cards)
    wait_for_intercept(p, delayed, "125 封面")
    for route in delayed:
        route.continue_()
    expect(first).to_have_class(re.compile("ui-thumb-ready"))
    p.unroute(base + "/api/thumb/125")
    p.unroute(base + "/api/thumb/124")
    p.wait_for_load_state("load", timeout=30000)
    print("PASS 07 释放媒体、封面后完成整页加载", flush=True)
    ready = geometry(cards)
    assert rects == ready, ("慢图加载前后", rects, ready)
    for control in (".lib-origin select", ".lib-sort select", ".lib-footer select"):
        # 指针悬停后背景不应平铺下箭头。键盘获得焦点也不能恢复系统黑白圈。
        field = p.locator(control)
        field.hover()
        expect(field).to_have_css("background-image", "none")
        expect(field).to_have_css("text-decoration-line", "none")
        field.focus()
        expect(field).to_have_css("background-image", "none")
        expect(field).to_have_css("outline-style", "none")
        if control.startswith(".lib-origin"):
            shot(p, "来源悬停")
        field.press("Tab")
        p.keyboard.press("Shift+Tab")
        expect(field).to_be_focused()
        expect(field).not_to_have_css("box-shadow", "none")
        expect(field).to_have_css("background-image", "none")
        field.blur()
    p.locator('.lib-switch [aria-label="列表视图"]').click()
    skeleton(p, lambda: (query.fill("海边"), query.press("Enter")), "list")
    expect(second).to_have_class(re.compile("ui-thumb-ready"))
    p.locator(".lib-sort select").select_option("name")
    expect(cards.first).to_have_attribute("data-id", "1")
    expect(cards.nth(2)).to_have_class(re.compile("missing"))
    for n in (120, 125):
        p.locator(".lib-next").scroll_into_view_if_needed()
        expect(cards).to_have_count(n)
    p.locator(".lib-sheet .content-body").evaluate("el=>el.scrollTop=0")
    expect(first).to_have_class(re.compile("ui-thumb-ready"))
    print("PASS 07 慢图、错误停止动画、同 ID 重新读取恢复、失效卡、翻两页返回")
    p.locator("[data-page=lib]").get_by_role("button", name="多选", exact=True).click()
    for index in (0, 2, 1):
        cards.nth(index).click()
        expect(cards.nth(index)).to_have_css("outline-style", "none")
    for label in ("网格视图", "列表视图", "网格视图", "快速查看"):
        p.locator(f'.lib-switch [aria-label="{label}"]').click()
        if label == "快速查看":
            expect(p.locator("#detail-title")).to_have_text("海边-002")
            p.keyboard.press("Escape")
        expect(cards.nth(1)).to_be_focused()
        assert p.locator(".media-collection .sel").evaluate_all("els=>els.map(e=>e.dataset.id)") == ["1","2","3"]
        expect(query).to_have_value("海边")
    print("PASS 08 选三条、网格/列表/快速查看、筛选与焦点保留")
    p.keyboard.press("Escape")


def split_button(p):
    # 两次真实选择器共用同一段监听，避免在快捷键前重新启用浏览器拦截。
    opened = []
    def observe(event):
        opened.append(event)

    p.on("filechooser", observe)
    try:
        _check_split_button(p)
        assert len(opened) == 2, f"导入菜单与快捷键应各触发一次选择器，实际 {len(opened)} 次"
    finally:
        p.remove_listener("filechooser", observe)


def _check_split_button(p):
    main = p.locator(".lib-import button").first
    arrow = p.locator(".ui-split-caret")
    popup = p.locator(".lib-popup")
    arrow.click()
    with p.expect_file_chooser() as chooser:
        popup.locator("button", has_text="导入片段").click()
    assert chooser.value.element.evaluate("el=>el===document.querySelector('.lib-import + input[type=file]')")
    chooser.value.set_files([])
    expect(main).to_contain_text("导入片段")
    for half in (main, arrow):
        half.hover()
        expect(half).to_have_css("background-color", "rgba(0, 0, 0, 0)")
        p.mouse.down()
        try:
            expect(half).to_have_css("background-color", "rgba(0, 0, 0, 0)")
            if half is main:
                shot(p, "导入片段按下")
        finally:
            p.mouse.move(0, 0)
            p.mouse.up()
    arrow.press("Space")
    expect(popup.locator("button", has_text="重扫")).to_be_visible()
    expect(popup.locator("button", has_text="重新关联")).to_be_visible()
    popup.locator("button", has_text="扫描文件夹").first.click()
    dlg = p.locator('[aria-labelledby="scan-title"]')
    expect(dlg.get_by_text("片段（直接进素材池）")).to_have_attribute("aria-pressed", "true")
    dlg.get_by_text("成片（可再拆条）").click()
    p.keyboard.press("Escape")
    expect(main).to_contain_text("导入片段")
    arrow.click()
    expect(arrow).to_have_attribute("aria-expanded", "true")
    expect(popup.locator("button:enabled").first).to_be_focused()
    shot(p, "导入菜单")
    p.keyboard.press("Escape")
    expect(popup).to_have_count(0)
    expect(arrow).to_have_attribute("aria-expanded", "false")
    expect(arrow).to_be_focused()
    with p.expect_file_chooser() as chooser:
        p.keyboard.press("Control+i")
    assert chooser.value.element.evaluate("el=>el===document.querySelector('.lib-import + input[type=file]')")
    chooser.value.set_files([])
    print("PASS 09 片段类型独立、扫描取消、重扫和关联入口、Esc 焦点、快捷键")


def rename(p, base, lib, requests):
    url = base + "/api/media/1"
    path = lib / "media" / "fixture-clip-1.mp4"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    card = p.locator('.media-collection .card[data-id="1"]')
    for detail in (False, True):
        field = p.locator(".detail-rename" if detail else ".rename-inline")
        begin = lambda: p.locator(".detail-rename-btn").click() if detail else card.press("F2")
        if detail:
            card.dblclick()
            expect(p.locator("#detail-title")).to_be_visible()
            expect(field).to_have_count(0)
        original = p.request.get(url).json()["data"]["name"]
        start = len(requests)
        begin()
        expect(field).to_be_focused()
        field.fill("未确认拼音")
        assert field.evaluate("""el=>{
           el.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}));
           const valid=['Enter','Escape'].every(key=>el.dispatchEvent(new KeyboardEvent('keydown',
            {bubbles:true,cancelable:true,key,isComposing:true})));
           el.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true}));
           return valid;
        }""")
        expect(field).to_be_visible()
        field.fill("   ")
        field.press("Enter")
        expect(p.locator(".ui-rename-err")).to_contain_text("不能为空")
        field.press("Escape")
        expect(field).to_be_hidden()
        assert len(requests) == start
        begin()
        p.route(url, lambda r: r.fulfill(status=503, json={"detail": "稍后重试"}), times=1)
        field.fill("海边草稿")
        field.press("Enter")
        expect(p.locator(".ui-rename-err")).to_contain_text("稍后重试")
        expect(field).to_be_focused()
        expect(field).to_have_value("海边草稿")
        shot(p, "查看编辑" if detail else "卡片编辑")
        assert p.request.get(url).json()["data"]["name"] == original
        # 保持名称排序后仍位于第一页，以便关闭审片后验证同一 ID。
        value = "海边-001-" + ("长名 & <视图>" if detail else "卡片") + "片段" * 24
        field.fill(" " + value + " ")
        with p.expect_response(lambda r: r.url == url and r.request.method == "PATCH") as resp:
            if detail:
                field.blur()
            else:
                field.evaluate("""el=>{el.dispatchEvent(new KeyboardEvent('keydown',
                  {key:'Enter', bubbles:true,cancelable:true}));el.blur()}""")
        assert resp.value.ok
        expect(field).to_be_hidden()
        assert len(requests) == start+2 and p.request.get(url).json()["data"]["name"] == value
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        if detail:
            p.keyboard.press("Escape")
        expect(card.locator(".name")).to_have_text(value)
        print("PASS 10", "快速查看" if detail else "卡片", "组合态、空名、取消、失败留稿、修正单次提交、源文件不变")


def run(browser, width, height, theme, scale):
    with server.clip_workspace("wamx-g2-") as root:
        server.CACHE = root
        lib = root / "library"
        os.environ.update(QCMIX_LIBRARY_DIR=str(lib), QCMIX_DATA_ROOT=str(root / "data"),
                          WAMX_DATA_ROOT=str(root / "data"), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        seed(lib)
        port = server.free_port()
        base = f"http://127.0.0.1:{port}"
        print(base, width, height, theme, scale, flush=True)
        with server.clip_server(lib, port):
            with browser.new_context(viewport={"width":width,"height":height}, color_scheme=theme,
                                     device_scale_factor=scale,
                                     reduced_motion="reduce" if theme=="dark" else "no-preference") as ctx:
                p = ctx.new_page()
                p.set_default_timeout(6000)
                errors, requests = [], []
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.on("request", lambda r: requests.append((r.method,r.url)) if
                     r.method in {"POST","PATCH"} and re.search(r"/api/(media|scan|upload)\b",r.url) else None)
                try:
                    loading_and_views(p, base)
                    split_button(p)
                    assert not requests, requests
                    rename(p, base, lib, requests)
                    assert not errors, errors
                except Exception:
                    shot(p, "异常")
                    print("页面异常", errors, "写入", requests, flush=True)
                    raise


if __name__ == "__main__":
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        for case in [(1024, 700, "dark", 2), (1366, 800, "light", 1), (1440, 900, "light", 1.25)]:
            run(browser, *case)
