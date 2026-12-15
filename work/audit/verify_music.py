"""音乐库（S4 后端）验收脚本。

覆盖：上传（真实音频 mp3 / m4a）→ 列表 / 搜索 / 排序 / 时长 / 大小字段 →
打标签 / 改标签 / 按标签筛选 → 改名 → 试听文件可访问 → 删除（含文件）→
错误分支（非法扩展名 / 空文件 / 超大 / 损坏音频 / 时长过短，中文报错）→
真实库副本迁移 v2→v3（user_version / music 表）并验证连跑两次幂等
（真实库已是 v3 时先降级副本再跑迁移，保证 v2→v3 路径仍被覆盖）；
最后确认真实 library/library.db 未被测试改动（只读检查）。

做法：临时库 + 临时端口起独立 uvicorn 实例（复用 work/audit/launch_c1_ui_server.py），
全程不碰真实 library/。素材生成在 work/cache/music/ 下。

用法：
    .venv/bin/python work/audit/verify_music.py
退出码 0 = 全绿。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / "cache" / "music"
sys.path.insert(0, str(ROOT / "backend"))
from qcmix import db as _db  # noqa: E402

SCHEMA_VERSION = _db.SCHEMA_VERSION
RESULTS: list[tuple[bool, str, str]] = []


# ---------------- 断言 / 输出 ----------------

def check(label: str, actual, expected, detail: str = "") -> None:
    ok = actual == expected
    RESULTS.append((ok, label, f"{actual!r} != {expected!r}" if not ok else ""))
    line = f"  {'PASS' if ok else 'FAIL'}  CHECK {label} == {expected}"
    if not ok:
        line += f"  | 实际 {actual!r}"
    if detail:
        line += f"  [{detail}]"
    print(line, flush=True)


def _data(r: httpx.Response):
    body = r.json()
    if not body.get("ok"):
        raise AssertionError(f"接口失败：{r.status_code} {body}")
    return body["data"]


def _detail(r: httpx.Response) -> str:
    try:
        d = r.json().get("detail", "")
    except Exception:
        return r.text[:200]
    return d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)[:200]


# ---------------- 素材 ----------------

def run_ff(*args: str) -> None:
    from qcmix import utils  # noqa: PLC0415

    utils.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args])


def gen_audio() -> dict[str, Path]:
    """真实音频：从 samples/sA.mp4 / sB.mp4 抽两条不同时长的音频；再备错误分支文件。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = {
        "a": CACHE / "歌曲甲.mp3",
        "b": CACHE / "歌曲乙.m4a",
        "short": CACHE / "超短音频.wav",
        "bad": CACHE / "损坏音频.mp3",
        "empty": CACHE / "空文件.mp3",
        "huge": CACHE / "超大音乐.mp3",
        "txt": CACHE / "坏文件.txt",
    }
    s_a = ROOT / "samples" / "sA.mp4"
    s_b = ROOT / "samples" / "sB.mp4"
    if not f["a"].is_file():
        run_ff("-i", str(s_a), "-vn", "-c:a", "libmp3lame", "-q:a", "4", str(f["a"]))
    if not f["b"].is_file():
        run_ff("-i", str(s_b), "-vn", "-t", "2", "-c:a", "aac", "-b:a", "128k", str(f["b"]))
    if not f["short"].is_file():
        run_ff("-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
               "-c:a", "pcm_s16le", str(f["short"]))
    if not f["bad"].is_file():
        f["bad"].write_bytes(bytes(range(256)) * 40)          # 有 .mp3 后缀但不是音频
    if not f["empty"].is_file():
        f["empty"].write_bytes(b"")
    if not f["huge"].is_file():
        with open(f["huge"], "wb") as fh:                    # 稀疏文件，> 50MB 上限 1 字节
            fh.truncate(50 * 1024 * 1024 + 1)
    if not f["txt"].is_file():
        f["txt"].write_bytes(b"not an audio file")
    return f


# ---------------- 临时实例 ----------------

def free_port() -> int:
    for port in range(8799, 8821):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_server(lib: Path, out: Path) -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = {
        **os.environ,
        "QCMIX_LIBRARY_DIR": str(lib),
        "QCMIX_OUTPUT_DIR": str(out),
        "QCMIX_PORT": str(port),
        "PYTHONUNBUFFERED": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "work" / "audit" / "launch_c1_ui_server.py")],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    base = f"http://127.0.0.1:{port}"
    probe = httpx.Client(trust_env=False, timeout=1.5)
    deadline = time.time() + 25
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                if probe.get(base + "/api/health").status_code == 200:
                    return proc, base
            except Exception:
                pass
            time.sleep(0.15)
    finally:
        probe.close()
    out_text = ""
    try:
        proc.terminate()
        out_text = proc.communicate(timeout=5)[0] or ""
    except Exception:
        proc.kill()
    raise RuntimeError("临时实例未启动：\n" + out_text[-1500:])


def stop_server(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()


# ---------------- 接口验收 ----------------

def upload(client: httpx.Client, items: list[tuple[str, bytes]]) -> httpx.Response:
    files = [("files", (name, data, "application/octet-stream")) for name, data in items]
    return client.post("/api/music", files=files)


def test_api(audio: dict[str, Path]) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="wamx-music-api-"))
    lib = tmp / "library"
    out = tmp / "output"
    out.mkdir(parents=True)
    proc = None
    try:
        proc, base = start_server(lib, out)
        client = httpx.Client(base_url=base, trust_env=False, timeout=180.0)
        try:
            run_api_checks(client, lib, audio)
        finally:
            client.close()
    except RuntimeError as e:
        check("temp_server_started", False, True, str(e))
    finally:
        stop_server(proc)
        shutil.rmtree(tmp, ignore_errors=True)


def run_api_checks(client: httpx.Client, lib: Path, audio: dict[str, Path]) -> None:
    # ---- 实例隔离 + 上传 ----
    print("[上传] 临时实例 / 真实音频")
    r = client.get("/api/health")
    check("api_health_status", r.status_code, 200)
    info = _data(client.get("/api/library/info"))
    check("temp_library_isolated", Path(info["db"]).resolve().is_relative_to(lib.resolve()), True,
          info["db"])
    con = sqlite3.connect(lib / "library.db", timeout=10)
    try:
        fresh_ver = int(con.execute("PRAGMA user_version").fetchone()[0])
        fresh_tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
    finally:
        con.close()
    check("fresh_library_user_version", fresh_ver, SCHEMA_VERSION)
    check("fresh_library_music_tables",
          ("music" in fresh_tables, "music_tags" in fresh_tables), (True, True))

    data_a = audio["a"].read_bytes()
    data_b = audio["b"].read_bytes()
    r = upload(client, [("歌曲甲.mp3", data_a), ("歌曲乙.m4a", data_b)])
    check("upload_status", r.status_code, 200)
    d = _data(r)
    check("upload_ids_count", len(d["ids"]), 2)
    check("upload_errors_empty", d["errors"], [])
    mid_a, mid_b = d["ids"]

    # ---- 列表 / 字段 ----
    print("[列表] 字段 / 时长 / 大小 / 排序 / 搜索")
    d = _data(client.get("/api/music"))
    items = d["items"]
    check("list_total", d["total"], 2)
    item_a = next(i for i in items if i["id"] == mid_a)
    check("item_fields", set(item_a.keys()),
          {"id", "name", "path", "duration", "size_bytes", "sample_rate", "channels",
           "created_at", "exists", "tags", "favorite"})
    check("item_name", item_a["name"], "歌曲甲")
    check("item_created_at", bool(item_a["created_at"]), True, str(item_a["created_at"]))
    check("item_tags_initial_empty", item_a["tags"], [])
    check("item_path_in_music_dir", item_a["path"].startswith("music/"), True, item_a["path"])
    check("item_file_on_disk", (lib / item_a["path"]).is_file(), True)
    check("item_exists", item_a["exists"], True)
    check("music_favorite_initial", item_a["favorite"], False)
    _data(client.patch(f"/api/music/{mid_a}", json={"favorite": True}))
    check("music_favorite_persisted", _data(client.get(f"/api/music/{mid_a}"))["favorite"], True)
    preview = _data(client.get(f"/api/music/{mid_a}/preview"))
    check("music_preview_wave", len(preview["wave"]), 48)
    check("music_preview_range", all(0 <= v <= 100 for v in preview["wave"]), True)
    check("music_preview_no_metadata", (preview["cover"], preview["bpm"]), (None, None))
    check("item_duration", 0.5 < float(item_a["duration"] or 0) < 10, True,
          f'{item_a["duration"]}s')
    check("item_size_bytes", item_a["size_bytes"], len(data_a))
    check("item_sample_rate", item_a["sample_rate"], 44100)
    check("item_channels", item_a["channels"], 2)
    check("list_total_duration", d["total_duration"],
          round(sum(float(i.get("duration") or 0) for i in items), 1))

    d = _data(client.get("/api/music", params={"sort": "name"}))
    names = [i["name"] for i in d["items"]]
    check("sort_name", names, sorted(names, key=str.lower))
    d = _data(client.get("/api/music", params={"sort": "duration"}))
    durs = [i["duration"] for i in d["items"]]
    check("sort_duration_asc", durs, sorted(durs))
    check("sort_recent_default", [i["id"] for i in d["items"]], [mid_b, mid_a])
    d = _data(client.get("/api/music", params={"q": "歌曲甲"}))
    check("search_q", (d["total"], d["items"][0]["id"]), (1, mid_a))
    check("search_q_empty", _data(client.get("/api/music", params={"q": "没有这首"}))["total"], 0)
    check("sort_unknown_fallback", [i["id"] for i in _data(
        client.get("/api/music", params={"sort": "bogus"}))["items"]], [mid_b, mid_a])

    # ---- 标签（v4.65 起音乐标签独立域：scope=music） ----
    print("[标签] 打标签 / 改标签 / 按标签筛选")
    t1 = _data(client.post("/api/tags", json={"name": "轻快", "color": "#16a34a", "scope": "music"}))["id"]
    t2 = _data(client.post("/api/tags", json={"name": "舒缓", "color": "#3b82f6", "scope": "music"}))["id"]
    bulk = {"music_ids": [mid_a, mid_b], "tag_ids": [t1, t2]}
    check("batch_tags_add", _data(client.post("/api/music/batch/tags", json=bulk))["changed"], 4)
    check("batch_tags_add_idempotent", _data(client.post("/api/music/batch/tags", json=bulk))["changed"], 0)
    bad = {**bulk, "tag_ids": [t1, 99999], "remove": True}
    check("batch_tags_reject", client.post("/api/music/batch/tags", json=bad).status_code, 400)
    remove = {**bulk, "tag_ids": [t1], "remove": True}
    check("batch_tags_remove", _data(client.post("/api/music/batch/tags", json=remove))["changed"], 2)
    check("batch_tags_preserve", [t["id"] for t in _data(client.get(f"/api/music/{mid_a}"))["tags"]], [t2])
    _data(client.post("/api/music/batch/tags", json={**bulk, "remove": True}))
    d = _data(client.patch(f"/api/music/{mid_a}", json={"tag_ids": [t1]}))
    check("patch_tag_one", [t["id"] for t in d["tags"]], [t1])
    check("patch_tag_name_color", (d["tags"][0]["name"], d["tags"][0]["color"]),
          ("轻快", "#16a34a"))
    check("patch_tag_keeps_name", d["name"], "歌曲甲")
    d = _data(client.get("/api/music", params={"tag_id": t1}))
    check("filter_by_tag", (d["total"], d["items"][0]["id"]), (1, mid_a))
    d = _data(client.patch(f"/api/music/{mid_a}", json={"tag_ids": [t2]}))
    check("patch_tag_replace", [t["id"] for t in d["tags"]], [t2])
    check("filter_old_tag_empty", _data(client.get("/api/music", params={"tag_id": t1}))["total"], 0)
    d = _data(client.patch(f"/api/music/{mid_a}", json={"tag_ids": [t1, t2, t1]}))
    check("patch_tag_dedupe", sorted(t["id"] for t in d["tags"]), sorted([t1, t2]))
    check("patch_tag_clear", _data(client.patch(f"/api/music/{mid_b}", json={"tag_ids": []}))["tags"], [])
    _data(client.patch(f"/api/music/{mid_a}", json={"tag_ids": [t1, t2]}))

    # ---- 改名 ----
    print("[改名] 只改展示名，不动文件")
    old_path = item_a["path"]
    d = _data(client.patch(f"/api/music/{mid_a}", json={"name": "  开场轻音乐  "}))
    check("rename_stripped", d["name"], "开场轻音乐")
    check("rename_keeps_file_path", d["path"], old_path)
    d = _data(client.get(f"/api/music/{mid_a}"))
    check("rename_persisted", d["name"], "开场轻音乐")
    check("detail_tags", sorted(t["id"] for t in d["tags"]), sorted([t1, t2]))

    # ---- PATCH 校验 ----
    print("[校验] PATCH 名称 / 标签 / 404")
    r = client.patch("/api/music/99999", json={"name": "x"})
    check("patch_missing_404", (r.status_code, _detail(r)), (404, "音乐不存在"))
    r = client.patch(f"/api/music/{mid_a}", json={"name": ""})
    check("patch_empty_name_400", r.status_code, 400)
    check("patch_empty_name_msg", "120" in _detail(r), True, _detail(r))
    check("patch_long_name_400",
          client.patch(f"/api/music/{mid_a}", json={"name": "x" * 121}).status_code, 400)
    check("patch_120_name_ok",
          client.patch(f"/api/music/{mid_a}", json={"name": "x" * 120}).status_code, 200)
    _data(client.patch(f"/api/music/{mid_a}", json={"name": "开场轻音乐"}))
    r = client.patch(f"/api/music/{mid_a}", json={"name": "不该生效", "tag_ids": [99999]})
    check("patch_bad_tag_400", (r.status_code, _detail(r)), (400, "标签不存在（音乐库与素材库标签已分开）"))
    check("patch_bad_tag_no_partial", _data(client.get(f"/api/music/{mid_a}"))["name"], "开场轻音乐")
    check("patch_tag_ids_type_422",
          client.patch(f"/api/music/{mid_a}", json={"tag_ids": ["abc"]}).status_code, 422)

    # ---- 试听文件 ----
    print("[试听] GET /api/music/{id}/file")
    r = client.get(f"/api/music/{mid_a}/file")
    check("file_status", r.status_code, 200)
    check("file_content_type", (r.headers.get("content-type") or "").startswith("audio/"), True,
          r.headers.get("content-type"))
    check("file_size", len(r.content), len(data_a))
    check("file_bytes_identical", r.content == data_a, True)
    check("file_missing_404", (client.get("/api/music/99999/file").status_code,
                               _detail(client.get("/api/music/99999/file"))), (404, "音乐不存在"))

    # ---- 上传错误分支（中文报错，部分失败不整体失败） ----
    print("[错误分支] 扩展名 / 空文件 / 超大 / 损坏 / 过短")
    cases = [
        ("txt_ext", ["坏文件.txt"], b"not an audio file", "只支持"),
        ("empty_file", ["空文件.mp3"], b"", "文件是空的"),
        ("too_large", ["超大音乐.mp3"], audio["huge"].read_bytes(), "50MB"),
        ("corrupt_audio", ["损坏音频.mp3"], audio["bad"].read_bytes(), "无法识别的音频文件"),
        ("too_short", ["超短音频.wav"], audio["short"].read_bytes(), "0.5 秒"),
    ]
    for label, names, payload, want in cases:
        r = upload(client, [(names[0], payload)])
        d = _data(r)
        check(f"upload_{label}_status", r.status_code, 200)
        check(f"upload_{label}_ids_empty", d["ids"], [])
        reason = d["errors"][0]["reason"] if d["errors"] else ""
        check(f"upload_{label}_zh_message", want in reason, True, reason)

    # ---- 部分成功 + 重名 -2 ----
    print("[部分成功] 一条通过一条失败 + 重名自动 -2")
    r = upload(client, [("歌曲甲.mp3", data_a), ("坏文件.txt", b"x")])
    d = _data(r)
    check("partial_ids_count", len(d["ids"]), 1)
    check("partial_errors_count", len(d["errors"]), 1)
    dup_id = d["ids"][0]
    dup = _data(client.get(f"/api/music/{dup_id}"))
    check("dup_name_suffix", dup["name"].endswith("-2"), True, dup["name"])
    check("dup_path_suffix", dup["path"].endswith("-2.mp3"), True, dup["path"])
    check("dup_file_on_disk", (lib / dup["path"]).is_file(), True)
    (lib / dup["path"]).unlink()
    listed = next(i for i in _data(client.get("/api/music"))["items"] if i["id"] == dup_id)
    check("exists_false_when_file_missing", listed["exists"], False)
    check("delete_with_missing_file_ok", client.delete(f"/api/music/{dup_id}").status_code, 200)

    # ---- 删除 ----
    print("[删除] 记录 / 标签关联 / 文件")
    item_b = _data(client.get(f"/api/music/{mid_b}"))
    check("delete_status", client.delete(f"/api/music/{mid_b}").status_code, 200)
    check("delete_list_total", _data(client.get("/api/music"))["total"], 1)
    check("delete_file_removed", (lib / item_b["path"]).is_file(), False)
    check("delete_detail_404", client.get(f"/api/music/{mid_b}").status_code, 404)
    check("delete_twice_404", client.delete(f"/api/music/{mid_b}").status_code, 404)
    check("delete_last_status", client.delete(f"/api/music/{mid_a}").status_code, 200)
    d = _data(client.get("/api/music"))
    check("empty_list_payload", (d["items"], d["total"], d["total_duration"]), ([], 0, 0))
    check("empty_music_dir", list((lib / "music").glob("*")), [])
    con = sqlite3.connect(lib / "library.db", timeout=10)
    try:
        orphan = con.execute(
            "SELECT COUNT(*) FROM music_tags WHERE music_id NOT IN (SELECT id FROM music)"
        ).fetchone()[0]
        left = con.execute("SELECT COUNT(*) FROM music").fetchone()[0]
    finally:
        con.close()
    check("delete_no_orphan_music_tags", orphan, 0)
    with sqlite3.connect(lib / "library.db") as conn:
        check("delete_no_orphan_favorites", conn.execute("SELECT COUNT(*) FROM music_favorites").fetchone()[0], 0)
    check("delete_db_rows", left, 0)


# ---------------- 迁移（真实库副本，只读复制） ----------------

MIGRATE_CODE = r"""
import json, sqlite3, sys
from pathlib import Path
sys.path.insert(0, __import__("os").environ["QCMIX_BACKEND"])
from qcmix import db, library

root = Path(__import__("os").environ["QCMIX_LIBRARY_DIR"])
con = sqlite3.connect(root / "library.db")
before = int(con.execute("PRAGMA user_version").fetchone()[0])
media_before = con.execute("SELECT COUNT(*) FROM media").fetchone()[0]
tables0 = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
con.close()
bk = db.backup_if_due(force=True)
db.init_db(); library.migrate(); db.set_schema_version()
with db.connect() as c:
    ver = int(c.execute("PRAGMA user_version").fetchone()[0])
    tables = [r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    media_after = c.execute("SELECT COUNT(*) FROM media").fetchone()[0]
print(json.dumps({
    "before": before, "after": ver, "music_before": "music" in tables0,
    "music": "music" in tables, "music_tags": "music_tags" in tables,
    "media_before": media_before, "media_after": media_after,
    "backup": bool(bk and bk.is_file()), "schema_const": db.SCHEMA_VERSION,
    "music_dir": db.MUSIC_DIR.is_dir(),
}, ensure_ascii=False))
"""


def copy_db_readonly(src: Path, dst: Path) -> None:
    """只读地把真实库拷成临时副本（SQLite backup API，不写真实库）。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        ro = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        try:
            out = sqlite3.connect(dst)
            try:
                with out:
                    ro.backup(out)
            finally:
                out.close()
        finally:
            ro.close()
    except sqlite3.Error:
        shutil.copy2(src, dst)


def run_migrate(lib: Path) -> dict:
    env = {**os.environ, "QCMIX_LIBRARY_DIR": str(lib), "QCMIX_BACKEND": str(ROOT / "backend")}
    p = subprocess.run([sys.executable, "-c", MIGRATE_CODE], capture_output=True, text=True,
                       cwd=str(ROOT), env=env)
    if p.returncode != 0:
        return {"error": ((p.stderr or "") + (p.stdout or ""))[-800:]}
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_migration() -> None:
    print("[迁移] 真实库副本 user_version 2 → 3，连跑两次幂等")
    real_db = ROOT / "library" / "library.db"
    if not real_db.is_file():
        check("real_db_exists_for_migration", False, True, str(real_db))
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-music-migrate-"))
    try:
        lib = tmp / "library"
        copy_db_readonly(real_db, lib / "library.db")
        check("temp_root_outside_real_library",
              str(tmp.resolve()).startswith(str((ROOT / "library").resolve())), False, str(tmp))
        # 真实库已迁移到 v3 后，直接复制过来跑迁移不会覆盖「v2→v3」路径：
        # 先把副本降级（删 v3 新增表 + user_version=2），再跑迁移。
        con = sqlite3.connect(lib / "library.db")
        try:
            con.executescript(
                "DROP TABLE IF EXISTS music; DROP TABLE IF EXISTS music_tags; "
                "PRAGMA user_version = 2;"
            )
            con.commit()
        finally:
            con.close()
        d1 = run_migrate(lib)
        check("migrate_first_run_ok", "error" not in d1, True, d1.get("error", ""))
        if "error" in d1:
            return
        check("migrate_before_version", d1["before"], 2)
        check("migrate_after_version", d1["after"], SCHEMA_VERSION)
        check("schema_version_const", d1["schema_const"], SCHEMA_VERSION)
        check("migrate_music_table", d1["music"], True)
        check("migrate_music_tags_table", d1["music_tags"], True)
        check("migrate_music_dir_created", d1["music_dir"], True)
        check("migrate_media_preserved", d1["media_after"], d1["media_before"])
        check("migrate_backup_created", d1["backup"], True)
        d2 = run_migrate(lib)
        check("migrate_second_run_ok", "error" not in d2, True, d2.get("error", ""))
        if "error" in d2:
            return
        check("migrate_idempotent_version", (d2["before"], d2["after"]), (SCHEMA_VERSION, SCHEMA_VERSION))
        check("migrate_idempotent_tables", (d2["music"], d2["music_tags"]), (True, True))
        check("migrate_idempotent_media", d2["media_after"], d1["media_after"])
        check("migrate_second_tables_preexisting", d2["music_before"], True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------- 真实库只读体检 ----------------

def real_db_snapshot() -> dict:
    p = ROOT / "library" / "library.db"
    if not p.is_file():
        return {"exists": False, "version": None, "tables": [], "mtime": 0}
    st = p.stat()
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    finally:
        con.close()
    return {"exists": True, "version": version, "tables": tables, "mtime": st.st_mtime_ns}


def test_real_db_untouched(before: dict, after: dict) -> None:
    print("[安全] 真实 library/library.db 未被迁移（只读检查）")
    same_mtime = before.get("mtime") == after.get("mtime")
    check("real_db_user_version_unchanged", after.get("version"), before.get("version"),
          f'before={before.get("version")} mtime{"未变" if same_mtime else "有变化"}')
    check("real_db_music_table_present", "music" in after.get("tables", []), True)
    check("real_db_tables_unchanged",
          sorted(after.get("tables", [])), sorted(before.get("tables", [])))


# ---------------- 入口 ----------------

def main() -> int:
    print("WAMX · 音乐库（S4 后端）验收")
    real_before = real_db_snapshot()
    sys.path.insert(0, str(ROOT / "backend"))
    print("[素材] 生成 / 复用 work/cache/music/ 下的测试音频与错误样例")
    audio = gen_audio()
    test_api(audio)
    test_migration()
    test_real_db_untouched(real_before, real_db_snapshot())

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [(label, detail) for ok, label, detail in RESULTS if not ok]
    print(f"\nMUSIC 验收: {passed}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：")
        for label, detail in failed:
            print(f"  - {label}  {detail}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
