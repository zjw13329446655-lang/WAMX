"""qcmix CLI：拆条 / 转写 / 字幕 / 烧录 / 拼接 / 探测。

示例（详见 README）：
    qcmix split -i 素材.mp4 -o work/clips
    qcmix transcribe -i 素材.mp4 -o work/transcript.json
    qcmix srt --transcript work/transcript.json -o work/sub.srt
    qcmix burn -i 素材.mp4 --srt work/sub.srt -o work/burned.mp4
    qcmix mix --clips-dir work/clips --clips '{"clips":["clip_0000.mp4", ...]}' -o out.mp4
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import concat, segmentation, subtitles, transcribe, utils


def _path(p: str) -> Path:
    return Path(p).expanduser()


def cmd_split(args) -> int:
    src = _path(args.input)
    out_dir = _path(args.out_dir)
    print(f"[split] 检测镜头: {src.name} (threshold={args.threshold})")
    scenes = segmentation.detect_scenes(src, threshold=args.threshold)
    print(f"[split] 共 {len(scenes)} 个镜头:")
    for sc in scenes:
        print(f"  clip_{sc.index:04d}  {sc.start:8.3f}s -> {sc.end:8.3f}s  ({sc.end - sc.start:.2f}s)")
    clips = segmentation.split_clips(src, scenes, out_dir, crf=args.crf, preset=args.preset)
    segmentation.save_scenes(scenes, out_dir / "scenes.json")
    print(f"[split] 已输出 {len(clips)} 个片段到 {out_dir}")
    return 0


def cmd_transcribe(args) -> int:
    src = _path(args.input)
    out = _path(args.out)
    print(f"[transcribe] 模型={args.model} 语言={args.language}（传模型名如 small 时首次会联网下载）")
    data = transcribe.transcribe(
        src,
        model_name=args.model,
        language=args.language,
        device=args.device,
        compute_type=args.compute_type,
        vad_filter=not args.no_vad,
    )
    transcribe.save_transcript(data, out)
    print(f"[transcribe] 识别 {len(data['segments'])} 句，已保存 {out}")
    for seg in data["segments"]:
        print(f"  {seg['start']:8.3f}s -> {seg['end']:8.3f}s  {seg['text']}")
    return 0


def cmd_srt(args) -> int:
    data = transcribe.load_transcript(_path(args.transcript))
    out = subtitles.to_srt(data, _path(args.out))
    print(f"[srt] 已生成 {out}")
    return 0


def cmd_burn(args) -> int:
    out = subtitles.burn(
        _path(args.input), _path(args.srt), _path(args.out),
        font=args.font, font_size=args.font_size, margin_v=args.margin_v,
    )
    print(f"[burn] 已输出 {out}")
    return 0


def cmd_mix(args) -> int:
    if args.script:
        script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    else:
        script = json.loads(args.clips)
    out = concat.mix(_path(args.clips_dir), script, _path(args.out))
    print(f"[mix] 已合成 {out} ({utils.duration(out):.2f}s)")
    return 0


def cmd_probe(args) -> int:
    info = utils.probe(_path(args.input))
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qcmix", description="本地千川素材自动混剪（M0）")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("split", help="镜头检测 + 拆条")
    sp.add_argument("--input", "-i", required=True)
    sp.add_argument("--out-dir", "-o", required=True)
    sp.add_argument("--threshold", type=float, default=27.0, help="镜头检测阈值，越低越敏感 (默认 27)")
    sp.add_argument("--crf", type=int, default=18)
    sp.add_argument("--preset", default="veryfast")
    sp.set_defaults(func=cmd_split)

    tp = sub.add_parser("transcribe", help="本地 ASR 转写（带时间戳）")
    tp.add_argument("--input", "-i", required=True)
    tp.add_argument("--out", "-o", required=True)
    tp.add_argument("--model", default=transcribe.DEFAULT_MODEL, help="模型名或本地目录，如 small / medium")
    tp.add_argument("--language", default="zh")
    tp.add_argument("--device", default="cpu")
    tp.add_argument("--compute-type", default="int8")
    tp.add_argument("--no-vad", action="store_true")
    tp.set_defaults(func=cmd_transcribe)

    sr = sub.add_parser("srt", help="转写 JSON -> SRT 字幕")
    sr.add_argument("--transcript", required=True)
    sr.add_argument("--out", "-o", required=True)
    sr.set_defaults(func=cmd_srt)

    bp = sub.add_parser("burn", help="字幕烧录进视频")
    bp.add_argument("--input", "-i", required=True)
    bp.add_argument("--srt", required=True)
    bp.add_argument("--out", "-o", required=True)
    bp.add_argument("--font", default="Microsoft YaHei")
    bp.add_argument("--font-size", type=int, default=18)
    bp.add_argument("--margin-v", type=int, default=60)
    bp.set_defaults(func=cmd_burn)

    mp = sub.add_parser("mix", help="按脚本拼接片段")
    mp.add_argument("--clips-dir", required=True)
    mp.add_argument("--script", help='片段顺序 JSON 文件，如 {"clips": ["clip_0000.mp4", ...]}')
    mp.add_argument("--clips", help="直接传 JSON 字符串")
    mp.add_argument("--out", "-o", required=True)
    mp.set_defaults(func=cmd_mix)

    pp = sub.add_parser("probe", help="查看媒体信息")
    pp.add_argument("--input", "-i", required=True)
    pp.set_defaults(func=cmd_probe)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
