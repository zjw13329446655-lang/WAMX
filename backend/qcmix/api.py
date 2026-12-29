"""FastAPI 接口层：资源库的 REST API + 前端静态页。只监听 127.0.0.1。"""
from __future__ import annotations

import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StrictBool, StrictInt, StrictFloat

from . import assets as assets_mod
from . import material_drop, vora
from . import music as music_mod
from . import pack_presets
from . import update as update_mod
from . import clip_export, clips, db, edit_record, jianying, library, media_paths, naming, relink, results_ops, selection
from .utils import DATA_ROOT, PROJECT_ROOT
from .version import __version__

WEB_DIR = PROJECT_ROOT / "web"
_UI_ASSET = re.compile(r'((?:src|href)="/static/[^"?#]+\.(?:js|css))"')


class UIStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if path.endswith((".js", ".css")):
            response.headers["Cache-Control"] = "no-store"
        return response


app = FastAPI(title="qcmix 素材库", docs_url=None, redoc_url=None)
app.include_router(jianying.router)
app.include_router(clip_export.router)
app.include_router(vora.router)
app.mount("/static", UIStaticFiles(directory=WEB_DIR / "static"), name="static")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    # 已有客户端可能直接从 WebView 缓存取出旧脚本，首次升级也要使用新的资源地址。
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    html = _UI_ASSET.sub(rf'\g<1>?v={__version__}"', html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def ok(data=None, **kw):
    return {"ok": True, "data": data, **kw}


def err(message: str, code: int = 400):
    raise HTTPException(status_code=code, detail=message)


# ---------- 就绪探针 ----------

@app.get("/api/health")
def health():
    """启动动画（web/static/splash.js）的就绪门控：能响应说明端口已起，
    再对 SQLite 做一次 SELECT 1，确认资源库确实可读。
    资源库被占用/未初始化时返回 503，前端继续等（并有 4s 兜底）。"""
    try:
        conn = db.connect()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        err("资源库尚未就绪，请稍后重试。", 503)
    return ok({"ready": True})


# ---------- 统计 ----------

@app.get("/api/version")
def api_version():
    """应用版本 / 更新通道 / 更新检查开关（页面「关于」与排障用）。"""
    return ok(update_mod.version_info())


@app.get("/api/update/check")
def api_update_check(force: bool = False):
    """检查更新（一期：只返回状态与下载链接，不做自动替换）。

    status: update_available / up_to_date / offline / error / disabled。
    断网与签名失败都会正常返回（HTTP 200），页面据此决定是否弹窗；不会抛 500。
    """
    return ok(update_mod.check_for_update(force=force))


@app.post("/api/update/download")
def api_update_download():
    """开始下载应用内更新包（Windows 程序 zip；后台线程 + 进度轮询）。"""
    return ok(update_mod.start_download())


@app.get("/api/update/download/status")
def api_update_download_status():
    """更新下载进度：status=idle/downloading/verifying/ready/error/cancelled。"""
    return ok(update_mod.download_state())


@app.post("/api/update/download/cancel")
def api_update_download_cancel():
    """取消应用内更新下载（清掉临时文件；已就绪的包保留）。"""
    return ok(update_mod.cancel_download())


@app.get("/api/library/info")
def library_info():
    return ok({
        "root": str(db.LIBRARY_ROOT),
        "db": str(db.DB_PATH),
        "backups": str(db.BACKUP_DIR),
        "logs": str(DATA_ROOT / "logs"),
    })


@app.post("/api/library/open")
def library_open():
    p = str(db.LIBRARY_ROOT)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", p])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])
    return ok({"path": p})


@app.get("/api/stats")
def stats():
    with db.connect() as conn:
        c = lambda sql: conn.execute(sql).fetchone()[0]
        return ok(
            {
                "media": c("SELECT COUNT(*) FROM media_items WHERE kind='video'"),
                "clips": c("SELECT COUNT(*) FROM media_items WHERE kind='clip'"),
                "favorites": c("SELECT COUNT(*) FROM media_items WHERE rating=5"),
                "missing": c("SELECT COUNT(*) FROM media_items WHERE status='missing'"),
                "review": c("SELECT COUNT(*) FROM media_items WHERE status='review'"),
                "offline": c("SELECT COUNT(*) FROM media_items WHERE status='offline'"),
                "unfiled": c("SELECT COUNT(*) FROM media_items WHERE folder_id IS NULL"),
                "folders": c("SELECT COUNT(*) FROM folders"),
                "tags": c("SELECT COUNT(*) FROM tags WHERE scope='media'"),
            }
        )


# ---------- 设置（默认输出目录、输出与包装预设） ----------

@app.get("/api/settings/pack-presets")
def get_pack_presets():
    return ok(pack_presets.load())


@app.put("/api/settings/pack-presets")
def set_pack_presets(body: dict):
    return ok(pack_presets.save(body))


class OutputSettingIn(BaseModel):
    path: str = ""


@app.get("/api/settings/output")
def get_output_setting():
    with db.connect() as conn:
        stored = tasks_mod.setting_get(conn, tasks_mod.SETTING_OUTPUT_ROOT, "")
    resolved = str(Path(stored)) if stored else str(tasks_mod.OUTPUT_ROOT)
    return ok({"path": stored, "default_path": str(tasks_mod.OUTPUT_ROOT), "resolved": resolved})


@app.put("/api/settings/output")
def set_output_setting(body: OutputSettingIn):
    raw = (body.path or "").strip()
    if not raw:
        with db.connect() as conn:
            conn.execute("DELETE FROM settings WHERE key = ?", (tasks_mod.SETTING_OUTPUT_ROOT,))
            conn.commit()
        return ok({"path": "", "default_path": str(tasks_mod.OUTPUT_ROOT), "resolved": str(tasks_mod.OUTPUT_ROOT)})
    try:
        p = tasks_mod.validate_output_root(raw)
    except ValueError as e:
        raise err(str(e))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (tasks_mod.SETTING_OUTPUT_ROOT, str(p)),
        )
        conn.commit()
    return ok({"path": str(p), "default_path": str(tasks_mod.OUTPUT_ROOT), "resolved": str(p)})


# ---------- C2 包装素材（水印 / 片尾 CTA 图片） ----------

@app.get("/api/assets")
def assets_list():
    with db.connect() as conn:
        return ok(assets_mod.list_assets(conn))


@app.post("/api/assets")
def assets_upload(files: list[UploadFile] = File(...)):
    ids: list[int] = []
    errors: list[dict] = []
    with db.connect() as conn:
        for f in files:
            try:
                data = f.file.read()
            except Exception:
                data = b""
            try:
                a = assets_mod.save_asset(conn, f.filename or "", data)
                ids.append(a["id"])
            except ValueError as e:
                errors.append({"name": f.filename or "", "reason": str(e)})
            except Exception as e:
                errors.append({"name": f.filename or "", "reason": library._human_error(e)})
    return ok({"ids": ids, "errors": errors})


@app.delete("/api/assets/{asset_id}")
def assets_delete(asset_id: int):
    with db.connect() as conn:
        if not assets_mod.delete_asset(conn, asset_id):
            raise err("图片不存在", 404)
    return ok()


@app.get("/api/assets/{asset_id}/file")
def assets_file(asset_id: int):
    with db.connect() as conn:
        p = assets_mod.asset_file(conn, asset_id)
    if p is None:
        raise err("图片不存在", 404)
    return FileResponse(p)


# ---------- 音乐库（BGM 音频） ----------

@app.get("/api/music")
def music_list(q: str = "", tag_id: int | None = None, sort: str = "recent"):
    with db.connect() as conn:
        items = music_mod.list_music(conn, q=q, tag_id=tag_id, sort=sort)
    total_duration = round(sum(float(i.get("duration") or 0) for i in items), 1)
    return ok({"items": items, "total": len(items), "total_duration": total_duration})


@app.post("/api/music")
def music_upload(files: list[UploadFile] = File(...)):
    """多文件上传：部分失败不整体失败，逐条返回 {name, reason}。"""
    ids: list[int] = []
    errors: list[dict] = []
    with db.connect() as conn:
        for f in files:
            try:
                if f.size is not None and f.size > music_mod.MAX_MUSIC_BYTES:
                    errors.append({"name": f.filename or "", "reason": "音乐不能超过 50MB"})
                    continue
                data = f.file.read(music_mod.MAX_MUSIC_BYTES + 1)
            except OSError as e:
                errors.append({"name": f.filename or "", "reason": library._human_error(e)})
                continue
            try:
                m = music_mod.save_music(conn, f.filename or "", data)
                ids.append(m["id"])
            except ValueError as e:
                errors.append({"name": f.filename or "", "reason": str(e)})
            except Exception as e:
                errors.append({"name": f.filename or "", "reason": library._human_error(e)})
    return ok({"ids": ids, "errors": errors})


@app.get("/api/music/{music_id}")
def music_detail(music_id: int):
    with db.connect() as conn:
        m = music_mod.get_music(conn, music_id)
    if m is None:
        raise err("音乐不存在", 404)
    return ok(m)


class MusicPatchIn(BaseModel):
    name: str | None = None
    tag_ids: list[int] | None = None
    favorite: bool | None = None


class MusicTagsIn(BaseModel):
    music_ids: list[int]
    tag_ids: list[int]
    remove: bool = False


@app.post("/api/music/batch/tags")
def music_tags(body: MusicTagsIn):
    with db.connect() as conn:
        try:
            count = music_mod.batch_tags(conn, body.music_ids, body.tag_ids, body.remove)
        except ValueError as e:
            raise err(str(e))
    return ok({"changed": count})


@app.patch("/api/music/{music_id}")
def music_update(music_id: int, body: MusicPatchIn):
    with db.connect() as conn:
        if music_mod.get_music(conn, music_id) is None:
            raise err("音乐不存在", 404)
        try:
            m = music_mod.update_music(conn, music_id, name=body.name, tag_ids=body.tag_ids,
                                       favorite=body.favorite)
        except ValueError as e:
            raise err(str(e))
        return ok(m)


@app.delete("/api/music/{music_id}")
def music_delete(music_id: int):
    with db.connect() as conn:
        if not music_mod.delete_music(conn, music_id):
            raise err("音乐不存在", 404)
    return ok()


@app.get("/api/music/{music_id}/file")
def music_file(music_id: int):
    with db.connect() as conn:
        p = music_mod.music_file(conn, music_id)
    if p is None:
        raise err("音乐不存在", 404)
    return FileResponse(p)


@app.get("/api/music/{music_id}/preview")
def music_preview(music_id: int):
    with db.connect() as conn:
        p = music_mod.music_file(conn, music_id)
    if p is None:
        raise err("音乐不存在", 404)
    try:
        stat = p.stat()
        return ok(music_mod.preview(p, stat.st_mtime_ns, stat.st_size))
    except (RuntimeError, OSError, ValueError):
        raise err("无法读取音乐预览")


# ---------- 文件夹 ----------

@app.get("/api/folders")
def folders():
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT f.*, (SELECT COUNT(*) FROM media_items m WHERE m.folder_id = f.id) AS count "
            "FROM folders f ORDER BY f.sort_order, f.name, f.id"
        ).fetchall()
        return ok([dict(r) for r in rows])


class FolderIn(BaseModel):
    name: str


@app.post("/api/folders")
def create_folder(body: FolderIn):
    with db.connect() as conn:
        pos = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 AS p FROM folders").fetchone()["p"]
        cur = conn.execute("INSERT INTO folders (name, sort_order) VALUES (?, ?)", (body.name.strip(), pos))
        conn.commit()
        return ok({"id": cur.lastrowid})


class OrderIn(BaseModel):
    ids: list[int]
    expected: list[int] | None = None


def _check_order(conn, body: OrderIn, query: str, params=()):
    current = [row[0] for row in conn.execute(query, params)]
    if body.expected is not None and (current != body.expected or len(body.ids) != len(current)):
        raise err("列表已有变化，请按最新顺序重试", 409)
    if len(set(body.ids)) != len(body.ids) or not set(body.ids).issubset(current):
        raise err("列表包含重复或失效的项目")


@app.post("/api/folders/reorder")
def folders_reorder(body: OrderIn):
    """v4.35：按给定 id 顺序写回 sort_order（侧栏拖拽排序）。"""
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_order(conn, body, "SELECT id FROM folders ORDER BY sort_order, name, id")
        for pos, fid in enumerate(body.ids):
            conn.execute("UPDATE folders SET sort_order = ? WHERE id = ?", (pos, fid))
        conn.commit()
        return ok()


@app.patch("/api/folders/{folder_id}")
def rename_folder(folder_id: int, body: FolderIn):
    """v4.34：重命名文件夹（归类信息，不动素材与硬盘）。同名拒绝。"""
    name = body.name.strip()
    if not name:
        raise err("文件夹名称不能为空")
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if row is None:
            raise err("文件夹不存在", 404)
        dup = conn.execute(
            "SELECT id FROM folders WHERE name = ? AND id <> ?", (name, folder_id)
        ).fetchone()
        if dup is not None:
            raise err("已存在同名文件夹")
        conn.execute("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id))
        conn.commit()
        return ok({"id": folder_id, "name": name})


@app.delete("/api/folders/{folder_id}")
def delete_folder(folder_id: int):
    with db.connect() as conn:
        conn.execute("UPDATE clips SET folder_id = NULL WHERE folder_id = ?", (folder_id,))
        conn.execute("UPDATE media SET folder_id = NULL WHERE folder_id = ?", (folder_id,))
        conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        conn.commit()
        return ok()


# ---------- 标签（v4.65：分域 media / music） ----------

TAG_SCOPES = ("media", "music")


def _tag_scope(scope: str) -> str:
    """只接受 media / music；未知值回落 media（兼容旧客户端）。"""
    return scope if scope in TAG_SCOPES else "media"


def _tag_count_sql(scope: str) -> str:
    join = "media_tags" if scope == "media" else "music_tags"
    return (
        f"SELECT t.*, (SELECT COUNT(*) FROM {join} x WHERE x.tag_id = t.id) AS count "
        f"FROM tags t WHERE t.scope = ? ORDER BY t.sort_order, t.name, t.id"
    )


@app.get("/api/tags")
def tags(scope: str = "media"):
    """标签列表：默认素材标签；?scope=music 取音乐标签（两个域互不相通）。"""
    scope = _tag_scope(scope)
    with db.connect() as conn:
        rows = conn.execute(_tag_count_sql(scope), (scope,)).fetchall()
        return ok([dict(r) for r in rows])


class TagIn(BaseModel):
    name: str
    color: str = "#3b82f6"
    scope: str = "media"


@app.post("/api/tags")
def create_tag(body: TagIn):
    scope = _tag_scope(body.scope)
    name = body.name.strip()
    if not name:
        raise err("标签名称不能为空")
    with db.connect() as conn:
        pos = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS p FROM tags WHERE scope = ?", (scope,)
        ).fetchone()["p"]
        try:
            cur = conn.execute(
                "INSERT INTO tags (name, color, sort_order, scope) VALUES (?, ?, ?, ?)",
                (name, body.color, pos, scope),
            )
        except sqlite3.IntegrityError:
            raise err("标签已存在")
        conn.commit()
        return ok({"id": cur.lastrowid, "name": name, "scope": scope})


@app.post("/api/tags/reorder")
def tags_reorder(body: OrderIn):
    """按给定 id 顺序写回 sort_order（侧栏拖拽排序）。

    v4.66：一次只允许同一标签域（media / music）的 id，避免两个域的排序互相串写；
    只更新传入的 id（域内 0..n-1），其它域不受影响。
    """
    ids = [int(i) for i in body.ids]
    if not ids:
        return ok()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(f"SELECT id, scope FROM tags WHERE id IN ({marks})", ids).fetchall()
        if len(rows) != len(set(ids)):
            raise err("标签不存在")
        scopes = {r["scope"] for r in rows}
        if len(scopes) > 1:
            raise err("标签顺序更新失败：不能混入不同标签域的标签")
        _check_order(conn, body, "SELECT id FROM tags WHERE scope=? ORDER BY sort_order, name, id",
                     (rows[0]["scope"],))
        for pos, tid in enumerate(ids):
            conn.execute("UPDATE tags SET sort_order = ? WHERE id = ?", (pos, tid))
        conn.commit()
        return ok()


@app.patch("/api/tags/{tag_id}")
def rename_tag(tag_id: int, body: TagIn):
    """重命名标签（只改本域；同名拒绝按同域判断）。"""
    name = body.name.strip()
    if not name:
        raise err("标签名称不能为空")
    with db.connect() as conn:
        row = conn.execute("SELECT id, scope FROM tags WHERE id = ?", (tag_id,)).fetchone()
        if row is None:
            raise err("标签不存在", 404)
        dup = conn.execute(
            "SELECT id FROM tags WHERE name = ? AND id <> ? AND scope = ?",
            (name, tag_id, row["scope"]),
        ).fetchone()
        if dup is not None:
            raise err("标签已存在")
        conn.execute("UPDATE tags SET name = ? WHERE id = ?", (name, tag_id))
        conn.commit()
        return ok({"id": tag_id, "name": name, "scope": row["scope"]})


@app.delete("/api/tags/{tag_id}")
def delete_tag(tag_id: int):
    """删除标签：素材关联与音乐关联一起清（id 全局唯一，分域后彼此不会误删）。"""
    with db.connect() as conn:
        conn.execute("DELETE FROM media_tags WHERE tag_id = ?", (tag_id,))
        conn.execute("DELETE FROM music_tags WHERE tag_id = ?", (tag_id,))
        conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        conn.commit()
        return ok()


# ---------- 素材 ----------

@app.post("/api/library/check")
def library_check():
    with db.connect() as conn:
        try:
            return ok(media_paths.check(conn))
        except (ValueError, OSError, sqlite3.Error):
            raise err("未能安全更新素材路径，已保留原记录。请检查磁盘空间和读写权限。", 409)


class RelinkIn(BaseModel):
    directory: str
    destination: str


class RelinkConfirm(RelinkIn):
    token: str
    confirm_legacy: StrictBool = False


@app.get("/api/library/relink/groups")
def relink_groups():
    with db.connect() as conn:
        return ok(relink.groups(conn))


@app.post("/api/library/relink/preview")
def preview_relink(body: RelinkIn):
    with db.connect() as conn:
        try:
            conn.execute("BEGIN")
            return ok(relink.preview(conn, body.directory, body.destination))
        except ValueError as exc:
            raise err(str(exc))
        except (OSError, RuntimeError, sqlite3.Error):
            raise err("无法核对该目录，请检查路径、磁盘和读取权限")


@app.post("/api/library/relink/confirm")
def confirm_relink(body: RelinkConfirm):
    with db.connect() as conn:
        try:
            return ok(relink.apply(conn, body.directory, body.destination, body.token, body.confirm_legacy))
        except ValueError as exc:
            raise err(str(exc), 409)
        except (OSError, RuntimeError, sqlite3.Error):
            raise err("无法安全完成关联，已保留原记录。请检查磁盘和读写权限。", 409)

@app.get("/api/media")
def media_list(
    folder: int | None = None,
    kind: str | None = None,
    tag: int | None = None,
    q: str | None = None,
    status: str | None = None,
    ratio: str | None = None,
    unfiled: bool = False,
    offset: int = 0,
    limit: int = 60,
    favorites: bool = False,
    sort: str = "recent",
    slot_id: int | None = None,
    added: str = "all",
    origin: str = "",
):
    with db.connect() as conn:
        conn.execute("BEGIN")
        counts = {}
        try:
            usage = clips.Usage(conn, slot_id) if slot_id is not None else None
        except ValueError as exc:
            raise err(str(exc), 409)
        items, total = library.list_media(
            conn, folder_id=folder, kind=kind, tag_id=tag, q=q, status=status,
            ratio=ratio, unfiled=unfiled, offset=offset, limit=limit,
            favorites=favorites, sort=sort, origin=origin, usage=usage, added=added, counts=counts,
        )
        return ok({"items": items, "total": total, "counts": counts})


@app.get("/api/media/{media_id}")
def media_detail(media_id: int):
    with db.connect() as conn:
        item = library.get_media(conn, media_id)
        if item is None:
            raise err("素材不存在", 404)
        return ok(item)


class MediaPatch(BaseModel):
    name: str | None = None
    folder_id: int | None = None
    rating: int | None = None
    note: str | None = None
    tags: list[str] | None = None


@app.patch("/api/media/{media_id}")
def media_update(media_id: int, body: MediaPatch):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item = library.get_media(conn, media_id)
        if item is None:
            raise err("素材不存在", 404)
        fields, params = [], []
        if body.name is not None:
            fields.append("name = ?")
            params.append(body.name.strip() or item["name"])
        if body.rating is not None:
            fields.append("rating = ?")
            params.append(max(0, min(5, body.rating)))
        if body.note is not None:
            fields.append("note = ?")
            params.append(body.note)
        if "folder_id" in body.model_fields_set:
            fields.append("folder_id = ?")
            params.append(body.folder_id)
        if fields:
            table = "clips" if item["clip_in"] is not None else "media"
            conn.execute(f"UPDATE {table} SET {', '.join(fields)} WHERE id = ?", params + [media_id])
        if body.tags is not None:
            names = [t.strip() for t in body.tags if t.strip()]
            conn.execute("DELETE FROM media_tags WHERE media_id = ?", (media_id,))
            for n in names:
                tag = conn.execute(
                    "SELECT id FROM tags WHERE name = ? AND scope = 'media'", (n,)
                ).fetchone()
                if tag is None:
                    cur = conn.execute(
                        "INSERT INTO tags (name, scope) VALUES (?, 'media')", (n,)
                    )
                    tag_id = cur.lastrowid
                else:
                    tag_id = tag["id"]
                conn.execute(
                    "INSERT OR IGNORE INTO media_tags (media_id, tag_id) VALUES (?, ?)",
                    (media_id, tag_id),
                )
        conn.commit()
        return ok(library.get_media(conn, media_id))


@app.post("/api/media/{media_id}/reveal")
def media_reveal(media_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT abs_path FROM media_items WHERE id = ?", (media_id,)).fetchone()
    if row is None:
        raise err("素材不存在", 404)
    p = Path(row["abs_path"])
    if not p.exists():
        raise err("文件不存在", 404)
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(p)], check=False)
        elif sys.platform.startswith("win"):
            subprocess.run(["explorer", "/select,", str(p)], check=False)
        else:
            subprocess.run(["xdg-open", str(p.parent)], check=False)
    except Exception as e:
        raise err("无法打开文件夹：" + str(e), 500)
    return ok()


class RemoveIn(BaseModel):
    ids: list[StrictInt]
    token: str = ""
    remove_file: StrictBool = False


@app.post("/api/media/removal")
def media_removal(body: RemoveIn):
    with db.connect() as conn:
        try:
            if not body.token:
                conn.execute("BEGIN")
                return ok(library.removal_preview(conn, body.ids))
            library.remove_many(conn, body.ids, token=body.token, remove_file=body.remove_file)
            return ok()
        except ValueError as exc:
            raise err(str(exc), 409)


@app.delete("/api/media/{media_id}")
def media_delete(media_id: int, remove_file: bool = False):
    with db.connect() as conn:
        try:
            library.delete_media(conn, media_id, remove_file=remove_file)
        except ValueError as exc:
            raise err(str(exc), 409)
        return ok()


class KindChange(BaseModel):
    ids: list[StrictInt]
    kind: str


@app.post("/api/media/change-kind")
def change_media_kind(body: KindChange):
    with db.connect() as conn:
        try:
            return ok(library.change_kind(conn, body.ids, body.kind))
        except ValueError as exc:
            raise err(str(exc), 409)


@app.get("/api/media/{media_id}/file")
def media_file(media_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT source_id,abs_path,status FROM media_items WHERE id = ?", (media_id,)).fetchone()
        if not row or not media_paths.readable(conn, row["source_id"], Path(row["abs_path"]), row["status"]):
            raise err("原文件不可用，请重新检查或关联文件夹", 404)
        return FileResponse(row["abs_path"], headers={"Cache-Control": "no-store"})


def _thumbnail_info(media_id: int, candidate_id: int | None):
    with db.connect() as conn:
        if candidate_id is None:
            return conn.execute("SELECT * FROM media_items WHERE id=?", (media_id,)).fetchone()
        row = conn.execute(
            "SELECT m.*,c.trim_in,c.trim_out FROM media_items m JOIN candidates c ON c.media_id=m.id "
            "WHERE m.id=? AND c.id=?", (media_id, candidate_id)).fetchone()
        if row and row["clip_in"] is None and row["trim_in"] is not None:
            # v7 直接裁点也应预览所取区间，不改写旧候选。
            item = dict(row)
            try:
                item["clip_in"], item["clip_out"], item["duration"] = selection.seg_trim(item)
            except ValueError:
                return None
            return item
        return row


@app.get("/api/thumb/{media_id}")
async def thumb(media_id: int, request: Request, candidate_id: int | None = None):
    import asyncio
    row = await asyncio.to_thread(_thumbnail_info, media_id, candidate_id)
    if row and row["clip_in"] is not None:
        path = await clips.thumbnail(dict(row), request)
        if path:
            return FileResponse(path, headers={"Cache-Control": "no-store"})
    if row and row["thumb"]:
        p = db.LIBRARY_ROOT / row["thumb"]
        if p.is_file():
            return FileResponse(p)
    raise err("无缩略图", 404)


# ---------- 入库 / 扫描 / 重扫 ----------

@app.post("/api/upload")
def upload(files: list[UploadFile] = File(...), folder: int | None = None, kind: str = "video",
           tag_id: int | None = None, batch_id: str | None = None):
    try:
        return ok(material_drop.upload(files, kind, folder, tag_id, batch_id))
    except material_drop.BatchConflict as exc:
        err(str(exc), 409)
    except ValueError as exc:
        err(str(exc))


@app.get("/api/upload/status")
def upload_status(batch_id: str):
    return ok(material_drop.status(batch_id))


class ScanIn(BaseModel):
    dir: str
    folder: int | None = None
    kind: str = "video"


# ---------- 扫描（后台作业 + 进度 + 可取消）----------

SCAN: dict = {"id": None, "running": False, "report": {}, "cancel": None}
_SCAN_LOCK = threading.Lock()


def _scan_worker(job_id: str, dir_path: Path, folder_id: int | None, kind: str) -> None:
    def progress(rep: dict) -> None:
        with _SCAN_LOCK:
            SCAN["report"] = rep

    rep: dict = {"total": 0, "done": 0, "added": 0, "updated": 0, "skipped": 0,
                 "errors": [], "current": "", "canceled": False}
    try:
        with db.connect() as conn:
            rep = library.scan_dir(
                conn, dir_path, folder_id=folder_id, kind=kind,
                cancel_event=SCAN["cancel"], progress=progress,
            )
            conn.commit()
        rep["ok"] = True
    except Exception as e:  # 整个作业级失败（目录不可读等）
        rep = dict(SCAN.get("report") or rep)
        rep["ok"] = False
        rep["error"] = library._human_error(e)
    finally:
        rep["running"] = False
        rep["job_id"] = job_id
        with _SCAN_LOCK:
            SCAN["report"] = rep
            SCAN["running"] = False
            SCAN["cancel"] = None


@app.post("/api/scan")
def scan(body: ScanIn):
    if body.kind not in ("video", "clip"):
        raise err("kind 只能是 video（成片）或 clip（片段）")
    if SCAN["running"]:
        raise err("已有扫描在进行中，先等它完成或点「取消扫描」")
    dir_path = Path(body.dir).expanduser().resolve()
    if not dir_path.is_dir():
        raise err(f"不是文件夹：{dir_path}")
    with db.connect() as conn:
        # v4.45：同一目录再次扫描时刷新时间戳，「最近扫描」据 created_at 倒序取前几条
        conn.execute(
            "INSERT INTO scan_roots (dir, created_at) VALUES (?, datetime('now','localtime')) "
            "ON CONFLICT(dir) DO UPDATE SET created_at = excluded.created_at",
            (str(dir_path),),
        )
        conn.commit()
    job_id = uuid.uuid4().hex[:8]
    with _SCAN_LOCK:
        SCAN.update({
            "id": job_id, "running": True, "cancel": threading.Event(),
            "report": {"total": 0, "done": 0, "added": 0, "updated": 0, "skipped": 0,
                       "errors": [], "current": "", "canceled": False,
                       "running": True, "job_id": job_id},
        })
    threading.Thread(
        target=_scan_worker, args=(job_id, dir_path, body.folder, body.kind), daemon=True
    ).start()
    return ok({"job_id": job_id})


@app.get("/api/scan/status")
def scan_status():
    with _SCAN_LOCK:
        rep = dict(SCAN.get("report") or {})
        rep["running"] = bool(SCAN["running"])
        rep["job_id"] = SCAN.get("id")
    return ok(rep)


@app.post("/api/scan/cancel")
def scan_cancel():
    ev = SCAN.get("cancel")
    if not SCAN["running"] or ev is None:
        return ok({"canceled": False})
    ev.set()
    return ok({"canceled": True})


@app.get("/api/scan_roots")
def scan_roots():
    with db.connect() as conn:
        # v4.45：最近扫描目录按时间倒序（前端取前 5 条展示）
        return ok([dict(r) for r in conn.execute("SELECT * FROM scan_roots ORDER BY created_at DESC, id DESC").fetchall()])


@app.delete("/api/scan_roots/{root_id}")
def scan_root_delete(root_id: int):
    with db.connect() as conn:
        conn.execute("DELETE FROM scan_roots WHERE id = ?", (root_id,))
        conn.commit()
        return ok()


@app.post("/api/rescan")
def do_rescan():
    with db.connect() as conn:
        result = library.rescan(conn)
        return ok(result)


# ---------- 拆条 ----------

def _split_job(media_id: int) -> None:
    try:
        with db.connect() as conn:
            library.split_to_clips(conn, media_id, claimed=True)
    except Exception as e:
        print(f"[split] {media_id}: {e}")


@app.post("/api/media/{media_id}/split")
def split(media_id: int, background: BackgroundTasks):
    with db.connect() as conn:
        try:
            library.begin_split(conn, media_id)
        except ValueError as exc:
            raise err(str(exc), 409)
    background.add_task(_split_job, media_id)
    return ok()


# ---------- 爆款框架（M2b） ----------



def _fw_detail(conn: sqlite3.Connection, fid: int) -> dict | None:
    fw = conn.execute("SELECT * FROM frameworks WHERE id = ?", (fid,)).fetchone()
    if fw is None:
        return None
    out = dict(fw)
    slots = []
    # 仅向工作台返回可用性。素材被外部移动后，即使尚未重扫，也不能计作可出片。
    available: dict[int, bool] = {}
    # 取字只读素材标签。这里的展示信息不放入选片快照，改标签不换搭配。
    labels: dict[int, list[str]] = {}
    for row in conn.execute(
        "SELECT DISTINCT mt.media_id, t.name, t.sort_order FROM slots s "
        "JOIN candidates c ON c.slot_id=s.id JOIN media_tags mt ON mt.media_id=c.media_id "
        "JOIN tags t ON t.id=mt.tag_id WHERE s.framework_id=? AND t.scope='media' "
        "ORDER BY t.sort_order, t.name", (fid,)
    ):
        labels.setdefault(row["media_id"], []).append(row["name"])
    for s in conn.execute(
        "SELECT * FROM slots WHERE framework_id = ? ORDER BY position, id", (fid,)
    ).fetchall():
        s = dict(s)
        cands = []
        for c in conn.execute(
            "SELECT c.id, c.media_id, c.letter, c.position, c.trim_in, c.trim_out, "
            "m.name AS media_name, m.duration, m.width, m.height, m.ratio, m.thumb, m.abs_path, "
            "m.source_id,m.source_duration,m.source_name,m.clip_in,m.clip_out,m.split_status, "
            "m.status AS media_status, m.tc_start, m.tc_end, m.kind AS media_kind "
            "FROM candidates c CROSS JOIN media_items m ON m.id = c.media_id "
            "WHERE c.slot_id=? AND m.id IN (SELECT media_id FROM candidates WHERE slot_id=?) "
            "ORDER BY c.position, c.id", (s["id"], s["id"]),
        ).fetchall():
            cand = dict(c)
            path = Path(cand.pop("abs_path") or "")
            mid = cand["source_id"]
            if mid not in available:
                available[mid] = media_paths.readable(conn, mid, path, cand["media_status"])
            cand["available"] = available[mid]
            cand["tags"] = labels.get(cand["media_id"], [])
            cands.append(cand)
        s["candidates"] = cands
        slots.append(s)
    out["slots"] = slots
    return out


@app.get("/api/frameworks")
def frameworks_list():
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT f.*, "
            "(SELECT COUNT(*) FROM slots s WHERE s.framework_id = f.id) AS slot_count, "
            "(SELECT COUNT(*) FROM candidates c JOIN slots s ON s.id = c.slot_id "
            " WHERE s.framework_id = f.id) AS cand_count, "
            "(SELECT c.media_id FROM slots s JOIN candidates c ON c.slot_id = s.id "
            " WHERE s.framework_id = f.id ORDER BY s.position, c.position LIMIT 1) AS cover_media_id "
            "FROM frameworks f ORDER BY f.id DESC"
        ).fetchall()
        return ok([dict(r) for r in rows])


class FrameworkIn(BaseModel):
    name: str
    note: str = ""


@app.post("/api/frameworks")
def framework_create(body: FrameworkIn):
    with db.connect() as conn:
        cur = conn.execute("INSERT INTO frameworks (name, note) VALUES (?, ?)", (body.name.strip(), body.note))
        conn.commit()
        return ok({"id": cur.lastrowid})


@app.get("/api/frameworks/{fid}")
def framework_get(fid: int):
    with db.connect() as conn:
        d = _fw_detail(conn, fid)
        if d is None:
            raise err("框架不存在", 404)
        return ok(d)


class FrameworkPatch(FrameworkIn):
    expected_name: str | None = None


@app.patch("/api/frameworks/{fid}")
def framework_patch(fid: int, body: FrameworkPatch):
    name = body.name.strip()
    if not name:
        raise err("框架名称不能为空")
    with db.connect() as conn:
        # 更名与原名比较同一条语句完成，不把读取详情时的备注写回。
        if body.expected_name is not None:
            result = conn.execute("UPDATE frameworks SET name=? WHERE id=? AND name=?",
                                  (name, fid, body.expected_name))
        else:
            result = conn.execute("UPDATE frameworks SET name=?, note=? WHERE id=?", (name, body.note, fid))
        if not result.rowcount:
            if not conn.execute("SELECT 1 FROM frameworks WHERE id=?", (fid,)).fetchone():
                raise err("框架不存在", 404)
            raise err("框架名称已变更，请重新编辑", 409)
        conn.commit()
        return ok(_fw_detail(conn, fid))


@app.delete("/api/frameworks/{fid}")
def framework_delete(fid: int):
    with db.connect() as conn:
        for s in conn.execute("SELECT id FROM slots WHERE framework_id = ?", (fid,)).fetchall():
            conn.execute("DELETE FROM candidates WHERE slot_id = ?", (s["id"],))
        conn.execute("DELETE FROM slots WHERE framework_id = ?", (fid,))
        conn.execute("DELETE FROM frameworks WHERE id = ?", (fid,))
        conn.commit()
        return ok()


class SlotIn(BaseModel):
    name: str


@app.post("/api/frameworks/{fid}/slots")
def slot_create(fid: int, body: SlotIn):
    with db.connect() as conn:
        fw = conn.execute("SELECT id FROM frameworks WHERE id = ?", (fid,)).fetchone()
        if fw is None:
            raise err("框架不存在", 404)
        row = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM slots WHERE framework_id = ?", (fid,)).fetchone()
        cur = conn.execute("INSERT INTO slots (framework_id, name, position) VALUES (?, ?, ?)", (fid, body.name.strip(), row["p"]))
        conn.commit()
        return ok({"id": cur.lastrowid, "position": row["p"]})


class SlotPatch(BaseModel):
    name: str | None = None
    auto_rule: str | None = None


@app.patch("/api/slots/{sid}")
def slot_patch(sid: int, body: SlotPatch):
    with db.connect() as conn:
        s = conn.execute("SELECT id FROM slots WHERE id = ?", (sid,)).fetchone()
        if s is None:
            raise err("槽位不存在", 404)
        if body.name is not None:
            conn.execute("UPDATE slots SET name = ? WHERE id = ?", (body.name.strip(), sid))
        if body.auto_rule is not None:
            conn.execute("UPDATE slots SET auto_rule = ? WHERE id = ?", (body.auto_rule, sid))
        conn.commit()
        return ok()


@app.delete("/api/slots/{sid}")
def slot_delete(sid: int):
    with db.connect() as conn:
        conn.execute("DELETE FROM candidates WHERE slot_id = ?", (sid,))
        conn.execute("DELETE FROM slots WHERE id = ?", (sid,))
        conn.commit()
        return ok()


@app.post("/api/frameworks/{fid}/slots/reorder")
def slots_reorder(fid: int, body: OrderIn):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_order(conn, body, "SELECT id FROM slots WHERE framework_id=? ORDER BY position, id", (fid,))
        for pos, sid in enumerate(body.ids):
            conn.execute(
                "UPDATE slots SET position = ? WHERE id = ? AND framework_id = ?",
                (pos, sid, fid),
            )
        conn.commit()
        return ok()


class ClipIn(BaseModel):
    media_id: StrictInt
    start: StrictInt | StrictFloat | str
    end: StrictInt | StrictFloat | str
    to_end: StrictBool = False
    relative: StrictBool = False
    slot_id: StrictInt | None = None
    candidate_id: StrictInt | None = None
    expected: dict | None = None
    letter: str = ""
    allow_duplicate: StrictBool = False
    request_id: str = ""


def _write_selection(write, *args):
    try:
        with db.connect() as conn:
            return ok(write(conn, *args))
    except ValueError as exc:
        raise err(str(exc), 409)
    except (OSError, sqlite3.Error) as exc:
        raise err(f"素材库写入失败，已保留本次设置。请检查 {db.LIBRARY_ROOT} 空间和权限后重试。{exc}", 507)


@app.post("/api/clips")
def save_clip(body: ClipIn):
    if body.allow_duplicate and not body.request_id:
        raise err("请确认是否保留重复候选")
    return _write_selection(clips.save, body.model_dump())


class CandidatesIn(BaseModel):
    media_ids: list[StrictInt]
    repeat_ids: list[StrictInt] = []
    rule: StrictBool = False
    preview: StrictBool = False
    request_id: str = ""


@app.post("/api/slots/{sid}/candidates")
def candidates_add(sid: int, body: CandidatesIn):
    return _write_selection(clips.add, sid, body.model_dump())


class CandidatePatch(BaseModel):
    letter: str | None = None
    # C3：候选级裁剪（同一候选被所有任务共享）；null = 整段
    trim_in: float | None = None
    trim_out: float | None = None


@app.patch("/api/candidates/{cid}")
def candidate_patch(cid: int, body: CandidatePatch):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        c = conn.execute(
            "SELECT c.id, c.trim_in, c.trim_out, m.duration AS media_duration,m.clip_in,m.source_id,m.source_duration "
            "FROM candidates c CROSS JOIN media_items m ON m.id = c.media_id WHERE c.id=? "
            "AND m.id=(SELECT media_id FROM candidates WHERE id=?)", (cid, cid),
        ).fetchone()
        if c is None:
            raise err("候选不存在", 404)
        if body.letter is not None:
            letter = body.letter.lower()
            if letter not in ("", "a", "b", "c"):
                raise err("组字母只能是 a/b/c，或留空表示未分配")
            conn.execute("UPDATE candidates SET letter = ? WHERE id = ?", (letter, cid))
        if "trim_in" in body.model_fields_set or "trim_out" in body.model_fields_set:
            ti = body.trim_in if "trim_in" in body.model_fields_set else c["trim_in"]
            to = body.trim_out if "trim_out" in body.model_fields_set else c["trim_out"]
            if (ti is None) != (to is None):
                raise err("裁剪需同时设置入点和出点（或都留空表示整段）")
            if ti is None and to is None:
                conn.execute("UPDATE candidates SET trim_in = NULL, trim_out = NULL WHERE id = ?", (cid,))
            else:
                if c["clip_in"] is not None:
                    raise err("请从候选剪刀重新取段，不可对引用片段叠加旧裁点")
                try:
                    clips.interval(c, ti, to)
                except ValueError as exc:
                    raise err(str(exc))
                conn.execute(
                    "UPDATE candidates SET trim_in = ?, trim_out = ? WHERE id = ?", (ti, to, cid)
                )
        conn.commit()
        return ok({"id": cid})


@app.delete("/api/candidates/{cid}")
def candidate_delete(cid: int):
    with db.connect() as conn:
        conn.execute("DELETE FROM candidates WHERE id = ?", (cid,))
        conn.commit()
        return ok()


# ---------- 出片任务（M2c） ----------

import json as _json

from . import tasks as tasks_mod


def _norm_allow_mixed(value) -> bool:
    """v4.77 比例过滤放宽开关：缺省 / None = 开；只接受真正的布尔值。"""
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    raise err("跨比例填充开关无效（只能是开或关）")


class NameRule(BaseModel):
    candidate_ids: list[StrictInt]
    text: str
    position: str = "before_seq"


class TaskItem(BaseModel):
    framework_id: StrictInt
    count: StrictInt
    group_scope: str | None = None
    overflow_policy: str = "stop"
    selection_seed: str | None = None
    selection_version: StrictInt | None = None
    plan_digest: str | None = None
    swap_mode: str = "fixed"
    fixed_group: str = "a"
    ratios: list[str] = []
    vary: dict = {}
    # C1 基础剪辑第二批：每个条目各自的输出规格
    name_tpl: str = ""
    name_rules: list[NameRule] = []
    audio_norm: bool = False
    fill: str = "blur"
    cover_mode: str = "first"
    cover_sec: float = 0.0
    # C2 包装：水印与片尾 CTA（空 dict = 关闭）
    watermark: dict = {}
    cta: dict = {}
    # 整项替换任务级配置。省略 / None 继承，{} 明确关闭，不能按真值回退。
    music: dict | None = None
    subtitle: Any = None  # 同 TaskIn，非对象由 _norm_subtitle 报中文 400
    # v4.77 比例过滤放宽：同比例候选优先，缺了回退其他比例并自动填充（默认开）
    allow_mixed_ratio: Any = True


WATERMARK_POS_MIN, WATERMARK_POS_MAX = 1, 9
WATERMARK_SCALE_MIN, WATERMARK_SCALE_MAX = 5, 30
WATERMARK_OPACITY_MIN, WATERMARK_OPACITY_MAX = 10, 100
CTA_SECONDS_MIN, CTA_SECONDS_MAX = 1.0, 10.0


def _norm_watermark(conn: sqlite3.Connection, spec) -> dict:
    """校验并归一水印配置；空/未选素材 = 关闭。"""
    if not isinstance(spec, dict) or not spec.get("asset_id"):
        return {}
    try:
        asset_id = int(spec["asset_id"])
    except (TypeError, ValueError):
        raise err("水印素材无效")
    if assets_mod.get_asset(conn, asset_id) is None:
        raise err("水印素材不存在")
    def _int_opt(key: str, default: int) -> int:
        v = spec.get(key)
        return default if v is None or v == "" else int(v)

    try:
        position = _int_opt("position", 5)
        scale = _int_opt("scale", 15)
        opacity = _int_opt("opacity", 80)
    except (TypeError, ValueError):
        raise err("水印参数无效")
    if not WATERMARK_POS_MIN <= position <= WATERMARK_POS_MAX:
        raise err(f"水印位置只能是 {WATERMARK_POS_MIN}–{WATERMARK_POS_MAX}")
    if not WATERMARK_SCALE_MIN <= scale <= WATERMARK_SCALE_MAX:
        raise err(f"水印大小需在 {WATERMARK_SCALE_MIN}–{WATERMARK_SCALE_MAX}%")
    if not WATERMARK_OPACITY_MIN <= opacity <= WATERMARK_OPACITY_MAX:
        raise err(f"水印透明度需在 {WATERMARK_OPACITY_MIN}–{WATERMARK_OPACITY_MAX}%")
    return {"asset_id": asset_id, "position": position, "scale": scale, "opacity": opacity}


def _norm_cta(conn: sqlite3.Connection, spec) -> dict:
    """校验并归一片尾 CTA 配置；空/未选图片 = 关闭。"""
    if not isinstance(spec, dict) or not spec.get("asset_id"):
        return {}
    try:
        asset_id = int(spec["asset_id"])
    except (TypeError, ValueError):
        raise err("片尾 CTA 图片无效")
    if assets_mod.get_asset(conn, asset_id) is None:
        raise err("片尾 CTA 图片不存在")
    try:
        seconds = float(spec.get("seconds") or 3)
    except (TypeError, ValueError):
        raise err("片尾 CTA 时长无效")
    if not CTA_SECONDS_MIN <= seconds <= CTA_SECONDS_MAX:
        raise err(f"片尾 CTA 时长需在 {CTA_SECONDS_MIN:g}–{CTA_SECONDS_MAX:g} 秒")
    return {"asset_id": asset_id, "seconds": round(seconds, 1)}


# ---- S5 音乐应用（BGM）：任务级配置校验 / 归一 ----
# 四层级联（越具体越优先）：全局 → 按框架批次 → 单条成片（item_index+seq）→ 片段（media_id）。
# 存储形态 = tasks.music 或 config 条目内的 music（未启用存 "{}"）。层级项只保留显式给出的覆盖字段，
# 渲染时由 tasks.music_merge 逐层合并，避免把默认值误当成「显式覆盖」。
MUSIC_MODES = ("fixed", "random")
MUSIC_VOLUMES = (0.08, 0.12, 0.18)
MUSIC_FADE_MAX = 5.0


def _music_track_ids(conn: sqlite3.Connection, raw) -> list[int]:
    """校验曲目池：非空、每首都存在于 music 表、去重保序。"""
    if not isinstance(raw, list) or not raw:
        raise err("请至少选择一首音乐")
    ids: list[int] = []
    for value in raw:
        try:
            tid = int(value)
        except (TypeError, ValueError):
            raise err("音乐编号无效")
        if music_mod.get_music(conn, tid) is None:
            raise err(f"音乐不存在: {tid}")
        if tid not in ids:
            ids.append(tid)
    return ids


def _music_float(spec: dict, key: str, label: str) -> float:
    try:
        return float(spec[key])
    except (TypeError, ValueError):
        raise err(f"BGM {label}无效")


def _norm_music_fields(conn: sqlite3.Connection, spec: dict) -> dict:
    """归一单层 BGM 的可覆盖字段；只保留显式给出的键（trim 成对给或都不给）。"""
    out: dict = {}
    if "track_ids" in spec:
        out["track_ids"] = _music_track_ids(conn, spec.get("track_ids"))
    if "volume" in spec:
        volume = round(_music_float(spec, "volume", "音量"), 3)
        if volume not in MUSIC_VOLUMES:
            raise err("BGM 音量只能是 0.08 / 0.12 / 0.18")
        out["volume"] = volume
    if "loop" in spec:
        out["loop"] = bool(spec.get("loop"))
    for key, label in (("fade_in", "淡入"), ("fade_out", "淡出")):
        if key in spec:
            value = round(_music_float(spec, key, label + "时长"), 1)
            if not 0 <= value <= MUSIC_FADE_MAX:
                raise err(f"BGM {label}时长需在 0–{MUSIC_FADE_MAX:g} 秒")
            out[key] = value
    if "trim_in" in spec or "trim_out" in spec:
        ti_raw, to_raw = spec.get("trim_in"), spec.get("trim_out")
        if (ti_raw is None) != (to_raw is None):
            raise err("BGM 裁剪需同时设置入点和出点（或都留空表示整首）")
        if ti_raw is None:
            out["trim_in"] = out["trim_out"] = None
        else:
            ti = round(_music_float(spec, "trim_in", "裁剪入点"), 2)
            to = round(_music_float(spec, "trim_out", "裁剪出点"), 2)
            if ti < 0:
                raise err("BGM 裁剪入点不能小于 0")
            if to <= ti:
                raise err("BGM 裁剪出点需大于入点")
            out["trim_in"], out["trim_out"] = ti, to
    return out


def _check_music_trim(conn: sqlite3.Connection, pool: list[int], cfg: dict) -> None:
    """裁剪区间必须落在池内每首曲目的时长内（随机池里任选一首都不能越界）。"""
    ti, to = cfg.get("trim_in"), cfg.get("trim_out")
    if ti is None or to is None:
        return
    for tid in pool:
        row = conn.execute("SELECT name, duration FROM music WHERE id = ?", (tid,)).fetchone()
        duration = float(row["duration"] or 0) if row else 0.0
        if duration > 0 and to > duration + 0.01:
            raise err(f"BGM 裁剪出点不能超过音乐时长（{row['name']} {duration:.1f}s）")


def _norm_music(conn: sqlite3.Connection, spec, items: list[TaskItem]) -> dict:
    """校验并归一 BGM 配置；未启用/空 → {}（存库为 "{}"）。"""
    if not isinstance(spec, dict) or not spec:
        return {}
    if not spec.get("enabled"):
        return {}
    mode = str(spec.get("mode") or "fixed").strip().lower()
    if mode not in MUSIC_MODES:
        raise err("BGM 播放方式无效（只能是固定 / 随机）")
    if spec.get("keep_original") is False:
        raise err("本期 BGM 只支持与原声混音，不能替换原声")
    base = _norm_music_fields(conn, spec)
    if not base.get("track_ids"):
        raise err("启用 BGM 时请至少选择一首音乐")
    cfg = {
        "enabled": True,
        "mode": mode,
        "track_ids": base["track_ids"],
        "volume": base.get("volume", 0.12),
        "keep_original": True,
        "loop": base.get("loop", True),
        "fade_in": base.get("fade_in", 0.3),
        "fade_out": base.get("fade_out", 1.5),
        "trim_in": base.get("trim_in"),
        "trim_out": base.get("trim_out"),
    }
    _check_music_trim(conn, cfg["track_ids"], cfg)

    # ---- 按框架批次 ----
    raw_batch = spec.get("batch") or []
    if not isinstance(raw_batch, list):
        raise err("BGM 批次配置无效")
    batch_out: list[dict] = []
    seen_fw: set[int] = set()
    for entry in raw_batch:
        if not isinstance(entry, dict):
            raise err("BGM 批次配置无效")
        try:
            fid = int(entry.get("framework_id"))
        except (TypeError, ValueError):
            raise err("BGM 批次缺少框架")
        if fid in seen_fw:
            raise err("同一框架只能配置一条批次 BGM")
        seen_fw.add(fid)
        if conn.execute("SELECT 1 FROM frameworks WHERE id = ?", (fid,)).fetchone() is None:
            raise err(f"框架不存在: {fid}")
        fields = _norm_music_fields(conn, entry)
        effective = tasks_mod.music_merge(cfg, fields)
        _check_music_trim(conn, effective["track_ids"], effective)
        batch_out.append({"framework_id": fid, **fields})

    # ---- 单条成片（item_index 0-based / seq 1-based，对应 run_task 的批次内序号）----
    raw_singles = spec.get("singles") or []
    if not isinstance(raw_singles, list):
        raise err("BGM 单条成片配置无效")
    singles_out: list[dict] = []
    seen_single: set[tuple[int, int]] = set()
    for entry in raw_singles:
        if not isinstance(entry, dict):
            raise err("BGM 单条成片配置无效")
        try:
            idx = int(entry.get("item_index"))
            seq = int(entry.get("seq"))
        except (TypeError, ValueError):
            raise err("BGM 单条成片缺少条目或序号")
        if not 0 <= idx < len(items):
            raise err("BGM 单条成片的条目不存在")
        count = int(items[idx].count)
        if not 1 <= seq <= count:
            raise err(f"BGM 单条成片的序号需在 1–{count}")
        if (idx, seq) in seen_single:
            raise err("同一条成片只能配置一条 BGM")
        seen_single.add((idx, seq))
        parent = dict(cfg)
        for batch in batch_out:
            if batch["framework_id"] == items[idx].framework_id:
                parent = tasks_mod.music_merge(parent, batch)
        fields = _norm_music_fields(conn, entry)
        effective = tasks_mod.music_merge(parent, fields)
        _check_music_trim(conn, effective["track_ids"], effective)
        singles_out.append({"item_index": idx, "seq": seq, **fields})

    # ---- 片段（按候选 media_id 覆盖；片段 BGM 优先，全局在该区间让位）----
    raw_clips = spec.get("clips") or []
    if not isinstance(raw_clips, list):
        raise err("BGM 片段配置无效")
    clips_out: list[dict] = []
    seen_media: set[int] = set()
    for entry in raw_clips:
        if not isinstance(entry, dict):
            raise err("BGM 片段配置无效")
        try:
            media_id = int(entry.get("media_id"))
        except (TypeError, ValueError):
            raise err("BGM 片段缺少素材")
        if media_id in seen_media:
            raise err("同一片段只能配置一条 BGM")
        seen_media.add(media_id)
        if conn.execute("SELECT 1 FROM media_items WHERE id = ?", (media_id,)).fetchone() is None:
            raise err(f"片段素材不存在: {media_id}")
        fields = _norm_music_fields(conn, entry)
        effective = tasks_mod.music_merge(cfg, fields)
        _check_music_trim(conn, effective["track_ids"], effective)
        clips_out.append({"media_id": media_id, **fields})

    cfg["batch"] = batch_out
    cfg["singles"] = singles_out
    cfg["clips"] = clips_out
    return cfg


def _check_music_clips(music: dict, frameworks):
    if not music.get("clips"):
        return
    selectable = {c["media_id"] for f in frameworks for slot in f["slots"]
                  for c in slot["candidates"] if c["letter"] and c.get("file_state") is not None}
    if any(entry["media_id"] not in selectable for entry in music["clips"]):
        raise err("片段配乐目标已失效，请在配乐设置中重新选择素材")


# ---- S6/S7 字幕：配置校验 / 归一 ----
# 存储形态 = tasks.subtitle 或 config 条目内的 subtitle。两个独立子功能：
#   block = 原片字幕遮挡（选区按【源画面百分比】，每段输入按各自源尺寸套用）
#   gen   = ASR 生成字幕（任务准备阶段识别唯一素材，每条成片按自己的时间轴烧录）
# 归一后总是写全量字段（默认值也落库），前端可直接回显；未知字段丢弃。
SUBTITLE_BLOCK_STYLES = ("blur", "bar", "crop")
SUBTITLE_GEN_SIZES = ("s", "m", "l")
SUBTITLE_GEN_POS = ("bottom", "mid")
SUBTITLE_GEN_BGS = ("none", "semi")
SUBTITLE_DEFAULT_BOX = {"x": 0.0, "y": 74.0, "w": 100.0, "h": 15.0}
# 默认遮挡「关」：省略 subtitle 的任务完全不出字幕、不遮挡、不重编码（保留流拷贝快路径），
# 老任务重跑行为不变。UI 新流程会显式传 block.en=true 作为界面默认，后端不替它决定。
SUBTITLE_DEFAULT_BLOCK = {"en": False, "style": "blur", "box": dict(SUBTITLE_DEFAULT_BOX)}
SUBTITLE_DEFAULT_GEN = {"en": False, "size": "m", "pos": "bottom", "stroke": True, "bg": "none"}


def _subtitle_bool(spec: dict, key: str, label: str, default: bool) -> bool:
    """布尔开关：缺省/None 用默认值，其他非 bool 类型一律 400（不猜 "false" 字符串）。"""
    value = spec.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise err(f"{label}只能是开或关")
    return value


def _subtitle_enum(spec: dict, key: str, message: str,
                   allowed: tuple[str, ...], default: str) -> str:
    value = spec.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or value not in allowed:
        raise err(message)
    return value


def _subtitle_number(value, label: str, minimum: float) -> float:
    """选区数值：必须是数字（bool/字符串都不算），范围 [minimum, 100]。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise err(f"{label}需为数字（0–100 的百分比）")
    number = float(value)
    if not minimum <= number <= 100.0:
        raise err(f"{label}需在 {minimum:g}–100 之间")
    return round(number, 2)


def _norm_subtitle_box(raw) -> dict:
    """遮挡选区 {x,y,w,h}（源画面百分比）：宽高 ≥1、右下角不越界。"""
    if raw is None:
        return dict(SUBTITLE_DEFAULT_BOX)
    if not isinstance(raw, dict):
        raise err("字幕遮挡选区格式无效")
    box = {}
    for key, label, low in (
        ("x", "字幕遮挡选区横坐标", 0.0),
        ("y", "字幕遮挡选区纵坐标", 0.0),
        ("w", "字幕遮挡选区宽度", 1.0),
        ("h", "字幕遮挡选区高度", 1.0),
    ):
        box[key] = _subtitle_number(raw.get(key, SUBTITLE_DEFAULT_BOX[key]), label, low)
    # 浮点容差：x=74.0 + w=26.0 不该因为 1e-14 误差被判越界
    if box["x"] + box["w"] > 100.0 + 1e-6:
        raise err("字幕遮挡选区横向越界（横坐标 + 宽度不能超过 100）")
    if box["y"] + box["h"] > 100.0 + 1e-6:
        raise err("字幕遮挡选区纵向越界（纵坐标 + 高度不能超过 100）")
    return box


def _norm_subtitle(spec) -> dict:
    """校验并归一字幕配置；整体省略 = 默认（遮挡关、生成关，保持旧渲染行为）。

    - ``block.en=false``：遮挡关闭，样式/选区回落默认值（前端可回显恢复）；
    - ``gen.en=false``：生成关闭，样式字段仍归一后落库；
    - 未知字段忽略（不报错），便于前端先加字段后端再跟进。
    """
    if spec is None:
        data: dict = {}
    elif isinstance(spec, dict):
        data = spec
    else:
        raise err("字幕配置格式无效")
    block_raw = data.get("block")
    if block_raw is None:
        block_raw = {}
    if not isinstance(block_raw, dict):
        raise err("字幕遮挡配置格式无效")
    block_en = _subtitle_bool(block_raw, "en", "字幕遮挡开关", False)
    block_style = _subtitle_enum(
        block_raw, "style", "字幕遮挡样式无效（只能是模糊 / 纯色条 / 裁切）",
        SUBTITLE_BLOCK_STYLES, "blur",
    )
    box = _norm_subtitle_box(block_raw.get("box"))
    if block_en:
        block = {"en": True, "style": block_style, "box": box}
    else:
        # 关闭时没有「生效中的选区」，样式/选区回落默认值（en 保持 false），
        # 避免前端上次的临时框被当成配置保留下来
        block = {**SUBTITLE_DEFAULT_BLOCK, "en": False, "box": dict(SUBTITLE_DEFAULT_BOX)}
    gen_raw = data.get("gen")
    if gen_raw is None:
        gen_raw = {}
    if not isinstance(gen_raw, dict):
        raise err("生成字幕配置格式无效")
    gen = {
        "en": _subtitle_bool(gen_raw, "en", "生成字幕开关", False),
        "size": _subtitle_enum(
            gen_raw, "size", "字幕字号无效（只能是小 / 中 / 大）", SUBTITLE_GEN_SIZES, "m"
        ),
        "pos": _subtitle_enum(
            gen_raw, "pos", "字幕位置无效（只能是底部 / 中下）", SUBTITLE_GEN_POS, "bottom"
        ),
        "stroke": _subtitle_bool(gen_raw, "stroke", "字幕描边开关", True),
        "bg": _subtitle_enum(
            gen_raw, "bg", "字幕背景条无效（只能是无 / 半透明）", SUBTITLE_GEN_BGS, "none"
        ),
    }
    return {"block": block, "gen": gen}


class TaskIn(BaseModel):
    name: str = ""
    items: list[TaskItem]
    output_dir: str | None = None
    # S5 音乐应用：任务级 BGM 配置（None/空/未启用 = 不混 BGM）
    music: dict | None = None
    # S6/S7 字幕：原片遮挡 + ASR 生成（任务级一份；None/省略 = 默认：遮挡关、生成关）。
    # 故意用 Any 而不是 dict：非对象类型交给 _norm_subtitle 报中文 400，而不是 pydantic 422。
    subtitle: Any = None


def _task_items(body: TaskIn) -> tuple[list[dict], int]:
    """预检与创建共用的边界。缺范围的旧请求不可被模型默认值改成仅 A。"""
    if not body.items:
        raise err("至少选择一个框架")
    total = 0
    for it in body.items:
        if it.count < 1:
            raise err("条数至少为 1")
        if it.swap_mode not in selection.MODES:
            raise err("换片方式无效")
        if "group_scope" in it.model_fields_set:
            if it.group_scope not in (*selection.GROUPS, "all"):
                raise err("素材范围无效，请选择 A、B、C 或全部已分组")
            if it.group_scope != "all":
                it.fixed_group = it.group_scope
        elif it.swap_mode == "unique":
            raise err("组合去重需明确选择素材范围")
        elif it.fixed_group not in selection.GROUPS:
            raise err("固定组无效")
        if it.overflow_policy != "stop" and not (
            it.swap_mode == "unique" and it.overflow_policy == selection.REPEAT
        ):
            raise err("超量处理方式无效")
        if not it.ratios or len(set(it.ratios)) != len(it.ratios):
            raise err("请至少选择一种出片比例，且不能重复")
        if it.selection_seed is not None and (not it.selection_seed.strip() or len(it.selection_seed) > 128):
            raise err("选片种子无效")
        for r in it.ratios:
            if r not in ("9:16", "16:9", "1:1"):
                raise err(f"出片比例无效: {r}")
        if it.fill not in tasks_mod.FILL_MODES:
            raise err("画面填充无效")
        if it.cover_mode not in tasks_mod.COVER_MODES:
            raise err("封面方式无效")
        if not (0 <= float(it.cover_sec) < 86400):
            raise err("封面时间无效")
        it.allow_mixed_ratio = _norm_allow_mixed(it.allow_mixed_ratio)
        tpl = it.name_tpl if it.name_rules else (it.name_tpl or "").strip()
        if len(tpl) > naming.MAX_STEM:
            raise err(f"命名模板不能超过 {naming.MAX_STEM} 个字符")
        it.name_tpl = tpl
        total += it.count * len(it.ratios)
    if total > 100:
        raise err(f"单任务合计不能超过 100 条（当前 {total}）")
    return [it.model_dump(exclude_none=True,
                          exclude={"fixed_group"} if it.group_scope == "all" else set())
            for it in body.items], total


def _task_plan(conn: sqlite3.Connection, items: list[dict], *, submitting=False) -> selection.Plan:
    try:
        return tasks_mod._selection_plan(conn, items)
    except ValueError as exc:
        if submitting and any(it.get("plan_digest") for it in items):
            raise err(f"{selection.STALE}（{exc}）", 409)
        raise err(str(exc))


def _check_packaging_files(conn: sqlite3.Connection, items: list[dict], music: dict):
    """预检过的任务在提交时提示失效资源，旧客户端保留原有渲染时降级策略。"""
    for item in items:
        for key, label in (("watermark", "水印"), ("cta", "片尾 CTA")):
            if item[key]:
                asset = assets_mod.get_asset(conn, item[key]["asset_id"])
                if tasks_mod.file_state(db.LIBRARY_ROOT / asset["path"]) is None:
                    raise err(f"{label}图片无法读取：{asset['name']}，请恢复文件或重新选择")
        for key in ("intro", "outro"):
            mid = item["vary"].get(key)
            if mid and tasks_mod._resolve_media(conn, mid) is None:
                raise err(f"片头/片尾文件无法读取：{mid}，请恢复文件或重新选择")
    layers = []
    for cfg in [music, *(item["music"] for item in items if "music" in item)]:
        layers.extend([cfg, *cfg.get("batch", []), *cfg.get("singles", []), *cfg.get("clips", [])])
    for tid in {tid for layer in layers for tid in layer.get("track_ids", [])}:
        track = conn.execute("SELECT name, path FROM music WHERE id=?", (tid,)).fetchone()
        if tasks_mod.file_state(db.LIBRARY_ROOT / track["path"]) is None:
            raise err(f"音乐文件无法读取：{track['name']}，请恢复文件或重新选择")


def _check_name_rules(items: list[dict], plan: selection.Plan):
    for i, item in enumerate(items, 1):
        try:
            naming.validate_rules(item["name_rules"], plan.frameworks[item["framework_id"]])
        except ValueError as exc:
            raise err(f"条目 {i} · {exc}")


@app.post("/api/tasks/preview")
def task_preview(body: TaskIn):
    items, _ = _task_items(body)
    with db.connect() as conn:
        conn.execute("BEGIN")
        plan = _task_plan(conn, items)
        _check_name_rules(items, plan)
        preview = plan.preview()
        if any(item["name_rules"] for item in items):
            preview["name_samples"] = naming.preview_names(items, plan.entries)
        return ok(preview)


@app.post("/api/naming/preview")
def planned_name_preview(body: TaskIn, item_index: int | None = None):
    """沿用已检查的种子和摘要。只返回命名样例，不改变已确认的计划。"""
    items, _ = _task_items(body)
    with db.connect() as conn:
        conn.execute("BEGIN")
        plan = _task_plan(conn, items, submitting=True)
        for item, token in zip(items, plan.items):
            if item.get("plan_digest") != token["plan_digest"]:
                raise err(selection.STALE, 409)
        _check_name_rules(items, plan)
        if item_index is not None and not 0 <= item_index < len(items):
            raise err("命名预览条目不存在")
        return ok({"samples": naming.preview_names(items, plan.entries, item_index=item_index),
                   "unknown": naming.unknown_vars(items[item_index or 0]["name_tpl"])})


def _task_packaging(conn, body, items, plan, modern):
    """工作台提交、连接器预检和最终入队共用同一套包装归一及资源检查。"""
    for index, (it, item) in enumerate(zip(body.items, items)):
        vary = it.vary or {}
        for k in ("intro", "outro"):
            mid = vary.get(k)
            if mid:
                m = conn.execute("SELECT id FROM media_items WHERE id = ?", (mid,)).fetchone()
                if m is None:
                    raise err(f"片头/片尾素材不存在: {mid}")
        # C2：水印 / 片尾 CTA（引用 assets 表，校验后归一写回 config）
        item["watermark"] = _norm_watermark(conn, it.watermark)
        item["cta"] = _norm_cta(conn, it.cta)
        if it.music is not None:
            cfg = _norm_music(conn, it.music, body.items)
            if any(b["framework_id"] != it.framework_id for b in cfg.get("batch", [])):
                raise err(f"条目 {index + 1} 的批次 BGM 只能指定当前框架")
            if any(s["item_index"] != index for s in cfg.get("singles", [])):
                raise err(f"条目 {index + 1} 的单条成片 BGM 只能指定当前条目")
            _check_music_clips(cfg, [plan.frameworks[it.framework_id]])
            item["music"] = cfg
        if it.subtitle is not None:
            item["subtitle"] = {} if it.subtitle == {} else _norm_subtitle(it.subtitle)
    # S5：任务级 BGM（四层级联；未启用整体存 "{}"，渲染层按无 BGM 快路径走）
    music_cfg = _norm_music(conn, body.music, body.items)
    # S6/S7：任务级字幕（省略/关闭时也存默认值，前端直接回显）
    subtitle_cfg = _norm_subtitle(body.subtitle)
    if modern:
        _check_music_clips(music_cfg, plan.frameworks.values())
        _check_packaging_files(conn, items, music_cfg)
    return music_cfg, subtitle_cfg


def _insert_task(conn, body: TaskIn, *, retry_positions=None, agent=False, expected_pack=None) -> int:
    """调用者已开启写事务。在同一事务记录入队回执，提交成功后才能通知渲染线程。"""
    items, total = _task_items(body)
    plan = _task_plan(conn, items, submitting=True)
    modern = False
    for it, item, token in zip(body.items, items, plan.items):
        if it.group_scope or it.plan_digest or it.selection_version is not None:
            modern = True
            if (it.selection_version != selection.VERSION or not it.selection_seed
                    or it.plan_digest != token["plan_digest"]):
                raise err(selection.STALE, 409)
        item.update(token)
    _check_name_rules(items, plan)
    for entry in plan.entries:
        row = entry.summary
        if agent and row["gaps"]:
            raise err(f"条目 {row['item_index']+1} · {row['ratio']} 缺少可用候选，请重新预检")
        if row["blocked"]:
            raise err(f"条目 {row['item_index']+1} · {row['ratio']} 最多 {row['capacity']} 套，"
                      f"超出 {row['overflow']} 条，请调整条数或确认用完后允许重复")
    if modern and not any(e.picks for e in plan.entries):
        raise err("没有可出片的搭配，请先补候选")
    music_cfg, subtitle_cfg = _task_packaging(conn, body, items, plan, modern)
    if modern:
        proofs = tasks_mod.queued_sources(conn, plan)
        if proofs:
            items[0]["_queued_sources"] = proofs
    if retry_positions is not None:
        items[0]["_retry_positions"] = retry_positions
        total = len(retry_positions)
    if agent:
        proof = tasks_mod.packaging_snapshot(conn, items, music_cfg)
        if expected_pack and expected_pack != proof:
            raise err("配乐或包装素材已变化，请重新预检", 409)
        items[0]["_agent_packaging"] = proof
        items[0]["_agent_output"] = True
    if body.output_dir and body.output_dir.strip():
        try:
            output_dir = str(tasks_mod.validate_output_root(body.output_dir))
        except ValueError as exc:
            raise err(str(exc))
    else:
        output_dir = str(tasks_mod.default_output_root())
    name = body.name.strip() or f"任务 {total} 条"
    cur = conn.execute(
        "INSERT INTO tasks (name, config, total, planned, output_dir, music, subtitle) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            name,
            _json.dumps(items),
            total,
            total,
            output_dir,
            _json.dumps(music_cfg, ensure_ascii=False),
            _json.dumps(subtitle_cfg, ensure_ascii=False),
        ),
    )
    return cur.lastrowid


@app.post("/api/tasks")
def task_create(body: TaskIn):
    with db.connect() as conn:
        # 快照复核与写入任务同一事务，复核未通过不创建输出目录，不入队。
        conn.execute("BEGIN IMMEDIATE")
        tid = _insert_task(conn, body)
    tasks_mod.enqueue(tid)
    return ok({"id": tid})


@app.get("/api/naming/preview")
def naming_preview(tpl: str = "", framework: str = "", ratio: str = "9:16", seq: int = 1, item: int = 1):
    """C1-1 命名即时预览：返回本次第一条的最终文件名（与落盘走同一套清洗规则）。"""
    tpl_value = (tpl or "").strip() or naming.DEFAULT_TPL
    stem = naming.render_stem(tpl_value, framework=framework, ratio=ratio, seq=seq, item=item)
    return ok({
        "tpl": tpl_value,
        "stem": stem,
        "name": stem + ".mp4",
        "unknown": naming.unknown_vars(tpl_value),
        "default_tpl": naming.DEFAULT_TPL,
        "presets": naming.PRESETS,
        "vars": list(naming.TPL_VARS.keys()),
    })


@app.get("/api/tasks/summary")
def tasks_summary():
    with db.connect() as conn:
        running = conn.execute(
            "SELECT COUNT(*) AS c FROM tasks WHERE status IN ('pending','running','cancelling')"
        ).fetchone()["c"]
        results = conn.execute("SELECT COUNT(*) AS c FROM results").fetchone()["c"]
        return ok({"running": running, "results": results})


@app.get("/api/tasks")
def tasks_list(offset: int = 0, limit: int = 50):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT t.*, (SELECT COUNT(*) FROM results r WHERE r.task_id = t.id) AS result_count, "
            "(SELECT r.id FROM results r WHERE r.task_id = t.id AND r.cover != '' "
            " ORDER BY r.id DESC LIMIT 1) AS cover_result_id "
            "FROM tasks t ORDER BY t.id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return ok([dict(r) for r in rows])


@app.get("/api/tasks/{tid}")
def task_get(tid: int):
    with db.connect() as conn:
        t = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        if t is None:
            raise err("任务不存在", 404)
        d = dict(t)
        d["config"] = _json.loads(d["config"] or "[]")
        return ok(d)


@app.post("/api/tasks/{tid}/cancel")
def task_cancel(tid: int):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        t = conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()
        if t is None:
            raise err("任务不存在", 404)
        if t["status"] == "pending":
            # 还没开始渲染：直接取消（worker 取到后会看到 cancelled 直接返回）
            conn.execute(
                "UPDATE tasks SET status='cancelled', finished_at=datetime('now','localtime') WHERE id = ?",
                (tid,),
            )
            conn.commit()
        elif t["status"] == "running":
            # 正在渲染：先置中间态，渲染循环检测后收尾（不被收尾的 done 覆盖）
            conn.execute("UPDATE tasks SET status='cancelling' WHERE id = ?", (tid,))
            conn.commit()
        # 以拿到写锁时的状态为准。确认框停留期间任务可能已经开始或完成。
        status = {"pending": "cancelled", "running": "cancelling"}.get(t["status"], t["status"])
        return ok({"status": status})


@app.get("/api/tasks/{tid}/results")
def task_results(tid: int):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM results WHERE task_id = ? ORDER BY index_num", (tid,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["segments"] = edit_record.result_segments(conn, d["id"], _json.loads(d["segments"] or "[]"))
            out.append(d)
        return ok(out)


@app.post("/api/tasks/{tid}/results/open")
def task_results_open(tid: int):
    with db.connect() as conn:
        t = conn.execute("SELECT output_dir FROM tasks WHERE id = ?", (tid,)).fetchone()
        if t is None:
            raise err("任务不存在", 404)
        root = Path(t["output_dir"]) if t["output_dir"] else tasks_mod.default_output_root()
    p = root / f"task_{tid}"
    p.mkdir(parents=True, exist_ok=True)
    s = str(p)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", s])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", s])
    else:
        subprocess.Popen(["xdg-open", s])
    return ok({"path": s})


@app.get("/api/results/{rid}/file")
def result_file(rid: int):
    with db.connect() as conn:
        row = conn.execute("SELECT abs_path FROM results WHERE id = ?", (rid,)).fetchone()
        if row is None or not Path(row["abs_path"]).is_file():
            raise err("文件不存在", 404)
        return FileResponse(row["abs_path"])


# ---------- B 成片管理闭环（批量重命名 / 删除 / 导出清单 / 回传素材库） ----------

class ResultsBatchIn(BaseModel):
    ids: list[int] = []
    prefix: str = ""
    find: str = ""
    replace: str = ""
    remove_file: bool = False


def _check_ids(ids: list[int]) -> None:
    if not ids:
        raise err("请先选择成片")
    if len(ids) > results_ops.MAX_BATCH:
        raise err(f"单次最多操作 {results_ops.MAX_BATCH} 条")


@app.post("/api/results/rename-preview")
def results_rename_preview(body: ResultsBatchIn):
    _check_ids(body.ids)
    try:
        with db.connect() as conn:
            return ok(results_ops.rename_preview(
                conn, body.ids, body.prefix, body.find, body.replace))
    except ValueError as e:
        raise err(str(e))


@app.post("/api/results/batch-rename")
def results_batch_rename(body: ResultsBatchIn):
    _check_ids(body.ids)
    try:
        with db.connect() as conn:
            return ok(results_ops.batch_rename(
                conn, body.ids, body.prefix, body.find, body.replace))
    except ValueError as e:
        raise err(str(e))


@app.post("/api/results/batch-delete")
def results_batch_delete(body: ResultsBatchIn):
    _check_ids(body.ids)
    try:
        with db.connect() as conn:
            return ok(results_ops.batch_delete(conn, body.ids, body.remove_file))
    except ValueError as e:
        raise err(str(e))


@app.post("/api/results/batch-to-library")
def results_batch_to_library(body: ResultsBatchIn):
    _check_ids(body.ids)
    try:
        with db.connect() as conn:
            return ok(results_ops.to_library(conn, body.ids))
    except ValueError as e:
        raise err(str(e))


@app.get("/api/results/{rid}/cover")
def result_cover(rid: int):
    """C1-4 封面帧：成片卡优先用它，缺失时前端回退首段缩略图。"""
    with db.connect() as conn:
        row = conn.execute("SELECT cover FROM results WHERE id = ?", (rid,)).fetchone()
    if row is None or not row["cover"]:
        raise err("无封面", 404)
    p = db.LIBRARY_ROOT / row["cover"]
    if not p.is_file():
        raise err("封面文件不存在", 404)
    return FileResponse(p)


@app.post("/api/tasks/{tid}/results/export")
def task_results_export(tid: int, body: ResultsBatchIn | None = None):
    """导出成片清单 CSV（默认整个任务；传 ids 则只导选中的）。"""
    ids = (body.ids if body else [])
    if len(ids) > results_ops.MAX_BATCH:
        raise err(f"单次最多导出 {results_ops.MAX_BATCH} 条")
    with db.connect() as conn:
        try:
            return ok(results_ops.export_manifest(conn, tid, ids))
        except ValueError as e:
            raise err(str(e))
