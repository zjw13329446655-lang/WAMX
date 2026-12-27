"""D01–D10 投递交互。Chromium 合成 DOM 拖放，使用隔离的真实 HTTP 服务及数据库。"""
import base64
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

import verify_p0_import as server
import verify_p0_task_status as tasks

VM = "document.querySelector('#app')._vnode.component.proxy"
UPLOAD = re.compile(r"/api/upload\?")
MEDIA = re.compile(r"/api/media\?")


def exercise(p, lib, base, video_a, video_b):
    posts, checks, errors = [], [], []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("request", lambda r: posts.append(parse_qs(urlsplit(r.url).query)) if UPLOAD.search(r.url)
         else checks.append(r.url) if "/api/upload/status?" in r.url else None)
    p.set_default_timeout(10000)
    for endpoint, name in (("tags", "冬日"), ("tags", "夏日"), ("folders", "项目资料")):
        assert p.request.post(base + "/api/" + endpoint, data={"name": name}).ok

    def rows(sql):
        with closing(sqlite3.connect(lib / "library.db")) as conn:
            return conn.execute(sql).fetchall()

    def shot(name):
        if path := os.getenv("WAMX_DROP_SHOTS"):
            Path(path).mkdir(exist_ok=True, parents=True)
            p.screenshot(path=Path(path) / f"{name}.png", animations="disabled")

    def wait(expr):
        p.wait_for_function(f"() => {{const v = {VM}; return {expr};}}")

    def status(state):
        wait(f"v.uiIngest.status === '{state}' && !v.uiIngest.busy && !v.loading")

    def side(name):
        p.locator("#sidePanel").get_by_text(name, exact=True).click()
        wait("!v.loading")

    def close():
        panel.get_by_role("button", name="关闭", exact=True).click()
        expect(panel).to_have_count(0)

    def drag(*events, files="a", internal=False):
        # 使用实际 File / DataTransfer 对象。系统目录元信息和内部拖动标记由脚本注入。
        body.evaluate("""(el, {events, files, internal}) => {
          const dt = new DataTransfer();
          for (const key of files) {
            if (key === 't') { dt.setData('text/plain', '仅文本'); continue; }
            const bytes = Uint8Array.from(atob(window._videos[key] || 'YWJj'), c=>c.charCodeAt(0));
            const isDir = key === 'd', audio = key === 'm';
            dt.items.add(new File([bytes], isDir ? '目录' : audio ? '音乐.mp3' : '同名 视频.mp4',
              {type: isDir ? '' : audio ? 'audio/mpeg' : 'video/mp4'}));
          }
          const entry = DataTransferItem.prototype.webkitGetAsEntry;
          if (files.includes('d')) DataTransferItem.prototype.webkitGetAsEntry = function() {
            return this.getAsFile()?.name === '目录' ? {name:'目录',isDirectory:true} : entry?.call(this);
          };
          const box = el.getBoundingClientRect(), prev = window.__WAMX_INTERNAL_DRAG;
          if (internal) window.__WAMX_INTERNAL_DRAG = true;
          try {
            for (const name of events) {
              if (name === 'native') {
                window.dispatchEvent(new CustomEvent('tauri://drag-drop',{detail:{paths:['ignored.mp4']}}));
                continue;
              }
              const child = name === 'child';
              el.dispatchEvent(new DragEvent(child ? 'dragleave' : name, {
                bubbles:true,cancelable:true,dataTransfer:dt,clientX:box.x+32,clientY:box.y+32,
                relatedTarget:child ? el.querySelector('.card') : null
              }));
            }
          } finally {
            if (internal) window.__WAMX_INTERNAL_DRAG = prev;
            if (files.includes('d')) DataTransferItem.prototype.webkitGetAsEntry = entry;
          }
        }""", dict(events=events, files=files, internal=internal))

    def open_lib():
        tasks.open_fixture_page(p, base)
        p.locator("#splash").wait_for(state="hidden")
        wait("!v.loading && v.tags.length===2 && v.folders.length===1")
        p.evaluate("videos => window._videos = videos", {
            key: base64.b64encode(path.read_bytes()).decode() for key, path in zip("ab", (video_a, video_b))
        })

    p.add_init_script("""localStorage.setItem('wamx-nav','rail');localStorage.setItem('wamx-side','open');
                          localStorage.setItem('wamx-motion','reduce');localStorage.setItem('wamx-theme','dark');""")
    body = p.locator(".lib-sheet .content-body")
    zone, cards = body.locator(".ui-dropzone"), body.locator(".media-collection .card")
    overlay, panel = body.locator(".ui-ingest-overlay-card"), p.locator(".ui-ingest-panel")
    rail = p.locator(".rail")
    open_lib()
    expect(zone).to_be_visible()
    shot("D09-空库")
    with p.expect_file_chooser() as pending:
        p.locator(".lib-import .ui-split-caret").click()
        p.locator(".lib-popup button", has_text="导入片段").click()
    pending.value.set_files([])
    side("项目资料")
    expect(zone).to_contain_text("项目资料")
    with p.expect_file_chooser() as pending:
        zone.locator(".btn-primary").press("Enter")
    # 文件选择器已经打开，模拟此时导航和导入类型被改变。
    side("全部素材")
    p.evaluate(f"() => {{ {VM}.importKind='video'; }}")
    pending.value.set_files([video_a])
    status("done")
    assert len(posts) == 1 and posts[-1]["kind"] == ["clip"] and posts[-1]["folder"] == ["1"], posts
    assert rows("SELECT kind,folder_id FROM media") == [("clip", 1)]
    close()
    expect(cards).to_have_count(1)
    expect(zone).to_have_count(0)
    print("PASS D01/D09/D10 取消选择、键盘点选空文件夹、锁定片段和去向，纯片段库无空库误判")

    side("冬日")
    expect(zone).to_contain_text("冬日")
    # 暂持 SQLite 写锁，确保 HTTP 已上传完但服务端未提交。
    with closing(sqlite3.connect(lib / "library.db")) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        drag("dragenter", "dragover", "native", "drop", "drop", files="axb")
        wait("v.uiIngest.status==='processing' && v.uiIngest.busy")
        side("夏日")
        drag("drop")
        assert len(posts) == 2 and posts[-1]["tag_id"] == ["1"], posts
        assert rows("SELECT COUNT(*) FROM media_tags") == [(0,)]
        blocker.rollback()
    status("partial")
    expect(panel.locator(".is-ok")).to_have_count(2)
    expect(panel.locator(".is-err")).to_have_count(1)
    expect(panel).to_contain_text("冬日")
    expect(zone).to_contain_text("夏日")
    assert zone.evaluate("""el => {
        const buttons = el.querySelector('.lib-empty-actions').getBoundingClientRect();
        return buttons.bottom <= document.querySelector('.ui-ingest-panel').getBoundingClientRect().top;
    }"""), "结果面板遮挡了投递按钮"
    shot("D02-切换标签后同名混投")
    assert rows("SELECT tag_id,COUNT(*) FROM media_tags GROUP BY tag_id") == [(1, 2)]
    with p.expect_response(UPLOAD) as retry:
        panel.get_by_role("button", name=re.compile("重试失败项")).click()
    assert retry.value.json()["data"]["total"] == 1 and posts[-1]["tag_id"] == ["1"]
    wait("!v.uiIngest.busy")
    assert rows("SELECT COUNT(*) FROM media") == [(3,)]
    close()
    print("PASS D02/D07 2 好 1 坏同名，切夏日后冬日仍为 2，DOM 连放、忙中重入及模拟原生事件共 1 POST，重试仅 1 项")

    open_lib()
    side("冬日")
    expect(cards).to_have_count(2)
    side("项目资料")
    expect(zone).to_have_count(0)
    before = len(posts)
    drag("drop")
    status("ambiguous")
    panel.locator(".ui-ingest-choice").get_by_text("取消", exact=True).click()
    expect(panel).to_have_count(0)
    assert len(posts) == before
    drag("drop")
    panel.locator(".ui-ingest-choice").get_by_text(re.compile("^归入文件夹")).click()
    status("done")
    assert posts[-1]["folder"] == ["1"] and "tag_id" not in posts[-1]
    close()
    side("全部素材")
    expect(cards).to_have_count(4)
    print("PASS D03/D04 重开、双目标取消零写入、显式单目标、主动再次导入同一文件")

    before = len(posts)
    drag("drop", files="d")
    expect(panel).to_contain_text("扫描文件夹")
    close()
    drag("dragenter", "drop", files="t")
    drag("dragenter", "drop", internal=True)
    rail.locator("[aria-label=设置]").click()
    drag("dragenter", "drop")
    p.keyboard.press("Escape")
    wait("!v.settingsOpen")
    assert len(posts) == before
    for w, h, theme, view in ((1024, 700, "dark", "列表视图"), (1366, 800, "light", "网格视图")):
        p.set_viewport_size({"width": w, "height": h})
        p.evaluate("theme=>document.documentElement.dataset.theme=theme", theme)
        p.locator(f".lib-switch [aria-label={view}]").click()
        cards.first.click()
        expect(cards.first).to_have_class(re.compile(r"\bsel\b"))
        box = cards.first.bounding_box()
        drag("dragenter", "dragover", "child")
        expect(overlay).to_be_visible()
        assert box == cards.first.bounding_box(), (box, cards.first.bounding_box())
        shot(f"D10-{w}-{theme}")
        drag("dragleave")
        expect(overlay).to_have_count(0)
        drag("dragenter")
        p.keyboard.press("Escape")
        expect(overlay).to_have_count(0)
        drag("dragenter")
        p.evaluate("() => window.dispatchEvent(new Event('blur'))")
        expect(overlay).to_have_count(0)
        p.keyboard.press("Escape")
    drag("dragenter")
    rail.locator("[aria-label=音乐库]").click()
    expect(overlay).to_have_count(0)
    drag("drop", files="m")
    rail.locator("[aria-label=素材库]").click()
    wait("!v.loading")
    assert len(posts) == before
    print("PASS D06/D08/D10 目录提示、文本、内部拖动、弹窗、切页、音乐、悬停跨子节点、移出/Esc/失焦零写入，1024 暗列表/1366 亮网格减少动效无挤动")

    side("冬日")
    search = p.get_by_role("searchbox", name="搜索素材或标签")
    search.fill("无此素材")
    search.press("Enter")
    filters = body.locator(".ui-nde-chip")
    expect(filters).to_have_count(2)
    expect(zone).to_have_count(0)
    filters.filter(has_text="冬日").click()
    expect(filters).to_have_count(1)
    expect(search).to_have_value("无此素材")
    p.route(MEDIA, lambda r: r.fulfill(status=503, json={"detail": "模拟读取失败"}), times=1)
    side("全部素材")
    expect(body.locator(".error-banner")).to_be_visible()
    expect(zone).to_have_count(0)
    drag("drop")
    assert len(posts) == before
    body.locator(".error-banner button").click()
    expect(cards).to_have_count(4)
    held = []

    def hold(route):
        held.append(route)

    p.route(MEDIA, hold, times=1)
    side_summer = p.locator("#sidePanel").get_by_text("夏日", exact=True)
    side_summer.click()
    wait("v.loading")
    expect(zone).to_have_count(0)
    side("全部素材")
    expect(cards).to_have_count(4)
    route = held[0]
    response = route.fetch()
    assert response.json()["data"]["total"] == 0
    route.fulfill(response=response)
    wait("!v.loading && v.total===4")
    expect(zone).to_have_count(0)
    print("PASS D09 空筛选、单项撤销、错误重试、加载及迟到零结果不误判空库")

    def lose(route):
        saved = route.fetch()
        assert saved.ok and saved.json()["data"]["status"] == "done"
        route.abort()

    p.route(UPLOAD, lose, times=1)
    drag("drop")
    status("done")
    assert len(checks) == 1 and len(posts) == before + 1, (checks, posts)
    expect(cards).to_have_count(5)
    close()
    p.route(UPLOAD, lambda r: r.abort(), times=1)
    drag("drop")
    status("unknown")
    assert len(checks) >= 2 and len(posts) == before + 2
    expect(panel.get_by_role("button", name=re.compile("重试失败项"))).to_have_count(0)
    panel.get_by_role("button", name="核对结果").click()
    status("unknown")
    assert len(checks) == 3 and len(posts) == before + 2
    assert rows("SELECT COUNT(*) FROM media") == [(5,)]
    print("PASS D05 响应丢失只查回执，未知不重传", "POST", len(posts), "GET", len(checks))
    close()

    before = len(posts)
    search.focus()
    p.route(MEDIA, lambda r: r.fulfill(status=503, json={"detail": "刷新失败"}), times=1)
    drag("drop", files="dma")
    status("partial")
    expect(panel.locator(".is-err")).to_have_count(2)
    expect(panel.locator(".is-ok")).to_have_count(1)
    expect(cards).to_have_count(5)
    panel.get_by_role("button", name=re.compile("重新读取")).click()
    expect(cards).to_have_count(6)
    assert len(posts) == before + 1
    close()
    expect(search).to_be_focused()
    print("PASS D05/D06/D10 目录、音乐及视频混投仅写入 1 条，故障只重读不重传，关闭后焦点返回")

    side("夏日")
    with closing(sqlite3.connect(lib / "library.db")) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        with p.expect_file_chooser() as pending:
            p.locator(".lib-import button").first.click()
        pending.value.set_files([video_b])
        wait("v.uiIngest.busy")
        rail.locator("[aria-label=音乐库]").click()
        blocker.rollback()
    status("done")
    wait("v.nav==='music'")
    assert "tag_id" not in posts[-1] and "folder" not in posts[-1]
    rail.locator("[aria-label=素材库]").click()
    close()
    side("全部素材")
    expect(cards).to_have_count(7)
    print("PASS D01/D08 单标签下普通工具栏保持无目标，导入中切音乐库，完成后导航不被抢走")

    # 用小分页重现边界处的选中卡片被新投递挤出已加载范围的场景。
    p.evaluate(f"async () => {{const v={VM}; v.pageSize=2; await v.loadMedia(); }}")
    expect(cards).to_have_count(2)
    body.locator(".lib-next").click()
    expect(cards).to_have_count(4)
    cards.last.click()
    selected = cards.last.get_attribute("data-id")
    drag("drop")
    status("done")
    assert rows("SELECT COUNT(*) FROM media") == [(8,)]
    expect(body.locator(f'.card.sel[data-id="{selected}"]')).to_have_count(1)
    wait("v.total===8 && v.items.length>=5")
    assert not errors, errors
    print("PASS D09 翻页后底部卡片保持选中，总数与数据库一致，无页面异常")
    close()

    # 最近排序下，头部新增两项会把旧第 2、3 项挤到新第 4、5 项。
    # 暂扣投递后实际刷新回包，再触发翻页。不得以旧 offset=3 越过刷新。
    p.evaluate(f"async () => {{const v={VM}; v.pageSize=3; await v.loadMedia(); }}")
    expect(cards).to_have_count(3)
    cards.last.click()
    selected = cards.last.get_attribute("data-id")
    reads, pending_refresh = [], []

    def delay_refresh(route):
        params = parse_qs(urlsplit(route.request.url).query)
        reads.append((int(params["offset"][0]), int(params["limit"][0])))
        if len(reads) == 1:
            pending_refresh.append(route)
        else:
            route.continue_()

    p.route(MEDIA, delay_refresh)
    before = len(posts)
    with p.expect_request(MEDIA):
        drag("drop", files="ab")
    wait("v.uiIngest.busy && v.uiIngest.status==='done'")
    route, = pending_refresh
    response = route.fetch()
    assert response.ok and response.json()["data"]["total"] == 10
    body.locator(".lib-next").click()
    expect(cards).to_have_count(3)
    route.fulfill(response=response)
    status("done")
    wait("!v.loadingMore")
    assert reads == [(0, 5), (5, 3)], reads
    expect(cards).to_have_count(8)
    expect(body.locator(f'.card.sel[data-id="{selected}"]')).to_have_count(1)
    close()
    # 定位器自动滚动会抢先加载末页，随后再点已经卸载的按钮就会超时。
    # 前两次已覆盖鼠标点击，这里只触发尚未开始的末页加载，核对实际请求。
    body.evaluate("el => el.querySelector('.lib-next')?.click()")
    expect(cards).to_have_count(10)
    assert reads == [(0, 5), (5, 3), (8, 3)], reads
    ids = cards.evaluate_all("cards=>cards.map(c=>Number(c.dataset.id))")
    expected = [r[0] for r in rows("SELECT id FROM media ORDER BY created_at DESC, id DESC")]
    assert ids == expected and len(posts) == before + 1 and not errors, (ids, expected, reads, errors)
    print("PASS D09 慢刷新期间翻页等待新偏移，所选卡片保留，十项顺序与数据库一致，无重复与遗漏", reads)


def main():
    with tasks.clip_workspace("wamx-drop-ui-") as root:
        server.CACHE = tasks.CACHE = root
        lib = root / "library"
        os.environ.update(WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="", WAMX_DATA_ROOT=str(root / "home"),
                          QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root / "out"))
        a, b = root / "片段.mp4", root / "视频.mp4"
        server.make_video(a, 1.2)
        server.make_video(b, 1.5, "smptebars")
        port = server.free_port()
        # On Windows a venv launcher can exit before its server closes library.db.
        # Wait for the actual server to drain before cleaning the isolated library.
        with tasks.clip_server(lib, port):
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1024, "height": 700},
                                            reduced_motion="reduce", device_scale_factor=2)
                    exercise(page, lib, f"http://127.0.0.1:{port}", a, b)
                finally:
                    browser.close()


if __name__ == "__main__":
    main()
