"""0.9.12 从扫描到连续裁剪、预检、后台出片、回看和独立导出的本机 HTTP 验收。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import tempfile
import time
from pathlib import Path

import av
import numpy as np

import verify_p0_task_status as server
from verify_clip_export import make


def frames(path):
    with av.open(str(path)) as movie:
        assert len(movie.streams.video) == len(movie.streams.audio) == 1
        return np.stack([frame.reformat(width=160, height=90, format="gray").to_ndarray()
                         for frame in movie.decode(video=0)]).astype(np.int16)


def check_frames(path, source_frames, start, end):
    # 合成源每秒 30 帧。在 [入点, 出点) 内实际逐帧对照，不能只相信元数据。
    first, stop = math.ceil(start * 30), math.ceil(end * 30)
    actual = frames(path)
    assert len(actual) == stop - first, (path, first, stop, len(actual))
    errors = np.abs(actual - source_frames[first:stop]).mean(axis=(1, 2))
    assert errors.max() < 5, (path, errors.max())
    samples = []
    for i in [0, len(actual) // 2, len(actual) - 1]:
        match = np.abs(actual[i] - source_frames).mean(axis=(1, 2)).argmin()
        assert match == first + i, (path, match, first + i)
        samples.append(int(match))
    # 普通出片和独立导出可能使用不同采样率、声道数，按各自的时间轴找半秒脉冲。
    with av.open(str(path)) as movie:
        rate = movie.streams.audio[0].rate
        audio = np.concatenate([frame.to_ndarray()[0] for frame in movie.decode(audio=0)])
    pulses = []
    for tick in np.arange(math.ceil(start * 2) / 2, end, 0.5) - start:
        offset = round((tick - .1) * rate)
        hits = np.flatnonzero(np.abs(audio[offset:round((tick + .05) * rate)]) > .03)
        assert hits.size and abs((offset + hits[0]) / rate - tick) < .025, (path, tick)
        pulses.append(round(float((offset + hits[0]) / rate), 5))
    return dict(frames=len(actual), sampled_source_frames=samples, sample_rate=rate,
                pulses=pulses, max_mean_luma_error=round(float(errors.max()), 3))


def source_state(path):
    return dict(bytes=path.stat().st_size, mtime_ns=path.stat().st_mtime_ns,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def exercise(root, port):
    def api(route, data=None, method=None):
        code, reply = server.req(port, method or ("GET" if data is None else "POST"),
                                 "/api/" + route, data)
        assert code == 200, (route, code, reply)
        return reply["data"]

    def poll(route, done):
        until = time.monotonic() + 60
        while time.monotonic() < until:
            row = api(route)
            if done(row):
                return row
            time.sleep(0.05)
        raise AssertionError(f"{route} 等待超时")

    ffmpeg = server.ffmpeg_bin()
    source = root / "扫描目录" / "同源验收.mp4"
    source.parent.mkdir()
    make(ffmpeg, source, "320x180", 30)
    before = source_state(source)
    original = frames(source)
    defaults = api("settings/output")
    api("scan", dict(dir=str(source.parent)))
    report = poll("scan/status", lambda row: not row["running"])
    assert report["added"] == 1 and not report["errors"], report
    media, = api("media")["items"]
    mid = media["id"]
    fid = api("frameworks", dict(name="连续裁剪验收"))["id"]
    sid = api(f"frameworks/{fid}/slots", dict(name="主镜头"))["id"]
    assert api(f"slots/{sid}/candidates", dict(media_ids=[mid]))["added"] == 1

    def candidates():
        return api(f"frameworks/{fid}")["slots"][0]["candidates"]

    cid = candidates()[0]["id"]
    api(f"candidates/{cid}", dict(letter="a"), "PATCH")
    initial, = candidates()
    spans = [(1.23, 4.56), (0.2, 1.2), (2.11, 3.01)]
    saved = []
    for i, (start, end) in enumerate(spans):
        spec = dict(media_id=mid, slot_id=sid, start=start, end=end, request_id=f"取段-{i}")
        if i == 0:
            spec.update(candidate_id=cid, expected={key: initial[key] for key in
                        ("media_id", "position", "letter", "trim_in", "trim_out")})
        elif i == 1:
            spec.update(letter="b")
        row = api("clips", spec)
        assert row["action"] == ("replaced" if i == 0 else "appended")
        assert (row["media"]["source_id"], row["media"]["clip_in"],
                row["media"]["clip_out"]) == (mid, start, end)
        saved.append(row["media_id"])
    current = candidates()
    assert [c["media_id"] for c in current] == saved and mid not in saved
    assert [c["letter"] for c in current] == ["a", "b", ""]
    assert (current[0]["id"], current[0]["position"]) == (cid, initial["position"])
    assert api("media")["total"] == 4 and not list((root / "library").rglob("*.mp4"))
    print("PASS 扫描、A 原位接替、追加 B、再追加未分配", saved)

    item = dict(framework_id=fid, count=2, group_scope="all", swap_mode="cycle",
                ratios=["16:9"], fill="black", name_tpl="链路-{序号}",
                name_rules=[dict(candidate_ids=[cid], text="首段")])
    plan = api("tasks/preview", dict(items=[item]))
    assert not plan["blocked"] and plan["rows"][0]["capacity"] == 2
    predicted = [r["segments"][0] for r in plan["rows"][0]["preview"]]
    item.update(plan["items"][0])
    tid = api("tasks", dict(name="全流程", items=[item]))["id"]
    task = server.wait_task(port, tid)
    assert task["status"] == "done" and task["done"] == task["planned"] == 2, task
    results = api(f"tasks/{tid}/results")
    assert len(results) == 2 and ["首段" in r["name"] for r in results] == [True, False]
    proof = dict(source_before=before, spans=spans, saved_ids=saved, results=[])
    for i, (output, planned) in enumerate(zip(results, predicted, strict=True)):
        actual, = output["segments"]
        start, end = spans[i]
        for seg in [planned, actual]:
            assert (seg["candidate_id"], seg["media_id"], seg["source_id"], seg["start"], seg["end"]) == (
                current[i]["id"], saved[i], mid, start, end)
        assert actual["timeline_start"] == 0 and math.isclose(actual["timeline_end"], end-start)
        data = check_frames(Path(output["abs_path"]), original, start, end)
        proof["results"].append(dict(name=output["name"], segment=actual, **data))
        print("PASS 预检、成片、回看", output["name"], (start, end), data)

    folder = root / "另存片段"
    folder.mkdir()
    check = api("clip-exports/preview", dict(media_id=saved[0], directory=str(folder), name="首段独立"))
    job = api("clip-exports/start", dict(token=check["token"]))
    export = poll("clip-exports/" + job["job_id"], lambda r: r["state"] in {"done", "failed", "cancelled"})
    assert export["state"] == "done", export
    out = Path(export["path"])
    assert out.parent == folder and api("settings/output") == defaults
    assert api("media")["total"] == 4 and candidates() == current and api(f"tasks/{tid}/results") == results
    proof["source_after"] = source_state(source)
    assert before == proof["source_after"]
    source.rename(root / "原片已移走.mp4")
    proof["independent"] = check_frames(out, original, *spans[0])
    assert proof["independent"]["sampled_source_frames"] == proof["results"][0]["sampled_source_frames"]
    assert np.allclose(proof["independent"]["pulses"], proof["results"][0]["pulses"], atol=.002)
    print("PASS 原片字节、mtime 和 SHA-256 未变化，移动原片后独立导出仍与首段逐帧对应，音频标记通过",
          proof["independent"])
    if dest := os.environ.get("WAMX_CLIP_EVIDENCE"):
        target = Path(dest)
        (target / "journey.json").write_text(json.dumps(proof, indent=2, ensure_ascii=False), encoding="utf-8")
        for row in results:
            shutil.copyfile(row["abs_path"], target / (row["name"] + ".mp4"))
        shutil.copyfile(out, target / out.name)


def main():
    with tempfile.TemporaryDirectory(prefix="wamx-journey-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(root / "library"),
                          QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        port = server.free_port()
        proc = server.start_server(root / "library", port)
        try:
            exercise(root, port)
        finally:
            proc.terminate()
            proc.wait(10)


if __name__ == "__main__":
    main()
