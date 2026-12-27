"""G6 20–23。临时库、真实出片和导出、受控历史记录、Chromium 内模拟剪映回执。

设置 WAMX_DELIVERY_SHOTS 可留存画面。使用本地生成的测试视频，禁止调用桌面壳。
"""
from __future__ import annotations

import gc
import hashlib
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

import av
from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as tasks


def shots(page, name, box, check=None):
    dest = os.environ.get("WAMX_DELIVERY_SHOTS")
    for w, h in ((1024, 700), (1366, 800), (1440, 900)):
        page.set_viewport_size({"width": w, "height": h})
        expect(box).to_be_visible()
        for theme in ("dark", "light"):
            page.evaluate("""v => {
              document.documentElement.dataset.theme = v;
              return new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(ok)));
            }""", theme)
            if check:
                check()
            if dest:
                page.screenshot(path=Path(dest) / f"{name}-{w}-{theme}.png", animations="disabled")
            assert box.evaluate("""e => {
              const r = e.getBoundingClientRect();
              return r.left >= -1 && r.right <= innerWidth+1
                  && [e,...e.querySelectorAll('.modal-body')].every(b => b.scrollWidth <= b.clientWidth+1)
                  && (!e.closest('[role=dialog]') || (r.top >= -1 && r.bottom <= innerHeight+1));
            }"""), (name, w, theme)


def request(port, path, body=None):
    code, reply = tasks.req(port, "POST" if body else "GET", "/api/" + path, body)
    assert code == 200, (path, code, reply)
    return reply["data"]


def seed(root, port, db, src):
    assert Path(request(port, "library/info")["db"]).resolve() == db
    assert Path(request(port, "settings/output")["resolved"]).resolve() == root / "out"
    fw = tasks.seed(db.parent, src)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE media SET duration=6,width=180,height=320 WHERE id=1")
    clip = request(port, "clips", dict(media_id=1, start=1.23, end=4.56, request_id="delivery-test"))
    partial = tasks.create_task(port, fw, "仅竖版", 1, ["9:16", "1:1"])
    row = tasks.wait_task(port, partial)
    assert row["status"] == "partial" and row["planned"] == 2 and row["skipped"] == 1, row
    assert len(tasks.get_results(port, partial)) == 1

    # 固定一个没有工作线程的运行中任务，确保能准确观测取消中和无总量状态。
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO tasks(name,config,status) VALUES('候场','[]','pending')")
        running = conn.execute("INSERT INTO tasks(name,config,status,progress) "
                               "VALUES('总量未知','[]','running',0.61)").lastrowid
        conn.execute("INSERT INTO tasks(name,config,status,log) "
                     "VALUES('受控失败','[]','error','[失败] 目标目录不可用')")
        done = conn.execute("INSERT INTO tasks(name,config,status,progress,planned,total,done) "
                            "VALUES('历史成片','[]','done',1,3,3,3)").lastrowid
        # 片头和中间各留 0.4 秒，极短镜头只占一帧，片尾保留 2.16 秒。入点与成片定位故意错开。
        segs = [dict(slot=slot, name=name, media_id=1, candidate_id=1, letter="a",
                     start=start, end=start+duration, duration=duration)
                for slot, name, start, duration in (
                    ("第一槽", "开场镜头", 3.1, 1.0), ("短槽", "闪回", 1.0, .04),
                    ("第三槽", "收束镜头", .2, 2.0))]
        for i, name in enumerate(("章节定位", "历史估算", "来源缺失")):
            path = root / "out" / f"{name}.mp4"
            shutil.copyfile(src, path)
            segments = segs if i < 2 else [dict(segs[0], media_id=99999)]
            rid = conn.execute(
                "INSERT INTO results(task_id,index_num,name,abs_path,duration,width,height,ratio,"
                "framework_id,segments) VALUES(?,?,?,?,6,180,320,'9:16',?,?)",
                (done, i, name, str(path), fw, json.dumps(segments))).lastrowid
            if i == 0:
                main = [dict(role="main", media_id=1, candidate_id=1, start=a, end=b)
                        for a, b in ((.4, 1.4), (1.4, 1.44), (1.84, 3.84))]
                conn.execute("INSERT INTO result_edits(result_id,payload) VALUES(?,?)",
                             (rid, json.dumps(dict(version=1, clips=main))))
            if i == 1:
                legacy = rid
    return clip["media_id"], running, legacy


class Desktop:
    """仅允许临时服务。剪映预检和打包走真后端，派发和打开文件夹均由浏览器替身接收。"""

    def __init__(self, page, port, target):
        self.url = f"http://127.0.0.1:{port}"
        self.writes, self.errors = [], []
        self.receipt = None
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.route("**/*", self.route)
        tasks.open_fixture_url(page, self.url + "/?shell=tauri&frame=frameless")
        page.locator("#splash").wait_for(state="hidden")
        page.evaluate("""target => {
          window.dispatches = [];
          window.__TAURI__ = {core:{async invoke(cmd,args) {
            if (cmd === 'plugin:dialog|open' && args.options.directory && !args.options.multiple)
              return target;
            if (cmd !== 'dispatch_jianying') throw Error(cmd);
            window.dispatches.push(args);
            await new Promise(resolve => window.releaseMock = resolve);
          }}};
        }""", str(target))

    def route(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(self.url + "/"):
            return route.abort()
        if req.method != "GET":
            self.writes.append(path)
        if re.fullmatch(r"/api/clip-exports/[^/]+/open", path):
            return route.fulfill(json={"ok": True, "data": None})
        if path.endswith(("/open", "/claim", "/finish", "/dispatch")):
            self.errors.append(path)
            return route.abort()
        if self.receipt and path == "/api/jianying/" + self.receipt["jobId"]:
            response = route.fetch()
            data = response.json()
            for item in data["data"]["items"]:
                if item["id"] == self.receipt["rid"] and item["state"] == "ready":
                    item["state"] = "sent"
            return route.fulfill(response=response, json=data)
        return route.continue_()


def no_space(route):
    """只在首次改选目录时替换可用空间数，真实令牌和重名预检结果原样保留。"""
    response = route.fetch()
    data = response.json()
    data["data"].update(free=0, enough=False)
    route.fulfill(response=response, json=data)


def export(page, desktop, root, port, clip):
    target, retry = root / "初始位置", root / "重选目录"
    target.mkdir()
    retry.mkdir()
    old = retry / "留存片.mp4"
    old.write_bytes(b"preserve")
    default = request(port, "settings/output")
    page.locator(".media-collection .card", has_text="裁剪 01").first.dblclick()
    page.locator(".review-head").get_by_text("导出 MP4", exact=True).click()
    panel = page.locator(".clip-export")
    name, folder = panel.get_by_label("文件名"), panel.get_by_label("本次目录")
    folder.fill(str(target))
    name.fill("留存片")
    submit = panel.get_by_role("button", name="导出 MP4", exact=True)
    expect(submit).to_be_enabled()
    expect(panel).to_contain_text(str(target / old.name))
    moved = root / "已移除"
    target.rename(moved)
    with page.expect_response("**/api/clip-exports/start") as started:
        submit.click()
    expect(panel).to_contain_text("导出失败", timeout=10000)
    job = request(port, "clip-exports/" + started.value.json()["data"]["job_id"])
    assert job["state"] == "failed" and job["failure_stage"] == "destination"
    recovery = panel.locator(".ui-recover-card")
    expect(recovery).to_contain_text(re.compile("片段已保留|已保存片段完好"))
    expect(recovery).to_contain_text("导出目录不可用")
    expect(recovery.locator(".ui-recover-stage")).to_contain_text("目标目录检查失败")
    expect(name).to_have_value("留存片")
    expect(folder).to_have_value(str(target))
    assert not target.exists() and not list(moved.iterdir())
    shots(page, "22-目录离线", panel.locator(".modal-box"))

    page.route("**/api/clip-exports/preview", no_space, times=1)
    recovery.get_by_role("button", name="重选目录").click()
    expect(folder).to_have_value(str(retry))
    expect(recovery.locator(".ui-recover-stage")).to_contain_text("空间不足")
    expect(submit).to_have_count(0)
    assert desktop.writes.count("/api/clip-exports/start") == 1
    with page.expect_response("**/api/clip-exports/preview") as checked:
        recovery.get_by_role("button", name="重新检查目录").click()
    reply = checked.value.json()["data"]
    output = retry / "留存片_2.mp4"
    assert reply["enough"] and reply["free"] >= reply["estimate"] + reply["reserve"]
    assert reply["renamed"] and Path(reply["path"]) == output
    expect(panel).to_contain_text(output.name)
    expect(recovery).to_have_count(0)
    expect(submit).to_be_enabled()
    submit.evaluate("e => {e.click(); e.click()}")
    expect(panel).to_contain_text("导出完成", timeout=30000)
    expect(panel).to_contain_text(output.name)
    with page.expect_request("**/api/clip-exports/*/open") as locate:
        panel.get_by_role("button", name="打开所在文件夹").click()
    job = request(port, urlsplit(locate.value.url).path.removeprefix("/api/").removesuffix("/open"))
    assert job["state"] == "done" and Path(job["path"]) == output
    assert set(retry.iterdir()) == {old, output} and old.read_bytes() == b"preserve"
    with av.open(str(output)) as video:
        assert abs(video.duration / av.time_base - 3.33) < .08 and next(video.decode(video=0))
    assert desktop.writes.count("/api/clip-exports/start") == 2
    assert "/api/settings/output" not in desktop.writes and request(port, "settings/output") == default
    assert not target.exists() and not list(moved.iterdir())
    with closing(sqlite3.connect(root / "lib" / "library.db")) as conn:
        assert conn.execute("SELECT source_id,start_us,end_us FROM clips WHERE id=?", (clip,)).fetchone() == (
            1, 1230000, 4560000)
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator(".review")).to_have_count(0)
    print("PASS 22 模拟断盘、引用保留、模拟空间不足阻断、真实复检空间与重名、双击仅写一次、独立解码、模拟定位，默认路径不变")


def queue(page, desktop, db, port, running):
    page.locator(".rail [aria-label='任务后台']").click()
    page.locator("[data-page=task] .content-head button", has_text="查看队列").click()
    rows = page.locator(".task-row")
    for name, status in (("候场", "排队中"), ("总量未知", "出片中"), ("仅竖版", "部分完成"),
                         ("受控失败", "失败"), ("历史成片", "已出片")):
        expect(rows.filter(has_text=name)).to_contain_text(status)
    partial = rows.filter(has_text="仅竖版")
    expect(rows.filter(has_text="受控失败")).to_contain_text("目标目录不可用")
    for label in ("已生成 1", "计划 2", "跳过 1"):
        expect(partial).to_contain_text(label)
    partial.locator(".t-reason").click()
    expect(page.locator(".task-log")).to_contain_text("跳过")
    page.keyboard.press("Escape")
    button = partial.get_by_role("button", name="查看成片")
    button.focus()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE tasks SET name='等待刷新完成' WHERE name='候场'")
    expect(rows.filter(has_text="等待刷新完成")).to_be_visible(timeout=10000)
    expect(button).to_be_focused()

    # 同一条任务的排队、取消用数据库种子模拟。轮询后的回执图标也必须符合终态。
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO tasks(name,config,status) VALUES('轮询中止','[]','pending')")
        conn.execute("INSERT INTO tasks(name,config,status) VALUES('轮询部分完成','[]','pending')")
    expect(rows.filter(has_text="轮询中止")).to_contain_text("排队中", timeout=10000)
    notice = page.locator(".bc-notice")
    for name, state, text in (("轮询中止", "cancelled", "已取消"), ("轮询部分完成", "partial", "出片部分完成")):
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE tasks SET status=? WHERE name=?", (state, name))
        expect(notice).to_contain_text(text, timeout=10000)
        expect(notice).to_have_class(re.compile(r"\binfo\b"))
        expect(notice.locator("svg circle")).to_have_count(1)
        expect(button).to_be_focused()

    active = rows.filter(has_text="总量未知")
    expect(active).not_to_contain_text(re.compile(r"%|约剩|计划\s*0"))
    expect(active.locator("[aria-valuenow]")).to_have_count(0)
    status = page.locator(".stats-box.bc")
    expect(status).to_contain_text("总量未知")
    expect(status).not_to_contain_text("预计")
    expect(status.locator(".kbar")).to_have_count(0)
    active.get_by_role("button", name="取消", exact=True).click()
    confirm = page.get_by_role("button", name="确认取消", exact=True)
    with page.expect_response(f"**/api/tasks/{running}/cancel") as response:
        confirm.click()
    assert response.value.json()["data"]["status"] == "cancelling"
    cancel = active.get_by_role("button", name="正在取消…")
    expect(cancel).to_be_disabled()
    expect(active).not_to_contain_text("%")
    cancel.evaluate("e => e.click()")
    assert tasks.get_task(port, running)["status"] == "cancelling"
    assert desktop.writes.count(f"/api/tasks/{running}/cancel") == 1
    shots(page, "20-队列", page.locator(".task-side-panel"))
    # 第二条任务在确认停留时已失败，取消请求不能把终态覆盖为已取消。
    pending = rows.filter(has_text="等待刷新完成")
    pending.get_by_role("button", name="取消", exact=True).click()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE tasks SET status='error', log='[失败] 确认期间已结束' WHERE name='等待刷新完成'")
    with page.expect_response("**/api/tasks/*/cancel") as response:
        confirm.click()
    assert response.value.json()["data"]["status"] == "error"
    expect(pending).to_contain_text("确认期间已结束")
    expect(pending).not_to_contain_text("已取消")
    expect(notice).to_contain_text("等待刷新完成」出片失败")
    expect(notice).to_have_class(re.compile(r"\berr\b"))
    expect(notice.locator("svg circle")).to_have_count(1)
    print("PASS 20 取消和部分完成使用信息图标，失败使用错误图标，刷新保留焦点")
    button.click()
    page.locator(".r-card").click()
    preview = page.locator("[aria-labelledby='preview-title']")
    expect(preview.locator(".seg-item")).to_have_count(1)
    preview.get_by_role("button", name="关闭").click()
    page.locator(".task-side-panel .tab", has_text="最近任务").click()
    rows.filter(has_text="历史成片").get_by_role("button", name="查看成片").click()
    expect(page.locator(".r-card")).to_have_count(3)
    print("PASS 20 部分成功保留成片与日志、计划和跳过数、未知总量无百分比与预计时间、自然轮询保焦点、取消防重及保留终态")
    return preview


def chapters(page, preview):
    page.locator(".r-card", has_text="章节定位").click()
    video, items = preview.locator(".video-area video"), preview.locator(".seg-item")
    expect(items).to_have_count(3)
    expect(preview).not_to_contain_text("估算")
    page.wait_for_function("document.querySelector('.video-area video')?.readyState >= 2")
    selected = preview.locator(".seg-item[aria-pressed=true]")
    bar = preview.get_by_role("group", name="成片章节进度条")
    main = bar.locator("button[aria-pressed]")
    tip = bar.locator(".ui-chapter-tip")
    expect(main).to_have_count(3)
    expect(bar.locator(".is-tail")).to_have_count(3)

    def layout():
        # 验证实际像素而非样式字符串。允许相邻段分隔线和浏览器亚像素取整。
        bounds = bar.bounding_box()
        for i, (start, length) in enumerate(((.4, 1), (1.4, .04), (1.84, 2))):
            rect = main.nth(i).bounding_box()
            assert abs(rect["x"] - bounds["x"] - bounds["width"] * start / 6) < 3, (i, rect, bounds)
            assert abs(rect["width"] - bounds["width"] * length / 6) < 3, (i, rect, bounds)
        main.first.hover()
        for text in ("第一槽", "开场镜头", "00:03.10", "时长", "00:01.00"):
            expect(tip).to_contain_text(text)
        expect(tip).to_be_in_viewport(ratio=.98)

    shots(page, "23-章节悬停", preview.locator(".modal-box"), layout)
    assert video.evaluate("v => v.currentTime") == 0
    expect(selected).to_have_count(0)
    main.first.click()
    expect(items.first).to_have_attribute("aria-pressed", "true")
    assert abs(video.evaluate("v => v.currentTime") - .9) < .06
    main.last.press("Enter")
    expect(items.last).to_have_attribute("aria-pressed", "true")
    assert abs(video.evaluate("v => v.currentTime") - 1.84) < .002
    for i, expected in ((0, .4), (2, 1.84), (1, 1.4)):
        items.nth(i).click()
        expect(items.nth(i)).to_have_attribute("aria-pressed", "true")
        expect(main.nth(i)).to_have_attribute("aria-pressed", "true")
        assert abs(video.evaluate("v => v.currentTime") - expected) < .002
    video.evaluate("v => v.currentTime=1.6")
    expect(selected).to_have_count(0)
    expect(bar.locator("[aria-pressed=true]")).to_have_count(0)
    # 两处高亮共用同一播放时钟。按帧在浏览器内同时取证，避免两次跨进程断言跨过段尾。
    seen = video.evaluate("""async v => {
      const box = v.closest('.preview-body');
      const list = box.querySelectorAll('.seg-item');
      const bar = box.querySelectorAll('.ui-chapter-seg[aria-pressed]');
      v.muted = true;
      v.currentTime = .7;
      await v.play();
      return new Promise((resolve, reject) => {
        const hits = [];
        const timeout = setTimeout(() => {
          cancelAnimationFrame(frame);
          reject(Error('章节联动超时 ' + JSON.stringify({hits, time:v.currentTime})));
        }, 5000);
        function sample() {
          const t = v.currentTime, i = hits.length ? 2 : 0;
          const active = e => e.getAttribute('aria-pressed') === 'true';
          if (!v.paused && !v.seeking && (i ? t >= 1.84 && t < 3.84 : t >= .4 && t < 1.4)
              && active(list[i]) && active(bar[i])) hits.push([i, t]);
          if (hits.length === 2) {
            clearTimeout(timeout);
            resolve(hits);
          } else frame = requestAnimationFrame(sample);
        }
        let frame = requestAnimationFrame(sample);
      });
    }""")
    print("章节播放同步高亮", seen, flush=True)
    assert [i for i, t in seen] == [0, 2], seen
    video.evaluate("v => {v.pause(); v.currentTime=5.5}")
    expect(selected).to_have_count(0)
    expect(bar.locator("[aria-pressed=true]")).to_have_count(0)
    preview.get_by_role("button", name="关闭").click()
    print("PASS 23 章节像素比例、悬停来源与时长、点按段内与键盘定位、单帧列表定位、播放跨段、三处空白无误高亮")


def jianying(page, desktop, preview, legacy, src):
    panel = page.locator(".jy-box")
    send = panel.locator(".modal-foot .btn-primary")
    page.locator(".r-card", has_text="来源缺失").click()
    preview.get_by_role("button", name="在剪映中编辑").click()
    expect(panel.locator(".jy-row")).to_contain_text("不可用")
    expect(panel).to_contain_text("阻断不可发 1")
    expect(send).to_be_disabled()
    send.evaluate("e => e.click()")
    panel.get_by_role("button", name="取消", exact=True).click()
    preview.get_by_role("button", name="关闭").click()
    page.locator(".r-card", has_text="历史估算").click()
    expect(preview).to_contain_text("估算")
    page.wait_for_function("document.querySelector('.video-area video')?.readyState >= 2")
    estimate = preview.locator(".seg-item").last
    estimate.click()
    expect(estimate).to_have_attribute("aria-pressed", "true")
    assert abs(preview.locator("video").evaluate("v => v.currentTime") - 1.04) < .002
    preview.get_by_role("button", name="在剪映中编辑").click()
    expect(panel.locator(".jy-row")).to_contain_text("没有完整剪辑记录")
    expect(panel).to_contain_text("含警告 1")
    warning = panel.locator("input[type=checkbox]")
    expect(warning).not_to_be_checked()
    expect(send).to_be_disabled()
    send.evaluate("e => e.click()")
    assert not any(p.endswith("/jianying/start") for p in desktop.writes)
    assert page.evaluate("window.dispatches.length") == 0
    warning.check()
    expect(send).to_be_enabled()
    # 关闭再预检，不能沿用上一次的警告确认。
    panel.get_by_role("button", name="取消", exact=True).click()
    preview.get_by_role("button", name="在剪映中编辑").click()
    expect(warning).not_to_be_checked()
    expect(send).to_be_disabled()
    warning.check()
    expect(send).to_be_enabled()
    send.evaluate("e => {e.click();e.click()}")
    page.wait_for_function("window.dispatches.length === 1", timeout=20000)
    dispatch = page.evaluate("window.dispatches[0]")
    assert dispatch["rid"] == legacy and not dispatch["retry"]
    expect(panel.locator(".jy-batch")).to_contain_text("正在发起导入")
    panel.get_by_role("button", name="后台继续").click()
    if preview.is_visible():
        preview.get_by_role("button", name="关闭").click()
    reopen = page.locator(".tab-tools button", has_text="剪映队列")
    expect(reopen).to_contain_text("1")
    pill = page.locator(".ui-jy-pill")
    expect(pill).to_contain_text("待处理 1 条")
    shots(page, "21-队列收起", pill)
    pill.click()
    expect(panel.locator(".jy-batch")).to_contain_text("正在发起导入")
    shots(page, "21-队列重开", panel)
    desktop.receipt = dispatch
    with page.expect_response("**/api/jianying/" + dispatch["jobId"]):
        page.evaluate("window.releaseMock()")
    expect(panel.locator(".jy-row")).to_contain_text("已发起导入")
    expect(panel).to_contain_text("只表示系统已接收请求")
    expect(panel).not_to_contain_text("导入成功")
    panel.locator(".modal-foot .btn-primary").click()
    expect(reopen).not_to_contain_text("1")
    expect(pill).to_contain_text("已发起 1 条")
    reopen.click()
    expect(panel.locator(".jy-row")).to_contain_text("已发起导入")
    # 跨过一次轮询及下一次派发限速周期，再检查无自动重发。
    for _ in range(2):
        with page.expect_response("**/api/tasks?limit=30", timeout=10000):
            pass
    assert page.evaluate("window.dispatches") == [dispatch]
    assert sum(p.endswith("/jianying/start") for p in desktop.writes) == 1
    assert not any("/jianying/" in p and p.endswith("/cancel") for p in desktop.writes)
    package, = (src.parent / "data" / "jianying").rglob("*.otioz")
    with ZipFile(package) as archive:
        media, = [entry for entry in archive.namelist() if entry.startswith("media/")]
        assert archive.read(media) == src.read_bytes() and archive.testzip() is None
        assert media in archive.read("content.otio").decode()
    print("PASS 21 历史成片估算、缺源阻断与警告、真实打包一次、模拟剪映收起重开、仅发起导入且无自动重发")


def main():
    with TemporaryDirectory(prefix="wamx-delivery-") as tmp:
        root = Path(tmp).resolve()
        (root / "data").mkdir()
        db = root / "lib" / "library.db"
        tasks.CACHE = root
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), WAMX_DATA_ROOT=str(root / "data"),
                          QCMIX_LIBRARY_DIR=str(db.parent), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_JY_SESSION="", WAMX_UPDATE_DISABLE="1")
        src = root / "测试原件.mp4"
        tasks.make_video(src, 180, 320, seconds=6)
        original = hashlib.sha256(src.read_bytes()).digest()
        port = tasks.free_port()
        proc = tasks.start_server(db.parent, port)
        try:
            clip, running, legacy = seed(root, port, db, src)
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport=dict(width=1366, height=800),
                                        reduced_motion="reduce", service_workers="block")
                page.set_default_timeout(12000)
                try:
                    desktop = Desktop(page, port, root / "重选目录")
                    export(page, desktop, root, port, clip)
                    preview = queue(page, desktop, db, port, running)
                    chapters(page, preview)
                    jianying(page, desktop, preview, legacy, src)
                    assert not desktop.errors, desktop.errors
                    assert hashlib.sha256(src.read_bytes()).digest() == original
                    print("PASS 隔离库、合成原件摘要未变，三种窗口各测明暗、减少动态效果，无真实派发或打开系统目录")
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            gc.collect()


if __name__ == "__main__":
    main()
