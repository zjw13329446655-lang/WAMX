"""Ed25519 (RFC 8032) —— Python 3 移植版（仅用于更新 manifest 的离线签名校验）。

来源：`https://ed25519.cr.yp.to/python/ed25519.py`（public domain，D. J. Bernstein 等）。
移植点：bytes 取代 str、`/` 改 `//`、expmod/scalarmult 改**迭代 + 内置 pow**（更快且不爆栈）、
去掉与本项目无关的示例。算法（曲线参数、编码、签名/校验公式）未改。

为什么不用第三方库：更新校验必须跑在冻结后的 sidecar（PyInstaller）里，
而 Windows 构建机只从清华 PyPI 拉依赖 —— 多一个依赖就多一处构建风险，且这个问题只需要
「校验一次几 KB 的 manifest」，纯 Python 足够（本机实测 ≈50–100ms/次，结果还会缓存）。

安全边界：只做「更新 manifest 签名校验」（Ed25519 无预哈希，`Ed` 算法）；不做通用密码学用途。
"""
from __future__ import annotations

import hashlib

b = 256
q = 2**255 - 19
l = 2**252 + 27742317777372353535851937790883648493

_ENC = "little"


def H(m: bytes) -> bytes:
    return hashlib.sha512(m).digest()


def inv(x: int) -> int:
    return pow(x, q - 2, q)


def xrecover(y: int) -> int:
    xx = (y * y - 1) * inv(d * y * y + 1) % q
    x = pow(xx, (q + 3) // 8, q)
    if (x * x - xx) % q != 0:
        x = (x * I) % q
    if x % 2 != 0:
        x = q - x
    return x


d = -121665 * inv(121666) % q
I = pow(2, (q - 1) // 4, q)

By = 4 * inv(5) % q
Bx = xrecover(By) % q
B = (Bx, By)


def _add(P, Q):
    x1, y1 = P
    x2, y2 = Q
    k = d * x1 * x2 * y1 * y2 % q
    return (
        (x1 * y2 + x2 * y1) * inv(1 + k) % q,
        (y1 * y2 + x1 * x2) * inv(1 - k) % q,
    )


def _double(P):
    return _add(P, P)


def scalarmult(P, e: int):
    """P * e（迭代 double-and-add；e 任意非负整数）。"""
    Q = (0, 1)  # 单位元
    for i in range(e.bit_length() - 1, -1, -1):
        Q = _double(Q)
        if (e >> i) & 1:
            Q = _add(Q, P)
    return Q


def _encode_point(P) -> bytes:
    x, y = P
    return ((y % q) | ((x & 1) << (b - 1))).to_bytes(32, _ENC)


def _decode_point(s: bytes):
    if len(s) != 32:
        raise ValueError("public key / R 长度必须是 32 字节")
    y = int.from_bytes(s, _ENC) & ((1 << (b - 1)) - 1)
    x = xrecover(y)
    if (x & 1) != (int.from_bytes(s, _ENC) >> (b - 1)) & 1:
        x = q - x
    P = (x, y)
    if (-x * x + y * y - 1 - d * x * x * y * y) % q != 0:
        raise ValueError("decoding point that is not on curve")
    return P


def _clamp(h: bytes) -> int:
    a = int.from_bytes(h[:32], _ENC)
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a


def publickey(sk: bytes) -> bytes:
    """32 字节 seed → 32 字节公钥。"""
    if len(sk) != 32:
        raise ValueError("secret key(seed) 必须是 32 字节")
    h = H(sk)
    a = _clamp(h)
    return _encode_point(scalarmult(B, a))


def signature(m: bytes, sk: bytes, pk: bytes | None = None) -> bytes:
    """对任意 bytes 签名，返回 64 字节（R || S）。"""
    h = H(sk)
    a = _clamp(h)
    pk = publickey(sk) if pk is None else pk
    r = int.from_bytes(H(h[32:64] + m), _ENC) % l
    R = scalarmult(B, r)
    k = int.from_bytes(H(_encode_point(R) + pk + m), _ENC) % l
    S = (r + k * a) % l
    return _encode_point(R) + S.to_bytes(32, _ENC)


def checkvalid(s: bytes, m: bytes, pk: bytes) -> bool:
    """校验签名；返回 bool（不抛异常，方便调用方统一处理）。"""
    try:
        if len(s) != 64 or len(pk) != 32:
            return False
        R = _decode_point(s[:32])
        A = _decode_point(pk)
        S = int.from_bytes(s[32:], _ENC)
        if S >= l:
            return False
        k = int.from_bytes(H(s[:32] + pk + m), _ENC) % l
        return scalarmult(B, S) == _add(R, scalarmult(A, k))
    except Exception:
        return False
