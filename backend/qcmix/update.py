"""双端更新检查和程序包下载。

使用客户端内置公钥验证 stable 清单，按系统选择安装包与程序包。
程序包下载时校验长度和 SHA-256。安装时 Windows 通过独立的原生助手替换程序，
Apple Silicon Mac 通过已安装的服务再次验签、迁移离线模型并交换应用。
缺少适配的程序包时仍可使用完整安装包。应用保留任务保护和强制更新提示。
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import minisign
from .build_info import build_info as _build_info
from .utils import DATA_ROOT
from .version import CHANNEL_DEFAULT, __version__

log = logging.getLogger("qcmix.update")

#: 更新签名公钥（minisign 格式，私钥在发布机离线保管；换钥必须发新版客户端）
UPDATE_PUBLIC_KEY = """untrusted comment: minisign public key 37D9A2F1E78C8A96
RWQ32aLx54yKlkIVrRIGvhf7TMknohYGfK41/PoVriRMNyoRCPynXUjS
"""

#: 对象存储根（腾讯 COS；未备案，只能用默认域名）
DEFAULT_BASE_URL = "https://wamx-release-1556589447.cos.ap-chengdu.myqcloud.com"

MANIFEST_SCHEMA = 1
CACHE_FILE = "library/.update-check.json"
DEFAULT_TIMEOUT = 8.0
DEFAULT_TTL = 6 * 3600

#: 平台标识（manifest `files[].platform`，2026-12-14 产品拍板「单 manifest 多平台」）
#: - Windows 安装器：`WAMX_<ver>_x64-setup.exe`
#: - macOS 安装器：`WAMX-<ver>-arm64.dmg`（仅 Apple Silicon）
#: 旧版 manifest 没有 platform 字段：一律按 Windows 安装器兼容处理（Mac 客户端不会去开 .exe）。
PLATFORM_WINDOWS = "windows-x86_64"
PLATFORM_MACOS = "macos-aarch64"
PLATFORM_MACOS_INTEL = "macos-x86_64"

_lock = threading.Lock()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_on(name: str) -> bool:
    return _env(name).lower() in ("1", "true", "yes", "on")


def channel() -> str:
    return _env("WAMX_UPDATE_CHANNEL", CHANNEL_DEFAULT) or "stable"


def base_url() -> str:
    return _env("WAMX_UPDATE_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def manifest_url() -> str:
    """manifest 地址：`WAMX_UPDATE_URL` 可整体覆盖（自测/灰度用）。"""
    full = _env("WAMX_UPDATE_URL")
    if full:
        return full
    return f"{base_url()}/releases/{channel()}/manifest.json"


def signature_url() -> str:
    return _env("WAMX_UPDATE_SIG_URL") or (manifest_url() + ".minisig")


def public_key() -> str:
    return _env("WAMX_UPDATE_PUBKEY") or UPDATE_PUBLIC_KEY


def client_platform() -> str:
    """当前客户端平台标识（用于在 manifest 里挑对应平台的安装包）。

    `WAMX_UPDATE_PLATFORM` 可覆盖（自测/页面验收模拟另一平台）。
    """
    override = _env("WAMX_UPDATE_PLATFORM")
    if override:
        return override
    if sys.platform.startswith("win"):
        return PLATFORM_WINDOWS
    if sys.platform == "darwin":
        machine = (platform.machine() or "").lower()
        return PLATFORM_MACOS_INTEL if machine in ("x86_64", "i386") else PLATFORM_MACOS
    return f"{sys.platform}-{(platform.machine() or '').lower()}"


def _timeout() -> float:
    try:
        return float(_env("WAMX_UPDATE_TIMEOUT", str(DEFAULT_TIMEOUT)))
    except ValueError:
        return DEFAULT_TIMEOUT


def _ttl() -> int:
    try:
        return int(_env("WAMX_UPDATE_TTL", str(DEFAULT_TTL)))
    except ValueError:
        return DEFAULT_TTL


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# ── semver ────────────────────────────────────────────────────────────────
def parse_version(text: str) -> tuple[int, int, int] | None:
    """严格 `x.y.z`（一期不支持预发布后缀；发布脚本也会校验）。"""
    parts = str(text).strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)  # type: ignore[return-value]


# ── 缓存 ──────────────────────────────────────────────────────────────────
def _cache_path() -> Path:
    """缓存位置：默认 `<数据根>/library/.update-check.json`；`WAMX_UPDATE_CACHE_FILE` 可供测试覆盖。"""
    override = _env("WAMX_UPDATE_CACHE_FILE")
    if override:
        return Path(override)
    return DATA_ROOT / CACHE_FILE


def _read_cache() -> dict | None:
    try:
        data = json.loads(_cache_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("at"), (int, float)):
            return data
    except Exception:
        pass
    return None


def _write_cache(result: dict) -> None:
    try:
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"at": time.time(), "result": result}, ensure_ascii=False),
                        encoding="utf-8")
    except Exception as exc:  # 缓存失败不能影响主流程
        log.warning("更新检查缓存写入失败：%s", exc)


def reset_cache() -> None:
    try:
        _cache_path().unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


# ── 网络 ──────────────────────────────────────────────────────────────────
class UpdateNetError(Exception):
    """网络类失败（断网/超时/DNS）→ status=offline。"""


class UpdateHttpError(Exception):
    """HTTP 非 200 → status=error。"""


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": f"WAMX/{__version__} (update-check)",
        "Cache-Control": "no-cache",
    })
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as resp:
            # file:// 响应没有 status（Python 3.11 下为 None），本地自测允许；
            # http(s) 仍要求 200。
            status = getattr(resp, "status", None)
            if status is not None and status != 200:
                raise UpdateHttpError(f"HTTP {status}")
            return resp.read(2 * 1024 * 1024)
    except UpdateHttpError:
        raise
    except urllib.error.HTTPError as exc:
        raise UpdateHttpError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateNetError(str(exc)) from exc


# ── 主流程 ────────────────────────────────────────────────────────────────
def _empty(status: str, reason: str = "", **extra) -> dict:
    out = {
        "status": status, "reason": reason,
        "current": __version__, "channel": channel(),
        "platform": client_platform(),
        "latest": None, "notes": "", "published_at": "",
        "download_url": "", "sha256": "", "size": 0,
        "mandatory": False,
        # 应用内更新支持 Windows x64 和 Apple Silicon Mac
        "program_url": "", "program_sha256": "", "program_size": 0, "program_name": "",
        "can_self_update": False,
        "checked_at": _now_iso(), "cached": False,
    }
    out.update(extra)
    return out


def _validate_manifest(data: dict) -> tuple[dict | None, str]:
    if not isinstance(data, dict):
        return None, "manifest 不是对象"
    if data.get("schema") != MANIFEST_SCHEMA:
        return None, f"manifest schema 不支持：{data.get('schema')}"
    if str(data.get("channel", "")) != channel():
        return None, f"manifest 通道不匹配：{data.get('channel')} != {channel()}"
    latest = parse_version(str(data.get("version", "")))
    if not latest:
        return None, f"manifest 版本号不合法：{data.get('version')!r}"
    files = data.get("files")
    if not isinstance(files, list) or not files:
        return None, "manifest 缺少 files"
    return data, ""


def _pick_installer(files: list, plat: str | None = None) -> dict | None:
    """按平台挑安装包（2026-12-14 产品拍板：单 manifest 多平台）。

    - 有 `platform` 的条目只在平台相同时匹配；
    - 旧 manifest 没有 `platform`：仅 Windows 兼容（历史发布只有 .exe），
      Mac 客户端宁可「没有可用安装包」也不去打开 Windows 安装器（P0-1 修复点）。
    """
    plat = plat or client_platform()
    legacy = None
    for item in files:
        if not isinstance(item, dict) or str(item.get("kind", "")) != "installer":
            continue
        item_platform = str(item.get("platform") or "").strip()
        if item_platform:
            if item_platform == plat:
                return item
            continue
        if legacy is None:
            legacy = item
    # 无 platform 的旧条目视作 Windows 安装器（历史 manifest 里只有 Windows 包）；
    # 再用扩展名兜一层：Mac 客户端绝不会拿到 .dmg 以外的包，Windows 只认 .exe。
    if legacy is not None and plat == PLATFORM_WINDOWS:
        low = str(legacy.get("name") or legacy.get("path") or "").lower()
        if low.endswith(".exe"):
            return legacy
    return None


def _program_entry(files: list, plat: str | None = None) -> dict | None:
    """program-v2 需要 Windows 原生助手。旧客户端忽略它，自动回退到完整安装包。"""
    plat = plat or client_platform()
    legacy = None
    for item in files:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "program-v2" and item.get("platform") == plat == PLATFORM_WINDOWS:
            return item
        if item.get("kind") != "program":
            continue
        item_platform = str(item.get("platform") or "").strip()
        if item_platform:
            if item_platform == plat:
                return item
            continue
        if legacy is None:
            legacy = item
    if legacy is not None and plat == PLATFORM_WINDOWS:
        return legacy
    return None


def _abs_url(item: dict) -> str:
    raw = str(item.get("url") or item.get("path") or "")
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    return f"{base_url()}/{raw.lstrip('/')}"


def _build_result(manifest: dict) -> dict:
    latest = parse_version(manifest["version"])
    cur = parse_version(__version__)
    base = _empty("up_to_date")
    base.update({
        "latest": manifest["version"],
        "notes": str(manifest.get("notes", ""))[:2000],
        "published_at": str(manifest.get("published_at", "")),
    })
    if latest is None or cur is None:
        return _empty("error", "版本号无法比较")
    if latest <= cur:
        return base

    plat = client_platform()
    installer = _pick_installer(manifest.get("files") or [], plat)
    if not installer:
        # Mac/其他平台拿到只有 Windows 包的 manifest 时静默报错（不暴露下载链接、不打开 .exe）
        return _empty("error", f"manifest 没有适用于 {plat} 的 installer 安装包")
    url = _abs_url(installer)
    if not url:
        return _empty("error", "installer 缺少下载地址")
    base.update({
        "status": "update_available",
        "download_url": url,
        "sha256": str(installer.get("sha256", "")),
        "size": int(installer.get("size") or 0),
        # 强制更新（2026-12-13 产品拍板）：发布侧默认写 true；页面据此去掉「稍后」并每次启动都提示
        "mandatory": bool(manifest.get("mandatory", False)),
        "file_name": str(installer.get("name", "")),
        "file_platform": str(installer.get("platform") or ""),
    })
    # 老版本清单没有 Mac 程序包时继续走 DMG。
    program = _program_entry(manifest.get("files") or [], plat)
    if program:
        program_url = _abs_url(program)
        filename = str(program.get("name") or "")
        expected_name = f"wamx-program-{manifest['version']}-arm64.zip"
        if (program_url and re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", filename)
                and re.fullmatch(r"[0-9a-fA-F]{64}", str(program.get("sha256") or ""))
                and type(program.get("size")) is int and program["size"] > 0
                and (plat != PLATFORM_MACOS or filename == expected_name)):
            base.update({
                "program_url": program_url,
                "program_sha256": str(program.get("sha256", "")),
                "program_size": int(program.get("size") or 0),
                "program_name": str(program.get("name", "")),
                # 冒烟/自测（WAMX_UPDATE_PROBE=1）强制走「打开下载页」路径，便于壳层 probe 断言
                "can_self_update": (plat in (PLATFORM_WINDOWS, PLATFORM_MACOS)
                                    and not _env_on("WAMX_UPDATE_PROBE")),
            })
    return base


def check_for_update(force: bool = False) -> dict:
    """检查更新。**永不抛异常**；任何异常都映射成 offline/error（页面据此不弹窗）。"""
    if _env_on("WAMX_UPDATE_DISABLE") or _env_on("WAMX_DISABLE_UPDATE"):
        return _empty("disabled", "更新检查已通过环境变量关闭")

    with _lock:
        if not force:
            cached = _read_cache()
            # 缓存只在「同一个程序版本」内有效：升级后必须重新检查，
            # 否则升级到新版的客户端会拿旧版本缓存继续提示更新（v0.9.4 修复）。
            if (cached and (time.time() - float(cached["at"])) < _ttl()
                    and str(cached["result"].get("current", "")) == __version__):
                result = dict(cached["result"])
                result["cached"] = True
                return result
        try:
            manifest_raw = _http_get(manifest_url())
            sig_text = _http_get(signature_url()).decode("utf-8", "replace")
        except UpdateNetError as exc:
            log.info("更新检查：网络不可用（%s）", exc)
            return _empty("offline", f"网络不可用：{exc}")
        except UpdateHttpError as exc:
            log.warning("更新检查：manifest 拉取失败（%s）", exc)
            return _empty("error", f"更新服务器异常：{exc}")

        verified = minisign.verify_payload(manifest_raw, sig_text, public_key())
        if not verified["ok"]:
            log.error("更新检查：签名校验失败 —— %s", verified["reason"])
            return _empty("error", f"签名校验失败：{verified['reason']}")

        try:
            data = json.loads(manifest_raw.decode("utf-8"))
        except Exception as exc:
            log.error("更新检查：manifest JSON 解析失败（%s）", exc)
            return _empty("error", "manifest 不是合法 JSON")

        manifest, why = _validate_manifest(data)
        if manifest is None:
            log.error("更新检查：manifest 不合法 —— %s", why)
            return _empty("error", f"manifest 不合法：{why}")

        # trusted comment 里带上版本号：签名通过的 manifest 内容与注释不一致时也拒绝
        tc = verified.get("trusted_comment") or ""
        if not tc.startswith("WAMX update manifest"):
            log.error("更新检查：trusted comment 不符合约定（%r）", tc)
            return _empty("error", "签名注释不符合约定")
        if f"v{manifest['version']}" not in tc:
            log.error("更新检查：trusted comment 版本与 manifest 不一致（%r）", tc)
            return _empty("error", "签名注释与 manifest 版本不一致")

        result = _build_result(manifest)
        if result["status"] in ("update_available", "up_to_date"):
            _write_cache(result)
            log.info("更新检查：当前 %s，最新 %s（%s）", __version__, result["latest"], result["status"])
        return result


def version_info() -> dict:
    # A6b 构建溯源（2026-12-14）：build_* / model 是可加字段（旧页面/旧客户端忽略未知
    # 字段，旧字段语义不变）；数据来源与优先级见 backend/qcmix/build_info.py。
    build = _build_info()
    return {
        "version": __version__,
        "channel": channel(),
        "platform": client_platform(),
        "manifest_url": manifest_url(),
        "update_disabled": _env_on("WAMX_UPDATE_DISABLE") or _env_on("WAMX_DISABLE_UPDATE"),
        "ttl": _ttl(),
        "build_id": build["build_id"],
        "build_commit": build["build_commit"],
        "build_time": build["build_time"],
        "build_platform": build["build_platform"],
        "model": build["model"],
    }

# ── 应用内自更新下载器（2026-12-14，方案 A：程序 zip 增量替换）─────────────
# 流程：页面 -> POST /api/update/download -> 本模块后台下载并校验 sha256
#      -> 页面轮询 GET /api/update/download/status -> ready 后调壳 apply_update
#      -> 独立验签、解压、确认助手就绪 -> 等应用退出 -> 替换 WAMX.exe/server/web -> 重启。
UPDATES_DIR = "updates"
PROGRAM_CHUNK = 256 * 1024
DOWNLOAD_TIMEOUT = 30.0

_dl_lock = threading.Lock()
_dl_cancel = threading.Event()
_dl_thread: threading.Thread | None = None
_dl_state: dict = {
    "status": "idle",        # idle/downloading/verifying/ready/error/cancelled
    "version": "",
    "name": "",
    "path": "",
    "downloaded": 0,
    "total": 0,
    "percent": 0,
    "speed": 0,              # 字节/秒
    "error": "",
    "started_at": 0.0,
}


def updates_dir() -> Path:
    override = _env("WAMX_UPDATE_DOWNLOAD_DIR")
    return Path(override) if override else DATA_ROOT / UPDATES_DIR


def download_state() -> dict:
    with _dl_lock:
        return dict(_dl_state)


def cancel_download() -> dict:
    """取消与成品交付共用一把锁。取消已生效后，旧线程只能清理自己的临时文件。"""
    with _dl_lock:
        if _dl_state["status"] in ("downloading", "verifying"):
            _dl_cancel.set()
            _dl_state.update(status="cancelled", error="已取消", speed=0)
        return dict(_dl_state)


def start_download() -> dict:
    """在锁外验签，登记下载时再次核对是否已有其他请求取得任务。"""
    global _dl_thread, _dl_cancel
    with _dl_lock:
        if _dl_state["status"] in ("downloading", "verifying"):
            return dict(_dl_state)
        previous = _dl_cancel
    result = check_for_update(force=True)
    with _dl_lock:
        if previous is not _dl_cancel:
            return dict(_dl_state)
        version = str(result.get("latest") or "")
        _dl_state.update(status="idle", version=version, name="", path="", downloaded=0,
                         total=0, percent=0, speed=0, error="", started_at=0.0)
        if result.get("status") != "update_available":
            _dl_state.update(status="error", version="", error=f"当前没有可用更新（{result.get('status')}）")
        elif not result.get("can_self_update") or not result.get("program_url"):
            _dl_state.update(status="error", error="当前平台/版本不支持应用内更新，请使用下载页")
        else:
            name = str(result.get("program_name") or f"wamx-program-{version}.zip")
            size = int(result.get("program_size") or 0)
            _dl_cancel = threading.Event()
            _dl_state.update(status="downloading", name=name, total=size, started_at=time.time())
            _dl_thread = threading.Thread(
                target=_download_worker,
                args=(version, str(result["program_url"]), str(result.get("program_sha256") or ""),
                      size, name, _dl_cancel),
                daemon=True, name="wamx-update-download",
            )
            try:
                _dl_thread.start()
            except RuntimeError:
                _dl_state.update(status="error", error="无法启动下载线程")
                raise
            log.info("更新下载已开始：v%s（%s）", version, name)
        return dict(_dl_state)


def _set_state(*, cancel: threading.Event, **kw) -> None:
    with _dl_lock:
        if cancel is _dl_cancel and not cancel.is_set():
            _dl_state.update(kw)


def _download_worker(version: str, url: str, sha256: str, size: int, name: str,
                     cancel: threading.Event) -> None:
    import hashlib
    import uuid

    target_dir = updates_dir()
    part = target_dir / f"{name}.{uuid.uuid4().hex}.part"
    final = target_dir / name
    def discard_part():
        try:
            part.unlink(missing_ok=True)
        except OSError:
            log.warning("更新下载：临时文件未能清除")

    try:
        if cancel.is_set():
            raise _DownloadCancelled()
        target_dir.mkdir(parents=True, exist_ok=True)
        url = url.replace("\\", "/")
        if not (url.startswith("http://") or url.startswith("https://") or url.startswith("file://")):
            raise UpdateNetError("下载地址不是 http(s)/file")
        log.info("更新下载：%s -> %s", url, final)
        req = urllib.request.Request(url, headers={"User-Agent": f"WAMX/{__version__} (update-download)"})
        digest = hashlib.sha256()
        downloaded = 0
        started = time.time()
        last_emit = 0.0
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp, part.open("wb") as fh:
            status = getattr(resp, "status", None)
            if status is not None and status != 200:
                raise UpdateHttpError(f"HTTP {status}")
            if size <= 0:
                try:
                    size = int(resp.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    size = 0
                _set_state(cancel=cancel, total=size)
            while True:
                if cancel.is_set():
                    raise _DownloadCancelled()
                chunk = resp.read(PROGRAM_CHUNK)
                if not chunk:
                    break
                fh.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)
                if size > 0 and downloaded > size:
                    raise _DownloadVerifyError("更新包超出声明大小")
                now = time.time()
                if now - last_emit >= 0.25:
                    last_emit = now
                    elapsed = max(now - started, 0.001)
                    _set_state(
                        cancel=cancel, downloaded=downloaded,
                        percent=int(downloaded * 100 / size) if size > 0 else 0,
                        speed=int(downloaded / elapsed),
                    )
        _set_state(cancel=cancel, status="verifying", downloaded=downloaded,
                   percent=100 if size > 0 and downloaded >= size else (
                       int(downloaded * 100 / size) if size > 0 else 0))
        if size > 0 and downloaded != size:
            raise UpdateNetError(f"文件大小不符：{downloaded} != {size}")
        actual = digest.hexdigest()
        if not sha256 or actual.lower() != sha256.lower():
            raise _DownloadVerifyError("sha256 校验失败（更新包可能被篡改或下载不完整）")
        # 文件替换与 ready 对外同时生效。不能让取消在二者之间取得成功回执。
        with _dl_lock:
            if cancel is not _dl_cancel or cancel.is_set():
                raise _DownloadCancelled()
            part.replace(final)
            _dl_state.update(status="ready", path=str(final), percent=100, downloaded=downloaded,
                             speed=0, error="")
        # 在新任务登记前清理旧包，防止迟到的清理误删后续成品。
        try:
            for old in target_dir.glob("wamx-program-*.zip"):
                try:
                    with _dl_lock:
                        if cancel is not _dl_cancel:
                            break
                        if old.resolve() != final.resolve():
                            old.unlink()
                except OSError:
                    pass
        except OSError:
            log.warning("更新下载：无法枚举旧包")
        log.info("更新下载完成并校验通过：%s（%s 字节）", final, downloaded)
    except _DownloadCancelled:
        discard_part()
        log.info("更新下载已取消")
    except _DownloadVerifyError as exc:
        discard_part()
        _set_state(cancel=cancel, status="error", error=str(exc), speed=0)
        log.error("更新下载校验失败：%s", exc)
    except (UpdateNetError, UpdateHttpError, TimeoutError, OSError) as exc:
        discard_part()
        _set_state(cancel=cancel, status="error", error=f"下载失败：{exc}", speed=0)
        log.warning("更新下载失败：%s", exc)
    except Exception as exc:  # 兜底：下载失败不能让 sidecar 挂
        discard_part()
        _set_state(cancel=cancel, status="error", error=f"下载异常：{exc}", speed=0)
        log.exception("更新下载异常")


class _DownloadCancelled(Exception):
    pass


class _DownloadVerifyError(Exception):
    pass
