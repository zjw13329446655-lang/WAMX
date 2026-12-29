"""出片任务与混剪渲染引擎（M2c）。

任务模型：一个任务 = 若干「框架条目」，每条指定框架、条数、换片方式、出片比例。
范围与组合方式独立，预检、字幕与渲染使用 selection 生成的同一计划。
未指定范围的历史任务保持原来的固定组或全组轮换、随机行为。
比例过滤（v4.77）：同比例候选优先；该槽位在同比例下没有可用候选时，按任务级开关
``allow_mixed_ratio``（默认开）回退到其他比例候选，统一交给「画面填充」处理。
渲染：优先 concat 流拷贝（快、无损），失败自动回退全量重编码（兼容混合编码）。
"""
from __future__ import annotations

import copy
import json
import math
import os
import queue
import random
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import asr, cut, db, edit_record, library, media_paths, naming, selection, utils
from .selection import seg_trim as _seg_trim

OUTPUT_ROOT = Path(os.environ.get("QCMIX_OUTPUT_DIR", str(utils.DATA_ROOT / "output")))
SETTING_OUTPUT_ROOT = "output_root"


def setting_get(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return default
    return (row["value"] if row and row["value"] else default)


def default_output_root() -> Path:
    """v4.36：默认输出根目录 = 设置里的值，否则 QCMIX_OUTPUT_DIR / <项目>/output。"""
    try:
        with db.connect() as conn:
            v = setting_get(conn, SETTING_OUTPUT_ROOT, "")
    except sqlite3.Error:
        v = ""
    return Path(v) if v else OUTPUT_ROOT


def validate_output_root(raw: str) -> Path:
    """校验用户输入的绝对路径：可创建、可写。返回规范化绝对路径。"""
    s = (raw or "").strip()
    if not s:
        raise ValueError("输出目录不能为空")
    p = Path(s).expanduser()
    if not p.is_absolute():
        raise ValueError("请填写绝对路径（例如 D:\\成片 或 /Users/me/成片）")
    try:
        p.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(p), prefix=".wamx-write-", delete=True):
            pass
    except OSError as e:
        raise ValueError("目录不可写：" + (e.strerror or str(e)))
    return p.resolve()


def task_output_root(task) -> Path:
    try:
        v = task["output_dir"]
    except (KeyError, IndexError):
        v = None
    return Path(v) if v else default_output_root()


def checked_task_folder(root: Path, task_id: int) -> Path:
    """自动出片只写在用户已选根目录的直接子目录，拒绝软链与 Windows 联接。"""
    folder = root / f"task_{task_id}"
    try:
        if not root.is_absolute() or root.resolve() != root or folder.resolve() != folder:
            raise ValueError
        if os.path.lexists(folder):
            media_paths._directory_id(folder)
    except (OSError, RuntimeError, ValueError):
        raise ValueError("任务输出目录已变化，请在 WAMX 重新选择输出位置") from None
    return folder

# v4.57 效果强度档位：light / std / strong；旧配置 bool True 等同 std
VARY_LEVELS = ("light", "std", "strong")
SPEED_LEVELS = {
    "light": [0.98, 0.99, 1.0, 1.01, 1.02],          # ±2%
    "std": [0.96, 0.98, 1.0, 1.02, 1.04],             # ±4%（v4.55 默认）
    "strong": [0.94, 0.96, 0.98, 1.0, 1.02, 1.04, 1.06],  # ±6%
}
ZOOM_LEVELS = {"light": 0.990, "std": 0.985, "strong": 0.970}   # 裁 1% / 1.5% / 3% 后拉回
COLOR_LEVELS = {
    "light": (1.0, 1.04, 1),     # 饱和 0–4%，色相 ±1°
    "std": (1.0, 1.08, 2),       # 饱和 0–8%，色相 ±2°
    "strong": (1.0, 1.15, 4),    # 饱和 0–15%，色相 ±4°
}


def _vary_level(value) -> str | None:
    """解析效果强度：True/旧配置 → std；light/std/strong 原样；其他 → 关闭。"""
    if value is True:
        return "std"
    if isinstance(value, str) and value in VARY_LEVELS:
        return value
    return None


# ---- C1 基础剪辑第二批：输出规格选项（整任务一套，逐 item 写进 config）----
FILL_MODES = ("black", "blur", "crop")
COVER_MODES = ("first", "sec")
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"   # C1-2 音量归一：单遍 -14 LUFS
BLUR_RADIUS = 20                             # C1-3 模糊背景强度；长素材慢时降到 12–15

# ---- v4.77 比例过滤放宽（跨比例回退）----
# 规则：同比例候选优先；某槽位在同比例下没有可用候选时，按 item 级开关
# ``allow_mixed_ratio``（默认开）回退到其他比例候选，渲染层用「画面填充」处理。
# 目标画布：有同比例候选时沿用「首个可用同比例候选」的分辨率（与旧行为一致）；
# 一个同比例候选都没有时用目标比例的标准画布（1:1 = 1080×1080，与 9:16/16:9 同档）。
RATIO_CANVAS = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
FILL_LABELS = {"black": "黑边", "blur": "模糊", "crop": "裁切"}


def _allow_mixed(item: dict) -> bool:
    """item 级「允许其他比例素材」；缺省 / None = 开（v4.77 默认开）。"""
    value = item.get("allow_mixed_ratio", True)
    return True if value is None else bool(value)


def _item_options(item: dict) -> dict:
    """把 config 里的输出选项收敛成合法值（缺省：模糊填充 / 首帧封面 / 音量关）。"""
    fill = item.get("fill") if item.get("fill") in FILL_MODES else "blur"
    cover_mode = item.get("cover_mode") if item.get("cover_mode") in COVER_MODES else "first"
    try:
        cover_sec = max(0.0, float(item.get("cover_sec") or 0))
    except (TypeError, ValueError):
        cover_sec = 0.0
    tpl = item.get("name_tpl")
    return {
        "name_tpl": tpl if isinstance(tpl, str) and tpl.strip() else naming.DEFAULT_TPL,
        "audio_norm": bool(item.get("audio_norm")),
        "fill": fill,
        "cover_mode": cover_mode,
        "cover_sec": cover_sec,
    }


def _option_label(opts: dict, *, fill_applied: bool, audio_applied: bool | None = None,
                  watermark: dict | None = None, cta: dict | None = None,
                  bgm: str = "", cross_ratio: bool = False) -> str:
    """日志里逐条标注真正生效的输出选项。

    v4.77：``cross_ratio`` = 本条成片用到了其他比例素材（回退后），此时标注
    「填充：模糊/黑边/裁切（跨比例）」；同比例成片沿用原来的「填充模糊 / 填充裁切」。
    """
    bits = []
    audio_on = opts["audio_norm"] if audio_applied is None else audio_applied
    if audio_on:
        bits.append("音量归一")
    if cross_ratio:
        bits.append("填充：" + FILL_LABELS.get(opts["fill"], opts["fill"]) + "（跨比例）")
    elif fill_applied:
        bits.append("填充模糊" if opts["fill"] == "blur" else "填充裁切")
    if opts["cover_mode"] == "sec":
        bits.append(f"封面 {opts['cover_sec']:g}s")
    if watermark:
        bits.append(f"水印 {watermark['position']} 号位")
    if cta:
        bits.append(f"片尾 CTA {cta['seconds']:g}s")
    if bgm:
        bits.append(bgm)  # S5：BGM：曲名（全局/批次/单条成片/片段）
    return " · ".join(bits)


def _fast_copy_concat(segs: list[dict], out_path: Path) -> bool:
    """流拷贝快路径（concat demuxer + inpoint/outpoint）。

    实测（FFmpeg 9.1，2026-12-10）：`-c copy` 的 inpoint 只能落在关键帧上，且成片比
    目标多 0.09–0.15s（音视频帧边界/priming），达不到裁剪要求的 0.1s 精度。因此渲染层
    对**带裁剪的输出默认禁用本快路径**（走重编码），这里保留 inpoint 能力 + 时长校验，
    供以后「关键帧对齐」放开时直接启用。

    P0-A3：流拷贝完全不重编码，各段音轨布局必须一致，否则可能整条无音轨/时间戳错乱；
    成功后再用 ffprobe 自检「应有音轨」「时长对得上」，不符则删文件回退重编码。
    """
    lines: list[str] = []
    expected = 0.0
    trimmed = False
    expect_audio = False
    for c in segs:
        path = Path(c["abs_path"]).resolve()
        lines.append(f"file '{str(path).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'")
        ti, to, eff = _seg_trim(c)
        expected += eff
        expect_audio = expect_audio or _audio_sig(path) is not None
        if ti is not None and to is not None:
            trimmed = True
            lines.append(f"inpoint {ti:.3f}")
            lines.append(f"outpoint {to:.3f}")
    # 同名 .txt 可能是已有文档。只操作本次独占创建的清单，Windows 上先关闭再交给 FFmpeg。
    manifest = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=out_path.parent, prefix=".wamx-concat-", suffix=".txt", delete=False,
    )
    try:
        with manifest:
            manifest.write("\n".join(lines) + "\n")
        utils.run([
            utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", manifest.name,
            "-c", "copy", "-map_metadata", "-1", "-avoid_negative_ts", "make_zero",
            str(out_path),
        ])
    except RuntimeError:
        return False  # 混合编码等场景，回退重编码
    finally:
        try:
            Path(manifest.name).unlink(missing_ok=True)
        except OSError:
            pass
    # P0-A3 落盘自检：有音轨的素材拼出来不能没音轨；时长要能对上（流拷贝不重编码）
    try:
        info = utils.probe(out_path)
        streams = info.get("streams") or []
        has_video = any(s.get("codec_type") == "video" for s in streams)
        out_audio = any(s.get("codec_type") == "audio" for s in streams)
        actual = float((info.get("format") or {}).get("duration") or 0)
    except Exception:
        has_video, out_audio, actual = False, False, 0.0
    ok = has_video and (out_audio or not expect_audio)
    if ok and expected > 0:
        ok = abs(actual - expected) <= max(0.35, expected * 0.02)
    if trimmed and expected > 0:
        # 关键帧对齐精度：带 inpoint/outpoint 时仍按 0.15s 卡（原行为）
        ok = ok and abs(actual - expected) <= 0.15
    if not ok:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


#: 音轨布局签名缓存：(路径, mtime, size) → (codec, sample_rate, channels) 或 None（无音轨）。
#: 整批出片时同一素材只会 ffprobe 一次；文件变更后 mtime/size 变化自然失效。
_AUDIO_SIG_CACHE: dict[tuple[str, float, int], tuple | None] = {}


def _audio_sig(path: Path) -> tuple | None:
    """读音轨布局签名；无音轨返回 None。用于判断流拷贝是否安全（P0-A3）。"""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime, st.st_size)
    if key in _AUDIO_SIG_CACHE:
        return _AUDIO_SIG_CACHE[key]
    try:
        info = utils.probe(Path(path))
    except Exception:
        sig = None
    else:
        a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
        sig = None if a is None else (
            str(a.get("codec_name") or ""),
            int(a.get("sample_rate") or 0),
            int(a.get("channels") or 0),
        )
    if len(_AUDIO_SIG_CACHE) > 1024:
        _AUDIO_SIG_CACHE.clear()
    _AUDIO_SIG_CACHE[key] = sig
    return sig


def _fast_audio_ok(segs: list[dict]) -> bool:
    """流拷贝前置校验：有音/无音混拼、或音轨编码/采样率/声道不一致 → 禁用快路径。

    混拼时流拷贝可能产出「整条无音轨」的哑片（无音轨段在前时），或时间戳错乱；
    交给重编码路径用 anullsrc 补静音、统一 aac/44100/stereo 才稳。
    """
    sigs = [_audio_sig(Path(c["abs_path"])) for c in segs]
    known = [s for s in sigs if s is not None]
    if not known:
        return True
    if len(known) != len(sigs):
        return False
    return len(set(known)) == 1


def _same_ratio(iw: int, ih: int, tw: int, th: int) -> bool:
    """输入与目标是否同一比例（容差 0.5%）。尺寸未知按同比例处理，走老的 pad 路径。"""
    if iw <= 0 or ih <= 0:
        return True
    return abs(iw * th - tw * ih) <= max(1, tw * ih) * 0.005


def _media_dims(path: Path) -> tuple[int, int]:
    """只给片头/片尾用：探测一次尺寸（出片时本就 probe 过音轨，成本可忽略）。"""
    try:
        info = utils.probe(Path(path))
        v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
        return int(v.get("width") or 0), int(v.get("height") or 0)
    except Exception:
        return 0, 0


def _fill_applies(segs: list[dict], intro, outro, w: int, h: int, fill: str,
                  cta: dict | None = None) -> bool:
    """C1-3 填充是否真的会生效：仅当某个输入比例 ≠ 成片比例（含片尾 CTA 图）。"""
    if fill == "black":
        return False
    for s in segs:
        if not _same_ratio(int(s.get("width") or 0), int(s.get("height") or 0), w, h):
            return True
    for extra in (intro, outro, (cta or {}).get("path")):
        if extra:
            iw, ih = _media_dims(extra)
            if not _same_ratio(iw, ih, w, h):
                return True
    return False


def _make_cover(video: Path, result_id: int, mode: str, sec: float, duration: float) -> tuple[str, str]:
    """C1-4 封面帧：从成片抽一帧存 library/.covers/<result_id>.jpg。

    返回 (库内相对路径, 提示语)。第 N 秒越界时回退首帧并返回提示（写进任务日志）。
    """
    db.COVER_DIR.mkdir(parents=True, exist_ok=True)
    out = db.COVER_DIR / f"{result_id}.jpg"
    t, note = 0.0, ""
    if mode == "sec":
        if 0 <= sec < max(0.0, duration - 0.05):
            t = sec
        else:
            note = f"封面第 {sec:g} 秒超出成片时长 {duration:.1f}s，已改用首帧"
    utils.run([
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{t:.3f}", "-i", str(video),
        "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(out),
    ])
    rel = out.relative_to(db.LIBRARY_ROOT).as_posix()
    return rel, note

def _resolve_watermark(conn, spec) -> tuple[dict | None, str]:
    """C2 水印：asset_id → 本地图片路径；缺失时降级跳过并返回提示（写日志）。"""
    if not spec or not spec.get("asset_id"):
        return None, ""
    row = conn.execute(
        "SELECT id, name, path FROM assets WHERE id = ?", (spec.get("asset_id"),)
    ).fetchone()
    if row is None:
        return None, "水印素材已被删除，本轮已跳过水印"
    p = db.LIBRARY_ROOT / row["path"]
    if not p.is_file():
        return None, f"水印图片文件不存在（{row['name']}），本轮已跳过水印"
    try:
        position = int(spec.get("position") or 5)
        scale = int(spec.get("scale") or 15)
        opacity = int(spec.get("opacity") or 80)
    except (TypeError, ValueError):
        position, scale, opacity = 5, 15, 80
    return {"asset_id": row["id"], "path": p, "position": position, "scale": scale,
            "opacity": opacity, "name": row["name"]}, ""


def _resolve_cta(conn, spec) -> tuple[dict | None, str]:
    """C2 片尾 CTA：asset_id + 秒数 → 本地图片路径；缺失时降级跳过并返回提示。"""
    if not spec or not spec.get("asset_id"):
        return None, ""
    row = conn.execute(
        "SELECT id, name, path FROM assets WHERE id = ?", (spec.get("asset_id"),)
    ).fetchone()
    if row is None:
        return None, "片尾 CTA 图片已被删除，本轮已跳过片尾"
    p = db.LIBRARY_ROOT / row["path"]
    if not p.is_file():
        return None, f"片尾 CTA 图片文件不存在（{row['name']}），本轮已跳过片尾"
    try:
        seconds = float(spec.get("seconds") or 3)
    except (TypeError, ValueError):
        seconds = 3.0
    seconds = min(10.0, max(1.0, seconds))
    return {"asset_id": row["id"], "path": p, "seconds": seconds, "name": row["name"]}, ""


def _wm_xy(position: int, W: int, H: int, ww: int, wh: int) -> tuple[int, int]:
    """九宫格位置 → overlay 坐标（1 左上 … 5 居中 … 9 右下），边距取画布 3%。"""
    mx = max(8, round(W * 0.03))
    my = max(8, round(H * 0.03))
    pos = min(9, max(1, int(position or 5)))
    col = (pos - 1) % 3
    row = (pos - 1) // 3
    x = (mx, (W - ww) // 2, W - ww - mx)[col]
    y = (my, (H - wh) // 2, H - wh - my)[row]
    return max(0, x), max(0, y)


# ---- S5 音乐应用（BGM）：四层级联 + 混音 ----
# 级联优先级：全局 < 按框架批次 < 单条成片 < 片段（越具体越优先）。
# 层级配置只带显式覆盖字段，这里逐层合并；曲目池/音量/循环/淡入淡出/裁剪都可被覆盖。
BGM_OVERRIDE_KEYS = ("track_ids", "volume", "loop", "fade_in", "fade_out", "trim_in", "trim_out")
BGM_SAMPLE_RATE = 44100


def music_merge(base: dict, override: dict) -> dict:
    """把一层 BGM 覆盖合并到配置：只合并显式给出的键（None 是合法值，如整首不裁剪）。"""
    out = dict(base)
    for key in BGM_OVERRIDE_KEYS:
        if key in override:
            out[key] = override[key]
    return out


def _music_cfg_for_output(music: dict, *, framework_id: int, item_index: int, seq: int) -> tuple[dict, str]:
    """按级联取出本条成片的 BGM 配置与曲目来源（全局/批次/单条成片）。"""
    cfg = {
        "mode": music.get("mode") or "fixed",
        "track_ids": list(music.get("track_ids") or []),
        "volume": float(music.get("volume") if music.get("volume") is not None else 0.12),
        "loop": bool(music.get("loop", True)),
        "fade_in": float(music.get("fade_in") or 0.0),
        "fade_out": float(music.get("fade_out") or 0.0),
        "trim_in": music.get("trim_in"),
        "trim_out": music.get("trim_out"),
    }
    source = "全局"
    for batch in music.get("batch") or []:
        try:
            match = int(batch.get("framework_id")) == int(framework_id)
        except (TypeError, ValueError):
            match = False
        if match:
            cfg = music_merge(cfg, batch)
            source = "批次"
    for single in music.get("singles") or []:
        try:
            match = (int(single.get("item_index")) == int(item_index)
                     and int(single.get("seq")) == int(seq))
        except (TypeError, ValueError):
            match = False
        if match:
            cfg = music_merge(cfg, single)
            source = "单条成片"
    return cfg, source


def _music_pick_id(cfg: dict) -> int | None:
    """曲目池取一首：fixed 取池中第一首，random 每条输出独立随机。"""
    pool = [int(x) for x in (cfg.get("track_ids") or []) if str(x).strip() != ""]
    if not pool:
        return None
    if (cfg.get("mode") or "fixed") == "random":
        return random.choice(pool)
    return pool[0]


def _music_track(conn: sqlite3.Connection, track_id: int) -> tuple[str, Path | None, float]:
    """曲目 id → (显示名, 本地文件)；记录被删/文件缺失都返回 None 路径（渲染降级跳过）。"""
    row = conn.execute("SELECT name, path, duration FROM music WHERE id = ?", (track_id,)).fetchone()
    if row is None:
        return "", None, 0.0
    path = db.LIBRARY_ROOT / row["path"]
    return row["name"], (path if path.is_file() else None), row["duration"] or 0.0


def _precut_music(path: Path, trim_in: float, trim_out: float, out_dir: Path) -> Path:
    """把 BGM 预裁成临时 wav（-ss/-to 精确到 0.01s，统一 48k 立体声），渲染后清理。"""
    with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".bgm-", suffix=".wav", delete=False) as f:
        tmp = Path(f.name)
    try:
        utils.run([
            utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{float(trim_in):.3f}", "-to", f"{float(trim_out):.3f}",
            "-i", str(path), "-vn", "-ac", "2", "-ar", "48000", str(tmp),
        ])
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return tmp


def _bgm_level(cfg: dict, conn: sqlite3.Connection, out_dir: Path,
               notes: list[str], temps: list[Path]) -> dict | None:
    """取一层 BGM 的曲目 + 参数（含裁剪预裁）；缺曲/缺文件 → None 并记降级提示。"""
    track_id = _music_pick_id(cfg)
    if track_id is None:
        return None
    name, path, duration = _music_track(conn, track_id)
    if path is None:
        notes.append(f"音乐文件缺失，已跳过（{name or '曲目 ' + str(track_id)}）")
        return None
    # 记录真实曲目，只有成功生成预裁 WAV 才采用裁剪范围。
    track = dict(track_id=track_id, duration=duration, **edit_record.identity(path))
    if cfg.get("trim_in") is not None and cfg.get("trim_out") is not None:
        try:
            path = _precut_music(path, cfg["trim_in"], cfg["trim_out"], out_dir)
        except Exception as e:  # 预裁失败不拖垮出片，降级为整首
            notes.append(f"音乐裁剪失败，已改用整首（{name}）：{e}")
        else:
            temps.append(path)
            track.update(trim_in=cfg["trim_in"], trim_out=cfg["trim_out"])
    return {
        "path": path,
        "track": track,
        "name": name,
        "volume": float(cfg.get("volume") if cfg.get("volume") is not None else 0.12),
        "loop": bool(cfg.get("loop", True)),
        "fade_in": float(cfg.get("fade_in") or 0.0),
        "fade_out": float(cfg.get("fade_out") or 0.0),
    }


def _prepare_music(conn: sqlite3.Connection, music: dict, *, framework_id: int,
                   item_index: int, seq: int, out_dir: Path) -> tuple[dict | None, list[str], list[Path], str]:
    """本条成片的 BGM 准备：级联配置 → 曲目/预裁 → 传 _render 的 bgm 描述。

    返回 (bgm, 降级提示列表, 临时文件列表, 日志标签)。没有可用 BGM 时 bgm=None。
    """
    if not music or not music.get("enabled"):
        return None, [], [], ""
    cfg, source = _music_cfg_for_output(
        music, framework_id=framework_id, item_index=item_index, seq=seq
    )
    notes: list[str] = []
    temps: list[Path] = []
    main = _bgm_level(cfg, conn, out_dir, notes, temps)
    clip_map: dict[int, dict] = {}
    for entry in music.get("clips") or []:
        media_id = int(entry.get("media_id"))
        clip_cfg = music_merge(cfg, entry)
        clip = _bgm_level(clip_cfg, conn, out_dir, notes, temps)
        if clip is not None:
            clip_map[media_id] = {**clip, "media_id": media_id}
    if main is None and not clip_map:
        return None, notes, temps, ""
    parts: list[str] = []
    if main is not None:
        parts.append(f"BGM：{main['name']}（{source}）")
    clip_names: list[str] = []
    for clip in clip_map.values():
        if clip["name"] not in clip_names:
            clip_names.append(clip["name"])
    for name in clip_names:
        parts.append(f"片段 BGM：{name}（片段）")
    bgm = {
        "name": main["name"] if main else "",
        "track": main["track"] if main else None,
        "source": source,
        "path": main["path"] if main else None,
        "volume": main["volume"] if main else 0.12,
        "loop": main["loop"] if main else True,
        "fade_in": main["fade_in"] if main else 0.0,
        "fade_out": main["fade_out"] if main else 0.0,
        "clips": list(clip_map.values()),
    }
    return bgm, notes, temps, " · ".join(parts)


# ---- S6/S7 字幕：原片遮挡（滤镜）+ ASR 生成（任务准备 → 每条 SRT → 烧录） ----
# 配置形态与 api._norm_subtitle 一致（任务默认值或条目覆盖）：
#   {"block": {"en": true, "style": "blur|bar|crop", "box": {"x","y","w","h"}},
#    "gen":   {"en": false, "size": "s|m|l", "pos": "bottom|mid",
#              "stroke": true, "bg": "none|semi"}}
# 入库前 api._norm_subtitle 已严格校验；这里再兜一次底，保证老任务 / 手工改库 /
# JSON 损坏时渲染不崩（非法值一律回落默认，而不是抛异常让整批出片失败）。
# 默认遮挡「关」：subtitle 列为 NULL 的老任务重跑 = 不遮挡、不烧字幕、保留流拷贝快路径。
SUBTITLE_BLOCK_STYLES = ("blur", "bar", "crop")
SUBTITLE_GEN_SIZES = ("s", "m", "l")
SUBTITLE_GEN_POS = ("bottom", "mid")
SUBTITLE_GEN_BGS = ("none", "semi")
SUBTITLE_DEFAULT_BOX = {"x": 0.0, "y": 74.0, "w": 100.0, "h": 15.0}

# 模糊遮挡强度：半径按「画面短边 4%」缩放（720×1280 竖屏约 28px，1080p 约 43px），
# 下限 8 保证小画面也看得出，上限 80 防止糊成一片；boxblur 第二参数 2 = 两遍。
SUBTITLE_BLUR_SHORT_RATIO = 0.04
SUBTITLE_BLUR_MIN, SUBTITLE_BLUR_MAX = 8, 80

# 字幕样式：force_style 的字号/边距单位是 libass 的 PlayRes（SRT 没有 PlayRes 时默认 288），
# 换算到画面像素：字号像素 ≈ FontSize × 画面高 / 288 × 0.79（2026-12-10 macOS libass 实测）。
# 目标墨迹高 = 画布高 s/m/l ≈ 3.6% / 4.5% / 5.6%（规划 §3.4），也就是
# FontSize = 比例 × 288 / 0.79 ≈ 13.1 / 16.4 / 20.4，取偶 = 14 / 16 / 20；
# MarginV 同理按比例 × 288：底部 8% ≈ 24，中下 28% ≈ 80。
SUBTITLE_FONT_RATIO = {"s": 0.036, "m": 0.045, "l": 0.056}
SUBTITLE_FONT_UNIT = 288.0 / 0.79
SUBTITLE_MARGIN_V = {"bottom": 0.08, "mid": 0.28}


def _even(value: float) -> int:
    """取偶（≥2）：libass 的数字按整数像素算更稳，避免 13.1 这种半像素抖动。"""
    return max(2, int(round(float(value) / 2.0)) * 2)


def _subtitle_bool(raw: dict, key: str, default: bool) -> bool:
    value = raw.get(key)
    return value if isinstance(value, bool) else default


def _subtitle_cfg(raw) -> dict:
    """字幕 JSON → 渲染用字幕配置（缺省/NULL = 遮挡关、生成关 = 旧渲染行为）。"""
    data = raw
    if isinstance(data, str):
        try:
            data = json.loads(data) if data.strip() else {}
        except ValueError:
            data = {}
    if not isinstance(data, dict):
        data = {}
    block_raw = data.get("block") if isinstance(data.get("block"), dict) else {}
    box_raw = block_raw.get("box") if isinstance(block_raw.get("box"), dict) else {}
    box = {}
    for key, default in SUBTITLE_DEFAULT_BOX.items():
        value = box_raw.get(key)
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = default
        box[key] = min(100.0, max(0.0, value))
    box["x"] = min(99.0, box["x"])
    box["y"] = min(99.0, box["y"])
    box["w"] = min(100.0 - box["x"], max(1.0, box["w"]))
    box["h"] = min(100.0 - box["y"], max(1.0, box["h"]))
    style = block_raw.get("style")
    block = {
        "en": _subtitle_bool(block_raw, "en", False),
        "style": style if style in SUBTITLE_BLOCK_STYLES else "blur",
        "box": box,
    }
    gen_raw = data.get("gen") if isinstance(data.get("gen"), dict) else {}
    size = gen_raw.get("size")
    pos = gen_raw.get("pos")
    bg = gen_raw.get("bg")
    gen = {
        "en": _subtitle_bool(gen_raw, "en", False),
        "size": size if size in SUBTITLE_GEN_SIZES else "m",
        "pos": pos if pos in SUBTITLE_GEN_POS else "bottom",
        "stroke": _subtitle_bool(gen_raw, "stroke", True),
        "bg": bg if bg in SUBTITLE_GEN_BGS else "none",
    }
    return {"block": block, "gen": gen}


def _subtitle_block(cfg: dict) -> tuple[dict | None, str]:
    """遮挡配置 → (渲染描述, 降级提示)；关闭返回 ``(None, "")``。

    crop 只有选区贴底/贴顶才裁得动（否则画面几何和填充规则说不清），不贴边时
    按纯色条处理并给一条日志提示（规划 §3.2 要求提示「裁切模式下区域可能被裁掉」）。
    """
    block = cfg.get("block") or {}
    if not block.get("en"):
        return None, ""
    box = dict(block.get("box") or SUBTITLE_DEFAULT_BOX)
    style = block.get("style") or "blur"
    if style == "crop":
        if box["y"] + box["h"] >= 99.0:
            return {"style": "crop", "box": box, "edge": "bottom"}, ""
        if box["y"] <= 1.0:
            return {"style": "crop", "box": box, "edge": "top"}, ""
        return ({"style": "bar", "box": box},
                "裁切遮挡需贴边（选区贴底或贴顶），已按纯色条处理")
    return {"style": style, "box": box}, ""


def _subtitle_gen_style(cfg: dict) -> dict | None:
    """生成字幕样式；gen 关闭返回 None（= 不识别、不烧录，行为与旧版完全一致）。"""
    gen = cfg.get("gen") or {}
    if not gen.get("en"):
        return None
    return {
        "size": gen.get("size") or "m",
        "pos": gen.get("pos") or "bottom",
        "stroke": gen.get("stroke") is not False,
        "bg": gen.get("bg") or "none",
    }


def _subtitle_font() -> str:
    """字幕字体族名：Windows 微软雅黑；macOS 优先苹方，其次冬青黑 / 黑体。

    libass 靠 fontconfig 按族名匹配，系统没有该族名会静默回退 sans-serif（中文可能
    变方框），所以 macOS 上先看字体文件在不在再选族名（启发式；都找不到时仍给
    平台首选名，交给 libass 自己回退）。
    """
    if sys.platform == "win32":
        return "Microsoft YaHei"          # Windows 系统自带，无需探测
    if sys.platform == "darwin":
        for path, family in (
            ("/System/Library/Fonts/PingFang.ttc", "PingFang SC"),
            ("/System/Library/Fonts/Hiragino Sans GB.ttc", "Hiragino Sans GB"),
            ("/System/Library/Fonts/STHeiti Medium.ttc", "Heiti SC"),
        ):
            if Path(path).is_file():
                return family
        return "PingFang SC"
    return "Noto Sans CJK SC"


def _subtitle_force_style(style: dict, effective: dict | None = None) -> str:
    """字幕样式串（force_style）：字体 / 字号 / 底部或中下位置 / 描边 / 背景条。"""
    size = style.get("size") if style.get("size") in SUBTITLE_FONT_RATIO else "m"
    pos = style.get("pos") if style.get("pos") in SUBTITLE_MARGIN_V else "bottom"
    stroke = 2 if style.get("stroke", True) else 0
    border = 3 if style.get("bg") == "semi" else 1   # 3 = 不透明底条（BackColour 半透明黑）
    margin_v = _even(SUBTITLE_MARGIN_V[pos] * 288.0)
    font_size = _even(SUBTITLE_FONT_RATIO[size] * SUBTITLE_FONT_UNIT)
    family = _subtitle_font()
    if effective is not None:
        effective.update(font=family, font_size=font_size, margin_v=margin_v, play_res_y=288,
                         outline=stroke, shadow=1, border_style=border)
    return (
        f"FontName={family},FontSize={font_size},"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H80000000,"
        f"BorderStyle={border},Outline={stroke},Shadow=1,"
        f"Alignment=2,MarginV={margin_v}"
    )


def _subtitle_filter(srt: Path, style: dict, w: int, h: int, effective: dict | None = None) -> str:
    """subtitles 滤镜：路径转义照 ``subtitles.burn``（Windows 盘符的冒号要转义）。

    ``original_size`` 必须带（规划 §3.3）：libass 用它换算字号/边距，缺了在竖屏
    输出上字幕会被放大到离谱。
    """
    # 先转义 subtitles 的选项分隔符，再在滤镜图层引用完整路径，保护逗号、分号和方括号。
    path = srt.as_posix().replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    path = path.replace("'", "'\\''")
    return (f"subtitles='{path}':original_size={w}x{h}:"
            f"force_style='{_subtitle_force_style(style, effective)}'")


# SRT 硬换行：libass 对没有空格的中文不会自动折行（WrapStyle 0–3 实测都不折），
# 而 whisper 一条 cue 常见 20–30 字，9:16 画布上直接烧会左右裁掉文字。所以写 SRT 前
# 按「成片宽高 + 字号档」算每行字数，手动插换行（SRT 一条 cue 的文本可以多行）。
# 行数的上限只用来「均分」（见 _wrap_cue_text）：正常口播 cue 20–30 字，竖屏 2–4 行。
SUBTITLE_MAX_LINES = 4
# CJK 全角字宽 ≈ 字号像素 × 1.12（2026-12-10 实测 720×1280：s 档每字 50.6px、
# m 档 57.8px、l 档 72.6px，换算成「比例 × 1280」的系数分别是 1.10 / 1.00 / 1.01，
# 取 1.12 留余量防描边/标点把行撑宽），再留 5% 左右边距。
SUBTITLE_CHAR_ADVANCE = 1.12
SUBTITLE_LINE_WIDTH = 0.95


def _subtitle_chars_per_line(w: int, h: int, style: dict) -> int:
    """每行最多几个全角字：按成片宽高和字号档算（横屏宽松、竖屏约 9–14 字）。"""
    size = style.get("size") if style.get("size") in SUBTITLE_FONT_RATIO else "m"
    if w <= 0 or h <= 0:
        return 12
    advance = SUBTITLE_FONT_RATIO[size] * h * SUBTITLE_CHAR_ADVANCE
    return max(6, int(w * SUBTITLE_LINE_WIDTH / max(1.0, advance)))


def _wrap_cue_text(text: str, max_chars: int) -> str:
    """按行宽硬换行：每行不超过 max_chars，优先在中文标点后断，行数尽量均分。

    逐行重算「剩余字数需要几行」→ 均分宽度，避免末行只剩一两个字；
    断点后紧跟标点时往后多吃一个字符，避免下一行以逗号/句号开头。
    """
    text = (text or "").strip()
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    punct = "，。、！？；：,.;!?"
    lines: list[str] = []
    rest = text
    while len(rest) > max_chars:
        left = max(1, math.ceil(len(rest) / max_chars))    # 剩余文字至少要几行
        width = max(1, math.ceil(len(rest) / left))        # 均分后的目标行宽
        cut = width
        for index in range(min(len(rest), width), max(1, width - 3) - 1, -1):
            if rest[index - 1] in punct:
                cut = index
                break
        # 避免把标点推到下一行行首
        if cut < len(rest) and rest[cut] in punct and cut < max_chars:
            cut += 1
        lines.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        lines.append(rest)
    return "\n".join(lines)


def _wrap_cues(cues: list[dict], w: int, h: int, style: dict) -> list[dict]:
    """逐条 cue 硬换行（只改 text，不动时间轴），结果仍交给 asr.write_srt 落盘。"""
    max_chars = _subtitle_chars_per_line(w, h, style)
    return [
        {**cue, "text": _wrap_cue_text(str(cue.get("text") or ""), max_chars)}
        for cue in cues
    ]


def _blur_filter(width: int, height: int, radius: int) -> str:
    """boxblur 的半径必须小于各平面短边的一半，按实际裁切后的尺寸限制。"""
    short = min(width, height)
    if short < 8:
        # 极窄选区的色度面连半径 1 都放不下。改用高斯模糊，避免半径归零导致遮挡失效。
        return f"gblur=sigma={radius}:steps=2"
    luma = min(radius, short // 2 - 1)
    # 色度采样取决于输入格式，用滤镜自身的色度尺寸计算，保留原有亮度模糊强度。
    return f"boxblur={luma}:2:'min({luma},max(0,min(cw,ch)/2-1))':2"


def _occlusion_chains(i: int, head: str, vpre: str, block: dict, iw: int, ih: int,
                      chains: list[str]) -> tuple[str, tuple[int, int]]:
    """S6 原片字幕遮挡：在输入段 trim 之后、scale/填充之前盖住选区。

    ``head`` 是该输入的链首（如 ``[0:v:0]``），``vpre`` 是已有的 trim 前置步骤；
    返回 ``(新链首标签, 遮挡后的源尺寸)``：blur / bar 不改变尺寸，crop 会把源变矮。
    选区是**源画面百分比**，按每段自己的源分辨率换算，所以同一份配置能盖住不同
    分辨率的素材；crop 只是裁掉一块画面，底下原字幕信息仍在上游被丢掉。
    """
    if iw <= 0 or ih <= 0:
        return head, (iw, ih)
    box = block.get("box") or {}
    x_pct = max(0.0, min(100.0, float(box.get("x", 0.0))))
    y_pct = max(0.0, min(100.0, float(box.get("y", 0.0))))
    w_pct = max(0.0, min(100.0 - x_pct, float(box.get("w", 100.0))))
    h_pct = max(0.0, min(100.0 - y_pct, float(box.get("h", 15.0))))
    pre = f"{head}{vpre}"
    if block.get("style") == "crop":
        keep = max(2, int(round(ih * (1.0 - h_pct / 100.0))) // 2 * 2)
        keep = min(ih, keep)
        if block.get("edge") == "top":
            chains.append(f"{pre}crop=iw:{keep}:0:{max(0, ih - keep)}[oc{i}]")
        else:
            chains.append(f"{pre}crop=iw:{keep}:0:0[oc{i}]")
        return f"[oc{i}]", (iw, keep)
    # 选区像素坐标（源分辨率、偶数对齐、夹在画面内）
    cw = min(iw, max(2, int(round(iw * w_pct / 100.0)) // 2 * 2))
    ch = min(ih, max(2, int(round(ih * h_pct / 100.0)) // 2 * 2))
    cx = max(0, min(iw - cw, int(round(iw * x_pct / 100.0)) // 2 * 2))
    cy = max(0, min(ih - ch, int(round(ih * y_pct / 100.0)) // 2 * 2))
    if block.get("style") == "bar":
        # 纯色条：黑色 92% 不透明，盖住但不完全死黑（能看出下面有画面）
        chains.append(
            f"{pre}drawbox=x={cx}:y={cy}:w={cw}:h={ch}:color=black@0.92:t=fill[oc{i}]"
        )
        return f"[oc{i}]", (iw, ih)
    # 模糊（默认）：split → crop 选区 → boxblur → overlay 回原位（其余画面零损失）
    radius = max(SUBTITLE_BLUR_MIN,
                 min(SUBTITLE_BLUR_MAX,
                     int(round(min(iw, ih) * SUBTITLE_BLUR_SHORT_RATIO)) // 2 * 2))
    chains.append(f"{pre}split=2[oc{i}a][oc{i}b]")
    chains.append(f"[oc{i}b]crop={cw}:{ch}:{cx}:{cy},{_blur_filter(cw, ch, radius)}[oc{i}blur]")
    chains.append(f"[oc{i}a][oc{i}blur]overlay={cx}:{cy}[oc{i}]")
    return f"[oc{i}]", (iw, ih)


def file_state(path: Path) -> tuple[int, int] | None:
    """用于预检和排队复核，既检查可读性，也检测源文件变更。"""
    try:
        info = path.stat()
        if stat.S_ISREG(info.st_mode) and os.access(path, os.R_OK):
            return info.st_size, info.st_mtime_ns
    except OSError:
        pass
    return None


def _candidate_pool(slot: dict, ratio: str | None = None) -> list[dict]:
    """槽位里「可用候选」：letter ∈ a/b/c、media 未丢失、文件存在；ratio 给定则只要同比例。"""
    out: list[dict] = []
    for c in slot.get("candidates") or []:
        if c.get("letter") not in ("a", "b", "c"):
            continue
        if c.get("media_status", "ok") != "ok":
            continue
        if ratio is not None and c.get("ratio") != ratio:
            continue
        state = c["file_state"] if "file_state" in c else file_state(Path(c.get("abs_path") or ""))
        if state is not None:
            out.append(c)
    return out


def _collect_task_media(conn: sqlite3.Connection, config: list[dict] | selection.Plan) -> list[Path]:
    """渲染时只收已冻结的计划。保留旧版按比例查询候选范围的调用方式。"""
    if isinstance(config, selection.Plan):
        return sorted({Path(c["abs_path"]) for entry in config.entries
                       for row in entry.picks for c in row})
    if any(item.get("group_scope") for item in config):
        return _collect_task_media(conn, _selection_plan(conn, config))

    paths = set()
    for item in config:
        try:
            fw = _load_framework(conn, int(item.get("framework_id")))
        except (TypeError, ValueError, sqlite3.Error):
            continue
        scope = selection.scope_of(item)
        for slot in fw["slots"]:
            pool = [c for c in _candidate_pool(slot) if scope == "all" or c["letter"] == scope]
            for ratio in item.get("ratios") or []:
                same = [c for c in pool if c["ratio"] == ratio]
                for c in (same if same or not _allow_mixed(item) else pool):
                    paths.add(Path(c["abs_path"]))
    return sorted(paths)


def _prepare_transcripts(conn: sqlite3.Connection, task_id: int,
                         plan: selection.Plan) -> tuple[dict[str, dict], list[str]]:
    """S7 任务准备：逐条识别唯一素材，返回 ``({素材路径: 转写结果}, 日志行列表)``。

    任何一次识别失败（ASRError / 文件读不了 / 模型缺失）都回滚成「整个任务不出
    字幕」——只写日志、不阻断出片（规划 §3.6 失败降级）。每步都检查取消。
    """
    paths = _collect_task_media(conn, plan)
    if not paths:
        return {}, ["[字幕] 没有可用素材，已跳过生成字幕"]
    info = asr.model_info()
    model_label = Path(info.get("path") or "").name or str(info.get("path") or "未知")
    # 模型信息先落库，日志顺序才是「模型 → 识别 1/N → 已识别 N 条」
    _log(conn, task_id, f"[字幕] 识别模型：{model_label}（共 {len(paths)} 条素材）")
    conn.commit()
    logs: list[str] = []
    transcripts: dict[str, dict] = {}
    for index, path in enumerate(paths, 1):
        if _is_cancelled(conn, task_id):
            return {}, ["[字幕] 任务已取消，停止识别"]
        _log(conn, task_id, f"[字幕] 识别 {index}/{len(paths)}…")
        conn.commit()
        try:
            transcripts[str(path)] = asr.transcribe_cached(path)
        except Exception as exc:  # ASRError 是 ValueError 子类；其他异常也一并降级
            return {}, [f"[字幕] 识别失败，已跳过：{exc}（本轮成片不出字幕）"]
    logs.append(f"[字幕] 已识别 {len(transcripts)} 条素材")
    return transcripts, logs


def _output_subtitle_segments(segs: list[dict], intro_dur: float, outro_dur: float,
                              cta: dict | None) -> list[dict]:
    """S7：把本条成片的片段组装成 asr.build_output_cues 需要的 segments 列表。

    顺序与 ``_render`` 的 concat 顺序一致：片头（兼容字段，静帧占时长）→ 素材段 →
    片尾（兼容字段，静帧占时长）→ 片尾 CTA（静帧、无字幕）。片头/片尾本来就不该有
    字幕（规划 §3.3），用 still=True 只占时长，避免它们把后面的字幕整体推偏。
    """
    segments: list[dict] = []
    if intro_dur > 0:
        segments.append({"media_path": "", "trim_in": None, "trim_out": None,
                         "duration": round(float(intro_dur), 3), "still": True})
    for seg in segs:
        ti, to, _ = _seg_trim(seg)
        segments.append({
            "media_path": seg.get("abs_path"),
            "trim_in": ti,
            "trim_out": to,
            "duration": seg.get("source_duration") or seg.get("duration"),
            "still": False,
        })
    if outro_dur > 0:
        segments.append({"media_path": "", "trim_in": None, "trim_out": None,
                         "duration": round(float(outro_dur), 3), "still": True})
    if cta:
        segments.append({"media_path": "", "trim_in": None, "trim_out": None,
                         "duration": round(float(cta.get("seconds") or 0), 3), "still": True})
    return segments


_task_queue: "queue.Queue[int]" = queue.Queue()


def _build_vary(vary: dict, seed: int, w: int, h: int, *,
                edit: dict | None = None) -> tuple[str, str, float]:
    """M3 差异化包装：按变体种子生成确定性的滤镜链（视频/音频）和真实变速倍率。

    返回 ``(vf_chain, af_chain, speed)``。``speed`` 语义与 ``asr.build_output_cues``
    一致：``>1`` 播放变快（``setpts=PTS/speed`` + ``atempo=speed``），``<1`` 慢放，
    ``1.0`` = 不变速。**调用方必须把同一个 speed 同时喂给字幕时间轴与 _render**，
    否则烧录的字幕会和画面错位（变速档位是随机抽的，不能事后猜）。
    """
    rng = random.Random(seed)
    vf: list[str] = []
    af: list[str] = []
    speed = 1.0
    lv = _vary_level(vary.get("speed"))
    if lv:
        f = float(rng.choice(SPEED_LEVELS[lv]))
        if f != 1.0:
            speed = f
            vf.append(f"setpts=PTS/{f}")
            # atempo 按采样数重排时间戳。先补齐源音轨中断处的静音，避免后半段抢在字幕前面。
            af.append(f"aresample=async=1:first_pts=0,atempo={f}")
    # v4.76：mirror 支持 "half"（随机约半数，旧值 True 兼容）/"all"（全部镜像）
    mirror = vary.get("mirror")
    mirrored = mirror == "all" or bool(mirror and rng.random() < 0.5)
    if mirrored:
        vf.append("hflip")
    zoom = zoom_y = 1.0
    lv = _vary_level(vary.get("zoom"))
    if lv:
        factor = ZOOM_LEVELS[lv]
        cw = int(w * factor) // 2 * 2
        ch = int(h * factor) // 2 * 2
        if cw >= 16 and ch >= 16:
            zoom, zoom_y = w / cw, h / ch
            vf.append(f"crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,scale={w}:{h}")
    color = None
    lv = _vary_level(vary.get("color"))
    if lv:
        lo, hi, hue_max = COLOR_LEVELS[lv]
        sat = round(rng.uniform(lo, hi), 3)
        hue = rng.choice(range(-hue_max, hue_max + 1))
        color = dict(saturation=sat, hue=hue)
        vf.append(f"eq=saturation={sat}")
        if hue:
            vf.append(f"hue=h={hue}")
    if edit is not None:
        edit.update(mirror=mirrored, zoom=zoom, zoom_y=zoom_y, color=color)
    return ",".join(vf), ",".join(af), speed



def _packaging_media(conn: sqlite3.Connection, mid: int | None) -> dict | None:
    """兼容片头／片尾引用。引用独立片段时也只能取该片段的范围。"""
    if not mid:
        return None
    row = conn.execute(
        "SELECT id AS media_id, source_id, source_duration, abs_path, status, clip_in, clip_out, "
        "split_status, parent_id "
        "FROM media_items WHERE id=?", (mid,),
    ).fetchone()
    if row and media_paths.readable(conn, row["source_id"], Path(row["abs_path"]), row["status"]):
        try:
            library._check_not_splitting(conn, row)
        except ValueError:
            return None
        return dict(row)
    return None


def _resolve_media(conn: sqlite3.Connection, mid: int | None) -> Path | None:
    row = _packaging_media(conn, mid)
    return Path(row["abs_path"]) if row else None


def packaging_snapshot(conn, items, music) -> str:
    """自动出片的包装快照覆盖图片、配乐、片头和片尾，不把路径写入任务。"""
    paths = {}
    for item in items:
        for key in ("intro", "outro"):
            mid = item["vary"].get(key)
            if mid:
                path = _resolve_media(conn, mid)
                if not path:
                    raise ValueError("片头或片尾已不可用，请重新预检")
                paths[f"clip.{mid}"] = path
    layers = []
    for cfg in [music, *(it["music"] for it in items if "music" in it)]:
        layers.extend([cfg, *cfg.get("batch", []), *cfg.get("singles", []), *cfg.get("clips", [])])
    track_ids = {tid for layer in layers for tid in layer.get("track_ids", [])}
    asset_ids = {it[k]["asset_id"] for it in items for k in ("watermark", "cta") if it[k]}
    for table, ids in (("music", track_ids), ("assets", asset_ids)):
        for file_id in ids:
            row = conn.execute(f"SELECT path FROM {table} WHERE id=?", (file_id,)).fetchone()
            if not row:
                raise ValueError("配乐或包装图片已删除，请重新预检")
            path = db.LIBRARY_ROOT / row[0]
            if path.resolve().parent != db.LIBRARY_ROOT.resolve() / table:
                raise ValueError("请先检查配乐或包装图片的位置")
            paths[f"{table}.{file_id}"] = path
    try:
        return selection.digest({k: [str(p), media_paths._version(media_paths._stat(p))]
                                 for k, p in paths.items()})
    except OSError:
        raise ValueError("无法读取包装素材，请重新预检") from None


def enqueue(task_id: int) -> None:
    _task_queue.put(task_id)


def recover_interrupted() -> int:
    """启动时把上次没跑完的任务标成「已中断」。

    渲染队列只在内存里（queue.Queue + daemon 线程），应用被关掉后队列就没了；
    如果只清队列不改库，任务会永远停在「出片中」。已产出的成片记录保留，
    用户可以在任务行点「重跑」用同一份配置重新出一批。
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id FROM tasks WHERE status IN ('pending', 'running', 'cancelling')"
        ).fetchall()
        for r in rows:
            _log(conn, r["id"], "[中断] 上次关闭应用时任务未完成，已停止；可重跑")
            conn.execute(
                "UPDATE tasks SET status='interrupted', "
                "finished_at=datetime('now','localtime') WHERE id = ?",
                (r["id"],),
            )
        conn.commit()
    return len(rows)


def _worker() -> None:
    while True:
        tid = _task_queue.get()
        try:
            run_task(tid)
        except Exception as e:
            with db.connect() as conn:
                # 取消/收尾期间出的异常不能让状态从 cancelled 变成 error
                conn.execute(
                    "UPDATE tasks SET status = CASE WHEN status IN ('cancelled','cancelling') "
                    "THEN 'cancelled' ELSE 'error' END, "
                    "finished_at = CASE WHEN status IN ('cancelled','cancelling') THEN finished_at "
                    "ELSE datetime('now','localtime') END, log = log || ? WHERE id = ?",
                    (f"\n[错误] 任务异常终止: {e}", tid),
                )
                conn.commit()


threading.Thread(target=_worker, daemon=True, name="qcmix-render").start()


def _log(conn: sqlite3.Connection, task_id: int, msg: str) -> None:
    conn.execute(
        "UPDATE tasks SET log = log || ? WHERE id = ?",
        (f"\n{time.strftime('%H:%M:%S')} {msg}", task_id),
    )


def _is_cancelled(conn: sqlite3.Connection, task_id: int) -> bool:
    row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
    # cancelling = 用户已点取消、渲染循环还没走到检查点：同样视为要停
    return row is None or row["status"] in ("cancelled", "cancelling")


def _load_framework(conn: sqlite3.Connection, fid: int) -> dict:
    fw = conn.execute("SELECT * FROM frameworks WHERE id = ?", (fid,)).fetchone()
    if fw is None:
        raise ValueError(f"框架不存在: {fid}")
    slots = []
    for s in conn.execute(
        "SELECT * FROM slots WHERE framework_id = ? ORDER BY position, id", (fid,)
    ).fetchall():
        cands = []
        # kind 只用于素材筛选。整理分类不改变已入槽的内容，也不参与排队校验。
        for c in conn.execute(
            "SELECT c.id, c.position, c.letter, c.media_id, c.trim_in, c.trim_out, m.abs_path, m.duration, "
            "m.ratio, m.has_audio, m.source_id, m.source_duration, m.clip_in, m.clip_out, "
            "m.width, m.height, m.fps, m.status AS media_status, m.name AS media_name, "
            "m.split_status, m.parent_id "
            "FROM candidates c JOIN media_items m ON m.id = c.media_id "
            # 将 id 限制下推到 UNION ALL 的两个分支，避免每个槽位均扫描完整素材库。
            "WHERE c.slot_id = ? AND m.id IN (SELECT media_id FROM candidates WHERE slot_id=?) "
            "ORDER BY c.position, c.id",
            (s["id"], s["id"]),
        ).fetchall():
            cands.append(dict(c))
        slots.append({"id": s["id"], "name": s["name"], "position": s["position"],
                      "candidates": cands})
    return {"id": fid, "name": fw["name"], "slots": slots}


def _source_state(conn, row):
    """预检与渲染前共用文件检查。旧库后台补全内容摘要不应使已排队任务失效。"""
    path = Path(row["abs_path"])
    proof = media_paths.stored(conn, row["source_id"])
    try:
        library._check_not_splitting(conn, row)
        readable = row["media_status"] == "ok" and media_paths.matches(path, proof)
    except ValueError:
        readable = False
    return file_state(path) if readable else None, proof.get("file_id")


def _selection_plan(conn: sqlite3.Connection, items: list[dict]) -> selection.Plan:
    """只在此处读取数据库与文件系统。旧任务没有种子时为本次执行生成。"""
    frameworks = {}
    states = {}
    config = []
    for item in items:
        fid = item["framework_id"]
        config.append(dict(item, selection_seed=item.get("selection_seed") or uuid.uuid4().hex))
        if fid in frameworks:
            continue
        fw = frameworks[fid] = _load_framework(conn, fid)
        for slot in fw["slots"]:
            for c in slot["candidates"]:
                mid = c["source_id"]
                if mid not in states:
                    states[mid] = _source_state(conn, c)
                # 同源各片段共享一次可读性检查。只把影响选片的证据写进快照。
                c["file_state"], c["source_file_id"] = states[mid]
                c.pop("split_status")
                c.pop("parent_id")
    return selection.build(config, frameworks)


def _candidates(frameworks):
    for fw in frameworks.values():
        for slot in fw["slots"]:
            yield from slot["candidates"]


def _source_token(path, version, content):
    return selection.digest([path, *(version[k] for k in media_paths.FILE_FIELDS), content])


def queued_sources(conn, plan: selection.Plan) -> dict:
    """提交端记录有内容摘要的原件。只存一次短摘要，旧任务保持原有严格校验。"""
    proofs = {}
    for c in _candidates(plan.frameworks):
        key = str(c["source_id"])
        if c["file_state"] and key not in proofs:
            saved = media_paths.stored(conn, c["source_id"])
            if saved.get("sha256"):
                proofs[key] = _source_token(c["abs_path"], saved, saved["sha256"])
    return proofs


def _only_relocated(conn, config, plan) -> bool:
    """仅在开工复检时还原旧路径重算原摘要。实际渲染始终使用重新检查后的新计划。"""
    proofs = config[0].get("_queued_sources")
    if not isinstance(proofs, dict) or not proofs:
        return False
    before = copy.deepcopy(plan.frameworks)
    checked = {}
    for c in _candidates(before):
        mid = c["source_id"]
        proof = proofs.get(str(mid))
        if not proof or not c["file_state"]:
            continue
        if mid not in checked:
            saved = media_paths.stored(conn, mid)
            content = saved.get("sha256")
            checked[mid] = None
            if not content or _source_token(c["abs_path"], saved, content) == proof:
                continue
            old = next((v for v in saved.get("previous", [])
                        if _source_token(v["path"], v, content) == proof), None)
            if not old:
                return False
            try:
                if media_paths.fingerprint(Path(c["abs_path"])) != content:
                    return False
            except (OSError, ValueError):
                return False
            checked[mid] = old
        if old := checked[mid]:
            c.update(abs_path=old["path"], file_state=(old["size"], old["mtime_ns"]),
                     source_file_id=old["file_id"])
    if not any(checked.values()):
        return False
    original = selection.build(config, before)
    return all(item.get("selection_version") == selection.VERSION and
               item.get("plan_digest") == token["plan_digest"]
               for item, token in zip(config, original.items))


def _checked_plan(conn: sqlite3.Connection, config: list[dict]) -> selection.Plan:
    plan = _selection_plan(conn, config)
    for i, (item, token) in enumerate(zip(config, plan.items), 1):
        if item.get("group_scope") or item.get("plan_digest"):
            if (item.get("selection_version") != selection.VERSION
                    or item.get("plan_digest") != token["plan_digest"]):
                if _only_relocated(conn, config, plan):
                    break
                raise ValueError(f"条目 {i} · {selection.STALE}")
    if any(e.summary["blocked"] for e in plan.entries):
        raise ValueError("申请条数超过可用组合数，请重新检查")
    return plan


def _changed_inputs(conn: sqlite3.Connection, segs: list[dict]) -> list[str]:
    """开工后不换片。识别、等待上一条渲染期间有修改时，阻止受影响的输出。"""
    checked = {}
    missing = []
    for seg in segs:
        mid = seg["source_id"]
        if mid not in checked:
            row = conn.execute("SELECT id AS source_id, abs_path, status AS media_status, "
                               "split_status, parent_id FROM media WHERE id=?", (mid,)).fetchone()
            checked[mid] = bool(row and row["abs_path"] == seg["abs_path"]
                                and _source_state(conn, row) == (seg["file_state"], seg["source_file_id"]))
        current = conn.execute(
            "SELECT c.slot_id, c.position, c.letter, c.media_id, c.trim_in, c.trim_out, "
            "m.source_id, m.source_duration, m.clip_in, m.clip_out "
            "FROM candidates c JOIN media_items m ON m.id=c.media_id WHERE c.id=? AND m.id=?",
            (seg["id"], seg["media_id"]),
        ).fetchone()
        if (not checked[mid] or not current
                or any(current[key] != seg[key] for key in ("slot_id", "position", "letter", "media_id"))
                or selection.segment_key(dict(current)) != selection.segment_key(seg)):
            missing.append(f"槽位「{seg['slot']}」素材或候选已变化，请重新检查：{seg['media_name']}")
    return missing


def _vary_label(vary: dict) -> str:
    bits = []
    if _vary_level(vary.get("speed")): bits.append("变速")
    mirror = vary.get("mirror")
    if mirror == "all": bits.append("镜像·全部")
    elif mirror: bits.append("镜像")
    if _vary_level(vary.get("zoom")): bits.append("放大")
    if _vary_level(vary.get("color")): bits.append("调色")
    if vary.get("intro"): bits.append("片头")
    if vary.get("outro"): bits.append("片尾")
    return " · ".join(bits)


def _verify_output(path: Path, *, expected_dur: float, width: int, height: int,
                   fps: float, expect_audio: bool) -> None:
    """P0-A3 落库前媒体自检：画幅 / 时长 / 应有音轨，任一不符抛 RuntimeError。

    调用方捕获后删除坏片、把本条计入 ``failed``（A2），不静默产出坏片。
    时长容差取「≥0.15s 且 ≥3 帧」：编码器/音频 priming 的正常误差，按 1 帧卡会误杀。
    """
    info = utils.probe(path)
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None:
        raise RuntimeError("成片自检失败：没有视频流")
    vw, vh = int(v.get("width") or 0), int(v.get("height") or 0)
    if width > 0 and height > 0 and (vw, vh) != (int(width), int(height)):
        raise RuntimeError(f"成片自检失败：画幅 {vw}x{vh} ≠ 目标 {width}x{height}")
    if expect_audio and a is None:
        raise RuntimeError("成片自检失败：素材有音轨/启用了 BGM，成片却没有音轨")
    actual = float((info.get("format") or {}).get("duration") or 0)
    tol = max(0.15, 3.0 / max(float(fps or 0), 1.0))
    if expected_dur > 0 and abs(actual - expected_dur) > tol:
        raise RuntimeError(
            f"成片自检失败：时长 {actual:.2f}s 与预期 {expected_dur:.2f}s 相差超过 {tol:.2f}s"
        )
    # 已补齐的音轨会撑满封装时长，不能据此推断快速定位后的画面也完整。
    try:
        video_duration = float(v.get("duration") or 0)
    except (TypeError, ValueError):
        video_duration = 0.0
    if video_duration > 0 and expected_dur > 0 and abs(video_duration - expected_dur) > tol:
        raise RuntimeError(
            f"成片自检失败：视频流时长 {video_duration:.2f}s 与预期 {expected_dur:.2f}s 不一致"
        )
    if a is not None:
        try:
            adur = float(a.get("duration") or 0)
        except (TypeError, ValueError):
            adur = 0.0
        atol = max(0.30, 4.0 / max(float(fps or 0), 1.0))
        if adur > 0 and expected_dur > 0 and abs(adur - expected_dur) > atol:
            raise RuntimeError(
                f"成片自检失败：音轨时长 {adur:.2f}s 与成片预期 {expected_dur:.2f}s 不一致"
            )


def _check_render_sources(segs, identities):
    """配乐预处理和编码期间可能有外部换片。不能用新文件完成旧计划。"""
    for seg in segs:
        if not seg.get("file_state"):
            continue
        file = identities[Path(seg["abs_path"])]
        if ((file["size"], file["mtime_ns"]) != seg["file_state"]
                or seg.get("source_file_id") and file["file_id"] != seg["source_file_id"]):
            raise ValueError("渲染期间原片已变化，请重新检查素材")


def _render(
    segs: list[dict],
    out_path: Path,
    vf_chain: str = "",
    af_chain: str = "",
    intro: Path | None = None,
    outro: Path | None = None,
    intro_has_audio: bool = False,
    outro_has_audio: bool = False,
    intro_dur: float = 0.0,
    outro_dur: float = 0.0,
    target: tuple[int, int, float] | None = None,
    fill: str = "blur",
    audio_norm: bool = False,
    watermark: dict | None = None,
    cta: dict | None = None,
    bgm: dict | None = None,
    subtitle_srt: Path | None = None,
    subtitle_style: dict | None = None,
    subtitle_block: dict | None = None,
    speed: float = 1.0,
    edit: dict | None = None,
    fast_seek: bool = True,
) -> str:
    """拼接成片（v4.55 渲染地基；C1 增画面填充 + 音量归一）。

    - 输入统一归一：scale + pad 到目标尺寸、fps、SAR=1、yuv420p——混分辨率/混帧率不再失败；
    - C1-3 画面填充：输入比例 ≠ 成片比例时按 black / blur / crop 处理（同比例不进分支）；
    - C1-2 音量归一：loudnorm 接在 concat 与 atempo 之后（开启即走重编码）；
    - C3 候选裁剪：带 trim_in/trim_out 的输入先 trim/atrim + setpts 归零，再归一；
    - C2 水印：全局滤镜之后按九宫格 overlay（只按宽等比缩放 + 透明度）；
    - C2 片尾 CTA：图片按秒数转成尾段参与 concat（无音轨补静音，总时长 +N 秒）；
    - S5 BGM：全局 BGM 混在 concat 之后、loudnorm 之前；片段 BGM 在该段输入阶段混入，
      全局 BGM 在片段窗口内让位（volume 表达式置零）；启用 BGM 一律走重编码；
    - S6 遮挡：每个素材段在 trim 之后、scale/填充之前按源画面百分比盖住选区
      （blur / 纯色条 / 裁切），片头片尾与 CTA 图不遮挡；
    - S7 生成字幕：``subtitle_srt`` 在填充/裁切之后、水印之前用 libass 烧录；
      **时间轴由调用方按同一条 ``speed`` 预先映射好**（``asr.build_output_cues``），
      这里的 ``speed`` 只做一致性兜底（非法值按 1.0 处理）——SRT 与画面必须同源；
      有字幕一律走重编码（不能流拷贝）；
    - 片头/片尾允许不同分辨率；无音轨时用 anullsrc 补静音；
    - 只有「无滤镜 + 无片头片尾 + 源尺寸/帧率一致」才走流拷贝快路径，其余走归一重编码；
    - 两条路径都剥离元数据（-map_metadata -1）。
    - 返回实际走的路径：``"copy"``（流拷贝）/ ``"reencode"``（归一重编码），供日志与验收断言。
    """
    try:
        speed = float(speed)
        if speed <= 0:
            speed = 1.0
    except (TypeError, ValueError):
        speed = 1.0
    w = int(segs[0].get("width") or 0) if segs else 0
    h = int(segs[0].get("height") or 0) if segs else 0
    fps = float(segs[0].get("fps") or 0) if segs else 0.0
    if target:
        w, h, fps = target
    if w <= 0 or h <= 0:
        info = utils.probe(Path(segs[0]["abs_path"]))
        v = next((x for x in info.get("streams", []) if x.get("codec_type") == "video"), {})
        w = int(v.get("width") or 720)
        h = int(v.get("height") or 1280)
    fps = min(max(float(fps or 30.0), 1.0), 120.0)

    srcs: list[tuple[Path, bool, float, int, int, bool, float | None, float | None]] = []
    if intro:
        iw, ih = _media_dims(intro)
        info = (edit or {}).get("intro_media") or {}
        srcs.append((intro, bool(intro_has_audio), float(intro_dur or 0), iw, ih, False,
                     info.get("clip_in"), info.get("clip_out")))
    for c in segs:
        ti, to, eff = _seg_trim(c)
        srcs.append((
            Path(c["abs_path"]), bool(c.get("has_audio")), eff,
            int(c.get("width") or 0), int(c.get("height") or 0), False, ti, to,
        ))
    if outro:
        ow, oh = _media_dims(outro)
        info = (edit or {}).get("outro_media") or {}
        srcs.append((outro, bool(outro_has_audio), float(outro_dur or 0), ow, oh, False,
                     info.get("clip_in"), info.get("clip_out")))
    if cta:
        cw, ch = _media_dims(cta["path"])
        srcs.append((Path(cta["path"]), False, float(cta["seconds"]), cw, ch, True, None, None))
    total_dur = sum(float(d or 0) for _p, _has, d, *_ in srcs) or 1.0
    # P0-A3：水印/BGM 的裁剪与淡出都按「变速后的成片时长」算。total_dur 是变速前的素材总长，
    # slow motion（speed<1）时成片更长；仍用 total_dur 会让水印/BGM 提前结束、画面被截断。
    final_dur = total_dur / speed if speed > 0 else total_dur
    # S6 遮挡：只作用在素材段（片头/片尾/CTA 是包装素材，不该被原片字幕遮挡盖住）。
    # srcs 顺序 = [片头?] + segs + [片尾?] + [CTA?]，所以素材段是连续的一段下标。
    occlude_from = 1 if intro else 0
    occlude_to = occlude_from + len(segs)
    # ---- S5 BGM：片段窗口（成片时间轴坐标；全局 BGM 在这些区间让位）----
    clip_seg: dict[int, dict] = {}          # srcs 下标 → 片段 BGM 描述
    bgm_windows: list[tuple[float, float]] = []
    if bgm:
        clip_by_media = {int(c["media_id"]): c for c in (bgm.get("clips") or [])}
        seg_offset = 1 if intro else 0
        timeline = float(intro_dur or 0) if intro else 0.0
        for j, c in enumerate(segs):
            eff = _seg_trim(c)[2]
            mid = c.get("media_id")
            if mid is not None and int(mid) in clip_by_media:
                clip_seg[seg_offset + j] = clip_by_media[int(mid)]
                # 成片时间轴 = 变速后：全局 BGM 在片段窗口让位的位置也要 /speed
                bgm_windows.append((timeline / speed, (timeline + eff) / speed))
            timeline += eff
    has_bgm = bool(bgm and (bgm.get("path") or clip_seg))
    # 边界：全静音输入经 anullsrc 补齐后整条无音可归一，loudnorm 会算出 -inf/NaN 让 AAC 编码失败，
    # 这种输出直接跳过音量归一（画面流程不受影响）；有 BGM 时混音后仍有声，不能跳过。
    if audio_norm and not has_bgm and not any(has for _p, has, *_ in srcs):
        audio_norm = False

    # 沿用渲染器已选定的顺序、几何与混音窗口。流拷贝也要记录完整主轨。
    if edit is not None:
        paths = {src[0] for src in srcs}
        if watermark:
            paths.add(watermark["path"])
        edit.update(
            width=w, height=h, fps=fps, speed=speed, duration=final_dur,
            srcs=srcs, fills=[], identities={p: edit_record.identity(p) for p in paths},
            audio_norm=audio_norm, music_main=bgm if bgm and bgm.get("path") else None,
            music_clips=clip_seg, music_windows=bgm_windows, watermark=None,
            subtitle_block=subtitle_block, subtitle_style=dict(subtitle_style or {}) if subtitle_srt else None,
        )
        _check_render_sources(segs, edit["identities"])

    # 快路径：无差异化、无片头片尾，且所有片段尺寸/帧率一致
    uniform = True
    for c in segs:
        if int(c.get("width") or 0) != w or int(c.get("height") or 0) != h:
            uniform = False
            break
        if c.get("fps") and abs(float(c["fps"]) - fps) > 0.01:
            uniform = False
            break
    trimmed_any = any(src[6] is not None for src in srcs)
    align_cuts = trimmed_any and len(srcs) > 1
    if (not (vf_chain or af_chain or audio_norm or intro or outro or watermark or cta
             or trimmed_any or has_bgm or subtitle_srt or subtitle_block)
            and uniform and _fast_audio_ok(segs)):
        if _fast_copy_concat(segs, out_path):
            return "copy"

    # 重编码路径：每个输入先归一（尺寸/帧率/SAR/像素格式 + 音轨补齐），再 concat，最后套全局差异化滤镜
    inputs: list[str] = []
    offsets = []
    for p, _has, _dur, _iw, _ih, still, _ti, _to in srcs:
        if still:
            # C2：片尾 CTA 图片 → 按秒数循环成视频片段
            inputs += ["-loop", "1", "-t", f"{max(0.1, _dur):.3f}", "-i", str(p)]
            offsets.append(0)
        else:
            args, offset = cut.seek_input(p, _ti, fast=fast_seek)
            inputs += args
            offsets.append(offset)
    if edit is not None:
        edit["used_seek"] = any(offsets)
    chains: list[str] = []
    labels: list[str] = []
    # S5 BGM 输入：全局 BGM + 各片段 BGM（loop 时 -stream_loop -1；片段级参数各自独立）
    bgm_main_idx: int | None = None
    bgm_clip_idx: dict[int, int] = {}
    if has_bgm:
        if bgm.get("path"):
            bgm_main_idx = len(srcs)
            if bgm.get("loop", True):
                inputs += ["-stream_loop", "-1"]
            inputs += ["-i", str(bgm["path"])]
        for src_i in sorted(clip_seg):
            clip = clip_seg[src_i]
            bgm_clip_idx[src_i] = (len(srcs) + (1 if bgm_main_idx is not None else 0)
                                   + len(bgm_clip_idx))
            if clip.get("loop", True):
                inputs += ["-stream_loop", "-1"]
            inputs += ["-i", str(clip["path"])]
    null_i = len(srcs) + (1 if bgm_main_idx is not None else 0) + len(bgm_clip_idx)
    for i, (p, has_audio, dur, iw, ih, _still, ti, to) in enumerate(srcs):
        # C3：候选裁剪 → 先 trim 到有效片段并把时间戳归零，再进归一/填充
        vpre, apre = cut.trim_filters(ti, to, offsets[i])
        vhead = f"[{i}:v:0]"
        src_w, src_h = iw, ih
        # S6：原片字幕遮挡（trim 之后、scale/填充之前，按源画面百分比换算像素）
        if subtitle_block and occlude_from <= i < occlude_to:
            vhead, (src_w, src_h) = _occlusion_chains(
                i, vhead, vpre, subtitle_block, iw, ih, chains
            )
            vpre = ""
        pad = _same_ratio(src_w, src_h, w, h) or fill == "black"
        normalize = f"setsar=1,fps={fps:g},format=yuv420p"
        if align_cuts and ti is not None:
            # concat 取音画较长者作下一段起点。25 fps 的 0.70 秒可能有 18 帧，
            # 直接拼接会每段多 20 ms。第 N 帧（从 0 起）推算的总长为 PTS*(N+1)/N，
            # 故只在末端超长时限制时间戳，精确的音频跨度负责推进拼接时钟。
            normalize += (f",settb=AVTB,trim=duration={dur:.6f},"
                          f"setpts='min(PTS,{round(dur*1_000_000)}*N/(N+1))'")
        if edit is not None:
            edit["fills"].append("black" if pad else fill)
        if pad:
            # 同比例（或用户选「黑边」）：等比放进画布，多余留黑（v4.55 原路径）
            chains.append(
                f"{vhead}{vpre}scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"{normalize}[v{i}]"
            )
        elif fill == "crop":
            # 「裁切填满」：放大到铺满画布，再居中裁掉溢出部分（不露黑边）
            chains.append(
                f"{vhead}{vpre}scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},"
                f"{normalize}[v{i}]"
            )
        else:
            # 「模糊背景」（默认）：背景铺满+模糊，前景等比缩小居中叠加（主体不变形）
            chains.append(f"{vhead}{vpre}split=2[ba{i}][fa{i}]")
            chains.append(
                f"[ba{i}]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},{_blur_filter(w, h, BLUR_RADIUS)}[bb{i}]"
            )
            chains.append(
                f"[fa{i}]scale={w}:{h}:force_original_aspect_ratio=decrease[ff{i}]"
            )
            chains.append(
                f"[bb{i}][ff{i}]overlay=(W-w)/2:(H-h)/2,"
                f"{normalize}[v{i}]"
            )
        afmt = "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo"
        clip = clip_seg.get(i)
        a_src = f"[sa{i}]" if clip else f"[a{i}]"
        if has_audio:
            # C3：音频同步裁剪（与视频同一入/出点，时间戳归零）
            chains.append(f"[{i}:a:0]{apre}{afmt}{a_src}")
        else:
            d = dur if dur > 0 else (utils.duration(p) if p.is_file() else 1.0)
            inputs += ["-f", "lavfi", "-t", f"{max(0.1, d):.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
            chains.append(f"[{null_i}:a:0]{afmt}{a_src}")
            null_i += 1
        if clip:
            # S5 片段 BGM：在该段输入阶段混入（不替换原声）；长度按段时长循环/裁断
            seg_dur = max(0.1, float(dur or 0) or 1.0)
            csteps = [afmt, f"volume={float(clip.get('volume') or 0.12):.3f}"]
            cfi = float(clip.get("fade_in") or 0.0)
            cfo = float(clip.get("fade_out") or 0.0)
            if cfi > 0:
                csteps.append(f"afade=t=in:st=0:d={cfi:g}")
            csteps.append(f"atrim=0:{seg_dur:.3f}")
            if cfo > 0:
                csteps.append(f"afade=t=out:st={max(0.0, seg_dur - cfo):.3f}:d={cfo:g}")
            chains.append(f"[{bgm_clip_idx[i]}:a]{','.join(csteps)}[cbgm{i}]")
            chains.append(
                f"[sa{i}][cbgm{i}]amix=inputs=2:duration=first:normalize=0:dropout_transition=0[a{i}]"
            )
        labels.append(f"[v{i}][a{i}]")
    n = len(srcs)
    # 每帧只在整条成片的时间轴上取整一次，避免分段舍入误差累积。
    concat = "".join(labels) + f"concat=n={n}:v=1:a=1"
    if align_cuts:
        chains.append(concat + f"[vc][aa];[vc]fps={fps:g}:eof_action=pass[vv]")
    else:
        chains.append(concat + "[vv][aa]")
    vmap, amap = "[vv]", "[aa]"
    if vf_chain:
        chains.append(f"[vv]{vf_chain}[vo]")
        vmap = "[vo]"
    # S7 生成字幕：差异化/填充之后、水印之前烧录（水印压在最上层）。
    # 时间轴同源：run_task 用同一条 speed 既做 setpts/atempo（vf/af_chain 里）又生成 SRT，
    # 所以这里不再二次变换；speed 参数保留在签名里做一致性兜底（非法值按 1.0）。
    if subtitle_srt is not None:
        effective = edit["subtitle_style"] if edit is not None else None
        sub_filter = _subtitle_filter(Path(subtitle_srt), subtitle_style or {}, w, h, effective)
        chains.append(f"{vmap}{sub_filter}[vsub]")
        vmap = "[vsub]"
    # C1-2 音量归一：接在 concat 与 atempo 之后做单遍 loudnorm
    if has_bgm:
        # S5：原声处理（atempo）→ 与全局 BGM 混音 → loudnorm（BGM 不参与素材变速）
        orig = "[aa]"
        if af_chain:
            chains.append(f"[aa]{af_chain}[aa_processed]")
            orig = "[aa_processed]"
        if bgm_main_idx is not None:
            vol = float(bgm.get("volume") if bgm.get("volume") is not None else 0.12)
            if bgm_windows:
                # 片段 BGM 窗口内全局 BGM 让位：volume 表达式按窗口置零
                win = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in bgm_windows)
                vol_arg = f"volume='if(gt({win},0),0,{vol:.3f})':eval=frame"
            else:
                vol_arg = f"volume={vol:.3f}"
            bsteps = [
                f"aformat=sample_fmts=fltp:sample_rates={BGM_SAMPLE_RATE}:channel_layouts=stereo",
                vol_arg,
            ]
            fade_in = float(bgm.get("fade_in") or 0.0)
            fade_out = float(bgm.get("fade_out") or 0.0)
            if fade_in > 0:
                bsteps.append(f"afade=t=in:st=0:d={fade_in:g}")
            bsteps.append(f"atrim=0:{final_dur:.3f}")
            if fade_out > 0:
                bsteps.append(f"afade=t=out:st={max(0.0, final_dur - fade_out):.3f}:d={fade_out:g}")
            chains.append(f"[{bgm_main_idx}:a]{','.join(bsteps)}[bgm]")
            chains.append(
                f"{orig}[bgm]amix=inputs=2:duration=first:normalize=0:dropout_transition=0[amix]"
            )
            orig = "[amix]"
        if audio_norm:
            chains.append(f"{orig}{LOUDNORM}[ao]")
            orig = "[ao]"
        amap = orig
    else:
        af_all = af_chain
        if audio_norm:
            af_all = ",".join(x for x in (af_chain, LOUDNORM) if x)
        if af_all:
            chains.append(f"[aa]{af_all}[ao]")
            amap = "[ao]"
    # C2 水印：last-mile overlay，九宫格定位、宽度百分比缩放、整体透明度
    if watermark:
        wm_w = max(16, int(w * watermark["scale"] / 100.0) // 2 * 2)
        iw_wm, ih_wm = _media_dims(watermark["path"])
        wm_h = (max(2, int(round(wm_w * ih_wm / iw_wm / 2.0)) * 2)
                if iw_wm and ih_wm else wm_w)
        wm_idx = null_i
        # 必须给有限时长：无限 -loop 输入会让编码器永不结束（实测输出文件无限增长）；
        # 输入时长按变速后的成片时长 +2s 余量，overlay 用 eof_action=pass 由主片收尾。
        inputs += ["-loop", "1", "-t", f"{final_dur + 2.0:.3f}",
                   "-i", str(watermark["path"])]
        alpha = min(1.0, max(0.1, watermark["opacity"] / 100.0))
        chains.append(
            f"[{wm_idx}:v]scale={wm_w}:{wm_h},format=rgba,"
            f"colorchannelmixer=aa={alpha:.3f}[wm]"
        )
        wx, wy = _wm_xy(watermark["position"], w, h, wm_w, wm_h)
        if edit is not None:
            edit["watermark"] = dict(
                path=watermark["path"], asset_id=watermark["asset_id"],
                original_width=iw_wm, original_height=ih_wm,
                x=wx, y=wy, width=wm_w, height=wm_h, opacity=alpha,
            )
        # P0-A3：水印结束不能让主片提前收尾（shortest=1 会把慢放成片截到水印长度）。
        # eof_action=pass：水印输入结束后继续透传主画面；主片自然收尾。
        chains.append(f"{vmap}[wm]overlay={wx}:{wy}:eof_action=pass:shortest=0:format=auto,"
                      f"format=yuv420p[vwm]")
        vmap = "[vwm]"
    cmd = [
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        *inputs,
        "-filter_complex", ";".join(chains),
        "-map", vmap, "-map", amap,
        "-map_metadata", "-1",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-r", f"{fps:g}",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        str(out_path),
    ]
    utils.run(cmd)
    return "reencode"


def _render_verified(segs: list[dict], path: Path, *, verify: dict, **options) -> str:
    """索引损坏或定位后音画时长异常时，从头解码重试一次。"""
    for fast in (True, False):
        try:
            mode = _render(segs, path, fast_seek=fast, **options)
            _verify_output(path, **verify)
            _check_render_sources(segs, {p: edit_record.identity(p)
                                         for p in {Path(s["abs_path"]) for s in segs}})
            return mode
        except Exception as exc:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            if (not fast or not options["edit"].get("used_seek") or not isinstance(exc, RuntimeError)
                    or "No space left" in str(exc) or "Permission denied" in str(exc)):
                raise


def _pick_slot_candidate(slot: dict, ratio: str, swap: str, group: str,
                         allow_mixed: bool, k: int) -> tuple[dict | None, bool, str]:
    """v4.77 选材：同比例优先，必要时跨比例回退。

    返回 ``(候选, 是否跨比例, 跳过原因)``；候选为 None 时第三项是写进日志的原因。
    同比例池内仍按原逻辑（固定组严格匹配字母 / 轮换按 k / 随机）；跨比例回退
    同样遵守组字母（固定组只回退同组候选）。
    """
    same = _candidate_pool(slot, ratio)
    cross = [c for c in _candidate_pool(slot) if c.get("ratio") != ratio] if allow_mixed else []
    pools = [(same, False)]
    if cross:
        pools.append((cross, True))
    for pool, is_cross in pools:
        if not pool:
            continue
        if swap == "cycle":
            return pool[k % len(pool)], is_cross, ""
        if swap == "random":
            return random.choice(pool), is_cross, ""
        pick = next((c for c in pool if c.get("letter") == group), None)
        if pick is not None:
            return pick, is_cross, ""
    if not same:
        if cross:
            return None, False, (
                "在 " + ratio + " 下无「" + group + "」组候选（跨比例回退后仍无）"
            )
        return None, False, (
            "在 " + ratio + " 下无可用候选" + ("（跨比例回退后仍无）" if allow_mixed else "")
        )
    return None, False, (
        "在 " + ratio + " 下无「" + group + "」组候选"
        + ("（跨比例回退后仍无）" if cross else "")
    )


def _first_same_ratio_dims(fw: dict, ratio: str) -> tuple[int, int] | None:
    """框架里第一份可用的同比例候选分辨率（跨比例回退时用来定目标画布）。"""
    for slot in fw["slots"]:
        for c in _candidate_pool(slot, ratio):
            w = int(c.get("width") or 0)
            h = int(c.get("height") or 0)
            if w > 0 and h > 0:
                return w, h
    return None


def _target_canvas(segs: list[dict], fw: dict, ratio: str,
                   cross_used: bool) -> tuple[int, int]:
    """v4.77 目标画布：未跨比例 = 首段分辨率（旧行为）；跨比例 = 同比例候选分辨率，
    没有同比例候选时用目标比例的标准画布（1:1 = 1080×1080）。"""
    if not cross_used:
        return int(segs[0].get("width") or 0), int(segs[0].get("height") or 0)
    same = _first_same_ratio_dims(fw, ratio)
    if same:
        return same
    return RATIO_CANVAS.get(
        ratio, (int(segs[0].get("width") or 0), int(segs[0].get("height") or 0))
    )


def run_task(task_id: int) -> None:
    with db.connect() as conn:
        t = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if t is None:
            return
        if t["status"] in ("cancelled", "cancelling"):
            # 排队期间就被取消：worker 取到后直接收尾，不进入渲染
            conn.execute(
                "UPDATE tasks SET status='cancelled', "
                "finished_at=COALESCE(finished_at, datetime('now','localtime')) WHERE id = ?",
                (task_id,),
            )
            conn.commit()
            return
        config = json.loads(t["config"])
        try:
            music_raw = t["music"]
        except IndexError:  # 极旧库尚未跑 migrate（正常启动流程会先补列）
            music_raw = None
        try:
            music_cfg = json.loads(music_raw) if music_raw else {}
        except (TypeError, ValueError):
            music_cfg = {}
        if not isinstance(music_cfg, dict):
            music_cfg = {}
        # S6/S7 字幕：任务级配置（列不存在/NULL 时按默认：遮挡关、生成关 = 旧行为）
        try:
            subtitle_raw = t["subtitle"]
        except IndexError:
            subtitle_raw = None
        default_subtitle = _subtitle_cfg(subtitle_raw)
        # 条件更新：读状态与置 running 之间用户可能刚点了取消（cancelling），不能覆盖
        cur = conn.execute(
            "UPDATE tasks SET status='running', log='', skipped=0, failed=0 "
            "WHERE id = ? AND status NOT IN ('cancelled','cancelling')",
            (task_id,),
        )
        conn.commit()
        if cur.rowcount == 0:
            conn.execute(
                "UPDATE tasks SET status='cancelled', "
                "finished_at=COALESCE(finished_at, datetime('now','localtime')) WHERE id = ?",
                (task_id,),
            )
            conn.commit()
            return

        # 在创建输出目录、识别字幕前冻结整批，排队期间发生的变化不静默替换。
        try:
            conn.execute("BEGIN")
            plan = _checked_plan(conn, config)
            expected_pack = config[0].get("_agent_packaging") if config else None
            if expected_pack and packaging_snapshot(conn, config, music_cfg) != expected_pack:
                raise ValueError("排队期间配乐或包装素材变化，请重新预检")
            conn.commit()
        except ValueError as exc:
            conn.rollback()
            _log(conn, task_id, f"[失败] 选片计划无效：{exc}")
            conn.execute(
                "UPDATE tasks SET status=CASE WHEN status IN ('cancelled','cancelling') THEN 'cancelled' "
                "ELSE 'error' END, finished_at=datetime('now','localtime') WHERE id=?",
                (task_id,),
            )
            conn.commit()
            return

    root = task_output_root(t)
    agent = config[0].get("_agent_output") if config else False
    out_dir = checked_task_folder(root, task_id) if agent else root / f"task_{task_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    # C1-1 命名：同目录已有成片参与重名避让（大小写不敏感）
    taken: set[str] = {p.stem.lower() for p in out_dir.glob("*.mp4")}

    planned = 0
    for it in config:
        planned += it["count"] * len(it.get("ratios") or [])
    # 重试必须保留原批次的索引、种子和单条配乐，不可把失败条数改成新的选片数量。
    retry = {tuple(p) for p in config[0].get("_retry_positions", [])} if agent else set()
    if retry:
        planned = len(retry)
    processed = 0
    produced = 0
    skipped = 0
    failed = 0
    bgm_missing_logged: set[str] = set()

    # 先按条目解析遮挡和生成样式。显式的空配置表示关闭，不回退到任务默认值。
    subtitle_blocks, subtitle_styles = [], []
    block_notes = set()
    for item in config:
        cfg = _subtitle_cfg(item["subtitle"]) if "subtitle" in item else default_subtitle
        block, note = _subtitle_block(cfg)
        subtitle_blocks.append(block)
        subtitle_styles.append(_subtitle_gen_style(cfg))
        if note:
            block_notes.add(note)
    # 仅从开启生成字幕的条目取已冻结的镜头，跨条目去重并只识别一次。
    gen_entries = [e for e in plan.entries if subtitle_styles[e.summary["item_index"]]]
    transcripts: dict[str, dict] = {}
    with db.connect() as conn:
        # 计划数在开跑时钉死：之后 total/planned 不再随产出变化（A2）
        conn.execute(
            "UPDATE tasks SET planned = ?, total = ? WHERE id = ?",
            (planned, planned, task_id),
        )
        _log(conn, task_id, f"[开始] 计划产出 {planned} 条")
        for note in sorted(block_notes):
            _log(conn, task_id, f"[字幕] {note}")
        conn.commit()
        if gen_entries:
            gen_plan = selection.Plan(plan.items, gen_entries, plan.frameworks)
            transcripts, subtitle_logs = _prepare_transcripts(conn, task_id, gen_plan)
            for line in subtitle_logs:
                _log(conn, task_id, line)
            conn.commit()
    entries = iter(plan.entries)
    for item_i, item in enumerate(config):
        fid = item["framework_id"]
        item_music = item.get("music", music_cfg)
        subtitle_block = subtitle_blocks[item_i]
        subtitle_style = subtitle_styles[item_i]
        with db.connect() as conn:
            fw = plan.frameworks[fid]
            vary = item.get("vary") or {}
            intro_media = _packaging_media(conn, vary.get("intro"))
            outro_media = _packaging_media(conn, vary.get("outro"))
            intro = Path(intro_media["abs_path"]) if intro_media else None
            outro = Path(outro_media["abs_path"]) if outro_media else None
            # C2：水印 / 片尾 CTA（引用 assets；文件缺失时降级跳过并记日志）
            wm, wm_note = _resolve_watermark(conn, item.get("watermark"))
            cta, cta_note = _resolve_cta(conn, item.get("cta"))
        # 片头/片尾的音频与时长只探测一次（每个输出复用），无音轨时渲染补静音
        intro_has_audio = bool(intro and utils.has_audio(intro))
        outro_has_audio = bool(outro and utils.has_audio(outro))
        intro_dur = (_seg_trim(intro_media)[2] or utils.duration(intro)) if intro else 0.0
        outro_dur = (_seg_trim(outro_media)[2] or utils.duration(outro)) if outro else 0.0
        vary_label = _vary_label({**vary, "intro": bool(intro), "outro": bool(outro)})
        opts = _item_options(item)
        notes = [note for note in (wm_note, cta_note) if note]
        for key, label, path in (("intro", "片头", intro), ("outro", "片尾", outro)):
            if vary.get(key) and not path:
                notes.append(f"{label}素材 {vary[key]} 无法读取，本轮已跳过{label}")
        if notes:
            with db.connect() as conn:
                for note in notes:
                    _log(conn, task_id, f"[包装] 条目 {item_i + 1} · {note}")
                conn.commit()
        for ratio in item.get("ratios") or []:
            entry = next(entries)
            used = set()
            before = produced
            for k in range(item["count"]):
                seq = k + 1
                if retry and (item_i, ratio, seq) not in retry:
                    continue
                if agent:
                    checked_task_folder(root, task_id)
                round_no = entry.round_number(seq)
                location = f"条目 {item_i+1} · {ratio} · 第 {seq} 条 · 第 {round_no} 轮"
                with db.connect() as conn:
                    if _is_cancelled(conn, task_id):
                        _log(conn, task_id,
                             f"[取消] 已停止出片：生成 {produced} / 计划 {planned} 条"
                             f"（跳过 {skipped} · 失败 {failed} · 未处理 {planned-processed}），已产出的成片保留")
                        conn.execute(
                            "UPDATE tasks SET status='cancelled', total=?, planned=?, "
                            "skipped=?, failed=?, done=?, progress=?, "
                            "finished_at=datetime('now','localtime') WHERE id = ?",
                            (planned, planned, skipped, failed, processed,
                             round(processed / max(planned, 1), 3), task_id),
                        )
                        conn.commit()
                        return
                    segs = entry.picks[k] if entry.picks else []
                    missing = list(entry.summary["gaps"])
                    missing.extend(_changed_inputs(conn, segs))
                cross_used = any(c["cross_ratio"] for c in segs)
                base_stem = naming.render_stem(
                    opts["name_tpl"], framework=fw["name"], seq=seq,
                    ratio=ratio, item=item_i + 1,
                    words=naming.matched_words(item.get("name_rules", []), segs),
                )
                if missing:
                    skipped += 1
                    with db.connect() as conn:
                        _log(conn, task_id, f"[跳过] {base_stem}（{location}）：" + "、".join(missing))
                        conn.commit()
                else:
                    name = naming.unique_stem(base_stem, out_dir, taken)
                    out_path = out_dir / f"{name}.mp4"
                    # S5：本条成片的 BGM（四层级联 + 预裁；曲目文件缺失时降级为不混 BGM）
                    bgm, bgm_notes, render_temps, bgm_label = None, [], [], ""
                    try:
                        with db.connect() as conn:
                            bgm, bgm_notes, render_temps, bgm_label = _prepare_music(
                                conn, item_music, framework_id=fid, item_index=item_i,
                                seq=seq, out_dir=out_dir,
                            )
                    except Exception as e:
                        bgm, render_temps, bgm_label = None, [], ""
                        bgm_notes = [f"BGM 准备失败，已跳过（{e}）"]
                    for note in bgm_notes:
                        if note in bgm_missing_logged:
                            continue
                        bgm_missing_logged.add(note)
                        with db.connect() as conn:
                            _log(conn, task_id, f"[BGM] {note}")
                            conn.commit()
                    subtitle_srt = None
                    try:
                        # v4.77：目标画布按目标比例定——跨比例回退时不能沿用首段分辨率，
                        # 否则 9:16 素材出的 1:1 成片会变成 9:16 尺寸。
                        # 放在 try 内：空槽位框架等异常保持「每条失败继续下一条」的旧行为。
                        w, h = _target_canvas(segs, fw, ratio, cross_used)
                        edit = dict(framework_id=fid, ratio=ratio, seq=seq, item_index=item_i,
                                    intro_media=intro_media, outro_media=outro_media,
                                    round=round_no, intro_id=vary.get("intro") if intro else None,
                                    outro_id=vary.get("outro") if outro else None,
                                    cta_id=cta["asset_id"] if cta else None)
                        # S7：变速档位是随机的，speed 必须同时给字幕时间轴和渲染层
                        vf_chain, af_chain, speed = _build_vary(
                            vary, task_id * 100000 + item_i * 1000 + k, int(w or 0), int(h or 0),
                            edit=edit,
                        )
                        target = (w, h, float(segs[0].get("fps") or 30.0))
                        fill_used = _fill_applies(
                            segs, intro, outro, int(w or 0), int(h or 0), opts["fill"], cta=cta
                        )
                        audio_any = (
                            any(bool(x.get("has_audio")) for x in segs)
                            or intro_has_audio or outro_has_audio
                        )
                        audio_norm_used = bool(opts["audio_norm"] and audio_any)
                        # S7：本条成片的字幕时间轴（trim 偏移 → 拼接累计 → 1/speed → CTA 无字幕）
                        subtitle_style_used = None
                        cues = []
                        cue_count = 0
                        if transcripts and subtitle_style:
                            try:
                                segments = _output_subtitle_segments(
                                    segs, intro_dur, outro_dur, cta
                                )
                                cues = asr.build_output_cues(segments, transcripts, speed)
                                if cues:
                                    # 中文不自动折行：先按画布宽度硬换行，再落 SRT
                                    cues = _wrap_cues(cues, int(w or 0), int(h or 0),
                                                      subtitle_style)
                                    with tempfile.NamedTemporaryFile(
                                        dir=out_dir, prefix=".wamx-", suffix=".srt", delete=False,
                                    ) as f:
                                        srt_path = Path(f.name)
                                        render_temps.append(srt_path)
                                    subtitle_srt = asr.write_srt(cues, srt_path)
                                    subtitle_style_used = subtitle_style
                                    cue_count = len(cues)
                            except Exception as e:  # 时间轴/SRT 失败：降级为不烧字幕，不拖垮出片
                                subtitle_srt, subtitle_style_used, cue_count = None, None, 0
                                with db.connect() as conn:
                                    _log(conn, task_id, f"[字幕] {name}: 字幕生成失败，已跳过：{e}")
                                    conn.commit()
                        expected_dur = (
                            sum(float(s.get("eff_duration") or 0) for s in segs)
                            + float(intro_dur or 0) + float(outro_dur or 0)
                            + (float(cta["seconds"]) if cta else 0.0)
                        ) / (speed if speed > 0 else 1.0)
                        render_mode = _render_verified(
                            segs, out_path, vf_chain=vf_chain, af_chain=af_chain,
                            verify=dict(expected_dur=expected_dur, width=int(w or 0), height=int(h or 0),
                                        fps=float(target[2]), expect_audio=bool(audio_any or bgm)),
                            intro=intro, outro=outro,
                            intro_has_audio=intro_has_audio, outro_has_audio=outro_has_audio,
                            intro_dur=intro_dur, outro_dur=outro_dur,
                            target=target, fill=opts["fill"], audio_norm=audio_norm_used,
                            watermark=wm, cta=cta, bgm=bgm,
                            subtitle_srt=subtitle_srt, subtitle_style=subtitle_style_used,
                            subtitle_block=subtitle_block, speed=speed, edit=edit,
                        )
                        dur = utils.duration(out_path)
                        opt_label = _option_label(
                            opts, fill_applied=fill_used, audio_applied=audio_norm_used,
                            watermark=wm, cta=cta, bgm=bgm_label, cross_ratio=cross_used,
                        )
                        with db.connect() as conn:
                            cur = conn.execute(
                                "INSERT INTO results (task_id, index_num, name, abs_path, duration, "
                                "width, height, ratio, framework_id, segments, status) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'done')",
                                (
                                    task_id, produced, name, str(out_path), round(dur, 3),
                                    int(w or 0), int(h or 0),
                                    ratio, fid,
                                    json.dumps(
                                        [
                                            dict(info, item_index=item_i, ratio=ratio, seq=seq,
                                                 round=round_no, slot=s["slot"],
                                                 name=s["media_name"], duration=s["eff_duration"],
                                                 segment_key=selection.segment_key(s))
                                            for info, s in zip(selection.segments_info(segs), segs)
                                        ],
                                        ensure_ascii=False,
                                    ),
                                ),
                            )
                            rid = cur.lastrowid
                            # C1-4 封面帧：出片后抽一帧入库（越界回退首帧并记日志）
                            cover, cover_note = "", ""
                            if rid:
                                try:
                                    cover, cover_note = _make_cover(
                                        out_path, rid, opts["cover_mode"], opts["cover_sec"], dur
                                    )
                                except Exception as e:
                                    cover_note = f"封面提取失败：{e}"
                                if cover:
                                    conn.execute(
                                        "UPDATE results SET cover = ? WHERE id = ?", (cover, rid)
                                    )
                            trim_used = any(x.get("trim_in") is not None for x in segs)
                            sub_label = f"字幕（{cue_count} 句）" if cue_count else ""
                            path_label = "流拷贝" if render_mode == "copy" else ""
                            bits = " · ".join(x for x in (vary_label, opt_label,
                                                          path_label,
                                                          "裁剪" if trim_used else "",
                                                          sub_label) if x)
                            _log(conn, task_id, f"[完成] {name} ({dur:.2f}s)" + (f" · {bits}" if bits else ""))
                            if cover_note:
                                _log(conn, task_id, f"[封面] {name}: {cover_note}")
                            if opts["audio_norm"] and not audio_any:
                                _log(conn, task_id, f"[音量] {name}: 本条无音轨，已跳过音量归一")
                            conn.commit()
                            # 成片已独立提交。剪辑记录写入失败不回滚成片，也不计入出片失败。
                            try:
                                edit_record.save(conn, rid, edit, segs, cues if cue_count else [])
                                conn.commit()
                            except Exception as exc:
                                try:
                                    conn.rollback()
                                    _log(conn, task_id, f"[剪映] {name} 剪辑记录缺失（{type(exc).__name__}），"
                                         "已保留成片，发送时仅尝试恢复主轨")
                                    conn.commit()
                                except sqlite3.Error:
                                    conn.rollback()
                        used.add(tuple(map(selection.segment_key, segs)))
                        produced += 1
                    except Exception as e:
                        failed += 1
                        with db.connect() as conn:
                            _log(conn, task_id, f"[失败] {name}（{location}）: {e}")
                            conn.commit()
                    finally:
                        # 输出目录可复用，只清理本条创建的配乐、字幕中间文件。
                        for tmp in render_temps:
                            try:
                                tmp.unlink(missing_ok=True)
                            except OSError:
                                pass
                processed += 1
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE tasks SET done = ?, progress = ?, skipped = ?, failed = ? WHERE id = ?",
                        (processed, round(processed / max(planned, 1), 3),
                         skipped, failed, task_id),
                    )
                    conn.commit()

            with db.connect() as conn:
                _log(conn, task_id, f"[搭配] 条目 {item_i+1} · {ratio} · 实际生成 {produced-before} 条"
                     f" · {len(used)} 套不同组合")
                conn.commit()

    with db.connect() as conn:
        # 和取消入口互斥，读取终态后不能被新的取消请求插入。
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
        cur_status = row["status"] if row else ""
        _log(conn, task_id, f"[结束] 产出 {produced} 条，处理 {processed}/{planned}"
             f"（跳过 {skipped} · 失败 {failed}）")
        if cur_status in ("cancelled", "cancelling"):
            # A2：取消态不被收尾的 done 覆盖
            _log(conn, task_id,
                 f"[取消] 任务已取消：生成 {produced} / 计划 {planned} 条，已产出的成片保留")
            final_status = "cancelled"
        elif planned > 0 and produced == planned and skipped == 0 and failed == 0:
            final_status = "done"
        elif produced > 0:
            final_status = "partial"
            _log(conn, task_id,
                 f"[部分完成] 已生成 {produced}/{planned} 条（跳过 {skipped} · 失败 {failed}），"
                 f"缺失原因见上方 [跳过]/[失败] 日志")
        else:
            final_status = "error"
            if skipped and not failed:
                detail = (f"无可用候选或全部跳过：生成 0/{planned} 条（跳过 {skipped}），"
                          f"查看上方 [跳过] 日志里的槽位/候选原因")
            elif failed and not skipped:
                detail = (f"出片失败：{failed} 条渲染未通过自检/编码失败，0 条产出，"
                          f"查看上方 [失败] 日志")
            else:
                detail = f"无成片：跳过 {skipped} · 失败 {failed}，查看上方日志"
            _log(conn, task_id, f"[失败] {detail}")
        conn.execute(
            "UPDATE tasks SET status=?, total=?, planned=?, skipped=?, failed=?, done=?, progress=?, "
            "finished_at=datetime('now','localtime') WHERE id = ?",
            (final_status, planned, planned, skipped, failed, processed,
             round(processed / max(planned, 1), 3), task_id),
        )
        conn.commit()
