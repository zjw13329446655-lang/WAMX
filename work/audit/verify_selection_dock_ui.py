"""0.9.13 多选浮坞。临时双素材库与本地服务，仅剪贴板写入由页面内存接收。"""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from fixtures.seed_library import seed_minimal_library


TOOLS = ["快速查看", "添加标签", "移动到文件夹", "加入框架", "设为五星", "批量重命名", "更多操作"]
MORE = ["评分", "改为片段", "改为成片", "复制路径", "移出资源库", "删除…"]


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


def exercise(page, base, db):
    errors, removals = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda r: removals.append(r.post_data_json) if r.url == base + "/api/media/removal" else None)
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
    page.add_init_script("""Object.defineProperty(navigator,'clipboard',{
        value:{writeText:async text=>{window.copiedPaths=text}}
    })""")
    page.set_default_timeout(8000)
    page.goto(base + "/?frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    lib = page.locator("[data-page=lib]")
    cards = lib.locator(".media-collection .card")
    selected = lib.locator(".media-collection .card.sel")
    footer = lib.locator(".lib-footer")
    dock = lib.get_by_role("toolbar", name="多选操作")
    menu = page.locator(".lib-popup")
    more = button(dock, "更多操作")

    def rows(query):
        return db.execute(query).fetchall()

    def select_pair():
        expect(cards).to_have_count(2)
        page.keyboard.press("Control+a")
        expect(selected).to_have_count(2)
        expect(dock).to_be_visible()

    def menu_items(names):
        expect(menu.locator("button")).to_have_count(len(names))
        for name in names:
            expect(menu.locator("button", has_text=name)).to_be_visible()

    original = rows("SELECT abs_path FROM media ORDER BY id")
    expect(cards).to_have_count(2)
    expect(dock).to_be_hidden()
    cards.first.click()
    expect(dock).to_be_hidden()
    button(footer, "所选素材操作").click()
    expect(button(menu, "裁剪")).to_be_visible()
    expect(button(menu, "导出片段为 MP4")).to_be_visible()
    page.keyboard.press("Escape")
    cards.last.click(modifiers=["ControlOrMeta"])
    expect(footer.get_by_role("status")).to_contain_text("已选 2 项")
    actions = dock.get_by_role("button")
    expect(actions).to_have_count(len(TOOLS))
    for i, name in enumerate(TOOLS):
        expect(actions.nth(i)).to_have_accessible_name(name)
    actions.first.focus()
    page.keyboard.press("ArrowRight")
    expect(button(dock, "添加标签")).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(actions.first).to_be_focused()
    active_name = cards.last.locator(".name").inner_text()
    page.keyboard.press("Enter")
    expect(page.locator("#detail-title")).to_have_text(active_name)
    page.keyboard.press("Escape")
    expect(cards.last).to_be_focused()
    expect(selected).to_have_count(2)
    print("PASS 网格 Ctrl/Cmd 叠选、七项顺序、左右键、Enter 快速查看与焦点返回")

    button(dock, "添加标签").press("Space")
    tags = page.locator('[aria-labelledby="batch-tag-title"]')
    expect(tags.locator("h2")).to_contain_text("2 个素材")
    tags.locator(".ui-chip-sel", has_text="户外").click()
    button(tags, "应用").click()
    expect(tags).to_be_hidden()
    expect(dock).to_be_hidden()
    assert rows("SELECT media_id FROM media_tags WHERE tag_id=1 ORDER BY media_id") == [(1,), (2,)]
    cards.first.click()
    cards.last.click(modifiers=["Shift"])
    button(dock, "移动到文件夹").click()
    dest = page.locator('[aria-labelledby="dest-title"]')
    dest.locator("select").select_option(label="精选")
    button(dest, "移动").click()
    expect(dest).to_be_hidden()
    expect(dock).to_be_hidden()
    assert rows("SELECT folder_id FROM media") == [(1,), (1,)]
    select_pair()
    button(dock, "加入框架").click()
    expect(dest.get_by_role("status")).to_contain_text("已有 2 条将跳过")
    expect(button(dest, "加入")).to_be_disabled()
    dest.locator("select").last.select_option(label="新槽")
    expect(dest.get_by_role("status")).to_contain_text("可新增 2 条")
    button(dest, "加入").click()
    expect(dest).to_be_hidden()
    assert rows("SELECT media_id,letter FROM candidates WHERE slot_id=2 ORDER BY media_id") == [(1, ""), (2, "")]
    print("PASS 空格添加标签、Shift 连选、移动、重复候选跳过、新槽未分配落库")

    button(lib.locator(".lib-switch"), "列表视图").click()
    expect(lib.locator(".lib-list .card.sel")).to_have_count(2)
    button(dock, "设为五星").click()
    expect(dock).to_be_hidden()
    expect(lib.locator('.lib-star[aria-pressed="true"]')).to_have_count(2)
    assert rows("SELECT rating FROM media") == [(5,), (5,)]
    select_pair()
    button(dock, "批量重命名").click()
    expect(page.locator("#name-title")).to_have_text("批量重命名")
    page.locator("#name-input").fill("精选镜头")
    page.locator("#name-input").press("Enter")
    expect(dock).to_be_hidden()
    expect(cards.locator(".name")).to_have_text(["精选镜头_01", "精选镜头_02"])
    assert rows("SELECT name FROM media ORDER BY name") == [("精选镜头_01",), ("精选镜头_02",)]
    print("PASS 列表保留选择、五星和批量重命名真实落库")

    select_pair()
    more.press("Enter")
    menu_items(MORE)
    expect(menu.locator("button").first).to_be_focused()
    page.keyboard.press("Escape")
    expect(more).to_be_focused()
    more.click()
    lib.locator(".lib-strip b").click()
    expect(menu).to_be_hidden()
    expect(selected).to_have_count(2)
    more.click()
    button(menu, "评分").click()
    expect(page.locator("#name-title")).to_have_text("批量评分")
    page.locator("#name-input").fill("3")
    page.locator("#name-input").press("Enter")
    expect(dock).to_be_hidden()
    assert rows("SELECT rating FROM media") == [(3,), (3,)]
    select_pair()
    for keyboard in (False, True):
        if keyboard:
            cards.first.press("Shift+F10")
        else:
            cards.first.click(button="right")
        menu_items(MORE + TOOLS[:4] + ["批量重命名"])
        page.keyboard.press("Escape")
        expect(cards.first).to_be_focused()
        expect(selected).to_have_count(2)
    more.click()
    button(menu, "复制路径").click()
    page.wait_for_function("typeof window.copiedPaths === 'string'")
    assert sorted(page.evaluate("window.copiedPaths").splitlines()) == sorted(path for path, in original)
    for name, title in [("移出资源库", "移出资源库"), ("删除…", "删除 2 个素材")]:
        more.click()
        button(menu, name).click()
        expect(page.locator("#confirm-title")).to_have_text(title)
        if name == "删除…":
            expect(page.locator(".confirm-opt input")).not_to_be_checked()
        button(page.locator('[aria-labelledby="confirm-title"]'), "取消").click()
        expect(page.locator("#confirm-title")).to_be_hidden()
        expect(selected).to_have_count(2)
    assert len(removals) == 2 and all(sorted(r["ids"]) == [1, 2] and "token" not in r for r in removals), removals
    assert rows("SELECT abs_path FROM media ORDER BY id") == original and all(Path(p).is_file() for p, in original)
    print("PASS 更多六项、Esc 还焦、点外关闭、评分、右键与 Shift+F10、复制路径、取消移出和删除")

    more.click()
    cards.first.click()
    expect(selected).to_have_count(1)
    expect(menu).to_be_hidden()
    expect(dock).to_be_hidden()
    page.keyboard.press("Escape")
    button(lib.locator(".lib-strip"), "多选").click()
    button(footer, "全选").click()
    more.click()
    button(footer, "取消全选").click()
    expect(menu).to_be_hidden()
    expect(dock).to_be_hidden()
    button(footer, "全选").click()
    more.click()
    button(page.locator(".rail"), "框架库").click()
    expect(menu).to_be_hidden()
    button(page.locator(".rail"), "素材库").click()
    expect(cards).to_have_count(2)
    expect(selected).to_have_count(0)
    expect(dock).to_be_hidden()
    assert not errors, errors
    print("PASS 单选、全选与取消、跨页返回不残留浮坞或菜单")


def main():
    with TemporaryDirectory(prefix="wamx-selection-dock-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(QCMIX_LIBRARY_DIR=str(lib), QCMIX_DATA_ROOT=str(root / "data"),
                          WAMX_DATA_ROOT=str(root / "data"), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        seed_minimal_library(lib)
        with closing(sqlite3.connect(lib / "library.db")) as db:
            with db:
                db.execute("INSERT INTO tags(name) VALUES ('户外')")
                db.execute("INSERT INTO folders(name) VALUES ('精选')")
                db.execute("INSERT INTO slots(framework_id,name,position) VALUES (1,'新槽',1)")
            port = server.free_port()
            proc = server.start_server(lib, port)
            try:
                with sync_playwright() as pw, pw.chromium.launch() as browser:
                    page = browser.new_page(viewport={"width": 1366, "height": 800})
                    exercise(page, f"http://127.0.0.1:{port}", db)
            finally:
                proc.terminate()
                proc.wait(timeout=10)


if __name__ == "__main__":
    main()
