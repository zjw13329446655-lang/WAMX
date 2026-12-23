"""将一条已核实的 WAMX 剪辑记录转换为剪映专业版 OTIO V1.0.0。

只在用户选择后调用。只写协议字段，绝不把本机路径或整份记录放入 metadata。
https://bytedance.larkoffice.com/wiki/EaxPwbMESiXoXYkQ0t4cIOeinwf
"""
from __future__ import annotations

import math
import uuid

from .otioz import Bundle

RATE = 1_000_000


def _tick(seconds: float) -> int:
    if not math.isfinite(seconds) or not 0 <= seconds <= (2**53 - 1) / RATE:
        raise ValueError("剪辑时间无效")
    return round(seconds * RATE)


def _time(ticks: int) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": RATE, "value": ticks}


def _range(offset: int, length: int) -> dict:
    if offset < 0 or length <= 0 or offset + length > 2**53 - 1:
        raise ValueError("片段起点或长度无效")
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _time(offset), "duration": _time(length)}


def _track(kind: str, name: str, events: list, limit: int) -> dict:
    """同轨用目标时间的累计边界排布。延后或中间静音都写真实 Gap。"""
    cursor, children = 0, []
    for start, end, clip in events:
        if not cursor <= start < end <= limit:
            raise ValueError(f"{name}存在重叠或越界，请检查时间记录")
        if cursor < start:
            children.append({"OTIO_SCHEMA": "Gap.1", "source_range": _range(0, start - cursor)})
        children.append(clip)
        cursor = end
    return {"OTIO_SCHEMA": "Track.1", "kind": kind, "name": name, "children": children}


def _unmuted(start, end, windows):
    """保留主配乐在让位区间之外的部分，不改变它的相位。"""
    cursor = start
    for a, b in sorted(windows):
        if not 0 <= a < b:
            raise ValueError("片段配乐的让位范围无效")
        if a >= end:
            break
        if cursor < a:
            yield cursor, a
        cursor = max(cursor, b)
    if cursor < end:
        yield cursor, end


def _music_spans(level, windows):
    """循环以整次播放为基准，跨让位窗口时继续走时，片段曲从自己的入点开始。"""
    start, end = level["start"], level["end"]
    speed = level["speed"]
    left, right = level["trim_in"], level["trim_out"]
    if not 0.1 <= speed <= 100 or not 0 <= left < right or not 0 <= start < end:
        raise ValueError("配乐的播放范围无效")
    period = (right - left) / speed
    if not _tick(period):
        raise ValueError("配乐的裁剪范围过短")
    if not level["loop"]:
        end = min(end, start + period)
    for a, b in _unmuted(start, end, windows):
        cycle = math.floor((a - start) / period)
        while True:
            base = start + cycle * period
            stop = min(b, start + (cycle + 1) * period)
            if _tick(stop) > _tick(a):
                src = max(left, left + (a - base) * speed)
                yield _tick(a), _tick(stop), _tick(src)
            if stop >= b:
                break
            cycle += 1
            a = max(a, stop)


def _crop_bounds(record, clip):
    """与渲染器一致，先对主段做贴边裁切，再以画布比例居中裁切填满。"""
    source = clip["source"]
    w, h = source["width"], source["height"]
    block = record["subtitle_block"] if clip["role"] == "main" else None
    if not w or not h:
        if clip["fill"] == "crop" or (block and block["style"] == "crop"):
            raise ValueError("缺少原始画面尺寸，无法计算裁剪范围")
        return None
    x, y, cw, ch = 0, 0, w, h
    if block and block["style"] == "crop":
        ch = min(h, max(2, round(h * (1 - block["box"]["h"] / 100)) // 2 * 2))
        if block["edge"] == "top":
            y = h - ch
    if clip["fill"] == "crop":
        ratio = record["width"] / record["height"]
        if cw > ch * ratio:
            x, cw = (cw - ch * ratio) / 2, ch * ratio
        else:
            y, ch = y + (ch - cw / ratio) / 2, cw / ratio
    if (cw, ch) == (w, h):
        return None
    return x / w, y / h, cw / w, ch / h


def _reference(bundle: Bundle, source: dict, kind: str) -> dict:
    material_id, url = bundle.reference(source)
    ref = {
        "OTIO_SCHEMA": "ExternalReference.1",
        "target_url": url,
        "metadata": {"jianying": {"kind": kind, "material_id": material_id}},
    }
    if source["kind"] != "image":
        ref["available_range"] = _range(0, _tick(source["duration"]))
    return ref


def _clip(name, ref, offset, duration, edits):
    return {
        "OTIO_SCHEMA": "Clip.1", "name": name,
        "media_reference": ref, "source_range": _range(offset, duration),
        "metadata": {"jianying": edits},
    }


def _lanes(events, name, limit):
    # 识别结果允许两句短暂重叠。拆到并行文字轨，保留两句原有时间。
    lanes = []
    for event in sorted(events, key=lambda e: e[0]):
        for lane in lanes:
            if lane[-1][1] <= event[0]:
                lane.append(event)
                break
        else:
            lanes.append([event])
    return [_track("Video", name, lane, limit) for lane in lanes]


def _text(record, limit, warnings):
    """识别时间已换算到成片，逐句写入文字对象，不再次变速或引用临时 SRT。"""
    style = record["subtitle_style"] or {}
    size = style.get("font_size", 16)
    margin = style.get("margin_v", 24)
    height = style.get("play_res_y", 288)
    # 9:16 真机对照：PlayResY 288 的中号 16 在剪映用 8pt 仅有约一半字高。
    # 仅校准该画幅，保留其他画幅的原有换算。定位仍按原字幕的行高计算。
    portrait = record["width"] * 16 == record["height"] * 9
    options = dict(font_size=size if portrait else size / 2, alignment="center", text_color="#FFFFFF")
    if style.get("stroke", True):
        options["border"] = dict(enabled=True, color="#000000", width=0.08, mode="outer")
    if style.get("bg") == "semi":
        options["background"] = dict(enabled=True, color="#000000", opacity=0.5, style="square")
    if style.get("shadow"):
        options["shadow"] = dict(enabled=True, color="#000000", opacity=0.5)
    events = []
    for cue in record["cues"]:
        text = cue["text"]
        start, end = _tick(cue["start"]), _tick(cue["end"])
        # 识别器时间保留到毫秒，最后一句可能因四舍五入多出不足一毫秒。
        if end > limit + 1000 or min(end, limit) <= start or not text.strip():
            warnings.append("存在空白或时间越界的字幕，已跳过对应文字。")
            continue
        end = min(end, limit)
        ref = {"OTIO_SCHEMA": "MissingReference.1",
               "metadata": {"jianying": dict(options, text=text)}}
        center = margin + size * (text.count("\n") + 1) / 2
        transform = {"x": 0, "y": 2 * center / height - 1}
        clip = _clip("字幕", ref, 0, end - start, {"clip": {"transform": transform}})
        events.append((start, end, clip))
    if events:
        warnings.append("字幕按句生成可编辑文字，请核对字体、样式、位置及与原片已有文字的重叠。")
    return _lanes(events, "字幕", limit)


def build(name: str, record: dict, bundle: Bundle) -> tuple[dict, list[str]]:
    width, height = record["width"], record["height"]
    if not all(isinstance(d, int) and 1 <= d <= 2147483647 for d in (width, height)):
        raise ValueError("缺少有效画布尺寸")
    canvas = {"width": width, "height": height}
    if record["ratio"] in ("9:16", "16:9", "1:1"):
        canvas["ratio"] = record["ratio"]
    limit = _tick(record["duration"])
    warnings = list(record["warnings"])
    tracks = [_video(record, bundle, limit, warnings)]
    if record["cues"]:
        tracks.extend(_text(record, limit, warnings))
    if record["watermark"]:
        tracks.extend(_overlay(record, bundle, limit, warnings))
    tracks.extend(_audio(record, bundle, limit, warnings))
    if record["audio_norm"]:
        warnings.append("工程保留各轨音量，未应用成片混音后的响度归一。")
    if record["color"]:
        warnings.append("未应用 WAMX 的饱和度与色相调整。")
    block = record["subtitle_block"]
    if block and block["style"] != "crop":
        warnings.append("未还原原片字幕遮挡，原有文字会重新可见。")
    content = {
        "OTIO_SCHEMA": "Timeline.1", "name": name,
        "metadata": {"jianying": {"version": "12.0.0", "canvas": canvas}},
        "tracks": {"OTIO_SCHEMA": "Stack.1", "children": tracks},
    }
    return content, list(dict.fromkeys(warnings))


def _video(record: dict, bundle: Bundle, limit: int, warnings: list[str]) -> dict:
    events = []
    speed = record["speed"]
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("主轨变速倍率无效")
    labels = {"intro": "片头", "main": "素材", "outro": "片尾", "cta": "片尾图"}
    cursor = 0
    for i, c in enumerate(record["clips"], 1):
        start, end = _tick(c["start"]), _tick(c["end"])
        source = c["source"]
        if start != cursor or end <= start:
            raise ValueError(f"主轨第 {i} 段时间不连续")
        cursor = end
        ref = _reference(bundle, source, "Video")
        edits = _visual_edits(record, c, warnings)
        if source["kind"] == "image":
            offset, duration = 0, end - start
        else:
            offset = _tick(c["trim_in"])
            duration = _tick(c["trim_out"]) - offset
            if abs(round(duration / speed) - (end - start)) > 2:
                raise ValueError(f"主轨第 {i} 段变速与时间记录不符")
            # WAMX 允许末帧裁剪刻度略超源时长，不能把超出的时间交给剪映。
            available = _tick(source["duration"])
            if offset + duration > available:
                if offset + duration - available > RATE // 20:
                    raise ValueError(f"主轨第 {i} 段截取越界")
                duration = available - offset
                warnings.append(f"第 {i} 段出点已收至源文件末尾，可能存在一帧左右偏差。")
            edits.update(_playback(speed, 1.0 if source["has_audio"] else 0.0))
        clip = _clip(f"{labels[c['role']]} {i}", ref, offset, duration, edits)
        events.append((start, end, clip))
    if not events or cursor != limit:
        raise ValueError("主轨与成片总时长不一致")
    return _track("Video", "主轨", events, limit)


def _audio(record, bundle, limit, warnings):
    groups = {"main": [], "clip": []}
    for level in record["music"]:
        role = level["role"]
        windows = record["music_windows"] if role == "main" else []
        label = "主配乐" if role == "main" else "片段配乐"
        ref = None
        for start, end, offset in _music_spans(level, windows):
            if ref is None:
                ref = _reference(bundle, level["source"], "Audio")
            speed = level["speed"]
            last = min(_tick(level["trim_out"]), _tick(level["source"]["duration"]))
            duration = min(round((end - start) * speed), last - offset)
            edits = _playback(speed, level["volume"])
            # 源时间再换回播放时间可能因取整少 1 微秒，末关键帧也必须留在片内。
            actual = round(duration / speed)
            if duration <= 0 or actual < 1 or abs(actual - (end - start)) > 2:
                raise ValueError(f"{label}的源范围与有效播放时长不一致")
            _envelope(edits, level, start, min(end, start + actual), warnings)
            clip = _clip(label, ref, offset, duration, edits)
            groups[role].append((start, end, clip))
    tracks = []
    for key, name in (("main", "主配乐"), ("clip", "片段配乐")):
        if groups[key]:
            tracks.append(_track("Audio", name, groups[key], limit))
    return tracks


def _playback(speed, volume):
    if not 0.1 <= speed <= 100 or not math.isfinite(volume) or volume < 0:
        raise ValueError("音量或变速倍率超出剪映协议范围")
    return {"speed": speed, "volume": volume}


def _visual_edits(record, clip, warnings):
    transform = {
        "scale": {"x": record["zoom"], "y": record["zoom_y"]},
        "flip": {"horizontal": record["mirror"], "vertical": False},
    }
    edits = {"clip": transform}
    crop = _crop_bounds(record, clip)
    if crop:
        x, y, width, height = crop
        edits["crop"] = dict(left=x, top=y, right=min(1.0, x + width), bottom=min(1.0, y + height))
    if clip["fill"] == "blur":
        warnings.append("已保留画面主体，模糊填充背景需要在剪映中重设。")
    return edits


def _overlay(record, bundle, limit, warnings):
    wm = record["watermark"]
    w, h = record["width"], record["height"]
    iw, ih = wm["source"]["width"], wm["source"]["height"]
    if not iw or not ih:
        warnings.append("无法确认水印尺寸，已跳过水印。")
        return []
    # 按图片等比适应画布时的尺寸计算倍率，中心为原点，Y 轴向上。
    fit = min(w / iw, h / ih)
    edits = {"clip": {
        "scale": {"x": wm["width"] / (iw * fit), "y": wm["height"] / (ih * fit)},
        "transform": {"x": (2 * wm["x"] + wm["width"]) / w - 1,
                      "y": 1 - (2 * wm["y"] + wm["height"]) / h},
    }}
    ref = _reference(bundle, wm["source"], "Video")
    clip = _clip("水印", ref, 0, limit, edits)
    message = "请核对水印位置与大小。"
    if wm["opacity"] < 1:
        message += (f"水印轨未应用额外透明度。请在剪映选中水印，"
                    f"在「画面 → 基础 → 混合」将不透明度调为 {wm['opacity']:.0%}。")
    warnings.append(message)
    return [_track("Video", "水印", [(0, limit, clip)], limit)]


def _envelope(edits, level, start, end, warnings):
    """只在淡变被循环或让位切开时改用分段音量关键帧。"""
    a, b = _tick(level["start"]), _tick(level["end"])
    fi, fo = _tick(level["fade_in"]), _tick(level["fade_out"])
    fade_start = max(a, b - fo)
    if (not fi or a + fi <= start) and (not fo or fade_start >= end):
        return
    if start == a and end == b and fi + fo <= b - a:
        edits.update(fade_in_us=fi, fade_out_us=fo)
        return

    def gain(t):
        up = min(1, (t - a) / fi) if fi else 1
        down = min(1, 1 - (t - fade_start) / fo) if fo else 1
        return max(0, level["volume"] * up * down)

    # 关键帧必须在播放区间内。取最后一个有效微秒，避免落到下一段起点。
    points = {start, end - 1}
    for boundary in (a + fi, fade_start):
        if start < boundary < end:
            points.add(boundary)
    if fi and fo and a + fi > fade_start:
        # 两个 afade 相乘形成曲线，用等距线性节点近似。
        lo, hi = max(start, fade_start), min(end - 1, a + fi)
        if lo < hi:
            points.update(lo + (hi - lo) * n // 8 for n in range(1, 8))
            warnings.append("短配乐的淡入与淡出重叠，已用音量关键帧近似。")
    edits["volume"] = 1.0
    edits["keyframes"] = {"volume": [
        {"time_us": t - start, "value": gain(t)} for t in sorted(points)
    ]}
