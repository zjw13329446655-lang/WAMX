"""G5 音乐导入、试听和任务预检。隔离 v8 库、测试噪声与本地服务，禁止派发实际任务。"""
import base64
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from fixtures.seed_library import seed_minimal_library
import verify_p0_task_status as server

VM = "document.querySelector('#app')._vnode.component.proxy"
MIX = dict(enabled=True, mode="fixed", track_ids=[1], trim_in=0.8, trim_out=8.1,
           fade_in=1.2, fade_out=2.5, volume=0.18)


def shot(page, name):
    if path := os.getenv("WAMX_G5_SHOTS"):
        size = page.viewport_size
        folder = Path(path) / f"{size['width']}x{size['height']}"
        folder.mkdir(exist_ok=True, parents=True)
        page.screenshot(path=folder / f"{name}.png", animations="disabled")


def wait(page, expr):
    page.wait_for_function(f"() => {{const v={VM};return {expr};}}")


def fully_visible(element):
    """Playwright 的 to_be_visible 本身不会发现被祖先滚动容器裁掉的提示。"""
    expect(element).to_be_visible()
    ratio = element.evaluate("""el => new Promise(resolve => {
        const watch = new IntersectionObserver(([entry]) => {
            watch.disconnect();
            resolve(entry.intersectionRatio);
        });
        watch.observe(el);
    })""")
    assert ratio > .98, (element.inner_text(), ratio)


def seed(lib):
    seed_minimal_library(lib)
    with closing(sqlite3.connect(lib / "library.db")) as conn, conn:
        conn.execute("INSERT INTO frameworks(name) VALUES('第二框架')")
        conn.execute("INSERT INTO slots(framework_id,name,position) VALUES(2,'独立槽位',0)")
        conn.execute("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES(2,2,'a',0)")


def noise(path, seconds):
    subprocess.run([server.ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i",
                    f"anoisesrc=d={seconds}:r=16000:a=0.02:s=2",
                    "-af", f"afade=t=in:d=3,afade=t=out:st={seconds - 4}:d=4",
                    "-c:a", "pcm_s16le", str(path)], check=True)


def api_limits(client, base):
    def item(fid, n, ratios=("9:16",), mode="fixed"):
        return dict(framework_id=fid, count=n, ratios=list(ratios), swap_mode=mode, group_scope="a",
                    allow_mixed_ratio=True, selection_seed="g5-test")

    for rows, total in (([item(1, 1)], 1), ([item(1, 3, ["9:16", "16:9"])], 6),
                        ([item(1, 49), item(2, 51)], 100)):
        reply = client.post(base + "/api/tasks/preview", data={"items": rows})
        assert reply.ok, reply.text()
        plan = reply.json()["data"]
        assert plan["total"] == total and plan["skipped"] == 0 and not plan["blocked"], plan
    capacity = client.post(base + "/api/tasks/preview", data={"items": [item(1, 2, mode="unique")]}).json()["data"]
    assert capacity["blocked"] and capacity["rows"][0]["capacity"] == 1
    for rows in ([item(1, 0)], [item(1, 50), item(2, 51)], [item(1, 51, ["9:16", "1:1"])]):
        for suffix in ("/preview", ""):
            denied = client.post(base + "/api/tasks" + suffix, data={"items": rows})
            assert denied.status == 400, denied.text()
            assert ("100" if rows[0]["count"] else "至少") in denied.json()["detail"]
    print("PASS G5-19 HTTP 0 拒绝、1 可用、3×2=6、49+51=100 可预检，101/102 预检与创建拒绝，去重容量 1 拦截 2 条")


def music_failures(page, base, dialog, source, sent):
    """仅扩展名失败也保留行。另模拟服务已落盘、200 响应缺少音乐 ID。"""
    start = dialog.locator(".modal-foot .btn-primary")
    picker = dialog.locator("input[type=file]")
    rows = dialog.locator(".music-up-row")
    before = sent.count("/api/music")
    payload = {"name": "本地有效.wav", "mimeType": "audio/wav", "buffer": source.read_bytes()}
    invalid = {"name": "本地无效.txt", "mimeType": "text/plain", "buffer": b"wrong file"}
    page.locator(".music-upload-btn").click()
    picker.set_input_files([payload, invalid])
    start.click()
    expect(rows.first).to_have_class(re.compile(r"\bok\b"))
    expect(rows.last).to_have_class(re.compile(r"\berr\b"))
    expect(rows.last).to_contain_text("本地无效.txt")
    expect(start).to_be_disabled()
    dialog.get_by_role("button", name="关闭").click()
    expect(dialog).to_have_count(0)
    page.locator(".music-upload-btn").click()
    picker.set_input_files(dict(payload, name="回执残缺.wav"))
    recorded = []

    def incomplete(route):
        reply = route.fetch()
        recorded.extend(reply.json()["data"]["ids"])
        route.fulfill(json={"ok": True, "data": {"ids": [], "errors": []}})

    page.route(base + "/api/music", incomplete, times=1)
    start.click()
    wait(page, "!v.musicUpload.busy")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(re.compile("未知|未确认|无法确认|核对|不确定"))
    expect(start).to_be_disabled()
    assert len(recorded) == 1 and sent.count("/api/music") == before + 2
    shot(page, "G5-17-回执残缺")
    dialog.get_by_role("button", name="关闭").click()
    expect(dialog).to_have_count(0)
    print("PASS G5-17 仅本地失败仍保留错误行，真实已入库但 200 响应缺少 id 时未宣告成功、未重发")


def music(page, base, root, sent):
    a, b = root / "测试信号甲.wav", root / "测试信号乙.wav"
    noise(a, 11)
    noise(b, 13)
    page.locator(".rail [aria-label=音乐库]").click()
    page.locator(".music-upload-btn").click()
    dialog = page.locator('[aria-labelledby="music-upload-title"]')
    zone = dialog.locator(".music-drop-zone")
    rows = dialog.locator(".music-up-row")
    with page.expect_file_chooser() as pending:
        zone.press("Enter")
    pending.value.set_files([a])
    expect(rows).to_have_count(1)
    dt = page.evaluate_handle("""encoded => {
        const dt = new DataTransfer();
        for (const [name, mime, bytes] of [
            ['视频.mp4','video/mp4','not audio'],
            ['测试信号乙.wav','audio/wav',Uint8Array.from(atob(encoded), c=>c.charCodeAt(0))]]) {
            dt.items.add(new File([bytes],name,{type:mime}));
        }
        return dt;
    }""", base64.b64encode(b.read_bytes()).decode("ascii"))
    zone.dispatch_event("dragover", {"dataTransfer": dt})
    expect(zone).to_have_class(re.compile(r"\bover\b"))
    zone.dispatch_event("drop", {"dataTransfer": dt})
    expect(rows).to_have_count(3)
    expect(rows.nth(1)).to_have_class(re.compile(r"\berr\b"))
    with page.expect_file_chooser() as pending:
        zone.press("Space")
    pending.value.set_files({"name": "损坏.wav", "mimeType": "audio/wav", "buffer": b"broken"})
    expect(rows).to_have_count(4)
    page.route(base + "/api/music/2/preview", lambda r: r.fulfill(
        json={"ok": True, "data": {"wave": [], "cover": None, "bpm": None}}))
    held = []
    page.route(base + "/api/music", lambda r: held.append(r), times=1)
    with page.expect_request(base + "/api/music"):
        dialog.locator(".modal-foot .btn-primary").click()
    expect(dialog.locator(".music-up-row.uploading")).to_have_count(1)
    zone.dispatch_event("drop", {"dataTransfer": dt})
    dt.dispose()
    expect(rows).to_have_count(4)
    shot(page, "G5-17-读取")
    held[0].continue_()
    expect(dialog.locator(".music-up-row.ok")).to_have_count(2, timeout=15000)
    expect(dialog.locator(".music-up-row.err")).to_have_count(2)
    expect(rows.nth(3)).to_contain_text("无法识别")
    stats = dialog.locator(".ui-music-dz-stats")
    expect(stats).to_contain_text("已导入 2")
    expect(stats).to_contain_text("需核对 2")
    assert len([x for x in sent if x == "/api/music"]) == 3, sent
    assert "/api/upload" not in sent and not page.locator(".ui-ingest-panel").count()
    shot(page, "G5-17-混投")
    stats.get_by_role("button", name="清除已完成").click()
    expect(rows).to_have_count(2)
    expect(dialog.locator(".music-up-row.err")).to_have_count(2)
    dialog.get_by_role("button", name="关闭").click()
    expect(dialog).to_have_count(0)
    music_failures(page, base, dialog, a, sent)
    result = page.request.get(base + "/api/music/1/preview").json()["data"]
    bars = result["wave"]
    assert len(bars) == 48 and max(bars[0], bars[-1]) < bars[24] / 4
    audio_range = page.request.get(base + "/api/music/1/file", headers={"Range": "bytes=0-31"})
    assert audio_range.status == 206 and audio_range.body() == a.read_bytes()[:32]
    assert "/api/upload" not in sent
    print("PASS G5-17 键盘选择与 DOM 混投，2 个有效信号、坏 WAV、视频逐项定位，忙时拒绝二次投递，视频入库 0 请求，音频范围读取一致")


def audition(page):
    first = page.locator("[data-page=music] [data-music-id='1']")
    second = page.locator("[data-page=music] [data-music-id='2']")
    expect(first).to_be_visible()
    expect(second).to_be_visible()
    player = page.locator(".music-player")
    seek = player.locator(".music-seek")
    page.evaluate(f"mix => Object.assign({VM}.taskMusic,mix)", MIX)
    params = page.evaluate(f"() => JSON.stringify({VM}.taskMusic)")
    first.locator(".music-play").click()
    wait(page, "v.audioId===1 && !v.audioPaused && v.audioPos>0.1 && v.musicPreviews[1]?.path")
    player.locator(".music-play").click()
    wait(page, "v.audioPaused")
    wave = player.locator(".ui-wave-visual")
    expect(wave).to_be_visible()
    path = wave.locator(".ui-wave-fg path").get_attribute("d")
    assert path and path.count("M") == 48 and path == wave.locator(".ui-wave-bg path").get_attribute("d")
    assert path == page.evaluate(f"() => {VM}.musicPreviews[1].path")
    heights = [float(v) for v in re.findall(r"v([0-9.]+)", path)]
    assert len(heights) == 48 and max(heights[0], heights[-1]) < heights[24] / 4
    before_hover = page.evaluate(f"() => {VM}.musicPlayerPos")
    seek.hover()
    fully_visible(player.locator(".ui-wave-tip"))
    assert page.evaluate(f"() => {VM}.musicPlayerPos") == before_hover
    seek.click()
    wait(page, "Math.abs(v.$refs.auditionAudio.currentTime - 5.5)<0.3 && Math.abs(v.musicPlayerPos-5.5)<0.3")
    seek.press("Home")
    wait(page, "v.musicPlayerPos===0")
    seek.press("ArrowRight")
    wait(page, "v.musicPlayerPos>0 && Math.abs(v.$refs.auditionAudio.currentTime-v.musicPlayerPos)<0.05")
    bounds = seek.bounding_box()
    x, y = bounds["x"], bounds["y"] + bounds["height"] / 2
    page.mouse.move(x + bounds["width"] * .2, y)
    page.mouse.down()
    page.mouse.move(x + bounds["width"] * .75, y, steps=8)
    page.mouse.up()
    wait(page, "Math.abs(v.musicPlayerPos-8.25)<0.45 && Math.abs(v.musicPlayerPos-v.$refs.auditionAudio.currentTime)<0.05")
    page.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    position, head, clip, style = wave.evaluate(f"""el => {{
        const fg = el.querySelector(".ui-wave-fg");
        return [{VM}.$refs.auditionAudio.currentTime * 100 / 11,
                parseFloat(el.querySelector(".ui-wave-head").style.left),
                getComputedStyle(fg).clipPath, fg.style.clipPath];
    }}""")
    match = re.match(r"inset\(\S+\s+([0-9.]+)%", clip)
    assert (match and abs(float(match[1]) + position - 100) < .1 and abs(head - position) < .1), (clip, head, position, style)
    wait(page, "!v.uiWaveDrag")
    shot(page, "G5-18-真实波形")
    player.locator(".music-play").click()
    wait(page, "v.audioId===1 && !v.audioPaused && v.musicPlayerPos>8")
    second.locator(".music-play").click()
    wait(page, "v.audioId===2 && !v.audioPaused && v.audioPos>0 && v.audioPos<3 && v.$refs.auditionAudio.currentSrc.includes('/api/music/2/file')")
    wait(page, "v.musicPreviews[2]?.path==='' && !v.uiWaveHover.show")
    expect(wave).to_have_count(0)
    expect(seek).to_be_visible()
    expect(page.locator("[data-music-id].playing")).to_have_count(1)
    player.locator(".music-play").click()
    seek.click()
    wait(page, "v.audioPaused && Math.abs(v.musicPlayerPos-6.5)<0.35")
    assert abs(float(seek.input_value()) - 6.5) < .35
    shot(page, "G5-18-无波形回退")
    player.locator(".music-play").click()
    page.locator(".rail [aria-label=任务后台]").click()
    wait(page, "v.audioId===null && v.audioPaused && v.audioPos===0 && v.$refs.auditionAudio.paused")
    page.evaluate(f"() => {VM}.$refs.auditionAudio.dispatchEvent(new Event('timeupdate'))")
    assert page.evaluate(f"() => {VM}.musicPlayerPos===0 && JSON.stringify({VM}.taskMusic)") == params
    print("PASS G5-18 48 栏真实波形与渐变信号吻合，播放、暂停、键盘、拖动、切歌、无波形回退、离页停止，旧事件未污染进度，裁点与淡入淡出及音量不变")


def drag_count(page, count, sent):
    """比较相同保持时间、不同距离下的步数。预检的去抖窗口为 150ms。"""
    def calls():
        return sent.count("/api/tasks/preview")

    def pull(dx, cancel=False):
        count.blur()
        count.scroll_into_view_if_needed()
        rect = count.bounding_box()
        x, y = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
        saved, n = int(count.input_value()), calls()
        page.mouse.move(x, y)
        page.mouse.down()
        try:
            page.mouse.move(x + dx, y)
            page.wait_for_timeout(720)
            # 回到中立区，仍按住指针。固定临时值，避免读数和松手之间出现下一跳。
            page.mouse.move(x, y)
            value = int(count.input_value())
            assert (value - saved) * dx > 0, (saved, value, dx)
            assert calls() == n and page.evaluate(
                f"() => !{VM}.taskCanStart && {VM}.packCount==={saved} && {VM}.uiStepPreviewTotal.total==={value}")
            if dx == 148:
                shot(page, "G5-19-横拉暂存")
                hint = page.locator(".ui-step-live-pill")
                fully_visible(hint)
                expect(hint).to_contain_text(f"预计 {value} × 1 = {value} 条")
                page.keyboard.press("Control+Enter")
                assert "/api/tasks" not in sent
            pid = page.evaluate(f"() => {VM}.uiStepDrag.pid")
            if cancel:
                page.keyboard.press("Escape")
                assert not count.evaluate("(el,pid)=>el.hasPointerCapture(pid)", pid)
        finally:
            page.mouse.up()
        expected = saved if cancel else value
        wait(page, f"!v.uiStepDrag && v.packCount==={expected} && v.taskCanStart && v.taskPlan.data.total==={expected}")
        page.wait_for_timeout(250)
        assert int(count.input_value()) == expected and calls() == n + int(not cancel)
        return abs(value - saved)

    slow = pull(25, cancel=True)
    fast = pull(148, cancel=True)
    assert fast > slow, (fast, slow)
    pull(95)
    pull(-35)
    count.click()
    expect(count).to_be_focused()
    # 正在手动编辑时，鼠标左右选择文本不得再次开始加速。
    box = count.bounding_box()
    old, requests = count.input_value(), calls()
    page.mouse.move(box["x"] + 6, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + 100, box["y"] + box["height"] / 2)
    page.wait_for_timeout(340)
    page.mouse.up()
    count.blur()
    page.wait_for_timeout(250)
    assert count.input_value() == old and calls() == requests
    print("PASS G5-19 近/远横拉步数", slow, fast, "提示完整可见、拖动中禁提交、撤销 0 请求、正反向松手各 1 次预检，编辑不误触")

    count.click()
    count.press("ControlOrMeta+A")
    count.press("2")
    page.wait_for_timeout(300)
    count.press("2")
    page.wait_for_timeout(300)
    assert count.input_value() == "22" and calls() == requests and page.evaluate(f"() => !{VM}.taskCanStart")
    count.press("Tab")
    wait(page, "v.taskCanStart && v.taskPlan.data.total===22")
    assert calls() == requests + 1
    print("PASS G5-19 慢速输入 2→22 中途无预检，失焦后仅预检 22")
    requests = calls()
    for text, key in (("44", "Escape"), ("-1", "Tab"), ("2.5", "Enter"), ("22", "Enter")):
        count.fill(text)
        count.press(key)
        expect(count).to_have_value("22")
        wait(page, "v.taskCanStart && v.packCount===22 && !v.uiStepEdit")
        page.wait_for_timeout(225)
        assert calls() == requests
    count.fill("101")
    count.press("Enter")
    wait(page, "v.packCount===101 && !v.taskPlanValid && !v.taskCanStart")
    expect(count).to_have_value("101")
    page.wait_for_timeout(225)
    assert calls() == requests
    print("PASS G5-19 输入撤销、负数、小数及同值不重算，单框架输入 101 按原值显示、禁止预检和提交")


def fill(field, value):
    field.fill(str(value))
    field.press("Tab")


def task(page, base, sent, starts):
    endpoint = base + "/api/tasks/preview"
    first = page.locator(".config-col .fw-row", has_text="验收框架")
    second = page.locator(".config-col .fw-row", has_text="第二框架")
    count = first.locator(".stepper input")
    expect(first).to_be_visible()
    expect(second).to_be_visible()
    wait(page, "v.packCount===0 && !v.taskCanStart")
    first.locator(".stepper button").last.click()
    wait(page, "v.packCount===1 && v.taskCanStart")
    assert sent.count("/api/tasks/preview") == 1
    first.locator(".stepper button").first.click()
    wait(page, "v.packCount===0 && !v.taskCanStart")
    page.get_by_role("button", name="固定首条", exact=True).click()
    pick = first.locator(".fw-pick")
    pick.click()
    wait(page, "v.packCount===1 && v.taskCanStart")
    expect(count).to_have_value("1")

    fill(count, 3)
    wait(page, "v.taskCanStart && v.packCount===3")
    pick.click()
    wait(page, "v.packCount===0 && !v.taskCanStart")
    expect(count).to_have_value("3")
    pick.click()
    wait(page, "v.packCount===3 && v.taskCanStart")
    portrait = page.locator(".ratio-card", has_text="9:16")
    requests = sent.count("/api/tasks/preview")
    portrait.click()
    wait(page, "v.packCount===0 && !v.taskPlanValid && !v.taskCanStart")
    expect(page.locator(".check-card", has_text="请至少选择一种成片尺寸")).to_be_visible()
    page.wait_for_timeout(250)
    assert sent.count("/api/tasks/preview") == requests
    portrait.click()
    wait(page, "v.packCount===3 && v.taskCanStart")
    print("PASS G5-19 勾选零条从 1 开始、取消框架保留条数、再勾恢复、无尺寸禁提交且无预检")
    wide = page.locator(".ratio-card", has_text="16:9")
    wide.click()
    wait(page, "v.taskCanStart && v.packCount===6 && v.taskPlan.data.total===6")
    shot(page, "G5-19-三条双尺寸")
    wide.click()
    wait(page, "v.packCount===3 && v.taskCanStart")

    # 让早先的 7 条计划在 8 条计划之后到达。
    held = []
    page.route(endpoint, lambda route: held.append(route), times=1)
    with page.expect_request(endpoint):
        fill(count, 7)
    wait(page, "v.packCount===7 && !v.taskCanStart")
    fill(count, 8)
    wait(page, "v.taskCanStart && v.taskPlan.data.total===8")
    route = held[0]
    prior = route.fetch()
    assert prior.json()["data"]["total"] == 7
    with page.expect_response(lambda r: r.url == endpoint and r.request.post_data_json["items"][0]["count"] == 7):
        route.fulfill(response=prior)
    page.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    wait(page, "v.taskCanStart && v.taskPlan.data.total===8 && v.packCount===8")
    drag_count(page, count, sent)
    fill(count, 49)
    wait(page, "v.taskCanStart && v.packCount===49")
    fill(second.locator(".stepper input"), 51)
    wait(page, "v.taskCanStart && v.taskPlan.data.total===100")
    tested = sent.count("/api/tasks/preview")
    count.blur()
    count.hover()
    box = count.bounding_box()
    page.mouse.down()
    try:
        page.mouse.move(box["x"] + 130, box["y"] + box["height"] / 2)
        expect(page.locator(".ui-step-live-pill")).to_contain_text("100")
        assert count.input_value() == "49" and page.evaluate(f"() => !{VM}.taskCanStart")
    finally:
        page.mouse.up()
    wait(page, "v.packCount===100 && v.taskCanStart && !v.uiStepDrag")
    page.wait_for_timeout(250)
    assert sent.count("/api/tasks/preview") == tested
    fill(second.locator(".stepper input"), 52)
    wait(page, "v.packCount===101 && !v.taskCanStart && !v.taskPlanValid")
    expect(page.locator(".check-card", has_text="单任务最多生成 100 条")).to_be_visible()
    page.wait_for_timeout(260)
    assert sent.count("/api/tasks/preview") == tested
    shot(page, "G5-19-整单超限")
    page.locator(".task-next").click()
    start = page.locator(".pd-start")
    expect(start).to_be_disabled()
    page.keyboard.press("Control+Enter")
    page.locator(".pd-close").click()
    assert not starts and "/api/tasks" not in sent
    print("PASS G5-19 加减和输入、0/1/3×2/100/101，101 无预检无创建，7 条迟到回包未覆盖 8 条")
    fill(second.locator(".stepper input"), 0)
    wait(page, "v.packCount===49 && v.taskCanStart")
    expect(second.locator("input[type=checkbox]")).not_to_be_checked()


def submit_once(page, base, sent, starts):
    count = page.locator(".config-col .fw-row", has_text="验收框架").locator(".stepper input")
    start = page.locator(".pd-start")
    fill(count, 1)
    wait(page, "v.packCount===1 && v.taskCanStart")
    page.locator(".task-next").click()
    with page.expect_request(base + "/api/tasks"):
        start.dblclick()
    expect(start).to_be_disabled()
    page.keyboard.press("Control+Enter")
    page.wait_for_timeout(200)
    assert len(starts) == 1 and sent.count("/api/tasks") == 1
    data = starts[0].request.post_data_json
    assert len(data["items"]) == 1 and data["items"][0]["count"] == 1
    music_params = data["music"]
    assert all(music_params[k] == value for k, value in MIX.items())
    with page.expect_request(base + "/api/tasks/preview"):
        starts[0].fulfill(status=409, json={"detail": "候选快照变化，请重新预检"})
    wait(page, "!v.packDrawerOpen && !v.taskStarting && v.taskCanStart && v.taskPlan.data.total===1")
    expect(count).to_have_value("1")
    assert page.evaluate(f"() => {VM}.taskMusicPayload()") == music_params
    print("PASS G5-19 双击及快捷键仅发一单，浏览器拦截模拟 409 后保留配乐与数量并重新真实预检，未派发渲染")


def run(browser, width, height, theme, scale):
    with TemporaryDirectory(prefix="wamx-music-task-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="", WAMX_DATA_ROOT=str(root / "home"),
                          QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root / "out"))
        seed(lib)
        port = server.free_port()
        proc = server.start_server(lib, port)
        base = f"http://127.0.0.1:{port}"
        try:
            print(f"G5 Chromium {width}×{height} · {theme} · DPR {scale}", flush=True)
            with browser.new_context(viewport={"width": width, "height": height},
                                     color_scheme=theme, device_scale_factor=scale,
                                     reduced_motion="reduce" if theme == "dark" else "no-preference") as ctx:
                page = ctx.new_page()
                api_limits(page.request, base)
                page.set_default_timeout(10000)
                sent, errors, starts = [], [], []
                # 预检始终打到本地服务。截留浏览器创建任务的请求，防止测试真的派发渲染。
                page.route(base + "/api/tasks", lambda r: starts.append(r) if r.request.method == "POST" else r.continue_())
                page.on("request", lambda r: sent.append(urlsplit(r.url).path) if r.method == "POST" else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(base + "/?frame=frameless&glass=brand")
                page.locator("#splash").wait_for(state="hidden")
                expect(page.locator("html")).to_have_attribute("data-theme", theme)
                assert page.evaluate("devicePixelRatio") == scale
                try:
                    music(page, base, root, sent)
                    audition(page)
                    task(page, base, sent, starts)
                    submit_once(page, base, sent, starts)
                    assert not errors and sent.count("/api/tasks") == 1, (errors, sent)
                    with closing(sqlite3.connect(lib / "library.db")) as db:
                        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 1
                        assert db.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 2
                        assert db.execute("SELECT COUNT(*) FROM music").fetchone()[0] == 4
                except Exception:
                    shot(page, "异常")
                    print("页面异常", errors)
                    raise
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        for case in ((1024, 700, "dark", 2), (1366, 800, "light", 1), (1440, 900, "light", 1.25)):
            run(browser, *case)
