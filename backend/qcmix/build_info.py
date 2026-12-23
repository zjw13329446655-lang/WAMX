"""WAMX · 构建溯源（A6b，2026-12-14）——构建时注入 / 运行时读取 / 接口与启动日志共用。

背景：0.9.5 之前「同一个版本号对应不同源码/构建物」，出了问题无法从包内确认
commit、构建时间、模型与平台（外部评估 §09）。本模块给每个构建物一个稳定的
``build_id = {version}+{commit[:12]}``，同一提交重打两次得到同一个 build_id，
不同提交的包可以直接对比差异。

取值优先级（从高到低）：

1. **环境变量**（构建脚本注入；CI 也可用）::

       WAMX_BUILD_ID       直接指定 build_id（一般不用，默认按 version+commit 生成）
       WAMX_BUILD_COMMIT   git commit（完整 sha）
       WAMX_BUILD_TIME     构建时间（UTC ISO8601，如 2026-12-14T07:30:00Z）
       WAMX_BUILD_PLATFORM 构建平台（如 macos-arm64 / windows-amd64）
       WAMX_BUILD_MODEL    随包 ASR 模型（whisper-medium / whisper-small / none）
       WAMX_BUILD_DIRTY    1/true 表示构建时工作区有未提交改动（可选）
       WAMX_BUILD_FFMPEG   打包的 ffmpeg 版本行（可选，排障用）
       WAMX_BUILD_INFO_FILE 直接指定 BUILD-INFO.json 路径（自测用）

2. **包旁 ``BUILD-INFO.json``**（构建脚本 ``--write`` 生成、随包分发）：
   搜索顺序见 :func:`_candidate_files` —— PyInstaller ``_internal/`` 里的 datas、
   sidecar 可执行文件同目录、``QCMIX_PROJECT_ROOT`` 资源根。

3. **源码 fallback**：``git rev-parse HEAD`` + ``git status --porcelain`` 判 dirty。
   **没有 .git / 没装 git 时不抛错**：commit 留空、dirty=false。

构建脚本不会把 BUILD-INFO 写进 git（落在 ``work/.cache/`` 与 ``dist*/``，都被
.gitignore 覆盖）；``build_time`` 优先取构建注入，源码态退化为构建物文件 mtime。

用法::

    PYTHONPATH=backend .venv/bin/python -m qcmix.build_info             # 打印 JSON
    PYTHONPATH=backend .venv/bin/python -m qcmix.build_info --write DIR  # 写 json + txt

其它模块：
- ``update.version_info()``（``/api/version``）追加 build_* 字段（additive）；
- 启动日志建议在 serve.py 里打印一行 :func:`log_line`（不改本模块以外的启动流程）。
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .version import __version__

BUILD_INFO_JSON = "BUILD-INFO.json"
BUILD_INFO_TXT = "BUILD-INFO.txt"

#: 环境变量名（构建脚本注入；见模块 docstring）
ENV_BUILD_ID = "WAMX_BUILD_ID"
ENV_BUILD_COMMIT = "WAMX_BUILD_COMMIT"
ENV_BUILD_TIME = "WAMX_BUILD_TIME"
ENV_BUILD_PLATFORM = "WAMX_BUILD_PLATFORM"
ENV_BUILD_MODEL = "WAMX_BUILD_MODEL"
ENV_BUILD_DIRTY = "WAMX_BUILD_DIRTY"
ENV_BUILD_FFMPEG = "WAMX_BUILD_FFMPEG"
ENV_BUILD_INFO_FILE = "WAMX_BUILD_INFO_FILE"

#: 返回 dict 的字段顺序（也是 BUILD-INFO.json 的写出顺序）
FIELDS = (
    "build_id",
    "build_commit",
    "build_time",
    "build_platform",
    "model",
    "dirty",
    "version",
    "python",
    "ffmpeg",
    "source",
)

_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$", re.IGNORECASE)


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _str(value) -> str:
    """把 BUILD-INFO 里的值转成去空白字符串（bool/None 不算）。"""
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def project_root() -> Path:
    """资源根（web/ tools/ models/ library/ 所在处）。

    - 打包态：``QCMIX_PROJECT_ROOT``（Tauri 壳会传）＞ sidecar 所在 ``server/`` 的上级；
    - 源码态：本文件向上两级（backend/qcmix/build_info.py → 仓库根）。
    """
    env_root = _env("QCMIX_PROJECT_ROOT")
    if env_root:
        try:
            return Path(env_root).expanduser().resolve()
        except OSError:
            pass
    if getattr(sys, "frozen", False):
        try:
            exe_dir = Path(sys.executable).resolve().parent
        except OSError:
            return Path.cwd()
        return exe_dir.parent if exe_dir.name.lower() == "server" else exe_dir
    return Path(__file__).resolve().parents[2]


def _candidate_files() -> list[Path]:
    """BUILD-INFO.json 候选位置（按优先级；去重）。"""
    out: list[Path] = []

    def add(path: Path) -> None:
        path = path.expanduser()
        if path not in out:
            out.append(path)

    explicit = _env(ENV_BUILD_INFO_FILE)
    if explicit:
        add(Path(explicit))

    frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        # sidecar 同目录：构建脚本在 PyInstaller 之后刷新（优先级高于 _internal 里的烘焙版，
        # 让 --skip-sidecar 这类「复用旧 sidecar + 新 BUILD-INFO」的开发场景也能拿到新值）
        try:
            add(Path(sys.executable).resolve().parent / BUILD_INFO_JSON)
        except OSError:
            pass
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            add(Path(meipass) / BUILD_INFO_JSON)   # WAMX*.spec datas 打进 _internal/
    else:
        # 源码态：允许手工把 BUILD-INFO.json 放到 backend/qcmix/ 下做本地验证
        add(Path(__file__).resolve().parent / BUILD_INFO_JSON)

    add(project_root() / BUILD_INFO_JSON)          # 资源根（壳传 QCMIX_PROJECT_ROOT）/ 仓库根
    return out


def _read_build_info_file() -> tuple[dict, Path | None]:
    """读包旁 BUILD-INFO.json；读不到/不是对象都返回 ({}, None)，绝不抛错。"""
    for path in _candidate_files():
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if isinstance(data, dict) and data:
            return data, path
    return {}, None


# ── 源码 fallback：git（没有仓库/没装 git 一律静默降级）────────────────────
def _git(args: list[str], root: Path) -> str:
    try:
        if not shutil.which("git"):
            return ""
        if not (root / ".git").exists():      # .git 可能是目录（普通仓库）或文件（worktree/submodule）
            return ""
        proc = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
        if proc.returncode != 0:
            return ""
        return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def git_commit(root: Path | None = None) -> str:
    """当前源码 HEAD（完整 sha）；不可用时返回空串。"""
    out = _git(["rev-parse", "HEAD"], root or project_root())
    return out if _COMMIT_RE.match(out) else ""


def git_dirty(root: Path | None = None) -> bool:
    """工作区是否有未提交改动；git 不可用时返回 False（保持布尔语义）。"""
    return bool(_git(["status", "--porcelain"], root or project_root()))


# ── 平台 / 模型 / 时间 ───────────────────────────────────────────────────
def detect_platform() -> str:
    """当前运行/构建平台标识，如 ``macos-arm64`` / ``windows-amd64`` / ``linux-x86_64``。"""
    system = sys.platform
    if system.startswith("win"):
        os_name = "windows"
    elif system == "darwin":
        os_name = "macos"
    elif system.startswith("linux"):
        os_name = "linux"
    else:
        os_name = system or "unknown"
    machine = (platform.machine() or "").strip().lower()
    arch = {
        "amd64": "amd64", "x64": "amd64",
        "x86_64": "x86_64",
        "arm64": "arm64", "aarch64": "arm64",
    }.get(machine, machine or "unknown")
    return f"{os_name}-{arch}"


def _detect_model(root: Path | None = None) -> str:
    """源码/包内检测随包 ASR 模型目录名；都没有返回 ``none``。"""
    try:
        base = (root or project_root()) / "models"
        for name in ("whisper-medium", "whisper-small"):
            if (base / name).is_dir():
                return name
    except OSError:
        pass
    return "none"


def _format_ts(ts: float) -> str:
    try:
        if not ts or ts <= 0:
            return ""
        return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return ""


def _mtime_fallback(build_file: Path | None) -> str:
    """源码态 build_time 兜底：BUILD-INFO 文件 mtime ＞ 本模块 mtime ＞ 可执行文件 mtime。"""
    candidates: list[Path] = []
    if build_file is not None:
        candidates.append(build_file)
    try:
        candidates.append(Path(__file__))
    except NameError:      # 极端情况下 __file__ 不存在（嵌入式解释器）
        pass
    candidates.append(Path(sys.executable))
    for path in candidates:
        try:
            return _format_ts(path.stat().st_mtime)
        except OSError:
            continue
    return ""


def _empty_fallback() -> dict:
    """任何意外都不许让构建溯源把主流程带崩：兜底也要返回完整字段。"""
    try:
        platform_tag = detect_platform()
    except Exception:      # noqa: BLE001 —— 兜底函数里不允许再抛
        platform_tag = "unknown"
    return {
        "build_id": f"{__version__}+unknown",
        "build_commit": "",
        "build_time": "",
        "build_platform": platform_tag,
        "model": "unknown",
        "dirty": False,
        "version": __version__,
        "python": platform.python_version(),
        "ffmpeg": "",
        "source": "none",
    }


# ── 主入口 ───────────────────────────────────────────────────────────────
def build_info() -> dict:
    """返回构建信息 dict（字段见 :data:`FIELDS`）；**任何异常都降级为兜底值、不抛错**。"""
    version = __version__
    try:
        file_data, build_file = _read_build_info_file()
    except Exception:      # noqa: BLE001
        file_data, build_file = {}, None

    try:
        env = {
            "build_id": _env(ENV_BUILD_ID),
            "build_commit": _env(ENV_BUILD_COMMIT),
            "build_time": _env(ENV_BUILD_TIME),
            "build_platform": _env(ENV_BUILD_PLATFORM),
            "model": _env(ENV_BUILD_MODEL),
            "dirty": _env(ENV_BUILD_DIRTY),
            "ffmpeg": _env(ENV_BUILD_FFMPEG),
        }
        root = project_root()

        # commit：env > 包旁 BUILD-INFO > git
        commit = env["build_commit"] or _str(file_data.get("build_commit"))
        if not commit:
            commit = git_commit(root)

        # 本地预览构建号还包含构建时间、进程号。只接受当前版本、同一基线的预览标识。
        packaged_id = _str(file_data.get("build_id"))
        if env["build_id"]:
            build_id = env["build_id"]
        elif (commit and not env["build_commit"] and not env["dirty"]
              and file_data.get("version") == version and file_data.get("dirty") is True
              and packaged_id.startswith(f"{version}+{commit[:7]}-")):
            build_id = packaged_id
        elif commit:
            build_id = f"{version}+{commit[:12]}"
        else:
            build_id = _str(file_data.get("build_id")) or f"{version}+nogit"

        # build_time：env > 包旁 BUILD-INFO > 文件 mtime
        build_time = env["build_time"] or _str(file_data.get("build_time"))
        if not build_time:
            build_time = _mtime_fallback(build_file)

        # platform / model：env > 包旁 BUILD-INFO > 运行环境检测
        platform_tag = (env["build_platform"]
                        or _str(file_data.get("build_platform"))
                        or detect_platform())
        model = (env["model"]
                 or _str(file_data.get("model"))
                 or _detect_model(root))

        # dirty：env > 包旁 BUILD-INFO（布尔）> git 状态
        if env["dirty"]:
            dirty = _as_bool(env["dirty"])
        elif "dirty" in file_data:
            dirty = _as_bool(file_data.get("dirty"))
        else:
            dirty = git_dirty(root)

        # 数据来源（排障用：包内值到底来自构建注入、包旁文件还是源码 git）
        if any(env.values()):
            source = "env"
        elif build_file is not None:
            source = "file"
        elif commit:
            source = "git"
        else:
            source = "none"

        return {
            "build_id": build_id,
            "build_commit": commit,
            "build_time": build_time,
            "build_platform": platform_tag,
            "model": model,
            "dirty": dirty,
            "version": version,
            "python": platform.python_version(),
            "ffmpeg": env["ffmpeg"] or _str(file_data.get("ffmpeg")),
            "source": source,
        }
    except Exception:      # noqa: BLE001 —— 构建溯源是附加信息，绝不影响启动/启动日志/接口
        return _empty_fallback()


def log_line() -> str:
    """启动日志用的一行构建信息（serve.py 里打印它即可，无需其它改动）。"""
    try:
        info = build_info()
    except Exception:      # noqa: BLE001
        return "构建信息不可用"
    commit = info.get("build_commit") or ""
    short = commit[:12] if commit else "unknown"
    dirty = " · 工作区有未提交改动" if info.get("dirty") else ""
    return (f"构建 {info.get('build_id', '')}（commit {short} · "
            f"{info.get('build_time') or '未知时间'} · "
            f"{info.get('build_platform') or '未知平台'} · "
            f"模型 {info.get('model') or '未知'}{dirty}）")


def write_build_info(directory, info: dict | None = None) -> dict[str, str]:
    """把构建信息写成 ``BUILD-INFO.json``（机器读）+ ``BUILD-INFO.txt``（人读）。

    供构建脚本调用（``python -m qcmix.build_info --write DIR``）；返回两个文件路径。
    """
    data = info if isinstance(info, dict) and info else build_info()
    out = Path(directory).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    json_path = out / BUILD_INFO_JSON
    json_path.write_text(
        json.dumps({key: data.get(key) for key in FIELDS}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        "WAMX 构建信息（BUILD-INFO · A6b 构建溯源）",
        "说明：本文件由构建脚本生成、随包分发；源码态可用 `python -m qcmix.build_info` 查看同款信息。",
        "",
    ]
    for key in FIELDS:
        lines.append(f"{key}: {data.get(key, '')}")
    lines.append("")
    txt_path = out / BUILD_INFO_TXT
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": str(json_path), "txt": str(txt_path)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m qcmix.build_info",
        description="打印 WAMX 构建信息（build_id / commit / 构建时间 / 平台 / 模型 / ffmpeg）",
    )
    ap.add_argument("--write", metavar="DIR", default="",
                    help=f"额外把 {BUILD_INFO_JSON} + {BUILD_INFO_TXT} 写到 DIR（构建脚本用）")
    args = ap.parse_args(argv)

    info = build_info()
    if args.write:
        try:
            paths = write_build_info(args.write, info)
        except OSError as exc:
            print(f"BUILD-INFO 写入失败：{exc}", file=sys.stderr)
            return 1
        print(f"已写出 {paths['json']}", file=sys.stderr)
        print(f"已写出 {paths['txt']}", file=sys.stderr)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
