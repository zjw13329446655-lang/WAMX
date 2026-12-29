"""独立临时库、进程内 HTTP、真实队列与 FFmpeg。复用合成素材和字幕缓存，不下载模型。"""
from __future__ import annotations

import json
import gc
import os
import sys
import tempfile
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from fastapi.testclient import TestClient

from verify_selection_render import render, seed

ROOT = Path(__file__).resolve().parents[2]
TONES = (1200, 1600, 2000, 2400)


def fixture(conn):
    from qcmix import db, music, utils

    fid, wide, _, media = seed(conn)
    ids = {label: mid for mid, label in media.items()}
    muted = conn.execute("INSERT INTO frameworks(name) VALUES ('关闭包装')").lastrowid
    slot = conn.execute(
        "INSERT INTO slots(framework_id,name,position) VALUES (?,'素材',1)", (muted,),
    ).lastrowid
    conn.execute("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES (?,?,'a',1)",
                 (slot, ids["B"]))
    tracks = []
    for hz in TONES:
        path = db.LIBRARY_ROOT / f"test-{hz}.wav"
        utils.run([utils.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                   f"sine=frequency={hz}:duration=5", str(path)])
        tracks.append(music.save_music(conn, path.name, path.read_bytes())["id"])
    missing = conn.execute("INSERT INTO music(name,path) VALUES ('缺失','missing.wav')").lastrowid
    conn.commit()
    default = dict(enabled=True, track_ids=tracks[:1], volume=.18, fade_in=0, fade_out=0)
    override = dict(default,
                    batch=[dict(framework_id=fid, track_ids=[tracks[1]])],
                    singles=[dict(item_index=1, seq=2, track_ids=[tracks[2]])],
                    clips=[dict(media_id=ids["S1-A1"], track_ids=[tracks[3]])])
    base = dict(count=1, ratios=["9:16"], group_scope="a", selection_seed="pack")
    body = dict(music=default, subtitle=dict(block=dict(en=True, style="bar"),
                                            gen=dict(en=True, size="s")), items=[
        dict(base, framework_id=wide, ratios=["16:9"]),
        dict(base, framework_id=fid, count=2, music=override,
             subtitle=dict(gen=dict(en=True, pos="mid", size="l"))),
        dict(base, framework_id=muted, music={}, subtitle={}),
        # 同一框架的素材已识别，也不能给关闭字幕的条目烧录。
        dict(base, framework_id=fid, music={}, subtitle={}),
    ])
    return body, missing, ids["WIDE"]


def invalid(client, conn, body, missing, other_mid):
    check = client.post("/api/tasks/preview", json=body).json()["data"]
    for item, token in zip(body["items"], check["items"], strict=True):
        item.update(token)
    base = body["music"]
    other_fid = body["items"][0]["framework_id"]
    cases = [
        (dict(subtitle=[]), "字幕配置格式"),
        (dict(subtitle=dict(block=dict(box=dict(w=120)))), "字幕遮挡选区"),
        (dict(subtitle=dict(gen=dict(en="false"))), "生成字幕开关"),
        (dict(music=dict(base, volume=1)), "BGM 音量"),
        (dict(music=dict(base, track_ids=[-1])), "音乐不存在"),
        (dict(music=dict(base, batch=[dict(framework_id=other_fid)])), "当前框架"),
        (dict(music=dict(base, singles=[dict(item_index=0, seq=1)])), "当前条目"),
        (dict(music=dict(base, clips=[dict(media_id=other_mid)])), "片段配乐目标"),
        (dict(music=dict(base, singles=[dict(item_index=1, seq=1, track_ids=[missing])])),
         "音乐文件无法读取"),
    ]
    for change, error in cases:
        request = deepcopy(body)
        request["items"][1].update(change)
        response = client.post("/api/tasks", json=request)
        assert response.status_code == 400 and error in response.text, (error, response.text)
    assert not conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    print(f"PASS {len(cases)} 组错误配置均拒绝入队，包装变化不影响选片摘要")


def naming_preview(client, body):
    request = deepcopy(body)
    first, second = request["items"][:2]
    first["name_tpl"] = "样片-02-{序号}"
    second["name_tpl"] = "样片-{条目}-{序号}"
    url = "/api/naming/preview"
    original = client.post(url, json=request).json()["data"]
    assert original["samples"][0]["item"] == 1 and original["unknown"] == []
    focused = client.post(url + "?item_index=1", json=request).json()["data"]
    assert [s["item"] for s in focused["samples"]] == [2]
    assert focused["samples"][0]["name"] == "样片-02-001_2.mp4"
    second["name_tpl"] = "第二组-{未知参数}"
    assert client.post(url + "?item_index=1", json=request).json()["data"]["unknown"] == ["未知参数"]
    assert client.post(url + "?item_index=0", json=request).json()["data"] == original
    for index in (-1, len(request["items"])):
        assert client.post(url, params={"item_index": index}, json=request).status_code == 400
    first["plan_digest"] = "stale"
    assert client.post(url + "?item_index=1", json=request).status_code == 409
    print("PASS 单框架命名预览保留全局序号、重名避让、全批校验和默认行为")


def check_file(path, tones, *, captions, block):
    """实测前两段的混音频率，以及画面下方的字幕白字。"""
    with av.open(path) as movie:
        rate = movie.streams.audio[0].rate
        samples = np.concatenate([frame.to_ndarray()[0] for frame in movie.decode(audio=0)])
    for second, hz in enumerate(tones):
        start = rate * second + rate // 4
        window = samples[start:start + rate // 2]
        power = np.abs(np.fft.rfft(window))[np.array(TONES) // 2] / len(window)
        if hz:
            assert TONES[power.argmax()] == hz and power.max() > .001, (path, power)
        else:
            assert power.max() < .0005, (path, power)
    with av.open(path) as movie:
        frame = next(f for f in movie.decode(video=0) if f.time >= .5)
        gray = frame.to_ndarray(format="gray")
        # 小号字边缘经抗锯齿和编码后未必接近纯白。与同一行的纯色底做对比。
        band = gray[int(.60 * frame.height):].astype(np.int16)
        assert bool((band - band[:, :1]).max() > 90) == captions, path
        # 遮挡条为半透明黑，亮底视频遮挡之后仍有残余亮度。
        assert bool(gray[int(.8 * frame.height), 5] < gray[int(.7 * frame.height), 5] * .2) == block, path


def verify(client, conn, body):
    from qcmix import asr, edit_record

    with patch.object(asr, "transcribe_cached", wraps=asr.transcribe_cached) as transcribe:
        _, plan, job, results = render(client, conn, body)
    assert job["status"] == "done" and len(results) == 5, job["log"]
    paths = {Path(c["abs_path"]) for e in plan.entries[:2] for row in e.picks for c in row}
    assert sorted(call.args[0] for call in transcribe.call_args_list) == sorted(paths)
    for result, targets in zip(results, [[1200], [2400, 1600], [2400, 2000], [0], [0]], strict=True):
        record = edit_record.load(conn, result)
        idx = record["item_index"]
        assert bool(record["subtitle_block"]) == (idx == 0)
        assert bool(record["cues"]) == (idx < 2)
        if idx < 2:
            assert record["subtitle_style"]["size"] == ("s" if idx == 0 else "l")
        else:
            assert not record["music"] and not record["subtitle_style"]
        check_file(result["abs_path"], targets, captions=idx < 2, block=idx == 0)
    detail = client.get(f"/api/tasks/{job['id']}").json()["data"]
    items = detail["config"]
    assert "music" not in items[0] and "subtitle" not in items[0]
    assert items[1]["music"]["singles"][0]["item_index"] == 1
    assert items[2]["music"] == items[2]["subtitle"] == {}
    return dict(items=items, music=json.loads(detail["music"]), subtitle=json.loads(detail["subtitle"]))


def independent(client, conn, body):
    """任务默认关闭时，条目可以只开一项，且另一项不受影响。"""
    from qcmix import asr

    first = dict(body["items"][0], music=body["music"])
    second = dict(body["items"][2], subtitle=body["subtitle"])
    with patch.object(asr, "transcribe_cached", wraps=asr.transcribe_cached) as transcribe:
        _, _, job, results = render(client, conn, dict(items=[first, second]))
    assert job["status"] == "done" and len(results) == 2, job["log"]
    assert [call.args[0].name for call in transcribe.call_args_list] == ["B.mp4"]
    check_file(results[0]["abs_path"], [1200], captions=False, block=False)
    check_file(results[1]["abs_path"], [0], captions=True, block=True)
    print("PASS 任务默认关闭，逐条独立开启配乐或字幕")


def main(root):
    os.environ.update(QCMIX_DATA_ROOT=str(root), QCMIX_LIBRARY_DIR=str(root / "library"),
                      QCMIX_OUTPUT_DIR=str(root / "output"), WAMX_JY_SESSION="", WAMX_UPDATE_DISABLE="1")
    sys.path.insert(0, str(ROOT / "backend"))
    from qcmix import api, db, library

    db.init_db()
    library.migrate()
    db.set_schema_version()
    with closing(db.connect()) as conn, TestClient(api.app) as client:
        body, missing, other_mid = fixture(conn)
        invalid(client, conn, body, missing, other_mid)
        naming_preview(client, body)
        replay = verify(client, conn, body)
        print("PASS 5 条混合出片，实测逐条配乐、字幕、关闭与识别去重")
        verify(client, conn, replay)
        print("PASS 任务详情重提，5 条成片逐条复核一致")
        independent(client, conn, body)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-item-packaging-") as tmp:
        main(Path(tmp).resolve())
        gc.collect()
