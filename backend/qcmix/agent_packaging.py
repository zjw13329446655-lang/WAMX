"""将库内预设和单次任务覆盖组装为与工作台一致的 TaskIn。"""
from __future__ import annotations

import json
from contextlib import closing
import uuid
from copy import deepcopy
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from . import db, naming, pack_presets
from .agent_frameworks import ID, Input, Page, Ratio

# 与工作台 packSnapshot 的初始值对应。旧客户端缺省字幕为关，工作台默认开原字幕遮挡。
DEFAULTS = dict(
    taskVary=dict(speed=False, mirror=False, zoom=False, color=False),
    taskVaryLevels=dict(speed="std", mirror="half", zoom="std", color="std"),
    taskNamePreset="default", taskNameTpl="", taskAudioNorm=False, taskFill="blur",
    taskCoverMode="first", taskCoverSec=1, taskWatermark=dict(asset_id=None, position=5),
    taskWmScale=20, taskWmOpacity=50, taskCta=dict(asset_id=None, seconds=3),
    taskMusic=dict(enabled=False, mode="fixed", track_ids=[], volume=.12, keep_original=True,
                   loop=True, fade_in=.3, fade_out=1.5, trim_in=None, trim_out=None),
    taskSubtitle=dict(block=dict(en=True, style="blur", box=dict(x=0, y=74, w=100, h=15)),
                      gen=dict(en=False, size="m", pos="bottom", stroke=True, bg="none")),
)


class PresetQuery(Page):
    preset_id: pack_presets.ProfileID | None = None


class PresetSave(Input):
    action: Literal["create", "update", "bind", "unbind", "delete"]
    revision: int = Field(ge=0)
    preset_id: pack_presets.ProfileID | None = None
    name: str | None = None
    scope: pack_presets.Scope | None = Field(None, description="global 或框架编号字符串")
    settings: dict | None = Field(None, description="局部字段递归覆盖 presets 返回的设置，不改动其他字段")


def presets(req, ctx):
    store = pack_presets.load()
    selected = next((p for p in store["profiles"] if p["id"] == req.preset_id), None)
    if req.preset_id and not selected:
        raise HTTPException(404, "预设不存在")
    return dict(revision=store["revision"], bindings=store["bindings"], profile=selected,
                defaults=DEFAULTS, total=len(store["profiles"]),
                profiles=[dict(id=p["id"], name=p["name"])
                          for p in store["profiles"][req.offset:req.offset+req.limit]])


def _patch(base, changes):
    out = deepcopy(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            value = _patch(base[key], value)
        out[key] = value
    return out


def preset_save(req, ctx):
    store = pack_presets.load()
    if store["revision"] != req.revision:
        raise HTTPException(409, "预设已变化，请重新读取")
    bindings = store["bindings"]
    pid = req.preset_id
    profile = next((p for p in store["profiles"] if p["id"] == pid), None)
    if req.action in ("update", "bind", "delete") and not profile:
        raise HTTPException(404, "预设不存在")
    if req.scope and req.scope != "global":
        with closing(db.connect()) as conn, conn:
            if not conn.execute("SELECT 1 FROM frameworks WHERE id=?", (int(req.scope),)).fetchone():
                raise HTTPException(404, "要绑定的框架不存在")
    if req.action == "create":
        if pid or not req.name:
            raise HTTPException(400, "新建预设请提供名称，勿指定编号")
        pid = uuid.uuid4().hex
        profile = dict(id=pid, name=req.name, settings=deepcopy(DEFAULTS))
        store["profiles"].append(profile)
    if req.action in ("create", "update"):
        if req.name is not None:
            profile["name"] = req.name
        profile["settings"] = _patch(profile["settings"], req.settings or {})
    elif req.name is not None or req.settings is not None:
        raise HTTPException(400, "仅创建与更新接受预设名称和设置")
    if req.action == "delete":
        if req.scope or pid in bindings.values():
            raise HTTPException(409, "删除前请先解除预设绑定")
        with closing(db.connect()) as conn, conn:
            for r in conn.execute("SELECT value FROM settings WHERE key LIKE 'agent.draft.%'"):
                draft = json.loads(r[0])
                if any(p.get("preset_id") == pid for p in [draft, *draft["items"]]):
                    raise HTTPException(409, "预设仍被草稿引用")
        store["profiles"].remove(profile)
    elif req.action in ("bind", "unbind") and not req.scope:
        raise HTTPException(400, "请指定要应用或解除的范围")
    elif req.scope:
        if req.action == "unbind":
            if pid and bindings.get(req.scope) != pid:
                raise HTTPException(409, "该范围当前绑定的预设与指定编号不一致")
            bindings.pop(req.scope, None)
        else:
            bindings[req.scope] = pid
    saved = pack_presets.save(store)
    return dict(revision=saved["revision"], preset_id=pid, bindings=saved["bindings"])


class Item(Input):
    framework_id: ID
    count: int = Field(ge=1, le=100)
    ratios: list[Ratio] = Field(default=["9:16"], min_length=1, max_length=3)
    group_scope: Literal["a", "b", "c", "all"] = "a"
    swap_mode: Literal["unique", "fixed", "cycle", "random"] = "unique"
    overflow_policy: Literal["stop", "repeat_after_exhaustion"] = "stop"
    allow_mixed_ratio: bool = True
    selection_seed: str | None = None
    preset_id: pack_presets.ProfileID | None = None
    name_tpl: str | None = None
    name_rules: list[dict] | None = None
    fill: Literal["black", "blur", "crop"] | None = None
    audio_norm: bool | None = None
    cover_mode: Literal["first", "sec"] | None = None
    cover_sec: float | None = None
    vary: dict | None = None
    watermark: dict | None = None
    cta: dict | None = None
    music: dict | None = None
    subtitle: dict | None = None


class Draft(Input):
    draft_id: pack_presets.ProfileID | None = None
    revision: ID | None = None
    name: str = Field("", max_length=120)
    items: list[Item] = Field(min_length=1, max_length=100)
    preset_id: pack_presets.ProfileID | None = None
    music: dict | None = None
    subtitle: dict | None = None


class Preview(Draft):
    items: list[Item] | None = Field(None, min_length=1, max_length=100)


def _output(cfg):
    wm, cta = cfg["taskWatermark"], cfg["taskCta"]
    tpl = next((p["tpl"] for p in naming.PRESETS if p["key"] == cfg["taskNamePreset"]), cfg["taskNameTpl"])
    return dict(
        vary={k: cfg["taskVaryLevels"][k] if on else False for k, on in cfg["taskVary"].items()},
        name_tpl=tpl, audio_norm=cfg["taskAudioNorm"], fill=cfg["taskFill"],
        cover_mode=cfg["taskCoverMode"], cover_sec=cfg["taskCoverSec"] if cfg["taskCoverMode"] == "sec" else 0,
        watermark=dict(wm, scale=cfg["taskWmScale"], opacity=cfg["taskWmOpacity"]) if wm["asset_id"] else {},
        cta=cta if cta["asset_id"] else {},
    )


def _vary(fields):
    for k, value in fields.items():
        if k in ("intro", "outro"):
            if type(value) is int and 0 < value < 2**53:
                continue
        elif k in ("speed", "mirror", "zoom", "color"):
            allowed = ("half", "all") if k == "mirror" else ("light", "std", "strong")
            if isinstance(value, bool) or value in allowed:
                continue
        raise HTTPException(400, "变化效果只接受指定档位，片头片尾请传素材编号")
    return fields


def make_body(conn, draft, output):
    from . import api
    store = pack_presets._read(conn)
    configs = {p.id: p.settings.model_dump() for p in store.profiles}
    uniform = draft.preset_id or store.bindings.get("global")
    rows, uses_global, scopes = [], False, []

    def lookup(pid):
        if pid is None:
            return DEFAULTS
        if pid not in configs:
            raise HTTPException(409, "预设已被删除，请重新配置")
        return configs[pid]

    default = lookup(uniform)
    for it in draft.items:
        local = it.preset_id or store.bindings.get(str(it.framework_id))
        cfg = lookup(local) if local else default
        row = _output(cfg)
        if local:
            row.update(music=cfg["taskMusic"], subtitle=cfg["taskSubtitle"])
        else:
            uses_global = True
        row.update(it.model_dump(exclude_none=True, exclude={"preset_id", "vary"}))
        if it.vary is not None:
            row["vary"].update(_vary(it.vary))
        rows.append(row)
        scopes.append(dict(framework_id=it.framework_id, scope="framework" if local else "global",
                           preset_id=local or uniform))
    music = draft.music if draft.music is not None else default["taskMusic"]
    subtitle = draft.subtitle if draft.subtitle is not None else default["taskSubtitle"]
    return api.TaskIn(name=draft.name, items=rows, output_dir=output,
                      music=music if uses_global else {}, subtitle=subtitle if uses_global else {}), scopes
