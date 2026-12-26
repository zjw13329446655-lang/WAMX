"""框架改名的浏览器回归。使用临时库、随机端口和合成视频。"""
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from fixtures.seed_library import seed_minimal_library


def seed(lib):
    seed_minimal_library(lib)
    with closing(sqlite3.connect(lib / "library.db")) as db, db:
        db.execute("INSERT INTO frameworks(name) VALUES ('另一个框架')")
        db.execute("INSERT INTO slots(framework_id, name, position) VALUES (1, '结尾', 1)")
        db.execute("UPDATE candidates SET slot_id=2, trim_in=0.25, trim_out=1.75 WHERE letter='b'")


def exercise(page, port):
    base = f"http://127.0.0.1:{port}"
    url = base + "/api/frameworks/1"
    errors, writes = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: writes.append((r.method, r.url)) if
            r.method != "GET" and "/api/frameworks" in r.url else None)

    def detail(fid):
        response = page.request.get(f"{base}/api/frameworks/{fid}")
        assert response.ok, response.text()
        return response.json()["data"]

    original, other = detail(1), detail(2)
    assert original["note"] and original["slots"][1]["candidates"][0]["trim_in"] == 0.25
    page.goto(base + "/?frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    fw = page.locator("[data-page=fw]")
    title = fw.locator(".prod-header strong")
    rename = fw.get_by_role("button", name=re.compile("^重命名(框架)?$"))
    dialog = page.locator('[aria-labelledby="name-title"]')
    field = dialog.locator("#name-input")
    confirm = dialog.locator(".btn-primary")
    task = page.locator(".rail [aria-label='任务后台']")
    task_names = page.locator(".config-col .fw-row .fw-name")
    wide = page.locator(".ratio-card", has_text="16:9")
    portrait = page.locator(".ratio-card", has_text="9:16")

    def select(name):
        page.locator(".rail [aria-label='框架库']").click()
        page.locator("#sidePanel").get_by_text(name, exact=True).click()
        expect(title).to_have_text(name)

    # 已填条数和手选画幅应跟随原框架 ID，不应因名称改变而重置。
    task.click()
    expect(task_names).to_have_text([other["name"], original["name"]])
    page.locator(".fw-row", has_text=original["name"]).locator(".stepper input").fill("3")
    page.locator(".fw-row", has_text=original["name"]).locator(".stepper input").press("Tab")
    wide.click()
    portrait.click()
    select(original["name"])
    slot = page.locator('.slot-side[data-slot-id="2"]')
    slot.click()
    candidate = fw.locator(".cand", has_text="fixture-clip-2")
    candidate.locator(".cname").click()
    expect(candidate).to_have_attribute("aria-pressed", "true")

    row = page.locator("#sidePanel .side-item").filter(has_text=original["name"])
    row.dblclick()
    expect(field).to_have_value(original["name"])
    field.press("Enter")
    expect(dialog).to_be_hidden()
    expect(candidate).to_have_attribute("aria-pressed", "true")
    row.press("F2")
    expect(field).to_have_value(original["name"])
    field.press("Escape")
    expect(dialog).to_be_hidden()
    slot.press("F2")
    expect(dialog.locator("#name-title")).to_have_text("重命名槽位")
    field.press("Escape")
    expect(dialog).to_be_hidden()
    if folder := os.getenv("WAMX_RENAME_SHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(folder) / "框架库.png")
    rename.click()
    expect(field).to_have_value(original["name"])
    expect(dialog.locator("#name-title")).to_have_text("重命名框架")
    expect(field).to_be_focused()
    if folder:
        page.screenshot(path=Path(folder) / "重命名框架.png", animations="disabled")
    field.fill("   ")
    expect(confirm).to_be_disabled()
    field.press("Enter")
    expect(dialog.get_by_role("alert")).to_contain_text("不能为空")
    field.fill("取消这次修改")
    dialog.get_by_role("button", name="取消").click()
    expect(dialog).to_be_hidden()
    assert not writes and detail(1) == original

    def fail_patch(route):
        if route.request.method == "PATCH":
            route.fulfill(status=409, json={"detail": "模拟冲突，修改未保存"})
        else:
            route.continue_()

    page.route(url, fail_patch)
    rename.click()
    field.fill("失败的改名")
    confirm.click()
    expect(page.get_by_text("模拟冲突，修改未保存", exact=False).first).to_be_visible()
    expect(title).to_have_text(original["name"])
    assert writes == [("PATCH", url)] and detail(1) == original
    page.unroute(url, fail_patch)
    if dialog.is_visible():
        page.keyboard.press("Escape")

    name = "新框架 & <夏季> · " + "镜头组" * 14 + " 末尾"
    rename.click()
    expect(field).to_have_value(original["name"])
    original["note"] = "编辑期间更新的备注"
    assert page.request.patch(url, data={"name": original["name"], "note": original["note"]}).ok
    field.fill("  " + name + "  ")
    with page.expect_response(lambda r: r.url == url and r.request.method == "PATCH") as saved:
        field.press("Enter")
    assert saved.value.ok and saved.value.request.post_data_json["name"] == name
    expect(title).to_have_text(name)
    expect(page.locator("#sidePanel").get_by_text(name, exact=True)).to_be_visible()
    expect(slot).to_have_attribute("aria-pressed", "true")
    expect(candidate).to_have_attribute("aria-pressed", "true")
    expect(candidate.locator(".ctrim")).to_be_visible()
    expect(rename).to_be_in_viewport()
    assert fw.locator(".prod-header").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert detail(1) == {**original, "name": name} and detail(2) == other

    task.click()
    expect(task_names).to_have_text([other["name"], name])
    expect(page.locator(".fw-row", has_text=name).locator(".stepper input")).to_have_value("3")
    expect(wide).to_have_attribute("aria-pressed", "true")
    expect(portrait).to_have_attribute("aria-pressed", "false")
    page.reload()
    page.locator("#splash").wait_for(state="hidden")
    select(name)
    rename.click()
    expect(field).to_have_value(name)
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    rename.click()
    field.fill("不能覆盖另一处已保存的名称")
    assert page.request.patch(url, data={"name": "其他窗口的新名称", "note": original["note"]}).ok
    confirm.click()
    expect(title).to_have_text("其他窗口的新名称")
    assert detail(1) == {**original, "name": "其他窗口的新名称"}
    assert writes == [("PATCH", url)] * 2 and not errors, (writes, errors)
    # 在实际 PATCH 到达前，通过另一客户端改动名称或备注。
    for conflict in (True, False):
        previous = detail(1)
        newer = "并发窗口先保存" if conflict else previous["name"]
        note = "新备注 " + str(conflict)

        def race(route):
            if route.request.method == "PATCH":
                assert route.request.post_data_json["expected_name"] == previous["name"]
                assert page.request.patch(url, data={"name": newer, "note": note}).ok
            route.continue_()

        page.route(url, race)
        rename.click()
        field.fill("本窗口的新名称")
        with page.expect_response(lambda r: r.url == url and r.request.method == "PATCH") as reply:
            confirm.click()
        assert reply.value.status == (409 if conflict else 200)
        actual = newer if conflict else "本窗口的新名称"
        expect(title).to_have_text(actual)
        assert detail(1) == {**previous, "name": actual, "note": note}
        page.unroute(url, race)
    assert not errors, errors
    print("PASS 读取和保存之间并发改名返回 409，单改备注不被覆盖")
    print("PASS 框架改名、双击及 F2、空白与取消、冲突重试、小窗长名、刷新持久化、备注与候选及任务草稿保留")


def main():
    with TemporaryDirectory(prefix="wamx-fw-rename-") as temp:
        root = server.CACHE = Path(temp).resolve()
        lib = root / "library"
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        seed(lib)
        port = server.free_port()
        proc = server.start_server(lib, port)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    exercise(browser.new_page(viewport={"width": 1024, "height": 700},
                                              reduced_motion="reduce"), port)
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
