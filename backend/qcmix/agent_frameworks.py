"""Agent 的框架批量编辑。只按稳定 ID 修改，省略已有成员时不隐式清空。"""
from __future__ import annotations

import json
from contextlib import closing
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import clips, db, media_paths, pack_presets, selection

ID = Annotated[int, Field(ge=1, le=2**53-1)]
Title = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1F\x7F]+$")]
Ratio = Literal["9:16", "16:9", "1:1"]


class Input(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    pass


class Page(Input):
    offset: int = Field(0, ge=0, le=10000000)
    limit: int = Field(20, ge=1, le=100)


class FrameworkQuery(Page):
    framework_id: ID | None = None
    slot_id: ID | None = None


class Candidate(Input):
    id: ID | None = None
    media_id: ID | None = None
    letter: Literal["", "a", "b", "c"] | None = None
    allow_duplicate: bool = Field(False, description="明确保留同槽位重复候选，仍按物理来源和区间去重")
    remove: bool = False


class Rule(Input):
    tags: list[Title] = Field(default_factory=list, max_length=50)
    ratio: Ratio | None = None


class Slot(Input):
    id: ID | None = None
    name: Title | None = None
    candidates: list[Candidate] = Field(default_factory=list, max_length=500)
    rule: Rule | None = None
    fill_limit: int = Field(0, ge=0, le=500, description="按槽位规则从可用片段自动补入 A 组的上限")
    remove: bool = False


class FrameworkSave(Input):
    framework_id: ID | None = None
    revision: str | None = None
    name: Title | None = None
    note: str | None = Field(None, max_length=1000)
    slots: list[Slot] = Field(default_factory=list, max_length=100)
    slot_order: list[ID] | None = Field(None, max_length=1000)


class FrameworkDelete(Input):
    framework_id: ID
    revision: str


def _detail(conn, fid):
    from . import api
    row = api._fw_detail(conn, fid)
    if row is None:
        raise HTTPException(404, "框架不存在")
    # 和工作台共用可用性判断。版本覆盖所有槽位和候选，翻页不会改变它。
    return dict(framework_id=fid, name=row["name"], note=row["note"],
                revision=selection.digest(row), slots=[
                    dict(id=s["id"], name=s["name"], auto_rule=s["auto_rule"],
                         candidate_count=len(s["candidates"]), candidates=[
                             {k: c[k] for k in ("id", "media_id", "media_name", "letter", "ratio",
                                                 "available", "duration", "trim_in", "trim_out")}
                             for c in s["candidates"]
                         ]) for s in row["slots"]
                ])


def _page(fw, req):
    """按槽分段，较多候选可指定 slot_id 单独翻页。"""
    slots = fw["slots"]
    fw["slot_count"] = len(slots)
    if req.slot_id is not None:
        keep = [s for s in slots if s["id"] == req.slot_id]
        if not keep:
            raise HTTPException(404, "该框架没有这个槽位")
        s = keep[0]
        s["candidates"] = s["candidates"][req.offset:req.offset+req.limit]
        fw["slots"] = keep
    else:
        fw["slots"] = slots[req.offset:req.offset+req.limit]
        cap = max(1, 100 // max(1, len(fw["slots"])))
        for s in fw["slots"]:
            s["candidates"] = s["candidates"][:cap]
    return fw


def frameworks(req, ctx):
    from . import api
    if req.framework_id:
        with closing(db.connect()) as conn, conn:
            conn.execute("BEGIN")
            return _page(_detail(conn, req.framework_id), req)
    if req.slot_id:
        raise HTTPException(400, "请同时指定 framework_id")
    rows = api.frameworks_list()["data"]
    return dict(total=len(rows), items=rows[req.offset:req.offset+req.limit])


def _guard(conn, req, deleting=False):
    fid = req.framework_id
    if _detail(conn, fid)["revision"] != req.revision:
        raise HTTPException(409, "框架已变化，请先读取 frameworks 最新 revision")
    query = "SELECT config FROM tasks"
    if not deleting:
        query += " WHERE status IN ('pending','running','cancelling')"
    for row in conn.execute(query):
        if any(i.get("framework_id") == fid for i in json.loads(row[0])):
            raise HTTPException(409, "框架仍被任务引用，不能修改或删除")
    if deleting:
        if str(fid) in pack_presets._read(conn).bindings:
            raise HTTPException(409, "框架仍绑定包装预设")
        for row in conn.execute("SELECT value FROM settings WHERE key LIKE 'agent.draft.%'"):
            if any(i["framework_id"] == fid for i in json.loads(row[0])["items"]):
                raise HTTPException(409, "框架仍被出片草稿引用")


def framework_delete(req, ctx):
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _guard(conn, req, True)
        conn.execute("DELETE FROM candidates WHERE slot_id IN (SELECT id FROM slots WHERE framework_id=?)",
                     (req.framework_id,))
        conn.execute("DELETE FROM slots WHERE framework_id=?", (req.framework_id,))
        conn.execute("DELETE FROM frameworks WHERE id=?", (req.framework_id,))
        return {"removed": req.framework_id}


def _unique(ids):
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "一次操作不可重复指定同一编号")


def _candidates(conn, sid, slot):
    changes = slot.candidates
    _unique([c.id for c in changes if c.id])
    for c in changes:
        if not c.id:
            if c.remove or not c.media_id:
                raise HTTPException(400, "新增候选需指定 media_id，移除需指定候选 id")
            continue
        row = conn.execute("SELECT * FROM candidates WHERE id=? AND slot_id=?", (c.id, sid)).fetchone()
        if not row:
            raise HTTPException(409, "候选不属于当前槽位")
        if c.remove:
            conn.execute("DELETE FROM candidates WHERE id=?", (c.id,))
        else:
            if c.media_id and c.media_id != row["media_id"]:
                # 替换新素材不可沿用旧裁点，也不可把已有的加字规则隐式移到新素材上。
                raise HTTPException(400, "更换素材请在同一批移除旧候选并添加新候选")
            if c.letter is not None:
                conn.execute("UPDATE candidates SET letter=? WHERE id=?", (c.letter, c.id))
    usage = clips.Usage(conn, sid)
    seen = set(usage.groups)
    cache = {}
    pos = clips._next_position(conn, sid)

    def add(row, letter, automatic=False, allow_duplicate=False):
        nonlocal pos
        if not row or not clips._available(conn, row, cache):
            if automatic:
                return False
            raise HTTPException(409, "指定候选缺失、文件变化或正在拆条，请重新检查")
        key = selection.segment_key(dict(row))
        if key in seen and not allow_duplicate:
            if automatic:
                return False
            raise HTTPException(409, "同槽位已有同来源、同区间候选。换组请指定已有候选 id")
        clips._append(conn, sid, row["id"], pos, letter)
        seen.add(key)
        pos += 1
        return True

    for c in changes:
        if not c.id:
            row = conn.execute("SELECT * FROM media_items WHERE id=?", (c.media_id,)).fetchone()
            add(row, "a" if c.letter is None else c.letter, allow_duplicate=c.allow_duplicate)
    if slot.fill_limit:
        stored = clips._slot(conn, sid)
        if not stored["auto_rule"]:
            raise HTTPException(400, "自动补片需先设置 rule，空对象代表所有片段")
        added = 0
        for row in clips._rule_rows(conn, stored):
            added += add(row, "a", True)
            if added >= slot.fill_limit:
                break


def framework_save(req, ctx):
    fid = req.framework_id
    _unique([s.id for s in req.slots if s.id])
    if sum(len(s.candidates) + s.fill_limit for s in req.slots) > 1000:
        raise HTTPException(400, "每次最多批量处理 1000 个候选")
    if (req.name is not None and not req.name.strip()) or any(
        s.name is not None and not s.name.strip() for s in req.slots
    ):
        raise HTTPException(400, "名称不能全为空白")
    with closing(db.connect()) as conn, media_paths.writing(conn):
        if fid is None:
            if not req.name or req.revision is not None:
                raise HTTPException(400, "新建框架需提供 name，不要携带旧版本号")
            fid = conn.execute("INSERT INTO frameworks(name,note) VALUES (?,?)",
                               (req.name.strip(), req.note or "")).lastrowid
        else:
            _guard(conn, req)
            conn.execute("UPDATE frameworks SET name=COALESCE(?,name),note=COALESCE(?,note) WHERE id=?",
                         (req.name.strip() if req.name else None, req.note, fid))
        for slot in req.slots:
            sid = slot.id
            if sid:
                if not conn.execute("SELECT 1 FROM slots WHERE framework_id=? AND id=?", (fid, sid)).fetchone():
                    raise HTTPException(409, "槽位不属于此框架")
                if slot.remove:
                    if slot.candidates or slot.fill_limit:
                        raise HTTPException(400, "移除槽位时不能同时修改候选")
                    conn.execute("DELETE FROM candidates WHERE slot_id=?", (sid,))
                    conn.execute("DELETE FROM slots WHERE id=?", (sid,))
                    continue
                if slot.name:
                    conn.execute("UPDATE slots SET name=? WHERE id=?", (slot.name.strip(), sid))
            else:
                if slot.remove or not slot.name:
                    raise HTTPException(400, "新增槽位需提供 name，移除需指定槽位 id")
                sid = conn.execute(
                    "INSERT INTO slots(framework_id,name,position) "
                    "SELECT ?,?,COALESCE(MAX(position),-1)+1 FROM slots WHERE framework_id=?",
                    (fid, slot.name.strip(), fid),
                ).lastrowid
            if slot.rule:
                conn.execute("UPDATE slots SET auto_rule=? WHERE id=?",
                             (slot.rule.model_dump_json(exclude_none=True), sid))
            if slot.candidates or slot.fill_limit:
                _candidates(conn, sid, slot)
        if req.slot_order is not None:
            _unique(req.slot_order)
            if set(req.slot_order) != {r[0] for r in conn.execute("SELECT id FROM slots WHERE framework_id=?", (fid,))}:
                raise HTTPException(409, "slot_order 需要包含此框架全部槽位")
            conn.executemany("UPDATE slots SET position=? WHERE id=?", enumerate(req.slot_order))
        return _page(_detail(conn, fid), FrameworkQuery())
