"""更新签名密钥管理（minisign 兼容，Ed25519）—— **只在发布机/开发机用，绝不进程序包**。

用法：
    # 1) 生成一对密钥（只做一次；私钥文件请离线保管/备份，丢了就只能换新公钥随版本发）
    .venv/bin/python tools/wamx_update_key.py gen

    # 2) 查看公钥块（要贴进 backend/qcmix/update.py 的 UPDATE_PUBLIC_KEY）
    .venv/bin/python tools/wamx_update_key.py pub

默认私钥文件：`work/.keys/wamx-update-secret.json`（work/ 不进 Windows kit，也不参与发布）；
生成后会打印「把私钥复制到密码管理器/离线 U 盘」的提醒。**不要把私钥提交进仓库或发给任何人。**
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import _ed25519 as ed  # noqa: E402
from qcmix import minisign  # noqa: E402

DEFAULT_KEY = ROOT / "work" / ".keys" / "wamx-update-secret.json"


def cmd_gen(args) -> int:
    out = Path(args.out)
    if out.exists() and not args.force:
        print(f"密钥已存在：{out}（要重建请加 --force；重建后旧公钥作废）")
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    seed = secrets.token_bytes(32)
    key_id = secrets.token_bytes(8)
    pub = ed.publickey(seed)
    pub_text = minisign.encode_public_key(pub, key_id)
    payload = {"key_id": key_id.hex(), "public_key": pub.hex(), "secret_key": seed.hex(),
               "comment": "WAMX 更新签名私钥（minisign Ed）—— 离线保管，永不进程序包"}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass
    print("已生成密钥：", out)
    print("\n=== 公钥（贴进 backend/qcmix/update.py 的 UPDATE_PUBLIC_KEY）===")
    print(pub_text, end="")
    print("\n=== 签名私钥（上面的文件）===")
    print("• 请立刻复制到密码管理器 / 离线 U 盘，并确认它不在任何会发出去的地方；")
    print("• 丢了私钥 = 无法再签发更新（只能换公钥并发一版新客户端）；")
    print("• 泄露私钥 = 别人能伪造更新，必须换钥 + 立刻发版。")
    return 0


def cmd_pub(args) -> int:
    data = json.loads(Path(args.key).read_text(encoding="utf-8"))
    pub = bytes.fromhex(data["public_key"])
    key_id = bytes.fromhex(data["key_id"])
    print(minisign.encode_public_key(pub, key_id), end="")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="WAMX 更新签名密钥（minisign Ed）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="生成密钥对")
    g.add_argument("--out", default=str(DEFAULT_KEY))
    g.add_argument("--force", action="store_true")
    g.set_defaults(func=cmd_gen)
    p = sub.add_parser("pub", help="打印公钥块")
    p.add_argument("--key", default=str(DEFAULT_KEY))
    p.set_defaults(func=cmd_pub)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
