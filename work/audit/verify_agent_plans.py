"""连接器出片全流程。独立库、合成素材、真实队列与 FFmpeg，不读取用户配置和素材。"""
from __future__ import annotations

import gc
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from verify_selection_render import seed, read_video

ROOT = Path(__file__).resolve().parents[2]


def main(root):
    os.environ.update(QCMIX_DATA_ROOT=str(root), QCMIX_LIBRARY_DIR=str(root / "library"),
                      QCMIX_OUTPUT_DIR=str(root / "渲染 输出"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
    sys.path.insert(0, str(ROOT / "backend"))
    from qcmix import agent_library, agent_plans, agent_outputs, api, db, library, tasks

    assert db.LIBRARY_ROOT.parent == root
    db.init_db()
    library.migrate()
    db.set_schema_version()
    with closing(db.connect()) as conn:
        _, wide, mark, names = seed(conn)
        conn.commit()
    context = dict(permissions={"read", "edit", "render", "results"}, owner="test-pair",
                   output_root=str(tasks.OUTPUT_ROOT))

    def call(op, ctx=context, **arguments):
        return agent_plans.call(op, arguments, ctx)

    def reject(status, op, **kwargs):
        try:
            call(op, **kwargs)
        except HTTPException as exc:
            assert exc.status_code == status, (op, exc.status_code, exc.detail)
        else:
            raise AssertionError(f"应拒绝 {op}")

    def wait(tid):
        for _ in range(600):
            state = call("tasks", task_id=tid)
            if state["status"] not in ("pending", "running", "cancelling"):
                return state
            time.sleep(.1)
        raise AssertionError("渲染超时")

    def candidate_list(ids):
        return [dict(media_id=mid) for mid in ids]

    def item(n, **options):
        return dict(framework_id=fid, count=n, **options)

    mids = list(names)
    assert not call("tasks")["total"]
    assert call("frameworks")["total"] == 2
    reject(409, "framework_save", name="错误", slots=[dict(name="测试", candidates=candidate_list([1, 999]))])
    assert call("frameworks")["total"] == 2
    made = call("framework_save", name="自动选材", slots=[
        dict(name="开场", candidates=candidate_list(mids[:3])),
        dict(name="展示", candidates=candidate_list(mids[3:7])),
        dict(name="结尾", candidates=candidate_list(mids[7:8])),
    ])
    fid, last = made["framework_id"], made["slots"][-1]
    revision = made["revision"]
    short = call("plan_preview", items=[item(20)])
    row = short["rows"][0]
    assert short["blocked"] and (row["capacity"], row["shortfall"]) == (12, 8)
    assert "补 1 段" in row["suggestions"][0]
    reject(400, "task_submit", plan_id=short["plan_id"])
    repeated = call("plan_preview", items=[item(20, overflow_policy="repeat_after_exhaustion")])
    assert repeated["rows"][0]["repeated"] == 8 and not repeated["blocked"]
    stale = call("plan_preview", items=[item(1)])
    latest = call("framework_save", framework_id=fid, revision=revision, slots=[
        dict(id=last["id"], candidates=candidate_list(mids[8:9]))])
    reject(409, "framework_save", framework_id=fid, revision=revision, name="并发修改")
    reject(409, "task_submit", plan_id=stale["plan_id"])
    reject(409, "task_submit", plan_id=short["plan_id"])
    for n in (20, 24, 25):
        report = call("plan_preview", items=[item(n)])
        assert report["blocked"] == (n > 24)
        assert report["rows"][0]["capacity"] == 24 and report["rows"][0]["distinct"] == min(n, 24)
        assert report["rows"][0]["shortfall"] == max(0, n-24)
    gaps = call("plan_preview", items=[item(1, group_scope="c"), item(1)])
    assert gaps["blocked"] and gaps["skipped"] == 1
    reject(400, "task_submit", plan_id=gaps["plan_id"])
    reject(400, "plan_preview", items=[item(1)], output_dir=str(root / "unauthorized"))
    reject(400, "plan_preview", items=[item(True)])
    reject(400, "plan_preview", items=[item(1, vary=dict(intro="../../bad"))])
    reject(409, "task_submit", plan_id=report["plan_id"], ctx=dict(context, owner="other"))
    reject(403, "task_submit", plan_id=report["plan_id"], ctx=dict(context, permissions={"read"}))
    assert not call("tasks")["total"]
    print("PASS 原子搭建、版本冲突、多比例缺口、12 → 24、显式超量、参数与权限边界")

    clip = api.save_clip(api.ClipIn(media_id=mids[0], start=.1, end=.9))["data"]
    by_rule = call("framework_save", name="自动补片", slots=[
        dict(name="自动", rule=dict(ratio="9:16"), fill_limit=5),
        dict(name="手动", candidates=candidate_list([mids[0]])),
    ])
    auto, manual = by_rule["slots"]
    chosen = auto["candidates"][0]
    assert chosen["media_id"] == clip["media_id"]
    edited = call("framework_save", framework_id=by_rule["framework_id"], revision=by_rule["revision"],
                  slot_order=[manual["id"], auto["id"]],
                  slots=[dict(id=auto["id"], candidates=[dict(id=chosen["id"], letter="b")])])
    assert edited["slots"][1]["candidates"][0]["letter"] == "b"
    duplicate = dict(media_id=chosen["media_id"])
    action = dict(framework_id=by_rule["framework_id"], revision=edited["revision"],
                  slots=[dict(id=auto["id"], candidates=[duplicate])])
    reject(409, "framework_save", **action)
    duplicate["allow_duplicate"] = True
    call("framework_save", **action)
    check = call("plan_preview", items=[dict(framework_id=by_rule["framework_id"], group_scope="all", count=2)])
    assert check["rows"][0]["capacity"] == 1 and check["rows"][0]["shortfall"] == 1
    proof = call("plan_preview", items=[item(1, watermark=dict(asset_id=mark))])
    with closing(db.connect()) as conn:
        image = db.LIBRARY_ROOT / conn.execute("SELECT path FROM assets WHERE id=?", (mark,)).fetchone()[0]
    image.write_bytes(image.read_bytes() + b"changed")
    reject(409, "task_submit", plan_id=proof["plan_id"])
    before = call("plan_preview", items=[item(1)])
    source = db.UPLOAD_DIR / (names[mids[0]] + ".mp4")
    backup = source.with_suffix(".moved")
    source.rename(backup)
    try:
        reject(409, "task_submit", plan_id=before["plan_id"])
        assert call("plan_preview", items=[item(1)])["rows"][0]["capacity"] == 16
    finally:
        backup.rename(source)
    print("PASS 自动补片、候选编辑与排序、包装文件变化、素材缺失和旧计划失效")

    p1 = call("preset_save", revision=0, action="create", scope="global", name="统一",
              settings=dict(taskNamePreset="short", taskSubtitle=dict(block=dict(en=False))))
    reject(409, "preset_save", revision=0, action="unbind", scope="global")
    p2 = call("preset_save", revision=1, action="create", scope=str(fid), name="单框架",
              settings=dict(taskNamePreset="custom", taskNameTpl="测试-{序号}", taskSubtitle=dict(block=dict(en=False))))
    assert call("presets", preset_id=p2["preset_id"])["profile"]["settings"]["taskNameTpl"] == "测试-{序号}"
    reject(409, "preset_save", revision=2, action="delete", preset_id=p2["preset_id"])
    grouped = call("plan_preview", items=[item(1), dict(framework_id=wide, ratios=["16:9"], count=1)])
    assert [s["preset_id"] for s in grouped["scopes"]] == [p2["preset_id"], p1["preset_id"]]
    draft = call("draft_save", items=[item(2)], name="初稿", preset_id=p1["preset_id"])
    key = dict(draft_id=draft["draft_id"], revision=1)
    assert call("drafts")["items"][0] == draft
    outdated = call("plan_preview", **key)
    update = call("draft_save", **key, name="手动检查", items=[item(2)])
    assert update["preset_id"] == draft["preset_id"] and update["revision"] == 2
    reject(409, "draft_save", **draft)
    reject(409, "task_submit", plan_id=outdated["plan_id"])
    stale_preset = call("plan_preview", items=[item(1)])
    call("preset_save", action="update", preset_id=p1["preset_id"], revision=2, name="已改统一")
    reject(409, "task_submit", plan_id=stale_preset["plan_id"])
    with patch.object(agent_outputs, "TTL", -1):
        expired = call("plan_preview", items=[item(1)])
    reject(409, "task_submit", plan_id=expired["plan_id"])
    key["revision"] = 2
    plan = call("plan_preview", **key)
    reject(409, "task_submit", plan_id=plan["plan_id"], ctx=dict(context, output_root=str(root / "outside")))
    if os.name != "nt":
        folder = tasks.OUTPUT_ROOT / "task_1"
        folder.parent.mkdir(parents=True, exist_ok=True)
        outside = root / "outside"
        outside.mkdir()
        folder.symlink_to(outside, target_is_directory=True)
        try:
            call("task_submit", plan_id=plan["plan_id"])
        except ValueError as exc:
            assert "输出目录" in str(exc)
        else:
            raise AssertionError("任务目录不可经过链接")
        assert not call("tasks")["total"] and not list(outside.iterdir())
        folder.unlink()
    print("PASS 单框架/统一预设作用域、草稿乐观锁与修改保留、旧预检及跨输出位置拒绝")

    def submit(_):
        return call("task_submit", plan_id=plan["plan_id"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(submit, range(4)))
    assert sum(not reply["reused"] for reply in replies) == 1
    tid = replies[0]["task_id"]
    assert {r["task_id"] for r in replies} == {tid}
    done = wait(tid)
    assert done["status"] == "done" and done["result_count"] == 2, api.task_get(tid)["data"]["log"]
    assert call("tasks")["total"] == 1
    assert call("results", task_id=tid, limit=1)["total"] == 2
    output = call("results", task_id=tid, with_segments=True)["items"]
    assert "abs_path" not in output[0]
    allowed = dict(context, permissions=context["permissions"] | {"files", "destructive"})
    files = call("results", task_id=tid, ctx=allowed)["items"]
    for video, row in zip(files, output, strict=True):
        assert video["name"].startswith("测试-")
        _, decoded, _ = read_video(Path(video["abs_path"]), 3)
        assert list(decoded) == [names[seg["media_id"]] for seg in row["segments"]]
    assert len({tuple(s["media_id"] for s in r["segments"]) for r in output}) == 2
    operations = dict(task_id=tid, ids=[output[0]["id"]])
    assert call("results_manage", action="rename", prefix="已验-", **operations)["renamed"] == 1
    with patch("qcmix.results_ops.time.strftime", return_value="20261229-100000"):
        manifest = call("results_manage", action="export", **operations)
        other = call("results_manage", action="export", **operations)
    assert manifest["name"] != other["name"]
    assert "path" not in manifest and manifest["count"] == 1
    started = call("results_manage", action="to_library", **operations)
    for _ in range(300):
        back = agent_library.call("library_job", dict(job_id=started["job_id"]), context)
        if back["state"] == "done":
            break
        time.sleep(.05)
    assert back["state"] == "done" and back["added"] == 1 and len(back["media_ids"]) == 1, back
    reject(409, "results_manage", action="rename", prefix="禁止-", **operations)
    reject(403, "results_remove", **operations)
    remaining = call("results", task_id=tid, ctx=allowed)["items"]
    assert call("results_remove", ctx=allowed, **operations)["deleted"] == 1
    assert Path(remaining[0]["abs_path"]).is_file()
    print("PASS 多伙伴并发同计划仅一次，真实 2 条成片逐段独立解码、回库与引用保护")

    # 制造一条受控失败，保留另一条真实成片，重试时只渲染未成功的位置。
    original = tasks._render_verified
    calls = []
    def fail_second(*args, **kwargs):
        calls.append(True)
        if len(calls) == 2:
            raise ValueError("测试故障")
        return original(*args, **kwargs)

    partial_plan = call("plan_preview", items=[item(2)])
    with patch.object(tasks, "_render_verified", fail_second):
        partial = call("task_submit", plan_id=partial_plan["plan_id"])["id"]
        assert wait(partial)["status"] == "partial"
    retry = call("task_retry", task_id=partial)
    assert call("task_retry", task_id=partial)["reused"]
    result = wait(retry["id"])
    assert result["status"] == "done" and result["planned"] == result["done"] == result["result_count"] == 1, result
    assert call("results", task_id=retry["id"], with_segments=True)["items"][0]["segments"][0]["seq"] == 2
    with patch.object(tasks, "enqueue") as enqueue:
        pending = call("task_submit", plan_id=call("plan_preview", items=[item(1)])["plan_id"])
        assert enqueue.call_count == 1
        reject(409, "framework_save", framework_id=fid, revision=latest["revision"], name="排队更名")
        assert call("task_cancel", task_id=pending["id"])["status"] == "cancelled"
    reject(409, "framework_delete", framework_id=fid, revision=latest["revision"], ctx=allowed)
    print("PASS 部分失败只重试原序号，取消、队列引用、删除边界")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-plans-") as tmp:
        try:
            main(Path(tmp).resolve())
        finally:
            gc.collect()
