"""按已签名清单取得 WAMX 历史样本。只读版本化地址，不用于上线回读。

Actions 以 key 的单文件 path 精确恢复，再执行 fetch。仅受信工作流可在
fetch 成功后将该文件存回缓存。改 WAMX_HISTORY_GENERATION 可替换损坏的不可变键。
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from email.utils import parsedate_to_datetime
from functools import lru_cache
import hashlib
from http.client import IncompleteRead, RemoteDisconnected
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from qcmix import update
from qcmix.model_files import sha

HISTORY = Path(__file__).with_name("release_history.json")
BACKOFF = (5, 15, 30, 60, 120)
ARCH = {"windows": "x64", "mac": "arm64"}
PLATFORM = {"windows": update.PLATFORM_WINDOWS, "mac": update.PLATFORM_MACOS}


@dataclass(frozen=True)
class Package:
    version: str
    platform: str
    arch: str
    kind: str
    name: str
    size: int
    sha256: str
    commit: str
    manifest_sha256: str
    url: str

    @property
    def key(self):
        generation = os.environ.get("WAMX_HISTORY_GENERATION", "1")
        if not re.fullmatch("[1-9][0-9]{0,5}", generation):
            raise ValueError("无效缓存代次")
        return f"wamx-history-v{generation}-{self.platform}-{self.arch}-{self.version}-{self.kind}-{self.sha256}"


@lru_cache(maxsize=16)
def _verified(body, signature, public_key):
    from release_pipeline import signed_manifest
    return signed_manifest(body, signature, public_key)


def package(version, kind="program", platform="windows", manifest=None, *, public_key=update.UPDATE_PUBLIC_KEY):
    """manifest 为冻结的签名对目录。未指定时只接受项目已核验的历史版本。"""
    if platform not in ARCH or kind not in ("program", "installer") or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("未知平台、包类型或版本")
    if manifest is None:
        record = json.loads(HISTORY.read_bytes()).get(version)
        if not record:
            raise ValueError(f"未归档 {version}，请提供已冻结的清单及签名目录")
        # 按原签发格式恢复字节，避免 Windows 检出时 CRLF 改写签名输入。
        body = (json.dumps(record["manifest"], ensure_ascii=False, indent=2) + "\n").encode()
        signature = record["signature"].encode()
    else:
        body = (Path(manifest) / "manifest.json").read_bytes()
        signature = (Path(manifest) / "manifest.json.minisig").read_bytes()
    doc = _verified(body, signature, update.UPDATE_PUBLIC_KEY if manifest is None else public_key)
    build = doc["build"]
    commit = build["build_commit"]
    info = build["platforms"][platform]
    build_id = f"{version}+{commit[:12]}"
    if (doc["version"] != version or not re.fullmatch("[0-9a-f]{40}", commit)
            or build["version"] != version or build["build_id"] != build_id
            or info["build_commit"] != commit or info["build_id"] != build_id or info["dirty"] is not False
            or info["version"] != version or info["build_platform"] != {"windows": "windows-amd64", "mac": "macos-arm64"}[platform]):
        raise ValueError("历史版本与已签名构建不符")
    windows = platform == "windows"
    if kind == "program":
        name = f"wamx-program-{version}.zip" if windows else f"wamx-program-{version}-arm64.zip"
    else:
        name = f"WAMX_{version}_x64-setup.exe" if windows else f"WAMX-{version}-arm64.dmg"
    path = f"releases/stable/{version}/{name}"
    wire = "program-v2" if kind == "program" and windows and update.parse_version(version) >= (0, 9, 10) else kind
    item, = [f for f in doc["files"] if f["name"] == name]
    if (item["path"] != path or "url" in item or item["kind"] != wire or item["platform"] != PLATFORM[platform]
            or type(item["size"]) is not int or item["size"] <= 0 or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
        raise ValueError("历史文件身份或路径异常")
    return Package(version, platform, ARCH[platform], kind, name, item["size"], item["sha256"],
                   commit, hashlib.sha256(body).hexdigest(), f"{update.DEFAULT_BASE_URL}/{path}")


def verify(item, file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size != item.size or sha(file) != item.sha256:
        raise ValueError(f"{item.name} 大小或 SHA-256 不符")
    if item.kind == "program":
        name = "server/BUILD-INFO.json" if item.platform == "windows" else "WAMX.app/Contents/Resources/server/BUILD-INFO.json"
        with zipfile.ZipFile(file) as z:
            meta = json.loads(z.read(name))
        expected = "windows-amd64" if item.platform == "windows" else "macos-arm64"
        if (meta["version"] != item.version or meta["build_commit"] != item.commit or meta["dirty"] is not False
                or meta["build_platform"] != expected or meta["build_id"] != f"{item.version}+{item.commit[:12]}"):
            raise ValueError(f"{item.name} 包内版本或来源不符")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("拒绝历史文件重定向")


def _wait_after(response):
    value = response.headers.get("Retry-After", "")
    if value.isdecimal():
        return int(value)
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return 0


def _download(item, part, report, open_url, timeout, sleep):
    """仅在一次 fetch 内续传，分片绝不写入共享缓存。"""
    deadline = time.monotonic() + timeout
    etag = None
    for attempt in range(len(BACKOFF) + 1):
        wait = 0
        offset = part.stat().st_size if etag else 0
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers.update({"Range": f"bytes={offset}-", "If-Range": etag})
        request = urllib.request.Request(item.url, headers=headers)
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError(f"{item.name} 超过总时限")
        record = {"attempt": attempt + 1, "offset": offset}
        report["requests"].append(record)
        try:
            with open_url(request, timeout=min(left, 60)) as response:
                code = record["status"] = response.status
                tag = response.headers.get("ETag", "")
                if code == 206 and offset:
                    expected = f"bytes {offset}-{item.size - 1}/{item.size}"
                    if tag != etag or response.headers.get("Content-Range") != expected:
                        etag = None
                        raise ConnectionError("对象或区间变化，丢弃分片")
                elif code == 200:
                    offset = 0
                    etag = tag if re.fullmatch(r'"[^"\r\n]+"', tag) else None
                else:
                    raise ValueError(f"历史文件 HTTP 状态异常 {code}")
                length = response.headers.get("Content-Length")
                if length is not None and int(length) != item.size - offset:
                    raise ValueError("历史文件长度与清单不一致")
                with part.open("ab" if offset else "wb") as out:
                    while chunk := response.read(1024 * 1024):
                        report["bytes"] += len(chunk)
                        if time.monotonic() >= deadline:
                            raise TimeoutError("下载总时限已到")
                        if out.tell() + len(chunk) > item.size:
                            raise ValueError("历史文件超过清单长度")
                        out.write(chunk)
                    if out.tell() != item.size:
                        raise ConnectionError("历史文件传输中断")
            # 只有完整下载并通过验签清单中的摘要及身份核对才结束。
            verify(item, part)
            return
        except urllib.error.HTTPError as error:
            error.close()
            record["status"] = error.code
            if error.code == 416 and offset:
                etag = None
            elif error.code not in (408, 425, 429, 500, 502, 503, 504):
                raise
            wait = _wait_after(error)
            record["error"] = f"HTTP {error.code}"
        except urllib.error.URLError as error:
            if not isinstance(error.reason, (TimeoutError, ConnectionError, socket.gaierror)):
                raise
            record["error"] = type(error.reason).__name__
        except (TimeoutError, ConnectionError, socket.gaierror, IncompleteRead, RemoteDisconnected) as error:
            record["error"] = type(error).__name__
        if attempt == len(BACKOFF) or time.monotonic() + max(BACKOFF[attempt], wait) >= deadline:
            raise TimeoutError(f"{item.name} 无法恢复，已尝试 {attempt+1} 次，最后错误 {record['error']}")
        record["wait"] = max(BACKOFF[attempt], wait)
        sleep(record["wait"])


def _log(report):
    print(json.dumps(report, ensure_ascii=False), flush=True)


def fetch(item, root, archive=None, *, open_url=None, timeout=1200, sleep=time.sleep, log=_log):
    """每次复核，先看作业目录（含精确恢复的单文件），再查只读归档，再回源。"""
    start = time.monotonic()
    report = dict(**asdict(item), key=item.key, requests=[], bytes=0, warnings=[], save=False, ok=False)
    folder = Path(root) / item.key
    target = folder / item.name
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if folder.is_symlink() or folder.resolve().parent != Path(root).resolve():
            raise ValueError("缓存目录指向其他位置")
        if target.exists() or target.is_symlink():
            try:
                verify(item, target)
            except ValueError as error:
                report["warnings"].append(f"缓存损坏，回源重取。若共享键不可覆盖，请提高 WAMX_HISTORY_GENERATION。{error}")
            else:
                report.update(source="cache", ok=True)
                return target
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            part = Path(tmp) / "part"
            source = Path(archive) / item.commit / item.platform / item.name if archive else None
            if source and source.is_file() and not source.is_symlink():
                try:
                    shutil.copyfile(source, part)
                    verify(item, part)
                except (OSError, ValueError) as error:
                    report["warnings"].append(f"只读归档未命中 {type(error).__name__}")
                else:
                    report["source"] = "archive"
            if "source" not in report:
                report["source"] = "download"
                if open_url is None:
                    open_url = urllib.request.build_opener(_NoRedirect()).open
                _download(item, part, report, open_url, timeout, sleep)
            part.replace(target)
        report.update(save=True, ok=True)
        return target
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        report["seconds"] = round(time.monotonic() - start, 4)
        log(report)


def verify_remote(item):
    """清理前从已签名历史的固定 COS 地址完整取回一包，禁用本地归档和共享缓存。"""
    if type(item) is not Package or item != package(item.version, item.kind, item.platform):
        raise ValueError("待恢复包与已签名历史不符")
    opener = urllib.request.build_opener(_NoRedirect())

    @contextmanager
    def remote(request, timeout):
        request.add_header("Cache-Control", "no-cache")
        with opener.open(request, timeout=timeout) as response:
            if response.geturl() != item.url:
                raise ValueError("历史包回读来源改变")
            yield response

    reports = []
    with tempfile.TemporaryDirectory(prefix="wamx-restore-") as tmp:
        path = fetch(item, Path(tmp), open_url=remote, log=reports.append)
        report, = reports
        if (report["source"] != "download" or not report["ok"] or report["bytes"] < item.size
                or path.resolve() != Path(tmp).resolve() / item.key / item.name):
            raise ValueError("未能证明从 COS 完整恢复历史包")
        verify(item, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("key", "fetch"))
    parser.add_argument("version")
    parser.add_argument("kind", choices=("program", "installer"))
    parser.add_argument("--root", type=Path)
    parser.add_argument("--archive", type=Path, help="只读 dist-release 归档根")
    parser.add_argument("--platform", choices=ARCH, default="windows")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--github-output", action="store_true")
    args = parser.parse_args()
    item = package(args.version, args.kind, args.platform, args.manifest)
    root = args.root or Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "wamx-history"
    fields = dict(key=item.key, path=str(root.absolute() / item.key / item.name), sha256=item.sha256, size=item.size)
    if args.command == "fetch":
        reports = []
        try:
            fetch(item, root, args.archive, log=reports.append)
        finally:
            if reports:
                _log(reports[-1])
        fields["save"] = str(reports[-1]["save"]).lower()
    if args.github_output:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
            for key, value in fields.items():
                if "\n" in str(value) or "\r" in str(value):
                    raise ValueError("输出字段包含换行")
                print(f"{key}={value}", file=handle)
    elif args.command == "key":
        _log(fields)


if __name__ == "__main__":
    main()
