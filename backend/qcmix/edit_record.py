"""从一次成功渲染保存本地剪辑记录，发送时才解析并复核。

所有时间采用秒。trim_in/out 是完整原文件（拆条则为子文件）的源坐标，
start/end 是变速后的成片坐标。绝对路径和文件身份只用于本机查验。
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import stat
from datetime import datetime
from pathlib import Path

from . import db, media_paths, selection

VERSION = 1


def identity(path: Path) -> dict:
    """在读取输入前留存身份，不读取文件内容。元数据失败也不能影响出片。"""
    try:
        info = path.stat()
        if stat.S_ISREG(info.st_mode) and not path.is_symlink() and os.access(path, os.R_OK):
            return dict(path=str(path.absolute()), size=info.st_size, mtime_ns=info.st_mtime_ns,
                        file_id=[info.st_dev, info.st_ino])
    except (OSError, ValueError):
        pass
    return dict(path=str(path), size=0, mtime_ns=0, file_id=None)


def _video_source(conn, mid, file, width, height, duration, has_audio) -> dict:
    row = conn.execute("SELECT parent_id, tc_start, tc_end, fps FROM media WHERE id=?", (mid,)).fetchone()
    return dict(file, kind="video", media_id=mid, width=width, height=height,
                duration=float(duration), has_audio=has_audio, **(dict(row) if row else {}))


def _image_source(file, aid, width, height, duration) -> dict:
    return dict(file, kind="image", asset_id=aid, width=width, height=height,
                duration=duration, has_audio=False)


def _music(level: dict, role: str, start: float, end: float, speed: float) -> dict:
    source = dict(level["track"], kind="audio", width=0, height=0, has_audio=True)
    trim_in = float(source.pop("trim_in", 0))
    trim_out = min(float(source.pop("trim_out", source["duration"])), source["duration"])
    # 片段曲在变速之前混入，主曲在变速之后混入。沿用各自实际的音量取值。
    volume = level["volume"] if role == "main" else level["volume"] or 0.12
    return dict(role=role, source=source, start=start, end=end, speed=speed,
                trim_in=trim_in, trim_out=trim_out, volume=round(volume, 3), loop=level["loop"],
                fade_in=level["fade_in"] / speed, fade_out=level["fade_out"] / speed)


def save(conn: sqlite3.Connection, result_id: int, edit: dict, segs: list[dict],
         cues: list[dict]) -> None:
    """只序列化明确允许的字段，丢弃临时路径、候选池和未匹配的片段曲。"""
    record = {k: edit[k] for k in (
        "framework_id", "ratio", "seq", "item_index", "round", "width", "height", "fps",
        "duration", "speed", "mirror", "zoom", "zoom_y", "color", "audio_norm",
        "subtitle_block", "subtitle_style", "music_windows",
    )}
    record.update(version=VERSION, clips=[], music=[], watermark=None, cues=cues, warnings=[])
    speed = record["speed"]
    if edit["music_main"]:
        record["music"].append(_music(edit["music_main"], "main", 0, record["duration"], 1.0))

    # 顺序沿用 _render 的 srcs，含实际采用的片头、片尾、CTA。
    roles = []
    if edit["intro_id"]:
        roles.append(("intro", dict(media_id=edit["intro_id"],
                                    source_id=(edit.get("intro_media") or {}).get("source_id"))))
    roles.extend(("main", seg) for seg in selection.segments_info(segs))
    if edit["outro_id"]:
        roles.append(("outro", dict(media_id=edit["outro_id"],
                                    source_id=(edit.get("outro_media") or {}).get("source_id"))))
    if edit["cta_id"]:
        roles.append(("cta", dict(asset_id=edit["cta_id"])))
    cursor = 0.0
    for i, (src, (role, info)) in enumerate(zip(edit["srcs"], roles, strict=True)):
        path, audio, span, w, h, still, ti, to = src
        file = edit["identities"][path]
        if still:
            source = _image_source(file, info["asset_id"], w, h, span)
        else:
            duration = (edit.get(f"{role}_media") or {}).get("source_duration") or span
            if role == "main":
                seg = segs[i - int(bool(edit["intro_id"]))]
                duration = seg.get("source_duration") or seg["duration"]
                if (file["size"], file["mtime_ns"]) != seg["file_state"]:
                    # 预检后原片发生变化时不可继续按新文件打包。
                    file = dict(file, size=0)
            # 时间线片段保留逻辑素材 ID，完整文件及其校验证据只归实际来源。
            source = _video_source(conn, info.get("source_id") or info["media_id"],
                                   file, w, h, duration, audio)
        start = cursor / speed
        cursor += span
        end = cursor / speed
        record["clips"].append(dict(
            info, role=role, source=source, start=start, end=end,
            trim_in=ti or 0.0, trim_out=to if to is not None else span,
            fill=edit["fills"][i] if edit["fills"] else "black",
        ))
        if i in edit["music_clips"]:
            record["music"].append(_music(edit["music_clips"][i], "clip", start, end, speed))

    wm = edit["watermark"]
    if wm:
        image = _image_source(edit["identities"][wm["path"]], wm["asset_id"],
                              wm["original_width"], wm["original_height"], record["duration"])
        record["watermark"] = dict(source=image, x=wm["x"], y=wm["y"], width=wm["width"],
                                   height=wm["height"], opacity=wm["opacity"])
    # 与成片分开提交，两次提交间万一删除了成片也不会留下孤立记录。
    conn.execute(
        "INSERT INTO result_edits(result_id,payload) SELECT id,? FROM results WHERE id=?",
        (json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")), result_id),
    )


def result_segments(conn: sqlite3.Connection, result_id: int, segments: list[dict]) -> list[dict]:
    """回看时只附加已保存的成片时间，不向前端发送路径、指纹或工程私有字段。"""
    result = [dict(seg, timeline_start=None, timeline_end=None) for seg in segments]
    row = conn.execute("SELECT payload FROM result_edits WHERE result_id=?", (result_id,)).fetchone()
    if not row:
        return result
    try:
        record = json.loads(row[0])
        if record["version"] != VERSION:
            return result
        main = [clip for clip in record["clips"] if clip["role"] == "main"]
        previous = 0.0
        for clip, seg in zip(main, result, strict=True):
            start, end = clip["start"], clip["end"]
            if (not (math.isfinite(end) and previous <= start < end)
                    or clip.get("candidate_id") != seg.get("candidate_id")
                    or clip.get("media_id") != seg.get("media_id")):
                return result
            previous = end
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return result
    return [dict(seg, timeline_start=clip["start"], timeline_end=clip["end"])
            for clip, seg in zip(main, segments)]


def _legacy(conn, result: dict) -> dict:
    """旧结果只认当时的素材 ID、顺序与源时间，绝不查询现在的候选或根据名字找文件。"""
    segments = result["segments"]
    if isinstance(segments, str):
        segments = json.loads(segments)
    if not isinstance(segments, list) or not segments:
        raise ValueError("历史成片缺少主轨片段记录")
    clips = []
    cursor = 0.0
    for index, seg in enumerate(segments, 1):
        label = f"历史成片第 {index} 段"
        mid = seg.get("source_id") or seg.get("media_id")
        row = conn.execute("SELECT * FROM media WHERE id=?", (mid,)).fetchone()
        if not row:
            raise ValueError(f"{label}的原素材已删除或重新拆条")
        if media_paths.stored(conn, mid).get("unverified_move"):
            raise ValueError(f"{label}的原片曾人工重定位，缺少出片时的文件身份，无法确认来源")
        file = identity(Path(row["abs_path"]))
        if not file["size"] or (row["size_bytes"] and row["size_bytes"] != file["size"]):
            raise ValueError(f"{label}的原文件缺失或大小已改变")
        if result.get("created_at"):
            created = datetime.fromisoformat(result["created_at"]).timestamp()
            if file["mtime_ns"] / 1e9 >= created + 1:
                raise ValueError(f"{label}的原文件已在出片后修改，无法确认来源")
        source = _video_source(conn, mid, file, row["width"], row["height"],
                               row["duration"], bool(row["has_audio"]))
        ti, to = seg.get("trim_in"), seg.get("trim_out")
        if ti is None and to is None:
            ti, to = seg.get("start"), seg.get("end")
        if ti is None and to is None and seg.get("duration"):
            # 早期版本未裁剪的整段只有 duration。短于原片时不能猜测入点。
            if abs(float(seg["duration"]) - source["duration"]) < 0.001:
                ti, to = 0.0, source["duration"]
        if ti is None or to is None:
            raise ValueError(f"{label}缺少有效的源入出点")
        ti, to = float(ti), float(to)
        end = cursor + (to - ti)
        clips.append(dict(seg, role="main", source=source, trim_in=ti, trim_out=to,
                          start=cursor, end=end, fill="black"))
        cursor = end
    return dict(
        version=VERSION, framework_id=result["framework_id"], width=result["width"],
        height=result["height"], fps=clips[0]["source"].get("fps") or 30.0,
        ratio=result["ratio"], duration=cursor, speed=1.0, mirror=False,
        zoom=1.0, zoom_y=1.0, color=None, audio_norm=False, subtitle_block=None,
        subtitle_style=None, cues=[], clips=clips, watermark=None, music=[], music_windows=[],
        warnings=["没有完整剪辑记录，仅按历史片段恢复原速主轨。无法完全核实原文件身份，"
                  "不含片头尾、配乐、字幕、水印、变速及其他效果，请与成片核对。"],
    )


def _check_source(conn, src: dict) -> None:
    """核对库内身份和出片时的文件身份。重新拆条即使重用了文件名也不会匹配。"""
    if src["kind"] == "video":
        row = conn.execute("SELECT abs_path,status,parent_id,tc_start,tc_end FROM media WHERE id=?",
                           (src["media_id"],)).fetchone()
        if not row or row["status"] != "ok":
            raise ValueError("素材失效、已删除或已重新拆条")
        if any(row[k] != src.get(k) for k in ("parent_id", "tc_start", "tc_end")):
            raise ValueError("拆条来源已发生变化")
        path = Path(row["abs_path"])
        saved = media_paths.stored(conn, src["media_id"])
        if not media_paths.matches(path, saved):
            raise ValueError("原文件不可读或已更换")
        if (str(path) != src.get("path")
                or saved and any(saved.get(k) != src.get(k) for k in media_paths.FILE_FIELDS)):
            # 仅对本次内存副本重定位。不改历史出片记录，不放宽音频、图片和拆条来源的校验。
            if (not any(prev["path"] == src.get("path") and media_paths.same_file(prev, src)
                        for prev in saved.get("previous", []))
                    or not saved.get("sha256") or media_paths.fingerprint(path) != saved["sha256"]):
                raise ValueError("原片路径已变化，无法确认是同一原件")
            current = identity(path)
            if not media_paths.same_file(current, saved):
                raise ValueError("原文件在核对期间发生变化")
            src.update(current)
    else:
        if src["kind"] == "audio":
            row = conn.execute("SELECT path FROM music WHERE id=?", (src["track_id"],)).fetchone()
            root = db.MUSIC_DIR
        elif src["kind"] == "image":
            row = conn.execute("SELECT path FROM assets WHERE id=?", (src["asset_id"],)).fetchone()
            root = db.ASSET_DIR
        else:
            raise ValueError("素材类型无效")
        if not row:
            raise ValueError("素材已删除")
        path = db.LIBRARY_ROOT / row["path"]
        if path.parent != root or Path(row["path"]).is_absolute():
            raise ValueError("素材不在对应的库目录内")
    current = identity(path)
    if not current["size"] or any(current[k] != src.get(k) for k in current):
        raise ValueError("原文件不可读、已移动或已更换")


def _check_clip(conn, clip: dict) -> None:
    source = clip["source"]
    _check_source(conn, source)
    ti, to, length = clip["trim_in"], clip["trim_out"], source["duration"]
    start, end = clip["start"], clip["end"]
    if (not all(math.isfinite(v) for v in (ti, to, length, start, end))
            or not (0 <= ti < to <= length + 0.05) or ti >= length or not (0 <= start < end)):
        raise ValueError("源截取范围或时间线无效")


def load(conn: sqlite3.Connection, result: sqlite3.Row | dict) -> dict:
    """仅供本地工程预检与生成器调用。主轨不可用时阻止本条，其他轨道可带提示跳过。"""
    row = conn.execute("SELECT payload FROM result_edits WHERE result_id=?", (result["id"],)).fetchone()
    try:
        record = json.loads(row["payload"]) if row else _legacy(conn, dict(result))
        if record["version"] != VERSION:
            raise ValueError("暂不支持此剪辑记录版本")
        if not any(c["role"] == "main" for c in record["clips"]):
            raise ValueError("缺少主轨片段")
        for i, clip in enumerate(record["clips"], 1):
            try:
                _check_clip(conn, clip)
            except ValueError as exc:
                raise ValueError(f"主轨第 {i} 段{exc}") from exc
        warnings = record["warnings"]
        if record["watermark"]:
            try:
                _check_source(conn, record["watermark"]["source"])
            except ValueError as exc:
                warnings.append(f"水印{exc}，将跳过水印")
                record["watermark"] = None
        music = []
        for level in record["music"]:
            try:
                _check_clip(conn, level)
            except ValueError as exc:
                label = "主配乐" if level["role"] == "main" else f"第 {level['start']:.2f} 秒的片段配乐"
                warnings.append(f"{label}{exc}，将跳过该配乐")
            else:
                music.append(level)
        record["music"] = music
        return record
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError, OverflowError, OSError):
        raise ValueError("剪辑记录不完整或损坏，无法安全还原主轨") from None
