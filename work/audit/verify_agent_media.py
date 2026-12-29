"""在隔离媒体库以合成红、绿、蓝视频验证连接器的媒体工具与授权。"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import av
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
OWNER = "isolated"
ALL = {"read", "frames", "files", "analyze"}


def call(name, *, permissions=ALL, owner=OWNER, **args):
    from qcmix import agent_media
    return agent_media.call(name, args, dict(owner=owner, permissions=permissions))


def rejects(name, *, status=None, **args):
    try:
        call(name, **args)
    except HTTPException as exc:
        assert status == exc.status_code, exc
    except ValueError:
        assert status is None
    else:
        raise AssertionError(f"unexpected success: {name}")


def done(jid, offset=0, limit=4):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        result = call("media_sample_result", job_id=jid, offset=offset, limit=limit)
        if isinstance(result, tuple):
            return result
        assert result["status"] in ("queued", "running"), result
        time.sleep(.025)
    raise AssertionError("sampling timeout")


def seed(conn):
    from qcmix import clips, db, library, utils

    path = db.LIBRARY_ROOT / "样片 三色.mp4"
    cmd = [utils.ffmpeg(), "-loglevel", "error", "-nostdin"]
    for color in ("red", "green", "blue"):
        cmd += ["-f", "lavfi", "-i", f"color=c={color}:duration=1:size=1280x720:rate=25"]
    cmd += ["-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0", "-c:v", "libx264",
            "-threads", "2", "-g", "25", "-sc_threshold", "0", str(path)]
    utils.run(cmd)
    mid = library.import_file(conn, path, make_thumb_img=False)
    conn.commit()
    clip_id = clips.save(conn, dict(media_id=mid, start=1, end=2))["media_id"]
    return path, mid, clip_id


def inspect(path, mid, clip_id):
    from qcmix import agent_media

    assert all("$ref" not in json.dumps(x[1]) for x in agent_media.TOOLS.values())
    reply = call("media_info", media_ids=[mid, clip_id, 100], permissions={"read"})
    assert str(path) not in json.dumps(reply, ensure_ascii=False)
    info, clip, missing = reply["items"]
    assert info["available"] and info["duration"] == 3 and info["fps"] == 25
    assert clip["available"] and clip["duration"] == 1 and clip["clip_in"] == 1
    assert not missing["available"] and info["revision"] != clip["revision"]
    assert call("media_original", media_id=mid, permissions={"files"})["path"] == str(path)
    rejects("media_original", media_id=clip_id)
    rejects("media_original", media_id=mid, permissions={"read", "frames"}, status=403)
    rejects("media_sample", media_id=mid, permissions={"read", "files"}, status=403)
    rejects("media_info", media_ids=[mid], permissions=set(), status=403)
    rejects("media_info", media_ids=[mid] * 13)
    rejects("media_info", media_ids=[True])
    rejects("media_original", media_id=mid, path=str(path))
    rejects("media_sample", media_id=mid, count=25)
    rejects("media_sample", media_id=mid, max_edge=721)
    rejects("media_sample", media_id=mid, mode="timestamps", timestamps=[2, 1])
    rejects("media_sample", media_id=mid, mode="timestamps", timestamps=[3])
    rejects("media_sample", media_id=mid, mode="timestamps", timestamps=[0], count=1)
    rejects("media_sample", media_id=mid, mode="timestamps", timestamps=[float("nan")])
    rejects("media_sample", media_id=clip_id, end=1.01)
    rejects("media_sample", media_id=clip_id, revision=info["revision"], status=409)
    print("PASS 元数据、引用片段与授权分离，拒绝越界、任意路径、无效时间和过量请求")
    return info, clip


def colors(page, *, edge):
    result, images = page
    assert len(images) <= 4 and result["status"] == "done"
    channels = []
    for frame, image in zip(result["frames"], images, strict=True):
        assert image["type"] == "image" and image["mimeType"] == "image/jpeg"
        data = base64.b64decode(image["data"], validate=True)
        assert frame["bytes"] == len(data) <= 96 * 1024
        with av.open(io.BytesIO(data), format="mjpeg") as src:
            picture = next(src.decode(video=0))
            assert frame["width"] == picture.width and frame["height"] == picture.height
            assert max(picture.width, picture.height) <= edge
            channels.append(int(picture.to_ndarray(format="rgb24").mean(axis=(0, 1)).argmax()))
    return channels


def frames(mid, clip_id):
    from qcmix import agent_media

    args = dict(media_id=mid, count=6, max_edge=720)
    job = call("media_sample", **args)
    assert job["status"] == "queued" and "frames" not in job
    jid = job["job_id"]
    assert call("media_sample", **args)["job_id"] == jid
    rejects("media_sample_result", job_id=jid, owner="other")
    rejects("media_sample_result", job_id=jid, permissions={"read"}, status=403)
    rejects("media_sample_result", job_id=jid, limit=5)
    page = done(jid)
    assert page[0]["total"] == 6 and page[0]["next_offset"] == 4
    assert colors(page, edge=720) == [0, 0, 1, 1]
    last = done(jid, offset=4)
    assert last[0]["next_offset"] is None and colors(last, edge=720) == [2, 2]
    timestamp = call("media_sample", media_id=mid, mode="timestamps", timestamps=[0, 1, 2], max_edge=160)
    page = done(timestamp["job_id"])
    assert colors(page, edge=160) == [0, 1, 2]
    assert [f["time"] for f in page[0]["frames"]] == [0, 1, 2]
    sample = call("media_sample", media_id=mid, mode="keyframe", count=6)
    page = done(sample["job_id"])
    assert colors(page, edge=480) == [0, 1, 2] and all(f["keyframe"] for f in page[0]["frames"])
    for mode in ["keyframe", "uniform", "timestamps"]:
        extra = dict(timestamps=[0, .05, .5, .99]) if mode == "timestamps" else {}
        page = done(call("media_sample", media_id=clip_id, mode=mode, **extra)["job_id"])
        assert page[0]["total"] >= 1 and all(0 <= f["time"] < 1 for f in page[0]["frames"])
        assert set(colors(page, edge=480)) == {1}
    other = call("media_sample", media_id=mid, owner="other", count=1)
    hold = agent_media._jobs[jid]
    agent_media.cancel_samples(OWNER)
    rejects("media_sample_result", job_id=jid)
    assert not hold.frames and hold.cancelled.is_set()
    assert other["job_id"] in agent_media._jobs
    agent_media.cancel_samples("other")
    assert not agent_media._jobs
    print("PASS 均匀、关键帧和指定时间采样，独立解码验证像素、大小、片段边界、分页、复用与撤权")


def analyses(conn, info, clip):
    mid = info["media_id"]
    save = dict(media_id=mid, revision=info["revision"], analysis_version=0, summary="三色样例",
                basis="frames", tags=["合成"], model="离线测试",
                scenes=[dict(start=i, end=i + 1, description=color) for i, color in enumerate("红绿蓝")])
    rejects("analysis_save", **save, permissions={"read"}, status=403)
    for invalid in [dict(summary="  "), dict(raw_path="unknown"), dict(tags=["x"] * 33),
                    dict(scenes=[dict(start=1, end=4, description="out")]),
                    dict(scenes=list(reversed(save["scenes"])))]:
        rejects("analysis_save", **{**save, **invalid})
    first = call("analysis_save", **save)
    assert first["analysis_version"] == 1
    rejects("analysis_save", **save, status=409)
    assert not call("analysis_get", media_id=clip["media_id"])["cached"]
    got = call("analysis_get", media_id=mid, permissions={"read"}, limit=2)
    assert got["cached"] and got["scenes"] == save["scenes"][:2] and got["next_offset"] == 2
    assert call("analysis_get", media_id=mid, offset=2)["scenes"] == save["scenes"][2:]
    def update(name):
        try:
            return call("analysis_save", **{**save, "analysis_version": 1, "model": name})["analysis_version"]
        except HTTPException as exc:
            return exc.status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(update, ("甲", "乙"))) == [2, 409]
    got = call("media_info", media_ids=[mid], permissions={"read"})["items"][0]
    assert got["analysis_version"] == 2 and got["summary"] == save["summary"] and got["scene_count"] == 3
    assert not conn.execute("SELECT 1 FROM media_tags").fetchone()
    assert conn.execute("SELECT note FROM media WHERE id=?", (mid,)).fetchone()[0] == ""
    print("PASS 结构化写回、按页读取、纯文本复用与并发冲突，不覆盖用户备注及标签")


def invalidate(conn, path, info, clip):
    from qcmix import agent_media, media_paths

    mid = info["media_id"]
    jid = call("media_sample", media_id=mid, count=1)["job_id"]
    done(jid)
    # 变更文件内容后，旧帧、旧分析和原件不再可读。文件重新核对后仍不可复用旧分析。
    path.write_bytes(path.read_bytes() + b"changed")
    rejects("media_sample_result", job_id=jid)
    rejects("media_original", media_id=mid)
    rejects("analysis_get", media_id=mid)
    assert not call("media_info", media_ids=[mid])["items"][0]["available"]
    media_paths.remember(conn, mid, media_paths.snapshot(path))
    conn.commit()
    assert not call("analysis_get", media_id=mid)["cached"]
    rejects("media_sample_result", job_id=jid, status=409)
    rejects("analysis_save", media_id=mid, revision=info["revision"], analysis_version=2,
            summary="stale", status=409)
    agent_media.cancel_samples(OWNER)
    other = path.with_name("other.mp4")
    path.rename(other)
    if os.name != "nt":
        path.symlink_to(other)
    rejects("media_original", media_id=mid)
    conn.execute("DELETE FROM clips WHERE id=?", (clip["media_id"],))
    conn.execute("DELETE FROM media WHERE id=?", (mid,))
    assert not conn.execute("SELECT * FROM agent_media_analysis").fetchone()
    conn.commit()
    print("PASS 原件变更、失效、重关联、删除时拦截旧分析与采样，清理关联缓存")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-media-test-") as root:
        os.environ["QCMIX_DATA_ROOT"] = str(Path(root).resolve())
        os.environ["QCMIX_LIBRARY_DIR"] = str(Path(root).resolve() / "library")
        from qcmix import db

        assert db.LIBRARY_ROOT.parent == Path(root).resolve()
        db.init_db()
        with closing(db.connect()) as conn:
            path, mid, clip_id = seed(conn)
            info, clip = inspect(path, mid, clip_id)
            frames(mid, clip_id)
            analyses(conn, info, clip)
            invalidate(conn, path, info, clip)
