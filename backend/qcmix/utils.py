"""工具函数：定位 FFmpeg/ffprobe、探测媒体信息、执行子进程。

软件运行时不发起任何网络请求；FFmpeg 优先从项目自带的 tools/ffmpeg 目录
或环境变量 QCMIX_FFMPEG_DIR 指定的目录查找，最后回退到系统 PATH。
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

# 打包（PyInstaller）后 sys.frozen=True：此时代码在 _internal/ 里，web/、library/、
# tools/ffmpeg/ 都在 exe 旁边，所以资源根要指向 exe 所在目录，而不是 __file__ 的上级。
if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
    # macOS .app（PyInstaller BUNDLE）：可执行文件在 Contents/MacOS/ 里，
    # web/、tools/、models/、library/ 等数据放在 .app 同级目录（不写进 app 包，
    # 避免破坏签名/公证，也方便直接替换模型与库）。
    if sys.platform == "darwin" and PROJECT_ROOT.name == "MacOS" and PROJECT_ROOT.parent.name == "Contents":
        PROJECT_ROOT = PROJECT_ROOT.parents[2]   # .../Contents/MacOS -> .../（.app 所在目录）
    # v4.78：Tauri 壳把 sidecar 放在 `<应用根>/server/` 子目录里，exe 旁边不是数据根。
    # 壳会显式传 QCMIX_PROJECT_ROOT=<应用根>（web/tools/models/library/output/logs 所在处），
    # 这里优先采用；未传时保持旧行为（exe 同级）。
    _env_root = os.environ.get("QCMIX_PROJECT_ROOT")
    if _env_root:
        PROJECT_ROOT = Path(_env_root).resolve()
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 数据根（v0.9.5）：library/ output/ logs/ 等**可写数据**所在处。
# 默认 = 资源根（Windows / 开发态行为不变）；macOS .app 里资源只读，
# 壳会传 QCMIX_DATA_ROOT=~/Library/Application Support/WAMX。
DATA_ROOT = Path(os.environ.get("QCMIX_DATA_ROOT") or PROJECT_ROOT).resolve()


def platform_tag() -> str:
    """当前平台的工具目录名：darwin-arm64 / win-amd64 / win-arm64 / linux-x86_64。

    注意：Windows 上没有 os.uname()，旧实现会拼出 "win32-" 这种空架构目录，
    导致 tools/ffmpeg/win-amd64 永远找不到（打包后只能回退 PATH）。
    """
    machine = (platform.machine() or "").lower()
    if sys.platform == "win32":
        machine = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
        return f"win-{machine}"
    return f"{sys.platform}-{machine}"


def _candidate_dirs() -> list[Path]:
    dirs: list[Path] = []
    env = os.environ.get("QCMIX_FFMPEG_DIR")
    if env:
        dirs.append(Path(env))
    dirs.append(PROJECT_ROOT / "tools" / "ffmpeg" / platform_tag())
    return dirs


def find_bin(name: str) -> str:
    exe = f"{name}.exe" if sys.platform == "win32" else name
    for d in _candidate_dirs():
        p = d / exe
        if p.is_file():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(
        f"未找到 {name}。请安装 FFmpeg，或设置环境变量 QCMIX_FFMPEG_DIR "
        f"指向包含 {exe} 的目录。"
    )


def ffmpeg() -> str:
    return find_bin("ffmpeg")


def ffprobe() -> str:
    return find_bin("ffprobe")


def _env() -> dict:
    """注入字体配置：若 tools/fonts/fonts.conf 存在，则让 fontconfig 用它
    查找系统字体（macOS 系统字体 / Windows 的 C:/Windows/Fonts）。"""
    env = dict(os.environ)
    fonts_conf = PROJECT_ROOT / "tools" / "fonts" / "fonts.conf"
    if fonts_conf.is_file() and "FONTCONFIG_FILE" not in env:
        env["FONTCONFIG_FILE"] = str(fonts_conf)
    return env


def run_media_tool(cmd: list[str], **options) -> subprocess.CompletedProcess:
    """后台运行 FFmpeg / FFprobe，保留文本或二进制输出及错误信息。"""
    if sys.platform == "win32":
        # 桌面壳的无窗口设置只作用于后台服务。每次启动媒体工具都要单独指定。
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
        options["stdin"] = subprocess.DEVNULL
    return subprocess.run(cmd, capture_output=True, **options)


def run(cmd: list[str]) -> str:
    # ffmpeg/ffprobe 的输出是 UTF-8；Windows 上 text=True 会按系统编码(GBK)解码，
    # 路径含中文时直接 UnicodeDecodeError -> stdout 变 None -> 每个文件都失败。
    proc = run_media_tool(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_env(),
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-15:]
        raise RuntimeError(
            f"命令失败 ({proc.returncode}): {' '.join(cmd[:8])}...\n" + "\n".join(tail)
        )
    return proc.stdout


def probe(path: Path) -> dict:
    out = run(
        [
            ffprobe(),
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    return json.loads(out)


def has_audio(path: Path) -> bool:
    return any(s.get("codec_type") == "audio" for s in probe(path).get("streams", []))


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])
