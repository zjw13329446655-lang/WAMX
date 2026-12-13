"""minisign 兼容格式（`Ed` = 纯 Ed25519，无预哈希）—— 更新 manifest 的签名/校验。

格式与 minisign / rsign 一致，便于以后直接用官方工具复核：

    公钥文件：两行
        untrusted comment: minisign public key <KEYID 大写 hex>
        base64("Ed" + key_id[8] + public_key[32])          # 42 字节

    签名文件：四行
        untrusted comment: signature from minisign secret key
        base64("Ed" + key_id[8] + signature[64])           # 74 字节
        trusted comment: <任意文本，会一起被签名>
        base64(global_signature[64])                       # Ed25519(sig[64] || trusted_comment_utf8)

只支持 `Ed`（本项目的 manifest 只有几 KB）；`ED`（Blake2b 预哈希）显式拒绝，避免「看起来校验过」。
私钥（seed）永远不进程序：只在发布工具里出现，程序端只有公钥。
"""
from __future__ import annotations

import base64

from . import _ed25519 as ed

ALG = b"Ed"
UNTRUSTED_SIG = "signature from minisign secret key"


def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.strip())


def format_key_id(key_id: bytes) -> str:
    return key_id.hex().upper()


def encode_public_key(public_key: bytes, key_id: bytes, comment: str | None = None) -> str:
    if len(public_key) != 32 or len(key_id) != 8:
        raise ValueError("public_key 必须 32 字节、key_id 必须 8 字节")
    comment = comment or f"minisign public key {format_key_id(key_id)}"
    return (
        f"untrusted comment: {comment}\n"
        f"{_b64e(ALG + key_id + public_key)}\n"
    )


def parse_public_key(text: str) -> dict:
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValueError("公钥文件格式不对（需要注释行 + base64 行）")
    raw = _b64d(lines[1])
    if len(raw) != 42 or raw[:2] != ALG:
        raise ValueError("公钥不是 Ed 格式（只支持 minisign 'Ed'）")
    return {"key_id": raw[2:10], "public_key": raw[10:42],
            "comment": lines[0].removeprefix("untrusted comment:").strip()}


def parse_signature(text: str) -> dict:
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValueError("签名文件格式不对（缺少签名行）")
    raw = _b64d(lines[1])
    if len(raw) != 74 or raw[:2] != ALG:
        raise ValueError("签名不是 Ed 格式（只支持 minisign 'Ed'）")
    out = {"key_id": raw[2:10], "signature": raw[10:74],
           "trusted_comment": None, "global_signature": None}
    if len(lines) >= 4:
        tc = lines[2]
        if not tc.startswith("trusted comment:"):
            raise ValueError("第三行应为 'trusted comment: ...'")
        out["trusted_comment"] = tc[len("trusted comment:"):].strip()
        out["global_signature"] = _b64d(lines[3])
    return out


def sign_payload(message: bytes, secret_key: bytes, public_key: bytes, key_id: bytes,
                 trusted_comment: str) -> str:
    """生成 minisign 兼容签名文本（发布工具用；私钥只在发布机出现）。"""
    sig = ed.signature(message, secret_key, public_key)
    gsig = ed.signature(sig + trusted_comment.encode("utf-8"), secret_key, public_key)
    return (
        f"untrusted comment: {UNTRUSTED_SIG}\n"
        f"{_b64e(ALG + key_id + sig)}\n"
        f"trusted comment: {trusted_comment}\n"
        f"{_b64e(gsig)}\n"
    )


def verify_payload(message: bytes, signature_text: str, public_key_text: str) -> dict:
    """校验签名；返回 {ok, reason, key_id, trusted_comment}。不抛异常。"""
    try:
        pub = parse_public_key(public_key_text)
    except Exception as e:
        return {"ok": False, "reason": f"公钥解析失败：{e}"}
    try:
        sig = parse_signature(signature_text)
    except Exception as e:
        return {"ok": False, "reason": f"签名解析失败：{e}"}

    if sig["key_id"] != pub["key_id"]:
        return {"ok": False, "reason": "签名 key id 与内置公钥不匹配"}
    if not ed.checkvalid(sig["signature"], message, pub["public_key"]):
        return {"ok": False, "reason": "manifest 签名无效"}
    if sig["trusted_comment"] is None or sig["global_signature"] is None:
        return {"ok": False, "reason": "缺少 trusted comment 或全局签名（不接受裸签名）"}
    if not ed.checkvalid(sig["global_signature"],
                         sig["signature"] + sig["trusted_comment"].encode("utf-8"),
                         pub["public_key"]):
        return {"ok": False, "reason": "全局签名（trusted comment）无效"}
    return {"ok": True, "reason": "", "key_id": sig["key_id"],
            "trusted_comment": sig["trusted_comment"]}
