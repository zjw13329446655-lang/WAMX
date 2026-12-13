"""拼接：按脚本清单把镜头片段合成成片。

M0：脚本是手写的 JSON 清单（片段顺序）；
M2：加入自动组合引擎（钩子/卖点/CTA 模板化批量生成版本）。
"""
from __future__ import annotations

from pathlib import Path

from . import utils


def _escape(path: str) -> str:
    return path.replace("'", "'\\''")


def mix(clips_dir: Path, script: list[str] | dict, out_path: Path) -> Path:
    """script: 片段文件名列表（相对 clips_dir），或 {"clips": [...]}"""
    if isinstance(script, dict):
        names = script["clips"]
    else:
        names = script
    clips = [clips_dir / n for n in names]
    missing = [str(c) for c in clips if not c.is_file()]
    if missing:
        raise FileNotFoundError(f"片段不存在: {missing}")

    list_file = out_path.with_suffix(".txt")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    list_file.write_text(
        "\n".join(f"file '{_escape(c.resolve().as_posix())}'" for c in clips) + "\n",
        encoding="utf-8",
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", "-avoid_negative_ts", "make_zero",
        str(out_path),
    ]
    try:
        utils.run(cmd)
    finally:
        # 清单是中间文件，别再留在成片目录里
        try:
            list_file.unlink()
        except OSError:
            pass
    return out_path
