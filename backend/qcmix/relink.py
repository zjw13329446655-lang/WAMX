"""按目录预览和提交素材重新关联。预览不写数据库、缩略图或文件。"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from . import db, library, media_paths as paths, selection, utils

STALE = "预览后的文件或素材记录已变化，请重新预览"
INVALID = "WHERE m.status IN ('missing','offline','review')"


def groups(conn) -> list[dict]:
    """优先列出消失的整层目录。保留子目录及扫描根选项，可在一次确认中处理整个树。"""
    roots = [Path(r[0]) for r in conn.execute("SELECT dir FROM scan_roots")]
    missing = [Path(r[0]).parent for r in conn.execute("SELECT m.abs_path FROM media m " + INVALID)]
    counts = Counter()
    options = set()
    for folder in missing:
        for parent in (folder, *folder.parents):
            counts[parent] += 1
        options.add(folder)
        top = folder
        while top.parent != top and not top.parent.is_dir() and top.parent.parent != top.parent:
            top = top.parent
        options.add(top)
        options.update(r for r in roots if folder.is_relative_to(r))
    return [dict(directory=str(d), count=counts[d])
            for d in sorted(options, key=lambda d: (d.is_dir(), -counts[d], len(d.parts), str(d)))]


def _metadata(row, target):
    try:
        meta = library.probe_media(target)
    except Exception:
        raise ValueError("目标不可读取或不是有效视频") from None
    if not all(row[k] for k in ("width", "height", "size_bytes", "duration")):
        raise ValueError("原素材缺少尺寸、大小或时长记录，无法安全关联")
    if any(row[k] != meta[k] for k in ("width", "height", "size_bytes")):
        raise ValueError("文件大小或画面尺寸与原片不符")
    if (abs(meta["duration"] - row["duration"]) > max(.05, 1 / (row["fps"] or 25))
            or row["fps"] and abs(meta["fps"] - row["fps"]) > .05
            or row["has_audio"] is not None and row["has_audio"] != meta["has_audio"]):
        raise ValueError("时长、帧率或音轨与原片不符")


def _check_old_thumb(row, target: Path):
    # 旧库既无文件 ID 又无摘要时，尽量利用当时留存的首帧排除同规格异片。
    if not row["thumb"]:
        return
    thumb = db.LIBRARY_ROOT / row["thumb"]
    if thumb.parent != db.THUMB_DIR or not thumb.is_file() or thumb.is_symlink():
        return
    t = min(1., row["duration"] / 2)
    frame = utils.run_media_tool([
        utils.ffmpeg(), "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(target),
        "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", "-c:v", "mjpeg", "-f", "image2pipe", "-",
    ])
    if frame.returncode or frame.stdout != thumb.read_bytes():
        raise ValueError("与库内缩略图不一致，请核对是否同一原片")


def _candidate(conn, row, target, cache, history):
    old = Path(row["abs_path"])
    saved = json.loads(row["snapshot"] or "{}")
    if old != target and paths.matches(old, saved):
        raise ValueError("原位置仍有可用文件，请先重新检查")
    data = paths.snapshot(target, hash_file=False, cache=cache)
    if data["size"] != row["size_bytes"]:
        raise ValueError("同名文件大小与原片不符")
    data["sha256"] = paths.fingerprint(target)
    if saved.get("sha256") and saved["sha256"] != data["sha256"]:
        raise ValueError("同名文件内容与原片不符")
    verified = bool(saved.get("sha256") or paths.same_file(saved, data))
    if saved.get("file_id") and saved["file_id"][1] and not verified:
        raise ValueError("文件身份已变化且没有原始内容摘要，无法验证来源")
    _metadata(row, target)
    if not verified:
        _check_old_thumb(row, target)
    other = conn.execute(paths.ROWS + "WHERE m.abs_path=? AND m.id<>?", (str(target), row["id"])).fetchone()
    reason = "文件身份一致" if paths.same_file(saved, data) else "完整文件内容一致"
    if not verified:
        reason = "旧库缺少文件身份，规格相符，请人工核对原件"
    if other:
        conflict = paths.merge_conflict(conn, row, other, history_cache=history)
        if conflict:
            raise ValueError("目标已入库，" + conflict)
        if other["status"] != "ok" or not paths.matches(target, json.loads(other["snapshot"] or "{}")):
            raise ValueError("目标卡也待核对，暂不归并")
        reason += f"。目标已入库，将保留原卡并归并 #{other['id']}"
    return data, verified, dict(other) if other else None, reason


def _prepare(conn, directory: str, destination: str):
    old = Path(directory)
    new = Path(destination.strip()).expanduser()
    if not any(g["directory"] == str(old) for g in groups(conn)):
        raise ValueError("此目录已无待关联素材，请重新检查")
    if (not new.is_absolute() or ".." in new.parts or new.drive.startswith("\\\\")
            or new.anchor == "//" or not new.is_dir()):
        raise ValueError("请选择可读取的本机文件夹或输入完整路径")
    cache = {p: paths._directory_id(p) for p in (*reversed(new.parents), new)}
    rows = [dict(r) for r in conn.execute(paths.ROWS + INVALID + " ORDER BY m.id")
            if Path(r["abs_path"]).is_relative_to(old)]
    items, actions, evidence = [], [], []
    history = {}
    seen = Counter()
    for row in rows:
        path = Path(row["abs_path"])
        rel = path.relative_to(old)
        if ".." in rel.parts or not rel.name or rel.suffix.lower() not in library.VIDEO_EXTS:
            raise ValueError("旧记录包含无效相对路径，请检查素材库")
        target = new / rel
        item = dict(id=row["id"], name=row["name"], relative=str(rel), state="review", confirmable=False)
        data, other = None, None
        try:
            data, verified, other, reason = _candidate(conn, row, target, cache, history)
            item.update(state="ready" if verified else "review", confirmable=not verified, reason=reason)
            seen[tuple(data["file_id"]) if data["file_id"][1] else target] += 1
        except FileNotFoundError:
            item.update(state="missing", reason="对应位置未找到文件")
        except OSError:
            item.update(reason="目录或文件暂不可读，请检查设备和权限")
        except ValueError as exc:
            item.update(reason=str(exc))
        items.append(item)
        actions.append((row, target, data, other))
        evidence.append((row, str(target), data, other))
    for item, (_, target, data, _) in zip(items, actions):
        if data and seen[tuple(data["file_id"]) if data["file_id"][1] else target] > 1:
            item.update(state="review", confirmable=False, reason="多个原素材对应同一个文件，保留各自记录")
    result = {s: sum(item["state"] == s for item in items) for s in ("ready", "review", "missing")}
    result.update(items=items, confirmable=sum(i["confirmable"] for i in items),
                  directory=str(old), destination=str(new))
    # 不缓存请求，也不接受客户端传回的候选路径或 ID。确认必须重新计算整批。
    result["token"] = selection.digest([result, evidence])
    return result, actions


def preview(conn, directory, destination):
    return _prepare(conn, directory, destination)[0]


def apply(conn, directory, destination, token, confirm_legacy=False):
    if paths.busy(conn):
        raise ValueError(paths.BUSY)
    result, actions = _prepare(conn, directory, destination)
    if result["token"] != token:
        raise ValueError(STALE)
    count = result["ready"] + (result["confirmable"] if confirm_legacy else 0)
    if not count:
        raise ValueError("没有已确认且可安全关联的素材")
    old, new = Path(result["directory"]), Path(result["destination"])
    with paths.writing(conn):
        if paths.busy(conn):
            raise ValueError(paths.BUSY)
        changes = paths.Changes(conn)
        for item, (row, target, data, other) in zip(result["items"], actions):
            current = conn.execute(paths.ROWS + "WHERE m.id=?", (row["id"],)).fetchone()
            if not current or dict(current) != row:
                raise ValueError(STALE)
            if item["state"] != "ready" and not (item["confirmable"] and confirm_legacy):
                # 整根更新后重扫不能把本批缺项、冲突项当成新文件占用。
                conn.execute("INSERT INTO media_pending_paths(media_id,target) VALUES(?,?) "
                             "ON CONFLICT(media_id) DO UPDATE SET target=excluded.target", (row["id"], str(target)))
                continue
            occupant = conn.execute(paths.ROWS + "WHERE m.abs_path=? AND m.id<>?",
                                    (str(target), row["id"])).fetchone()
            if (dict(occupant) if occupant else None) != other:
                raise ValueError(STALE)
            if (target != Path(row["abs_path"]) and
                    paths.matches(Path(row["abs_path"]), json.loads(row["snapshot"] or "{}"))):
                raise ValueError(STALE)
            if paths.snapshot(target, hash_file=False) != {k: v for k, v in data.items() if k != "sha256"}:
                raise ValueError(STALE)
            changes.move(row, target, data, verified=item["state"] == "ready")
        if old != new:
            if not old.is_dir():
                changes.roots.add((old, new))
            else:
                # 选择了仍在使用的上级目录。只更新本批实际关联过、已经消失的下级扫描根。
                linked = [Path(row["abs_path"]) for item, (row, *_) in zip(result["items"], actions)
                          if item["state"] == "ready" or (item["confirmable"] and confirm_legacy)]
                for root in conn.execute("SELECT dir FROM scan_roots"):
                    sub = Path(root["dir"])
                    if sub.is_relative_to(old) and not sub.is_dir() and any(p.is_relative_to(sub) for p in linked):
                        changes.roots.add((sub, new / sub.relative_to(old)))
        changes.finish()
    return dict(linked=count, kept=len(actions)-count, merged=changes.merged)
