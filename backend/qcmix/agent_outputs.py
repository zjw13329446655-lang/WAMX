"""短期搭配计划与真实 WAMX 出片队列。同计划仅可入队一次。"""
from __future__ import annotations

import json
from contextlib import closing
import time
import uuid
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from . import db, edit_record, media_paths, naming, pack_presets, results_ops, selection, tasks
from .agent_frameworks import ID, Input, Page
from .agent_packaging import Draft, make_body

_CACHE = {}
_LOCK = Lock()
TTL = 15 * 60
DRAFT = "agent.draft."


class DraftQuery(Page):
    draft_id: pack_presets.ProfileID | None = None


class DraftDelete(Input):
    draft_id: pack_presets.ProfileID
    revision: ID


class Submit(Input):
    plan_id: pack_presets.ProfileID


class TaskQuery(Page):
    task_id: ID | None = None


class Task(Input):
    task_id: ID


class Results(Page):
    task_id: ID
    with_segments: bool = False


class Manage(Input):
    task_id: ID
    ids: list[ID] = Field(min_length=1, max_length=100)
    action: Literal["rename", "to_library", "export"]
    prefix: str = Field("", max_length=60)
    find: str = Field("", max_length=60)
    replace: str = Field("", max_length=60)


class Remove(Input):
    task_id: ID
    ids: list[ID] = Field(min_length=1, max_length=100)


def _draft(conn, did, revision=None):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (DRAFT + did,)).fetchone()
    if not row:
        raise HTTPException(404, "草稿不存在")
    data = json.loads(row[0])
    if revision is not None and data["revision"] != revision:
        raise HTTPException(409, "其他窗口或伙伴已修改草稿，请重新读取")
    return data


def drafts(req, ctx):
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        if req.draft_id:
            return _draft(conn, req.draft_id)
        rows = conn.execute("SELECT value FROM settings WHERE key LIKE 'agent.draft.%' "
                            "ORDER BY rowid DESC LIMIT ? OFFSET ?", (req.limit, req.offset))
        count = conn.execute("SELECT count(*) FROM settings WHERE key LIKE 'agent.draft.%'").fetchone()[0]
        return dict(total=count, items=[json.loads(r[0]) for r in rows])


def draft_save(req, ctx):
    from . import api
    data = req.model_dump(exclude_unset=True)
    did = req.draft_id or uuid.uuid4().hex
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if req.draft_id:
            if not req.revision:
                raise HTTPException(409, "请提供草稿 revision")
            previous = _draft(conn, did, req.revision)
            data = {**previous, **data}
        elif req.revision is not None:
            raise HTTPException(400, "新建草稿请勿指定 revision")
        data.update(draft_id=did, revision=(req.revision or 0)+1, name=data.get("name", "").strip() or "混剪草稿")
        # 允许先存缺素材的草稿。真正出片前再按最新素材状态完整预检。
        draft = Draft.model_validate(data)
        body, _ = make_body(conn, draft, ctx["output_root"])
        api._task_items(body)
        if any(not conn.execute("SELECT 1 FROM frameworks WHERE id=?", (it.framework_id,)).fetchone()
               for it in draft.items):
            raise HTTPException(404, "草稿中的框架不存在")
        conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)",
                     (DRAFT + did, json.dumps(data, ensure_ascii=False)))
    return data


def draft_delete(req, ctx):
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _draft(conn, req.draft_id, req.revision)
        conn.execute("DELETE FROM settings WHERE key=?", (DRAFT + req.draft_id,))
    return dict(removed=req.draft_id)


def _advice(row):
    slots = row["slots"]
    capacity = int(row["capacity"])
    need = max(0, row["count"]-capacity)
    row["shortfall"] = need
    row["blocked"] = row["blocked"] or bool(row["gaps"])
    advice = row["suggestions"] = []
    if not slots:
        advice.append("请先添加槽位并分配候选")
    elif not capacity:
        advice.extend(f"在「{s['slot_name']}」补入匹配比例与分组的候选后重新预检"
                      for s in slots if not s["count"])
    elif need:
        # 跨比例回退池一旦出现同比例候选就会被替代，此时应补足新的池子。
        for slot in sorted(slots, key=lambda s: s["count"])[:3]:
            others = capacity // slot["count"]
            target = (row["count"] + others - 1) // others
            extra = target if slot["cross_ratio"] else target - slot["count"]
            advice.append(f"可只给「{slot['slot_name']}」补 {extra} 段不同来源或区间的 {row['ratio']} 候选")
    if row["swap_mode"] != "unique" and row["repeated"]:
        advice.append("当前模式已出现重复，可改用 unique 后重新检查")


def _output(conn, ctx):
    selected = tasks.setting_get(conn, tasks.SETTING_OUTPUT_ROOT) or str(tasks.OUTPUT_ROOT)
    root = Path(selected)
    if (not root.is_absolute() or root.drive.startswith("\\\\") or root.anchor == "//"
            or ".." in root.parts or root.resolve().is_relative_to(db.LIBRARY_ROOT.resolve())):
        raise HTTPException(403, "请在 WAMX 选择素材库以外的本机输出目录")
    if not ctx.get("output_root") or root.resolve() != Path(ctx["output_root"]).resolve():
        raise HTTPException(409, "默认输出位置已改变，请在 WAMX 核对后重新预检")
    return root.resolve()


def plan_preview(req, ctx):
    from . import api
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        if req.draft_id:
            if not req.revision or req.model_fields_set - {"draft_id", "revision"}:
                raise HTTPException(400, "按草稿预检只需 draft_id 和 revision，改动请先保存")
            draft = Draft.model_validate(_draft(conn, req.draft_id, req.revision))
        else:
            if not req.items or req.revision:
                raise HTTPException(400, "请指定 items，或读取已有草稿")
            draft = req
        body, scopes = make_body(conn, draft, str(_output(conn, ctx)))
        items, _ = api._task_items(body)
        plan = api._task_plan(conn, items)
        api._check_name_rules(items, plan)
        music, _ = api._task_packaging(conn, body, items, plan, True)
        pack_proof = tasks.packaging_snapshot(conn, items, music)
        revision = pack_presets._read(conn).revision
        result = plan.preview()
        result["scopes"] = scopes
        result["names"] = naming.preview_names(items, plan.entries)[:5]
        seen = set()
        for entry in plan.entries:
            row = entry.summary
            _advice(row)
            # 组合去重与 UI 一致，按条目、比例分别计算。跨条目重合如实列出。
            keys = {(row["ratio"], tuple(map(selection.segment_key, picks))) for picks in entry.picks}
            row["overlap"] = len(keys & seen)
            if row["overlap"]:
                row["suggestions"].append("与前面条目存在相同比例的重复搭配，可合并条目后重新预检")
            seen.update(keys)
            row["preview"] = row["preview"][:2]
        result["distinct_by_ratio"] = {r["ratio"]: sum(ratio == r["ratio"] for ratio, _ in seen)
                                       for r in result["rows"]}
        # 大批多槽位任务仍能拿到计划编号和所有条目的缺口。明细可按框架单查。
        if len(json.dumps(result, ensure_ascii=False).encode()) > 200 * 1024:
            for row in result["rows"]:
                row.pop("preview")
                row["slot_count"] = len(row["slots"])
                row["slots"] = row["slots"][:3]
                row["gaps"] = row["gaps"][:3]
                row["suggestions"] = row["suggestions"][:3]
            result["compact"] = True
        result["blocked"] = any(r["blocked"] for r in result["rows"])
        for item, token in zip(body.items, plan.items):
            item.selection_seed = token["selection_seed"]
            item.selection_version = token["selection_version"]
            item.plan_digest = token["plan_digest"]
    plan_id = uuid.uuid4().hex
    with _LOCK:
        now = time.monotonic()
        while _CACHE and (len(_CACHE) >= 128 or next(iter(_CACHE.values()))[0] < now):
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[plan_id] = (now+TTL, ctx["owner"], db.DB_PATH, body, draft.draft_id,
                           draft.revision, revision, pack_proof)
    return dict(result, plan_id=plan_id, expires_in=TTL)


def _positions(items):
    return {(i, ratio, seq) for i, item in enumerate(items) for ratio in item["ratios"]
            for seq in range(1, item["count"]+1)}


def _retry(conn, tid, root):
    from . import api
    row = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row or row["status"] not in ("error", "partial", "interrupted"):
        raise HTTPException(409, "只能重试失败、部分完成或中断的任务")
    if tasks.task_output_root(row).resolve() != root:
        raise HTTPException(409, "原输出目录与当前授权不符，请重新预检")
    items = json.loads(row["config"])
    if not items or not all(it.get("plan_digest") and it.get("selection_seed") for it in items):
        raise HTTPException(409, "旧版任务没有完整的选片快照，请重新预检")
    retry = items[0].get("_retry_positions")
    todo = set(map(tuple, retry)) if retry else _positions(items)
    for r in conn.execute("SELECT segments FROM results WHERE task_id=?", (tid,)):
        recorded = json.loads(r["segments"] or "[]")
        if not recorded or not all(k in recorded[0] for k in ("item_index", "ratio", "seq")):
            raise HTTPException(409, "成片缺少原批次位置，请重新预检")
        seg = recorded[0]
        todo.discard((seg["item_index"], seg["ratio"], seg["seq"]))
    # 已移除的成片不可被当成失败条目再次生产。
    expected = row["failed"] + row["skipped"] + max(0, row["planned"]-row["done"])
    if not todo or len(todo) != expected:
        raise HTTPException(409, "无法唯一判定失败条目，请重新预检")
    body = api.TaskIn(name=f"重试 {tid} · {row['name']}", items=items, output_dir=str(root),
                      music=json.loads(row["music"] or "{}"), subtitle=json.loads(row["subtitle"] or "{}"))
    return body, sorted(todo), items[0].get("_agent_packaging")


def _submit(req, ctx):
    from . import api
    retry = isinstance(req, Task)
    key = f"retry.{req.task_id}" if retry else req.plan_id
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        # 回执与队列记录原子提交。MCP 超时重发同一计划不会重复入队。
        conn.execute("CREATE TABLE IF NOT EXISTS agent_submissions("
                     "token TEXT PRIMARY KEY, task_id INTEGER NOT NULL UNIQUE)")
        token = selection.digest(["retry" if retry else ctx["owner"], key])
        old = conn.execute("SELECT task_id FROM agent_submissions WHERE token=?", (token,)).fetchone()
        if old:
            return dict(task_id=old[0], id=old[0], reused=True)
        root = _output(conn, ctx)
        if retry:
            body, positions, pack_proof = _retry(conn, req.task_id, root)
        else:
            with _LOCK:
                cached = _CACHE.get(key)
            if not cached or cached[0] < time.monotonic() or cached[1:3] != (ctx["owner"], db.DB_PATH):
                raise HTTPException(409, "预检计划已失效，请重新预检")
            _, _, _, body, did, draft_revision, revision, pack_proof = cached
            if did:
                _draft(conn, did, draft_revision)
            if pack_presets._read(conn).revision != revision or Path(body.output_dir) != root:
                raise HTTPException(409, "预设或默认输出位置已变化，请重新预检")
            positions = None
        tid = api._insert_task(conn, body, retry_positions=positions, agent=True, expected_pack=pack_proof)
        tasks.checked_task_folder(root, tid)
        conn.execute("INSERT INTO agent_submissions VALUES(?,?)", (token, tid))
    tasks.enqueue(tid)
    return dict(task_id=tid, id=tid, reused=False)


def task_query(req, ctx):
    where = " WHERE t.id=?" if req.task_id else ""
    with closing(db.connect()) as conn, conn:
        rows = conn.execute(
            "SELECT t.id,t.name,t.status,t.progress,t.planned,t.done,t.skipped,t.failed,t.created_at,t.finished_at,"
            "(SELECT COUNT(*) FROM results r WHERE r.task_id=t.id) AS result_count FROM tasks t"
            + where + " ORDER BY t.id DESC LIMIT ? OFFSET ?",
            (req.task_id, 1, 0) if req.task_id else (req.limit, req.offset),
        ).fetchall()
        if req.task_id:
            if not rows:
                raise HTTPException(404, "任务不存在")
            return dict(rows[0])
        total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    return dict(items=list(map(dict, rows)), total=total)


def task_cancel(req, ctx):
    from . import api
    return api.task_cancel(req.task_id)["data"]


def results(req, ctx):
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        rows = conn.execute("SELECT * FROM results WHERE task_id=? ORDER BY index_num LIMIT ? OFFSET ?",
                            (req.task_id, req.limit, req.offset))
        items = []
        for row in rows:
            data = dict(row)
            data.pop("cover")
            segments = data.pop("segments")
            if req.with_segments:
                data["segments"] = edit_record.result_segments(conn, row["id"], json.loads(segments or "[]"))
            if "files" not in ctx["permissions"]:
                data.pop("abs_path")
            items.append(data)
        total = conn.execute("SELECT COUNT(*) FROM results WHERE task_id=?", (req.task_id,)).fetchone()[0]
    return dict(total=total, items=items)


def results_manage(req, ctx):
    remove = isinstance(req, Remove)
    if len(set(req.ids)) != len(req.ids):
        raise HTTPException(400, "成片编号不可重复")
    with media_paths.SOURCE_LOCK, closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT * FROM tasks WHERE id=?", (req.task_id,)).fetchone()
        if not job or job["status"] in ("running", "pending", "cancelling"):
            raise HTTPException(409, "任务不存在或尚未结束")
        if remove or req.action == "rename":
            from . import jianying
            if jianying.using_sources():
                raise HTTPException(409, "正在发送剪映，请稍后再整理成片")
        root = _output(conn, ctx)
        if tasks.task_output_root(job).resolve() != root:
            raise HTTPException(403, "只能管理当前默认输出位置内的成片")
        folder = tasks.checked_task_folder(root, req.task_id)
        rows = results_ops._fetch(conn, req.ids, req.task_id)
        if len(rows) != len(req.ids):
            raise HTTPException(409, "成片已移除或不属于此任务")
        for row in rows:
            path = Path(row["abs_path"])
            if path.parent != folder or path.suffix.lower() != ".mp4" or path.resolve() != path:
                raise HTTPException(403, "成片路径与任务目录不一致")
            if not remove and req.action != "export":
                media_paths._stat(path)
                if req.action == "rename" and conn.execute(
                    "SELECT 1 FROM media WHERE abs_path=?", (str(path),)
                ).fetchone():
                    raise HTTPException(409, "成片已被素材库引用，不可改名")
        if remove:
            return results_ops.batch_delete(conn, req.ids, remove_file=False)
        if req.action == "rename":
            return results_ops.batch_rename(conn, req.ids, req.prefix, req.find, req.replace)
        if req.action == "to_library":
            from . import agent_ingest
            return agent_ingest.enqueue_results(ctx, req.ids, root, req.task_id)
        data = results_ops.export_manifest(conn, req.task_id, req.ids)
        if "files" not in ctx["permissions"]:
            data.pop("path")
        return data
