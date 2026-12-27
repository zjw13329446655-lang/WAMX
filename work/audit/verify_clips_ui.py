"""0.9.12 三处播放器与原地连续裁剪。只启动随机端口、临时素材库和合成视频。"""
from __future__ import annotations

import json
import os
import statistics
import sqlite3
from contextlib import closing
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as tasks

SHOTS = Path(os.environ.get("WAMX_CLIP_SHOTS", tasks.ROOT / "work" / "ui-shots" / "clips"))


def exercise(page, port, lib, root):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(15000)
    base = f"http://127.0.0.1:{port}"
    source = root / "仅有原片"
    source.mkdir()
    video = source / ("产品展示 01" + " · 特别长的名字" * 8 + ".mp4")
    tasks.make_video(video, 360, 640, 15)

    def api(endpoint, data=None):
        r = (page.request.get(base + endpoint) if data is None else
             page.request.post(base + endpoint, data=data))
        assert r.ok, (endpoint, r.text())
        return r.json()["data"]

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def enter(a, b):
        for field, value in [(start, a), (end, b)]:
            field.fill(str(value))
            field.press("Tab")

    def save(index):
        more.click()
        expect(page.locator(".clip-entry")).to_have_count(index)

    def shot(label):
        page.screenshot(path=SHOTS / f"{label}.png", animations="disabled")

    job = api("/api/scan", {"dir": str(source)})["job_id"]
    mid = tasks.scanned_video(job, api, video)["id"]
    assert not api("/api/frameworks")
    tasks.open_fixture_page(page, base)
    page.reload(timeout=30000)
    page.locator("#splash").wait_for(state="hidden", timeout=8000)
    assert page.evaluate("[0,59.99,60,3723.25,null].map(videoClock)") == [
        "00:00.00", "00:59.99", "01:00.00", "01:02:03.25", "--:--.--"]
    card = page.locator(f".media-collection .card[data-id='{mid}']")
    card.click()
    button("裁剪").click()
    expect(page.locator("#trim-title")).to_be_visible()
    page.keyboard.press("Escape")
    card.click(button="right")
    page.locator(".lib-popup button", has_text="裁剪").click()
    expect(page.locator("#trim-title")).to_be_visible()
    page.keyboard.press("Escape")
    card.dblclick()
    player = page.locator(".review video")
    page.wait_for_function("document.querySelector('.review video')?.readyState >= 2")
    player.evaluate("v=>{v.pause(); v.currentTime=12.37; v.muted=false; v.volume=.35; window.testVideo=v}")
    now = page.locator(".video-now")
    total = page.locator(".video-total")
    expect(now).to_have_text("00:12.37")
    button("素材信息").click()
    page.locator(".review-head button", has_text="裁剪").click()
    expect(player).to_have_count(1)
    assert player.evaluate("v=>v===window.testVideo && v.paused && v.volume===.35 && !v.muted")
    expect(now).to_have_text("00:12.37")
    start = page.get_by_label("入点（秒）", exact=True)
    end = page.get_by_label("出点（秒）", exact=True)
    expect(start).to_have_value("0.00")
    page.keyboard.press("i")
    expect(start).to_have_value("12.37")
    # Setting currentTime and the display clock does not mean Chromium has
    # completed the seek. Verify the decoded frame before exercising Space.
    page.wait_for_function("""() => {
        const v = window.testVideo;
        return !v.seeking && v.readyState >= 2 && v.paused && !v.error &&
               Math.abs(v.currentTime - 12.37) < .001;
    }""")
    player.evaluate("""v => {
        window.trimEvents = [];
        for (const event of ["play", "playing", "pause", "ended", "error", "waiting"]) {
            v.addEventListener(event, () => window.trimEvents.push([event, v.currentTime]));
        }
    }""")
    try:
        page.keyboard.press("Space")
        page.wait_for_function("!window.testVideo.paused")
        page.keyboard.press("Space")
        page.wait_for_function("window.testVideo.paused")
        assert not player.evaluate("v => v.ended || !!v.error"), "未通过空格键暂停"
    finally:
        print("Space playback", player.evaluate("""v => ({
            events: window.trimEvents, paused: v.paused, seeking: v.seeking, time: v.currentTime,
            ready: v.readyState, error: v.error?.code, focus: document.activeElement?.tagName
        })"""), flush=True)
    page.keyboard.press("o")
    assert float(end.input_value()) >= 12.37
    start.fill("1.23")
    start.press("Shift+ArrowUp")
    expect(start).to_have_value("1.33")
    start.press("ArrowDown")
    expect(start).to_have_value("1.32")
    assert start.evaluate("""el=>el.dispatchEvent(new KeyboardEvent('keydown',
        {key:'ArrowDown',bubbles:true,cancelable:true,isComposing:true}))""")
    expect(start).to_have_value("1.32")
    start.press("o")
    expect(start).to_have_value("1.32o")
    start.fill("1.23")
    page.locator(".review-stage").dispatch_event("keydown", {"key":"i", "isComposing":True})
    expect(start).to_have_value("1.23")
    button("入点增加0.01秒").click()
    expect(start).to_have_value("1.24")
    button("入点减少0.01秒").click()
    expect(start).to_have_value("1.23")
    button("入点增加0.01秒").hover()
    page.mouse.down()
    try:
        page.wait_for_function("Number(document.querySelector('.clip-step .input').value)>=1.25")
    finally:
        page.mouse.up()
    start.fill("1.23")
    start.press("Tab")
    progress = page.get_by_label("视频进度", exact=True)
    progress.focus()
    progress.press("ArrowRight")
    expect(now).to_have_text("00:01.24")
    for value in ["3.13","7.39","2.17"]:
        progress.fill(value)
    expect(now).to_have_text("00:02.17")
    page.wait_for_function("!window.testVideo.seeking && Math.abs(window.testVideo.currentTime-2.17)<.001")
    button("全屏").click()
    expect(button("退出全屏")).to_be_visible()
    shot("fullscreen")
    button("退出全屏").click()
    expect(button("全屏")).to_be_visible()
    page.locator(".video-player").evaluate("""el=>{el.requestFullscreen=()=>Promise.reject('no fullscreen')}""")
    button("全屏").click()
    expect(page.locator(".video-player.expanded")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".video-player.expanded")).to_have_count(0)
    expect(page.locator("#trim-title")).to_be_visible()
    more = button("保存并继续裁剪")
    for a, b in [("",1),(0,.49),(-1,1),(2,1),(1,16),(0,"1.234"),(0,"Infinity")]:
        enter(a,b)
        expect(more).to_be_disabled()
    enter(1,1.50)
    expect(more).to_be_enabled()
    button("预览选段").click()
    page.wait_for_function("window.testVideo.paused && Math.abs(window.testVideo.currentTime-1.5)<.001")
    expect(now).to_have_text("00:01.50")
    page.keyboard.press("Escape")
    expect(page.locator(".confirm-title")).to_have_text("放弃本段修改？")
    page.locator(".modal-foot button",has_text="取消").click()
    expect(start).to_have_value("1.00")
    enter("1.23","4.56")
    expect(page.locator(".clip-summary strong")).to_have_text("选段 00:03.33")
    for size in [(1024,700),(1366,768)]:
        for theme in ("dark","light"):
            page.set_viewport_size({"width":size[0],"height":size[1]})
            page.evaluate("theme=>document.documentElement.dataset.theme=theme",theme)
            assert page.locator(".review-box").evaluate("""el=> [...el.querySelectorAll('.clip-range,.clip-inspector,.review-head,.video-controls')].every(
              x=>x.scrollWidth <= x.clientWidth+1 && x.getBoundingClientRect().bottom <= innerHeight+1)""")
            shot(f"trim-{size[0]}-{theme}")
    print("PASS T07–09 单播放器 12.37 秒原地进入，音量、键盘、预览、全屏、校验和明暗尺寸")
    more.dblclick(delay=90)
    expect(page.locator(".clip-entry")).to_have_count(1)
    for i in range(2, 5):
        enter(i, i + .75)
        save(i)
    enter(8, 8.75)
    page.route("**/api/clips",lambda r:r.fulfill(status=507,json={"detail":"素材库空间不足"}),times=1)
    more.click()
    expect(page.locator(".clip-error")).to_contain_text("前 4 段已保存")
    expect(start).to_have_value("8.00")
    assert api("/api/media")["total"] == 5
    save(5)
    assert len(list(root.rglob("*.mp4"))) == 1
    assert not api("/api/frameworks")
    shot("saved")
    page.locator(".clip-replay").first.click()
    page.wait_for_function("!window.testVideo.paused && window.testVideo.currentTime>=1.23")
    page.locator(".clip-entry .link-btn").first.click()
    expect(page.locator(".clip-export")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".clip-export")).to_have_count(0)
    fid = api("/api/frameworks", {"name":"商品展示"})["id"]
    sid = api(f"/api/frameworks/{fid}/slots", {"name":"开场"})["id"]
    for i in (2,3,4):
        page.locator(".clip-entry input").nth(i).uncheck()
    button("将已选 2 段加入框架").click()
    expect(page.locator(".lib-dest select").last).to_have_value(str(sid))
    page.locator(".lib-dest + .modal-foot .btn-primary").click()
    expect(page.locator(".lib-dest")).to_have_count(0)
    assert len(api(f"/api/frameworks/{fid}")["slots"][0]["candidates"]) == 2
    button("完成裁剪").click()
    expect(now).to_have_text("00:12.37")
    page.keyboard.press("Space")
    expect(page.locator(".review")).to_have_count(0)
    expect(card).to_have_attribute("aria-pressed","true")
    x = next(m for m in api("/api/media")["items"] if m["clip_in"]==1.23)
    page.locator(f".media-collection .card[data-id='{x['id']}']").dblclick()
    expect(total).to_have_text("00:03.33")
    page.wait_for_function("document.querySelector('.review video')?.readyState >= 2")
    player.evaluate("v=>v.pause()")
    button("素材信息").click()
    expect(page.locator(".review-fields")).to_contain_text("00:01.23 至 00:04.56")
    page.route("**/api/media/*/reveal",lambda r:r.fulfill(json={"data":{}}),times=1)
    with page.expect_request(f"**/api/media/{mid}/reveal"):
        button("定位原片").click()
    shot("reference")
    player.evaluate("v=>v.pause()")
    page.locator(".review-head button",has_text="裁剪").click()
    expect(start).to_have_value("1.23")
    expect(end).to_have_value("4.56")
    page.keyboard.press("Escape")
    page.keyboard.press("ArrowLeft")
    expect(total).to_have_text("00:00.75")
    page.keyboard.press("ArrowRight")
    expect(total).to_have_text("00:03.33")
    page.keyboard.press("Escape")
    print("PASS T10/T12 无框架五段、模拟第五次 507 重试、清单入槽、同源不同区间边界、重开与退出")
    fid = api("/api/frameworks", {"name":"框架首段接替"})["id"]
    sid = api(f"/api/frameworks/{fid}/slots", {"name":"新的开场"})["id"]
    api(f"/api/slots/{sid}/candidates", {"media_ids":[mid]})
    with closing(sqlite3.connect(lib/"library.db")) as db, db:
        original = db.execute("SELECT id,position FROM candidates WHERE slot_id=?", (sid,)).fetchone()
        db.execute("UPDATE candidates SET letter='a' WHERE id=?", (original[0],))
    page.locator(".rail [aria-label='框架库']").click()
    page.locator(".cand .ctrim").first.click()
    enter("1.23","4.56")
    save(1)
    group = page.locator(".clip-group select")
    expect(group).to_have_value("")
    enter("6.20","9.80")
    group.select_option("b")
    save(2)
    expect(group).to_have_value("")
    enter("1.24","4.56")
    save(3)
    enter("1.23","4.56")
    more.click()
    expect(page.locator(".clip-actions [role=alert]")).to_contain_text("A 组")
    expect(page.locator(".clip-entry")).to_have_count(3)
    enter("10.00","11.25")
    group.select_option("c")
    shot("candidate")
    button("保存为新片段").click()
    expect(page.locator(".review")).to_have_count(0)
    candidates = api(f"/api/frameworks/{fid}")["slots"][0]["candidates"]
    assert [c["letter"] for c in candidates] == ["a","b","","c"]
    assert [c["clip_in"] for c in candidates] == [1.23,6.2,1.24,10]
    assert (candidates[0]["id"], candidates[0]["position"]) == original
    assert candidates[0]["media_id"]==x["id"]
    expect(page.locator(".ctrim-note").first).to_contain_text("00:01.23")
    page.locator(".cand .ctrim").first.click()
    expect(start).to_have_value("1.23")
    expect(end).to_have_value("4.56")
    button("恢复整段").click()
    page.keyboard.press("Escape")
    button("放弃本段").click()
    expect(page.locator(".review")).to_have_count(0)
    assert api(f"/api/frameworks/{fid}")["slots"][0]["candidates"][0]["media_id"] == x["id"]
    page.set_viewport_size({"width":1024,"height":700})
    page.evaluate("document.documentElement.dataset.theme='dark'")
    shot("framework-1024-dark")
    assert not errors, errors
    print("PASS T11 候选剪刀、首段接替、逐段 B/未分配/C、复用、冲突与放弃修改")
    page.locator("[data-page=fw] .content-head button",has_text="添加候选").click()
    page.locator(".pick-item",has=page.locator(".p-added")).first.click()
    button("再裁一段").click()
    expect(group).to_have_value("")
    enter("12.10","13.55")
    button("保存为新片段").click()
    expect(page.locator("#picker-title")).to_be_visible()
    page.keyboard.press("Escape")
    updated = api(f"/api/frameworks/{fid}")["slots"][0]["candidates"]
    assert len(updated)==5 and updated[-1]["letter"]=="" and updated[-1]["clip_in"]==12.1
    assert updated[:4]==candidates
    print("PASS T11 选材再裁一段，自首段起追加，保留候选")

    # 只验证播放器读取实际坐标的行为。成片渲染由后端套件另验。
    marks = [0,10/1.04,13/1.04]
    segments = [dict(slot=f"镜头 {i+1}",letter="a",media_id=x["id"],source_id=mid,
                     candidate_id=i+1,name=f"来源样例 {i+1}",start=a,end=b,duration=b-a)
                for i,(a,b) in enumerate([(0,10),(1.23,4.23)])]
    record = dict(version=1, clips=[dict(role="main", media_id=x["id"], candidate_id=i+1,
                                        start=marks[i], end=marks[i+1]) for i in range(2)])
    music = dict(enabled=True, track_ids=[1], clips=[dict(media_id=mid, track_ids=[1])])
    cfg = [dict(framework_id=fid,count=1,ratios=["9:16"],swap_mode="fixed",group_scope="a")]
    with closing(sqlite3.connect(lib/"library.db")) as db, db:
        task_id = db.execute("""INSERT INTO tasks(name,config,music,total,planned,done,status,progress)
                              VALUES('成片界面用例',?,?,2,2,2,'done',1)""",
                            (json.dumps(cfg),json.dumps(music))).lastrowid
        for i, name in enumerate(["成片坐标","旧成片"]):
            rid = db.execute("""INSERT INTO results(task_id,index_num,name,abs_path,duration,width,height,
                                 ratio,framework_id,segments) VALUES(?,?,?,?,15,360,640,'9:16',?,?)""",
                             (task_id,i,name,str(video),fid,json.dumps(segments))).lastrowid
            if i==0:
                db.execute("INSERT INTO result_edits VALUES(?,?)",(rid,json.dumps(record)))
    page.locator(".rail [aria-label='任务后台']").click()
    page.locator('[data-page=task] .content-head button',has_text='查看队列').click()
    button("预览 成片坐标").click()
    seg = page.locator(".seg-item")
    expect(seg.nth(1).locator(".si-tc")).to_have_text("00:09.62")
    seg.nth(1).click()
    expect(now).to_have_text("00:09.62")
    expect(seg.nth(1)).to_have_attribute("aria-pressed","true")
    expect(page.locator(".preview-side")).to_contain_text("00:01.23–00:04.23")
    expect(button("在剪映中编辑")).to_be_visible()
    shot("result")
    page.locator(".preview-body video").evaluate("v=>v.currentTime=3")
    expect(seg.first).to_have_attribute("aria-pressed","true")
    expect(now).to_have_text("00:03.00")
    page.keyboard.press("Escape")
    button("预览 旧成片").click()
    expect(page.locator(".preview-side")).to_contain_text("估算")
    expect(seg.nth(1).locator(".si-tc")).to_have_text("00:10.00")
    page.keyboard.press("Escape")
    page.locator(".task-rerun").first.click()
    expect(page.locator(".clip-music-repair")).to_contain_text("目标已失效")
    expect(page.locator(".plan-row").first).to_be_visible()
    expect(page.locator(".replay-start")).to_be_disabled()
    shot("music-target")
    page.locator(".clip-music-repair select").select_option(str(x["id"]))
    expect(page.locator(".replay-start")).to_be_enabled()
    with closing(sqlite3.connect(lib/"library.db")) as db:
        assert json.loads(db.execute("SELECT music FROM tasks WHERE id=?",(task_id,)).fetchone()[0])==music
    assert not errors, errors
    print("PASS T15 成片坐标 9.62 秒、手动跳转后真实高亮、旧成片估算、失效配乐重选且历史不变")
    if os.environ.get("WAMX_CLIP_BENCH") == "1":
        page.locator(".rail [aria-label='素材库']").click()
        benchmark(page, card, start, end, more)
        assert not errors, errors


def benchmark(page, card, start, end, more):
    """测量可信点击到侧栏记录写入 DOM，独立于 Python 与 CDP 调用耗时。"""
    cdp = page.context.new_cdp_session(page)
    cdp.send("Performance.enable")
    metrics = []

    def sample(label):
        heap = {m["name"]:m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
        metrics.append(dict(label=label, heap_MiB=round(heap["JSHeapUsedSize"] / (1024**2), 2),
                            dom_nodes=heap["Nodes"], live_video=page.locator("video").count()))

    def editor():
        card.click()
        page.locator(".lib-footer button",has_text="裁剪").click()
        page.wait_for_function("document.querySelector('.review video')?.readyState>=2")

    cdp.send("HeapProfiler.collectGarbage")
    sample("before")
    for _ in range(12):
        editor()
        page.keyboard.press("Escape")
        expect(page.locator("video")).to_have_count(0)
    cdp.send("HeapProfiler.collectGarbage")
    sample("closed-12")
    editor()
    page.evaluate("""()=>{
      const list = document.querySelector('.clip-saved');
      const save = document.querySelector('.clip-actions .btn-ghost:last-of-type');
      const probe = window.ackProbe = { times:[], observer:null };
      let began = null;
      save.addEventListener('click', event => {
        if (event.isTrusted) began = performance.now();
      }, true);
      probe.observer = new MutationObserver(() => {
        if (began != null && list.querySelectorAll('.clip-entry').length > probe.times.length) {
          probe.times.push(performance.now() - began);
          began = null;
        }
      });
      probe.observer.observe(list,{childList:true});
    }""")
    for i in range(1, 101):
        start.fill(f"{i/100:.2f}")
        end.fill(f"{i/100+.65:.2f}")
        more.click()
        expect(page.locator(".clip-entry")).to_have_count(i)
        if i % 10 == 0:
            sample(f"saved-{i}")
    times = page.evaluate("""()=>{
      const { observer, times } = window.ackProbe;
      observer.disconnect(); delete window.ackProbe; return times;
    }""")
    assert len(times) == 100
    assert page.locator(".clip-saved").evaluate("e=>e.scrollTop + e.clientHeight >= e.scrollHeight-1")
    page.screenshot(path=SHOTS/"100-clips.png",animations="disabled")
    page.keyboard.press("Escape")
    expect(page.locator("video")).to_have_count(0)
    expect(page.locator(".media-collection .card").nth(100)).to_be_attached()
    expect(card).to_have_attribute("aria-pressed","true")
    expect(card).to_be_in_viewport()
    cdp.send("HeapProfiler.collectGarbage")
    sample("closed-100")
    result = {"chromium":page.context.browser.version, "sample":metrics,
              "click_to_receipt_ms":[round(t,3) for t in times]}
    for n in [20,100]:
        x = times[:n]
        result[str(n)] = dict(p50=round(statistics.median(x),2),
                              p95=round(sorted(x)[n*95//100-1],2), maximum=round(max(x),2))
        print(f"PASS T21 Chromium 前 {n} 段点击到 DOM 回执耗时（ms）",result[str(n)])
    (SHOTS / "browser-metrics.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print("PASS 12 次开闭和 100 段后无活动 video，长列表可滚至最后一段，返回库仍选中原片")


def main():
    SHOTS.mkdir(exist_ok=True, parents=True)
    with tasks.clip_workspace("wamx-clips-") as root:
        tasks.CACHE = root
        lib = root / "library"
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        port = tasks.free_port()
        with tasks.clip_server(lib, port):
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(reduced_motion="reduce")
                    page.on("pageerror", lambda e: print("页面错误", e))
                    try:
                        exercise(page, port, lib, root)
                    except BaseException:
                        page.screenshot(path=SHOTS/"failure.png")
                        raise
                finally:
                    browser.close()


if __name__ == "__main__":
    main()
