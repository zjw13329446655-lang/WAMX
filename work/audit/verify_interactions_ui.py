"""0.9.13 G1。临时库与本地 HTTP，真实检索、落库，Playwright 仅注入指定故障与时序。

可选 WAMX_INTERACTIONS_SHOTS 记录截图。组合键测试模拟事件，不代表系统输入法或桌面壳。
"""
import json
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import httpx
from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from fixtures.seed_library import seed_minimal_library

LONG = "人物口播主镜头特写展示"
LABELS = ["夜景", LONG, "暖色", "运动相机慢镜头", "主画面远景", "视频结尾品牌展示", "自然光风景"]
MUSIC = ["夜景", "纯音乐"]


def seed(lib, base):
    with closing(sqlite3.connect(lib / "library.db")) as conn, conn:
        conn.execute("UPDATE media SET name='海边风景' WHERE id=1")
        for scope, names in [("media", LABELS), ("music", MUSIC)]:
            conn.executemany("INSERT INTO tags(name, scope, sort_order) VALUES (?, ?, ?)",
                             [(s, scope, i) for i, s in enumerate(names)])
    tone = lib.parent / "tone.wav"
    subprocess.run([server.ffmpeg_bin(), "-loglevel", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=2", str(tone)], check=True)
    with httpx.Client(base_url=base, trust_env=False, timeout=30) as client:
        response = client.post("/api/music", files=[
            ("files", (name + ".wav", tone.read_bytes(), "audio/wav")) for name in ("海边声音", "林间声音")])
        data = response.raise_for_status().json()["data"]
        assert len(data["ids"]) == 2 and not data["errors"], data
        response = client.post("/api/assets", files={
            "files": ("水印.jpg", client.get("/api/thumb/1").raise_for_status().content, "image/jpeg")})
        assert response.raise_for_status().json()["data"]["ids"], response.text


def shot(page, name):
    if folder := os.environ.get("WAMX_INTERACTIONS_SHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(folder) / f'{page.viewport_size["width"]}-{name}.png')


def switch(page, label, flip=True):
    box = page.locator(f'.switch input[aria-label="{label}"]')
    expect(box).to_be_visible()
    assert box.evaluate("el => el.tabIndex === 0 && getComputedStyle(el).display !== 'none'"), label
    if flip:
        value = box.is_checked()
        box.press("Space")
        expect(box).to_be_checked(checked=not value)
        box.press("Space")
        expect(box).to_be_checked(checked=value)
    return box


def check_slider(page, label, reduced):
    slider = page.get_by_role("slider", name=label)
    rail = slider.locator("..")
    bubble = rail.locator(".ui-tilt-bubble")
    reading = rail.locator("..").locator("output")
    for key, value, text in [
            ("Home", "0", "无"), ("ArrowRight", "0.1", "0.1s"), ("End", "5", "5.0s")]:
        slider.press(key)
        expect(slider).to_have_value(value)
        expect(bubble).to_have_text(text)
        expect(reading).to_have_text(text)
        expect(bubble).to_be_in_viewport(ratio=1)
        if reduced:
            assert bubble.evaluate("el => parseFloat(el.style.getPropertyValue('--ui-tilt'))") == 0
    shot(page, label)
    rect = slider.bounding_box()
    page.mouse.move(rect["x"] + rect["width"] - 8, rect["y"] + rect["height"] / 2)
    page.mouse.down()
    page.mouse.move(rect["x"] + 10, rect["y"] + rect["height"] / 2, steps=3)
    expect(rail).to_have_class(re.compile(r"is-drag"))
    page.mouse.up()
    expect(rail).not_to_have_class(re.compile(r"is-drag"))
    assert bubble.evaluate("el => parseFloat(el.style.getPropertyValue('--ui-tilt'))") == 0
    slider.press("End")


def check_grid_stepper(page):
    footer = page.locator(".lib-footer")
    stepper = footer.locator(".ui-grid-stepper")
    field = stepper.locator("input")
    minus, plus = stepper.locator("button").first, stepper.locator("button").last
    expect(footer.locator('input[type="range"]')).to_have_count(0)
    expect(field).to_have_value("156")
    plus.click()
    expect(field).to_have_value("160")
    plus.press("Control+f")
    expect(page.locator("[data-page=lib] .ui-rubber-search input")).to_be_focused()
    expect(page.locator("html")).to_have_attribute("data-input-mode", "kbd")
    minus.click()
    expect(field).to_have_value("156")
    field.click()
    field.fill("168")
    field.press("Enter")
    expect(field).to_have_value("168")
    shot(page, "缩略图计数器")
    field.press("ArrowUp")
    expect(field).to_have_value("172")
    field.press("ArrowDown")
    expect(field).to_have_value("168")
    field.fill("232")
    field.press("Escape")
    expect(field).to_have_value("168")
    for cancel in (True, False):
        rect = field.bounding_box()
        x, y = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        try:
            page.mouse.move(x + 38, y, steps=8)
            expect(field).not_to_have_value("168")
            if cancel:
                page.keyboard.press("Escape")
        finally:
            page.mouse.up()
        size = int(field.input_value())
        assert size % 4 == 0 and (size == 168 if cancel else 168 < size <= 244), size
        page.wait_for_function("n=>JSON.parse(localStorage.getItem('wamx-library-view')).size===n", arg=size)
    for value, end, limit in (("60", minus, "108"), ("999", plus, "244")):
        field.fill(value)
        field.press("Tab")
        expect(field).to_have_value(limit)
        expect(end).to_be_disabled()
        if limit == "108":
            rect = field.bounding_box()
            y = rect["y"] + rect["height"] / 2
            page.mouse.move(rect["x"] + rect["width"] / 2, y)
            page.mouse.down()
            try:
                page.mouse.move(page.viewport_size["width"] - 3, y, steps=12)
                expect(field).to_have_value("244")
                page.keyboard.press("Escape")
            finally:
                page.mouse.up()
            expect(field).to_have_value("108")
    for ratio in ("16/9", "1/1", "9/16"):
        footer.get_by_label("缩略图比例").select_option(ratio)
        expect(field).to_have_value("244")
    page.reload()
    page.locator("#splash").wait_for(state="hidden")
    expect(field).to_have_value("244")
    print("PASS 06 网格计数器步进、键入、横拖、撤销、边界、比例独立及重载")


def search(page, scope, tag, rows, adjacent, api, name):
    """四个入口检验同一场景。框架选材按回车才提交，另三处也支持自动搜索。"""
    field = scope.locator(".ui-rubber-search input")
    expect(rows).to_have_count(2)
    # 焦点切换可能取消旧过渡并启动新过渡。每轮重读搜索框子树和弹窗祖先，
    # 连续两帧无待完成动画且输入框矩形不变，才测量相邻控件。
    settle = """async el => {
      let timer, last;
      const deadline = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('搜索框布局在 4 秒内未稳定')), 4000);
      });
      try {
        for (;;) {
          await Promise.race([new Promise(requestAnimationFrame), deadline]);
          if (!el.isConnected) throw new Error('搜索框已从页面移除');
          const animations = el.parentElement.getAnimations({subtree:true});
          for (let node = el.parentElement.parentElement; node; node = node.parentElement)
            animations.push(...node.getAnimations());
          const active = animations.filter(a => a.playState !== 'finished' &&
                                                   a.effect.getTiming().iterations !== Infinity);
          if (active.length) {
            last = undefined;
            await Promise.race([Promise.all(active.map(a => a.finished.catch(error => {
              if (!(a instanceof CSSTransition || a instanceof CSSAnimation) ||
                  !(error instanceof DOMException && error.name === 'AbortError')) throw error;
            }))), deadline]);
            continue;
          }
          const {x, y, width, height} = el.getBoundingClientRect();
          const rect = [x, y, width, height];
          if (last && rect.every((value, i) => value === last[i])) return;
          last = rect;
        }
      } finally {
        clearTimeout(timer);
      }
    }"""
    field.blur()
    field.evaluate(settle)
    before = adjacent.bounding_box()
    field.focus()
    field.evaluate(settle)
    after = adjacent.bounding_box()
    assert abs(before["x"] - after["x"]) < 1 and abs(before["y"] - after["y"]) < 1, (name, before, after)
    expect(adjacent).to_be_in_viewport()
    # 输入和 Enter 是两种独立提交。不能让先到的防抖请求消耗单次故障，
    # 也不能在扣住旧查询后又以相同的词补发一次。
    def matches(url, q):
        parts = urlsplit(url)
        return parts.path == "/api/" + api and parse_qs(parts.query).get("q", [""]) == [q]

    def submit(q):
        field.fill(q)
        if name == "框架选材":
            field.press("Enter")

    def response(q):
        return page.expect_response(lambda r: matches(r.url, q))

    # 自动搜索入口先等输入触发真实响应，再单独测回车。框架选材仅支持回车。
    if name != "框架选材":
        with response("海边") as initial:
            submit("海边")
        assert initial.value.status == 200
    else:
        field.fill("海边")
    with response("海边") as entered:
        field.press("Enter")
    assert entered.value.status == 200
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("海边")
    tag.click()
    chips = scope.locator(".ui-nde-chip")
    expect(chips).to_have_count(2)
    shot(page, name)
    chips.filter(has_text="夜景").press("Enter")
    expect(rows).to_have_count(1)
    expect(field).to_have_value("海边")
    expect(field).to_be_focused()
    # Vue 组合态期间，Esc 归输入法处理，不能清空关键词或关闭弹窗。
    field.evaluate("""el => {
      el.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}));
      for (const [type,key] of [['keydown','Escape'], ['keydown','Enter'], ['keyup','Enter']]) {
        el.dispatchEvent(new KeyboardEvent(type, {key, bubbles:true, isComposing:true}));
      }
      el.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true}));
    }""")
    expect(field).to_have_value("海边")
    expect(scope).to_be_visible()
    # 一次 503，保留查询并从页面重试真实服务。
    term = "林间" if api == "music" else "fixture"
    page.route(lambda url: matches(url, term),
               lambda r: r.fulfill(status=503, json={"detail": "模拟检索失败"}), times=1)
    with response(term) as failed:
        submit(term)
    assert failed.value.status == 503
    expect(field).to_have_value(term)
    retry = scope.get_by_role("button", name="重试", exact=True)
    expect(retry).to_be_visible()
    expect(scope.locator(".ui-nde")).to_be_hidden()
    with response(term) as retried:
        retry.click()
    assert retried.value.status == 200
    expect(rows).to_have_count(1)
    expect(rows.first).not_to_contain_text("海边")

    # 扣住旧检索，再完成新检索，最后放行旧检索。两次都由本地服务返回。
    held = []

    def stale(url):
        return matches(url, "不存在")

    def delay(route):
        held.append(route)

    page.route(stale, delay)
    with page.expect_request(lambda r: stale(r.url)):
        submit("不存在")
    expect(scope.locator(".ui-nde")).to_be_hidden()
    with response("海边") as newer:
        submit("海边")
    assert newer.value.status == 200
    expect(rows.first).to_contain_text("海边")
    assert len(held) == 1, (name, len(held))
    with response("不存在") as event:
        held[0].continue_()
    assert event.value.status == 200 and event.value.json()["data"]["items"] == []
    page.unroute(stale, delay)
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("海边")
    expect(field).to_be_focused()
    with response("") as cleared:
        page.keyboard.press("Escape")
    assert cleared.value.status == 200
    expect(field).to_have_value("")
    expect(field).to_be_focused()
    expect(rows).to_have_count(2)
    print("PASS 02/03", name, "重试 503→200，原检索仅 1 次，Esc 200", "聚焦、组合态 Esc、标签单撤、503 重试、乱序、清空")


def check_settings_entries(page):
    rail = page.locator(".rail")
    settings = page.get_by_role("button", name="设置", exact=True)
    pop = page.locator("#settingsPop")
    expect(pop).to_be_hidden()
    expect(settings).to_have_count(1)
    rail.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator("#sideMore")
    expect(menu).to_be_visible()
    expect(menu.get_by_text("设置", exact=True)).to_have_count(0)
    expect(menu.get_by_role("menuitem", name="设置", exact=True)).to_have_count(0)
    menu.get_by_text("停靠到底部", exact=True).click()
    dock = page.locator(".dock[role=navigation]")
    expect(rail).to_be_hidden()
    expect(settings).to_have_count(1)
    dock.get_by_role("button", name="设置", exact=True).click()
    expect(pop).to_be_visible()
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    expect(settings).to_be_focused()
    dock.get_by_role("button", name="停靠到左侧", exact=True).click()
    expect(dock).to_be_hidden()
    expect(rail.get_by_role("button", name="设置", exact=True)).to_be_visible()
    print("PASS 设置入口唯一，更多菜单无重复项，底部停靠可打开设置并返回左侧")


def check_batch_tag_geometry(dialog):
    # 一帧内测量同一坐标系。先查真实长标签，再临时复制标签压测正文滚动，不改变 Vue 数据及素材库。
    geometry = dialog.locator(".modal-box").evaluate("""async box => {
        await document.fonts.ready;
        await Promise.allSettled(box.getAnimations().map(a => a.finished));
        const find = s => box.querySelector(s);
        const rect = e => e.getBoundingClientRect();
        const bounds = rect(box), title = rect(find('#batch-tag-title'));
        const [cancel, apply] = [...box.querySelectorAll('.modal-foot button')].map(rect);
        const pick = find('.tag-pick'), tray = find('.ui-chip-tray');
        const groups = [pick, find('.ui-chip-flow-bar'), tray, find('.tag-add-box')].map(rect);
        const result = {
            width: bounds.width,
            left: [title, ...groups].map(r => r.left - bounds.left),
            right: [apply, ...groups].map(r => bounds.right - r.right),
            buttonGap: apply.left - cancel.right,
            buttonOffset: Math.abs(apply.top + apply.height/2 - cancel.top - cancel.height/2),
            fits: [...box.querySelectorAll('.ui-chip-sel,.ui-chip-pill')].every(e => {
                const r = rect(e), parent = rect(e.parentElement);
                return r.left >= parent.left - 1 && r.right <= parent.right + 1;
            })
        };
        const body = [...box.children].find(e => e.contains(pick));
        const clones = Array.from({length: 96}, () => tray.firstElementChild.cloneNode(true));
        const top = body.scrollTop;
        try {
            tray.append(...clones);
            const head = find('.modal-head'), foot = find('.modal-foot');
            const fixed = [rect(head).top, rect(foot).bottom];
            body.scrollTop = body.scrollHeight;
            result.scrolled = body.scrollTop > 0 && ['auto','scroll'].includes(getComputedStyle(body).overflowY);
            result.pinned = Math.abs(rect(head).top - fixed[0]) < 1 && Math.abs(rect(foot).bottom - fixed[1]) < 1
                && rect(head).top >= 0 && rect(foot).bottom <= innerHeight + 1
                && rect(body).top >= rect(head).bottom - 1 && rect(body).bottom <= rect(foot).top + 1
                && rect(find('.modal-foot .btn-primary')).bottom <= rect(box).bottom;
            result.noOverflow = body.scrollWidth <= body.clientWidth + 1;
        } finally {
            clones.forEach(e => e.remove());
            body.scrollTop = top;
        }
        return result;
    }""")
    assert 480 <= geometry["width"] <= 550, geometry
    for side in ("left", "right"):
        margins = geometry[side]
        assert all(abs(m - 25) <= 2 for m in margins), geometry  # 24px 内边距与 1px 外框
    assert geometry["buttonGap"] >= 8 and geometry["buttonOffset"] <= 1, geometry
    assert all(geometry[key] for key in ("fits", "scrolled", "pinned", "noOverflow")), geometry
    print("PASS 批量标签标题、正文、页脚对齐，长内容仅正文滚动，操作按钮完整可见")


def library(page, base, reduced):
    lib = page.locator("[data-page=lib]")
    rows = lib.locator(".media-collection .card")
    server.open_fixture_page(page, base)
    page.locator("#splash").wait_for(state="hidden")
    expect(rows).to_have_count(2)
    resources = page.evaluate("performance.getEntriesByType('resource').map(r=>r.name)")
    for suffix in ("css", "js"):
        assert any("/static/ui-interactions." + suffix + "?" in url for url in resources), resources
    page.locator(".rail [aria-label=设置]").click()
    switch(page, "减少透明")
    switch(page, "减少动效")
    page.keyboard.press("Escape")
    check_settings_entries(page)
    page.keyboard.press("Control+f")
    expect(lib.locator(".ui-rubber-search input")).to_be_focused()
    search(page, lib, page.locator("#sidePanel .side-item", has_text="夜景"),
           rows, lib.locator(".lib-switch"), "media", "素材库")
    check_grid_stepper(page)
    tag_url = base + "/api/tags"
    tags = page.request.get(tag_url).json()["data"]
    lib.get_by_role("button", name="多选", exact=True).click()
    lib.get_by_role("button", name="全选", exact=True).click()
    settings = page.locator(".rail [aria-label=设置]")
    settings.click()
    expect(page.locator("#settingsPop")).to_be_visible()
    page.keyboard.press("Escape")
    expect(settings).to_be_focused()
    expect(lib.get_by_role("button", name="取消全选", exact=True)).to_be_visible()
    lib.get_by_role("toolbar", name="多选操作").get_by_role("button", name="添加标签", exact=True).click()
    dialog = page.locator('[aria-labelledby="batch-tag-title"]')
    expect(dialog.locator("#batch-tag-title")).to_contain_text("2 个素材")
    buttons = dialog.locator(".ui-chip-sel")
    tray = dialog.locator(".ui-chip-pill")
    expect(buttons).to_have_count(len(LABELS))
    first = buttons.filter(has_text=LONG)
    # 入场缩放结束时 offsetParent 从弹窗切到遮罩。两轴都按标签容器取相对值，
    # 同一帧测量全部标签，避免将弹窗居中或动画结束当作勾选时的位移。
    def layout():
        return buttons.evaluate_all("""chips => chips.map(e => {
            const row = e.parentElement;
            if (e.offsetParent !== row.offsetParent) throw new Error('标签与容器定位参照不同');
            return [e.dataset.tagKey, e.offsetLeft - row.offsetLeft, e.offsetTop - row.offsetTop,
                    e.offsetWidth, e.offsetHeight];
        })""")

    initial = layout()
    first.press("Space")
    expect(first).to_have_attribute("aria-pressed", "true")
    checked = layout()
    assert len(initial) == len(LABELS) and initial == checked, (initial, checked)
    chosen = [LONG] + [s for s in LABELS if s != LONG]
    for label in chosen[1:]:
        buttons.filter(has_text=label).click()
    expect(tray).to_have_count(len(chosen))
    assert tray.evaluate_all("pills => pills[0].offsetTop < pills[pills.length - 1].offsetTop")
    check_batch_tag_geometry(dialog)
    dialog.evaluate("""async el => {
        await Promise.allSettled(el.getAnimations({subtree:true}).filter(a =>
            a.effect.getTiming().iterations !== Infinity).map(a=>a.finished));
    }""")
    shot(page, "标签换行")
    tray.nth(2).press("Enter")
    chosen.pop(2)
    expect(tray.nth(2)).to_be_focused()
    expect(dialog.locator(".ui-chip-pill-lbl")).to_have_text(chosen)
    dialog.get_by_role("button", name="清空选择").click()
    expect(tray).to_have_count(0)
    first.click()
    page.keyboard.press("Escape")
    assert page.request.get(tag_url).json()["data"] == tags
    lib.get_by_role("button", name="完成", exact=True).click()
    rows.filter(has_text="海边风景").dblclick()
    detail_tag = page.locator(".review-tags .ui-chip-sel", has_text=LONG)
    detail_tag.press("Space")
    expect(detail_tag).to_have_attribute("aria-pressed", "true")
    media = page.request.get(base + "/api/media?limit=10").json()["data"]["items"]
    assert [t["name"] for m in media if m["id"] == 1 for t in m["tags"]] == [LONG]
    page.keyboard.press("Escape")
    print("PASS 04/05 素材批量多选、长标签宽度、跨行补位、清空取消、详情即时落库")


def framework(page, base):
    page.locator(".rail [aria-label=框架库]").click()
    auto = switch(page, "自动拉取候选", flip=False)
    dlg = page.locator('[aria-labelledby="rule-title"]')
    url = base + "/api/slots/1"

    def rule():
        return page.request.get(base + "/api/frameworks/1").json()["data"]["slots"][0]["auto_rule"]

    assert not rule()
    auto.press("Space")
    expect(dlg).to_be_visible()
    dlg.get_by_role("button", name="取消").click()
    expect(auto).not_to_be_checked()
    assert not rule()
    auto.press("Space")
    dlg.locator(".ui-chip-sel", has_text=LONG).press("Space")
    expect(dlg.locator(".ui-chip-pill")).to_have_count(1)
    for turn_on in (True, False):
        action = dlg.locator(".btn-primary") if turn_on else auto
        error = "模拟规则保存失败" if turn_on else "模拟规则关闭失败"
        page.route(url, lambda r: r.fulfill(status=503, json={"detail": error}), times=1)
        action.press("Space")
        expect(page.get_by_text(error, exact=False).first).to_be_visible()
        expect(auto).to_be_checked(checked=not turn_on)
        assert bool(rule()) != turn_on
        action.press("Space")
        expect(auto).to_be_checked(checked=turn_on)
        if turn_on:
            assert json.loads(rule())["tags"] == [LONG]
        else:
            assert not rule()
    print("PASS 01/04 自动拉取取消、保存与关闭失败、重试、核对真实规则")
    page.locator("[data-page=fw] .content-head").get_by_text("添加候选").click()
    dlg = page.locator('[aria-labelledby="picker-title"]')
    search(page, dlg, dlg.locator(".picker-filters .chip", has_text="夜景"),
           dlg.locator(".pick-item"), dlg.locator(".picker-filters .seg"), "media", "框架选材")
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()


def music(page, base):
    page.locator(".rail [aria-label=音乐库]").click()
    area = page.locator("[data-page=music]")
    rows = area.locator(".music-row")
    search(page, area, page.locator("#sidePanel .side-item", has_text="夜景"), rows,
           area.locator(".music-upload-btn"), "music", "音乐库")
    rows.filter(has_text="海边").locator(".music-more").click()
    page.locator(".music-row-pop").get_by_text("编辑标签").click()
    dlg = page.locator('[aria-labelledby="music-tags-title"]')
    expect(dlg.locator(".ui-chip-lbl")).to_have_text(MUSIC)
    dlg.locator(".ui-chip-sel", has_text="纯音乐").press("Space")
    expect(dlg.locator(".ui-chip-pill")).to_have_count(1)
    dlg.get_by_role("button", name="保存", exact=True).click()
    expect(dlg).to_be_hidden()
    tracks = page.request.get(base + "/api/music").json()["data"]["items"]
    assert [t["name"] for m in tracks for t in m["tags"]] == ["纯音乐"]
    area.get_by_role("button", name="多选", exact=True).click()
    area.locator(".music-batch").get_by_text("全选").click()
    area.locator(".music-batch").get_by_text("打标签").click()
    dlg = page.locator('[aria-labelledby="music-batch-tag-title"]')
    dlg.locator(".ui-chip-sel", has_text="夜景").click()
    expect(dlg.locator(".ui-chip-pill")).to_have_count(1)
    dlg.get_by_role("button", name="取消", exact=True).click()
    assert page.request.get(base + "/api/music").json()["data"]["items"] == tracks
    page.keyboard.press("Escape")
    print("PASS 04/05 音乐和素材标签独立、保存和批量取消")


def task(page, reduced, writes):
    page.locator(".rail [aria-label=任务后台]").click()
    switch(page, "允许其他比例素材（自动填充）")
    page.locator(".config-col .fw-row .stepper input").fill("1")
    page.locator(".config-col .fw-row .stepper input").press("Tab")
    page.locator(".task-next").click()
    switch(page, "统一响度")
    page.locator('[aria-label="命名预设"]').select_option("custom")
    page.get_by_role("button", name="按素材加字").click()
    page.get_by_role("button", name="＋ 选择候选").click()
    page.locator(".name-option", has_text="海边风景").click()
    label = page.locator(".name-tags button", has_text=LONG)
    expect(label).to_be_visible()
    before = list(writes)
    label.click()
    expect(page.locator('[aria-label="为所选候选加字"]')).to_have_value(LONG)
    assert before == writes, writes
    page.locator(".name-rules").get_by_role("button", name="取消").click()
    print("PASS 05 候选标签只填入名称")
    page.locator('[data-sec=visual]').click()
    for label in ("变速", "镜像", "放大", "调色"):
        switch(page, label)
    page.locator('[data-sec=subtitle]').click()
    switch(page, "原片字幕遮挡")
    gen = switch(page, "生成字幕", flip=False)
    if not gen.is_checked():
        gen.press("Space")
    switch(page, "字幕描边")
    gen.press("Space")
    expect(gen).not_to_be_checked()
    page.locator('[data-sec=package]').click()
    for label in ("水印", "片尾 CTA"):
        box = switch(page, label, flip=False)
        box.press("Space")
        expect(page.locator("#assets-title")).to_be_visible()
        page.keyboard.press("Escape")
        expect(box).not_to_be_checked()
        box.press("Space")
        page.locator(".asset-item").first.click()
        expect(box).to_be_checked()
        box.press("Space")
        expect(box).not_to_be_checked()
    page.locator('[data-sec=audio]').click()
    bgm = switch(page, "背景音乐", flip=False)
    expect(bgm).to_be_disabled()
    page.get_by_role("button", name="选择音乐…").click()
    dlg = page.locator('[aria-labelledby="music-pick-title"]')
    search(page, dlg, dlg.locator(".seg button", has_text="夜景"), dlg.locator(".music-pick-row"),
           dlg.locator(".seg"), "music", "任务选曲")
    dlg.locator(".music-pick-row", has_text="海边").click()
    dlg.get_by_role("button", name="使用这首").click()
    expect(bgm).to_be_checked()
    switch(page, "背景音乐")
    switch(page, "循环播放")
    print("PASS 01 16 处开关键盘操作、选图取消和确认、无曲禁用和选曲启用")
    expect(page.locator('.pd-sec .ui-tilt-rail')).to_have_count(2)
    expect(page.locator('[aria-label="BGM 音量"] button')).to_have_count(3)
    for label in ("淡入时长", "淡出时长"):
        check_slider(page, label, reduced)
    print("PASS 06 淡入/淡出边界与步进、回正、音量三档")


def run(browser, width, height, theme, scale):
    reduced = theme == "dark"
    with TemporaryDirectory(prefix="wamx-g1-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(QCMIX_LIBRARY_DIR=str(lib), QCMIX_DATA_ROOT=str(root / "data"),
                          WAMX_DATA_ROOT=str(root / "data"), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        seed_minimal_library(lib)
        port = server.free_port()
        base = f"http://127.0.0.1:{port}"
        proc = server.start_server(lib, port)
        print(base, width, height, theme, scale, "reduce" if reduced else "normal", flush=True)
        try:
            seed(lib, base)
            with browser.new_context(viewport={"width": width, "height": height}, color_scheme=theme,
                                     device_scale_factor=scale,
                                     reduced_motion="reduce" if reduced else "no-preference") as ctx:
                page = ctx.new_page()
                page.set_default_timeout(8000)
                errors, writes = [], []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("request", lambda r: writes.append((r.method, r.url)) if
                        r.method in {"POST", "PATCH", "DELETE"} and
                        re.search(r"/api/(media|music|slots|frameworks|tags)\b", r.url) else None)
                page.add_init_script("localStorage.setItem('wamx-nav','rail');localStorage.setItem('wamx-side','open')")
                try:
                    library(page, base, reduced)
                    framework(page, base)
                    music(page, base)
                    task(page, reduced, writes)
                    assert not errors, errors
                except Exception:
                    shot(page, "失败")
                    print("页面异常", errors, flush=True)
                    raise
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    with sync_playwright() as pw:
        with pw.chromium.launch() as browser:
            for case in [(1024, 700, "dark", 2), (1366, 800, "light", 1), (1440, 900, "light", 1.25)]:
                run(browser, *case)
