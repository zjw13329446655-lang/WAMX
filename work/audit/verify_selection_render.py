"""一期真实出片验收。独立临时库、进程内 HTTP、真实队列和 FFmpeg。

WAMX_SELECTION_ARTIFACTS 可指定证据目录，保留统计、抽帧图和去重样片压缩包。
每段底色唯一，抽帧只按颜色反查素材，绝不按成片文件名、序号或哈希推断。
字幕使用合成的识别缓存，单独验证字幕时间轴、烧录和实际画面，不下载模型。
"""
from __future__ import annotations

import io
import itertools
import json
import math
import os
import sys
import tempfile
import time
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageColor, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SIZES = [1, 4, 3, 3]
PORTRAIT = (216, 384)
SHOW = [1, 4, 9, 13, 25, 36]
LABELS = [[f"S{s}-A{i + 1}" for i in range(n)] for s, n in enumerate(SIZES, 1)]
COLORS = dict(zip(
    [*itertools.chain.from_iterable(LABELS), "B", "C", "NONE", "WIDE"],
    map(ImageColor.getrgb, [
        "#334465", "#027d77", "#2273cb", "#7944aa", "#d04b49", "#376242",
        "#bf6c0a", "#a32a77", "#5c5797", "#0288a0", "#883e29",
        "#f1c834", "#55c882", "#737373", "#1d2490",
    ]), strict=True,
))


def font(size):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1


def seed(conn):
    from qcmix import asr, assets, db, utils

    db.UPLOAD_DIR.mkdir(exist_ok=True)
    media = {}
    for i, (label, rgb) in enumerate(COLORS.items()):
        wide = label == "WIDE"
        w, h = PORTRAIT[::-1] if wide else PORTRAIT
        path = db.UPLOAD_DIR / f"{label}.mp4"
        image = Image.new("RGB", (w, h), rgb)
        pen = ImageDraw.Draw(image)
        pen.text((w / 2, h / 2), label, "white", font(50), anchor="mm")
        image.save(path.with_suffix(".png"))
        utils.run([
            utils.ffmpeg(), "-v", "error", "-loop", "1", "-framerate", "25",
            "-i", str(path.with_suffix(".png")), "-f", "lavfi", "-i",
            f"sine=frequency={300 + 30 * i}:duration=1", "-t", "1", "-c:v", "libx264",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
        ])
        media[label] = conn.execute(
            "INSERT INTO media(name,abs_path,width,height,duration,has_audio,ratio,fps,size_bytes) "
            "VALUES (?,?,?,?,1,1,?,25,?)",
            (label, str(path), w, h, "16:9" if wide else "9:16", path.stat().st_size),
        ).lastrowid
        asr._write_cache(asr._cache_dir() / f"{asr._cache_key(path)}.json", {
            "text": label, "segments": [{"start": 0.1, "end": 0.9, "text": f"SUB {label}"}],
        })

    def framework(name, slots):
        fid = conn.execute("INSERT INTO frameworks(name) VALUES (?)", (name,)).lastrowid
        for pos, labels in enumerate(slots, 1):
            sid = conn.execute(
                "INSERT INTO slots(framework_id,name,position) VALUES (?,?,?)",
                (fid, f"S{pos}", pos),
            ).lastrowid
            pool = [("b", "B"), ("c", "C"), ("", "NONE"), *(("a", a) for a in labels)]
            conn.executemany(
                "INSERT INTO candidates(slot_id,media_id,letter,position) VALUES (?,?,?,?)",
                [(sid, media[label], group, i) for i, (group, label) in enumerate(pool)],
            )
        return fid

    fid = framework("组合验收", LABELS)
    cross_fid = framework("横转竖", [["WIDE"]])
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "#ff00ff").save(buf, "PNG")
    mark = assets.save_asset(conn, "mark.png", buf.getvalue())["id"]
    return fid, cross_fid, mark, {mid: name for name, mid in media.items()}


def read_video(path, n, *, packaged=False):
    """每个编号片段恰好一秒。取第一个达到中点的解码帧，容许一帧偏差。"""
    from qcmix import utils

    info = utils.probe(path)  # ffprobe
    streams = {s["codec_type"]: s for s in info["streams"]}
    video = streams["video"]
    duration = float(info["format"]["duration"])
    assert (video["width"], video["height"]) == PORTRAIT, (path, video)
    assert abs(duration - n) < .15, (path, duration)
    assert video["codec_name"] == "h264" and streams["audio"]["codec_name"] == "aac"
    frames, decoded = [], []
    with av.open(str(path)) as movie:
        for frame in movie.decode(video=0):
            target = len(frames) + .5
            if frame.time < target:
                continue
            assert frame.time - target < .05, (frame.time, target)
            img = frame.to_image()
            frames.append(img)
            # 中线左缘避开编号、字幕、水印和横转竖的上下黑边。
            pixel = img.getpixel((10, img.height // 2))
            label = min(COLORS, key=lambda k: math.dist(COLORS[k], pixel))
            assert math.dist(COLORS[label], pixel) < 15, (path, pixel, label)
            decoded.append(label)
            if packaged:
                assert math.dist(img.getpixel((20, 24)), (255, 0, 255)) < 20, "缺水印"
                assert img.crop((0, 270, 216, 380)).convert("L").getextrema()[1] > 225, "缺字幕"
            if len(frames) == n:
                break
    assert len(frames) == n, (path, len(frames))
    metadata = dict(duration=duration, width=video["width"], height=video["height"],
                    video=video["codec_name"], audio=streams["audio"]["codec_name"])
    return frames, decoded, metadata


def render(client, conn, body):
    from qcmix import tasks

    def post(url):
        response = client.post(url, json=body)
        assert response.status_code == 200, response.text
        return response.json()["data"]

    preview = post("/api/tasks/preview")
    assert not preview["blocked"], preview
    for item, token in zip(body["items"], preview["items"], strict=True):
        item.update(token)
    plan = tasks._selection_plan(conn, body["items"])
    tid = post("/api/tasks")["id"]
    deadline = time.monotonic() + 300
    while True:
        job = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if job["status"] not in ("pending", "running"):
            break
        assert time.monotonic() < deadline, job["log"]
        time.sleep(.1)
    results = conn.execute(
        "SELECT * FROM results WHERE task_id=? ORDER BY index_num", (tid,),
    ).fetchall()
    assert len(results) + job["skipped"] + job["failed"] == job["planned"] == job["done"], job["log"]
    return preview, plan, job, results


def verify(client, conn, name, item, media, packaged=False):
    from qcmix import edit_record

    body = dict(name=name, items=[item])
    if packaged:
        body["subtitle"] = {"gen": {"en": True, "size": "l"}}
    preview, plan, job, results = render(client, conn, body)
    row, picks = preview["rows"][0], plan.entries[0].picks
    assert job["status"] == "done" and job["skipped"] == job["failed"] == 0, job["log"]
    assert len(results) == len(picks) == item["count"]
    cross = name == "cross"
    if packaged:
        assert "字幕（4 句）" in job["log"], job["log"]
        # 仅在临时数据库回滚点内模拟水印删除、旧记录回退和主素材失效。
        conn.execute("SAVEPOINT edit_recovery")
        try:
            conn.execute("DELETE FROM assets WHERE id=?", (item["watermark"]["asset_id"],))
            partial = edit_record.load(conn, results[0])
            assert partial["watermark"] is None and partial["warnings"] and partial["cues"]
            conn.execute("DELETE FROM result_edits WHERE result_id=?", (results[0]["id"],))
            legacy = edit_record.load(conn, results[0])
            assert legacy["warnings"] and not legacy["cues"] and len(legacy["clips"]) == len(SIZES)
            conn.execute("UPDATE media SET status='missing' WHERE id=?",
                         (legacy["clips"][0]["source"]["media_id"],))
            try:
                edit_record.load(conn, results[0])
            except ValueError as exc:
                assert "主轨第 1 段" in str(exc)
            else:
                raise AssertionError("失效的历史源文件被错误接受")
        finally:
            conn.execute("ROLLBACK TO edit_recovery")
            conn.execute("RELEASE edit_recovery")
    if not cross and not packaged:
        assert "流拷贝" in job["log"], job["log"]
    slots = [1] if cross else SIZES
    assert [s["count"] for s in row["slots"]] == slots and int(row["capacity"]) == math.prod(slots)
    assert len(row["preview"]) == min(5, len(results))
    samples, paths, entries, combos = {}, {}, {}, set()
    for result in results:
        segments = json.loads(result["segments"])
        edit = edit_record.load(conn, result)
        assert not edit["warnings"], edit["warnings"]
        assert (edit["width"], edit["height"]) == PORTRAIT and edit["duration"] == len(slots)
        assert len(edit["clips"]) == len(segments)
        assert not edit["music"]
        if packaged:
            assert len(edit["cues"]) == 4 and edit["subtitle_style"]["size"] == "l"
            assert edit["watermark"]["source"]["asset_id"] == item["watermark"]["asset_id"]
        else:
            assert not edit["cues"] and edit["watermark"] is None
        seq = segments[0]["seq"]
        assert seq not in entries and 1 <= seq <= len(results)
        planned = picks[seq - 1]
        assert len(segments) == len(planned) == len(slots)
        for i, (seg, pick) in enumerate(zip(segments, planned, strict=True)):
            expected_round = 2 if name == "repeat" and seq > 36 else 1
            assert (seg["item_index"], seg["ratio"], seg["seq"], seg["round"]) == (0, "9:16", seq, expected_round)
            assert seg["letter"] == "a" and seg["cross_ratio"] == cross
            assert seg["candidate_id"] == pick["id"] and seg["media_id"] == pick["media_id"]
            assert seg["start"] == 0 and seg["end"] == 1, seg
            clip = edit["clips"][i]
            assert clip["source"]["path"] == pick["abs_path"] and clip["candidate_id"] == pick["id"]
            assert (clip["trim_in"], clip["trim_out"], clip["start"], clip["end"]) == (0, 1, i, i + 1)
            if seq <= 5:
                sample = row["preview"][seq - 1]
                assert sample["seq"] == seq and sample["round"] == 1
                shown = sample["segments"][i]
                for field in ("slot_id", "candidate_id", "media_id", "letter", "start", "end", "cross_ratio"):
                    assert shown[field] == seg[field], (field, shown, seg)
        path = Path(result["abs_path"])
        if name == "cycle":
            extra = "达人-" if segments[1]["media_name"] == "S2-A2" else ""
            assert path.stem == result["name"] == f"轮换-{extra}{seq:03d}"
            for sample in preview["name_samples"]:
                if sample["seq"] == seq:
                    assert sample["name"] == path.name
        frames, decoded, meta = read_video(path, len(slots), packaged=packaged)
        expected = [media[s["media_id"]] for s in segments]
        assert decoded == expected, (name, seq, decoded, expected)
        if cross:
            assert decoded == ["WIDE"] and max(frames[0].getpixel((80, 10))) < 12
        combos.add(tuple((s["media_id"], s["start"], s["end"]) for s in segments))
        entries[seq] = dict(seq=seq, planned=[p["id"] for p in planned], segments=segments,
                            frames=decoded, **meta)
        paths[seq] = path
        if seq in SHOW:
            samples[seq] = frames
    decoded_rows = [tuple(entries[k]["frames"]) for k in sorted(entries)]
    count, distinct = len(results), len(combos)
    assert len(set(decoded_rows)) == distinct == row["distinct"] and row["repeated"] == count - distinct
    usage = [dict(sorted(Counter(col).items())) for col in zip(*decoded_rows)]
    if name == "unique":
        assert set(decoded_rows) == set(itertools.product(*LABELS))
        assert len({r[-2:] for r in decoded_rows[:9]}) == 9
        assert all(set(u.values()) == {36 // n} for u, n in zip(usage, SIZES))
    elif name == "repeat":
        assert set(decoded_rows[:36]) == set(itertools.product(*LABELS))
        assert len(set(decoded_rows[36:])) == row["repeated"] == row["overflow"] == 14
        assert decoded_rows[35] != decoded_rows[36]
    elif name == "cycle":
        assert distinct == 12 and decoded_rows[24:] == decoded_rows[12:24] == decoded_rows[:12]
    elif name == "fixed":
        assert distinct == 1 and decoded_rows[0] == tuple(pool[0] for pool in LABELS)
    summary = dict(name=name, mode=item["swap_mode"], scope=item["group_scope"], ratio=row["ratio"],
                   planned=job["planned"], produced=count, distinct=distinct, repeated=count-distinct,
                   skipped=job["skipped"], failed=job["failed"], mixed_groups=False, usage=usage)
    if name == "unique":
        summary["first30"] = [dict(sorted(Counter(col).items())) for col in zip(*decoded_rows[:30])]
        assert [sorted(c.values()) for c in summary["first30"]] == [
            [30], [7, 7, 8, 8], [10] * 3, [10] * 3,
        ]
    print("PASS", summary, flush=True)
    report = dict(summary=summary, request=body, preview=row,
                  files=[entries[k] for k in sorted(entries)])
    return report, samples, paths


def verify_music(client, conn, fid, cross, media):
    """真实混音，分辨全局、批次、单条和片段四个频率。模拟已开跑后临时素材消失。"""
    from qcmix import db, edit_record, music, tasks, utils

    freqs = [1200, 1600, 2000, 2400]
    tracks = []
    for hz in freqs:
        p = db.LIBRARY_ROOT / f"tone{hz}.wav"
        utils.run([utils.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                   f"sine=frequency={hz}:duration=5", str(p)])
        tracks.append(music.save_music(conn, p.name, p.read_bytes())["id"])
    intro = next(mid for mid, name in media.items() if name == "S1-A1")
    body = dict(name="BGM 序号", items=[
        dict(framework_id=cross, group_scope="a", swap_mode="fixed", count=2,
             ratios=["9:16"], fill="black"),
        dict(framework_id=fid, group_scope="a", swap_mode="cycle", count=3,
             ratios=["1:1", "9:16"], allow_mixed_ratio=False),
    ], music=dict(
        enabled=True, track_ids=[tracks[0]], volume=.18, fade_in=0, fade_out=0,
        batch=[dict(framework_id=fid, track_ids=[tracks[1]])],
        singles=[dict(item_index=1, seq=2, track_ids=[tracks[2]])],
        clips=[dict(media_id=intro, track_ids=[tracks[3]])],
    ))
    original = tasks._checked_plan

    def move_after_check(conn, config):
        plan = original(conn, config)
        (db.UPLOAD_DIR / "S2-A1.mp4").rename(db.UPLOAD_DIR / "moved.mp4")
        return plan

    with patch.object(tasks, "_checked_plan", move_after_check):
        preview, plan, job, results = render(client, conn, body)
    assert preview["skipped"] == 3 and job["status"] == "partial", job["log"]
    assert job["planned"] == 8 and job["skipped"] == 4 and job["failed"] == 0
    expected = {
        (0, 1): [1200], (0, 2): [1200],
        (1, 2): [2400, 2000, 2000, 2000], (1, 3): [2400, 1600, 1600, 1600],
    }
    files = []
    for result, ((idx, seq), tones) in zip(results, expected.items(), strict=True):
        segments = json.loads(result["segments"])
        edit = edit_record.load(conn, result)
        assert not edit["warnings"], edit["warnings"]
        expected_music = {"main": tracks[freqs.index(tones[-1])]}
        if idx == 1:
            expected_music["clip"] = tracks[3]
        assert {m["role"]: m["source"]["track_id"] for m in edit["music"]} == expected_music
        assert edit["music_windows"] == ([[0, 1]] if idx else [])
        assert all((s["item_index"], s["ratio"], s["seq"]) == (idx, "9:16", seq) for s in segments)
        _, decoded, meta = read_video(result["abs_path"], len(tones))
        assert decoded == [p["media_name"] for p in plan.entries[2 if idx else 0].picks[seq - 1]]
        with av.open(result["abs_path"]) as movie:
            rate = movie.streams.audio[0].rate
            audio = np.concatenate([f.to_ndarray()[0] for f in movie.decode(audio=0)])
        measured = []
        for i, expected_hz in enumerate(tones):
            # 只在候选测试频率比较功率；忽略保留的原声和切点。
            start = i * rate + rate // 4
            window = audio[start:start + rate // 2]
            power = np.abs(np.fft.rfft(window))[np.array(freqs) // 2] / len(window)
            hz = freqs[int(power.argmax())]
            assert hz == expected_hz and power.max() > .001, (idx, seq, i, power)
            measured.append(hz)
        files.append(dict(seq=seq, item_index=idx, frames=decoded, bgm_hz=measured, **meta))
    print("PASS 四层 BGM，计划 8，跳过 4，实测频率", [f["bgm_hz"] for f in files])
    return dict(summary=dict(name="music", planned=8, produced=4, skipped=4, failed=0),
                request=body, preview=preview, files=files)


def contact_sheet(path, samples, report):
    sheet = Image.new("RGB", (1280, 1060), "#f1f4f8")
    pen = ImageDraw.Draw(sheet)
    pen.text((34, 24), "WAMX    /    1 x 4 x 3 x 3", "#17233e", font(31))
    pen.text((1246, 44), "36 MP4     /     144 MATCHED FRAMES     /     9:16",
             "#156451", font(20), anchor="rm")
    for k, seq in enumerate(SHOW):
        x, y = 34 + 624 * (k % 2), 86 + 322 * (k // 2)
        pen.text((x, y), f"#{seq:02d}", "#17233e", font(25))
        labels = [s["name"] for s in report["files"][seq-1]["segments"]]
        pen.text((x+594, y+14), "PLAN      " + "   /   ".join(labels),
                 "#43546f", font(19), anchor="rm")
        for j, frame in enumerate(samples[seq]):
            sheet.paste(frame.resize((144, 256), Image.Resampling.LANCZOS), (x+150*j, y+40))
    sheet.save(path)


def main(tmp):
    os.environ.update(QCMIX_DATA_ROOT=str(tmp), QCMIX_LIBRARY_DIR=str(tmp / "library"),
                      QCMIX_OUTPUT_DIR=str(tmp / "output"))
    sys.path.insert(0, str(ROOT / "backend"))
    from qcmix import api, db, library

    db.init_db()
    library.migrate()
    db.set_schema_version()
    target = os.environ.get("WAMX_SELECTION_ARTIFACTS")
    out = Path(target) if target else tmp
    out.mkdir(exist_ok=True, parents=True)
    reports = []
    with closing(db.connect()) as conn, TestClient(api.app) as client:
        fid, cross, mark, media = seed(conn)
        for name, n in [("fixed", 36), ("cycle", 36), ("random", 36), ("cross", 1),
                        ("packaged", 1), ("unique", 36), ("repeat", 50)]:
            mode = "unique" if name in ("cross", "packaged", "repeat") else name
            item = dict(framework_id=cross if name == "cross" else fid, count=n,
                        swap_mode=mode, group_scope="a", selection_seed="wamx-render",
                        ratios=["9:16"], allow_mixed_ratio=True, fill="black")
            if name == "cycle":
                cid = conn.execute("SELECT c.id FROM candidates c JOIN media m ON m.id=c.media_id "
                                   "WHERE m.name='S2-A2'").fetchone()[0]
                item.update(name_tpl="轮换-{序号}", name_rules=[dict(candidate_ids=[cid], text="达人")])
            if name == "packaged":
                item["name_tpl"] = "第一组,[样片]'素材-{序号}"
                item["watermark"] = dict(asset_id=mark, position=1, scale=20, opacity=100)
            if name == "repeat":
                check = client.post("/api/tasks/preview", json={"items": [item]}).json()["data"]
                assert check["blocked"] and check["rows"][0]["overflow"] == 14
                blocked = dict(item, **check["items"][0])
                assert client.post("/api/tasks", json={"items": [blocked]}).status_code == 400
                item["overflow_policy"] = "repeat_after_exhaustion"
            report, samples, paths = verify(client, conn, name, item, media, name == "packaged")
            reports.append(report)
            if name == "unique":
                # 同种子的包装样片和去重第 1 条必须取同一套镜头。
                packaged = next(r for r in reports if r["summary"]["name"] == "packaged")
                assert report["files"][0]["frames"] == packaged["files"][0]["frames"]
                contact_sheet(out / "frames.png", samples, report)
                if target:
                    with zipfile.ZipFile(out / "unique-36.zip", "w") as archive:
                        for seq, path in sorted(paths.items()):
                            archive.write(path, f"unique-{seq:02d}.mp4")
        reports.append(verify_music(client, conn, fid, cross, media))
    (out / "stats.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf8")
    if target:
        print(f"证据目录 {out}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-render-") as folder:
        main(Path(folder).resolve())
