"""隔离的新装与升级跨页旅程。--url 仅供显式传入同一临时服务地址的升级测试。"""
import argparse
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import av
import httpx
from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from verify_clip_journey import check_frames, frames, make, source_state


def exercise(root, url, client, page):
    def api(path, body=None, method=None):
        r = client.request(method or ("GET" if body is None else "POST"), "/api/" + path, json=body)
        assert r.is_success, (path, r.status_code, r.text[:500])
        return r.json()["data"]

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def save(start, end, n, group=None):
        for key, val in [("入点", start), ("出点", end)]:
            field = page.get_by_label(key + "（秒）", exact=True)
            field.fill(str(val))
            field.press("Tab")
        if group:
            page.locator(".clip-group select").select_option(group)
        with page.expect_response("**/api/clips") as response:
            button("保存并继续裁剪").click()
        assert response.value.ok, response.value.text()
        expect(page.locator(".clip-entry")).to_have_count(n)
        return response.value.json()["data"]["media_id"]

    suffix = uuid.uuid4().hex[:7]
    source, source2, broken = [root / f for f in ("横版.mp4", "竖版.mp4", "损坏.mp4")]
    ffmpeg = server.ffmpeg_bin()
    make(ffmpeg, source, "320x180", 30)
    make(ffmpeg, source2, "180x320", 30)
    broken.write_bytes(b"not video")
    original = [source_state(f) for f in (source, source2, broken)]
    settings = api("settings/output")
    tags = ["冬日" + suffix, "夏日" + suffix]
    winter, summer = [api("tags", dict(name=t))["id"] for t in tags]
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "/?frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    side = page.locator("#sidePanel")
    side.get_by_text(tags[0], exact=True).click()
    with page.expect_file_chooser() as picker:
        page.locator(".ui-dropzone .btn-primary").click()
    with page.expect_response("**/api/upload?*") as reply:
        picker.value.set_files([source, broken, source2])
        side.get_by_text(tags[1], exact=True).click()
    result = reply.value.json()["data"]
    assert result["status"] == "partial" and [e["index"] for e in result["errors"]] == [1], result
    a, b = result["ids"]
    assert {m["id"] for m in api(f"media?tag={winter}")["items"]} == {a, b}
    assert api(f"media?tag={summer}")["total"] == 0
    page.reload()
    page.locator("#splash").wait_for(state="hidden")
    card = page.locator(f".media-collection .card[data-id='{b}']")
    card.click()
    button("裁剪").click()
    first = save(.2, 1.2, 1)
    button("完成裁剪").click()
    print("PASS 双目标切换、部分成功及重开，素材库精裁", a, b, first)
    name = "跨批验收" + suffix
    fid = api("frameworks", dict(name=name, note="保留备注"))["id"]
    frame = f"frameworks/{fid}"
    front, back = [api(frame + "/slots", dict(name=n))["id"] for n in ("主体", "开场")]
    for sid, mid in [(front, a), (back, first)]:
        assert api(f"slots/{sid}/candidates", dict(media_ids=[mid]))["added"] == 1
        row = next(s for s in api(frame)["slots"] if s["id"] == sid)["candidates"][0]
        api(f"candidates/{row['id']}", dict(letter="a"), "PATCH")
    cid = api(frame)["slots"][0]["candidates"][0]["id"]
    page.locator(".rail [aria-label='框架库']").click()
    side.get_by_text(name, exact=True).click()
    page.locator(f'.slot-side[data-slot-id="{front}"]').click()
    page.locator(".cand .ctrim").first.click()
    second = save(1.23, 2.23, 1)
    expect(page.locator(".clip-group select")).to_have_value("")
    third = save(2.5, 3.5, 2, "b")
    button("完成裁剪").click()
    if page.locator(".review").is_visible():
        page.keyboard.press("Escape")
    button("重命名框架").click()
    field = page.locator("#name-input")
    field.fill(name + "已更名")
    field.press("Enter")
    expect(page.locator(".prod-header strong")).to_have_text(name + "已更名")
    with page.expect_response("**/slots/reorder") as reordered:
        page.locator(f'.slot-side[data-slot-id="{front}"]').press("Alt+ArrowDown")
    assert reordered.value.ok
    detail = api(frame)
    assert detail["note"] == "保留备注" and [s["id"] for s in detail["slots"]] == [back, front]
    group = detail["slots"][1]["candidates"]
    assert [(c["media_id"], c["letter"]) for c in group] == [(second, "a"), (third, "b")]
    assert group[0]["id"] == cid
    print("PASS 框架剪刀首段接替、连续追加 B、更名、键盘排序及候选 ID", cid)
    tone = root / "测试音.wav"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
                    str(tone)], check=True)
    track, = client.post("/api/music", files={"files": (tone.name, tone.read_bytes(), "audio/wav")}).json()["data"]["ids"]
    page.locator(".rail [aria-label='音乐库']").click()
    page.locator(f'[data-music-id="{track}"] .music-play').click()
    page.locator(".music-use").click()
    expect(page.locator(".music-use")).to_be_disabled()
    page.locator(".rail [aria-label='任务后台']").click()
    fw = page.locator(".config-col .fw-row", has_text=name + "已更名")
    fw.locator(".stepper button").last.click()
    page.locator(".ratio-card", has_text="16:9").click()
    vm = "document.querySelector('#app')._vnode.component.proxy"
    page.wait_for_function(f"() => {{const v={vm}; return v.packCount===2 && v.taskCanStart}}")
    selection = page.evaluate(f"() => {{const v={vm}; return [v.taskMusicPayload(),v.taskPlanItems]}}")
    music, (entry,) = selection
    assert music["track_ids"] == [track] and entry["framework_id"] == fid
    assert entry["count"] == 1 and set(entry["ratios"]) == {"16:9", "9:16"}
    item = dict(framework_id=fid, count=entry["count"], group_scope="a", swap_mode="cycle", ratios=entry["ratios"],
                fill="black", name_rules=[dict(candidate_ids=[cid], text="加字")], name_tpl="旅程-{序号}")
    plan = api("tasks/preview", dict(items=[item]))
    assert not plan["blocked"] and plan["total"] == 2, plan
    item.update(plan["items"][0])
    dest = root / "本次输出"
    dest.mkdir()
    tid = api("tasks", dict(items=[item], name=name, output_dir=str(dest),
                            music=music))["id"]
    task = server.wait_task(int(url.rsplit(":", 1)[1]), tid)
    assert task["status"] == "done" and task["done"] == 2, task
    assert json.loads(task["music"])["track_ids"] == [track]
    results = api(f"tasks/{tid}/results")
    assert len(results) == 2
    shapes = set()
    for output in results:
        assert "加字" in output["name"]
        assert [(s["source_id"], s["media_id"]) for s in output["segments"]] == [(b, first), (a, second)]
        path = Path(output["abs_path"])
        assert path.resolve().is_relative_to(dest.resolve())
        with av.open(str(path)) as video:
            shape = video.streams.video[0]
            shapes.add(shape.width > shape.height)
            assert abs(video.duration / av.time_base - 2) < .1 and video.streams.audio
            assert next(video.decode(video=0)).width
        response = client.get(f"/api/results/{output['id']}/file", headers={"Range": "bytes=0-1023"})
        assert response.is_success and response.content[:64] == path.read_bytes()[:64]
    assert len(shapes) == 2
    page.reload()
    page.locator("#splash").wait_for(state="hidden")
    page.locator(".rail [aria-label='任务后台']").click()
    page.locator("[data-page=task] .content-head button", has_text="查看队列").click()
    row = page.locator(".task-row", has_text=name)
    row.get_by_role("button", name="查看成片").click()
    expect(page.locator(".r-card")).to_have_count(2)
    for card in page.locator(".r-card").all():
        card.click()
        modal = page.locator("[aria-labelledby='preview-title']")
        expect(modal.locator(".seg-item")).to_have_count(2)
        player = modal.locator("video")
        page.wait_for_function("document.querySelector('[aria-labelledby=preview-title] video')?.readyState>=2")
        player.evaluate("v=>v.pause()")
        modal.locator(".seg-item").last.click()
        expect(modal.locator(".seg-item").last).to_have_class(re.compile(r"\bon\b"))
        assert abs(player.evaluate("v=>v.currentTime") - 1) < .05
        modal.get_by_role("button", name="关闭").click()
        expect(modal).to_have_count(0)
    print("PASS 界面选曲、框架与双尺寸预检，重开两份成片，按第二段定位成片 1.00 秒")
    check = api("clip-exports/preview", dict(media_id=second, directory=str(root), name="独立输出"))
    job = api("clip-exports/start", dict(token=check["token"]))
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        export = api("clip-exports/" + job["job_id"])
        if export["state"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(.1)
    assert export["state"] == "done", export
    proof = check_frames(Path(export["path"]), frames(source), 1.23, 2.23)
    assert original == [source_state(f) for f in (source, source2, broken)]
    assert settings == api("settings/output") and api(frame) == detail and not errors, errors
    print("PASS 合成测试音、双画幅预检与出片、加字、成片回读、来源、逐帧导出、原件与默认目录", proof)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url")
    url = parser.parse_args().url
    if url and (not re.fullmatch(r"http://127\.0\.0\.1:\d+", url) or url != os.getenv("WAMX_TEST_BASE_URL")):
        raise ValueError("仅允许升级脚本指定的临时服务")
    with tempfile.TemporaryDirectory(prefix="wamx-release-journey-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(root / "library"),
                          QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        proc = None
        if not url:
            port = server.free_port()
            proc = server.start_server(root / "library", port)
            url = f"http://127.0.0.1:{port}"
        try:
            with httpx.Client(base_url=url, trust_env=False, timeout=60) as client, sync_playwright() as pw:
                with pw.chromium.launch() as browser:
                    page = browser.new_page(viewport={"width": 1366, "height": 800}, reduced_motion="reduce")
                    page.set_default_timeout(10000)
                    exercise(root, url, client, page)
        finally:
            if proc:
                proc.terminate()
                proc.wait(timeout=10)


if __name__ == "__main__":
    main()
