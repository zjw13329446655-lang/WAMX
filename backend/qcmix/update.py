"""更新检查（一期：检查 + 提示 + 打开下载页；不做自动替换）。

安全模型（与产品确认的口径一致）：
- 发布侧用 minisign（Ed25519）对 `manifest.json` 签名，私钥只在发布机离线保管；
- 程序内置公钥，**签名不过 → 一律不提示更新**（不看版本号、不暴露下载链接）；
- 下载链接指向对象存储（腾讯 COS），manifest 里带每个文件的 sha256/size，二期做自动替换时再校验。
- 不做代码签名（接受 SmartScreen 警告），更新包完整性靠 minisign + sha256。

网络策略（不打扰用户）：
- 启动后页面请求 `/api/update/check`，超时 **8s**；结果缓存 6h（写 `library/.update-check.json`）；
- 断网/超时/服务器异常 → 返回 `offline` / `error`，**不弹窗、不报错**，只写日志；
- 非强制版本：用户「稍后」后页面侧记 localStorage，不再提示该版本。
- **平台适配（2026-12-14）**：manifest `files[].platform` 区分 Windows 安装器与 macOS dmg，
  客户端按自身平台挑包；旧 manifest 没有 platform 时只在 Windows 上兼容（Mac 不会去打开 .exe）。
- **强制更新（2026-12-13 产品拍板）**：manifest 带 `"mandatory": true` 时页面不再提供「稍后」、每次启动都会再提示；
  一期只做「检查 + 原生提示 + 打开下载页」，没有自动替换，所以**无法真正阻止继续使用**（二期自动替换后再做硬性阻塞）。
"""
from __future__ import annotations

import json
import logging
import os
import platform
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import minisign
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
    return {
        "version": __version__,
        "channel": channel(),
        "platform": client_platform(),
        "manifest_url": manifest_url(),
        "update_disabled": _env_on("WAMX_UPDATE_DISABLE") or _env_on("WAMX_DISABLE_UPDATE"),
        "ttl": _ttl(),
    }
