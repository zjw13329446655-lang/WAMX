"""W3 热更新一期 · 后端核心验收（纯 Python，不需要 Playwright / 真机）。

覆盖：
A) Ed25519 移植版（RFC 8032 向量 + minisign 往返/篡改/key id）
B) 发布工具（tools/wamx_update_release.py：产物 → manifest + 签名 → 自校验；sha256/结构）
C) 后端检查（backend/qcmix/update.py，本地 HTTP 服务模拟对象存储）：
   update_available / up_to_date / offline / 坏签名 / 通道不匹配 / 版本号非法 / 缺 installer /
   trusted comment 不符 / 缓存命中与 force 绕过 / 环境变量关闭 /
   **平台适配**（2026-12-14：manifest files[].platform 单 manifest 多平台、按平台挑 installer、旧 manifest Mac 不拿 .exe）
D) API 层（FastAPI TestClient：/api/version、/api/update/check）
E) 版本口径（backend/qcmix/version.py ↔ tauri.conf.json ↔ pyproject.toml 一致）

用法：.venv/bin/python work/audit/verify_update_core.py
不碰真实 library / 8765：缓存文件用 WAMX_UPDATE_CACHE_FILE 指到 work/.cache/w3u/。
"""
from __future__ import annotations

import hashlib
import http.server
import re
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import _ed25519 as ed  # noqa: E402
from qcmix import minisign, update  # noqa: E402
from qcmix.version import __version__ as CODE_VERSION  # noqa: E402

CACHE = ROOT / "work" / ".cache" / "w3u"
RESULTS: list[tuple[bool, str, str]] = []


def bumped(step: int = 1) -> str:
    """当前版本往后 step 个 patch（验收脚本不写死 0.9.x，版本升级不用改断言）。"""
    major, minor, patch = (int(x) for x in CODE_VERSION.split("."))
    return f"{major}.{minor}.{patch + step}"


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


# ── A. Ed25519 / minisign ────────────────────────────────────────────────
def test_ed25519() -> None:
    print("[A] Ed25519 / minisign 格式")
    sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555f"
                        "b8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    check("RFC 8032 向量：公钥", ed.publickey(sk) == pk)
    check("RFC 8032 向量：签名", ed.signature(b"", sk, pk) == sig)
    check("RFC 8032 向量：验签", ed.checkvalid(sig, b"", pk))

    seed = os.urandom(32)
    key_id = os.urandom(8)
    pub = ed.publickey(seed)
    pub_text = minisign.encode_public_key(pub, key_id)
    msg = b'{"schema":1,"version":"0.9.1"}'
    text = minisign.sign_payload(msg, seed, pub, key_id, "WAMX update manifest v0.9.1 (stable)")
    ok = minisign.verify_payload(msg, text, pub_text)
    check("minisign 往返：签名通过", ok["ok"], ok["reason"])
    check("minisign：trusted comment 解析", ok["trusted_comment"] == "WAMX update manifest v0.9.1 (stable)",
          ok.get("trusted_comment", ""))

    lines = text.strip().splitlines()
    bad = list(lines); bad[1] = _tamper_b64(bad[1])
    r = minisign.verify_payload(msg, "\n".join(bad) + "\n", pub_text)
    check("篡改签名被拒", (not r["ok"]) and "无效" in r["reason"], r["reason"])

    r = minisign.verify_payload(msg + b"x", text, pub_text)
    check("篡改内容被拒", not r["ok"], r["reason"])

    badc = list(lines); badc[2] = "trusted comment: WAMX update manifest v9.9.9 (stable)"
    r = minisign.verify_payload(msg, "\n".join(badc) + "\n", pub_text)
    check("篡改 trusted comment 被拒", (not r["ok"]) and "全局签名" in r["reason"], r["reason"])

    r = minisign.verify_payload(msg, "\n".join(lines[:2]) + "\n", pub_text)
    check("缺少 trusted comment/全局签名被拒", not r["ok"], r["reason"])

    other_seed = os.urandom(32)
    other_pub = ed.publickey(other_seed)
    r = minisign.verify_payload(msg, text, minisign.encode_public_key(other_pub, key_id))
    check("换一把公钥（同 key id）被拒", (not r["ok"]) and "无效" in r["reason"], r["reason"])

    r = minisign.verify_payload(msg, text, minisign.encode_public_key(pub, os.urandom(8)))
    check("key id 不匹配被拒", (not r["ok"]) and "key id" in r["reason"], r["reason"])

    r = minisign.verify_payload(msg, "untrusted comment: x\nAAAA\n", pub_text)
    check("非法签名文件被拒（不抛异常）", not r["ok"], r["reason"])

    # 内置生产公钥：能被解析、key id 与代码里写的一致；开发机上若存在私钥文件，核对是否同一对
    parsed = minisign.parse_public_key(update.UPDATE_PUBLIC_KEY)
    check("内置生产公钥可解析（minisign Ed）", len(parsed["public_key"]) == 32
          and parsed["key_id"].hex().upper() == "37D9A2F1E78C8A96", parsed["key_id"].hex().upper())
    dev_key = ROOT / "work" / ".keys" / "wamx-update-secret.json"
    if dev_key.is_file():
        dk = json.loads(dev_key.read_text())
        check("开发机私钥与内置公钥匹配（同一对密钥）",
              dk["public_key"].lower() == parsed["public_key"].hex()
              and dk["key_id"].lower() == parsed["key_id"].hex())



def _tamper_b64(line: str) -> str:
    """把 base64 行解码后翻转签名首字节再编码（保持合法格式，只让签名本身错）。"""
    import base64
    raw = bytearray(base64.b64decode(line.strip()))
    raw[10] ^= 0x01  # "Ed"(2) + key_id(8) 之后的第一签名字节
    return base64.b64encode(bytes(raw)).decode("ascii")


# ── B. 发布工具 ──────────────────────────────────────────────────────────
def test_release_tool(tmp: Path) -> dict:
    print("[B] 发布工具：产物 → manifest + 签名（含双平台）")
    work = tmp / "tool"
    art = work / "artifacts"
    art.mkdir(parents=True)
    (art / "WAMX_0.9.1_x64-setup.exe").write_bytes(b"installer-bytes" * 100)
    (art / "WAMX-0.9.1-arm64.dmg").write_bytes(b"dmg-bytes" * 80)
    (art / "WAMX-0.9.1-arm64.zip").write_bytes(b"mac-zip-bytes" * 40)
    (art / "wamx-program-0.9.1.zip").write_bytes(b"program-bytes" * 50)

    key = work / "k.json"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_key.py"), "gen",
                        "--out", str(key)], capture_output=True, text=True)
    check("keygen 生成密钥对", r.returncode == 0 and key.is_file(), r.stderr[-200:])
    key_data = json.loads(key.read_text())
    pub_text = minisign.encode_public_key(bytes.fromhex(key_data["public_key"]),
                                          bytes.fromhex(key_data["key_id"]))

    out = work / "out"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
                        "--artifacts", str(art), "--version", "0.9.1", "--channel", "stable",
                        "--notes", "首个公测版：玻璃强度 + 更新检查",
                        "--key", str(key), "--out", str(out),
                        "--allow-version-mismatch"], capture_output=True, text=True)
    check("release build 退出码 0（双平台）", r.returncode == 0, (r.stderr or r.stdout)[-300:])
    mpath = out / "releases" / "stable" / "manifest.json"
    spath = out / "releases" / "stable" / "manifest.json.minisig"
    check("生成 manifest.json + .minisig", mpath.is_file() and spath.is_file())
    body = mpath.read_bytes()
    manifest = json.loads(body)
    check("manifest schema/channel/version",
          manifest["schema"] == 1 and manifest["channel"] == "stable" and manifest["version"] == "0.9.1",
          json.dumps({k: manifest[k] for k in ("schema", "channel", "version")}, ensure_ascii=False))
    check("manifest 默认带 mandatory=true（2026-12-13 产品拍板强制更新）",
          manifest.get("mandatory") is True, str(manifest.get("mandatory")))
    entries = {(f["kind"], f.get("platform", "")): f for f in manifest["files"]}
    check("files 识别 4 类产物（installer×2 平台 + program + package）",
          set(entries) == {("installer", "windows-x86_64"), ("installer", "macos-aarch64"),
                           ("program-v2", "windows-x86_64"), ("package", "macos-aarch64")},
          str(sorted(entries)))
    check("每条 files 都带 platform（单 manifest 多平台）",
          all(f.get("platform") for f in manifest["files"]),
          json.dumps([(f["kind"], f.get("platform")) for f in manifest["files"]], ensure_ascii=False))
    win = entries[("installer", "windows-x86_64")]
    mac = entries[("installer", "macos-aarch64")]
    check("Windows installer sha256 正确",
          win["sha256"] == hashlib.sha256((art / "WAMX_0.9.1_x64-setup.exe").read_bytes()).hexdigest())
    check("macOS dmg sha256 正确",
          mac["sha256"] == hashlib.sha256((art / "WAMX-0.9.1-arm64.dmg").read_bytes()).hexdigest())
    check("path 指向 releases/{channel}/{version}/",
          win["path"] == "releases/stable/0.9.1/WAMX_0.9.1_x64-setup.exe"
          and mac["path"] == "releases/stable/0.9.1/WAMX-0.9.1-arm64.dmg",
          f'{win["path"]} / {mac["path"]}')
    v = minisign.verify_payload(body, spath.read_text(), pub_text)
    check("签名可被校验（用发布密钥）", v["ok"], v["reason"])
    check("trusted comment = WAMX update manifest v0.9.1 (stable)",
          v.get("trusted_comment") == "WAMX update manifest v0.9.1 (stable)", v.get("trusted_comment", ""))
    check("产物按 COS 结构落盘（Windows + Mac）",
          (out / "releases" / "stable" / "0.9.1" / "WAMX_0.9.1_x64-setup.exe").is_file()
          and (out / "releases" / "stable" / "0.9.1" / "WAMX-0.9.1-arm64.dmg").is_file())
    check("生成 UPLOAD.md + public-key.txt",
          (out / "UPLOAD.md").is_file() and (out / "public-key.txt").is_file())
    check("UPLOAD.md 标注覆盖平台",
          "windows-x86_64" in (out / "UPLOAD.md").read_text(encoding="utf-8")
          and "macos-aarch64" in (out / "UPLOAD.md").read_text(encoding="utf-8"))

    # 版本不一致时拒绝（不加 --allow-version-mismatch）
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
                        "--artifacts", str(art), "--version", bumped(1), "--key", str(key),
                        "--out", str(work / "out2")], capture_output=True, text=True)
    check("版本与 version.py 不一致时拒绝发布", r.returncode != 0 and "版本不一致" in r.stdout, r.stdout[-120:])

    # 双平台发布是默认口径：只给 Windows 包应被拒（防止再发出「Mac 拿到 exe」的 manifest）
    win_only = work / "win-only"
    win_only.mkdir()
    (win_only / "WAMX_0.9.1_x64-setup.exe").write_bytes(b"installer-bytes" * 100)
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
                        "--artifacts", str(win_only), "--version", "0.9.1", "--key", str(key),
                        "--out", str(work / "out-winonly"), "--allow-version-mismatch"],
                       capture_output=True, text=True)
    check("只给 Windows 包：默认拒绝（要求双平台）",
          r.returncode != 0 and "缺少平台安装包" in r.stdout and "macos-aarch64" in r.stdout,
          (r.stdout or r.stderr)[-160:])
    # 显式放宽才允许单平台发布（历史 Windows-only 版本可复现）
    out_w = work / "out-winonly-ok"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
                        "--artifacts", str(win_only), "--version", "0.9.1", "--key", str(key),
                        "--out", str(out_w), "--allow-version-mismatch", "--allow-missing-platform"],
                       capture_output=True, text=True)
    mw = json.loads((out_w / "releases" / "stable" / "manifest.json").read_text())
    check("--allow-missing-platform 放行单平台发布",
          r.returncode == 0 and [f.get("platform") for f in mw["files"]] == ["windows-x86_64"],
          (r.stderr or r.stdout)[-160:])

    # --no-mandatory：单个版本可放宽为「可选更新」
    out3 = work / "out3"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
                        "--artifacts", str(art), "--version", "0.9.1", "--channel", "stable",
                        "--notes", "可选更新验证", "--no-mandatory", "--allow-version-mismatch",
                        "--key", str(key), "--out", str(out3)], capture_output=True, text=True)
    m3 = json.loads((out3 / "releases" / "stable" / "manifest.json").read_text())
    check("--no-mandatory 生成可选更新（mandatory=false）",
          r.returncode == 0 and m3.get("mandatory") is False,
          (r.stderr or r.stdout)[-200:] + " " + str(m3.get("mandatory")))
    return {"key": key, "pub": pub_text, "out": out}


# ── C. 后端检查（本地 HTTP 模拟对象存储）──────────────────────────────────
class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):  # 安静
        pass


def serve(directory: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a, **k: _Handler(*a, directory=str(directory), **k))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def write_signed_manifest(root: Path, key: Path, manifest: dict, trusted: str,
                          tamper_sig: bool = False, dir_channel: str | None = None) -> None:
    """按 COS 布局写 manifest + 签名（可选故意写坏签名 / 写到指定目录以模拟通道不匹配）。"""
    body = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    data = json.loads(key.read_text())
    sig = minisign.sign_payload(body, bytes.fromhex(data["secret_key"]),
                                bytes.fromhex(data["public_key"]),
                                bytes.fromhex(data["key_id"]), trusted)
    if tamper_sig:
        lines = sig.strip().splitlines()
        lines[1] = _tamper_b64(lines[1])
        sig = "\n".join(lines) + "\n"
    ch = dir_channel or manifest["channel"]
    d = root / "releases" / ch
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_bytes(body)
    (d / "manifest.json.minisig").write_text(sig, encoding="utf-8")


def manifest_for(version: str, channel: str = "stable", **over) -> dict:
    m = {
        "schema": 1, "channel": channel, "version": version,
        "published_at": "2026-12-13T10:00:00+08:00", "notes": "测试版本说明",
        "min_supported": "0.1.0",
        "files": [{"kind": "installer", "name": f"WAMX_{version}_x64-setup.exe",
                   "size": 1234, "sha256": "a" * 64,
                   "path": f"releases/{channel}/{version}/WAMX_{version}_x64-setup.exe"}],
    }
    m.update(over)
    return m


PLATFORM_WIN = "windows-x86_64"
PLATFORM_MAC = "macos-aarch64"


def manifest_multi(version: str, channel: str = "stable", **over) -> dict:
    """平台适配（2026-12-14）：双平台 installer 的 manifest。"""
    m = manifest_for(version, channel, **over)
    m["files"] = [
        {"kind": "installer", "platform": PLATFORM_WIN, "name": f"WAMX_{version}_x64-setup.exe",
         "size": 1234, "sha256": "a" * 64,
         "path": f"releases/{channel}/{version}/WAMX_{version}_x64-setup.exe"},
        {"kind": "installer", "platform": PLATFORM_MAC, "name": f"WAMX-{version}-arm64.dmg",
         "size": 5678, "sha256": "c" * 64,
         "path": f"releases/{channel}/{version}/WAMX-{version}-arm64.dmg"},
        {"kind": "program", "platform": PLATFORM_WIN, "name": f"wamx-program-{version}.zip",
         "size": 4321, "sha256": "d" * 64,
         "path": f"releases/{channel}/{version}/wamx-program-{version}.zip"},
    ]
    return m


def test_update_module(tmp: Path, pub_text: str, key: Path) -> None:
    print("[C] 后端检查（本地 HTTP 模拟对象存储）")
    root = tmp / "cos"
    root.mkdir()
    cache_file = tmp / "cache.json"
    env_backup = dict(os.environ)
    try:
        os.environ["WAMX_UPDATE_PUBKEY"] = pub_text
        os.environ["WAMX_UPDATE_CACHE_FILE"] = str(cache_file)
        os.environ["WAMX_UPDATE_TTL"] = "3600"
        os.environ["WAMX_UPDATE_TIMEOUT"] = "2"
        # 老用例（C1–C13）都基于「旧 manifest 无 platform」的 Windows 口径；平台用例在 C14 单独切
        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_WIN
        os.environ.pop("WAMX_UPDATE_DISABLE", None)
        os.environ.pop("WAMX_UPDATE_URL", None)

        srv, port = serve(root)
        base = f"http://127.0.0.1:{port}"
        os.environ["WAMX_UPDATE_BASE_URL"] = base
        os.environ["WAMX_UPDATE_URL"] = base + "/releases/stable/manifest.json"
        os.environ["WAMX_UPDATE_SIG_URL"] = base + "/releases/stable/manifest.json.minisig"

        # C1 有新版
        v1 = bumped(1)
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        write_signed_manifest(root, key, manifest_for(v1), f"WAMX update manifest v{v1} (stable)")
        r = update.check_for_update(force=True)
        check("有新版：status=update_available", r["status"] == "update_available", r["status"])
        check("有新版：current/latest", r["current"] == CODE_VERSION and r["latest"] == v1,
              f'{r["current"]}→{r["latest"]}')
        check("有新版：download_url 指向 installer",
              r["download_url"] == base + f"/releases/stable/{v1}/WAMX_{v1}_x64-setup.exe",
              r["download_url"])
        check("有新版：带 sha256/size/notes", r["sha256"] == "a" * 64 and r["size"] == 1234 and r["notes"],
              f'{r["sha256"][:8]} {r["size"]} {r["notes"]!r}')
        check("有新版：manifest 未写 mandatory 时默认非强制", r["mandatory"] is False,
              str(r.get("mandatory")))

        # C1b 强制更新标记（2026-12-13 产品拍板）
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        m = manifest_for(v1, mandatory=True)
        write_signed_manifest(root, key, m, f"WAMX update manifest v{v1} (stable)")
        r = update.check_for_update(force=True)
        check("强制更新：mandatory=true 透传给页面", r["mandatory"] is True, str(r.get("mandatory")))
        r = update.check_for_update()
        check("强制更新：缓存结果也带 mandatory", r["cached"] is True and r["mandatory"] is True,
              f'cached={r.get("cached")} mandatory={r.get("mandatory")}')

        # C2 缓存命中 / force 绕过
        r2 = update.check_for_update()
        check("缓存命中（cached=True）", r2["status"] == "update_available" and r2["cached"] is True,
              str(r2.get("cached")))
        check("缓存文件已落盘", cache_file.is_file())
        v3 = bumped(3)
        write_signed_manifest(root, key, manifest_for(v3), f"WAMX update manifest v{v3} (stable)")
        r3 = update.check_for_update()  # TTL 内仍读缓存
        check("TTL 内仍返回缓存版本", r3["latest"] == v1, r3["latest"])
        r4 = update.check_for_update(force=True)
        check("force=1 绕过缓存拿到新版本", r4["latest"] == v3 and r4["cached"] is False,
              f'{r4["latest"]} cached={r4["cached"]}')

        # C2b 缓存只在同版本内有效（v0.9.4：升级后不沿用旧版本缓存，避免升级后仍误弹更新）
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        stale = {"at": time.time(), "result": {
            "status": "update_available", "current": "0.9.2", "channel": "stable",
            "latest": "9.9.9", "notes": "", "published_at": "", "download_url": "http://x/y.exe",
            "sha256": "", "size": 0, "mandatory": False, "reason": "",
            "checked_at": "2026-01-01T00:00:00+08:00",
        }}
        cache_file.write_text(json.dumps(stale, ensure_ascii=False), encoding="utf-8")
        r = update.check_for_update()  # 非 force：旧版本缓存必须忽略并重新检查
        check("缓存按版本失效：旧版本缓存被忽略（cached=False）", r["cached"] is False, str(r.get("cached")))
        check("缓存按版本失效：不沿用旧 latest", r["latest"] != "9.9.9", str(r.get("latest")))

        # C3 无更新
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        write_signed_manifest(root, key, manifest_for(CODE_VERSION),
                              f"WAMX update manifest v{CODE_VERSION} (stable)")
        r = update.check_for_update(force=True)
        check("无更新：status=up_to_date", r["status"] == "up_to_date", r["status"])
        check("无更新：download_url 为空（不暴露链接）", r["download_url"] == "", r["download_url"])

        # C4 坏签名
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        write_signed_manifest(root, key, manifest_for(bumped(4)),
                              f"WAMX update manifest v{bumped(4)} (stable)", tamper_sig=True)
        r = update.check_for_update(force=True)
        check("坏签名：status=error 且不提示更新", r["status"] == "error" and not r["download_url"],
              f'{r["status"]} {r["reason"]}')

        # C5 trusted comment 不符
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        write_signed_manifest(root, key, manifest_for(bumped(4)), f"hello v{bumped(4)}")
        r = update.check_for_update(force=True)
        check("trusted comment 不符：拒绝", r["status"] == "error" and "注释" in r["reason"], r["reason"])

        # C6 通道不匹配
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        write_signed_manifest(root, key, manifest_for(bumped(5), channel="beta"),
                              f"WAMX update manifest v{bumped(5)} (beta)", dir_channel="stable")
        r = update.check_for_update(force=True)
        check("通道不匹配：拒绝", r["status"] == "error" and "通道" in r["reason"], r["reason"])

        # C7 版本号非法
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        write_signed_manifest(root, key, manifest_for("1.0"), "WAMX update manifest v1.0 (stable)")
        r = update.check_for_update(force=True)
        check("版本号非法：拒绝", r["status"] == "error" and "版本" in r["reason"], r["reason"])

        # C8 缺 installer
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        m = manifest_for(bumped(6)); m["files"] = [{"kind": "program", "name": "x.zip", "size": 1,
                                                   "sha256": "b" * 64, "path": "releases/stable/x.zip"}]
        write_signed_manifest(root, key, m, f"WAMX update manifest v{bumped(6)} (stable)")
        r = update.check_for_update(force=True)
        check("缺 installer：拒绝", r["status"] == "error" and "installer" in r["reason"], r["reason"])

        # C9 manifest 404
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        (root / "releases" / "stable" / "manifest.json").unlink()
        r = update.check_for_update(force=True)
        check("manifest 404：status=error（不弹窗）", r["status"] == "error", r["status"])

        # C10 连接建立但收不到响应。关闭端口可能被系统代理转换成 HTTP 503，
        # 那属于服务错误，不能代替确实超时的网络样本。
        srv.shutdown(); srv.server_close()
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        with socket.socket() as silent:
            silent.bind(("127.0.0.1", 0))
            silent.listen(1)
            stalled = f"http://127.0.0.1:{silent.getsockname()[1]}/manifest.json"
            os.environ["WAMX_UPDATE_URL"] = stalled
            os.environ["WAMX_UPDATE_SIG_URL"] = stalled + ".minisig"
            r = update.check_for_update(force=True)
        check("断网：status=offline（不弹窗）", r["status"] == "offline", r["status"])

        # C11 环境变量关闭
        os.environ["WAMX_UPDATE_DISABLE"] = "1"
        r = update.check_for_update(force=True)
        check("WAMX_UPDATE_DISABLE=1：status=disabled", r["status"] == "disabled", r["status"])
        os.environ.pop("WAMX_UPDATE_DISABLE", None)

        # C12 版本信息 / semver
        vi = update.version_info()
        check("version_info 含 version/channel", vi["version"] == CODE_VERSION and vi["channel"] == "stable",
              json.dumps(vi, ensure_ascii=False)[:80])
        check("semver 比较", update.parse_version("1.2.3") > update.parse_version("1.2.2")
              and update.parse_version("0.9.10") > update.parse_version("0.9.9")
              and update.parse_version("1.0") is None)

        # C13 file:// manifest（真机三态自测：本地文件即可，不必起 http 服务）
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        file_root = tmp / "file-mirror"
        file_root.mkdir()
        vf = bumped(8)
        write_signed_manifest(file_root, key, manifest_for(vf), f"WAMX update manifest v{vf} (stable)")
        fm = file_root / "releases" / "stable" / "manifest.json"
        os.environ["WAMX_UPDATE_URL"] = fm.as_uri()
        os.environ["WAMX_UPDATE_SIG_URL"] = fm.as_uri() + ".minisig"
        r = update.check_for_update(force=True)
        check("file:// manifest：status=update_available", r["status"] == "update_available", r["status"])
        check("file:// manifest：latest 正确", r["latest"] == vf, str(r.get("latest")))
        check("file:// manifest：签名仍校验（trusted comment 不符会被拒）",
              r["status"] != "error" and not r["reason"], r.get("reason", ""))

        # C14 平台适配（2026-12-14 产品拍板：单 manifest 多平台，按平台挑 installer）
        plat_root = tmp / "platform-mirror"
        plat_root.mkdir()
        vp = bumped(9)
        write_signed_manifest(plat_root, key, manifest_multi(vp), f"WAMX update manifest v{vp} (stable)")
        pm = (plat_root / "releases" / "stable" / "manifest.json").resolve()
        os.environ["WAMX_UPDATE_URL"] = pm.as_uri()
        os.environ["WAMX_UPDATE_SIG_URL"] = pm.as_uri() + ".minisig"

        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_WIN
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("双平台 manifest：Windows 客户端挑 .exe",
              r["status"] == "update_available" and r["download_url"].endswith("WAMX_%s_x64-setup.exe" % vp)
              and r.get("file_platform") == PLATFORM_WIN,
              f'{r["status"]} {r.get("file_name")}')
        check("双平台 manifest：Windows 下载项 size/sha256 取对应条目",
              r["size"] == 1234 and r["sha256"] == "a" * 64, f'{r["size"]} {r["sha256"][:8]}')

        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_MAC
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("双平台 manifest：macOS 客户端挑 .dmg",
              r["status"] == "update_available" and r["download_url"].endswith("WAMX-%s-arm64.dmg" % vp)
              and r.get("file_platform") == PLATFORM_MAC,
              f'{r["status"]} {r.get("file_name")}')
        check("双平台 manifest：macOS 下载项 size/sha256 取对应条目",
              r["size"] == 5678 and r["sha256"] == "c" * 64, f'{r["size"]} {r["sha256"][:8]}')
        check("结果里带 platform（当前客户端平台）", r["platform"] == PLATFORM_MAC, str(r.get("platform")))
        check("Windows 才有应用内自更新：Mac 结果 can_self_update=false",
              r.get("can_self_update") is False and not r.get("program_url"),
              f'{r.get("can_self_update")} {r.get("program_url")}')
        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_WIN
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("双平台 manifest：Windows 结果带 program 包（自更新）",
              r.get("can_self_update") is True
              and str(r.get("program_url", "")).endswith(f"wamx-program-{vp}.zip")
              and r.get("program_sha256") == "d" * 64 and r.get("program_size") == 4321,
              f'{r.get("program_url")} {r.get("program_size")}')
        os.environ["WAMX_UPDATE_PROBE"] = "1"
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("WAMX_UPDATE_PROBE=1 时强制走下载页（can_self_update=false）",
              r.get("can_self_update") is False, str(r.get("can_self_update")))
        os.environ.pop("WAMX_UPDATE_PROBE", None)

        os.environ["WAMX_UPDATE_PLATFORM"] = "macos-x86_64"
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("Intel Mac（无对应包）：error 且不暴露下载链接",
              r["status"] == "error" and "没有适用于" in r["reason"] and not r["download_url"],
              f'{r["status"]} {r["reason"]}')

        # C15 旧 manifest（无 platform）：Windows 兼容，Mac 不能去开 .exe（P0-1 修复点）
        legacy_root = tmp / "legacy-mirror"
        legacy_root.mkdir()
        vl = bumped(10)
        write_signed_manifest(legacy_root, key, manifest_for(vl), f"WAMX update manifest v{vl} (stable)")
        lm = (legacy_root / "releases" / "stable" / "manifest.json").resolve()
        os.environ["WAMX_UPDATE_URL"] = lm.as_uri()
        os.environ["WAMX_UPDATE_SIG_URL"] = lm.as_uri() + ".minisig"
        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_WIN
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("旧 manifest（无 platform）：Windows 仍可更新（向后兼容）",
              r["status"] == "update_available" and r["download_url"].endswith(".exe"),
              f'{r["status"]} {r.get("file_name")}')
        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_MAC
        update.reset_cache(); cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("旧 manifest（无 platform）：Mac 拒绝、不打开 .exe（P0-1 修复）",
              r["status"] == "error" and not r["download_url"] and "没有适用于" in r["reason"],
              f'{r["status"]} {r["reason"]}')
    finally:
        os.environ.clear(); os.environ.update(env_backup)
        update.reset_cache()


# ── F. 应用内自更新下载器（2026-12-14）──────────────────────────────────
def test_download_manager(tmp: Path, pub_text: str, key: Path) -> None:
    print("[F] 应用内自更新下载器（本地 HTTP 模拟对象存储）")
    root = tmp / "dl-mirror"
    root.mkdir()
    cache_file = tmp / "dl-cache.json"
    updates = tmp / "updates"
    env_backup = dict(os.environ)
    try:
        os.environ["WAMX_UPDATE_PUBKEY"] = pub_text
        os.environ["WAMX_UPDATE_CACHE_FILE"] = str(cache_file)
        os.environ["WAMX_UPDATE_TIMEOUT"] = "2"
        os.environ["WAMX_UPDATE_TTL"] = "3600"
        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_WIN
        os.environ["WAMX_UPDATE_DOWNLOAD_DIR"] = str(updates)
        os.environ.pop("WAMX_UPDATE_PROBE", None)
        srv, port = serve(root)
        base = f"http://127.0.0.1:{port}"
        os.environ["WAMX_UPDATE_BASE_URL"] = base
        os.environ["WAMX_UPDATE_URL"] = base + "/releases/stable/manifest.json"
        os.environ["WAMX_UPDATE_SIG_URL"] = base + "/releases/stable/manifest.json.minisig"

        ver = bumped(11)
        payload = b"PK\x03\x04" + os.urandom(300_000)
        name = f"wamx-program-{ver}.zip"
        sha = hashlib.sha256(payload).hexdigest()
        art = root / "releases" / "stable" / ver
        art.mkdir(parents=True)
        (art / name).write_bytes(payload)

        def manifest_with(payload_sha: str) -> dict:
            m = manifest_multi(ver)
            for f in m["files"]:
                if f["kind"] == "program":
                    f.update({"name": name, "size": len(payload), "sha256": payload_sha,
                              "path": f"releases/stable/{ver}/{name}"})
            return m

        update.cancel_download()
        write_signed_manifest(root, key, manifest_with(sha), f"WAMX update manifest v{ver} (stable)")
        update.reset_cache()
        cache_file.unlink(missing_ok=True)
        r = update.check_for_update(force=True)
        check("下载器：检查结果带 program_url/sha/size",
              r.get("program_url", "").endswith(name) and r.get("program_sha256") == sha
              and r.get("program_size") == len(payload),
              f'{r.get("program_url")} {r.get("program_size")}')
        # start_download 在启动线程后取快照。先阻止读包，再停在真实的校验状态。
        begin, verifying, finish = threading.Event(), threading.Event(), threading.Event()
        worker, publish = update._download_worker, update._set_state

        def gated_worker(*args):
            begin.wait(20)
            worker(*args)

        def observe(**fields):
            publish(**fields)
            if fields.get("status") == "verifying":
                verifying.set()
                finish.wait(20)

        # 在真实下载线程上分别切断读取和成品交付。第三次让新任务先完成，再放行旧线程。
        for phase in ("downloading", "verifying", "retry"):
            begin.clear()
            verifying.clear()
            finish.clear()
            with patch.object(update, "_download_worker", gated_worker), patch.object(update, "_set_state", observe):
                try:
                    update.start_download()
                    old = update._dl_thread
                    if phase != "downloading":
                        begin.set()
                        assert verifying.wait(20)
                    cancelled = update.cancel_download()
                    check(f"下载器：{phase} 取消回执无成品",
                          cancelled["status"] == "cancelled" and not cancelled["path"]
                          and not (updates / name).exists())
                    if phase == "retry":
                        with patch.object(update, "_download_worker", worker), patch.object(update, "_set_state", publish):
                            update.start_download()
                            new = update._dl_thread
                            new.join(20)
                            ready = update.download_state()
                            assert new is not old and not new.is_alive() and ready["status"] == "ready"
                            delivered = (updates / name).stat().st_ino
                finally:
                    begin.set()
                    finish.set()
                    old.join(20)
            state = update.download_state()
            clean = not old.is_alive() and not list(updates.glob("*.part"))
            if phase == "retry":
                check("下载器：迟到的旧线程不能覆盖重试结果",
                      clean and state == ready and (updates / name).stat().st_ino == delivered
                      and (updates / name).read_bytes() == payload)
                (updates / name).unlink()
            else:
                check(f"下载器：{phase} 取消后无成品和临时文件",
                      clean and state == cancelled and not (updates / name).exists())
        begin.clear()
        verifying.clear()
        finish.clear()
        with patch.object(update, "_download_worker", gated_worker), patch.object(update, "_set_state", observe):
            try:
                st = update.start_download()
                check("下载器：读取前返回 downloading", st.get("status") == "downloading"
                      and st.get("downloaded") == 0 and not st.get("path"), str(st.get("status")))
                deadline = time.time() + 20
                begin.set()
                seen = verifying.wait(20)
                mid = update.download_state()
                check("下载器：完整读入后进入 verifying，重入返回相同进度",
                      seen and mid.get("status") == "verifying" and not mid.get("path")
                      and mid.get("downloaded") == mid.get("total") == len(payload)
                      and mid.get("percent") == 100 and update.start_download() == mid,
                      str(mid.get("status")))
            finally:
                begin.set()
                finish.set()
        last = st
        while time.time() < deadline:
            last = update.download_state()
            if last.get("status") in ("ready", "error"):
                break
            time.sleep(0.05)
        check("下载器：下载并校验完成 ready", last.get("status") == "ready",
              f'{last.get("status")} {last.get("error")}')
        final = updates / name
        check("下载器：成品落盘 updates/", final.is_file(), str(final))
        check("下载器：内容 sha256 与 manifest 一致",
              final.is_file() and hashlib.sha256(final.read_bytes()).hexdigest() == sha)
        check("下载器：ready 状态带 path/percent",
              last.get("percent") == 100 and str(last.get("path")) == str(final),
              f'{last.get("percent")} {last.get("path")}')

        check("下载器：交付后取消保持 ready 和原文件",
              update.cancel_download() == last and final.read_bytes() == payload)

        # 坏哈希：拒绝并清理 .part（旧成品先删掉，避免误判）
        final.unlink(missing_ok=True)
        update.cancel_download()
        write_signed_manifest(root, key, manifest_with("e" * 64), f"WAMX update manifest v{ver} (stable)")
        update.reset_cache()
        cache_file.unlink(missing_ok=True)
        update.check_for_update(force=True)
        update.start_download()
        deadline = time.time() + 20
        last = update.download_state()
        while time.time() < deadline:
            last = update.download_state()
            if last.get("status") in ("ready", "error"):
                break
            time.sleep(0.05)
        check("下载器：sha256 不符时拒绝（error）", last.get("status") == "error"
              and "sha256" in str(last.get("error")).lower(), str(last.get("status")))
        check("下载器：坏包不会留下成品/临时文件",
              not final.is_file() and not list(updates.glob("*.part")))
    finally:
        update.cancel_download()
        os.environ.clear()
        os.environ.update(env_backup)
        update.reset_cache()


# ── D. API 层 ────────────────────────────────────────────────────────────
def test_api(tmp: Path, pub_text: str, key: Path) -> None:
    print("[D] API 层（FastAPI TestClient）")
    from fastapi.testclient import TestClient
    from qcmix.api import app

    root = tmp / "cos2"; root.mkdir()
    srv, port = serve(root)
    env_backup = dict(os.environ)
    try:
        os.environ["WAMX_UPDATE_PUBKEY"] = pub_text
        os.environ["WAMX_UPDATE_CACHE_FILE"] = str(tmp / "api-cache.json")
        os.environ["WAMX_UPDATE_TIMEOUT"] = "2"
        # 旧 manifest（无 platform）按 Windows 口径；平台分支已在 C14/C15 覆盖
        os.environ["WAMX_UPDATE_PLATFORM"] = PLATFORM_WIN
        os.environ["WAMX_UPDATE_URL"] = f"http://127.0.0.1:{port}/releases/stable/manifest.json"
        os.environ["WAMX_UPDATE_SIG_URL"] = f"http://127.0.0.1:{port}/releases/stable/manifest.json.minisig"
        write_signed_manifest(root, key, manifest_for(bumped(7)),
                              f"WAMX update manifest v{bumped(7)} (stable)")
        update.reset_cache()
        client = TestClient(app)
        # 同一端口升级后，即使 WebView 保留着旧版的 /static/app.js，首页也必须取新资源。
        page = client.get(f"/?shell=tauri&glass=brand&frame=frameless&v={CODE_VERSION}")
        check("桌面首页禁止缓存", page.status_code == 200 and page.headers.get("cache-control") == "no-store")
        urls = re.findall(r'<(?:script|link)\b[^>]*\b(?:src|href)="([^"]+)"', page.text)
        assets = {url.partition("?")[0]: url for url in urls if url.partition("?")[0].endswith((".js", ".css"))}
        check("桌面脚本和样式均使用当前版本的地址",
              {"/static/app.js", "/static/update.js", "/static/style.css"} <= assets.keys()
              and all(url == path + "?v=" + CODE_VERSION for path, url in assets.items()))
        for path, url in assets.items():
            response = client.get(url)
            check(f"可读取最新资源且禁止复用旧缓存 {path}",
                  response.status_code == 200 and response.headers.get("cache-control") == "no-store"
                  and response.content == (ROOT / "web" / path.lstrip("/")).read_bytes())
        r = client.get("/api/version")
        j = r.json()
        check("GET /api/version：ok + data.version", r.status_code == 200 and j["ok"] and j["data"]["version"] == CODE_VERSION,
              json.dumps(j, ensure_ascii=False)[:100])
        r = client.get("/api/update/check?force=1")
        j = r.json()
        check("GET /api/update/check：ok + update_available",
              r.status_code == 200 and j["ok"] and j["data"]["status"] == "update_available",
              json.dumps(j.get("data", {}), ensure_ascii=False)[:120])
        r = client.get("/api/update/check?force=1")
        check("GET /api/update/check：断网/异常也返回 200（offline/error 不 500）", r.status_code == 200,
              str(r.status_code))
    finally:
        srv.shutdown(); srv.server_close()
        os.environ.clear(); os.environ.update(env_backup)
        update.reset_cache()


# ── E. 版本口径 ──────────────────────────────────────────────────────────
def test_versions() -> None:
    print("[E] 版本口径一致性（四处 + Cargo.lock）")
    conf = json.loads((ROOT / "desktop" / "tauri" / "src-tauri" / "tauri.conf.json").read_text())
    py = (ROOT / "pyproject.toml").read_text()
    cargo = (ROOT / "desktop" / "tauri" / "src-tauri" / "Cargo.toml").read_text()
    lock = (ROOT / "desktop" / "tauri" / "src-tauri" / "Cargo.lock").read_text()
    check("version.py == tauri.conf.json", update.__version__ == conf["version"],
          f'{update.__version__} / {conf["version"]}')
    check("version.py == pyproject", f'version = "{update.__version__}"' in py, update.__version__)
    check("version.py == Cargo.toml",
          re.search(r'^version = "([^"]+)"', cargo, re.M).group(1) == update.__version__,
          update.__version__)
    check("Cargo.lock 里 wamx-shell 版本一致",
          f'name = "wamx-shell"\nversion = "{update.__version__}"' in lock, update.__version__)
    check("版本号是合法 semver", update.parse_version(update.__version__) is not None, update.__version__)


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="wamx-w3u-", dir=str(CACHE)))
    test_ed25519()
    rel = test_release_tool(tmp)
    test_update_module(tmp, rel["pub"], rel["key"])
    test_download_manager(tmp, rel["pub"], rel["key"])
    test_api(tmp, rel["pub"], rel["key"])
    test_versions()
    total = len(RESULTS); passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
