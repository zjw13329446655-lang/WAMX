"""W3 热更新一期 · 壳层三态验收（需要已构建 Tauri 壳；macOS 本机可跑）。

链路：页面 `update.js` 启动即查（smoke 模式 `?probe=1` 立即查）→ 后端 `/api/update/check`
      → 有新版时调 app 命令 `show_update_dialog`；`WAMX_UPDATE_PROBE=1` 时命令不弹窗、只写一行日志
      （`[shell] update-probe: show_update_dialog version=… url=…`），据此断言三态：
      1) 有新版 → 出现 probe 行，版本/URL 正确；
      2) 无更新（manifest 与当前版本相同）→ 不出现 probe 行；
      3) 断网（manifest 地址不可达）→ 不出现 probe 行，壳仍正常退出；
      4) 坏签名（签名被篡改）→ 不出现 probe 行（签名不过一律不提示）。
      v0.9.5 平台适配（2026-12-14）：6) 双平台 manifest → Mac 壳的下载 URL 是 .dmg；
      7) 旧 manifest（无 platform，只有 .exe）→ Mac 壳不提示（不会去打开 Windows 安装器）。

用法：.venv/bin/python work/audit/verify_update_shell.py
前置：`cd desktop/tauri/src-tauri && cargo build --release`（改了壳必须重编）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "work" / "audit"
sys.path.insert(0, str(AUDIT))
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import minisign  # noqa: E402
from verify_update_core import (PLATFORM_WIN, manifest_for, manifest_multi, serve,
                                write_signed_manifest)  # noqa: E402
from qcmix.version import __version__ as CODE_VERSION  # noqa: E402

# 永远大于当前版本的测试版本
LATEST = "9.9.9"
from verify_desktop_shell import (find_tauri_bin, run_shell_smoke, wait_exit)  # noqa: E402

CACHE = ROOT / "work" / ".cache" / "w3s"
RESULTS: list[tuple[bool, str, str]] = []


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def gen_key(tmp: Path) -> dict:
    key = tmp / "key.json"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "wamx_update_key.py"), "gen",
                        "--out", str(key)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("生成测试密钥失败：" + r.stderr[-300:])
    data = json.loads(key.read_text())
    data["pub_text"] = minisign.encode_public_key(bytes.fromhex(data["public_key"]),
                                                  bytes.fromhex(data["key_id"]))
    return {"path": key, **data}


def run_case(name: str, key: dict, base_env: dict) -> str:
    env = dict(base_env)
    proc, log_path, _marker = run_shell_smoke(env)
    try:
        code = wait_exit(proc, 120)
        text = Path(log_path).read_text(errors="replace") if Path(log_path).is_file() else ""
        check(f"{name}：壳正常退出（exit=0）", code == 0, f"exit={code}")
        check(f"{name}：页面加载完成", "页面加载完成: http://127.0.0.1" in text)
        return text
    finally:
        if proc.poll() is None:
            proc.kill()


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    bin_path = find_tauri_bin()
    if not bin_path:
        print("SKIP 未找到 Tauri 壳二进制（先在 desktop/tauri/src-tauri 执行 cargo build --release）")
        return 0
    print("壳二进制：", bin_path)

    tmp = Path(tempfile.mkdtemp(prefix="wamx-w3s-", dir=str(CACHE)))
    key = gen_key(tmp)
    cache_file = tmp / "cache.json"
    root = tmp / "cos"
    root.mkdir()

    # 1–5 用「旧 manifest（无 platform）」走 Windows 兼容口径；6/7 测 Mac 真实平台（不设 override）
    base_env = {
        "WAMX_UPDATE_PROBE": "1",
        "WAMX_UPDATE_PUBKEY": key["pub_text"],
        "WAMX_UPDATE_TIMEOUT": "2",
        "WAMX_UPDATE_CACHE_FILE": str(cache_file),
        "WAMX_UPDATE_TTL": "3600",
        "WAMX_UPDATE_PLATFORM": PLATFORM_WIN,
    }

    # 1) 有新版
    print(f"[1] 有新版：manifest v{LATEST} → 壳应收到 show_update_dialog（probe 模式只写日志）")
    srv, port = serve(root)
    base = f"http://127.0.0.1:{port}"
    write_signed_manifest(root, key["path"], manifest_for(LATEST),
                          f"WAMX update manifest v{LATEST} (stable)")
    env = dict(base_env, WAMX_UPDATE_BASE_URL=base,
               WAMX_UPDATE_URL=base + "/releases/stable/manifest.json",
               WAMX_UPDATE_SIG_URL=base + "/releases/stable/manifest.json.minisig")
    text = run_case("有新版", key, env)
    check(f"有新版：壳收到 update-probe（版本 {LATEST}）",
          f"update-probe: show_update_dialog version={LATEST}" in text, _first(text, "update-probe"))
    check("有新版：probe 里的下载 URL 指向 installer",
          f"WAMX_{LATEST}_x64-setup.exe" in text, _first(text, "update-probe"))
    check("有新版：非强制版本 probe 带 mandatory=false",
          "mandatory=false" in _first(text, "update-probe"), _first(text, "update-probe"))
    srv.shutdown(); srv.server_close()

    # 2) 无更新
    print("[2] 无更新：manifest 与当前版本相同 → 不提示")
    cache_file.unlink(missing_ok=True)
    srv, port = serve(root)
    base = f"http://127.0.0.1:{port}"
    write_signed_manifest(root, key["path"], manifest_for(CODE_VERSION),
                          f"WAMX update manifest v{CODE_VERSION} (stable)")
    env = dict(base_env, WAMX_UPDATE_BASE_URL=base,
               WAMX_UPDATE_URL=base + "/releases/stable/manifest.json",
               WAMX_UPDATE_SIG_URL=base + "/releases/stable/manifest.json.minisig")
    text = run_case("无更新", key, env)
    check("无更新：不出现 update-probe", "update-probe" not in text, _first(text, "update-probe"))
    srv.shutdown(); srv.server_close()

    # 3) 断网
    print("[3] 断网：更新地址不可达 → 静默，不提示、壳正常")
    cache_file.unlink(missing_ok=True)
    dead = "http://127.0.0.1:9/manifest.json"  # 9 = discard，直连必失败
    env = dict(base_env, WAMX_UPDATE_URL=dead, WAMX_UPDATE_SIG_URL=dead + ".minisig",
               WAMX_UPDATE_BASE_URL="http://127.0.0.1:9")
    text = run_case("断网", key, env)
    check("断网：不出现 update-probe", "update-probe" not in text, _first(text, "update-probe"))

    # 4) 坏签名
    print("[4] 坏签名：签名被篡改 → 不提示（签名不过一律不弹）")
    cache_file.unlink(missing_ok=True)
    srv, port = serve(root)
    base = f"http://127.0.0.1:{port}"
    write_signed_manifest(root, key["path"], manifest_for(LATEST),
                          f"WAMX update manifest v{LATEST} (stable)", tamper_sig=True)
    env = dict(base_env, WAMX_UPDATE_BASE_URL=base,
               WAMX_UPDATE_URL=base + "/releases/stable/manifest.json",
               WAMX_UPDATE_SIG_URL=base + "/releases/stable/manifest.json.minisig")
    text = run_case("坏签名", key, env)
    check("坏签名：不出现 update-probe", "update-probe" not in text, _first(text, "update-probe"))
    srv.shutdown(); srv.server_close()

    # 5) 强制更新（2026-12-13 产品拍板 mandatory=true）
    print("[5] 强制更新：manifest mandatory=true → probe 带 mandatory=true")
    cache_file.unlink(missing_ok=True)
    srv, port = serve(root)
    base = f"http://127.0.0.1:{port}"
    write_signed_manifest(root, key["path"], manifest_for(LATEST, mandatory=True),
                          f"WAMX update manifest v{LATEST} (stable)")
    env = dict(base_env, WAMX_UPDATE_BASE_URL=base,
               WAMX_UPDATE_URL=base + "/releases/stable/manifest.json",
               WAMX_UPDATE_SIG_URL=base + "/releases/stable/manifest.json.minisig")
    text = run_case("强制更新", key, env)
    check("强制更新：壳收到 update-probe 且 mandatory=true",
          f"update-probe: show_update_dialog version={LATEST}" in text and "mandatory=true" in _first(text, "update-probe"),
          _first(text, "update-probe"))
    srv.shutdown(); srv.server_close()

    # 6) 平台适配（2026-12-14）：双平台 manifest → Mac 壳的下载 URL 必须是 .dmg
    print("[6] 平台适配：双平台 manifest → Mac 壳收到 .dmg 下载 URL")
    cache_file.unlink(missing_ok=True)
    srv, port = serve(root)
    base = f"http://127.0.0.1:{port}"
    write_signed_manifest(root, key["path"], manifest_multi(LATEST),
                          f"WAMX update manifest v{LATEST} (stable)")
    env = dict(base_env, WAMX_UPDATE_BASE_URL=base,
               WAMX_UPDATE_URL=base + "/releases/stable/manifest.json",
               WAMX_UPDATE_SIG_URL=base + "/releases/stable/manifest.json.minisig")
    env.pop("WAMX_UPDATE_PLATFORM", None)  # 用壳所在真实平台（macOS arm64）
    text = run_case("平台适配", key, env)
    probe = _first(text, "update-probe")
    check("平台适配：Mac 壳收到 update-probe", f"update-probe: show_update_dialog version={LATEST}" in text, probe)
    check("平台适配：下载 URL 指向 Mac dmg（不是 Windows exe）",
          f"WAMX-{LATEST}-arm64.dmg" in probe and ".exe" not in probe, probe)
    srv.shutdown(); srv.server_close()

    # 7) 旧 manifest（无 platform）在 Mac 上不能提示（P0-1 修复点）
    print("[7] 旧 manifest（只有 Windows 安装器）：Mac 壳不提示、不打开 .exe")
    cache_file.unlink(missing_ok=True)
    srv, port = serve(root)
    base = f"http://127.0.0.1:{port}"
    write_signed_manifest(root, key["path"], manifest_for(LATEST),
                          f"WAMX update manifest v{LATEST} (stable)")
    env = dict(base_env, WAMX_UPDATE_BASE_URL=base,
               WAMX_UPDATE_URL=base + "/releases/stable/manifest.json",
               WAMX_UPDATE_SIG_URL=base + "/releases/stable/manifest.json.minisig")
    env.pop("WAMX_UPDATE_PLATFORM", None)
    text = run_case("旧 manifest", key, env)
    check("旧 manifest：Mac 壳不出现 update-probe（不会打开 Windows exe）",
          "update-probe" not in text, _first(text, "update-probe"))
    srv.shutdown(); srv.server_close()

    total = len(RESULTS); passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    return 0 if passed == total else 1


def _first(text: str, needle: str) -> str:
    for line in text.splitlines():
        if needle in line:
            return line.strip()[-120:]
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
