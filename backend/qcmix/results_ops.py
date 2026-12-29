"""B 成片管理闭环：批量重命名 / 批量删除 / 导出清单 / 回传素材库。

- 重命名：规则 = 加前缀 + 查找替换（先加前缀再替换），文件名走 C1 的 naming 清洗，
  同目录重名自动 `_2/_3`；同时重命名磁盘文件并更新 results.name/abs_path；
- 删除：删库记录，可选同时删磁盘文件；封面缓存（.covers/<id>.jpg）始终删除；
- 导出清单：CSV（UTF-8 BOM，Excel 可直接打开）写到成片目录，返回路径；
- 回传素材库：把成片按「引用式」登记为 media（kind=video，文件不复制），
  之后可被扫描/拆条/当片头片尾复用。
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

from . import db, library, naming

MAX_BATCH = 500
MAX_RULE_LEN = 60


def _fetch(conn, ids: list[int], task_id: int | None = None) -> list:
    """按传入顺序取成片记录（批量上限 500）；可选限定某个任务。"""
    clean = []
    for x in ids or []:
        try:
            clean.append(int(x))
        except (TypeError, ValueError):
            continue
        if len(clean) >= MAX_BATCH:
            break
    if not clean:
        return []
    marks = ",".join("?" * len(clean))
    sql = f"SELECT * FROM results WHERE id IN ({marks})"
    params: list = list(clean)
    if task_id is not None:
        sql += " AND task_id = ?"
        params.append(task_id)
    rows = {r["id"]: r for r in conn.execute(sql, params).fetchall()}
    return [rows[i] for i in clean if i in rows]


def _rule_text(value, fallback: str = "") -> str:
    return (value or "").strip()[:MAX_RULE_LEN] if isinstance(value, str) else fallback


def rename_target(name: str, prefix: str = "", find: str = "", replace: str = "") -> str:
    """单条重命名规则：加前缀 → 查找替换 → 清洗。空名称回退原名。"""
    out = name or "成片"
    if prefix:
        out = prefix + out
    if find:
        out = out.replace(find, replace or "")
    return naming.sanitize_stem(out, fallback=naming.sanitize_stem(name or "成片"))


def rename_preview(conn, ids: list[int], prefix: str, find: str, replace: str) -> dict:
    rows = _fetch(conn, ids)
    if not rows:
        raise ValueError("请先选择要重命名的成片")
    prefix, find, replace = _rule_text(prefix), _rule_text(find), _rule_text(replace)
    if not (prefix or find):
        raise ValueError("至少填写「加前缀」或「查找」其中一项")
    first = rows[0]
    return {
        "count": len(rows),
        "old": first["name"],
        "new": rename_target(first["name"], prefix, find, replace),
        "ext": ".mp4",
    }


def _protect_sources(conn, rows):
    # 已回传素材库的成片也可能成为手动裁剪的来源。
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    for row in rows:
        count = conn.execute(
            "SELECT count(*) FROM media m JOIN clips c ON c.source_id=m.id WHERE m.abs_path=?",
            (str(Path(row["abs_path"]).resolve()),)).fetchone()[0]
        if count:
            raise ValueError(f"「{row['name']}」仍有 {count} 个引用片段，请先整理片段或保留原文件")


def batch_rename(conn, ids: list[int], prefix: str, find: str, replace: str) -> dict:
    rows = _fetch(conn, ids)
    if not rows:
        raise ValueError("请先选择要重命名的成片")
    prefix, find, replace = _rule_text(prefix), _rule_text(find), _rule_text(replace)
    if not (prefix or find):
        raise ValueError("至少填写「加前缀」或「查找」其中一项")
    _protect_sources(conn, rows)
    # 按目录分组，目录内「已占用文件名」先扣掉本批自身的当前文件名，避免自己挡自己
    by_dir: dict[Path, list] = {}
    for r in rows:
        by_dir.setdefault(Path(r["abs_path"]).parent, []).append(r)
    renamed, skipped, errors = 0, 0, []
    for out_dir, group in by_dir.items():
        try:
            used = {p.stem.lower() for p in out_dir.glob("*.mp4")}
        except OSError:
            used = set()
        for r in group:
            used.discard(Path(r["abs_path"]).stem.lower())
        for r in group:
            old_path = Path(r["abs_path"])
            cur_stem = old_path.stem
            target = rename_target(r["name"], prefix, find, replace)
            if target == cur_stem:
                used.add(cur_stem.lower())
                skipped += 1
                continue
            new_stem = naming.unique_stem(target, out_dir, used)
            new_path = out_dir / f"{new_stem}.mp4"
            if not old_path.is_file():
                errors.append({"id": r["id"], "name": r["name"], "reason": "成片文件不存在"})
                used.add(new_stem.lower())
                continue
            try:
                old_path.rename(new_path)
            except OSError as e:
                errors.append({"id": r["id"], "name": r["name"], "reason": f"重命名文件失败：{e.strerror or e}"})
                used.add(new_stem.lower())
                continue
            conn.execute(
                "UPDATE results SET name = ?, abs_path = ? WHERE id = ?",
                (new_stem, str(new_path), r["id"]),
            )
            renamed += 1
    conn.commit()
    return {"renamed": renamed, "skipped": skipped, "errors": errors,
            "total": len(rows)}


def batch_delete(conn, ids: list[int], remove_file: bool = False) -> dict:
    rows = _fetch(conn, ids)
    if not rows:
        raise ValueError("请先选择要删除的成片")
    if remove_file:
        _protect_sources(conn, rows)
    deleted, files_removed, errors = 0, 0, []
    for r in rows:
        if remove_file:
            try:
                Path(r["abs_path"]).unlink(missing_ok=True)
                files_removed += 1
            except OSError as e:
                errors.append({"id": r["id"], "name": r["name"], "reason": f"删除文件失败：{e.strerror or e}"})
        try:
            (db.COVER_DIR / f"{r['id']}.jpg").unlink(missing_ok=True)
        except OSError:
            pass
        conn.execute("DELETE FROM results WHERE id = ?", (r["id"],))
        deleted += 1
    conn.commit()
    return {"deleted": deleted, "files_removed": files_removed, "errors": errors}


def export_manifest(conn, task_id: int, ids: list[int] | None = None) -> dict:
    """把任务成片导出成 CSV 清单（默认全部；传 ids 则只导出选中的）。"""
    from . import tasks as tasks_mod  # 延迟导入，避免模块级循环

    task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        raise ValueError("任务不存在")
    rows = _fetch(conn, ids or [], task_id=task_id) if ids else list(
        conn.execute("SELECT * FROM results WHERE task_id = ? ORDER BY index_num", (task_id,)).fetchall()
    )
    if not rows:
        raise ValueError("这个任务还没有成片")
    out_dir = tasks_mod.task_output_root(task) / f"task_{task_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    # 同秒导出不覆盖旧清单，也不跟随同名链接写入输出目录之外。
    stem = f"成片清单_{time.strftime('%Y%m%d-%H%M%S')}"
    for i in range(1, 1001):
        path = out_dir / (f"{stem}_{i}.csv" if i > 1 else f"{stem}.csv")
        try:
            handle = path.open("x", encoding="utf-8-sig", newline="")
            break
        except FileExistsError:
            continue
    else:
        raise ValueError("成片清单同名文件过多，请稍后重试")
    with handle as f:
        w = csv.writer(f)
        w.writerow(["序号", "文件名", "比例", "时长(秒)", "片段数", "创建时间", "文件路径"])
        for i, r in enumerate(rows, 1):
            try:
                seg_count = len(__import__("json").loads(r["segments"] or "[]"))
            except Exception:
                seg_count = 0
            name = r["name"] or ""
            # 外部伙伴也能命名成片，表格软件打开清单时应把文件名视为纯文本。
            if name.lstrip().startswith(("=", "+", "-", "@")):
                name = "'" + name
            w.writerow([i, name, r["ratio"] or "", round(float(r["duration"] or 0), 2),
                        seg_count, r["created_at"] or "", r["abs_path"]])
    return {"path": str(path), "count": len(rows), "name": path.name}


def to_library(conn, ids: list[int]) -> dict:
    """把成片登记进素材库（引用式，文件不动）；已存在同路径则更新元数据。"""
    rows = _fetch(conn, ids)
    if not rows:
        raise ValueError("请先选择要回传的成片")
    added, updated, media_ids, errors = 0, 0, [], []
    for r in rows:
        p = Path(r["abs_path"])
        if not p.is_file():
            errors.append({"id": r["id"], "name": r["name"], "reason": "成片文件不存在"})
            continue
        existed = conn.execute(
            "SELECT id FROM media WHERE abs_path = ?", (str(p.resolve()),)
        ).fetchone()
        try:
            mid = library.import_file(conn, p, kind="video", name=r["name"])
            conn.commit()
            media_ids.append(mid)
            if existed:
                updated += 1
            else:
                added += 1
        except Exception as e:
            conn.rollback()
            errors.append({"id": r["id"], "name": r["name"], "reason": library._human_error(e)})
    return {"added": added, "updated": updated, "media_ids": media_ids, "errors": errors}
