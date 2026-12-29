"""本地连接器素材库验收。只有临时资源库、合成视频、静音音轨和纯色图。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import gc
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def verify(root):
    inputs = root / "授权 目录"
    out = root / "选段 导出"
    out.mkdir()
    inputs.mkdir()
    example = inputs / "内层"
    example.mkdir()
    os.environ.update(QCMIX_DATA_ROOT=str(root), QCMIX_LIBRARY_DIR=str(root / "library"),
                      QCMIX_OUTPUT_DIR=str(out), WAMX_JY_SESSION="", WAMX_UPDATE_DISABLE="1")
    from qcmix import agent_ingest as jobs, agent_library as agent, db, utils
    db.init_db()
    ctx = dict(permissions={"read", "organize", "import", "render", "destructive"},
               roots=[str(inputs)], output_root=str(out), owner="local")

    def call(name, /, **args):
        reply = agent.call(name, args, ctx)
        assert str(root) not in json.dumps(reply, ensure_ascii=False), name
        return reply

    def reject(name, /, status=None, who=None, **args):
        try:
            agent.call(name, args, who or ctx)
        except (ValueError, HTTPException) as exc:
            if status:
                assert getattr(exc, "status_code", None) == status, (name, exc)
        else:
            raise AssertionError((name, args))

    def wait(job, state="done", **kwargs):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            reply = call("library_job", **job, **kwargs)
            if reply["state"] not in ("queued", "running", "cancelling"):
                assert reply["state"] == state, reply
                return reply
            time.sleep(0.02)
        raise AssertionError("任务超时")

    def item(mid):
        return call("media_get", ids=[mid])["items"][0]

    def target(row):
        return dict(id=row["id"], revision=row["revision"])

    def group(kind, name):
        return call("collection_edit", kind=kind, name=name, action="create")

    def generate(dest, *args):
        utils.run([utils.ffmpeg(), "-nostdin", "-v", "error", *args, str(dest)])

    movie = example / "01 夏日.mp4"
    generate(movie, "-f", "lavfi", "-i", "color=red:s=160x288:r=25:d=1.5", "-f", "lavfi", "-i",
             "color=blue:s=160x288:r=25:d=1.5", "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
             "-c:v", "libx264", "-pix_fmt", "yuv420p")
    shutil.copy(movie, example / "02.mov")
    shutil.copy(movie, root / "外部.mp4")
    try:
        (inputs / "指向外部.mp4").symlink_to(root / "外部.mp4")
        (inputs / "另一个目录").symlink_to(root, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
    (inputs / "坏.mp4").write_text("not video")
    (inputs / "drop.txt").write_text("ignored")
    (inputs / ".private.mp4").write_bytes(movie.read_bytes())
    generate(inputs / "封面.png", "-f", "lavfi", "-i", "color=black:s=90x160", "-frames:v", "1")
    generate(inputs / "静音.wav", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1")

    assert len(agent.TOOLS) == 15
    for tool, (_, schema, _) in agent.TOOLS.items():
        assert schema["additionalProperties"] is False and "$defs" not in schema
        reject(tool, arbitrary_access=True)
    rid = call("library_overview")["roots"][0]["root_id"]
    guest = dict(ctx, permissions={"read"})
    assert agent.call("library_overview", {}, guest)["roots"] == []
    reject("scan", 403, guest, root_id=rid)
    reject("scan", who=dict(ctx, owner="another"), root_id=rid)
    reject("scan", who=dict(ctx, roots=[]), root_id=rid)
    for value in ("../外部.mp4", "..\\外部.mp4", "指向外部.mp4", "另一个目录/外部.mp4", "不存在",
                  str(movie), "drop.txt", "c:\\x.mp4", "//host/share", "in.mp4:stream", ".private.mp4", "NUL.mp4"):
        reject("scan", root_id=rid, relative=value)
    reject("scan", root_id=rid, copy=True)
    reject("scan", root_id=rid, kind="music")
    reject("scan", root_id=rid, folder_id=99)
    reject("media_list", limit=True)
    reject("media_list", limit=51)
    reject("media_list", added="fresh")
    reject("media_get", ids=[])
    print("PASS 工具定义、类型、目录授权、越界路径、链接和文件类型限制")

    first = group("folder", "分组 A")
    second = group("folder", "分组 B")
    mid_tag = group("media_tag", "高光")
    music_tag = group("music_tag", "高光")
    reject("collection_edit", action="create", kind="folder", name=" 分组 B ")
    reject("collection_edit", action="create", kind="media_tag", name="高光")
    reject("collection_edit", action="create", kind="music_tag", name="高光", color="url(anything)")
    folders = call("collections", kind="folder")
    both = [second["id"], first["id"]]
    reorder = dict(action="reorder", kind="folder", ids=both, revision=folders["order_revision"])
    call("collection_edit", **reorder)
    reject("collection_edit", 409, **reorder)
    check = call("collections", kind="folder", limit=1)
    assert check["items"][0]["id"] == second["id"] and check["next_offset"] == 1
    reject("collection_edit", 409, kind="folder", action="rename", name="新分组", **target(second))
    second = call("collection_edit", kind="folder", action="rename", name="新分组", **target(check["items"][0]))
    call("collection_edit", kind="folder", action="delete_empty", **target(second))
    with closing(db.connect()) as conn, conn:
        conn.execute("INSERT INTO frameworks(name) VALUES('框架')")
        conn.execute("INSERT INTO slots(framework_id,name,position,auto_rule) VALUES (1,'镜头',0,?)",
                     (json.dumps({"tags": ["高光"]}),))
    reject("collection_edit", kind="media_tag", action="rename", name="新标签", **target(mid_tag))
    print("PASS 文件夹、标签、分域、排序、同名保护、过期修改和规则引用")

    base = dict(root_id=rid, folder_id=first["id"])
    job = call("scan", **base)
    reject("library_job", 404, dict(ctx, owner="another"), **job)
    report = wait(job, "partial", limit=1)
    assert report["total"] == 3 and report["added"] == 2 and report["failed"] == 1 and report["next_offset"] == 1
    a, b = call("library_job", **job)["media_ids"]
    assert item(a)["name"] == "01 夏日" and item(b)["available"]
    report = wait(call("scan", root_id=rid, relative="内层", kind="clip"))
    assert report["skipped"] == 2 and report["added"] == 0 and item(a)["kind"] == "video"
    copied = wait(call("scan", **base, relative="内层/01 夏日.mp4", kind="clip", copy=True))["media_ids"][0]
    assert item(copied)["kind"] == "clip" and item(copied)["id"] != a
    assert wait(call("scan", root_id=rid, relative="封面.png", kind="asset"))["added"] == 1
    assert call("collections", kind="asset")["items"][0]["exists"]
    assert wait(call("scan", root_id=rid, relative="静音.wav", kind="music"))["added"] == 1
    track = call("collections", kind="music")["items"][0]
    reject("media_edit", target="music", items=[target(track)], tag_ids=[mid_tag["id"]])
    call("media_edit", target="music", name="无声", favorite=True, items=[target(track)], tag_ids=[music_tag["id"]])
    track = call("collections", kind="music")["items"][0]
    assert track["name"] == "无声" and track["favorite"] and track["tags"][0]["id"] == music_tag["id"]
    print("PASS 真实异步扫描、失败分离、媒体复用、单视频复制、包装图及音乐入库和音乐整理")

    for stop in ("cancel", "revoke"):
        started = threading.Event()
        release = threading.Event()

        def hold(*args):
            started.set()
            assert release.wait(8)

        with patch.object(jobs, "_check_container", hold):
            pending = call("scan", root_id=rid, relative="内层/01 夏日.mp4", copy=True)
            assert started.wait(8)
            reject("scan", 409, root_id=rid, relative="内层")
            if stop == "cancel":
                assert call("scan_cancel", **pending)["stopping"]
            else:
                agent.cancel_imports(ctx["owner"])
            release.set()
            assert wait(pending, "canceled")["media_ids"] == []
    print("PASS 并行扫描限制、按任务取消、撤权中止")

    ids = [target(item(i)) for i in (a, b)]
    reject("media_edit", items=ids, rating=6)
    reject("media_edit", items=ids, tag_ids=[music_tag["id"]])
    reject("media_edit", items=ids, folder_id=999)
    call("media_edit", items=ids, rating=5, note="标记", tag_ids=[mid_tag["id"]], folder_id=None, kind="clip")
    reject("media_edit", 409, items=ids, rating=3)
    selected = call("media_list", favorites=True, tag_id=mid_tag["id"], unfiled=True, kind="clip", sort="name")
    assert selected["total"] == 2 and selected["items"][0]["revision"] == item(a)["revision"]
    reject("media_edit", 409, items=[target(item(a)),ids[1]], rating=1)
    assert item(a)["rating"] == 5
    current = [target(item(a))]
    def attempt(note):
        try:
            call("media_edit", items=current, note=note, kind="video")
        except HTTPException as exc:
            return exc.status_code
        return 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ["并行 A","并行 B"])) == [200, 409]
    print("PASS 筛选、批量分组与修改、冲突全回滚、并发仅一次成功")

    reject("clip_save", media_id=a, start=0, end=0.49)
    reject("clip_save", media_id=a, start=0.001, end=2)
    reject("clip_save", media_id=a, start=0, end=4)
    clip = call("clip_save", media_id=a, start=0.5, end=2.5)
    cid = clip["media_id"]
    assert clip["media"]["duration"] == 2 and item(cid)["source_id"] == a
    trim = call("clip_save", media_id=cid, start=0.25, end=1)
    assert trim["media"]["clip_in"] == 0.75 and trim["media"]["clip_out"] == 1.5
    duplicate = call("clip_save", media_id=cid, start=0.75, end=1.5, relative=False)
    assert duplicate["reused"] and duplicate["media_id"] == trim["media_id"]
    call("media_edit", items=[target(item(a)), target(item(cid))], name="组合改名")
    assert item(a)["name"] == item(cid)["name"] == "组合改名"
    with closing(db.connect()) as conn, conn:
        conn.execute("INSERT INTO candidates(slot_id,media_id,position,letter) VALUES(1,?,0,'a')", (cid,))
    used = call("media_list", slot_id=1, added="added")
    assert used["total"] == 1 and used["items"][0]["groups"] == ["a"]
    assert call("media_list", slot_id=1, added="fresh")["total"] == 4
    reject("clip_export", media_id=cid, name="../越界")
    assert wait(call("clip_export", media_id=cid, name="裁剪 01"))["size"] > 0
    assert abs(utils.duration(out / "裁剪 01.mp4") - 2) < 0.1
    split = wait(call("media_split", media_id=a))
    assert split["added"] >= 2 and item(split["media_ids"][0])["parent_id"] == a
    split_again = wait(call("media_split", media_id=a))
    assert split_again["media_ids"] == split["media_ids"] and not split_again["added"]
    print("PASS 精细裁剪、重裁剪与复用、槽位 A 组、MP4 真实导出、自动拆条")

    assert not call("media_removal_preview", ids=[a])["allowed"]
    assert not call("media_removal_preview", ids=[cid])["allowed"]
    draft = json.dumps({"items": [{"vary": {"intro": b}}]})
    with closing(db.connect()) as conn, conn:
        conn.execute("INSERT INTO settings(key,value) VALUES('agent.draft.abc',?)", (draft,))
    assert not call("media_removal_preview", ids=[b])["allowed"]
    token = call("media_removal_preview", ids=[copied])["token"]
    reject("media_remove", 403, guest, ids=[copied], token=token)
    call("media_edit", items=[target(item(copied))], note="变化")
    reject("media_remove", 409, ids=[copied], token=token)
    token = call("media_removal_preview", ids=[copied])["token"]
    reject("media_remove", ids=[copied], token=token, remove_file=True)
    assert not call("media_remove", ids=[copied], token=token)["files_deleted"]
    assert list(db.UPLOAD_DIR.glob("*.mp4")) and movie.is_file()
    reject("media_get", ids=[copied])
    print("PASS 原件保护、候选、引用片段、草稿、移出预检和旧令牌失效")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-agent-library-") as folder:
        try:
            verify(Path(folder).resolve())
        finally:
            # Windows 上先释放由旧库入口创建、仍在引用环内的 SQLite 句柄。
            gc.collect()
