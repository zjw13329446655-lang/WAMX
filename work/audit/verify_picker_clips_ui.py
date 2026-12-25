"""0.9.12 选材分页、分槽标记、筛选与主动再加。真实服务，独立合成库。"""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from fixtures.seed_library import seed_minimal_library

SHOTS = Path(os.getenv("EVIDENCE", server.ROOT/"work/ui-shots/picker"))


def seed(lib):
    seed_minimal_library(lib)
    with closing(sqlite3.connect(lib/"library.db")) as c, c:
        c.execute("UPDATE frameworks SET name='咖啡新品 · 夏季上新'")
        c.execute("UPDATE slots SET name='开场'")
        c.execute("UPDATE media SET name='意式浓缩 · 原片' WHERE id=1")
        c.execute("UPDATE media SET name='拉花 · 新品特写' WHERE id=2")
        c.execute("DELETE FROM candidates WHERE media_id=2")
        for i in range(121):
            mid = c.execute("INSERT INTO media(name,abs_path,kind,thumb,status,width,height,ratio,duration) "
                            "SELECT ?,?,kind,thumb,status,width,height,ratio,duration FROM media WHERE id=1",
                            (f"门店场景 · 镜头 {i+1:03}",str(lib/f"素材 {i+1}.mp4"))).lastrowid
            target = lib/f"素材 {i+1}.mp4"
            target.write_bytes((lib/"media/fixture-clip-1.mp4").read_bytes())
            if i:
                c.execute("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES(1,?,?,?)",
                          (mid,["a","b","c",""][i%4],i))
        c.execute("INSERT INTO slots(name,framework_id,position) VALUES('中场',1,2)")


def run(page,port):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(15000)
    page.goto(f"http://127.0.0.1:{port}/?frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    page.locator(".rail [aria-label='框架库']").click()
    page.locator('[data-slot="1"] button').first.click()
    def open_picker():
        page.get_by_role("button",name="添加候选",exact=True).first.click()
        expect(page.locator("#picker-title")).to_contain_text("开场")
    open_picker()
    grid=page.locator(".picker-grid")
    bar=page.locator(".picker-status").first
    footer=page.locator('[aria-labelledby="picker-title"] .modal-foot')
    expect(bar).to_contain_text("未添加 2")
    expect(grid.locator(".p-added")).to_have_count(60)
    expect(grid.locator(".p-check svg:visible")).to_have_count(0)
    grid.locator(".pick-item").first.focus()
    page.keyboard.press("Enter")
    expect(footer).to_contain_text("本次已选 0")
    page.get_by_role("button",name="再加一份").click()
    expect(footer).to_contain_text("含主动再加 1")
    for w,h in [(1024,700),(1366,768)]:
        page.set_viewport_size({"width":w,"height":h})
        for theme in ["light","dark"]:
            page.evaluate("t=>document.documentElement.dataset.theme=t",theme)
            assert footer.evaluate("el=>el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().bottom<=innerHeight")
            page.screenshot(path=SHOTS/f"picker-{w}-{theme}.png")
    for n in [120,123]:
        grid.get_by_text("加载更多").click()
        expect(grid.locator(".pick-item")).to_have_count(n)
    target=grid.locator(".pick-item",has_text="镜头 001")
    target.click()
    expect(footer).to_contain_text("本次已选 2")
    bar.get_by_text("未添加 2").click()
    expect(grid.locator(".pick-item")).to_have_count(2)
    expect(target).to_have_attribute("aria-pressed","true")
    bar.get_by_text("查看已选").click()
    page.locator(".picker-tray button").first.click()
    expect(footer).to_contain_text("含主动再加 0")
    page.route("**/api/media?**",lambda r:r.fulfill(status=500,json={"detail":"读取失败"}),times=1)
    bar.get_by_text("已添加 121",exact=True).click()
    expect(page.locator(".picker-status[role=alert]")).to_contain_text("读取失败")
    page.get_by_role("button",name="重试",exact=True).click()
    expect(grid.locator(".pick-item")).to_have_count(60)
    # 挂起「未添加」，待「全部」已更新后再释放旧响应。
    held=[]
    def hold(route):
        if parse_qs(urlparse(route.request.url).query).get("added")==["fresh"]:
            held.append(route)
        else:
            route.continue_()
    page.route("**/api/media?**",hold)
    with page.expect_request("**/api/media?*added=fresh*"):
        bar.get_by_text("未添加 2").click()
    bar.get_by_text("全部 123").click()
    expect(grid.locator(".pick-item")).to_have_count(60)
    assert held
    with page.expect_response("**/api/media?*added=fresh*"):
        held[0].continue_()
    page.unroute("**/api/media?**",hold)
    expect(bar).to_contain_text("60 / 123")
    grid.locator(".pick-item").first.click()
    page.get_by_role("button",name="再加一份").click()
    with page.expect_response("**/api/slots/1/candidates") as r:
        footer.get_by_text("添加为候选").click()
    assert r.value.json()["data"]["added"]==2
    expect(footer).to_have_count(0)
    open_picker()
    expect(bar).to_contain_text("未添加 1")
    expect(footer).to_contain_text("本次已选 0")
    grid.locator(".pick-item").first.click()
    expect(page.locator(".picker-inspect")).to_contain_text("2 份")
    page.keyboard.press("Escape")
    assert not errors,errors
    print("PASS T01–03 跨页、121、键盘、主动再加、计数、勾选清单、错误重试、过期响应和明暗小窗")


if __name__=="__main__":
    SHOTS.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temp:
        server.CACHE=Path(temp).resolve()
        lib=server.CACHE/"library"
        os.environ.update(QCMIX_DATA_ROOT=str(server.CACHE / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(server.CACHE / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        seed(lib)
        port=server.free_port()
        proc=server.start_server(lib,port)
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch()
                page=browser.new_page(reduced_motion="reduce")
                try:
                    run(page,port)
                except Exception:
                    page.screenshot(path=SHOTS/"picker-fail.png")
                    raise
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(10)
