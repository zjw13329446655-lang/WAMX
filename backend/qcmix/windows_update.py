"""Windows 安装预检。只用已安装的服务验签并展开同卷暂存目录，不启动用户库。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import sys
import zipfile

from . import update
from .utils import DATA_ROOT

REQUIRED = {"WAMX.exe", "server/wamx-server.exe", "server/BUILD-INFO.json", "web/index.html"}


def require(ok: bool, message: str):
    if not ok:
        raise ValueError(message)


def prepare(archive: Path, target: Path, version: str, result: dict):
    require(result.get("status") == "update_available" and result.get("latest") == version
            and result.get("platform") == update.PLATFORM_WINDOWS and result.get("can_self_update")
            and result.get("program_name") == archive.name == f"wamx-program-{version}.zip",
            "更新清单已变化或验签失败，请重新检查更新")
    # 同一个文件句柄先验证再展开，避免在校验与读取之间重新选中另一个 ZIP。
    with archive.open("rb") as stream:
        require(os.fstat(stream.fileno()).st_size == result["program_size"]
                and hashlib.file_digest(stream, "sha256").hexdigest() == result["program_sha256"],
                "更新包完整性校验失败，请重新下载")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            entries = z.infolist()
            seen = set()
            for item in entries:
                name = item.filename
                parts = name.split("/")
                # Windows 的 ZipInfo 会把反斜杠改成正斜杠，两端都要核对原始条目名。
                require(item.orig_filename == name
                        and (name == "WAMX.exe" or (len(parts) > 1 and parts[0] in ("web", "server")))
                        and all(p not in ("", ".", "..") and p.rstrip(" .") == p
                                and not PureWindowsPath(p).is_reserved() for p in parts)
                        and not any(c in name for c in '\\:*?"<>|')
                        and not stat.S_ISLNK(item.external_attr >> 16)
                        and name.casefold() not in seen, "更新包存在非法路径或重复文件")
                seen.add(name.casefold())
            require(REQUIRED <= set(z.namelist()), "更新包缺少必要文件")
            build = json.loads(z.read("server/BUILD-INFO.json"))
            require(build.get("version") == version and build.get("build_platform") == "windows-amd64"
                    and build.get("dirty") is False
                    and build.get("build_id") == version + "+" + build["build_commit"][:12],
                    "程序包构建信息与目标版本不符")
            require(shutil.disk_usage(target.parent).free > sum(x.file_size for x in entries),
                    "安装盘可用空间不足")
            target.mkdir()
            for item in entries:
                dest = target / item.filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
    return build["build_id"]


def main(version: str, filename: str, session: str) -> int:
    folder = Path(session).resolve(strict=True)
    root = Path(sys.executable).resolve().parents[1]
    if not (sys.platform == "win32" and getattr(sys, "frozen", False)
            and folder.parent == root and folder.name.startswith(".wamx-update-")):
        return 1
    try:
        archive = Path(filename).resolve(strict=True)
        require(archive.parent == (DATA_ROOT / "updates").resolve(), "更新包位置不正确")
        require(update.public_key() == update.UPDATE_PUBLIC_KEY, "正式程序不接受临时公钥")
        # 不信任来自页面的校验值或磁盘提示缓存。
        result = update.check_for_update(force=True)
        prepare(archive, folder / "new", version, result)
        return 0
    except Exception as error:
        (folder / "error.txt").write_text(str(error)[:500], encoding="utf-8")
        return 1
