"""WAMX 热更新 · 上传发布物到腾讯 COS（开发机工具，需对象存储密钥；不进 Windows kit）。

链路：`tools/wamx_update_release.py build` 生成 `releases/` 目录（manifest + minisign 签名 + 产物）
      → 本工具上传到 COS → 客户端 `GET {base}/releases/{channel}/manifest.json` 验签后提示更新。

凭证（不要把密钥写进仓库/聊天；用环境变量或临时会话设置）：
    $env:WAMX_COS_SECRET_ID="AKID..."
    $env:WAMX_COS_SECRET_KEY="..."
    # 可选：$env:WAMX_COS_BUCKET="wamx-release-1556589447"；$env:WAMX_COS_REGION="ap-chengdu"

用法：
    # 预演（不联网，只列计划；顺带校验 manifest 签名）
    .venv/bin/python tools/wamx_update_upload.py upload --src releases --dry-run

    # 正式 stable 上传须使用 release_pipeline.py publish 并核对验收记录。

    # 上传「三态自测」用的 manifest（可选，放在 releases/test/ 下，不影响 stable）
    .venv/bin/python tools/wamx_update_upload.py upload \
        --src dist-release/test-manifests/01-update --dest-prefix releases/test --verify

    # 不需要密钥的「公网可读」检查（给任何人用）
    .venv/bin/python tools/wamx_update_upload.py check --key releases/stable/manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import minisign  # noqa: E402
from qcmix.update import DEFAULT_BASE_URL, UPDATE_PUBLIC_KEY  # noqa: E402

DEFAULT_BUCKET = "wamx-release-1556589447"
DEFAULT_REGION = "ap-chengdu"

CONTENT_TYPES = {
    ".json": "application/json; charset=utf-8",
    ".minisig": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".exe": "application/octet-stream",
    ".zip": "application/octet-stream",
    ".txt": "text/plain; charset=utf-8",
}
NO_CACHE_NAMES = {"manifest.json", "manifest.json.minisig"}


def public_base(bucket: str, region: str) -> str:
    return f"https://{bucket}.cos.{region}.myqcloud.com"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(src: Path, dest_prefix: str | None) -> list[tuple[Path, str]]:
    """返回 [(本地文件, COS key)]。

    - src 下存在 `releases/` 目录 → 按原结构镜像（key = 相对 src 的路径）；
    - 否则必须给 --dest-prefix，把 src 下所有文件打平上传到 `<prefix>/<文件名>`。
    """
    files = [p for p in sorted(src.rglob("*")) if p.is_file()]
    if not files:
        raise SystemExit(f"目录里没有文件：{src}")
    prefix = (dest_prefix or "").strip("/")
    has_releases = (src / "releases").is_dir()
    out: list[tuple[Path, str]] = []
    for p in files:
        rel = p.relative_to(src).as_posix()
        if has_releases:
            if not rel.startswith("releases/"):   # UPLOAD.md / public-key.txt 等本地辅助文件不上传
                continue
            out.append((p, rel))
        else:
            if not prefix:
                raise SystemExit("不是发布目录（缺少 releases/），请用 --dest-prefix 指定远端前缀")
            out.append((p, f"{prefix}/{p.name}"))
    return out


def verify_local_manifests(items: list[tuple[Path, str]]) -> None:
    """上传前用内置公钥自检 manifest 签名；坏签名直接拒绝上传。"""
    manifests = [(p, k) for p, k in items if p.name == "manifest.json"]
    if not manifests:
        print("· 本次没有 manifest.json（仅上传产物/杂项），跳过签名自检")
        return
    for path, _key in manifests:
        sig_path = path.with_name(path.name + ".minisig")
        if not sig_path.is_file():
            raise SystemExit(f"拒绝上传：{path} 缺少同名 .minisig")
        v = minisign.verify_payload(path.read_bytes(), sig_path.read_text(encoding="utf-8"),
                                    UPDATE_PUBLIC_KEY)
        if not v["ok"]:
            raise SystemExit(f"拒绝上传：manifest 签名校验失败（{v['reason']}）")
        print(f"· manifest 签名校验通过：{path}（trusted comment：{v.get('trusted_comment')}）")


def make_client(bucket: str, region: str, timeout: int = 60, scheme: str = "https"):
    sid = os.environ.get("WAMX_COS_SECRET_ID", "").strip()
    skey = os.environ.get("WAMX_COS_SECRET_KEY", "").strip()
    if not sid or not skey:
        raise SystemExit("缺少密钥：请设置 WAMX_COS_SECRET_ID / WAMX_COS_SECRET_KEY（别写进仓库）")
    for env_name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        if os.environ.get(env_name):
            print(f"· 注意：检测到代理环境变量 {env_name}；若上传卡住/超时，可先 unset 它再试")
    try:
        from qcloud_cos import CosConfig, CosS3Client
    except ImportError:
        raise SystemExit("缺少依赖：先 uv pip install --python .venv/bin/python cos-python-sdk-v5")
    cfg = CosConfig(Region=region, SecretId=sid, SecretKey=skey, Scheme=scheme, Timeout=timeout)
    return CosS3Client(cfg)


def cmd_upload(args) -> int:
    src = Path(args.src).resolve()
    items = collect(src, args.dest_prefix)
    verify_local_manifests(items)
    base = public_base(args.bucket, args.region)

    print(f"\n== 计划上传 {len(items)} 个文件 → cos://{args.bucket}/{args.region}/ ==")
    for path, key in items:
        size = path.stat().st_size
        print(f"  {size/1024:10.1f} KB  {key}   sha256={sha256_file(path)[:16]}…")
    if args.dry_run:
        print("\n（--dry-run：只预演，不联网）")
        return 0

    if args.bucket.strip().rstrip(".").lower() == DEFAULT_BUCKET:
        for _, key in items:
            parts = key.replace("\\", "/").strip("/").split("/")
            if (any(x in ("", ".", "..") or "%" in x for x in parts)
                    or parts[:2] in (["releases", "stable"], ["releases", "locks"])):
                raise SystemExit("正式通道和发布锁仅允许由 release_pipeline.py 管理")

    print(f"· 连接 COS：{args.scheme}://{args.bucket}.cos.{args.region}.myqcloud.com（超时 {args.timeout}s）")
    client = make_client(args.bucket, args.region, timeout=args.timeout, scheme=args.scheme)
    for path, key in items:
        ctype = CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
        cache = "no-cache, max-age=60" if path.name in NO_CACHE_NAMES else "public, max-age=86400"
        size = path.stat().st_size
        print(f"  → 上传中 {key}（{size/1024:.1f} KB，超时 {args.timeout}s）…", flush=True)
        try:
            if size <= 5 * 1024 * 1024:
                with path.open("rb") as fh:
                    client.put_object(Bucket=args.bucket, Key=key, Body=fh,
                                      ContentType=ctype, CacheControl=cache)
            else:
                client.upload_file(Bucket=args.bucket, Key=key, LocalFilePath=str(path),
                                   PartSize=4, MAXThread=4, ContentType=ctype, CacheControl=cache)
        except Exception as exc:
            msg = str(exc)
            print(f"  ✗ 上传失败：{key} → {exc}", flush=True)
            low = msg.lower()
            if any(k in low for k in ("accessdenied", "forbidden", "403", "not authorized", "not allowed")):
                print("    提示：密钥/子账号没有该桶的写权限（需要 cos:PutObject 等）；或桶策略限制了来源。")
            elif any(k in low for k in ("invalidaccesskeyid", "signaturedoesnotmatch", "secretid")):
                print("    提示：SecretId/SecretKey 不正确或已被禁用；重新复制（注意不要带空格）。")
            elif any(k in low for k in ("timeout", "timed out", "connect", "econn", "ssl", "resolve")):
                print("    提示：网络到 COS 不通/超时——先跑一次 curl 自检（见文档 §6.1），或检查代理设置；"
                      "报错为超时说明大概率是 PUT 出网被限制。")
            raise SystemExit(1)
        print(f"  ✓ 已上传 {key}（{ctype.split(';')[0]}, {cache}）", flush=True)

    print("\n== 公网地址（客户端用的就是这些）==")
    for _path, key in items:
        if key.endswith("manifest.json") or key.endswith(".minisig"):
            print(f"  {base}/{key}")
    if args.verify:
        return verify_public(base, [k for _p, k in items], items, timeout=args.timeout)
    return 0


def _fetch(url: str, timeout: float, attempts: int = 3) -> bytes:
    """GET + 重试（COS 默认 CDN 域名在某些宽带上 connect 很慢，重试能救回来）。"""
    import time
    import urllib.request
    last = None
    for i in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                data = r.read()
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
                return data
        except Exception as exc:
            last = exc
            if i < attempts:
                print(f"    （第 {i} 次失败：{exc}，{i*2}s 后重试）", flush=True)
                time.sleep(i * 2)
    raise last


def verify_public(base: str, keys: list[str], items: list[tuple[Path, str]], timeout: float = 30) -> int:
    print(f"\n== 公网可读校验（不带密钥，模拟客户端；单次超时 {timeout:.0f}s、最多 3 次）==")
    by_key = {k: p for p, k in items}
    bad = 0
    for key in keys:
        url = f"{base}/{key}"
        try:
            data = _fetch(url, timeout)
            code = 200
        except Exception as exc:
            print(f"  ✗ {key}：{exc}")
            bad += 1
            continue
        ok = code == 200 and sha256_file(by_key[key]) == hashlib.sha256(data).hexdigest()
        print(f"  {'✓' if ok else '✗'} {key}  HTTP {code}  {len(data)}B  sha256一致={ok}")
        if not ok:
            bad += 1
    return 0 if bad == 0 else 1


def cmd_check(args) -> int:
    """公网可读检查（无需密钥）：GET 一个 key，打印状态/大小/sha256（带重试）。"""
    base = public_base(args.bucket, args.region)
    url = f"{base}/{args.key.lstrip('/')}"
    print(f"GET {url}（超时 {args.timeout}s、最多 3 次）")
    try:
        data = _fetch(url, args.timeout)
        print(f"  HTTP 200  {len(data)}B  sha256={hashlib.sha256(data).hexdigest()[:16]}…")
        return 0
    except Exception as exc:
        print(f"  ✗ 失败：{exc}")
        print("  若 403/404：确认桶权限为「公有读私有写」、对象已上传、key 拼写正确。")
        print("  若 connect/read timeout：本机到 COS 默认 CDN 域名很慢（换网络/热点再试，或调大 --timeout）。")
        return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="WAMX 热更新发布物上传（腾讯 COS）")
    ap.add_argument("--bucket", default=os.environ.get("WAMX_COS_BUCKET", DEFAULT_BUCKET))
    ap.add_argument("--region", default=os.environ.get("WAMX_COS_REGION", DEFAULT_REGION))
    sub = ap.add_subparsers(dest="cmd", required=True)

    up = sub.add_parser("upload", help="上传发布目录 / 指定目录到 COS")
    up.add_argument("--src", required=True)
    up.add_argument("--dest-prefix", default="")
    up.add_argument("--dry-run", action="store_true")
    up.add_argument("--verify", action="store_true", help="上传后不带密钥校验公网可读 + sha256")
    up.add_argument("--timeout", type=int, default=int(os.environ.get("WAMX_COS_TIMEOUT", "60")),
                    help="COS 请求超时秒数（默认 60；卡住时可用 15 快速失败）")
    up.add_argument("--scheme", default="https", choices=["https", "http"], help="默认 https")
    up.set_defaults(func=cmd_upload)

    ck = sub.add_parser("check", help="公网可读检查（无需密钥）")
    ck.add_argument("--key", required=True, help="对象 key，如 releases/stable/manifest.json")
    ck.add_argument("--timeout", type=float, default=30, help="单次 GET 超时秒数（默认 30）")
    ck.set_defaults(func=cmd_check)

    args = ap.parse_args()
    if not getattr(args, "timeout", None):
        args.timeout = 60
    print(f"桶：{args.bucket}  区域：{args.region}  公网根：{public_base(args.bucket, args.region)}")
    if args.bucket == DEFAULT_BUCKET and args.region == DEFAULT_REGION:
        print(f"（默认值，与客户端内置下载根一致：{DEFAULT_BASE_URL}）")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
