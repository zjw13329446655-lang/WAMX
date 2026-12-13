"""字幕：转写 JSON → SRT；SRT 烧录进视频（libass force_style，竖屏大字报风格）。

Windows 正式版默认字体 Microsoft YaHei；macOS 开发调试用 --font "Hiragino Sans GB"。
"""
from __future__ import annotations

from pathlib import Path

from . import utils


def _fmt_ts(t: float) -> str:
    ms = int(round((t - int(t)) * 1000))
    s = int(t)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(transcript: dict, out: Path) -> Path:
    lines: list[str] = []
    for seg in transcript["segments"]:
        lines.append(str(seg["id"] + 1))
        lines.append(f"{_fmt_ts(seg['start'])} --> {_fmt_ts(seg['end'])}")
        lines.append(seg["text"])
        lines.append("")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def burn(
    video_path: Path,
    srt_path: Path,
    out_path: Path,
    font: str = "Microsoft YaHei",
    font_size: int = 18,
    margin_v: int = 60,
    crf: int = 18,
) -> Path:
    """把 SRT 字幕烧录进视频（重编码视频轨，音频流直接复制）。"""
    style = (
        f"FontName={font},FontSize={font_size},Bold=1,"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H80000000,"
        f"BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV={margin_v}"
    )
    sub_path = str(srt_path).replace("\\", "/").replace(":", "\\:")
    vf = f"subtitles={sub_path}:force_style='{style}'"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_path),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        str(out_path),
    ]
    utils.run(cmd)
    return out_path
