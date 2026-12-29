"""Vora 的素材库工具。元数据与文件权限分开，修改使用与读操作相同的版本校验。"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import agent_ingest, clips, db, library, media_paths, music, selection

cancel_imports = agent_ingest.cancel_imports

ID = Annotated[int, Field(ge=1, le=2**53-1)]
Version = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]
Name = Annotated[str, Field(min_length=1, max_length=120)]
Kind = Literal["video", "clip"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Page(Input):
    offset: int = Field(default=0, ge=0, le=10_000_000)
    limit: int = Field(default=20, ge=1, le=50)


class MediaList(Page):
    folder_id: ID | None = None
    tag_id: ID | None = None
    kind: Kind | None = None
    status: Literal["ok", "missing", "offline", "review"] | None = None
    q: str = Field(default="", max_length=120)
    ratio: str = Field(default="", max_length=24)
    unfiled: bool = False
    favorites: bool = False
    sort: Literal["recent", "name", "duration", "size", "rating"] = "recent"
    origin: Literal["file", "manual", "split", ""] = ""
    slot_id: ID | None = None
    added: Literal["all", "added", "fresh"] = "all"


class Selection(Input):
    ids: list[ID] = Field(min_length=1, max_length=50)


class Collections(Page):
    kind: Literal["folder", "media_tag", "music_tag", "music", "asset"]


class CollectionEdit(Input):
    kind: Literal["folder", "media_tag", "music_tag"]
    action: Literal["create", "rename", "reorder", "delete_empty"]
    id: ID | None = None
    revision: Version | None = None
    name: Name | None = None
    color: str | None = Field(default=None, pattern="^#[a-fA-F0-9]{6}$")
    ids: list[ID] | None = Field(default=None, min_length=1, max_length=1000)


class Target(Input):
    id: ID
    revision: Version


class Edit(Input):
    items: list[Target] = Field(min_length=1, max_length=50)
    target: Literal["media", "music"] = "media"
    name: Name | None = None
    kind: Kind | None = None
    rating: int | None = Field(default=None, ge=0, le=5)
    note: str | None = Field(default=None, max_length=1024)
    folder_id: ID | None = Field(default=None, description="省略则不动，明确传 null 取消分组")
    favorite: bool | None = None
    tag_ids: list[ID] | None = Field(default=None, max_length=64)
    tag_action: Literal["add", "remove", "replace"] = "add"


class Remove(Selection):
    token: Version


class Clip(Input):
    media_id: ID
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    relative: bool = True
    to_end: bool = False


class Split(Input):
    media_id: ID


class Export(Split):
    name: Name


class Scan(Input):
    root_id: Version
    relative: str = Field(default="", max_length=1024)
    kind: Literal["video", "clip", "music", "asset"] = "video"
    folder_id: ID | None = None
    copy_file: bool = Field(default=False, alias="copy")


class JobID(Input):
    job_id: Version


class Job(Page, JobID):
    pass


_SPECS = {
    "library_overview": (Input, "read", "素材库分类、状态和数量。有导入权限时含可扫描的 roots 及 root_id。"),
    "media_list": (MediaList, "read", "分页找素材及 revision。可按名称或标签 q、文件夹、比例或来源筛选。"
                                         "带 slot_id 可查已加入的 A/B/C 组和裁点，added=fresh 只查未加入。"),
    "media_get": (Selection, "read", "按素材编号获取详细元数据、分组、标签、引用区间、可用性和 revision。"),
    "collections": (Collections, "read", "分页查文件夹、素材标签、音乐标签、音乐曲目或水印和片尾图。返回修改所需 revision。"),
    "collection_edit": (CollectionEdit, "organize", "创建用 name。改名及删除空分组或标签用 id 和条目 revision。"
                                                     "排序用完整 ids 和 collections 的 order_revision 作 revision。"),
    "media_edit": (Edit, "organize", "按 items 中的 id 和 revision 批量修改素材名称、文件夹、分类、评分、备注或标签。"
                                       "音乐用 target=music，支持 name、favorite 和标签。tag_action 默认增补，replace 全部替换。"),
    "media_removal_preview": (Selection, "read", "预检移出素材记录的影响与引用，允许移出时返回 token。"),
    "media_remove": (Remove, "destructive", "用预检的相同 ids 和 token 移出未引用记录。始终保留原文件。"),
    "clip_save": (Clip, "organize", "保存精细裁剪片段，复用同一范围。默认以所选片段起点计秒，relative=false 从原片计。"
                                   "保留两位小数，至少 0.5 秒，to_end 使用真实末尾。保留原片和旧选段。"),
    "media_split": (Split, "organize", "自动按镜头拆条。返回 job_id，使用 library_job 查进度和片段编号。"),
    "clip_export": (Export, "render", "将选段导出为独立 MP4。名称不含路径，仅在默认输出目录新增。返回 job_id。"),
    "clip_export_cancel": (JobID, "render", "取消本连接提交的选段导出。"),
    "scan": (Scan, "import", "使用 library_overview 的 root_id。relative 可选相对子目录或单文件。"
                               "视频目录递归原位收录，单视频可设 copy=true 复制入库。music 和 asset 须指定单文件。返回 job_id。"),
    "scan_cancel": (JobID, "import", "停止指定扫描，保留已入库记录。"),
    "library_job": (Job, "read", "按 job_id 分页获取本次连接的扫描、成片回传、拆条或选段导出进度和结果。错误只给出安全摘要。"),
}


def _schema(model):
    schema = model.model_json_schema()
    # 部分 MCP 客户端只把 properties 传给模型，展开唯一的嵌套模型。
    if model is Edit:
        schema["properties"]["items"]["items"] = schema.pop("$defs")["Target"]
    return schema


TOOLS = {key: (label, _schema(model), perm) for key, (model, perm, label) in _SPECS.items()}


def _version(value):
    return selection.digest(value)[:32]


def _unique(ids):
    if len(set(ids)) != len(ids):
        raise ValueError("编号不能重复")
    return ids


def _stale():
    raise HTTPException(409, "记录或引用已变化，请重新查询后再操作")


def _page(rows, total, req):
    pos = req.offset + len(rows)
    return dict(items=rows, total=total, next_offset=pos if pos < total else None)


def _overview(conn, ctx):
    stats = dict(video=0, clip=0, ok=0, missing=0, offline=0, review=0)
    for row in conn.execute("SELECT kind, status, COUNT(*) AS n FROM media_items GROUP BY kind, status"):
        stats[row["kind"]] = stats.get(row["kind"], 0) + row["n"]
        stats[row["status"]] = stats.get(row["status"], 0) + row["n"]
    for table in ("folders", "tags", "music", "assets", "frameworks", "tasks", "results"):
        stats[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return dict(counts=stats, roots=agent_ingest.roots(ctx))


def _media_revision(item):
    return _version({k: item[k] for k in library.MEDIA_FIELDS + ["tags"]})


def _media(item, conn, detail=False):
    if not item:
        raise ValueError("素材编号不存在")
    revision = _media_revision(item)
    path = Path(item.pop("abs_path"))
    item.pop("thumb")
    item["revision"] = revision
    if detail:
        item["available"] = media_paths.readable(conn, item["source_id"], path, item["status"])
    else:
        item.pop("note")
        item.pop("source_name")
    for key in ("groups", "tags", "ranges"):
        if len(item.get(key, [])) > 32:
            item[key + "_count"] = len(item[key])
            item[key] = item[key][:32]
    return item


def _media_list(conn, req):
    if req.added != "all" and req.slot_id is None:
        raise ValueError("已加入或未加入筛选需要指定 slot_id")
    if req.folder_id and req.unfiled:
        raise ValueError("已指定文件夹时不能筛选未分组")
    usage = clips.Usage(conn, req.slot_id) if req.slot_id else None
    counts = {}
    rows, total = library.list_media(conn, usage=usage, counts=counts, **req.model_dump(exclude={"slot_id"}))
    return dict(_page([_media(i, conn) for i in rows], total, req), counts=counts)


def _collection_rows(conn, kind):
    if kind == "folder":
        rows = conn.execute("SELECT f.id,f.name,f.sort_order,COUNT(m.id) AS count FROM folders f "
                            "LEFT JOIN media_items m ON m.folder_id=f.id GROUP BY f.id "
                            "ORDER BY f.sort_order,f.name,f.id")
    else:
        scope = "music" if kind == "music_tag" else "media"
        rows = conn.execute(f"SELECT t.id,t.name,t.color,t.sort_order,COUNT(m.tag_id) AS count FROM tags t "
                            f"LEFT JOIN {scope}_tags m ON m.tag_id=t.id WHERE t.scope=? GROUP BY t.id "
                            "ORDER BY t.sort_order,t.name,t.id", (scope,))
    return [dict(row, revision=_version(dict(row))) for row in rows]


def _collections(conn, req):
    if req.kind in ("music", "asset"):
        table = "music" if req.kind == "music" else "assets"
        total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        records = conn.execute(f"SELECT * FROM {table} ORDER BY id DESC LIMIT ? OFFSET ?", (req.limit, req.offset))
        rows = [dict(r) for r in records]
        if table == "music":
            music._decorate(conn, rows)
        for row in rows:
            row["revision"] = _version(row)
            path = row.pop("path")
            if table == "assets":
                row["exists"] = (db.LIBRARY_ROOT / path).is_file()
        return _page(rows, total, req)
    rows = _collection_rows(conn, req.kind)
    return dict(_page(rows[req.offset:req.offset+req.limit], len(rows), req), order_revision=_version(rows))


def _protected_label(conn, name):
    try:
        return any(name in (json.loads(r[0]).get("tags") or [])
                   for r in conn.execute("SELECT auto_rule FROM slots WHERE auto_rule<>''"))
    except (TypeError, ValueError, AttributeError, RecursionError):
        return True


def _name(value):
    clean = (value or "").strip()
    if not clean or any(ord(c) < 32 for c in clean):
        raise ValueError("请输入有效名称")
    return clean


def _collection_edit(conn, req):
    rows = _collection_rows(conn, req.kind)
    by_id = {r["id"]: r for r in rows}
    folder = req.kind == "folder"
    table = "folders" if folder else "tags"
    if req.action == "reorder":
        ids = _unique(req.ids or [])
        if req.revision != _version(rows) or set(ids) != set(by_id):
            _stale()
        conn.executemany(f"UPDATE {table} SET sort_order=? WHERE id=?", enumerate(ids))
        return {"ordered": len(ids)}
    if req.action == "create":
        if req.id or req.revision:
            raise ValueError("创建无需旧记录")
        current = None
    else:
        current = by_id.get(req.id)
        if not current or current["revision"] != req.revision:
            _stale()
        if req.kind == "media_tag" and _protected_label(conn, current["name"]):
            raise ValueError("标签受自动选片规则引用，请先调整规则")
        if req.action == "delete_empty":
            if current["count"]:
                raise ValueError("请先整理该分组或标签下的素材")
            conn.execute(f"DELETE FROM {table} WHERE id=?", (req.id,))
            return dict(removed=req.id)
    name = _name(req.name)
    if any(r["id"] != req.id and r["name"] == name for r in rows):
        raise ValueError("该名称已存在")
    if req.color and folder:
        raise ValueError("只有标签支持颜色")
    if current:
        conn.execute(f"UPDATE {table} SET name=? WHERE id=?", (name, req.id))
        if req.color:
            conn.execute("UPDATE tags SET color=? WHERE id=?", (req.color, req.id))
        entry_id = req.id
    else:
        pos = max((r["sort_order"] for r in rows), default=-1)+1
        if folder:
            entry_id = conn.execute("INSERT INTO folders(name,sort_order) VALUES (?,?)", (name, pos)).lastrowid
        else:
            entry_id = conn.execute("INSERT INTO tags(name,color,sort_order,scope) VALUES (?,?,?,?)",
                                    (name, req.color or "#3b82f6", pos, req.kind.removesuffix("_tag"))).lastrowid
    return next(r for r in _collection_rows(conn, req.kind) if r["id"] == entry_id)


def _edit(conn, req):
    ids = _unique([entry.id for entry in req.items])
    fields = req.model_dump(exclude_unset=True, exclude={"items", "target", "tag_action"})
    if not fields or any(v is None and k != "folder_id" for k, v in fields.items()):
        raise ValueError("请提供要修改的字段，只有 folder_id 可为空")
    if "name" in fields:
        fields["name"] = _name(req.name)
    tags = fields.pop("tag_ids", None)
    if tags is not None:
        for tid in _unique(tags):
            if not conn.execute("SELECT 1 FROM tags WHERE id=? AND scope=?", (tid, req.target)).fetchone():
                raise ValueError("标签不存在或分类不符")
    if req.target == "music":
        if fields.keys() - {"name", "favorite"}:
            raise ValueError("音乐仅可修改名称、收藏和标签")
    elif "favorite" in fields:
        raise ValueError("素材收藏请设置 rating=5")
    if req.folder_id and not conn.execute("SELECT 1 FROM folders WHERE id=?", (req.folder_id,)).fetchone():
        raise ValueError("目标文件夹不存在")
    # 在任何修改前验证全批。母片和引用片段一起改名时，母片展示名也在片段快照中。
    tables = {}
    for entry in req.items:
        mid = entry.id
        if req.target == "music":
            row = music.get_music(conn, mid)
            if not row or _version(row) != entry.revision:
                _stale()
            tables[mid] = "music"
        else:
            row = library.get_media(conn, mid)
            if not row or _media_revision(row) != entry.revision:
                _stale()
            library._check_not_splitting(conn, row)
            tables[mid] = "clips" if row["clip_in"] is not None else "media"
    for mid, table in tables.items():
        if req.favorite is True:
            conn.execute("INSERT OR IGNORE INTO music_favorites(music_id) VALUES (?)", (mid,))
        elif req.favorite is False:
            conn.execute("DELETE FROM music_favorites WHERE music_id=?", (mid,))
        for field in ("name", "rating", "note", "folder_id"):
            if field in fields:
                conn.execute(f"UPDATE {table} SET {field}=? WHERE id=?", (fields[field], mid))
        if tags is not None:
            column = req.target + "_id"
            rel = req.target + "_tags"
            if req.tag_action == "replace":
                conn.execute(f"DELETE FROM {rel} WHERE {column}=?", (mid,))
            sql = (f"DELETE FROM {rel} WHERE {column}=? AND tag_id=?" if req.tag_action == "remove"
                   else f"INSERT OR IGNORE INTO {rel}({column},tag_id) VALUES (?,?)")
            conn.executemany(sql, [(mid, tid) for tid in tags])
    if req.kind:
        library.change_kind(conn, ids, req.kind)
    return dict(updated=ids)


def _draft_using(conn, selected):
    def used(obj):
        if isinstance(obj, list):
            return any(map(used, obj))
        if isinstance(obj, dict):
            return any(int(v) in selected if k in ("intro", "outro", "media_id", "source_id") and v
                       else used(v) for k, v in obj.items())
        return False
    try:
        return any(used(json.loads(r[0])) for r in conn.execute(
            "SELECT value FROM settings WHERE key LIKE 'agent.draft.%'"))
    except (TypeError, ValueError, RecursionError):
        return True


def _removal(conn, req, ctx):
    ids = _unique(req.ids)
    selected = set(ids)
    report = library.removal_preview(conn, ids)
    history = media_paths.history_ids(conn)
    blocked = bool(report["bindings"] or report["dependents"] or history is None
                   or selected.intersection(history) or _draft_using(conn, selected)
                   or any(conn.execute("SELECT 1 FROM media WHERE parent_id=?", (i,)).fetchone() for i in ids)
                   or media_paths.busy(conn))
    versions = [_media_revision(library.get_media(conn, i)) for i in ids]
    token = _version([ctx["owner"], report["token"], ids, versions])
    if isinstance(req, Remove):
        if blocked or token != req.token:
            _stale()
        library.remove_many(conn, ids, token=report["token"], remove_file=False)
        return dict(removed=ids, files_deleted=False)
    return dict(allowed=not blocked, token=None if blocked else token, candidate_count=len(report["bindings"]),
                clip_count=report["dependents"], reason="素材正在使用或存在引用，请在 WAMX 检查" if blocked else "")


def _write(conn, name, req, ctx):
    with media_paths.writing(conn):
        if name == "collection_edit":
            return _collection_edit(conn, req)
        if name == "media_edit":
            return _edit(conn, req)
        if name == "media_remove":
            return _removal(conn, req, ctx)
        if name == "clip_save":
            reply = clips.save(conn, req.model_dump())
            reply["media"] = _media(reply["media"], conn, detail=True)
            return reply
        raise ValueError("未知素材库操作")


def call(name, args, ctx):
    if name not in _SPECS:
        raise ValueError("未知素材库工具")
    model, permission, _ = _SPECS[name]
    if permission not in ctx["permissions"] or not ctx.get("owner"):
        raise HTTPException(403, "未授权此操作")
    try:
        req = model.model_validate(args)
    except ValidationError as exc:
        fields = [".".join(map(str, e["loc"])) for e in exc.errors(include_input=False)[:4]]
        raise ValueError("参数不符合工具定义，请检查 " + "、".join(fields)) from None
    if name in ("scan", "scan_cancel", "library_job", "media_split", "clip_export", "clip_export_cancel"):
        return agent_ingest.call(name, req, ctx)
    with closing(db.connect()) as conn:
        if permission != "read":
            return _write(conn, name, req, ctx)
        conn.execute("BEGIN")
        if name == "library_overview":
            return _overview(conn, ctx)
        if name == "media_list":
            return _media_list(conn, req)
        if name == "media_get":
            return dict(items=[_media(library.get_media(conn, i), conn, detail=True) for i in _unique(req.ids)])
        if name == "collections":
            return _collections(conn, req)
        return _removal(conn, req, ctx)
