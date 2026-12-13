"""C2 包装素材：水印 / 片尾 CTA 的图片资产（library/assets/）。

- 上传：PNG/JPG/JPEG/WEBP，单文件 ≤10MB；文件名走 C1 的命名清洗，重名自动 -2/-3；
- 记录：assets 表（id/name/path/kind/created_at），path 为库内相对路径（assets/xxx.png）；
- 删除：同时删库记录与文件；被任务引用的资产若文件缺失，渲染时降级跳过并记日志。
"""
from __future__ import annotations

from pathlib import Path

from . import db, naming

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_ASSET_BYTES = 10 * 1024 * 1024


def _human_size(n: int) -> str:
    return f"{n / 1024 / 1024:.1f}MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)}KB"


def list_assets(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, path, kind, created_at FROM assets ORDER BY id DESC"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["exists"] = (db.LIBRARY_ROOT / d["path"]).is_file()
        out.append(d)
    return out


def get_asset(conn, asset_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, name, path, kind, created_at FROM assets WHERE id = ?", (asset_id,)
    ).fetchone()
    return dict(row) if row else None


def save_asset(conn, filename: str, data: bytes) -> dict:
    """把上传的图片存进 library/assets/ 并登记；返回新资产 dict。"""
    original = Path(filename or "图片").name
    ext = Path(original).suffix.lower()
    if ext not in IMAGE_EXTS:
        raise ValueError("只支持 PNG / JPG / WEBP 图片")
    if not data:
        raise ValueError("文件是空的")
    if len(data) > MAX_ASSET_BYTES:
        raise ValueError(f"图片不能超过 10MB（当前 {_human_size(len(data))}）")
    base = naming.sanitize_stem(Path(original).stem, fallback="包装素材")
    db.ASSET_DIR.mkdir(parents=True, exist_ok=True)
    path = db.ASSET_DIR / f"{base}{ext}"
    n = 1
    while path.exists():
        n += 1
        path = db.ASSET_DIR / f"{base}-{n}{ext}"
    path.write_bytes(data)
    rel = path.relative_to(db.LIBRARY_ROOT).as_posix()
    cur = conn.execute(
        "INSERT INTO assets (name, path, kind) VALUES (?, ?, 'image')", (path.stem, rel)
    )
    conn.commit()
    return {"id": cur.lastrowid, "name": path.stem, "path": rel, "kind": "image", "exists": True}


def delete_asset(conn, asset_id: int, remove_file: bool = True) -> bool:
    row = conn.execute("SELECT id, path FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if row is None:
        return False
    if remove_file:
        try:
            (db.LIBRARY_ROOT / row["path"]).unlink(missing_ok=True)
        except OSError:
            pass
    conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    conn.commit()
    return True


def asset_file(conn, asset_id: int) -> Path | None:
    row = conn.execute("SELECT path FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if row is None:
        return None
    p = db.LIBRARY_ROOT / row["path"]
    return p if p.is_file() else None
