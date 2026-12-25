"""渲染和单条导出共用的源坐标裁切。时间均为相对文件起点的秒数。"""
from __future__ import annotations

import math
from pathlib import Path


def seek_input(path: Path, start: float | None, *, fast: bool = True) -> tuple[list[str], float]:
    """长片先定位到入点前至少两秒，保留解码预卷，不按关键帧决定入点。

    输入 -ss 会从两条流的时间戳中减去同样的时间。取整秒避免转换到不同
    time_base 时单独舍入。无可靠索引的格式或回退时从头解码。
    """
    offset = 0
    if fast and start and start >= 8 and path.suffix.lower() in {".mp4", ".m4v", ".mov", ".mkv"}:
        offset = math.floor(start) - 2
    seek = ["-ss", str(offset)] if offset else []
    return [*seek, "-i", str(path)], offset


def trim_filters(start: float | None, end: float | None, offset: float) -> tuple[str, str]:
    """返回可直接拼接的两条滤镜前缀，音画共用 [start, end)。"""
    if start is None and end is None:
        return "", ""
    if start is None or end is None or not (0 <= offset <= start < end and math.isfinite(end)):
        raise ValueError("无效的源文件裁剪范围")
    left, right, duration = start - offset, end - offset, end - start
    bounds = f"start={left:.6f}:end={right:.6f}"
    # 音频第一帧可能晚于入点，或在源片末尾提前结束。按同一时钟补足空白，
    # 不将迟到的声音推到画面前面，也不让 AAC 包的时间缺口累积到下一段。
    return (
        f"trim={bounds},setpts=PTS-STARTPTS,",
        f"atrim={bounds},asetpts=PTS-{left:.6f}/TB,"
        "aresample=async=1:first_pts=0:min_hard_comp=0.001,"
        f"apad=whole_dur={duration:.6f},atrim=duration={duration:.6f},",
    )
