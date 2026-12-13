"""更新发布流水线（一期）：构建产物 → manifest.json → minisign 签名 → 本地 releases 目录。

目录约定（与后端 `backend/qcmix/update.py` 一致，上传到 COS 根）：

    {base}/releases/{channel}/manifest.json
    {base}/releases/{channel}/manifest.json.minisig
    {base}/releases/{channel}/{version}/{安装包或程序包}

manifest 结构（schema=1）：

    {
      "schema": 1,
      "channel": "stable",
      "version": "0.9.0",
      "published_at": "2026-12-13T10:00:00+08:00",
      "notes": "修复…",
      "min_supported": "0.1.0",
      "mandatory": true,
      "files": [
        {"kind": "installer", "name": "WAMX_0.9.0_x64-setup.exe", "size": 123,
         "sha256": "…", "path": "releases/stable/0.9.0/WAMX_0.9.0_x64-setup.exe"},
        {"kind": "program", "name": "wamx-program-0.9.0.zip", "size": 456, "sha256": "…",
         "path": "releases/stable/0.9.0/wamx-program-0.9.0.zip"}
      ]
    }

签名用 minisign（Ed25519，「Ed」）：
    manifest.json.minisig = 74 字节包（"Ed"+keyid+64B 签名）+ trusted comment + 全局签名；
    trusted comment 固定为 `WAMX update manifest v{version} ({channel})` —— 后端会校验前缀与版本。

用法（发版时）：
    .venv/bin/python tools/wamx_update_release.py build \
        --artifacts dist-release/0.9.0 \
        --version 0.9.0 --channel stable --notes "首个公测版" \
        --out releases
然后按 `<out>/UPLOAD.md` 里的 coscli 命令上传（需要对象存储密钥，仓库里不放）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import minisign  # noqa: E402
from qcmix.version import __version__ as CODE_VERSION  # noqa: E402

DEFAULT_KEY = ROOT / "work" / ".keys" / "wamx-update-secret.json"
SCHEMA = 1


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files(artifacts: Path) -> list[dict]:
    """按文件名识别产物：`*setup*.exe` = 安装器，`*program*.zip` = 程序包（二期自动替换用）。"""
    out: list[dict] = []
    for p in sorted(artifacts.rglob("*")):
        if not p.is_file():
            continue
        name = p.name
        low = name.lower()
        if low.endswith(".exe") and "setup" in low:
            kind = "installer"
        elif low.endswith(".zip") and "program" in low:
            kind = "program"
        else:
            continue
        out.append({"kind": kind, "name": name, "size": p.stat().st_size,
                    "sha256": sha256_file(p), "_src": p})
    return out


def build_manifest(version: str, channel: str, notes: str, min_supported: str,
                   files: list[dict], mandatory: bool = True) -> dict:
    def pub(item: dict) -> dict:
        return {"kind": item["kind"], "name": item["name"], "size": item["size"],
                "sha256": item["sha256"],
                "path": f"releases/{channel}/{version}/{item['name']}"}

    return {
        "schema": SCHEMA,
        "channel": channel,
        "version": version,
        "published_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "notes": notes.strip(),
        # 强制更新（2026-12-13 产品拍板）：默认 true；客户端据此去掉「稍后」
        "mandatory": bool(mandatory),
        "min_supported": min_supported,
        "files": [pub(f) for f in files],
    }


def cmd_build(args) -> int:
    artifacts = Path(args.artifacts)
    if not artifacts.is_dir():
        print(f"产物目录不存在：{artifacts}")
        return 2

    if args.version != CODE_VERSION and not args.allow_version_mismatch:
        print(f"版本不一致：--version {args.version} 与 backend/qcmix/version.py 的 {CODE_VERSION} 不同。")
        print("先改 backend/qcmix/version.py、tauri.conf.json、pyproject.toml，或加 --allow-version-mismatch 明确放行。")
        return 2

    files = collect_files(artifacts)
    if not files:
        print(f"没找到可发布产物（*setup*.exe / *program*.zip）：{artifacts}")
        return 2
    if not any(f["kind"] == "installer" for f in files):
        print("缺少 installer（*setup*.exe）—— 一期客户端用它做下载链接")
        return 2

    notes = args.notes
    if args.notes_file:
        notes = Path(args.notes_file).read_text(encoding="utf-8")
    manifest = build_manifest(args.version, args.channel, notes, args.min_supported, files,
                              mandatory=args.mandatory)
    body = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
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
        (target_dir / f["name"]).write_bytes(f["_src"].read_bytes())

    upload_md = Path(args.out) / "UPLOAD.md"
    upload_md.write_text(
        "\n".join([
            f"# 上传到 COS（{args.channel} / v{args.version}）",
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
    print("manifest：", out / "manifest.json")
    print("签名：", out / "manifest.json.minisig")
    for f in files:
        print(f"  {f['kind']:9s} {f['name']}  {f['size']/1024/1024:.1f} MB  sha256={f['sha256'][:16]}…")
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
    b.add_argument("--key", default=str(DEFAULT_KEY))
    b.add_argument("--out", default=str(ROOT / "releases"))
    b.add_argument("--base-url",
                   default="https://wamx-release-1556589447.cos.ap-chengdu.myqcloud.com")
    b.add_argument("--allow-version-mismatch", action="store_true")
    b.set_defaults(func=cmd_build)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
