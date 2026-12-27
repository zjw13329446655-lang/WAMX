"""工作台 v4.87。独立临时库验证素材选择、连续审片、管理和显示偏好。"""
import sqlite3
import shutil
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from fixtures.seed_library import seed_minimal_library
import verify_p0_task_status as tasks


def seed(lib):
    seed_minimal_library(lib)
    with sqlite3.connect(lib / 'library.db') as db:
        db.execute("INSERT INTO folders(name) VALUES ('资料夹')")
        db.execute("INSERT INTO tags(name) VALUES ('户外')")
        db.execute("INSERT INTO media_tags(media_id,tag_id) VALUES (1,1)")
        for n in range(3, 66):
            db.execute("""INSERT INTO media(name,abs_path,kind,thumb,status,width,height,ratio,duration)
                        SELECT ?, ?,kind,thumb,'missing',width,height,ratio,? FROM media WHERE id=1""",
                       (f'片段-{n:02}', str(lib / f'missing-{n}.mp4'), n))
        db.execute("UPDATE media SET name='A', rating=5 WHERE id=1")
        db.execute("UPDATE media SET name='B' WHERE id=2")


def exercise(p, url, lib):
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.set_default_timeout(5000)
    tasks.open_fixture_url(p, url)
    p.locator('#splash').wait_for(state='hidden', timeout=7000)
    base = url.split("/?")[0]
    version = p.request.get(base + "/api/version").json()["data"]
    docs = p.request.get(base + "/")
    assert docs.headers["cache-control"] == "no-store"
    loaded = p.evaluate("""() => [...document.querySelectorAll('link[rel=stylesheet],script[src]')]
      .map(el=>el.src || el.href).filter(src=>src.includes('/static/'))""")
    assert len(loaded) >= 10
    for src in loaded:
        assert src.endswith("?v=" + version["version"]), src
        response = p.request.get(src)
        assert response.ok and response.headers["cache-control"] == "no-store", src
        file = Path(__file__).resolve().parents[2] / "web" / src.removeprefix(base + "/").split("?")[0]
        assert response.body() == file.read_bytes()
    p.locator('button[aria-label=设置]:visible').first.click()
    info = p.locator(".set-access", has_text="在线热更新").locator("small")
    expect(info).to_contain_text("WAMX " + version["version"])
    expect(info).to_have_attribute("title", version["build_id"])
    p.keyboard.press("Escape")
    print("PASS 版本与设置一致", version["build_id"], "本轮 JS/CSS", len(loaded), "份")
    cards = p.locator('.media-collection .card')
    selected = p.locator('.media-collection .sel')
    expect(cards).to_have_count(60)
    for w, h in [(1024, 700), (1280, 904), (1366, 768), (1600, 900)]:
        p.set_viewport_size({"width": w, "height": h})
        for theme in ['light', 'dark']:
            p.evaluate("t=>document.documentElement.dataset.theme=t", theme)
            assert p.locator('.lib-sheet').evaluate("""el=>{
              const body = el.querySelector('.content-body'), dims = el.querySelector('.thumb').getBoundingClientRect();
              const cols = getComputedStyle(el.querySelector('.grid')).gridTemplateColumns.split(' ').length;
              const last = el.querySelectorAll('.card')[cols*2-1].getBoundingClientRect();
              return Math.abs(dims.width/dims.height - 9/16)<.005 &&
                getComputedStyle(el.querySelector('.thumb img')).objectFit==='contain' &&
                last.bottom<=body.getBoundingClientRect().bottom+1 && body.scrollWidth<=body.clientWidth+1;
            }"""), (w, h, theme)
    p.locator('.lib-sort select').select_option('name')
    expect(cards.first.locator('.name')).to_have_text("A")
    cards.first.click()
    expect(selected).to_have_count(1)
    expect(p.locator('.review')).to_have_count(0)
    p.keyboard.press("Space")
    expect(p.locator('#detail-title')).to_have_text("A")
    p.keyboard.press("ArrowRight")
    expect(p.locator('#detail-title')).to_have_text("B")
    expect(p.locator('.review-film [aria-current=true]')).to_have_attribute('title', 'B')
    p.keyboard.press('ArrowRight')
    expect(p.locator('.review-unavailable')).to_contain_text('失效')
    p.keyboard.press('ArrowLeft')
    p.keyboard.press('Space')
    expect(p.locator('.review')).to_have_count(0)
    cards.nth(4).click(modifiers=['Shift'])
    expect(selected).to_have_count(4)
    cards.nth(2).click(modifiers=['ControlOrMeta'])
    expect(selected).to_have_count(3)
    p.locator('.lib-switch [aria-label=列表视图]').click()
    expect(p.locator('.lib-list .card.sel')).to_have_count(3)
    p.keyboard.press('Control+a')
    expect(selected).to_have_count(60)
    p.keyboard.press('Escape')
    expect(selected).to_have_count(0)
    cards.first.dblclick()
    expect(p.locator('#detail-title')).to_have_text("A")
    p.locator('.review-actions .btn-primary').click()
    expect(p.locator('.lib-dest select').last).to_have_value('1')
    expect(p.locator('.lib-dest')).to_contain_text('已有 1 条将跳过')
    expect(p.locator('.lib-dest + .modal-foot .btn-primary')).to_be_disabled()
    p.get_by_role('button', name='再加一份').click()
    expect(p.locator('.lib-dest')).to_have_count(0)
    with sqlite3.connect(lib / 'library.db') as db:
        assert db.execute('SELECT media_id,letter FROM candidates ORDER BY id DESC LIMIT 1').fetchone() == (1, '')
    p.keyboard.press('Escape')
    cards.first.click(button="right")
    p.locator('.lib-popup button', has_text="移动到文件夹").click()
    p.locator('.lib-dest select').select_option(label="资料夹")
    p.locator('.lib-dest + .modal-foot .btn-primary').click()
    expect(p.locator('.side-item', has_text="资料夹").locator('.n')).to_have_text('1')
    p.keyboard.press('Control+f')
    search = p.locator('[aria-label="搜索素材或标签"]')
    expect(search).to_be_focused()
    search.fill('户外')
    expect(cards).to_have_count(1)
    expect(cards.first.locator('.name')).to_have_text('A')
    # 标签写回慢于关闭审片。搜索结果仍应随本次编辑刷新。
    cards.first.dblclick()
    tag = p.locator('.review-tags button', has_text='户外')
    tag.focus()
    pending = []
    p.route('**/api/media/1', lambda route: pending.append(route), times=1)
    with p.expect_request(lambda request: request.method == 'PATCH' and request.url.endswith('/api/media/1')):
        tag.press('Space')
    expect(p.locator('.review')).to_be_visible()
    p.keyboard.press('Escape')
    expect(p.locator('.review')).to_have_count(0)
    pending[0].continue_()
    expect(p.locator('.lib-sheet .empty')).to_contain_text('没有符合条件的素材')
    search.fill('')
    expect(cards).to_have_count(60)
    p.locator('.side-item', has_text='五星收藏').click()
    expect(cards).to_have_count(1)
    cards.first.click()
    p.keyboard.press('F2')
    rename = p.locator('.rename-inline')
    rename.fill('山野')
    rename.press('Enter')
    expect(cards.first.locator('.name')).to_have_text('山野')
    p.reload()
    expect(p.locator('.lib-list .card')).to_have_count(60)
    p.locator('.lib-switch [aria-label=网格视图]').click()
    p.locator('[aria-label=缩略图比例]').select_option('16/9')
    assert cards.first.locator('.thumb').evaluate('el=>Math.abs(el.clientWidth/el.clientHeight-16/9)<.04')
    p.locator('[aria-label=导入与扫描选项]').click()
    p.locator('.lib-popup button', has_text='扫描文件夹').click()
    expect(p.locator('#scan-title')).to_be_visible()
    p.keyboard.press('Escape')
    p.locator('.lib-next').scroll_into_view_if_needed()
    expect(cards).to_have_count(65)
    assert not errors, errors


def exercise_paths(p, url, root):
    """仅用合成样本和隔离目录。模拟切回窗口，不点击重扫。"""
    old = root.resolve() / "同级" / "新建文件夹"
    old.mkdir(parents=True)
    shutil.copy2(Path(__file__).resolve().parents[2] / "samples" / "sA.mp4", old / "跟随路径.mp4")
    base = url.split("/?")[0]

    def wait_api(path, ready):
        # 本机 Playwright 的 wait_for_function 会把 Promise 当真值，只轮询一次。
        deadline = time.monotonic() + 7
        while True:
            response = p.request.get(base + path)
            assert response.ok, (path, response.status)
            data = response.json()["data"]
            if ready(data):
                return
            if time.monotonic() >= deadline:
                raise AssertionError((path, data))
            time.sleep(.05)

    assert p.request.post(base + "/api/scan", data={"dir": str(old)}).ok
    wait_api("/api/scan/status", lambda data: not data["running"])
    p.reload()
    p.locator("#splash").wait_for(state="hidden", timeout=7000)
    p.locator('[aria-label="搜索素材或标签"]').fill("跟随路径")
    card = p.locator(".media-collection .card", has_text="跟随路径")
    expect(card).to_have_count(1)
    mid = card.get_attribute("data-id")
    card.dblclick()
    expect(p.locator(".review-path")).to_contain_text("新建文件夹")
    new = old.rename(old.with_name("1"))
    p.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(p.locator(".review-path")).to_have_text(str(new / "跟随路径.mp4"))
    expect(p.locator(".review video")).to_be_visible()
    assert p.request.get(base + "/api/media/" + mid + "/file").ok
    p.keyboard.press("Escape")
    expect(card).to_have_count(1)
    assert card.get_attribute("data-id") == mid
    assert p.request.post(base + "/api/rescan").json()["data"]["added"] == 0
    restarted = new.rename(new.with_name("重开后"))
    p.reload()
    wait_api("/api/media/" + mid, lambda data: data["abs_path"] == str(restarted / "跟随路径.mp4"))
    assert p.request.get(base + "/api/scan_roots").json()["data"][0]["dir"] == str(restarted)
    print("PASS 同级改名切回窗口、快速查看、重扫和重载仍为同一张卡")
    (root / "搬到这里").mkdir()
    moved = restarted.rename(root.resolve() / "搬到这里" / "目标")
    p.evaluate("window.dispatchEvent(new Event('focus'))")
    p.locator('[aria-label="搜索素材或标签"]').fill("跟随路径")
    expect(card.locator(".miss")).to_have_text("文件失效")
    card.dblclick()
    p.evaluate("""path => {
      document.documentElement.dataset.shell = "tauri";
      window.__TAURI__ = {core:{invoke:async (cmd, args) => {
        window.folderRequest = [cmd, args.options.directory, args.options.multiple]; return path;
      }}};
    }""", str(moved))
    p.locator(".review-unavailable button").click()
    dialog = p.get_by_role("dialog", name="重新关联文件夹")
    expect(dialog).to_be_visible()
    dialog.get_by_text("选择文件夹").click()
    expect(dialog.get_by_label("新文件夹路径")).to_have_value(str(moved))
    assert p.evaluate("window.folderRequest") == ["plugin:dialog|open", True, False]
    dialog.get_by_text("预览关联").click()
    expect(dialog.get_by_role("status")).to_contain_text("可关联 1 条")
    dialog.get_by_text("取消").click()
    expect(dialog).to_have_count(0)
    p.evaluate("delete document.documentElement.dataset.shell; delete window.__TAURI__")
    assert p.request.get(base + "/api/media/" + mid).json()["data"]["status"] == "missing"
    p.keyboard.press("Escape")
    p.locator(".side-item", has_text="已失效").click()
    p.locator(".lib-strip button", has_text="重新关联文件夹").click()
    dialog.get_by_label("原文件夹").select_option(str(restarted))
    dialog.get_by_label("新文件夹路径").fill(str(moved))
    dialog.get_by_text("预览关联").click()
    dialog.get_by_text("确认关联 1 条").click()
    expect(dialog).to_have_count(0)
    assert p.request.get(base + "/api/media/" + mid).json()["data"]["abs_path"] == str(moved / "跟随路径.mp4")
    print("PASS 预览失败入口、取消、失效页再次预览和确认")
    p.locator(".side-item", has_text="全部素材").first.click()
    search = p.locator('[aria-label="搜索素材或标签"]')
    search.fill("跟随路径")
    expect(card).to_have_count(1)
    card.click(button="right")
    p.locator(".lib-popup button", has_text="改为片段").click()
    expect(card.locator(".meta")).to_contain_text("片段")
    second = moved / "跟随路径-2.mp4"
    shutil.copy2(Path(__file__).resolve().parents[2] / "samples" / "sB.mp4", second)
    assert p.request.post(base + "/api/rescan").json()["data"]["added"] == 1
    p.reload()
    search.fill("跟随路径")
    expect(p.locator(".media-collection .card")).to_have_count(2)
    card = p.locator(f'.media-collection .card[data-id="{mid}"]')
    card.click()
    another = p.locator(".media-collection .card", has_text="跟随路径-2")
    another.click(modifiers=["ControlOrMeta"])
    expect(p.locator(".media-collection .sel")).to_have_count(2)
    p.get_by_role("toolbar", name="多选操作").get_by_role("button", name="更多操作", exact=True).click()
    p.locator(".lib-popup button", has_text="改为成片").click()
    expect(card.locator(".meta")).to_contain_text("成片")
    assert p.request.get(base + "/api/media/" + mid).json()["data"]["kind"] == "video"
    print("PASS 单条右键改类和多选菜单批量改类")
    fid = p.request.post(base + "/api/frameworks", data={"name": "改类规则检查"}).json()["data"]["id"]
    fw = base + f"/api/frameworks/{fid}"
    sid = p.request.post(fw + "/slots", data={"name": "拉取片段"}).json()["data"]["id"]
    assert p.request.patch(base + f"/api/slots/{sid}", data={"auto_rule": '{"tags":[]}' }).ok
    p.reload()
    p.locator("button[aria-label=框架库]:visible").first.click()
    expect(p.locator(".prod-header strong")).to_have_text("改类规则检查")
    pull = p.get_by_role("button", name="立即拉取").first

    def candidates():
        return p.request.get(fw).json()["data"]["slots"][0]["candidates"]

    def run_rule():
        with p.expect_response(lambda r: r.url.endswith(f"/slots/{sid}/candidates") and r.request.post_data_json.get("rule")):
            pull.click()
        expect(pull).to_be_enabled()

    run_rule()
    assert int(mid) not in [c["media_id"] for c in candidates()]
    assert p.request.post(base + "/api/media/change-kind", data={"ids":[int(mid)], "kind":"clip"}).ok
    with p.expect_response(lambda r: r.url.endswith(f"/slots/{sid}/candidates")):
        run_rule()
    previous = [c["id"] for c in candidates() if c["media_id"] == int(mid)]
    assert len(previous) == 1
    assert p.request.post(base + "/api/media/change-kind", data={"ids":[int(mid)], "kind":"video"}).ok
    run_rule()
    assert [c["id"] for c in candidates() if c["media_id"] == int(mid)] == previous
    print("PASS 拉取规则按新分类筛选，改回成片后保留已有候选和 ID")


def main():
    with TemporaryDirectory() as tmp:
        tasks.CACHE = Path(tmp)
        lib = tasks.CACHE / 'library'
        seed(lib)
        port = tasks.free_port()
        server = tasks.start_server(lib, port)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(reduced_motion="reduce")
                    exercise(page, f'http://127.0.0.1:{port}/?frame=frameless&glass=brand', lib)
                    exercise_paths(page, page.url, tasks.CACHE)
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    print('PASS 素材网格、紧凑列表、连续审片、选择与管理、搜索与分页')


if __name__ == '__main__':
    main()
