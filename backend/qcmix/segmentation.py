"""镜头分割：用 PySceneDetect 的内容检测把成片拆成镜头片段，再逐段切片输出。

M0 使用 ContentDetector（速度快、硬切检测可靠）；后续可选升级
TransNetV2（机器学习方案，平滑转场更准）。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from . import utils

MIN_SCENE_SECONDS = 0.4   # 短于该时长的镜头并入相邻镜头
MIN_SCENE_FRAMES = 15     # ContentDetector 的最短镜头长度（帧）


@dataclass
class Scene:
    index: int
    start: float
    end: float
    clip: str | None = None


def detect_scenes(video_path: Path, threshold: float = 27.0) -> list[Scene]:
    """返回镜头列表（秒级时间码）。threshold 越低越敏感。"""
    from scenedetect import ContentDetector, SceneManager, open_video

    try:  # 0.6.x 用 Backend 枚举；旧版本接受字符串
        from scenedetect.backends import Backend

        backend = Backend.OPENCV
    except Exception:
        backend = "opencv"

    video = open_video(str(video_path), backend=backend)
    manager = SceneManager()
    manager.add_detector(
        ContentDetector(threshold=threshold, min_scene_len=MIN_SCENE_FRAMES)
    )
    manager.detect_scenes(video)

    scenes = [
        Scene(index=i, start=round(s.get_seconds(), 3), end=round(e.get_seconds(), 3))
        for i, (s, e) in enumerate(manager.get_scene_list())
    ]
    return _merge_short_scenes(scenes)


def _merge_short_scenes(scenes: list[Scene]) -> list[Scene]:
    """把过短的镜头并入相邻镜头，避免产出无意义的碎片。"""
    merged: list[Scene] = []
    for sc in scenes:
        if merged and sc.end - sc.start < MIN_SCENE_SECONDS:
            merged[-1].end = sc.end
        else:
            merged.append(sc)
    if len(merged) > 1 and merged[0].end - merged[0].start < MIN_SCENE_SECONDS:
        merged[1].start = merged[0].start
        merged = merged[1:]
    return [
        Scene(index=i, start=s.start, end=s.end) for i, s in enumerate(merged)
    ]


def split_clips(
    video_path: Path,
    scenes: list[Scene],
    out_dir: Path,
    crf: int = 18,
    preset: str = "veryfast",
    *,
    overwrite: bool = True,
) -> list[Path]:
    """把每个镜头切成独立 mp4（重编码，保证帧精确）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = utils.ffmpeg()
    audio = utils.has_audio(video_path)
    clips: list[Path] = []
    for sc in scenes:
        clip = out_dir / f"clip_{sc.index:04d}.mp4"
        dur = round(sc.end - sc.start, 3)
        cmd = [
            ffmpeg, "-y" if overwrite else "-n", "-hide_banner", "-loglevel", "error",
            "-ss", f"{sc.start:.3f}", "-i", str(video_path), "-t", f"{dur:.3f}",
            "-map", "0:v:0",
        ]
        if audio:
            cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]
        else:
            cmd += ["-an"]
        cmd += [
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p",
            str(clip),
        ]
        utils.run(cmd)
        sc.clip = clip.name
        clips.append(clip)
    return clips


def save_scenes(scenes: list[Scene], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps([asdict(s) for s in scenes], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
