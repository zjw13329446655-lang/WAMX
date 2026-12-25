"""引用式片段。所有写入都在同一源锁和 SQLite 写事务内完成。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from . import db, library, media_paths, selection

SECOND = 1_000_000
MIN_LENGTH = SECOND // 2


def _tick(value, *, exact_end=None):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or number > 10**10:
            raise ValueError
        if exact_end is not None and number == Decimal(exact_end) / SECOND:
            return exact_end
        if number != number.quantize(Decimal(".01")):
            raise ValueError
        return int(number * SECOND)
    except (ValueError, InvalidOperation):
        raise ValueError("入点和出点须为非负秒数，最多两位小数") from None


def interval(item, start, end, *, to_end=False, relative=False):
    """UI 使用原片坐标。片段内相对坐标只在这里加一次偏移。"""
    offset = round((item["clip_in"] or 0) * SECOND) if relative else 0
    limit = round(item["duration" if relative else "source_duration"] * SECOND)
    a = _tick(start)
    b = _tick(end, exact_end=limit)
    if to_end:
        rounded = (Decimal(limit) / 10000).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        if b not in (limit, int(rounded)*10000, limit//10000*10000):
            raise ValueError("末尾读数已变化，请重新取点")
        b = limit
    if b > limit or a >= b:
        raise ValueError("入点须早于出点，且不能超过素材时长")
    if b-a < MIN_LENGTH:
        raise ValueError("裁剪片段至少 0.50 秒")
    return item["source_id"], a+offset, b+offset


def _reuse(conn, key, duration):
    source, start, end = key
    if start == 0 and end == round(duration * SECOND):
        return source
    row = conn.execute("SELECT id FROM clips WHERE source_id=? AND start_us=? AND end_us=?", key).fetchone()
    return row[0] if row else None


def _create(conn, item, key):
    # 物理源必须已存在，因此 media 的序列也已存在。不依赖 SQLite RETURNING 版本。
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='media'").fetchone()
    if not seq or seq[0] >= 2**53-1:
        raise ValueError("素材编号不可用，请检查素材库")
    mid = seq[0]+1
    conn.execute("UPDATE sqlite_sequence SET seq=? WHERE name='media'", (mid,))
    # 删除较早的片段后不回收显示编号，连续保存无需反复遍历全部同源区间。
    conn.execute("INSERT INTO clip_numbers VALUES(?,1) ON CONFLICT(source_id) "
                 "DO UPDATE SET last_number=last_number+1", (key[0],))
    number = conn.execute("SELECT last_number FROM clip_numbers WHERE source_id=?", (key[0],)).fetchone()[0]
    name = f"{item['source_name']} · 裁剪 {number:02d}"
    conn.execute("INSERT INTO clips(id,source_id,start_us,end_us,folder_id,name) VALUES(?,?,?,?,?,?)",
                 (mid, *key, item["folder_id"], name))
    conn.execute("INSERT INTO media_tags(media_id,tag_id) SELECT ?,tag_id FROM media_tags WHERE media_id=?",
                 (mid, item["id"]))
    return mid


def _receipt(conn, token, intent, write):
    if not token:
        return write()
    if len(token) > 128:
        raise ValueError("请求编号过长")
    digest = selection.digest(intent)
    old = conn.execute("SELECT digest,reply FROM selection_receipts WHERE token=?", (token,)).fetchone()
    if old:
        if old[0] != digest:
            raise ValueError("本次操作已提交，请刷新后再操作")
        return json.loads(old[1])
    reply = write()
    if reply.get("action") not in ("conflict", "unchanged"):
        conn.execute("INSERT INTO selection_receipts VALUES(?,?,?)",
                     (token, digest, json.dumps(reply, ensure_ascii=False)))
    return reply


def _slot(conn, sid):
    row = conn.execute("SELECT * FROM slots WHERE id=?", (sid,)).fetchone()
    if not row:
        raise ValueError("槽位已移除，请刷新框架")
    return row


def _available(conn, item, cache):
    source = item["source_id"]
    if source not in cache:
        try:
            library._check_not_splitting(conn, item)
            cache[source] = media_paths.readable(conn, source, Path(item["abs_path"]), item["status"])
        except ValueError:
            cache[source] = False
    return cache[source]


def _next_position(conn, sid):
    return conn.execute("SELECT COALESCE(MAX(position),-1)+1 FROM candidates WHERE slot_id=?", (sid,)).fetchone()[0]


def _append(conn, sid, mid, pos, letter=""):
    return conn.execute("INSERT INTO candidates(slot_id,media_id,position,letter) VALUES(?,?,?,?)",
                        (sid, mid, pos, letter)).lastrowid


def _candidates(conn, sid, source=None):
    sql = ("SELECT c.*,m.source_id,m.source_duration,m.duration,m.clip_in,m.clip_out "
           "FROM candidates c CROSS JOIN media_items m ON m.id=c.media_id WHERE c.slot_id=? "
           "AND m.id IN (SELECT media_id FROM candidates WHERE slot_id=?) ")
    args = [sid, sid]
    if source is not None:
        sql += "AND m.source_id=? "
        args.append(source)
    return [dict(r) for r in conn.execute(sql+"ORDER BY c.position,c.id", args)]


def _save(conn, spec):
    item = library.get_media(conn, spec["media_id"])
    if not item or not _available(conn, item, {}):
        raise ValueError("原片不可用、已变化或正在拆条，请重新检查或关联后再保存")
    if not item["source_duration"]:
        raise ValueError("未取得原片时长，请重新检查")
    key = interval(item, spec["start"], spec["end"], to_end=spec.get("to_end"), relative=spec.get("relative"))
    mid = _reuse(conn, key, item["source_duration"])
    reply = dict(media_id=mid, reused=bool(mid), action="saved", groups=[])
    sid, cid = spec.get("slot_id"), spec.get("candidate_id")
    letter = spec.get("letter", "")
    if letter not in ("", "a", "b", "c"):
        raise ValueError("分组无效，请选未分配、A、B 或 C")
    if sid is None and (cid is not None or letter):
        raise ValueError("未指定槽位")
    if sid is not None:
        _slot(conn, sid)
        rows = _candidates(conn, sid, item["source_id"])
        if cid is not None:
            current = next((c for c in rows if c["id"] == cid), None)
            expected = spec.get("expected") or {}
            if not current or current["media_id"] != item["id"] or any(
                k not in expected or expected[k] != current[k]
                for k in ("media_id", "letter", "position", "trim_in", "trim_out")
            ):
                raise ValueError("原候选已被修改或移除，请刷新后再裁剪")
            if selection.segment_key(current) == key and current["media_id"] == mid:
                return dict(reply, action="unchanged")
        reply["groups"] = [r["letter"] for r in rows if r["id"] != cid and selection.segment_key(r) == key]
        if reply["groups"] and not spec.get("allow_duplicate"):
            return dict(reply, action="conflict")
    if not mid:
        mid = _create(conn, item, key)
        reply["media_id"] = mid
    if cid is not None:
        conn.execute("UPDATE candidates SET media_id=?,trim_in=NULL,trim_out=NULL WHERE id=?", (mid, cid))
        reply.update(action="replaced", candidate_id=cid)
    elif sid is not None:
        added = _append(conn, sid, mid, _next_position(conn, sid), letter)
        reply.update(action="appended", candidate_id=added)
    return reply


def save(conn, spec):
    free = db.check_space(db.LIBRARY_ROOT, 4 << 20, "素材库")
    with media_paths.writing(conn):
        reply = _receipt(conn, spec.get("request_id"), ["clip", spec], lambda: _save(conn, spec))
        reply["media"] = library.get_media(conn, reply["media_id"]) if reply["media_id"] else None
        if reply["media_id"] and reply["media"] is None:
            raise ValueError("上次已保存的素材已被移出，请刷新后再操作")
        reply["space_level"] = 2 if free < 1 << 30 else 1 if free < 5 << 30 else 0
        reply["warning"] = (f"素材库所在磁盘仅余 {free // 1048576} MB，" +
                            ("请尽快释放空间" if reply["space_level"] == 2 else "请留意剩余空间")
                            if reply["space_level"] else "")
        return reply


class Usage:
    """只索引目标槽位。旧候选按最终取用区间匹配独立片段。"""
    def __init__(self, conn, sid):
        _slot(conn, sid)
        self.groups = defaultdict(list)
        self.partial = defaultdict(dict)
        self.ids = set()
        for c in _candidates(conn, sid):
            try:
                key = selection.segment_key(c)
            except ValueError:
                continue
            self.groups[key].append(c["letter"])
            source, start, end = key
            if start or end != round((c["source_duration"] or 0) * SECOND):
                self.partial[source][key] = dict(start=start/SECOND, end=end/SECOND, groups=self.groups[key])
            if c["clip_in"] is not None or c["trim_in"] is None:
                self.ids.add(c["media_id"])
            else:
                mid = _reuse(conn, key, c["source_duration"] or 0)
                if mid:
                    self.ids.add(mid)

    def attach(self, conn, items):
        cache = {}
        for item in items:
            groups = self.groups.get(selection.segment_key(item), [])
            ranges = self.partial.get(item["id"], {})
            item.update(added=bool(groups), groups=groups, ranges=list(ranges.values()),
                        available=_available(conn, item, cache))


def _rule_rows(conn, slot):
    rule = json.loads(slot["auto_rule"] or "{}")
    tags, ratio = rule.get("tags") or [], rule.get("ratio")
    sql = "SELECT m.* FROM media_items m WHERE m.kind='clip' AND m.status='ok'"
    args = []
    if ratio:
        sql += " AND m.ratio=?"
        args.append(ratio)
    if tags:
        marks = ",".join("?" * len(tags))
        sql += (" AND m.id IN (SELECT mt.media_id FROM media_tags mt JOIN tags t ON t.id=mt.tag_id "
                f"WHERE t.scope='media' AND t.name IN ({marks}))")
        args.extend(tags)
    cur = conn.execute(sql + " ORDER BY m.created_at DESC,m.id DESC", args)
    while batch := cur.fetchmany(200):
        yield from batch


def add(conn, sid, spec):
    preview = spec.get("preview")
    def write():
        slot = _slot(conn, sid)
        usage = Usage(conn, sid)
        existing = set(usage.groups)
        repeats = set(spec.get("repeat_ids", []))
        if repeats and (spec.get("rule") or not spec.get("request_id")):
            raise ValueError("请单独确认要再加的素材")
        if spec.get("rule"):
            rows = _rule_rows(conn, slot)
        else:
            rows = (conn.execute("SELECT * FROM media_items WHERE id=?", (i,)).fetchone()
                    for i in dict.fromkeys(spec["media_ids"]))
        pos = _next_position(conn, sid)
        added = skipped = unavailable = repeated = 0
        cache = {}
        for row in rows:
            if not row or not _available(conn, row, cache):
                unavailable += 1
                continue
            key = selection.segment_key(dict(row))
            if key in existing:
                if row["id"] not in repeats:
                    skipped += 1
                    continue
                repeated += 1
            if not preview:
                _append(conn, sid, row["id"], pos+added)
            existing.add(key)
            added += 1
        return dict(added=added, existing=skipped, unavailable=unavailable, repeated=repeated, reused=skipped)
    if preview:
        conn.execute("BEGIN")
        return write()
    with media_paths.writing(conn):
        return _receipt(conn, spec.get("request_id"), ["slot", sid, spec], write)


async def thumbnail(item, request=None):
    """可见卡片按需取帧。专用单线程，不占用 FastAPI 同步路由的工作线程池。"""
    import asyncio
    job = asyncio.get_running_loop().run_in_executor(_THUMBS, _extract, item)
    try:
        # 关闭弹窗、切页、换筛选后取消未开始的工作。已在抽取的最多一张。
        while request and not job.done():
            if await request.is_disconnected():
                return None
            await asyncio.wait([job], timeout=.15)
        return await job
    finally:
        job.cancel()


def _extract(item):
    try:
        path = Path(item["abs_path"])
        with db.connect() as conn:
            proof = media_paths.stored(conn, item["source_id"])
            if item["status"] != "ok" or not media_paths.matches(path, proof):
                return None
        t = item["clip_in"] + min(1, item["duration"]/2)
        key = selection.digest([item["source_id"], proof.get("sha256") or proof, t])
        dest = db.THUMB_DIR / f"clip-{key}.jpg"
        if dest.is_file() and dest.stat().st_size:
            return dest
        db.THUMB_DIR.mkdir(parents=True, exist_ok=True)
        db.check_space(db.THUMB_DIR, 128 << 20, "缩略图")
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=db.THUMB_DIR) as folder:
            tmp = Path(folder)/"frame.jpg"
            library.utils.run([library.utils.ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{t:.6f}",
                               "-i", str(path), "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(tmp)])
            if tmp.stat().st_size and media_paths.matches(path, proof):
                tmp.replace(dest)
                return dest
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        return None


_THUMBS = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clip-thumb")
