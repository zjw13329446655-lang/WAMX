"""ASR 转写：faster-whisper 本地推理，输出带时间戳的句子池。

模型说明：
- 初版默认 small（中文口播可用的最小体积）；正式使用建议 medium，
  中文准确率明显更好。模型文件开发期首次运行时自动缓存到本地，
  正式发布时随安装包分发（运行时零联网）。
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_MODEL = "small"
DEFAULT_PROMPT = "这是一条中文短视频带货口播素材，包含产品卖点、优惠和下单引导。"


def transcribe(
    media_path: Path,
    model_name: str = DEFAULT_MODEL,
    language: str = "zh",
    device: str = "cpu",
    compute_type: str = "int8",
    vad_filter: bool = True,
) -> dict:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments, info = model.transcribe(
        str(media_path),
        language=language,
        beam_size=5,
        vad_filter=vad_filter,
        initial_prompt=DEFAULT_PROMPT,
    )
    items: list[dict] = []
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        items.append(
            {
                "id": len(items),
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": text,
            }
        )
    return {
        "language": info.language,
        "duration": round(float(info.duration), 3),
        "segments": items,
        "text": "".join(i["text"] for i in items),
    }


def save_transcript(data: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_transcript(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
