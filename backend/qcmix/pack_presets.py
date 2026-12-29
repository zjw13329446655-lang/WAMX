"""当前素材库的输出与包装预设。只保存可复用参数，素材是否仍可用由提交任务时检查。"""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, BeforeValidator, Field, StrictBool, StrictInt, ValidationError, model_validator

from . import db, naming

KEY = "pack_presets"


def _number(value):
    # Vue 数字输入和滑块可能给出数字字符串，不能把布尔开关当作 0/1。
    if isinstance(value, bool):
        raise ValueError("请填写数字")
    return value


Number = Annotated[float, BeforeValidator(_number)]
Integer = Annotated[int, BeforeValidator(_number)]
AssetID = Annotated[Integer, Field(gt=0, le=2**53 - 1)]
ProfileID = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]
Scope = Annotated[str, Field(pattern="^(global|[1-9][0-9]{0,15})$")]
Level = Literal["light", "std", "strong"]


class _Object(BaseModel, extra="forbid", allow_inf_nan=False):
    pass


class Vary(_Object):
    speed: StrictBool
    mirror: StrictBool
    zoom: StrictBool
    color: StrictBool


class Levels(_Object):
    speed: Level
    mirror: Literal["half", "all"]
    zoom: Level
    color: Level


class Watermark(_Object):
    asset_id: AssetID | None
    position: Integer = Field(ge=1, le=9)


class CTA(_Object):
    asset_id: AssetID | None
    seconds: Number = Field(ge=1, le=10)


class Music(_Object):
    enabled: StrictBool
    mode: Literal["fixed", "random"]
    track_ids: list[AssetID] = Field(max_length=1000)
    volume: Number
    keep_original: StrictBool
    loop: StrictBool
    fade_in: Number = Field(ge=0, le=5)
    fade_out: Number = Field(ge=0, le=5)
    trim_in: Number | None = Field(ge=0)
    trim_out: Number | None = Field(gt=0)

    @model_validator(mode="after")
    def validate_mix(self):
        if not self.keep_original or self.volume not in (.08, .12, .18):
            raise ValueError("请保留原声并选择有效音量")
        if self.enabled and not self.track_ids:
            raise ValueError("开启背景音乐后请先选择曲目")
        if len(set(self.track_ids)) != len(self.track_ids) or (self.mode == "fixed" and len(self.track_ids) > 1):
            raise ValueError("曲目重复或固定模式选择了多首曲目")
        if (self.trim_in is None) != (self.trim_out is None) or (
            self.trim_in is not None and round(self.trim_in, 2) >= round(self.trim_out, 2)
        ):
            raise ValueError("音乐裁剪范围无效")
        return self


class Box(_Object):
    x: Number = Field(ge=0)
    y: Number = Field(ge=0)
    w: Number = Field(ge=1)
    h: Number = Field(ge=1)

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.x + self.w > 100.000001 or self.y + self.h > 100.000001:
            raise ValueError("字幕遮挡选区越界")
        return self


class Block(_Object):
    en: StrictBool
    style: Literal["blur", "bar", "crop"]
    box: Box


class Generation(_Object):
    en: StrictBool
    size: Literal["s", "m", "l"]
    pos: Literal["bottom", "mid"]
    stroke: StrictBool
    bg: Literal["none", "semi"]


class Subtitle(_Object):
    block: Block
    gen: Generation


class Settings(_Object):
    taskVary: Vary
    taskVaryLevels: Levels
    taskNamePreset: Literal["default", "date", "short", "custom"]
    taskNameTpl: str = Field(max_length=naming.MAX_STEM)
    taskAudioNorm: StrictBool
    taskFill: Literal["black", "blur", "crop"]
    taskCoverMode: Literal["first", "sec"]
    taskCoverSec: Number = Field(ge=0, lt=86400)
    taskWatermark: Watermark
    taskWmScale: Integer = Field(ge=5, le=30)
    taskWmOpacity: Integer = Field(ge=10, le=100)
    taskCta: CTA
    taskMusic: Music
    taskSubtitle: Subtitle


class Profile(_Object):
    id: ProfileID
    name: str = Field(min_length=1, max_length=40, pattern=r"^[^\x00-\x1f\x7f]+$")
    settings: Settings

    @model_validator(mode="after")
    def validate_names(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("请填写预设名称")
        if self.settings.taskNamePreset == "custom" and not self.settings.taskNameTpl.strip():
            raise ValueError("请填写自定义命名模板")
        return self


class Presets(_Object):
    revision: StrictInt = Field(ge=0)
    profiles: list[Profile] = Field(max_length=100)
    bindings: dict[Scope, ProfileID] = Field(max_length=10000)

    @model_validator(mode="after")
    def validate_references(self):
        ids = {p.id for p in self.profiles}
        if len(ids) != len(self.profiles) or len({p.name.casefold() for p in self.profiles}) != len(ids):
            raise ValueError("预设编号或名称重复")
        if not ids.issuperset(self.bindings.values()):
            raise ValueError("绑定的预设不存在，请先取消绑定")
        return self


def _read(conn) -> Presets:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    if row is None:
        return Presets(revision=0, profiles=[], bindings={})
    try:
        return Presets.model_validate_json(row["value"])
    except ValidationError:
        raise HTTPException(500, "无法读取本库的输出预设，已保留原数据") from None


def _remove_deleted_frameworks(conn, presets: Presets):
    if presets.bindings.keys() - {"global"}:
        valid = {str(row[0]) for row in conn.execute("SELECT id FROM frameworks")}
        presets.bindings = {k: v for k, v in presets.bindings.items() if k == "global" or k in valid}


def load():
    with db.connect() as conn:
        presets = _read(conn)
        _remove_deleted_frameworks(conn, presets)
        return presets.model_dump()


def save(body: dict):
    try:
        presets = Presets.model_validate(body)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        reason = error.get("ctx", {}).get("error")
        raise HTTPException(400, str(reason or "输出预设格式或参数无效，请检查名称和各项设置")) from None
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _read(conn).revision != presets.revision:
            raise HTTPException(409, "输出预设已在其他窗口更新，请重新加载后再试")
        _remove_deleted_frameworks(conn, presets)
        presets.revision += 1
        conn.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (KEY, presets.model_dump_json()))
    return presets.model_dump()
