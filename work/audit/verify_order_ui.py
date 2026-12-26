"""G3 真实持久化、失败回滚与分组勾选回归。隔离 HTTP 服务和合成素材。"""
import hashlib
import os
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from fixtures.seed_library import seed_minimal_library
import verify_p0_task_status as server


VM = "document.querySelector('#app')._vnode.component.proxy"
LISTS = {
    "folder": ("素材库", "/api/folders/reorder", "SELECT id FROM folders ORDER BY sort_order"),
    "media-tag": ("素材库", "/api/tags/reorder", "SELECT id FROM tags WHERE scope='media' ORDER BY sort_order"),
    "music-tag": ("音乐库", "/api/tags/reorder", "SELECT id FROM tags WHERE scope='music' ORDER BY sort_order"),
    "fw-slot": ("框架库", "/api/frameworks/1/slots/reorder",
                "SELECT id FROM slots WHERE framework_id=1 ORDER BY position"),
}


def seed(lib):
    seed_minimal_library(lib)
    with closing(sqlite3.connect(lib / "library.db")) as db, db:
        for n in range(3):
            db.execute("INSERT INTO folders(name,sort_order) VALUES(?,?)", (f"文件夹 {n}", n))
            for scope in ("media", "music"):
                db.execute("INSERT INTO tags(name,scope,sort_order) VALUES(?,?,?)", (f"标签 {n}", scope, n))
            if n:
                db.execute("INSERT INTO slots(framework_id,name,position) VALUES(1,?,?)", (f"槽位 {n}", n))
        db.execute("UPDATE media SET folder_id=1 WHERE id=1")
        db.execute("INSERT INTO media_tags VALUES(1,1)")
        db.execute("UPDATE candidates SET trim_in=0.1, trim_out=1.6 WHERE id=1")
        for n in range(3, 6):
            video = lib / "media" / f"样片{n}.mp4"
            shutil.copyfile(lib / "media" / "fixture-clip-1.mp4", video)
            db.execute("""INSERT INTO media(name,abs_path,kind,duration,width,height,fps,has_audio,size_bytes,ratio,thumb,status)
                       SELECT ?,?,kind,duration,width,height,fps,has_audio,size_bytes,ratio,thumb,status FROM media WHERE id=1""",
                       (video.stem, str(video)))
        db.execute("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES(1,3,'',2),(1,4,'c',3)")


def exercise(page, base, lib):
    writes, errors = [], []
    page.set_default_timeout(8000)
    page.on("request", lambda r: writes.append(r) if r.method in ("POST", "PATCH", "DELETE") else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""localStorage.setItem("wamx-nav","rail"); localStorage.setItem("wamx-side","open");
        localStorage.setItem("wamx-theme","dark"); localStorage.setItem("wamx-motion","reduce");""")

    def shot(name):
        if path := os.getenv("WAMX_ORDER_SHOTS"):
            Path(path).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=Path(path) / f"{name}.png", animations="disabled")

    def wait(expr):
        page.wait_for_function(f"() => {{const v={VM};return {expr};}}")

    def sql(stmt):
        with closing(sqlite3.connect(lib / "library.db")) as db:
            return db.execute(stmt).fetchall()

    def data():
        return (sql("SELECT id,abs_path,folder_id FROM media ORDER BY id"),
                sql("SELECT media_id,tag_id FROM media_tags"), sql("SELECT * FROM candidates ORDER BY id"),
                {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (lib / "media").iterdir()})

    def db_order(key):
        return [r[0] for r in sql(LISTS[key][2])]

    def ui_order(key):
        return rows(key).evaluate_all("els=>els.map(el=>Number(el.dataset.snapId))")

    def rows(key):
        return page.locator(f'#sidePanel [data-snap-list="{key}"]')

    def row(key, mid):
        return page.locator(f'#sidePanel [data-snap-list="{key}"][data-snap-id="{mid}"]')

    def navigate(key):
        page.locator(f'.rail [aria-label="{LISTS[key][0]}"]').click()
        expect(rows(key)).to_have_count(3)

    def post_count():
        return len([r for r in writes if r.url.endswith("/reorder")])

    def stale_refresh(key):
        # 调用与投递完成相同的刷新方法，暂扣真实 GET 回包。交错两次 Alt+↓，恢复原顺序。
        url = base + {"folder": "/api/folders", "media-tag": "/api/tags",
                      "music-tag": "/api/tags?scope=music"}[key]
        refresh = "refreshMusic" if key == "music-tag" else "refreshIngest"
        endpoint = base + LISTS[key][1]

        def capture(route):
            if route.request.url in held:
                route.continue_()
            else:
                held[route.request.url] = route

        def pending(address):
            for _ in range(200):
                if address in held:
                    return held[address]
                page.wait_for_timeout(20)
            raise AssertionError(f"未拦截到 {address}")

        matching = re.compile(f"^({re.escape(url)}|{re.escape(endpoint)})$")
        page.route(matching, capture)
        for old_first in (True, False):
            held = {}
            a, b, c = original = db_order(key)
            count = post_count()
            page.evaluate(f"() => {{ window.pendingSidebarRefresh = {VM}.{refresh}(); }}")
            old = pending(url)
            response = old.fetch()
            assert response.ok and [r["id"] for r in response.json()["data"]] == original

            def release_old():
                old.fulfill(response=response)
                page.evaluate(f"async () => {{await window.pendingSidebarRefresh; await {VM}.$nextTick();}}")

            row(key, a).press("Alt+ArrowDown")
            post = pending(endpoint)
            assert post.request.post_data_json == {"expected": original, "ids": [b, a, c]}
            assert ui_order(key) == [b, a, c] and db_order(key) == original
            if old_first:
                release_old()
            with page.expect_response(url) as fresh:
                post.continue_()
            wait("!v.uiSortBusy")
            assert fresh.value.ok and [r["id"] for r in fresh.value.json()["data"]] == [b, a, c]
            if not old_first:
                release_old()
            assert post_count() == count + 1
            assert ui_order(key) == db_order(key) == [b, a, c], (key, old_first, ui_order(key))
            expect(row(key, a)).to_be_focused()
        page.unroute(matching, capture)
        print("PASS G3-12", key, "投递旧 GET 在排序提交前/新 GET 后返回，均保持新顺序、焦点及单次写入")

    def drag(key, src, dst, after, cancel=False):
        start, end = row(key, src), row(key, dst)
        start.scroll_into_view_if_needed()
        dt = page.evaluate_handle("() => new DataTransfer()")
        try:
            start.dispatch_event("dragstart", {"dataTransfer": dt})
            expect(start).to_have_class(re.compile("ui-snap-dragging"))
            end.scroll_into_view_if_needed()
            box = end.bounding_box()
            args = {"dataTransfer": dt, "clientY": box["y"] + box["height"] * (.85 if after else .15)}
            end.dispatch_event("dragover", args)
            expect(end).to_have_class(re.compile("ui-snap-after" if after else "ui-snap-before"))
            if cancel:
                assert page.evaluate("!!window.__WAMX_INTERNAL_DRAG")
                shot("G3-" + key)
                page.keyboard.press("Escape")
                wait("!v.uiSortDrag && !v.uiSortOver && !window.__WAMX_INTERNAL_DRAG")
            else:
                end.dispatch_event("drop", args)
            start.dispatch_event("dragend", {"dataTransfer": dt})
            wait("!v.uiSortDrag && !v.uiSortOver && !window.__WAMX_INTERNAL_DRAG && !v.uiSortBusy")
        finally:
            dt.dispose()

    def sort(key):
        navigate(key)
        a, b, c = original = db_order(key)
        assert ui_order(key) == original
        endpoint = base + LISTS[key][1]
        count = post_count()
        drag(key, a, b, False)
        drag(key, a, c, True, cancel=True)
        row(key, a).press("Alt+ArrowUp")
        assert post_count() == count and ui_order(key) == db_order(key) == original

        with page.expect_response(endpoint) as reply:
            drag(key, a, c, True)
        assert reply.value.ok and reply.value.request.post_data_json == {"ids": [b, c, a], "expected": original}
        assert post_count() == count + 1 and ui_order(key) == db_order(key) == [b, c, a]
        with page.expect_response(endpoint) as reply:
            row(key, b).press("Alt+ArrowDown")
        wait("!v.uiSortBusy")
        expect(row(key, b)).to_be_focused()
        assert reply.value.ok and post_count() == count + 2
        assert ui_order(key) == db_order(key) == [c, b, a]

        for mouse in (False, True):
            page.evaluate(f"() => {VM}.bcClearReceipt()")
            page.route(endpoint, lambda r: r.fulfill(status=409, json={"detail": "模拟排序保存失败"}), times=1)
            with page.expect_response(endpoint) as denied:
                if mouse:
                    drag(key, a, c, False)
                else:
                    row(key, b).press("Alt+ArrowUp")
            wait("!v.uiSortBusy")
            assert denied.value.status == 409 and ui_order(key) == db_order(key) == [c, b, a]
            if not mouse:
                expect(row(key, b)).to_be_focused()
            assert page.evaluate(f"() => {VM}.bcReceipt?.kind !== 'ok'")
        assert post_count() == count + 4
        # 真实 API 拒绝先前列表上的更改及重复编号，无权覆盖刚保存的排序。
        stale = page.request.post(endpoint, data={"expected": original, "ids": [b, a, c]})
        assert stale.status == 409 and db_order(key) == [c, b, a], stale.text()
        duplicate = page.request.post(endpoint, data={"expected": [c, b, a], "ids": [a, b, b]})
        assert duplicate.status == 400 and db_order(key) == [c, b, a], duplicate.text()
        if key != "fw-slot":
            row(key, b).click(button="right")
            expect(page.locator(".row-menu-pop")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator(".row-menu-pop")).to_have_count(0)
        row(key, b).press("F2")
        expect(page.locator("#name-input")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator("#name-input")).not_to_be_visible()
        print("PASS G3-12", key, original, "→", db_order(key),
              "原位/边界/取消 0 写，拖放和键盘各 1 写，失败各 1 次恢复，过期 409、重复 400，F2 焦点正常")

    baseline = data()
    page.goto(base + "/?frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    for key in LISTS:
        sort(key)
        if key != "fw-slot":
            stale_refresh(key)
    assert data() == baseline
    assert not [r.url for r in writes if "/api/upload" in r.url]
    page.reload()
    page.locator("#splash").wait_for(state="hidden")
    for key in LISTS:
        navigate(key)
        assert ui_order(key) == db_order(key)
    print("PASS G3-12 重开四处与 SQLite 一致，素材路径、文件、归属、候选裁点与组别未变化，未触发投递")

    slot = row("fw-slot", 1)
    slot.click()
    fw = page.locator("[data-page=fw]")
    tabs = fw.locator(".cand-tabs [role=tab]")
    cards = fw.locator(".cand-grid .cand")
    bar = fw.locator(".cand-bar")
    expect(tabs).to_have_count(4)
    expect(tabs.locator(".n")).to_have_text(["1"] * 4)

    def tab(letter):
        return fw.locator(f'.cand-tabs [data-tab-key="{letter}"]')

    def check_line(letter):
        expect(tab(letter)).to_have_attribute("aria-selected", "true")
        page.wait_for_function("""() => {
          const active = document.querySelector('.cand-tabs [aria-selected=true]').getBoundingClientRect();
          const lines = document.querySelectorAll('.cand-tabs .ui-ul-bar');
          const bar = lines[0].getBoundingClientRect();
          return lines.length === 1 && bar.width > 0 && Math.abs(active.left-bar.left)<1.1 &&
                 Math.abs(active.width-bar.width)<1.1;
        }""")

    widths = tabs.evaluate_all("els=>els.map(el=>el.offsetWidth)")
    tab("a").click()
    cards.first.locator(".cname").click()
    expect(cards.first).to_have_attribute("aria-pressed", "true")
    for key in ("b", "c", "", "a"):
        tab(key).click()
        expect(cards.first).to_have_attribute("aria-pressed", "true" if key == "a" else "false")
        if key != "a":
            expect(bar).not_to_have_class(re.compile(r"\bshow\b"))
    check_line("a")
    tab("a").press("ArrowRight")
    check_line("b")
    expect(tab("b")).to_be_focused()
    cards.first.locator(".cname").click()
    expect(bar).to_contain_text("已选 1 个")
    tab("b").press("End")
    check_line("c")
    tab("c").press("Home")
    check_line("")
    tab("").press("ArrowLeft")
    check_line("c")
    tabs.evaluate_all("""els=>{for(const n of [1,2,3,1]) els[n].click()}""")
    check_line("a")
    assert widths == tabs.evaluate_all("els=>els.map(el=>el.offsetWidth)")
    expect(cards.first).to_have_attribute("aria-pressed", "true")
    assert data() == baseline
    shot("G3-候选分组")
    page.set_viewport_size({"width": 1366, "height": 800})
    page.evaluate("document.documentElement.dataset.theme='light'")
    tab("a").press("ArrowRight")
    check_line("b")
    expect(cards.first).to_have_attribute("aria-pressed", "true")
    expect(bar).to_contain_text("已选 1 个")
    assert data() == baseline
    print("PASS G3-13 未分配和 A/B/C 快速切换，键盘首尾、焦点、单条下划线、宽度、计数和各组勾选恢复")
    before = len(writes)
    bar.get_by_text("c 组", exact=True).click()
    wait("v.fwSlot.candidates.find(c=>c.id===2).letter==='c'")
    assert [urlsplit(r.url).path for r in writes[before:] if r.method == "PATCH"] == ["/api/candidates/2"]
    assert sql("SELECT id,letter FROM candidates ORDER BY id") == [(1, "a"), (2, "c"), (3, ""), (4, "c")]
    fw.get_by_role("button", name="添加候选", exact=True).first.click()
    picker = page.locator('[aria-labelledby="picker-title"]')
    picker.locator(".pick-item", has_text="样片5").click()
    expect(picker.locator(".modal-foot")).to_contain_text("未分配")
    picker.get_by_role("button", name="添加为候选").click()
    expect(picker).to_have_count(0)
    wait("v.fwTab==='' && v.fwGroupCands.length===2")
    assert sql("SELECT letter FROM candidates WHERE media_id=5") == [("",)]
    assert not errors, errors
    print("PASS G3-13 隐藏组不参与批量操作，普通新增显示并写入未分配，无页面异常")


def main():
    with TemporaryDirectory(prefix="wamx-order-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="", WAMX_DATA_ROOT=str(root / "home"),
                          QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root / "out"))
        seed(lib)
        port = server.free_port()
        proc = server.start_server(lib, port)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1024, "height": 700},
                                            reduced_motion="reduce", device_scale_factor=2)
                    exercise(page, f"http://127.0.0.1:{port}", lib)
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
