"""0.9.12 T17/T18。临时库、本机 FFmpeg 与内存 HTTP，移走原件后分别核验首尾、声音和旋转。"""
from __future__ import annotations

import errno
import gc
import os
import shutil
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import av
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "/api/clip-exports/"


def post(api, route, payload=None, status=200):
    result = api.post(PREFIX + route, json=payload)
    assert result.status_code == status, result.text
    return result.json().get("data")


def preview(api, mid, folder, name, **kw):
    return post(api, "preview", dict(media_id=mid, directory=str(folder), name=name), **kw)


def run(api, check, expected="done"):
    key = check["token"]
    answer = post(api, "start", dict(token=key))
    assert answer["job_id"] == key
    assert post(api, "start", dict(token=key))["job_id"] == key
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        row = api.get(PREFIX + key).json()["data"]
        if row["state"] not in ("queued", "running", "cancelling"):
            assert row["state"] == expected, row
            return row
        time.sleep(0.02)
    raise AssertionError("MP4 编码超时")


def make(ffmpeg, path, shape, rate, *, audio=True, vfr=False):
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
           f"testsrc2=size={shape}:rate={rate}:duration=5"]
    if audio:
        # 每半秒前 100 ms 的声音作为时间标记。
        cmd.extend(["-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000:duration=5",
                    "-af", "volume='if(lt(mod(t,0.5),0.1),1,0)':eval=frame", "-c:a", "aac"])
    if vfr:
        cmd.extend(["-vf", "select='if(lt(t,2),not(mod(n,2)),1)'", "-fps_mode", "vfr"])
    subprocess.run([*cmd, "-c:v", "libx264", "-preset", "ultrafast", "-g", "120", str(path)], check=True)


def import_and_save(api, path, start, end):
    from qcmix import db, library
    with closing(db.connect()) as conn:
        mid = library.import_file(conn, path, make_thumb_img=False)
        conn.commit()
    saved = api.post("/api/clips", json=dict(media_id=mid, start=start, end=end)).json()["data"]
    return saved["media_id"]


def verify_audio(ffmpeg: str, path: Path):
    import numpy as np
    raw = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(path),
                                   "-map", "0:a:0", "-ar", "48000", "-f", "f32le", "-"])
    samples = np.frombuffer(raw, dtype="<f4")
    # 1.23 秒开始，下一声应在 1.50 秒，即本段的 0.27 秒左右。
    for tick in (0.27, 0.77, 2.77, 3.27):
        region = samples[int(48000 * (tick - 0.10)):int(48000 * (tick + 0.05))]
        hit = np.where(np.abs(region) > 0.03)[0]
        assert hit.size and abs(hit[0] / 48000 - 0.10) < 0.025, (path, tick, hit[:1])


def exercise(api, root):
    from qcmix import clip_export as ce, db, utils
    ffmpeg = utils.ffmpeg()
    target = root / "独立 MP4"
    target.mkdir()
    with closing(db.connect()) as conn:
        conn.execute("INSERT INTO scan_roots(dir) VALUES (?)", (str(root),))
        conn.commit()
    setting = api.get("/api/settings/output").json()
    portrait = root / "视频样片.mp4"
    shutil.copyfile(ROOT / "samples" / "sample_source.mp4", portrait)
    for k in [597, 598, 599]:
        mid = import_and_save(api, portrait, k / 100, 6.50)
        check = preview(api, mid, root, portrait.stem)
        assert check["in_scan"] and check["renamed"]
        result = run(api, check)
        out = Path(result["path"])
        assert out.name == "视频样片_" + str(k - 595) + ".mp4", out
        with av.open(str(out)) as stream:
            frames = list(stream.decode(video=0))
            first = frames[0].to_image().getpixel((4, 4))
            last = frames[-1].to_image().getpixel((4, 4))
            assert (first[0] > first[1]) == (k < 599) and last[1] > last[0], (first, last)
        assert portrait.read_bytes() == (ROOT / "samples" / "sample_source.mp4").read_bytes()
        print(f"PASS 非零视频时间戳 {k / 100}–6.50，首尾 RGB={first}/{last}，{len(frames)} 帧，同名避让 {out.name}")
    # 验证取到真实末尾，并对首轮靠近入点的输出模拟校验失败。
    end = utils.duration(portrait)
    answer = api.post("/api/clips", json=dict(media_id=1, start=17.54, end=round(end, 2), to_end=True))
    tail = answer.json()["data"]["media"]
    assert tail["clip_out"] == end
    with closing(db.connect()) as conn:
        conn.execute("INSERT INTO results(task_id,index_num,name,abs_path) VALUES(1,1,?,?)",
                     ("历史成片", str(target / "历史成片.mp4")))
        conn.commit()
    check = preview(api, tail["id"], target, "历史成片")
    assert check["name"] == "历史成片_2.mp4"
    verify_tail = ce._verify
    attempts = []
    def fallback(path, source):
        attempts.append(path)
        if len(attempts) == 1:
            raise ce.EncodingError
        verify_tail(path, source)
    with patch.object(ce, "_verify", side_effect=fallback):
        result = run(api, check)
    assert len(attempts) == 2 and result["path"].endswith("历史成片_2.mp4")
    duration = utils.duration(Path(result["path"]))
    assert abs(duration - tail["duration"]) < .06
    print(f"PASS 来源末尾 {end:.6f}，近点定位校验失败后解码重试，成片 {duration:.6f} 秒，已避开旧成片保留路径")
    for label, shape, rate, sound, vfr, rotate in [
        ("横屏无声", "640x360", 24, False, False, False),
        ("方形脉冲", "320x320", 30, True, False, False),
        ("竖版旋转", "320x180", 60, True, False, True),
        ("变帧率", "180x320", 60, True, True, False),
    ]:
        src = root / (label + ".mp4")
        make(ffmpeg, src, shape, rate, audio=sound, vfr=vfr)
        if rotate:
            rotated = root / "带显示矩阵.mp4"
            utils.run([ffmpeg, "-v", "error", "-display_rotation", "90", "-i", str(src), "-c", "copy", str(rotated)])
            assert any(item.get("rotation") == 90 for item in utils.probe(rotated)["streams"][0]["side_data_list"])
            src = rotated
        mid = import_and_save(api, src, 1.23, 4.56)
        check = preview(api, mid, target, label)
        out = Path(run(api, check)["path"])
        src.rename(src.with_suffix(".moved"))
        info = utils.probe(out)
        assert abs(float(info["format"]["duration"]) - 3.33) < .06
        with av.open(str(out)) as stream:
            assert len(stream.streams) == 1 + int(sound)
            video = stream.streams.video[0]
            dims = [int(x) for x in shape.split("x")]
            assert [video.width, video.height] == (dims[::-1] if rotate else dims)
            assert video.codec_context.name == "h264"
            if sound:
                assert stream.streams.audio[0].codec_context.name == "aac"
                verify_audio(ffmpeg, out)
            times = [frame.time for frame in stream.decode(video=0)]
            assert times[0] == 0 and abs(times[-1] - 3.33) < .09
            if vfr:
                assert len({round((b-a)*1000) for a, b in zip(times, times[1:])}) > 1
        print(f"PASS {label} {video.width}×{video.height}，{rate} fps 来源，移走原片后解码 {len(times)} 帧，"
              f"PTS {times[0]:.4f}–{times[-1]:.4f}，容器 {info['format']['duration']} 秒，音频标记 {sound}")
        if dest := os.environ.get("WAMX_CLIP_EVIDENCE"):
            shutil.copyfile(out, Path(dest) / out.name)

    mid = import_and_save(api, portrait, 1.23, 4.56)
    snapshot = portrait.read_bytes()
    with closing(db.connect()) as conn:
        baseline = list(conn.execute("SELECT * FROM media_items ORDER BY id"))
    for bad in ("", ".", "NUL", "AUX.mp4", "COM¹", "CONIN$", "../bad", "C:\\tmp", "a:b", "尾点.", ".hidden", "长" * 100):
        preview(api, mid, target, bad, status=400)
    preview(api, mid, target / "不存在", "无效", status=400)
    preview(api, mid, "..", "无效", status=400)
    post(api, "start", dict(token="不存在"), status=409)
    with patch.object(ce.os, "access", side_effect=lambda path, mode: path != target):
        preview(api, mid, target, "只读", status=400)
    test = preview(api, mid, target, "满盘")
    space = shutil.disk_usage(target)
    with patch.object(ce.shutil, "disk_usage", return_value=space._replace(free=32)):
        assert not preview(api, mid, target, "不足")["enough"]
        failure = run(api, test, "failed")
        assert "空间" in failure["error"] and failure["failure_stage"] == "destination"
    test = preview(api, mid, target, "中途写满")
    with patch.object(ce.os, "fsync", side_effect=OSError(errno.ENOSPC, "full")):
        failure = run(api, test, "failed")
        assert "空间" in failure["error"] and failure["failure_stage"] == "write"
    with patch.object(ce, "_verify", side_effect=ce.EncodingError):
        assert run(api, preview(api, mid, target, "成品损坏"), "failed")["failure_stage"] == "verify"
    assert not list(target.glob(".wamx-*.part"))
    print("PASS 非法文件名/路径、预检过期、目标不可写、空间不足、写入中 ENOSPC 与成品损坏，失败均无残留")

    # 即使文件系统拒绝删除，也应交代残留位置，不能把半成品当成导出成功。
    cleanup = preview(api, mid, target, "清理失败")
    with (patch.object(ce, "_verify", side_effect=ce.EncodingError),
          patch.object(Path, "unlink", side_effect=PermissionError)):
        warning = run(api, cleanup, "failed")["warning"]
    leftovers = list(target.glob(".wamx-*.part"))
    assert len(leftovers) == 1 and str(leftovers[0]) in warning
    leftovers[0].unlink()
    print("PASS 拒绝清理时回执列出临时文件位置")

    # 真 FFmpeg 启动后取消；同一时间另一个素材应排队，不能提前创建文件。
    check = preview(api, 1, target, "原片取消")
    second = preview(api, mid, target, "排队取消")
    duplicate = preview(api, 1, target, "原片取消")
    key = post(api, "start", {"token": check["token"]})["job_id"]
    deadline = time.monotonic() + 5
    while not ce._jobs[key].process and time.monotonic() < deadline:
        time.sleep(.001)
    process = ce._jobs[key].process
    assert process and process.poll() is None
    post(api, "start", {"token": duplicate["token"]}, status=409)
    queued = post(api, "start", {"token": second["token"]})
    assert queued["state"] == "queued"
    assert post(api, queued["job_id"] + "/cancel")["state"] == "cancelled"
    post(api, key + "/cancel")
    ce._queue.join()
    assert api.get(PREFIX + key).json()["data"]["state"] == "cancelled"
    assert process.poll() is not None and not ce.using_sources()
    assert not list(target.glob(".wamx-*.part"))
    assert not (target / "原片取消.mp4").exists() and not (target / "排队取消.mp4").exists()
    print("PASS 正在转码/等待均可取消，重复提交只运行一次，FFmpeg 已退出，临时文件已清理")

    check = preview(api, mid, target, "掉线")
    displaced = portrait.with_suffix(".moving")
    portrait.rename(displaced)
    assert run(api, check, "failed")["failure_stage"] == "source"
    displaced.rename(portrait)
    check = preview(api, mid, target, "中途被替换")
    verify = ce._verify
    def changed(tmp, src):
        verify(tmp, src)
        portrait.rename(displaced)
        portrait.write_bytes(b"unrelated")
    with patch.object(ce, "_verify", side_effect=changed):
        run(api, check, "failed")
    assert not (target / "中途被替换.mp4").exists()
    assert portrait.read_bytes() == b"unrelated"
    portrait.rename(root / "假同名")
    displaced.rename(portrait)
    assert portrait.read_bytes() == snapshot
    check = preview(api, mid, target, "抢先占名")
    publish = ce._publish
    def race(tmp, dest):
        if dest.name == "抢先占名.mp4":
            with dest.open("xb") as file:
                file.write(b"existing")
        publish(tmp, dest)
    with patch.object(ce, "_publish", side_effect=race):
        out = Path(run(api, check)["path"])
    assert (target / "抢先占名.mp4").read_bytes() == b"existing"
    assert out.name == "抢先占名_2.mp4"
    with patch.object(ce.subprocess, "Popen") as launch:
        post(api, check["token"] + "/open")
        assert launch.call_count == 1 and launch.call_args.args[0][1:] == [str(target)]
        post(api, key + "/open", status=409)
        assert launch.call_count == 1
    print("PASS 打开所在文件夹仅允许成功任务，命令参数核对通过（系统调用替身）")
    assert not list(target.glob(".wamx-*.part"))
    assert setting == api.get("/api/settings/output").json()
    with closing(db.connect()) as conn:
        assert baseline == list(conn.execute("SELECT * FROM media_items ORDER BY id"))
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
    assert not (root / "jianying").exists()
    print("PASS 原件掉线及编码后替换拒绝，提交时重名无覆盖，重试可导出，素材、任务、默认目录、剪映未改动")

    # 离开 TestClient 时正常关闭后端，确认 lifespan 能终止实际编码。
    check = preview(api, 1, target, "正常关闭")
    key = post(api, "start", dict(token=check["token"]))["job_id"]
    deadline = time.monotonic() + 5
    while not ce._jobs[key].process and time.monotonic() < deadline:
        time.sleep(.001)
    assert ce._jobs[key].process
    return ce._jobs[key]


def main():
    with TemporaryDirectory(prefix="wamx-clip-") as td:
        root = Path(td).resolve()
        os.environ.update(QCMIX_DATA_ROOT=str(root), QCMIX_LIBRARY_DIR=str(root / "library"),
                          QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        sys.path.insert(0, str(ROOT / "backend"))
        from qcmix import db, utils
        from qcmix.api import app
        assert db.LIBRARY_ROOT.parent == root and utils.DATA_ROOT == root
        print("backend", db.__file__, "ffmpeg", utils.ffmpeg())
        db.init_db()
        with TestClient(app) as api:
            job = exercise(api, root)
        assert job.state == "cancelled" and job.process is None
        assert not list(job.directory.glob(".wamx-*.part"))
        assert not (job.directory / "正常关闭.mp4").exists()
        print("PASS 本地服务正常退出时取消编码并清理临时文件")
        gc.collect()


if __name__ == "__main__":
    main()
