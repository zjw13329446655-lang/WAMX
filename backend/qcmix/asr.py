"""ASR 字幕：whisper-medium 本地转写 → 成片时间轴映射 → SRT。

## 调用顺序（后续接入 tasks.py 渲染时照此顺序）

1. **任务准备阶段**：收集本任务所有候选引用的唯一素材，逐个调用
   :func:`transcribe_cached`；结果缓存到 ``library/.asr/<key>.json``，
   素材未变（绝对路径 + mtime + 大小都相同）直接命中缓存，不重复识别。
2. **每条成片**：按该成片的片段顺序构造 ``segments``（每项含
   ``media_path / trim_in / trim_out / duration / still``），调用
   :func:`build_output_cues` 把「源素材时间轴」映射成「成片时间轴」。
3. 调用 :func:`write_srt` 生成该成片的 SRT 文件。
4. **渲染阶段**：字幕在「填充/裁切之后、水印之前」用
   ``subtitles=...:force_style=...`` 烧录进画面（样式与转义参考
   ``subtitles.burn``），启用字幕即强制重编码、不能走流拷贝快路径；
   烧录失败降级为「不烧字幕 + 记日志」，不影响成片产出。

## 时间轴公式（与 ``tasks._build_vary`` 的 speed 语义一致）

- 段 i 在成片中的**变速前**起点 = Σ(前面各段裁剪后的有效时长)；
- 段内字幕源时间 ``[s, e]`` 先按该段 ``[trim_in, trim_out]`` 裁剪
  （重叠 < 0.3s 的整条丢弃，其余裁到边界），再映射成片时间：
  ``t_out = (累计起点 + t - trim_in) / speed``；
- ``speed`` 语义与 ``_build_vary`` 相同：``speed > 1`` 表示播放变快
  （``setpts=PTS/speed`` + ``atempo=speed``），成片时间 = 原时间 / speed；
  ``speed < 1`` 为慢放（SPEED_LEVELS 里的 0.96/0.98 档），成片时间变长，同一公式适用；
- 片尾 CTA / 静帧段（``still=True``，无音轨）没有字幕，但**照常累计时长**，
  保证它后面的字幕（理论上不会有，兼容中间静帧）不偏移；
- 片头/片尾（后端兼容字段，UI 已移除）不参与本模块：调用方若把片头/片尾
  也当作普通段传进来，会按普通段处理（能累计时长、也能出字幕）。当前
  ``tasks._render`` 把片头/片尾作为独立输入，不放进 ``segs``，所以正常
  接入时它们天然不在 ``segments`` 里。

## 降级约定（异常处理）

- :func:`transcribe_media` 遇到任何识别/模型/文件问题，统一抛
  :class:`ASRError`（``ValueError`` 的子类），消息为中文，带原因；
  上层 ``try/except ValueError`` 后按「本任务不出字幕并写日志」降级即可，
  **不会**返回半成品空结构掩盖错误。
- :func:`transcribe_cached` 透传同样的异常；缓存文件损坏（非法 JSON /
  结构不对）按未命中处理，重新识别后原子覆盖。
- :func:`build_output_cues` 是纯函数，只对非法 ``speed`` 抛 ``ValueError``；
  素材没有转写结果时按「该段无字幕但照常占时长」处理。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from pathlib import Path

from . import db
from .transcribe import DEFAULT_PROMPT
from .utils import DATA_ROOT, PROJECT_ROOT

# 项目约定：模型随安装包分发、运行时不联网。目录模型优先 medium（产品选定），
# 其次 small（开发兜底）；最后才回退 faster-whisper 内置下载名（仅兜底，离线环境会失败）。
MODEL_ENV = "QCMIX_ASR_MODEL"
_MODEL_CANDIDATES: tuple[tuple[str, int], ...] = (
    # (models/ 下的目录名, model.bin 完整时的最小字节数)
    # medium fp16 实测 1527906378 字节（≈1457MiB）；给约 70MB 余量判断“下完没”
    ("whisper-medium", 1_457_000_000),
    # small fp16 实测 483546902 字节（≈461MiB）
    ("whisper-small", 450_000_000),
)
_MODEL_FILES = ("config.json", "vocabulary.txt", "tokenizer.json")

# 字幕裁剪阈值（规划文档 §3.3）：与裁剪区间重叠 < 0.3s 的整条字幕丢弃
MIN_CUE_OVERLAP = 0.3
# 浮点容差：0.3s 边界（如 2.3 - 2.0 = 0.2999999999999998）不能误判为“不足 0.3”
_FLOAT_EPS = 1e-6
# 时间/文本保留 3 位小数（毫秒级，足够 SRT）
_ROUND = 3

# 模型对象缓存：同一进程里多条素材共用一个模型，避免每条都重新加载（medium 约 1.5s/次）。
# 键 = (模型路径, device, compute_type)，路径不同（medium/small）各缓存一份。
_MODEL_CACHE: dict[tuple[str, str, str], object] = {}
_MODEL_LOCK = threading.Lock()


class ASRError(ValueError):
    """ASR 失败（中文消息）；上层捕获 ValueError 即可做「不出字幕」降级。"""


# ---------------------------------------------------------------- 模型定位


def _model_ready(path: Path, min_bytes: int) -> bool:
    """目录模型是否完整：model.bin 达到最小体积 + faster-whisper 需要的元文件齐全。"""
    if not path.is_dir():
        return False
    model_bin = path / "model.bin"
    try:
        if model_bin.stat().st_size < min_bytes:
            return False
    except OSError:
        return False
    return all((path / name).is_file() for name in _MODEL_FILES)


def _env_model_path() -> str:
    return (os.environ.get(MODEL_ENV) or "").strip()


def _local_model():
    # 完整安装包优先使用自带模型。Mac 精简更新包沿用迁移到数据目录的副本。
    for name, min_bytes in _MODEL_CANDIDATES:
        for root in dict.fromkeys((PROJECT_ROOT, DATA_ROOT)):
            candidate = root / "models" / name
            if _model_ready(candidate, min_bytes):
                return candidate
    return None


def resolve_model_path() -> str:
    """ASR 模型路径：环境变量 > models/whisper-medium > models/whisper-small > "small"。

    - ``QCMIX_ASR_MODEL`` 优先（可以是目录路径，也可以是 faster-whisper 认识的模型名；
      指向 int8 转换后的模型也可以，这时不做体积校验，交给 faster-whisper 报错）；
    - 项目目录模型要求 ``model.bin`` 完整（防止把下载了一半的模型当可用）；
    - 最后回退字符串 ``"small"``：faster-whisper 会尝试联网下载，仅作兜底，
      项目约定离线运行，正常打包环境不会走到这里。
    """
    env = _env_model_path()
    if env:
        return env
    path = _local_model()
    return str(path) if path else "small"


def _model_source() -> str:
    if _env_model_path():
        return "env"
    path = _local_model()
    return f"models/{path.name}" if path else "builtin"


def model_info() -> dict:
    """当前生效模型的路径/是否存在/体积，给任务日志与验收脚本用。

    ``complete``：目录模型 True=体积与元文件校验通过、False=不完整（如下载中）；
    环境变量指定或内置名无法离线校验时返回 None（不臆断）。
    """
    path_str = resolve_model_path()
    path = Path(path_str)
    source = _model_source()
    exists = path.exists()
    is_dir = path.is_dir()
    total = 0
    model_bin_size = 0
    if is_dir:
        for item in path.iterdir():
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
        try:
            model_bin_size = (path / "model.bin").stat().st_size
        except OSError:
            model_bin_size = 0
    elif path.is_file():
        total = path.stat().st_size
        model_bin_size = total
    expected = dict(_MODEL_CANDIDATES)
    if source == "builtin":
        complete: bool | None = None
    elif is_dir:
        # 认识的目录（medium/small）做体积校验；环境变量指定的自定义目录只要求有 model.bin
        complete = (
            _model_ready(path, expected[path.name])
            if path.name in expected
            else (path / "model.bin").is_file()
        )
    else:
        complete = exists
    return {
        "path": path_str,
        "source": source,
        "exists": exists,
        "is_dir": is_dir,
        "size": total,
        "size_mb": round(total / 1024 / 1024, 1),
        "model_bin_size": model_bin_size,
        "complete": complete,
    }


# ---------------------------------------------------------------- 转写


def _load_model(model_path: str):
    """加载并缓存 faster-whisper 模型（CPU + int8）。"""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:  # 打包漏依赖时也走降级，不抛 ImportError 穿透
        raise ASRError("未安装 faster-whisper，无法识别字幕") from exc
    key = (str(Path(model_path)), "cpu", "int8")
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            model = WhisperModel(str(model_path), device="cpu", compute_type="int8")
        except Exception as exc:
            raise ASRError(
                f"加载 ASR 模型失败（{model_path}）：{exc}"
            ) from exc
        _MODEL_CACHE[key] = model
        return model


def transcribe_media(media_path: Path, *, language: str = "zh") -> dict:
    """识别单个素材的音轨，返回 ``{language, duration, segments, text}``。

    参数：medium + CPU int8 + beam_size=5 + vad_filter=True + 中文口播 initial_prompt。
    异常：文件不存在 / 模型不可用 / 识别失败一律抛 :class:`ASRError`（ValueError 子类，
    中文消息），上层据此降级为「本任务不出字幕并写日志」。
    """
    path = Path(media_path)
    if not path.is_file():
        raise ASRError(f"素材文件不存在：{path}")
    model_path = resolve_model_path()
    model = _load_model(model_path)
    try:
        segment_iter, info = model.transcribe(
            str(path),
            language=language,
            beam_size=5,
            vad_filter=True,
            initial_prompt=DEFAULT_PROMPT,
        )
        items: list[dict] = []
        for seg in segment_iter:
            text = (seg.text or "").strip()
            if not text:
                continue
            items.append(
                {
                    "start": round(float(seg.start), _ROUND),
                    "end": round(float(seg.end), _ROUND),
                    "text": text,
                }
            )
    except ASRError:
        raise
    except Exception as exc:
        raise ASRError(f"语音识别失败（{path.name}）：{exc}") from exc
    return {
        "language": getattr(info, "language", language) or language,
        "duration": round(float(getattr(info, "duration", 0.0) or 0.0), _ROUND),
        "segments": items,
        "text": "".join(item["text"] for item in items),
    }


# ---------------------------------------------------------------- 缓存


def _cache_dir() -> Path:
    """转写缓存目录：``db.LIBRARY_ROOT/.asr``（用 db 的常量，测试可重定向库目录）。"""
    return db.LIBRARY_ROOT / ".asr"


def _cache_key(media_path: Path) -> str:
    """缓存键：``sha1(abs_path)[:16]-mtime_ns-size``；素材改动（mtime/大小）即失效。"""
    path = Path(media_path).expanduser().resolve()
    stat = path.stat()
    digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]
    return f"{digest}-{stat.st_mtime_ns}-{stat.st_size}"


def _read_cache(path: Path) -> dict | None:
    """读缓存；文件不存在、非法 JSON、结构不对都按未命中返回 None。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("segments"), list) or not isinstance(data.get("text"), str):
        return None
    return data


def _write_cache(path: Path, data: dict) -> None:
    """原子写缓存：先写同目录临时文件，再 os.replace 覆盖，避免半截 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        # os.replace 成功后临时文件已不存在；失败路径清理残留
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def transcribe_cached(media_path: Path) -> dict:
    """带磁盘缓存的转写：同一素材（路径 + mtime + 大小不变）只识别一次。

    缓存位置 ``db.LIBRARY_ROOT/.asr/<key>.json``；JSON 合法直接读，否则重新识别并
    原子覆盖。异常与 :func:`transcribe_media` 一致（抛 ASRError）。
    """
    path = Path(media_path)
    if not path.is_file():
        raise ASRError(f"素材文件不存在：{path}")
    try:
        cache_key = _cache_key(path)
    except OSError as exc:  # 文件刚好被删除/无权限：也按 ASR 失败降级，不抛裸 OSError
        raise ASRError(f"读取素材信息失败（{path.name}）：{exc}") from exc
    cache_path = _cache_dir() / f"{cache_key}.json"
    cached = _read_cache(cache_path)
    if cached is not None:
        return cached
    data = transcribe_media(path)
    _write_cache(cache_path, data)
    return data


# ---------------------------------------------------------------- 时间轴映射


def _as_float(value) -> float | None:
    """宽松转 float：None/空串/非法值返回 None（配置里常见字符串数字）。"""
    try:
        if value is None or isinstance(value, bool):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _seg_span(seg: dict) -> tuple[float, float | None, float]:
    """返回该段 ``(入点, 出点, 有效时长)``，裁剪规则对齐 ``tasks._seg_trim``。

    - 未裁剪 / 裁剪非法（入点 >= 出点）→ 整段 ``[0, duration]``；
    - 裁剪有效时按 ``[trim_in, trim_out]``，``trim_out`` 超出素材时长按素材时长截断
      （实际渲染也是这个长度，否则累计起点会和成片对不上）；
    - ``duration`` 缺失（None/0）且未裁剪时有效时长按 0 计（无法得知，尽最大努力）。
    """
    dur = _as_float(seg.get("duration"))
    dur = max(0.0, dur) if dur is not None else None
    ti = _as_float(seg.get("trim_in"))
    to = _as_float(seg.get("trim_out"))
    if ti is None or to is None or to <= ti:
        if not dur:
            return 0.0, None, 0.0
        return 0.0, dur, dur
    if dur is not None and dur > 0:
        to = min(to, dur)
    if to <= ti:
        return ti, to, 0.0
    return ti, to, to - ti


def _norm_key(path_like) -> str:
    """素材路径归一（绝对化 + 平台大小写规则），用于 transcripts 查表。"""
    try:
        return os.path.normcase(str(Path(str(path_like)).expanduser().resolve()))
    except (OSError, ValueError):
        return os.path.normcase(str(path_like))


def _transcript_index(transcripts: dict[str, dict] | None) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for key, value in (transcripts or {}).items():
        if isinstance(value, dict) and _norm_key(key) not in index:
            index[_norm_key(key)] = value
    return index


def build_output_cues(
    segments: list[dict],
    transcripts: dict[str, dict],
    speed: float = 1.0,
) -> list[dict]:
    """把源素材的字幕时间轴映射到成片时间轴，返回 ``[{start, end, text}]``。

    ``segments``（按成片顺序）：每项 ``{media_path, trim_in, trim_out, duration, still}``；
    ``still=True`` 表示片尾 CTA / 静帧段（无字幕，但照常累计时长）；
    ``transcripts``：``{media_path: transcribe 结果}``，键可用字符串或 Path，内部按
    绝对路径归一后匹配；缺失的素材按「无字幕、照常占时长」处理。

    规则：先按 ``[trim_in, trim_out]`` 裁剪（重叠 < 0.3s 丢弃，其余裁边），再
    ``t_out = (累计起点 + t - trim_in) / speed``；输出按时间排序、去掉空文本。
    """
    speed_value = _as_float(speed)
    if speed_value is None or not math.isfinite(speed_value) or speed_value <= 0:
        raise ValueError("speed（变速倍率）必须是大于 0 的有限数")
    index = _transcript_index(transcripts)
    cues: list[dict] = []
    cursor = 0.0  # 变速前的累计起点（成片时间轴 = cursor / speed）
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        ti, to, span = _seg_span(seg)
        # 静帧/CTA 段：没有音轨也没有字幕，只累计时长
        if not seg.get("still") and to is not None:
            transcript = index.get(_norm_key(seg.get("media_path")))
            if transcript is not None:
                for item in transcript.get("segments") or []:
                    if not isinstance(item, dict):
                        continue
                    start_src = _as_float(item.get("start"))
                    end_src = _as_float(item.get("end"))
                    text = str(item.get("text") or "").strip()
                    if not text or start_src is None or end_src is None or end_src <= start_src:
                        continue
                    # 1) 按片段裁剪区间裁边；2) 剩余重叠不足 0.3s 整条丢弃
                    overlap_start = max(start_src, ti)
                    overlap_end = min(end_src, to)
                    if overlap_end - overlap_start + _FLOAT_EPS < MIN_CUE_OVERLAP:
                        continue
                    # 3) 映射到成片时间轴（speed 压缩）
                    start_out = round((cursor + (overlap_start - ti)) / speed_value, _ROUND)
                    end_out = round((cursor + (overlap_end - ti)) / speed_value, _ROUND)
                    if end_out <= start_out:
                        continue
                    cues.append({"start": start_out, "end": end_out, "text": text})
        cursor += span
    cues.sort(key=lambda cue: (cue["start"], cue["end"], cue["text"]))
    return cues


# ---------------------------------------------------------------- SRT


def _fmt_ts(t: float) -> str:
    """秒 → ``HH:MM:SS,mmm``（格式与 ``subtitles._fmt_ts`` 一致）。

    另外处理毫秒进位：四舍五入后 999.6ms 进位到下一秒，不会输出 ``...,1000``
    这种非法时间（subtitles._fmt_ts 在 1.9999 这类值上会出现 1000，这里更稳）。
    """
    total_ms = int(round(float(t) * 1000))
    if total_ms < 0:
        total_ms = 0
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def write_srt(cues: list[dict], out_path: Path) -> Path:
    """把 ``build_output_cues`` 的结果写成 SRT（UTF-8，序号 1 起连续编号）。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[float, float, str]] = []
    for cue in cues or []:
        if not isinstance(cue, dict):
            continue
        start = _as_float(cue.get("start"))
        end = _as_float(cue.get("end"))
        text = str(cue.get("text") or "").strip()
        if not text or start is None or end is None or end <= start:
            continue
        rows.append((start, end, text))
    lines: list[str] = []
    for index, (start, end, text) in enumerate(rows, 1):
        lines.append(str(index))
        lines.append(f"{_fmt_ts(start)} --> {_fmt_ts(end)}")
        lines.append(text)
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
