"""由已安装的 Mac 客户端启动的独立更新进程。只更新自身，失败保留旧版。"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

from . import update
from .model_files import FILES, MODEL, sha
from .utils import DATA_ROOT


def require(condition, message):
    if not condition:
        raise ValueError(message)


def migrate_model(resources: Path, data: Path):
    """只在首次精简更新时迁移。失败不改旧包和已有用户文件。"""
    dest = data / "models" / MODEL
    if dest.exists():
        require(not dest.is_symlink() and all((dest / k).is_file() and sha(dest / k) == h
                    for k, h in FILES.items()), "已有模型不完整或版本不匹配，请使用完整安装包")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staging = Path(tmp) / MODEL
        staging.mkdir()
        for k, expected in FILES.items():
            shutil.copyfile(resources / "models" / MODEL / k, staging / k)
            require(sha(staging / k) == expected, "模型迁移校验失败，请使用完整安装包")
        staging.rename(dest)


def team(app):
    info = subprocess.check_output(["/usr/bin/codesign", "-dv", str(app)], stderr=subprocess.STDOUT)
    return next(s for s in info.splitlines() if s.startswith(b"TeamIdentifier="))


def verify_app(old, new, version):
    plist = plistlib.loads((new / "Contents/Info.plist").read_bytes())
    require(plist.get("CFBundleIdentifier") == "com.wamx.local" and
            plist.get("CFBundleShortVersionString") == version and
            plist.get("CFBundleExecutable") == "WAMX", "应用标识或版本不正确")
    require((new / "Contents/MacOS/WAMX").is_file() and not new.is_symlink(), "应用结构不完整")
    res = new / "Contents/Resources"
    build = json.loads((res / "server/BUILD-INFO.json").read_text("utf-8"))
    require(build["version"] == version and build["build_platform"] == "macos-arm64" and
            all((res / name).is_file() for name in ("server/wamx-server", "web/index.html",
                "tools/ffmpeg/darwin-arm64/ffmpeg", "tools/ffmpeg/darwin-arm64/ffprobe")),
            "更新包缺少应用资源")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(new)], check=True)
    old_team = team(old)
    if old_team != b"TeamIdentifier=not set":
        require(team(new) == old_team, "新版签名团队与已安装版本不同")
        subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", str(new)], check=True)


def swap(left, right):
    # 两项位于同一卷。RENAME_SWAP 一步交换，确保安装路径不会被置空。
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renamex_np(os.fsencode(left), os.fsencode(right), 0x00000002):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def restart(app):
    subprocess.run(["/usr/bin/open", "-n", str(app)], check=True, timeout=20)


def install(app, staged, launch=restart):
    try:
        swap(app, staged)
    except OSError:
        launch(app)
        raise
    try:
        launch(app)
    except Exception:
        swap(app, staged)
        launch(app)
        raise


def check_download(path, version, result):
    require(result.get("status") == "update_available" and result.get("latest") == version
            and result.get("platform") == update.PLATFORM_MACOS and result.get("can_self_update")
            and result.get("program_name") == path.name, "更新清单已变化或未通过验签，请重新检查")
    require(path.stat().st_size == result["program_size"] and sha(path) == result["program_sha256"],
            "安装前更新包校验失败")


def main(parent, version, filename):
    ready = False
    try:
        require(sys.platform == "darwin" and getattr(sys, "frozen", False), "仅支持已安装的 Mac 应用")
        server = Path(sys.executable).resolve()
        app = server.parents[3]
        require(app.suffix == ".app" and server == app / "Contents/Resources/server/wamx-server",
                "请将 WAMX 安装至可写目录后重试")
        require(parent == os.getppid() and parent > 1, "更新进程已失去主窗口连接")
        path = Path(filename).resolve(strict=True)
        require(path.parent == (DATA_ROOT / "updates").resolve(), "更新包位置不正确")
        # 独立进程重新拉取正式清单并验签，不信任前端传入的摘要或磁盘缓存。
        require(update.public_key() == update.UPDATE_PUBLIC_KEY, "发布客户端不接受临时公钥")
        result = update.check_for_update(force=True)
        with tempfile.TemporaryDirectory(prefix=".wamx-update-", dir=app.parent) as tmp:
            copy = Path(tmp) / path.name
            shutil.copyfile(path, copy)
            check_download(copy, version, result)
            subprocess.run(["/usr/bin/ditto", "-x", "-k", str(copy), tmp], check=True,
                           stdout=subprocess.DEVNULL, timeout=180)
            new = Path(tmp) / "WAMX.app"
            verify_app(app, new, version)
            migrate_model(app / "Contents/Resources", DATA_ROOT)
            print("READY", flush=True)
            ready = True
            for _ in range(300):
                if os.getppid() != parent:
                    break
                time.sleep(0.2)
            else:
                raise TimeoutError("等待旧版本退出超时，安装已取消")
            install(app, new)
        return 0
    except Exception as exc:
        if not ready:
            print("ERROR " + str(exc).splitlines()[0][:240], flush=True)
        print(f"应用更新失败 {exc}", file=sys.stderr, flush=True)
        return 1
