"""音乐库：BGM 音频资产（library/music/，用户可见目录，随库备份/迁移）。

- 上传：MP3 / WAV / M4A / AAC / FLAC，单文件 ≤50MB；ffprobe 读时长 / 采样率 / 声道，
  探测失败或没有音频流 → 「无法识别的音频文件」，时长 <0.5s 拒绝；
- 文件名走 naming.sanitize_stem 清洗，同目录重名自动 -2 / -3；
- 记录：music 表，path 存相对 LIBRARY_ROOT 的 posix 路径（music/xxx.mp3）；
- 标签：复用现有 tags 表 + music_tags 关联（不污染 media_tags）；
- 删除：同时删库记录、music_tags 与文件；被任务引用时渲染降级跳过（引用校验在任务侧，
  本层保持简单）。
"""
from __future__ import annotations

import uuid
from pathlib import Path

from . import db, naming, utils

AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac"}
MAX_MUSIC_BYTES = 50 * 1024 * 1024
MIN_MUSIC_SECONDS = 0.5
NAME_MAX = 120

MUSIC_FIELDS = (
    "id", "name", "path", "duration", "size_bytes", "sample_rate", "channels", "created_at",
)
_SORT_SQL = {
    "recent": "m.created_at DESC, m.id DESC",
    "name": "m.name COLLATE NOCASE ASC, m.id ASC",
    "duration": "COALESCE(m.duration, 0) ASC, m.name COLLATE NOCASE ASC, m.id ASC",
}


def _human_size(n: int) -> str:
    return f"{n / 1024 / 1024:.1f}MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)}KB"


def _attach_tags(conn, items: list[dict]) -> None:
    """给列表/单条补 tags: [{id,name,color}]（复用 tags 表，一次查询批量挂）。"""
    if not items:
        return
    ids = [i["id"] for i in items]
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT mt.music_id AS mid, t.id, t.name, t.color FROM music_tags mt "
        f"JOIN tags t ON t.id = mt.tag_id WHERE mt.music_id IN ({marks}) "
        f"ORDER BY t.sort_order, t.name, t.id",
        ids,
    ).fetchall()
    by_music: dict[int, list] = {}
    for r in rows:
        by_music.setdefault(r["mid"], []).append(
            {"id": r["id"], "name": r["name"], "color": r["color"]}
        )
    for i in items:
        i["tags"] = by_music.get(i["id"], [])


def _decorate(conn, items: list[dict]) -> list[dict]:
    for i in items:
        i["exists"] = (db.LIBRARY_ROOT / i["path"]).is_file()
    _attach_tags(conn, items)
    return items


def list_music(conn, q: str = "", tag_id: int | None = None, sort: str = "recent") -> list[dict]:
    """音乐列表：q 按名称模糊、tag_id 过滤、sort=recent/name/duration（未知值回落 recent）。"""
    where, params = [], []
    q = (q or "").strip()
    if q:
        where.append("m.name LIKE ?")
        params.append(f"%{q}%")
    if tag_id is not None:
        where.append("m.id IN (SELECT music_id FROM music_tags WHERE tag_id = ?)")
        params.append(int(tag_id))
    w = ("WHERE " + " AND ".join(where)) if where else ""
    order = _SORT_SQL.get((sort or "recent").strip().lower(), _SORT_SQL["recent"])
    rows = conn.execute(
        f"SELECT {', '.join('m.' + f for f in MUSIC_FIELDS)} FROM music m {w} ORDER BY {order}",
        params,
    ).fetchall()
    return _decorate(conn, [dict(r) for r in rows])


def get_music(conn, music_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {', '.join(MUSIC_FIELDS)} FROM music WHERE id = ?", (music_id,)
    ).fetchone()
    if row is None:
        return None
    return _decorate(conn, [dict(row)])[0]


def _probe_audio(path: Path) -> dict:
    """ffprobe 读音频参数；没有音频流 / 探测失败都算「无法识别的音频文件」。"""
    try:
        info = utils.probe(path)
    except Exception:
        raise ValueError("无法识别的音频文件") from None
    streams = info.get("streams") or []
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise ValueError("无法识别的音频文件")
    fmt = info.get("format") or {}
    try:
        duration = float(fmt.get("duration") or audio.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration < MIN_MUSIC_SECONDS:
        raise ValueError("音频时长不足 0.5 秒")

    def _int(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    return {
        "duration": round(duration, 3),
        "sample_rate": _int(audio.get("sample_rate")),
        "channels": _int(audio.get("channels")),
    }


def save_music(conn, filename: str, data: bytes) -> dict:
    """把上传的音频复制进 library/music/ 并登记；返回新音乐 dict。"""
    original = Path(filename or "音乐").name
    ext = Path(original).suffix.lower()
    if ext not in AUDIO_EXTS:
        raise ValueError("只支持 MP3 / WAV / M4A / AAC / FLAC 音频")
    if not data:
        raise ValueError("文件是空的")
    if len(data) > MAX_MUSIC_BYTES:
        raise ValueError(f"音乐不能超过 50MB（当前 {_human_size(len(data))}）")
    db.MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    # 先落临时文件让 ffprobe 探测（探测失败不留垃圾），通过后再改名进库。
    tmp = db.MUSIC_DIR / f".upload-{uuid.uuid4().hex}{ext}"
    try:
        tmp.write_bytes(data)
        meta = _probe_audio(tmp)
        base = naming.sanitize_stem(Path(original).stem, fallback="音乐")
        n = 0
        while True:
            n += 1
            stem = base if n == 1 else f"{base}-{n}"
            path = db.MUSIC_DIR / f"{stem}{ext}"
            rel = path.relative_to(db.LIBRARY_ROOT).as_posix()
            dup = conn.execute("SELECT 1 FROM music WHERE path = ?", (rel,)).fetchone()
            if not path.exists() and dup is None:
                break
            if n > 999:
                raise ValueError("同名音乐过多，请先清理音乐库")
        tmp.replace(path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        cur = conn.execute(
            "INSERT INTO music (name, path, duration, size_bytes, sample_rate, channels) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (path.stem, rel, meta["duration"], len(data), meta["sample_rate"], meta["channels"]),
        )
        conn.commit()
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return get_music(conn, cur.lastrowid)


def _clean_tag_ids(conn, tag_ids) -> list[int]:
    """校验标签存在且属于音乐标签域（scope='music'）并去重；返回干净的 id 列表。"""
    out: list[int] = []
    for raw in tag_ids or []:
        try:
            tid = int(raw)
        except (TypeError, ValueError):
            raise ValueError("标签不存在") from None
        row = conn.execute("SELECT scope FROM tags WHERE id = ?", (tid,)).fetchone()
        if row is None or row["scope"] != "music":
            raise ValueError("标签不存在（音乐库与素材库标签已分开）")
        if tid not in out:
            out.append(tid)
    return out


def set_tags(conn, music_id: int, tag_ids) -> None:
    """整组替换某首音乐的标签（先校验 music 与全部 tag 存在，再一次性写）。"""
    if conn.execute("SELECT 1 FROM music WHERE id = ?", (music_id,)).fetchone() is None:
        raise ValueError("音乐不存在")
    ids = _clean_tag_ids(conn, tag_ids)
    conn.execute("DELETE FROM music_tags WHERE music_id = ?", (music_id,))
    conn.executemany(
        "INSERT INTO music_tags (music_id, tag_id) VALUES (?, ?)",
        [(music_id, tid) for tid in ids],
    )
    conn.commit()


def update_music(conn, music_id: int, name: str | None = None, tag_ids=None) -> dict:
    """改名 / 改标签（只改展示名，不移动文件）；None = 该字段不动。"""
    if conn.execute("SELECT 1 FROM music WHERE id = ?", (music_id,)).fetchone() is None:
        raise ValueError("音乐不存在")
    new_name = None
    if name is not None:
        new_name = str(name).strip()
        if not (1 <= len(new_name) <= NAME_MAX):
            raise ValueError(f"名称需为 1–{NAME_MAX} 个字符")
    new_tags = _clean_tag_ids(conn, tag_ids) if tag_ids is not None else None
    if new_name is not None:
        conn.execute("UPDATE music SET name = ? WHERE id = ?", (new_name, music_id))
    if new_tags is not None:
        conn.execute("DELETE FROM music_tags WHERE music_id = ?", (music_id,))
        conn.executemany(
            "INSERT INTO music_tags (music_id, tag_id) VALUES (?, ?)",
            [(music_id, tid) for tid in new_tags],
        )
    conn.commit()
    return get_music(conn, music_id)


def delete_music(conn, music_id: int, remove_file: bool = True) -> bool:
    row = conn.execute("SELECT id, path FROM music WHERE id = ?", (music_id,)).fetchone()
    if row is None:
        return False
    if remove_file:
        try:
            (db.LIBRARY_ROOT / row["path"]).unlink(missing_ok=True)
        except OSError:
            pass
    conn.execute("DELETE FROM music_tags WHERE music_id = ?", (music_id,))
    conn.execute("DELETE FROM music WHERE id = ?", (music_id,))
    conn.commit()
    return True


def music_file(conn, music_id: int) -> Path | None:
    row = conn.execute("SELECT path FROM music WHERE id = ?", (music_id,)).fetchone()
    if row is None:
        return None
    p = db.LIBRARY_ROOT / row["path"]
    return p if p.is_file() else None
