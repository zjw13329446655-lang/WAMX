"""ASR 模块验收（S7 后端库部分）：转写 + 字幕时间轴映射 + SRT + 磁盘缓存。

覆盖：
0. 模型定位：``resolve_model_path`` 的项目目录/环境变量优先级、``model_info`` 的路径与体积、
   目录模型完整性判定（model.bin 不足/缺元文件/齐全，用稀疏文件构造，不依赖真实模型）；
1. 纯单测（不依赖模型）：``build_output_cues`` 的 trim 偏移/出点截断/0.3s 丢弃/变速压缩/
   CTA 静帧占时长/跨段累计/排序/空文本/非法入参等至少 12 个断言场景；
2. SRT 输出：序号连续、时间行（含毫秒进位到下一分钟/小时）、文本、空文本剔除；
3. 缓存：同一文件两次 ``transcribe_cached`` 第二次命中（识别计数 + 缓存文件 mtime 不变）、
   修改 mtime 后失效、非法 JSON 按未命中并原子重建；
4. 真机基准（模型可用时）：``samples/sample_source.mp4`` 用 medium 与 small 转写，打印
   模型加载耗时 / 转写耗时 / RTF / 识别文本，并与 ``samples/make_sample.sh`` 里的已知文案
   对比给出错字说明（medium 不可用时只跑 small 并说明）。

用法：``.venv/bin/python work/audit/verify_asr.py``（失败非 0 退出码）
临时库：``work/.cache/asr-test/<时间戳>-<pid>/library``，通过 ``QCMIX_LIBRARY_DIR``
在 import 前重定向，测试期间不写真实 ``library/``。
"""

from __future__ import annotations

import difflib
import gc
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN_DIR = ROOT / "work" / ".cache" / "asr-test" / (
    time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
)
# 必须在 import qcmix.db / qcmix.asr 之前重定向资源库根目录
os.environ["QCMIX_LIBRARY_DIR"] = str(RUN_DIR / "library")
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import asr  # noqa: E402
from qcmix import db  # noqa: E402
from qcmix import utils  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []

# samples/make_sample.sh 里用 macOS `say` 合成的三段口播（标准文案，用于错字对比）
EXPECTED_TEXT = (
    "今天给大家推荐一款特别好用的收纳盒，颜值高，容量大。"
    "它采用加厚材质，非常结实耐用，能装下家里各种杂物。"
    "现在下单还有限时优惠，喜欢的朋友赶紧点击下方链接。"
)


def check(ok: bool, label: str, detail: str = "") -> bool:
    """记录一条断言并打印 CHECK 行。"""
    RESULTS.append((bool(ok), label, detail))
    suffix = f"  [{detail}]" if detail else ""
    print(f"CHECK {len(RESULTS):03d} {'PASS' if ok else 'FAIL'}  {label}{suffix}")
    return bool(ok)


def info(message: str) -> None:
    """基准数据/环境信息；不参与通过计数。"""
    print(f"INFO  {message}")


def transcript(*items: tuple[float, float, str]) -> dict:
    """按 (start, end, text) 构造一份 transcribe 结果。"""
    segments = [
        {"start": float(start), "end": float(end), "text": text} for start, end, text in items
    ]
    duration = segments[-1]["end"] if segments else 0.0
    return {
        "language": "zh",
        "duration": duration,
        "segments": segments,
        "text": "".join(seg["text"] for seg in segments),
    }


def seg(media_path, duration=None, trim_in=None, trim_out=None, still=False) -> dict:
    """构造 build_output_cues 需要的片段项。"""
    item = {"media_path": str(media_path), "duration": duration, "still": still}
    if trim_in is not None:
        item["trim_in"] = trim_in
    if trim_out is not None:
        item["trim_out"] = trim_out
    return item


def times(cues: list[dict]) -> list[tuple[float, float]]:
    return [(cue["start"], cue["end"]) for cue in cues]


# ---------------------------------------------------------------- 0. 模型定位


def test_model_resolution() -> None:
    print("\n== 0. 模型定位与完整性判定（不依赖模型推理）")
    expected = dict(asr._MODEL_CANDIDATES)
    current = asr.resolve_model_path()
    medium_ready = asr._model_ready(ROOT / "models" / "whisper-medium", expected["whisper-medium"])
    preferred = "whisper-medium" if medium_ready else "whisper-small"
    check(
        current == str(ROOT / "models" / preferred),
        f"默认解析到项目 models/{preferred}",
        current,
    )
    meta = asr.model_info()
    check(
        meta["source"] == f"models/{preferred}" and meta["exists"] and meta["complete"] is True,
        f"model_info 报告 {preferred} 存在且完整",
        f"source={meta['source']} size={meta['size_mb']}MB",
    )
    expected_bin = (ROOT / "models" / preferred / "model.bin").stat().st_size
    check(
        meta["model_bin_size"] == expected_bin and meta["size"] >= meta["model_bin_size"],
        "model_info 体积字段与实际一致",
        f"model.bin={meta['model_bin_size']}B total={meta['size']}B",
    )

    # 环境变量优先：指向空目录时也应原样返回（是否存在交给调用方/日志判断）
    previous = os.environ.get(asr.MODEL_ENV)
    env_dir = RUN_DIR / "env-model-dir"
    env_dir.mkdir(parents=True, exist_ok=True)
    os.environ[asr.MODEL_ENV] = str(env_dir)
    try:
        check(asr.resolve_model_path() == str(env_dir), "QCMIX_ASR_MODEL 优先于项目模型", str(env_dir))
        env_meta = asr.model_info()
        check(
            env_meta["source"] == "env" and env_meta["exists"] is True
            and env_meta["complete"] is False,
            "model_info 识别环境变量模型（空目录不完整）",
            f"complete={env_meta['complete']}",
        )
    finally:
        if previous is None:
            os.environ.pop(asr.MODEL_ENV, None)
        else:
            os.environ[asr.MODEL_ENV] = previous
    check(asr.resolve_model_path() == current, "移除环境变量后恢复项目模型")

    # 完整性判定：model.bin 不足 → 不完整；元文件缺 → 不完整；齐全 → 完整
    probe = RUN_DIR / "model-check" / "whisper-small"
    probe.mkdir(parents=True, exist_ok=True)
    (probe / "model.bin").write_bytes(b"truncated")
    for name in asr._MODEL_FILES:
        (probe / name).write_text("{}", encoding="utf-8")
    min_bytes = dict(asr._MODEL_CANDIDATES)["whisper-small"]
    check(asr._model_ready(probe, min_bytes) is False, "model.bin 体积不足判定为不完整")
    with open(probe / "model.bin", "r+b") as handle:
        handle.truncate(min_bytes + 1)  # 稀疏文件，瞬间到指定大小，避免造大文件
    (probe / "tokenizer.json").unlink()
    check(asr._model_ready(probe, min_bytes) is False, "缺 tokenizer.json 判定为不完整")
    (probe / "tokenizer.json").write_text("{}", encoding="utf-8")
    check(asr._model_ready(probe, min_bytes) is True, "model.bin 达标且元文件齐全判定为完整")


# ---------------------------------------------------------------- 1. 纯单测


def test_build_output_cues() -> None:
    print("\n== 1. build_output_cues 纯单测（不依赖模型）")
    tr_a = transcript((1.0, 2.5, "第一句"), (8.5, 9.8, "第二句"))
    tr_b = transcript((0.5, 1.5, "第三句"))

    # S1：无裁剪两段，跨段累计
    cues = asr.build_output_cues(
        [seg("/fake/a.mp4", 10.0), seg("/fake/b.mp4", 10.0)],
        {"/fake/a.mp4": tr_a, "/fake/b.mp4": tr_b},
    )
    check(len(cues) == 3, "S1 无裁剪两段共 3 条字幕", str(times(cues)))
    check(times(cues)[0] == (1.0, 2.5) and cues[0]["text"] == "第一句", "S1 段内偏移保持不变")
    check(times(cues)[2] == (10.5, 11.5), "S1 跨段累计：第二段字幕整体后移 10s")

    # S2：trim_in 偏移 / trim_out 截断 / 0.3s 边界 / 裁光丢弃
    tr_c = transcript(
        (0.5, 2.5, "前半截断"),
        (2.0, 2.3, "恰好边界"),
        (3.0, 5.0, "中间"),
        (5.5, 9.0, "尾部截断"),
        (9.0, 9.9, "全在裁剪外"),
    )
    cues = asr.build_output_cues(
        [seg("/fake/c.mp4", 10.0, trim_in=2.0, trim_out=6.0)], {"/fake/c.mp4": tr_c}
    )
    check(len(cues) == 4, "S2 裁剪后共 4 条（裁剪外的丢弃）", str(times(cues)))
    check((0.0, 0.3) in times(cues), "S2 重叠恰好 0.3s 保留并裁边", str(times(cues)[0]))
    check((0.0, 0.5) in times(cues), "S2 trim_in 左侧裁到 0 起点")
    check((1.0, 3.0) in times(cues), "S2 trim_in 偏移：源 3s → 成片 1s")
    check((3.5, 4.0) in times(cues), "S2 trim_out 截断：源 5.5–9s → 3.5–4s")
    check("全在裁剪外" not in [cue["text"] for cue in cues], "S2 裁剪外的字幕整条丢弃")

    # S3：重叠不足 0.3s 丢弃
    cues = asr.build_output_cues(
        [seg("/fake/d.mp4", 10.0, trim_in=2.0, trim_out=6.0)],
        {"/fake/d.mp4": transcript((0.0, 2.2, "太短"), (2.0, 2.5, "够长"))},
    )
    check(len(cues) == 1 and cues[0]["text"] == "够长", "S3 重叠 0.2s 丢弃、0.5s 保留", str(times(cues)))

    # S4：speed=1.04 压缩成片时间
    cues = asr.build_output_cues(
        [seg("/fake/e.mp4", 10.0)], {"/fake/e.mp4": transcript((2.0, 4.0, "压缩"))}, speed=1.04
    )
    check(times(cues) == [(1.923, 3.846)], "S4 speed=1.04：源 2–4s → 成片 1.923–3.846s", str(times(cues)))
    # S4b：speed<1 慢放（SPEED_LEVELS 的 0.96/0.98 档）成片时间变长
    cues = asr.build_output_cues(
        [seg("/fake/e.mp4", 10.0)], {"/fake/e.mp4": transcript((2.0, 4.0, "慢放"))}, speed=0.98
    )
    check(times(cues) == [(2.041, 4.082)], "S4b speed=0.98 慢放：源 2–4s → 成片 2.041–4.082s", str(times(cues)))

    # S5：中间静帧 CTA 段占时长但无字幕
    tr_f1 = transcript((0.0, 1.0, "开头"))
    tr_f2 = transcript((0.5, 1.5, "尾段"))
    segments = [
        seg("/fake/f1.mp4", 4.0),
        seg("/fake/cta.png", 3.0, still=True),
        seg("/fake/f2.mp4", 4.0),
    ]
    cues = asr.build_output_cues(segments, {"/fake/f1.mp4": tr_f1, "/fake/f2.mp4": tr_f2})
    check(times(cues) == [(0.0, 1.0), (7.5, 8.5)], "S5 静帧段累计 3s 且无字幕", str(times(cues)))
    check(len(cues) == 2, "S5 CTA/静帧段不产生字幕")

    # S6：静帧 + speed=2.0 组合
    cues = asr.build_output_cues(segments, {"/fake/f1.mp4": tr_f1, "/fake/f2.mp4": tr_f2}, speed=2.0)
    check(times(cues) == [(0.0, 0.5), (3.75, 4.25)], "S6 静帧+变速：累计 7s → 3.5s 再压缩", str(times(cues)))

    # S7：排序 + 空文本剔除
    tr_g = transcript((5.0, 6.0, "后句"), (1.0, 2.0, "  "), (3.0, 4.0, "前句"))
    cues = asr.build_output_cues([seg("/fake/g.mp4", 10.0)], {"/fake/g.mp4": tr_g})
    check(times(cues) == [(3.0, 4.0), (5.0, 6.0)], "S7 乱序字幕按时间排序、空文本剔除", str(times(cues)))
    check([cue["text"] for cue in cues] == ["前句", "后句"], "S7 排序后文本顺序正确")
    check(
        all(set(cue.keys()) == {"start", "end", "text"} for cue in cues),
        "S7 字幕字段只有 start/end/text",
    )

    # S8：缺失转写的素材仍占时长（后续字幕不偏移）
    cues = asr.build_output_cues(
        [seg("/fake/none.mp4", 5.0), seg("/fake/h.mp4", 4.0)],
        {"/fake/h.mp4": transcript((0.0, 1.0, "后面"))},
    )
    check(times(cues) == [(5.0, 6.0)], "S8 无转写素材按无字幕但累计 5s", str(times(cues)))

    # S9：非法 speed 抛中文 ValueError
    for bad in (0, -1.0, float("nan"), float("inf"), None):
        try:
            asr.build_output_cues([], {}, speed=bad)  # type: ignore[arg-type]
            raised, message = False, ""
        except ValueError as exc:
            raised, message = True, str(exc)
        check(raised and "speed" in message, f"S9 非法 speed={bad!r} 抛 ValueError", message)

    # S10：裁剪非法（入点 >= 出点）按整段处理，与 tasks._seg_trim 一致
    cues = asr.build_output_cues(
        [seg("/fake/i.mp4", 10.0, trim_in=5.0, trim_out=5.0)], {"/fake/i.mp4": transcript((1.0, 2.0, "整段"))}
    )
    check(times(cues) == [(1.0, 2.0)], "S10 入点>=出点视为未裁剪", str(times(cues)))

    # S11：trim_out 超出素材时长按素材时长截断
    cues = asr.build_output_cues(
        [seg("/fake/j.mp4", 4.0, trim_in=2.0, trim_out=10.0)],
        {"/fake/j.mp4": transcript((3.0, 3.8, "末段"), (5.0, 6.0, "超出"))},
    )
    check(times(cues) == [(1.0, 1.8)], "S11 trim_out 越界按素材时长截断", str(times(cues)))

    # S12：3 段素材 + trim + 静帧 CTA + speed=1.04 综合
    tr_k1 = transcript((2.0, 3.0, "甲"))
    tr_k2 = transcript((6.0, 7.0, "乙"))
    tr_k3 = transcript((1.0, 2.0, "丙"))
    segments = [
        seg("/fake/k1.mp4", 10.0, trim_in=1.0, trim_out=5.0),
        seg("/fake/k2.mp4", 8.0),
        seg("/fake/k3.mp4", 4.0, trim_in=0.5, trim_out=3.5),
        seg("/fake/cta2.png", 2.0, still=True),
    ]
    cues = asr.build_output_cues(
        segments,
        {"/fake/k1.mp4": tr_k1, "/fake/k2.mp4": tr_k2, "/fake/k3.mp4": tr_k3},
        speed=1.04,
    )
    check(
        times(cues) == [(0.962, 1.923), (9.615, 10.577), (12.019, 12.981)],
        "S12 三段+裁剪+CTA+变速综合时间轴",
        str(times(cues)),
    )

    # S13：transcripts 用 Path 作键也能匹配（内部按绝对路径归一）
    cues = asr.build_output_cues([seg("/fake/a.mp4", 10.0)], {Path("/fake/a.mp4"): tr_a})
    check(times(cues) == [(1.0, 2.5), (8.5, 9.8)], "S13 transcripts 支持 Path 键")

    # S14：空输入
    check(asr.build_output_cues([], {}, 1.0) == [], "S14 空 segments 返回空列表")
    check(asr.build_output_cues([seg("/fake/a.mp4", 10.0)], {}, 1.0) == [], "S14 空 transcripts 返回空列表")


# ---------------------------------------------------------------- 2. SRT


def test_srt() -> None:
    print("\n== 2. write_srt 输出")
    out = RUN_DIR / "srt" / "out.srt"
    cues = [
        {"start": 1.0, "end": 2.5, "text": "第一句"},
        {"start": 3.0, "end": 4.0, "text": "  "},  # 空文本应剔除，且不占序号
        {"start": 61.2, "end": 62.05, "text": "第二句"},
        {"start": 100.0, "end": 159.9996, "text": "进位"},  # 159.9996s → 00:02:40,000
    ]
    result = asr.write_srt(cues, out)
    check(result == out and out.is_file(), "SRT 文件已写入并返回路径")
    lines = out.read_text(encoding="utf-8").splitlines()
    check(len(lines) == 11, "SRT 3 条字幕共 11 行（空文本不占位）", str(len(lines)))
    check(lines[0] == "1" and lines[4] == "2" and lines[8] == "3", "SRT 序号从 1 连续递增")
    check(lines[1] == "00:00:01,000 --> 00:00:02,500", "SRT 时间行格式正确（毫秒 3 位）", lines[1])
    check(lines[2] == "第一句", "SRT 文本行正确")
    check(lines[3] == "", "SRT 字幕块之间有空行")
    check(lines[5] == "00:01:01,200 --> 00:01:02,050", "SRT 分钟级时间行正确", lines[5])
    check(lines[9] == "00:01:40,000 --> 00:02:40,000", "SRT 毫秒进位不会出现 ...,1000", lines[9])
    empty_out = RUN_DIR / "srt" / "empty.srt"
    asr.write_srt([], empty_out)
    check(empty_out.is_file() and empty_out.read_text(encoding="utf-8") == "", "空字幕写出空 SRT 文件")


# ---------------------------------------------------------------- 3. 缓存


def test_cache() -> None:
    print("\n== 3. transcribe_cached 磁盘缓存")
    cache_root = Path(asr._cache_dir())
    check(
        cache_root == Path(db.LIBRARY_ROOT) / ".asr" and str(db.LIBRARY_ROOT).startswith(str(RUN_DIR)),
        "缓存目录 = 临时库 .asr（未写真实 library）",
        str(cache_root),
    )
    probe = RUN_DIR / "media" / "probe.mp4"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_bytes(b"fake-media-bytes")

    # 降级约定：文件不存在时抛中文 ASRError（ValueError 子类），上层可直接 except ValueError
    try:
        asr.transcribe_cached(RUN_DIR / "media" / "not-exist.mp4")
        raised, message = False, ""
    except ValueError as exc:
        raised, message = True, str(exc)
    check(raised and "不存在" in message, "缺失素材抛中文 ASRError（ValueError 子类）", message)

    calls = {"n": 0, "paths": []}
    fake_data = {
        "language": "zh",
        "duration": 1.0,
        "segments": [{"start": 0.0, "end": 1.0, "text": "缓存测试"}],
        "text": "缓存测试",
    }
    original = asr.transcribe_media

    def fake_transcribe(media_path, **kwargs):
        calls["n"] += 1
        calls["paths"].append(str(media_path))
        return fake_data

    asr.transcribe_media = fake_transcribe  # type: ignore[assignment]
    try:
        first = asr.transcribe_cached(probe)
        cache_files = sorted(cache_root.glob("*.json"))
        check(calls["n"] == 1 and len(cache_files) == 1, "首次调用未命中并写入 1 个缓存文件")
        cached_ok = json.loads(cache_files[0].read_text(encoding="utf-8")) == fake_data
        check(cached_ok, "缓存 JSON 内容与转写结果一致")
        mtime_first = cache_files[0].stat().st_mtime_ns
        second = asr.transcribe_cached(probe)
        check(calls["n"] == 1, "第二次调用命中缓存，没有重复识别")
        check(
            cache_files[0].stat().st_mtime_ns == mtime_first,
            "命中缓存不重写文件（mtime 不变）",
        )
        check(second == first, "命中缓存返回同一结果")

        # 修改 mtime → 缓存键变化 → 失效重识别
        stat = probe.stat()
        os.utime(probe, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
        third = asr.transcribe_cached(probe)
        check(calls["n"] == 2, "修改素材 mtime 后缓存失效、重新识别")
        check(len(sorted(cache_root.glob("*.json"))) == 2, "失效后生成新键的缓存文件")

        # 非法 JSON → 按未命中处理并原子重建
        newest = max(cache_root.glob("*.json"), key=lambda path: path.stat().st_mtime_ns)
        newest.write_text("{not-json", encoding="utf-8")
        fourth = asr.transcribe_cached(probe)
        check(calls["n"] == 3, "非法 JSON 缓存按未命中处理")
        rebuilt = json.loads(newest.read_text(encoding="utf-8"))
        check(rebuilt == fake_data and fourth == third, "非法缓存被重建为合法 JSON")
    finally:
        asr.transcribe_media = original  # type: ignore[assignment]


# ---------------------------------------------------------------- 4. 真机基准


def normalize_text(text: str) -> str:
    """去掉空白与标点，只留中英文/数字，用于错字对比。"""
    return "".join(ch for ch in text if ch.isalnum())


def diff_notes(expected: str, actual: str, limit: int = 12) -> list[str]:
    """字符级差异：列出「期望 → 识别」的替换/漏识/多识片段。"""
    left, right = normalize_text(expected), normalize_text(actual)
    matcher = difflib.SequenceMatcher(None, left, right)
    notes: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        expected_piece, actual_piece = left[i1:i2], right[j1:j2]
        if tag == "replace":
            notes.append(f"期望「{expected_piece}」→ 识别「{actual_piece}」")
        elif tag == "delete":
            notes.append(f"漏识「{expected_piece}」")
        else:
            notes.append(f"多识「{actual_piece}」")
        if len(notes) >= limit:
            notes.append("…")
            break
    return notes


def bench_one(label: str, media_path: Path, model_path: str, *, use_cache: bool) -> dict | None:
    """加载模型 → 转写 → 打印耗时/RTF/文本，返回结果。

    ``use_cache=True`` 走 ``transcribe_cached``（首次顺便写缓存，供后续命中测试）；
    small 对照必须走 ``transcribe_media``：缓存键只含路径+mtime+大小、不含模型，
    否则 small 会读到 medium 写下的缓存。
    """
    load_started = time.time()
    try:
        asr._load_model(model_path)  # 先单独计时“模型加载”，再计时纯转写
        load_elapsed = time.time() - load_started
        started = time.time()
        data = asr.transcribe_cached(media_path) if use_cache else asr.transcribe_media(media_path)
        elapsed = time.time() - started
    except asr.ASRError as exc:
        check(False, f"{label} 真机转写成功", str(exc))
        return None
    audio_seconds = float(data.get("duration") or 0.0) or elapsed
    rtf = elapsed / audio_seconds if audio_seconds > 0 else 0.0
    text = data.get("text") or ""
    info(f"{label} 模型路径：{model_path}")
    info(f"{label} 加载耗时 {load_elapsed:.2f}s（本进程首次；之后复用模型缓存）")
    info(f"{label} 音频时长 {audio_seconds:.2f}s · 转写耗时 {elapsed:.2f}s · RTF {rtf:.2f}")
    info(f"{label} 识别文本：{text}")
    check(bool(data.get("segments")), f"{label} 返回非空 segments", f"{len(data.get('segments') or [])} 条")
    check(len(text) >= 10, f"{label} 识别文本长度 >= 10", f"{len(text)} 字")
    ratio = difflib.SequenceMatcher(None, normalize_text(EXPECTED_TEXT), normalize_text(text)).ratio()
    info(f"{label} 与已知文案相似度 {ratio * 100:.1f}%")
    notes = diff_notes(EXPECTED_TEXT, text)
    for note in notes:
        info(f"{label} 错字：{note}")
    if not notes:
        info(f"{label} 无错字")
    check(ratio >= 0.8, f"{label} 与已知文案相似度 >= 80%", f"{ratio * 100:.1f}%")
    return {"data": data, "elapsed": elapsed, "rtf": rtf, "ratio": ratio, "text": text}


def test_benchmark() -> None:
    print("\n== 4. 真机基准（whisper-medium / small）")
    sample = ROOT / "samples" / "sample_source.mp4"
    check(sample.is_file(), "基准素材 samples/sample_source.mp4 存在")
    if not sample.is_file():
        return
    model = asr.model_info()
    info(f"model_info：source={model['source']} size={model['size_mb']}MB complete={model['complete']}")
    check(bool(model.get("exists")), "ASR 模型可用（发现模型文件）", model["path"])
    resolved = Path(asr.resolve_model_path())
    is_medium = resolved.name == "whisper-medium"
    medium = None
    small = None
    cache_root = Path(asr._cache_dir())

    if is_medium:
        cache_before = {path.name for path in cache_root.glob("*.json")}
        medium = bench_one("medium", sample, str(resolved), use_cache=True)
        if medium is not None:
            added = {path.name for path in cache_root.glob("*.json")} - cache_before
            check(bool(added), "medium 转写结果已落盘缓存", f"+{len(added)} 个缓存文件")
            # 真机缓存命中：第二次 transcribe_cached 不能重新识别（应远快于识别耗时）
            started = time.time()
            data_cached = asr.transcribe_cached(sample)
            cached_elapsed = time.time() - started
            check(data_cached == medium["data"], "缓存读回结果与首次识别一致")
            check(
                cached_elapsed < max(0.5, medium["elapsed"] * 0.2),
                "第二次 transcribe_cached 命中缓存（不做识别）",
                f"{cached_elapsed:.3f}s vs 识别 {medium['elapsed']:.2f}s",
            )
    else:
        info(f"medium 模型不完整或不存在，跳过 medium 基准（当前解析到 {resolved.name}）")

    # small 对照（medium 可用时也比一次，作为准确率/速度对比）
    small_dir = ROOT / "models" / "whisper-small"
    small_ok = (small_dir / "model.bin").is_file() and (small_dir / "model.bin").stat().st_size > 450_000_000
    if small_ok:
        previous = os.environ.get(asr.MODEL_ENV)
        os.environ[asr.MODEL_ENV] = str(small_dir)
        try:
            small = bench_one("small", sample, str(small_dir), use_cache=False)
        finally:
            if previous is None:
                os.environ.pop(asr.MODEL_ENV, None)
            else:
                os.environ[asr.MODEL_ENV] = previous
        if small is not None and medium is not None:
            info(
                f"medium vs small：RTF {medium['rtf']:.2f} vs {small['rtf']:.2f}；"
                f"相似度 {medium['ratio'] * 100:.1f}% vs {small['ratio'] * 100:.1f}%"
            )
    else:
        info("models/whisper-small 不可用，跳过 small 对照")

    # 释放模型内存（medium int8 约 0.8GB）
    asr._MODEL_CACHE.clear()
    gc.collect()


# ---------------------------------------------------------------- 入口


def run_section(title: str, func) -> None:
    try:
        func()
    except Exception as exc:  # 单节异常不影响其它节计数，但记一条失败
        check(False, f"{title} 执行异常", f"{type(exc).__name__}: {exc}")


def main() -> int:
    print("WAMX · ASR 验收（whisper-medium 转写 + 字幕时间轴 + SRT + 缓存）")
    print(f"临时库：{RUN_DIR}")
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    run_section("模型定位", test_model_resolution)
    run_section("build_output_cues 单测", test_build_output_cues)
    run_section("write_srt", test_srt)
    run_section("transcribe_cached 缓存", test_cache)
    run_section("真机基准", test_benchmark)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [(label, detail) for ok, label, detail in RESULTS if not ok]
    print(f"\nASR 验收: {passed}/{len(RESULTS)} 通过")
    for label, detail in failed:
        print(f"  失败：{label}" + (f"  [{detail}]" if detail else ""))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
