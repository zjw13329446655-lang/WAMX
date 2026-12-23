"""单条成片的本地交换包。只接受剪辑记录中已核实的源文件，始终流式读写。"""
from __future__ import annotations

import errno
import json
import os
import stat
import tempfile
import uuid
import zipfile
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .assets import IMAGE_EXTS
from .library import VIDEO_EXTS
from .music import AUDIO_EXTS

CHUNK = 1024 * 1024
CONTENT = "content.otio"
EXTENSIONS = {"video": VIDEO_EXTS, "audio": AUDIO_EXTS, "image": IMAGE_EXTS}


def _check_cancel(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise InterruptedError("已取消打包")


def check_local(path: Path) -> None:
    """原片和目标目录都禁止链接及 Windows 目录联接，不能先 resolve 再检查。"""
    if (not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\")
            or path.anchor == "//"):
        raise ValueError("工程仅支持本机绝对路径")
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if (stat.S_ISLNK(info.st_mode)
                or os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("工程路径不支持符号链接或重解析点")


@dataclass(frozen=True)
class _Media:
    path: Path
    size: int
    mtime_ns: int
    file_id: tuple[int, int]
    material_id: str
    url: str

    def check(self, info: os.stat_result) -> None:
        if (not stat.S_ISREG(info.st_mode) or info.st_size != self.size or self.size <= 0
                or info.st_mtime_ns != self.mtime_ns
                or (info.st_ino and (info.st_dev, info.st_ino) != self.file_id)):
            raise ValueError("素材在出片后发生变化，请核对原文件")

    @contextmanager
    def reader(self):
        try:
            check_local(self.path)
            self.check(self.path.stat())
            with self.path.open("rb") as src:
                self.check(os.fstat(src.fileno()))
                yield src
                self.check(os.fstat(src.fileno()))
            check_local(self.path)
            self.check(self.path.stat())
        except InterruptedError:
            raise
        except OSError as exc:
            # 写入 ZIP 时的磁盘错误由上层区分。不要将原文件路径带出接口。
            if exc.errno in (errno.ENOSPC, errno.EFBIG):
                raise
            raise ValueError("工程素材不可读，请检查文件位置和访问权限") from None


class Bundle:
    """一个实例仅对应一个 Timeline，媒体表不跨工程复用。"""

    def __init__(self):
        self._media: dict[tuple, _Media] = {}

    def reference(self, source: dict) -> tuple[str, str]:
        try:
            path = Path(source["path"])
            ext = path.suffix.lower()
            if ext not in EXTENSIONS.get(source["kind"], ()):
                raise ValueError("素材文件扩展名与类型不匹配或不受支持")
            check_local(path)
            info = path.stat()
            file_id = info.st_dev, info.st_ino
            if source.get("file_id") is not None and tuple(source["file_id"]) != file_id:
                raise ValueError("同名素材已更换，请核对原文件")
            key = file_id if info.st_ino else (path,)
            existing = self._media.get(key)
            if existing:
                existing.check(info)
                if (source["size"], source["mtime_ns"]) != (existing.size, existing.mtime_ns):
                    raise ValueError("同一素材存在多个文件版本")
                return existing.material_id, existing.url
            material_id = str(uuid.uuid4())
            media = _Media(path, source["size"], source["mtime_ns"], file_id, material_id,
                           f"media/{material_id}{ext}")
            with media.reader() as src:
                if not src.read(1):
                    raise ValueError("工程素材为空")
            self._media[key] = media
            return material_id, media.url
        except (KeyError, TypeError, OSError):
            raise ValueError("素材信息不完整或文件无法读取") from None

    def _manifest(self, content: dict) -> bytes:
        allowed = {m.url for m in self._media.values()}
        referenced = set()
        try:
            for track in content["tracks"]["children"]:
                for clip in track["children"]:
                    ref = clip.get("media_reference") or {}
                    url = ref.get("target_url")
                    if url is not None:
                        if url not in allowed:
                            raise ValueError("工程引用了未授权的媒体路径")
                        referenced.add(url)
            if not allowed or referenced != allowed or len(allowed) != len(self._media):
                raise ValueError("工程媒体与实际引用不一致")
            return json.dumps(content, ensure_ascii=False, separators=(",", ":"),
                              allow_nan=False).encode("utf-8")
        except (KeyError, TypeError, AttributeError, UnicodeError):
            raise ValueError("工程时间线结构不完整") from None

    def estimate(self, content: dict) -> int:
        # ZIP_STORED，清单+文件大小，预留文件头、中央目录、ZIP64 和尾部空间。
        return (len(self._manifest(content)) + sum(m.size for m in self._media.values())
                + 512 * (len(self._media) + 1) + 4096)

    def _archive(self, stream, manifest: bytes, cancelled: Callable[[], bool]) -> None:
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            archive.writestr(CONTENT, manifest)
            for media in self._media.values():
                _check_cancel(cancelled)
                info = zipfile.ZipInfo(media.url)
                info.file_size = media.size
                with media.reader() as src, archive.open(info, "w") as target:
                    remaining = media.size
                    while remaining:
                        _check_cancel(cancelled)
                        chunk = src.read(min(CHUNK, remaining))
                        if not chunk:
                            raise ValueError("打包时源素材被截断")
                        target.write(chunk)
                        remaining -= len(chunk)
        stream.flush()
        os.fsync(stream.fileno())
        _check_cancel(cancelled)
        # 通过同一文件句柄重读目录，按块读到 EOF 触发 zipfile 的 CRC 校验。
        expected = {CONTENT: len(manifest), **{m.url: m.size for m in self._media.values()}}
        with zipfile.ZipFile(stream) as archive:
            entries = archive.infolist()
            if len(entries) != len(expected) or {e.filename: e.file_size for e in entries} != expected:
                raise ValueError("工程 ZIP 目录与媒体清单不符")
            if archive.read(CONTENT) != manifest:
                raise ValueError("工程时间线写入不完整")
            for media in self._media.values():
                with archive.open(media.url) as src:
                    while True:
                        _check_cancel(cancelled)
                        if not src.read(CHUNK):
                            break

    def write(self, content: dict, dest: Path, cancelled: Callable[[], bool]) -> None:
        """同一目录内写临时文件，校验通过后一次发布，既有包绝不覆盖。"""
        _check_cancel(cancelled)
        manifest = self._manifest(content)
        tmp = None
        try:
            check_local(dest.parent)
            if dest.suffix != ".otioz" or dest.exists() or dest.is_symlink():
                raise ValueError("工程文件名无效或已存在")
            with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".part", delete=False) as stream:
                tmp = Path(stream.name)
                self._archive(stream, manifest, cancelled)
            _check_cancel(cancelled)
            if os.name == "nt":
                # Windows rename 遇到已存在的目标会失败。
                tmp.rename(dest)
                tmp = None
            else:
                # POSIX rename 会覆盖；硬链接原子占据最终名称，无需再复制媒体。
                os.link(tmp, dest)
        except InterruptedError:
            raise
        except FileExistsError:
            raise ValueError("工程包已存在，未覆盖") from None
        except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError):
            raise ValueError("工程包完整性校验失败") from None
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise ValueError("工程包所在磁盘空间不足") from None
            if exc.errno == errno.EFBIG:
                raise ValueError("工程包超出该磁盘支持的单文件大小") from None
            raise ValueError("工程写入失败，请检查磁盘、路径长度和目录权限") from None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    raise ValueError("无法移除本次打包的临时文件，请检查目录权限") from None
