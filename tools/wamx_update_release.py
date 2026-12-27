"""更新发布流水线（一期）：构建产物 → manifest.json → minisign 签名 → 本地 releases 目录。

目录约定（与后端 `backend/qcmix/update.py` 一致，上传到 COS 根）：

    {base}/releases/{channel}/manifest.json
    {base}/releases/{channel}/manifest.json.minisig
    {base}/releases/{channel}/{version}/{安装包或程序包}

manifest 结构（schema=1；2026-12-14 起 files 带 `platform`，单 manifest 多平台）：

    {
      "schema": 1,
      "channel": "stable",
      "version": "0.9.5",
      "published_at": "2026-12-14T10:00:00+08:00",
      "notes": "修复…",
      "min_supported": "0.1.0",
      "mandatory": true,
      "build": {"build_id": "0.9.5+88a538cd42cb", "build_commit": "88a538c…",
                "build_time": "2026-12-14T07:30:00Z", "build_platform": "macos-arm64",
                "model": "whisper-medium", "dirty": false, "version": "0.9.5"},
      "files": [
        {"kind": "installer", "platform": "windows-x86_64",
         "name": "WAMX_0.9.5_x64-setup.exe", "size": 123, "sha256": "…",
         "path": "releases/stable/0.9.5/WAMX_0.9.5_x64-setup.exe"},
        {"kind": "installer", "platform": "macos-aarch64",
         "name": "WAMX-0.9.5-arm64.dmg", "size": 456, "sha256": "…",
         "path": "releases/stable/0.9.5/WAMX-0.9.5-arm64.dmg"}
      ]
    }

    `build` 是 A6b 构建溯源（2026-12-14）追加的 additive 字段：旧客户端忽略；
    取值优先用产物目录里的 BUILD-INFO.json（包内真值），否则回退发布机源码 HEAD。

    客户端（backend/qcmix/update.py）按自身平台挑 installer；旧 manifest 没有 platform 时
    只兼容 Windows（Mac 客户端不会去打开 .exe）。产物识别规则：
      *setup*.exe → installer / windows-x86_64 ｜ *.dmg → installer / macos-aarch64
      wamx-program-<ver>.zip → program-v2 / windows-x86_64（原生助手）
      WAMX-<ver>-arm64.zip → package / macos-aarch64（dmg 之外的备用分发）

签名用 minisign（Ed25519，「Ed」）：
    manifest.json.minisig = 74 字节包（"Ed"+keyid+64B 签名）+ trusted comment + 全局签名；
    trusted comment 固定为 `WAMX update manifest v{version} ({channel})` —— 后端会校验前缀与版本。

测试密钥用法（正式签发统一通过 release_pipeline.py）：
    .venv/bin/python tools/wamx_update_release.py build \
        --artifacts dist-release/0.9.0 \
        --version 0.9.0 --channel stable --notes "首个公测版" \
        --out releases --expect-commit $(git rev-parse HEAD)
不要把演练制品上传到生产存储。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import minisign, update  # noqa: E402
from qcmix.build_info import build_info as current_build_info  # noqa: E402
from qcmix.version import __version__ as CODE_VERSION  # noqa: E402

DEFAULT_KEY = ROOT / "work" / ".keys" / "wamx-update-secret.json"
SCHEMA = 1


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


PLATFORM_WINDOWS = "windows-x86_64"
PLATFORM_MACOS = "macos-aarch64"
#: 默认双平台（2026-12-14 产品拍板：0.9.5 起 Windows + Mac 同版发布）；
#: 单平台发布加 --allow-missing-platform 显式放宽。
DEFAULT_PLATFORMS = f"{PLATFORM_WINDOWS},{PLATFORM_MACOS}"

#: manifest `build` 对象保留字段（A6b：包内能查到的构建溯源信息）
BUILD_META_FIELDS = (
    "build_id", "build_commit", "build_time", "build_platform", "model",
    "dirty", "version",
)


def classify_artifact(name: str) -> tuple[str, str] | None:
    """按文件名识别 (kind, platform)；识别不了返回 None（忽略）。"""
    low = name.lower()
    if low.endswith(".exe") and "setup" in low:
        return "installer", PLATFORM_WINDOWS
    if low.startswith("wamx-program-") and low.endswith("-arm64.zip"):
        return "program", PLATFORM_MACOS
    if low.endswith(".zip") and "program" in low:
        # 0.9.9 及以前仅识别 program，必须让这些版本打开完整安装包。
        return "program-v2", PLATFORM_WINDOWS
    if low.endswith(".dmg"):
        return "installer", PLATFORM_MACOS
    if low.endswith(".zip") and ("arm64" in low or "aarch64" in low) and low.startswith("wamx"):
        return "package", PLATFORM_MACOS
    if low.endswith(".zip") and "portable" in low:
        return "package", PLATFORM_WINDOWS
    return None


def collect_files(artifacts: Path) -> list[dict]:
    """按文件名识别产物（见 classify_artifact）。"""
    out: list[dict] = []
    for p in sorted(artifacts.rglob("*")):
        if not p.is_file():
            continue
        hit = classify_artifact(p.name)
        if not hit:
            continue
        kind, plat = hit
        out.append({"kind": kind, "platform": plat, "name": p.name,
                    "size": p.stat().st_size, "sha256": sha256_file(p), "_src": p})
    return out


# ── 构建溯源（A6b，2026-12-14）────────────────────────────────────────────
def find_artifact_build_info(artifacts: Path) -> Path | None:
    """在产物目录里找 BUILD-INFO.json（构建脚本随包/随产物生成时用它作为「包内真值」）。"""
    for path in sorted(artifacts.rglob("BUILD-INFO.json")):
        if path.is_file():
            return path
    return None


def collect_build_meta(artifacts: Path) -> tuple[dict, str]:
    """返回 (build 溯源 dict, 来源说明)。

    优先级：产物目录里的 BUILD-INFO.json（包内真值）＞ 发布机源码 HEAD（qcmix.build_info）。
    `--expect-commit` 校验的就是这里返回的 build_commit —— 发布前核对「包内 commit == 期望」。
    """
    path = find_artifact_build_info(artifacts)
    if path is not None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and str(data.get("build_commit") or "").strip():
                return data, f"产物 BUILD-INFO（{path.relative_to(artifacts)}）"
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            print(f"⚠️ 无法解析 {path}：{exc}（回退到发布机源码 HEAD）")
    info = current_build_info()
    source = "发布机源码（git HEAD）" if info.get("build_commit") else "发布机源码（无 git）"
    return info, source


def manifest_build(meta: dict) -> dict:
    """manifest 里的 `build` 对象（additive：旧客户端忽略未知字段）。"""
    return {key: meta[key] for key in BUILD_META_FIELDS if key in meta}


def build_manifest(version: str, channel: str, notes: str, min_supported: str,
                   files: list[dict], mandatory: bool = True,
                   build: dict | None = None) -> dict:
    def pub(item: dict) -> dict:
        entry = {"kind": item["kind"]}
        plat = str(item.get("platform") or "").strip()
        if plat:
            entry["platform"] = plat
        entry.update({"name": item["name"], "size": item["size"],
                      "sha256": item["sha256"],
                      "path": f"releases/{channel}/{version}/{item['name']}"})
        return entry

    manifest = {
        "schema": SCHEMA,
        "channel": channel,
        "version": version,
        "published_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "notes": notes.strip(),
        # 强制更新（2026-12-13 产品拍板）：默认 true；客户端据此去掉「稍后」
        "mandatory": bool(mandatory),
        "min_supported": min_supported,
    }
    if build:
        manifest["build"] = build
    manifest["files"] = [pub(f) for f in files]
    return manifest


def cmd_build(args) -> int:
    artifacts = Path(args.artifacts)
    if not artifacts.is_dir():
        print(f"产物目录不存在：{artifacts}")
        return 2

    if args.version != CODE_VERSION and not args.allow_version_mismatch:
        print(f"版本不一致：--version {args.version} 与 backend/qcmix/version.py 的 {CODE_VERSION} 不同。")
        print("先改 backend/qcmix/version.py、tauri.conf.json、pyproject.toml，或加 --allow-version-mismatch 明确放行。")
        return 2

    # A6b 构建溯源：--expect-commit 不一致 → 拒绝发布（打印两边值，避免把非预期源码的包发出去）
    build_meta, build_source = collect_build_meta(artifacts)
    if args.expect_commit:
        want = str(args.expect_commit).strip().lower()
        have = str(build_meta.get("build_commit") or "").strip().lower()
        if not have:
            print(f"build_commit 校验失败 → 拒绝发布：构建信息里没有 build_commit（来源：{build_source}）")
            print(f"  --expect-commit：{want}")
            print("  产物目录缺少 BUILD-INFO.json 且发布机不是 git 工作区；请先按构建脚本生成 BUILD-INFO。")
            return 2
        if have != want:
            print("build_commit 不一致 → 拒绝发布：")
            print(f"  构建信息（{build_source}）：{have}")
            print(f"  --expect-commit           ：{want}")
            return 2
        print(f"build_commit 校验通过：{have}（来源：{build_source}）")

    files = collect_files(artifacts)
    if not files:
        print(f"没找到可发布产物（*setup*.exe / *.dmg / *program*.zip / *arm64.zip）：{artifacts}")
        return 2
    if not any(f["kind"] == "installer" for f in files):
        print("缺少 installer（Windows *setup*.exe 或 Mac *.dmg）—— 客户端用它做下载链接")
        return 2
    want = [p.strip() for p in (args.platforms or "").split(",") if p.strip()]
    have = {f["platform"] for f in files if f["kind"] == "installer"}
    missing = [p for p in want if p not in have]
    if missing and not args.allow_missing_platform:
        print(f"缺少平台安装包：{', '.join(missing)}（已提供：{', '.join(sorted(have))}）")
        print("双端发布是默认口径；只发单平台请显式加 --allow-missing-platform。")
        return 2
    if missing:
        print(f"⚠️ 单平台发布：缺少 {', '.join(missing)} 的安装包（--allow-missing-platform 已放行）")
    # v0.9.5 追加：应用内自更新需要 program 包；缺失时客户端会退回「打开下载页」
    has_win_installer = any(f["kind"] == "installer" and f.get("platform") == PLATFORM_WINDOWS for f in files)
    has_program = any(f["kind"] == "program-v2" and f.get("platform") == PLATFORM_WINDOWS for f in files)
    if has_win_installer and not has_program:
        print("⚠️ 没有 wamx-program-<ver>.zip：Windows 客户端将无法应用内自更新（只能打开下载页）。")
        print("   程序包用 kit 的 tools\\make_program_zip.ps1 从 out\\portable 生成后放进产物目录。")

    notes = args.notes
    if args.notes_file:
        notes = Path(args.notes_file).read_text(encoding="utf-8")
    manifest = build_manifest(args.version, args.channel, notes, args.min_supported, files,
                              mandatory=args.mandatory, build=manifest_build(build_meta))
    body = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    if Path(args.key).resolve() == DEFAULT_KEY.resolve():
        raise SystemExit("正式签名须通过 release_pipeline.py 的双端验收门禁")
    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
    if bytes.fromhex(key["public_key"]) == minisign.parse_public_key(update.UPDATE_PUBLIC_KEY)["public_key"]:
        raise SystemExit("正式签名须通过 release_pipeline.py 的双端验收门禁")
    trusted = f"WAMX update manifest v{args.version} ({args.channel})"
    sig = minisign.sign_payload(body, bytes.fromhex(key["secret_key"]),
                                bytes.fromhex(key["public_key"]),
                                bytes.fromhex(key["key_id"]), trusted)

    # 自校验：签完立刻用内置公钥同款逻辑验一遍，防止把坏签名发出去
    check = minisign.verify_payload(body, sig, minisign.encode_public_key(
        bytes.fromhex(key["public_key"]), bytes.fromhex(key["key_id"])))
    if not check["ok"]:
        print("自校验失败：", check["reason"])
        return 3

    out = Path(args.out) / "releases" / args.channel
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_bytes(body)
    (out / "manifest.json.minisig").write_text(sig, encoding="utf-8")
    (Path(args.out) / "public-key.txt").write_text(
        minisign.encode_public_key(bytes.fromhex(key["public_key"]), bytes.fromhex(key["key_id"])),
        encoding="utf-8")

    # 产物按 COS 目录结构复制一份（上传可直接对整个 releases/ 目录操作）
    target_dir = Path(args.out) / "releases" / args.channel / args.version
    target_dir.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copyfile(f["_src"], target_dir / f["name"])

    upload_md = Path(args.out) / "UPLOAD.md"
    upload_md.write_text(
        "\n".join([
            f"# 上传到 COS（{args.channel} / v{args.version}）",
            "",
            "> 本 manifest 覆盖平台：" + ", ".join(sorted({f["platform"] for f in files})) + "（客户端按自身平台挑 installer）。",
            "",
            "> 推荐用仓库自带上传器（读环境变量里的 COS 密钥，manifest 签名自检不过会拒绝上传）：",
            "",
            "```powershell",
            "$env:WAMX_COS_SECRET_ID=\"AKID...\"; $env:WAMX_COS_SECRET_KEY=\"...\"",
            f".venv/bin/python tools/wamx_update_upload.py upload --src {args.out} --verify",
            "```",
            "",
            "> 或者用 coscli 手工上传（旧口径）：",
            "",
            "```powershell",
            f"coscli cp .\\releases\\{args.channel}\\manifest.json "
            f"cos://wamx-release-1556589447/releases/{args.channel}/manifest.json",
            f"coscli cp .\\releases\\{args.channel}\\manifest.json.minisig "
            f"cos://wamx-release-1556589447/releases/{args.channel}/manifest.json.minisig",
        ] + [
            f"coscli cp .\\releases\\{args.channel}\\{args.version}\\{f['name']} "
            f"cos://wamx-release-1556589447/releases/{args.channel}/{args.version}/{f['name']}"
            for f in files
        ] + [
            "```",
            "",
            "上传后自测（各终端）：",
            "```",
            f"curl -s {args.base_url}/releases/{args.channel}/manifest.json",
            f"curl -s {args.base_url}/releases/{args.channel}/manifest.json.minisig",
            "```",
            "",
            "客户端侧三态验收：无更新 / 有新版 / 断网（见 docs/热更新一期.md）。",
            "",
        ]), encoding="utf-8")

    print("== 发布包已生成 ==")
    print("版本：", args.version, "通道：", args.channel)
    print("构建：", build_meta.get("build_id", "?"), f"（commit {build_meta.get('build_commit') or '?'}，来源：{build_source}）")
    print("manifest：", out / "manifest.json")
    print("签名：", out / "manifest.json.minisig")
    for f in files:
        plat = f.get("platform") or "-"
        print(f"  {f['kind']:9s} {plat:16s} {f['name']}  {f['size']/1024/1024:.1f} MB  sha256={f['sha256'][:16]}…")
    print("下一步：按", upload_md, "上传到 COS。")
    if not notes.strip():
        print("⚠️ notes 为空：客户端更新弹窗里不会显示更新说明。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="WAMX 更新发布流水线（manifest + minisign 签名）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="生成 manifest + 签名")
    b.add_argument("--artifacts", required=True, help="构建产物目录（含 *setup*.exe、可选 *program*.zip）")
    b.add_argument("--version", required=True, help="应用版本 x.y.z（与 backend/qcmix/version.py 一致）")
    b.add_argument("--channel", default="stable", choices=["stable", "beta"])
    b.add_argument("--notes", default="")
    b.add_argument("--notes-file", default="")
    b.add_argument("--min-supported", default="0.1.0")
    b.add_argument("--mandatory", action=argparse.BooleanOptionalAction, default=True,
                   help="强制更新（默认 true，2026-12-13 产品拍板；--no-mandatory 可单个版本放宽）")
    b.add_argument("--platforms", default=DEFAULT_PLATFORMS,
                   help=f"要求必须有 installer 的平台（逗号分隔，默认 {DEFAULT_PLATFORMS}）")
    b.add_argument("--allow-missing-platform", action="store_true",
                   help="只发单平台时显式放宽（默认要求双端）")
    b.add_argument("--key", default=str(DEFAULT_KEY))
    b.add_argument("--out", default=str(ROOT / "releases"))
    b.add_argument("--base-url",
                   default="https://wamx-release-1556589447.cos.ap-chengdu.myqcloud.com")
    b.add_argument("--expect-commit", default="",
                   help="要求构建对应的 git commit 与 BUILD-INFO/仓库 HEAD 完全一致（不一致拒绝发布，"
                        "防止「包内源码不是预期提交」）")
    b.add_argument("--allow-version-mismatch", action="store_true")
    b.set_defaults(func=cmd_build)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
