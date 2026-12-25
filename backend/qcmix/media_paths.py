"""本机素材身份。扫描只向旧目录的同级查找，不根据文件名搜索磁盘。"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from . import db

# 持锁范围仅限提交与任务接手，不在锁内渲染或打包。SQLite 写锁串行化拆条和出片状态。
SOURCE_LOCK = threading.RLock()
BUSY = "正在拆条、出片、导出片段或发送剪映，请稍后重试"
ROWS = ("SELECT m.*, i.snapshot FROM media m "
        "LEFT JOIN media_identity i ON i.media_id=m.id ")
FILE_FIELDS = ("file_id", "size", "mtime_ns")


def _key(info) -> list[int]:
    # Windows 的 DirEntry.stat() 在部分 Python 版本会将 st_ino/st_dev 置零。
    # 此处和扫描同级目录时都使用 Path.stat()。
    return [info.st_dev, info.st_ino]


def _linked(info) -> bool:
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _version(info) -> dict:
    return dict(file_id=_key(info), size=info.st_size, mtime_ns=info.st_mtime_ns)


def same_file(a: dict, b: dict) -> bool:
    return bool(isinstance(a.get("file_id"), list) and len(a["file_id"]) == 2 and a["file_id"][1]
                and all(a.get(k) == b.get(k) for k in FILE_FIELDS))


def _stat(path: Path):
    info = path.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("请核对原文件，不能使用链接或目录")
    if not os.access(path, os.R_OK):
        raise PermissionError
    return info


def _directory_id(path: Path):
    info = path.lstat()
    if _linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("目录包含链接或不是文件夹")
    return _key(info)


def fingerprint(path: Path, info=None) -> str:
    """仅首次入库与定位时流式读取，防止跨盘用同大小、同时间的替换文件顶替。"""
    info = info or _stat(path)
    def unchanged(now):
        return _version(now) == _version(info) and now.st_ctime_ns == info.st_ctime_ns

    with path.open("rb") as src:
        if not unchanged(os.fstat(src.fileno())):
            raise ValueError("核对期间文件已变化")
        h = hashlib.sha256()
        while chunk := src.read(1024 * 1024):
            h.update(chunk)
        if not unchanged(os.fstat(src.fileno())):
            raise ValueError("核对期间文件已变化")
    if not unchanged(_stat(path)):
        raise ValueError("核对期间文件已变化")
    return h.hexdigest()


def _directories(path, cache=None):
    # 保存从盘符起的目录层次，可识别任意一层同级改名。
    cache = {} if cache is None else cache
    dirs = []
    for p in reversed(path.parents):
        if p not in cache:
            cache[p] = _directory_id(p)
        dirs.append(cache[p])
    return dirs


def snapshot(path: Path, *, hash_file=True, cache=None) -> dict:
    info = _stat(path)
    data = _version(info)
    data.update(dirs=_directories(path, cache), ctime_ns=info.st_ctime_ns)
    if hash_file:
        data["sha256"] = fingerprint(path, info)
    return data


def remember(conn, mid: int, data: dict) -> None:
    conn.execute("INSERT INTO media_identity(media_id,file_key,snapshot) VALUES(?,?,?) "
                 "ON CONFLICT(media_id) DO UPDATE SET file_key=excluded.file_key,snapshot=excluded.snapshot",
                 (mid, json.dumps(data["file_id"]), json.dumps(data, ensure_ascii=False)))


def stored(conn, mid: int) -> dict:
    row = conn.execute("SELECT snapshot FROM media_identity WHERE media_id=?", (mid,)).fetchone()
    return json.loads(row[0]) if row else {}


def matches(path: Path, saved: dict, *, info=None, cache=None) -> bool:
    """预览/选片读取前复核。旧库尚无身份证据时仍遵循原路径和状态。"""
    try:
        info = info or _stat(path)
        if not saved:
            return True
        _directories(path, cache)
        if _version(info) != {k: saved.get(k) for k in FILE_FIELDS}:
            return False
        # 包括 Unix 上原地写入后把 mtime 调回旧值的情况。
        if (saved.get("sha256") and info.st_ctime_ns != saved.get("ctime_ns")
                and fingerprint(path, info) != saved["sha256"]):
            return False
        return True
    except (OSError, ValueError):
        return False


def readable(conn, mid: int, path: Path, status: str) -> bool:
    return status == "ok" and matches(path, stored(conn, mid))


def busy(conn) -> bool:
    from . import clip_export, jianying
    return bool(conn.execute("SELECT 1 FROM tasks WHERE status IN ('running','cancelling') LIMIT 1").fetchone()
                or conn.execute("SELECT 1 FROM media WHERE split_status='processing' LIMIT 1").fetchone()
                or jianying.using_sources() or clip_export.using_sources())


@contextmanager
def writing(conn):
    """可以从已有写事务进入。任何一条失败时回滚整次路径变更。"""
    with SOURCE_LOCK:
        own = not conn.in_transaction
        if own:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute("SAVEPOINT source_change")
        try:
            yield
            conn.execute("RELEASE source_change")
            if own:
                conn.commit()
        except Exception:
            if own:
                conn.rollback()
            else:
                conn.execute("ROLLBACK TO source_change")
                conn.execute("RELEASE source_change")
            raise


def _missing_status(path: Path) -> str:
    # 断开的盘、网络目录和拒绝访问不能当作文件已删除。
    if path.drive.startswith("\\\\") or not Path(path.anchor).is_dir():
        return "offline"
    if len(path.parts) > 2 and path.parts[1] == "Volumes" and not Path(*path.parts[:3]).is_dir():
        return "offline"
    return "missing"


class Neighbours:
    """一批素材共用目录查询结果，仅枚举发生改名那一级的直接子目录。"""

    def __init__(self):
        self.dirs = {}
        self.children = {}
        self.renames = {}
        self.spelling = {}

    def corrected_case(self, path: Path):
        """大小写不敏感的卷上，旧拼写仍能打开。每个父目录只取一次真实拼写。"""
        folder = path.parent
        if folder not in self.spelling:
            actual = folder
            try:
                if os.name == "nt":
                    actual = folder.resolve(strict=True)
                elif sys.platform == "darwin":
                    import fcntl
                    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        value = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
                        actual = Path(os.fsdecode(value.split(b"\0", 1)[0]))
                    finally:
                        os.close(fd)
            except (OSError, AttributeError, ValueError):
                pass
            change = None
            if str(actual) != str(folder) and str(actual).casefold() == str(folder).casefold():
                different = [i for i, (a, b) in enumerate(zip(folder.parts, actual.parts)) if a != b]
                if len(different) == 1:
                    end = different[0] + 1
                    change = Path(*folder.parts[:end]), Path(*actual.parts[:end])
            self.spelling[folder] = change
        return self.spelling[folder]

    def find(self, path: Path, saved: dict) -> tuple[Path, Path, Path] | None:
        parents = list(reversed(path.parents))
        dirs = saved.get("dirs") or []
        if len(parents) != len(dirs) or not saved["file_id"][1]:
            return None
        for index, folder in enumerate(parents):
            if folder in self.renames:
                new = self.renames[folder]
                return (folder, new, new / path.relative_to(folder)) if new else None
            try:
                if folder not in self.dirs:
                    self.dirs[folder] = _directory_id(folder)
                if self.dirs[folder] != dirs[index]:
                    return None
            except FileNotFoundError:
                if not index or not dirs[index][1] or not dirs[index-1][1]:
                    return None
                parent = folder.parent
                if parent not in self.children:
                    children = {}
                    for child in parent.iterdir():
                        try:
                            key = tuple(_directory_id(child))
                        except (OSError, ValueError):
                            continue
                        children.setdefault(key, []).append(child)
                    self.children[parent] = children
                options = self.children[parent].get(tuple(dirs[index]), [])
                new = options[0] if len(options) == 1 else None
                self.renames[folder] = new
                return (folder, new, new / path.relative_to(folder)) if new else None
        return None


def relocated(old_path: Path, saved: dict, current: dict, *, verified: bool) -> dict:
    # 历史剪辑记录保持原样。只沿连续、已验证的原件链接受旧路径。
    if verified:
        previous = {k: saved[k] for k in FILE_FIELDS}
        previous["path"] = str(old_path)
        current["previous"] = list(saved.get("previous", []))
        if previous not in current["previous"]:
            current["previous"].append(previous)
    if not verified or saved.get("unverified_move"):
        current["unverified_move"] = True
    return current


def move_roots(conn, old: Path, new: Path) -> None:
    """扫描根等于被改名的目录或位于其下才移动。有效上级根保持原位。"""
    for root in conn.execute("SELECT id, dir FROM scan_roots").fetchall():
        src = Path(root["dir"])
        if not src.is_relative_to(old):
            continue
        dest = str(new / src.relative_to(old))
        if dest == root["dir"]:
            continue
        duplicate = conn.execute("SELECT id FROM scan_roots WHERE dir=?", (dest,)).fetchone()
        if duplicate:
            conn.execute("DELETE FROM scan_roots WHERE id=?", (duplicate["id"],))
        conn.execute("UPDATE scan_roots SET dir=? WHERE id=?", (dest, root["id"]))
    # 上次部分关联的冲突位也随同一文件夹移动，防止下次重扫收录到第二张卡。
    for row in conn.execute("SELECT media_id,target FROM media_pending_paths").fetchall():
        path = Path(row["target"])
        if path.is_relative_to(old):
            conn.execute("UPDATE media_pending_paths SET target=? WHERE media_id=?",
                         (str(new / path.relative_to(old)), row["media_id"]))


def history_ids(conn) -> set[int] | None:
    """任务、历史片段与剪辑记录不可改写。损坏的历史记录按无法排除引用处理。"""
    ids = set()

    def collect(obj):
        if isinstance(obj, list):
            for child in obj:
                collect(child)
        elif isinstance(obj, dict):
            for key, value in obj.items():
                if key == "_queued_sources" and isinstance(value, dict):
                    ids.update(int(k) for k in value)
                elif key in {"media_id", "source_id", "parent_id", "intro", "outro"} and value:
                    ids.add(int(value))
                else:
                    collect(value)

    for row in conn.execute("SELECT config,music FROM tasks UNION ALL SELECT segments,NULL FROM results "
                            "UNION ALL SELECT payload,NULL FROM result_edits"):
        for raw in row:
            if raw:
                try:
                    collect(json.loads(raw))
                except (TypeError, ValueError, RecursionError):
                    return None
    return ids


def merge_conflict(conn, original, other, *, history_cache=None) -> str:
    if conn.execute("SELECT 1 FROM clips WHERE source_id=?", (other["id"],)).fetchone():
        return "目标有独立引用片段，请先整理后重试"
    if other["status"] != "ok":
        return "目标卡也待核对，暂不归并"
    if original["id"] >= other["id"]:
        return "目标是更早入库的素材，需保留原有关系"
    if any(original[k] != other[k] for k in ("kind", "parent_id", "tc_start", "tc_end")):
        return "分类或拆条来源不一致"
    if (any(original[k] and other[k] and original[k] != other[k] for k in ("width", "height", "size_bytes"))
            or abs((original["duration"] or 0) - (other["duration"] or 0)) > .05):
        return "两张卡的尺寸、大小或时长不同"
    if other["split_status"] not in ("idle", None) or conn.execute(
        "SELECT 1 FROM media WHERE parent_id=?", (other["id"],)
    ).fetchone():
        return "目标有独立拆条记录"
    for key, label in (("folder_id", "分组"), ("rating", "评分"), ("note", "备注")):
        if original[key] and other[key] and original[key] != other[key]:
            return f"两张卡的{label}不同"
    if (original["name"] != other["name"] and original["name"] != Path(original["abs_path"]).stem
            and other["name"] != Path(other["abs_path"]).stem):
        return "两张卡均已命名"
    if conn.execute("SELECT 1 FROM candidates a JOIN candidates b ON a.slot_id=b.slot_id "
                    "WHERE a.media_id=? AND b.media_id=?", (original["id"], other["id"])).fetchone():
        return "两张卡出现在同一槽位，保留各自的裁剪和绑定"
    cache = history_cache if history_cache is not None else {}
    if "ids" not in cache:
        cache["ids"] = history_ids(conn)
    history = cache["ids"]
    if history is None or other["id"] in history:
        return "目标还有任务或出片记录引用"
    return ""


def _archive(conn, original, other) -> None:
    mid, extra = original["id"], other["id"]
    payload = dict(media=dict(other),
                   tags=[r[0] for r in conn.execute("SELECT tag_id FROM media_tags WHERE media_id=?", (extra,))],
                   candidates=[dict(r) for r in conn.execute("SELECT * FROM candidates WHERE media_id=?", (extra,))])
    conn.execute("INSERT INTO media_archive(media_id,original_id,payload) VALUES(?,?,?)",
                 (extra, mid, json.dumps(payload, ensure_ascii=False)))
    conn.execute("INSERT OR IGNORE INTO media_tags(media_id,tag_id) "
                 "SELECT ?,tag_id FROM media_tags WHERE media_id=?", (mid, extra))
    conn.execute("DELETE FROM media_tags WHERE media_id=?", (extra,))
    conn.execute("UPDATE candidates SET media_id=? WHERE media_id=?", (mid, extra))
    values = [original[k] or other[k] for k in ("folder_id", "rating", "note", "thumb", "kind_manual")]
    name = (other["name"] if original["name"] == Path(original["abs_path"]).stem else original["name"])
    conn.execute("UPDATE media SET folder_id=?,rating=?,note=?,thumb=?,kind_manual=?,name=? WHERE id=?",
                 (*values, name, mid))
    conn.execute("DELETE FROM media WHERE id=?", (extra,))


class Changes:
    """一个写事务内，多组归并共用一份归并前数据库备份。"""

    def __init__(self, conn):
        self.conn = conn
        self.backup = None
        self.merged = {}
        self.roots = set()
        self.history = {}

    def move(self, row, target: Path, current: dict, verified=True):
        conn = self.conn
        old = Path(row["abs_path"])
        saved = json.loads(row["snapshot"] or "{}")
        other = conn.execute(ROWS + "WHERE m.abs_path=? AND m.id<>?", (str(target), row["id"])).fetchone()
        if other:
            conflict = merge_conflict(conn, row, other, history_cache=self.history)
            if conflict:
                raise ValueError(conflict)
            if self.backup is None:
                self.backup = db.backup_before_merge(conn)
            _archive(conn, row, other)
            self.merged[other["id"]] = row["id"]
        if (not matches(target, current)
                or snapshot(target, hash_file=False) != {k: v for k, v in current.items() if k != "sha256"}):
            raise ValueError("核对期间文件已变化")
        conn.execute("UPDATE media SET abs_path=?,status='ok' WHERE id=?", (str(target), row["id"]))
        conn.execute("DELETE FROM media_pending_paths WHERE media_id=?", (row["id"],))
        remember(conn, row["id"], relocated(old, saved, current, verified=verified))

    def finish(self):
        for old, new in self.roots:
            move_roots(self.conn, old, new)


def _legacy_sources(conn, ids: set[int]) -> dict:
    """v6 剪辑记录存过文件 ID。只作为独立佐证，不猜测缺失的目录身份。"""
    found = {}
    if ids:
        for r in conn.execute("SELECT payload FROM result_edits ORDER BY result_id DESC"):
            try:
                for clip in json.loads(r["payload"])["clips"]:
                    src = clip["source"]
                    mid = src.get("media_id")
                    if (mid in ids and same_file(src, src) and src["size"] > 0
                            and isinstance(src.get("mtime_ns"), int)):
                        found.setdefault(mid, src)
            except (IndexError, KeyError, TypeError, ValueError, AttributeError):
                continue
    return found


def seed_legacy(conn) -> None:
    """升级时先取可验证的文件/目录标识，不在启动时整库计算内容摘要。"""
    rows = conn.execute(ROWS + "WHERE i.media_id IS NULL").fetchall()
    evidence = _legacy_sources(conn, {r["id"] for r in rows})
    cache = {}
    for row in rows:
        path = Path(row["abs_path"])
        mid = row["id"]
        src = evidence.get(mid)
        if src and (src.get("path") != str(path)
                    or any(src.get(k) != row[k] for k in ("parent_id", "tc_start", "tc_end"))):
            src = None
        if src:
            remember(conn, mid, {k: src[k] for k in FILE_FIELDS})
        try:
            data = snapshot(path, hash_file=False, cache=cache)
        except FileNotFoundError:
            conn.execute("UPDATE media SET status=? WHERE id=?", (_missing_status(path), mid))
            continue
        except OSError:
            conn.execute("UPDATE media SET status='offline' WHERE id=?", (mid,))
            continue
        except ValueError:
            conn.execute("UPDATE media SET status='review' WHERE id=?", (mid,))
            continue
        if ((row["size_bytes"] and row["size_bytes"] != data["size"])
                or (src and not same_file(src, data))
                or (not src and row["status"] != "ok")):
            conn.execute("UPDATE media SET status='review' WHERE id=?", (mid,))
            continue
        remember(conn, mid, data)


def fill_fingerprints() -> None:
    """后台按顺序为升级前的在线文件补内容摘要。每条提交前复核原身份与路径。"""
    with db.connect() as conn:
        for row in conn.execute(ROWS + "WHERE i.snapshot IS NOT NULL AND m.status='ok' "
                                "AND i.snapshot NOT LIKE '%\"sha256\"%'").fetchall():
            path = Path(row["abs_path"])
            saved = json.loads(row["snapshot"])
            try:
                if not matches(path, saved):
                    continue
                data = snapshot(path)
                if not same_file(saved, data):
                    continue
                conn.execute("UPDATE media_identity SET snapshot=? WHERE media_id=? AND snapshot=? "
                             "AND EXISTS(SELECT 1 FROM media WHERE id=? AND abs_path=?)",
                             (json.dumps({**saved, **data}, ensure_ascii=False), row["id"],
                              row["snapshot"], row["id"], str(path)))
                conn.commit()
            except (OSError, ValueError, sqlite3.Error):
                conn.rollback()


def _inspect(row, neighbours: Neighbours):
    path = Path(row["abs_path"])
    saved = json.loads(row["snapshot"] or "{}")
    try:
        try:
            info = _stat(path)
        except FileNotFoundError:
            status = _missing_status(path)
            if status == "offline":
                return status, None
            found = neighbours.find(path, saved)
            if not found:
                return "missing", None
            old_dir, new_dir, target = found
        else:
            if not saved or not matches(path, saved, info=info, cache=neighbours.dirs):
                return "review", None
            spelling = neighbours.corrected_case(path)
            if not spelling:
                if row["status"] != "ok" and saved.get("sha256") and fingerprint(path, info) != saved["sha256"]:
                    return "review", None
                return "ok", None
            old_dir, new_dir = spelling
            target = new_dir / path.relative_to(old_dir)
        data = snapshot(target, hash_file=False, cache=neighbours.dirs)
        if (same_file(data, saved) and data["dirs"] == saved.get("dirs")
                and all(key[1] for key in data["dirs"])):
            # Unix 目录改名不影响子文件 ctime。Windows ctime 可能是创建时间，需核对内容。
            if os.name != "nt" and saved.get("sha256") and saved.get("ctime_ns") == data["ctime_ns"]:
                data["sha256"] = saved["sha256"]
            else:
                data["sha256"] = fingerprint(target)
            if saved.get("sha256", data["sha256"]) == data["sha256"]:
                return "ok", (old_dir, new_dir, target, data)
        return "review", None
    except FileNotFoundError:
        return "missing", None
    except OSError:
        return "offline", None
    except ValueError:
        return "review", None


def _absent(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return _missing_status(path) == "missing"
    except OSError:
        pass
    return False


def check(conn, *, media_ids=None) -> dict:
    """启动、回到前台和重扫共用。先在事务外查找，再锁定、复核并原子更新。"""
    result = dict(changed=0, moved=0, recovered=0, missing=0, review=0, offline=0,
                  merged={}, deferred=False)
    neighbours = Neighbours()
    if media_ids is not None:
        rows = [conn.execute(ROWS + "WHERE m.id=?", (mid,)).fetchone() for mid in media_ids]
    else:
        rows = conn.execute(ROWS).fetchall()
    todo = []
    for row in rows:
        if not row:
            continue
        status, move = _inspect(row, neighbours)
        if status != row["status"] or move:
            todo.append((row, status, move))
    if not todo:
        return result

    with writing(conn):
        if busy(conn):
            result["deferred"] = True
            return result
        changes = Changes(conn)
        for before, status, move in todo:
            mid = before["id"]
            row = conn.execute(ROWS + "WHERE m.id=?", (mid,)).fetchone()
            if not row or any(row[k] != before[k] for k in ("abs_path", "snapshot", "status")):
                continue
            path = Path(row["abs_path"])
            if move:
                old_dir, new_dir, target, data = move
                case_only = (str(old_dir).casefold() == str(new_dir).casefold()
                             and old_dir.exists() and old_dir.samefile(new_dir))
                if (not case_only and not _absent(old_dir)) or not matches(target, data):
                    result["deferred"] = True
                    continue
                other = conn.execute(ROWS + "WHERE m.abs_path=?", (str(target),)).fetchone()
                if other and (merge_conflict(conn, row, other, history_cache=changes.history) or
                              (other["snapshot"] and not matches(target, json.loads(other["snapshot"])))):
                    status = "review"
                else:
                    changes.move(row, target, data)
                    changes.roots.add((old_dir, new_dir))
                    result["moved"] += 1
            elif status == "ok":
                saved = json.loads(row["snapshot"] or "{}")
                if not saved or not matches(path, saved):
                    status = "review"
                else:
                    # 旧库可能只有历史出片留下的文件身份，回到原位后补齐目录层级。
                    restored = snapshot(path, hash_file=False)
                    if not same_file(saved, restored) and not (
                            saved.get("sha256") and fingerprint(path) == saved["sha256"]):
                        status = "review"
                    else:
                        remember(conn, mid, {**saved, **restored})
            if status != row["status"]:
                conn.execute("UPDATE media SET status=? WHERE id=?", (status, mid))
                if status == "ok":
                    conn.execute("DELETE FROM media_pending_paths WHERE media_id=?", (mid,))
                result["recovered" if status == "ok" else status] += 1
            if status != row["status"] or (move and status == "ok"):
                result["changed"] += 1
        changes.finish()
        result["merged"] = changes.merged
    return result


def existing_or_renamed(conn, path: Path, data: dict):
    """直接收录也先找同一原件。搬到其他上级时等用户确认，避免重扫抢占目标。"""
    row = conn.execute(ROWS + "WHERE m.abs_path=?", (str(path),)).fetchone()
    if not row and conn.execute("SELECT 1 FROM media_pending_paths WHERE target=?", (str(path),)).fetchone():
        raise ValueError("该路径还有待核对的素材，请先重新关联文件夹")
    if not row and data["file_id"][1]:
        ids = []
        for r in conn.execute(ROWS + "WHERE i.file_key=?", (json.dumps(data["file_id"]),)):
            old = Path(r["abs_path"])
            if (old.name == path.name and same_file(json.loads(r["snapshot"]), data)
                    and (_absent(old) or str(old).casefold() == str(path).casefold())):
                ids.append(r["id"])
        if ids:
            check(conn, media_ids=ids)
            row = conn.execute(ROWS + "WHERE m.abs_path=?", (str(path),)).fetchone()
            if not row:
                raise ValueError("原素材已移动，请在「已失效」中重新关联文件夹")
    if not row and not path.is_relative_to(db.LIBRARY_ROOT):
        # 换盘、替换或升级前就已失效。这里只提示核对，不能凭同名或摘要代替用户确认。
        for missing in conn.execute(ROWS + "WHERE m.status IN ('missing','offline','review')"):
            old = Path(missing["abs_path"])
            if old.name != path.name:
                continue
            saved = json.loads(missing["snapshot"] or "{}")
            if ((saved.get("sha256") and saved["sha256"] == data.get("sha256"))
                    or (saved.get("dirs") and saved["dirs"] == data["dirs"])
                    or (not saved and old.parent.parent == path.parent.parent
                        and missing["size_bytes"] == data["size"])):
                raise ValueError("可能对应已失效的原素材，请先重新关联文件夹")
    if row:
        saved = json.loads(row["snapshot"] or "{}")
        if ((not saved and row["status"] != "ok") or not matches(path, saved)
                or (saved.get("sha256") and saved["sha256"] != data.get("sha256"))):
            raise ValueError("同路径文件身份已变化，请核对原件")
    return row
