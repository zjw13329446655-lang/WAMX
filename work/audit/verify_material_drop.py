"""0.9.13 投递 D01–D06。临时 v8 库、合成媒体、真实 FastAPI/SQLite/FFmpeg。"""
import errno
import gc
import io
import os
import sqlite3
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import UploadFile
from fastapi.testclient import TestClient

import verify_p0_import as p0


def exercise(root):
    os.environ.update(WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="", WAMX_DATA_ROOT=str(root / "home"),
                      QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(root / "library"),
                      QCMIX_OUTPUT_DIR=str(root / "out"))
    sys.path.insert(0, str(p0.BACKEND))
    from qcmix import api, db, library, media_paths, utils

    db.init_db()
    library.migrate()
    db.set_schema_version()
    assert db.LIBRARY_ROOT == root / "library"
    first, second = (root / d / "冬 日.mp4" for d in ("源 A", "源 B"))
    for path in first, second:
        path.parent.mkdir()
    p0.make_video(first, 1.2)
    p0.make_video(second, 1.6, "smptebars")
    a, b = first.read_bytes(), second.read_bytes()

    def query(sql, args=()):
        with closing(db.connect()) as conn, conn:
            return [tuple(r) for r in conn.execute(sql, args)]

    def post(*values, expect=200, **params):
        files = [("files", item if isinstance(item, tuple) else (first.name, item, "video/mp4"))
                 for item in values]
        with TestClient(api.app) as client:
            response = client.post("/api/upload", params=params, files=files)
        assert response.status_code == expect, response.text
        return response.json().get("data")

    def receipt(batch):
        with TestClient(api.app) as client:
            return client.get("/api/upload/status", params={"batch_id": batch}).json()["data"]

    def snapshot():
        return (query("SELECT * FROM media"), query("SELECT * FROM media_identity"),
                query("SELECT * FROM media_tags"), query("SELECT * FROM media_pending_paths"),
                {f: p0.sha(f) for d in (db.UPLOAD_DIR, db.THUMB_DIR) for f in d.iterdir()})

    query("INSERT INTO folders(name) VALUES('日常')")
    query("INSERT INTO tags(name,scope) VALUES('冬日','media'),('夏日','media'),('音乐','music')")
    old = api.upload([UploadFile(io.BytesIO(a), filename=first.name)], kind="video")["data"]["ids"][0]
    clip = post(b, folder=1, kind="clip")["ids"][0]
    assert query("SELECT id,kind,folder_id FROM media ORDER BY id") == [
        (old, "video", None), (clip, "clip", 1)]
    print("PASS D01 旧接口、成片、片段、文件夹，重新连接读取", old, clip)
    token = uuid.uuid4().hex
    reply = post(a, b"broken", b, tag_id=1, batch_id=token)
    assert reply["status"] == "partial" and reply["failed"] == 1 and reply["succeeded"] == 2
    assert [(x["index"], x["status"]) for x in reply["items"]] == [(0, "done"), (1, "failed"), (2, "done")]
    assert reply["errors"][0]["name"] == first.name and reply["errors"][0]["reason"]
    assert query("SELECT media_id,tag_id FROM media_tags ORDER BY media_id") == [(i, 1) for i in reply["ids"]]
    before = snapshot()
    assert post(b"broken", tag_id=1)["status"] == "failed"
    assert receipt(token) == reply and receipt("lost")["status"] == "unknown"
    post(a, tag_id=1, batch_id=token, expect=409)
    assert snapshot() == before
    print("PASS D02/D05 同名混投、失败项单独重试、查回执、重复批次拒绝", reply)
    with patch.object(library, "probe_only") as probe:
        for params in (dict(kind="other"), dict(folder=1, tag_id=1), dict(tag_id=3),
                       dict(tag_id=0), dict(folder=-1), dict(folder=2**65), dict(tag_id=88)):
            post(a, expect=400, **params)
        probe.assert_not_called()
    assert before == snapshot()

    original_probe = library.probe_only
    for table, arg in (("folders", "folder"), ("tags", "tag_id")):
        query(f"INSERT INTO {table}(id,name) VALUES(8,'新年')")
        probes = []

        def invalidate(*args, **kwargs):
            meta = original_probe(*args, **kwargs)
            probes.append(1)
            if len(probes) == 2:
                (api.delete_folder if table == "folders" else api.delete_tag)(8)
                query(f"INSERT INTO {table}(name) VALUES('新年')")
            return meta

        with patch.object(library, "probe_only", side_effect=invalidate):
            lost = post(a, b, **{arg: 8})
        assert lost["status"] == "partial" and len(lost["ids"]) == 1, lost
        assert lost["errors"][0]["index"] == 1 and "失效" in lost["errors"][0]["reason"]
        assert query("SELECT COUNT(*) FROM media")[0][0] == len(before[0]) + 1
        assert not query("SELECT * FROM media WHERE folder_id=9")
        assert not query("SELECT * FROM media_tags WHERE tag_id=9")
        before = snapshot()
    print("PASS D03 拒绝双目标、无效目标及音乐标签，探测中删除同名重建不转投")

    old_path, old_thumb = query("SELECT abs_path,thumb FROM media WHERE id=?", (old,))[0]
    old_path, old_thumb = Path(old_path), db.LIBRARY_ROOT / old_thumb
    saved_hash = p0.sha(old_thumb)
    query("UPDATE media SET name='人工',rating=5,note='备注',kind='clip',kind_manual=1 WHERE id=?", (old,))
    query("INSERT INTO media_tags VALUES(?,2)", (old,))
    query("INSERT INTO frameworks(name) VALUES('框架')")
    query("INSERT INTO slots(framework_id,name,position) VALUES(1,'槽',0)")
    query("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES(1,?,'a',0)", (old,))
    query("INSERT INTO media_pending_paths(media_id,target) VALUES(?,?)",
          (clip, str(db.UPLOAD_DIR / "待 关联.mp4")))
    away = old_path.rename(root / "原件.mp4")
    query("UPDATE media SET status='missing' WHERE id=?", (old,))
    protected = query("SELECT * FROM media WHERE id=?", (old,))
    pending = post(("待 关联.MP4", a, "video/mp4"))["ids"][0]
    assert Path(query("SELECT abs_path FROM media WHERE id=?", (pending,))[0][0]).name == "待 关联_2.MP4"
    with closing(db.connect()) as conn:
        conn.execute("INSERT INTO media(name,abs_path,status) VALUES('失效',?,'missing')",
                     (str(db.UPLOAD_DIR / "冬日É.mp4"),))
        conn.execute("INSERT INTO media_pending_paths(media_id,target) VALUES(?,?)",
                     (pending, str(db.UPLOAD_DIR / "Cafe\u0301.mp4")))
        for name in ("冬日é", "Café"):
            assert library.unique_media_path(db.UPLOAD_DIR, name + ".MP4", conn).name == name + "_2.MP4"
        conn.rollback()

    gate = threading.Barrier(3)
    token = uuid.uuid4().hex

    def pause(*args, **kwargs):
        meta = original_probe(*args, **kwargs)
        gate.wait(timeout=20)
        gate.wait(timeout=20)
        return meta

    with patch.object(library, "probe_only", side_effect=pause), ThreadPoolExecutor(2) as pool:
        x = pool.submit(post, (first.name.upper(), a, "video/mp4"), batch_id=token)
        y = pool.submit(post, b)
        gate.wait(timeout=20)
        assert receipt(token)["status"] == "processing"
        post(a, batch_id=token, expect=409)
        with closing(db.connect()) as conn:
            assert not library.scan_dir(conn, db.UPLOAD_DIR)["added"]
        gate.wait(timeout=20)
        uploaded = x.result()["ids"] + y.result()["ids"]
    assert len(set(uploaded)) == 2 and not old_path.exists()
    assert query("SELECT * FROM media WHERE id=?", (old,)) == protected
    assert query("SELECT tag_id FROM media_tags WHERE media_id=?", (old,)) == [(2,)]
    assert query("SELECT media_id FROM candidates") == [(old,)]
    assert away.read_bytes() == a and p0.sha(old_thumb) == saved_hash
    with closing(db.connect()) as conn:
        assert not library.scan_dir(conn, db.UPLOAD_DIR)["added"]
    paths = [Path(r[0]) for r in query("SELECT abs_path FROM media")]
    assert len(set(str(p).casefold() for p in paths)) == len(paths)
    assert first.read_bytes() == a and second.read_bytes() == b
    print("PASS D04 同名并发、重扫、Unicode 大小写及组合字符、缺失与待关联路径保留，旧卡、手工分类、引用、缩略图、原件不变")

    before = snapshot()
    for error in (OSError(errno.ENOSPC, "full"), PermissionError("denied"), ValueError("探测失败")):
        with patch.object(library, "probe_only", side_effect=error):
            assert post(a)["status"] == "failed"
        assert snapshot() == before
    query("""CREATE TRIGGER fail_tag BEFORE INSERT ON media_tags
             BEGIN SELECT RAISE(ABORT, '拒绝关联'); END""")
    assert post(a, tag_id=1)["status"] == "failed" and snapshot() == before
    query("DROP TRIGGER fail_tag")
    with patch.object(media_paths, "existing_or_renamed", return_value={"id": old}):
        assert post(a, tag_id=1)["status"] == "failed" and snapshot() == before

    class BadCommit(sqlite3.Connection):
        after = False

        def commit(self):
            if self.after:
                super().commit()
            raise sqlite3.OperationalError("commit failure")

    def flaky():
        conn = sqlite3.connect(db.DB_PATH, factory=BadCommit)
        conn.row_factory = sqlite3.Row
        return conn

    with patch.object(db, "connect", side_effect=flaky):
        reply = post(a, tag_id=1)
    assert reply["status"] == "failed" and not reply["ids"] and snapshot() == before
    BadCommit.after = True
    with patch.object(db, "connect", side_effect=flaky):
        reply = post(a, tag_id=1)
    assert reply["status"] == "unknown" and not reply["ids"] and not reply["failed"]
    row = query("SELECT id,abs_path,thumb FROM media ORDER BY id DESC LIMIT 1")[0]
    assert Path(row[1]).read_bytes() == a and (db.LIBRARY_ROOT / row[2]).is_file()
    assert query("SELECT tag_id FROM media_tags WHERE media_id=?", (row[0],)) == [(1,)]
    assert not query("SELECT 1 FROM media_tags WHERE media_id NOT IN (SELECT id FROM media) "
                     "OR tag_id NOT IN (SELECT id FROM tags)")
    assert not p0.residue(db.LIBRARY_ROOT)
    print("PASS D05 空间、权限、探测、关联、已有 ID、提交失败与提交后异常，无假成功及孤立关联")

    def using_root(path):
        return patch.multiple(db, LIBRARY_ROOT=path, DB_PATH=path / "library.db",
                              UPLOAD_DIR=path / "media", THUMB_DIR=path / ".thumbs")

    def check_committed_copy(name):
        row, = query("SELECT id, abs_path, thumb FROM media WHERE name=?", (name,))
        assert Path(row[1]) == db.UPLOAD_DIR.resolve() / (name + ".mp4")
        assert Path(row[1]).read_bytes() == a and (db.LIBRARY_ROOT / row[2]).is_file()
        assert query("SELECT tag_id FROM media_tags WHERE media_id=?", (row[0],)) == [(1,)]

    with chdir(root), using_root(Path("library")):
        assert post(("相对正常.mp4", a, "video/mp4"), tag_id=1)["status"] == "done"
        with patch.object(db, "connect", side_effect=flaky):
            reply = post(("相对路径.mp4", a, "video/mp4"), tag_id=1)
    assert reply["status"] == "unknown"
    check_committed_copy("相对正常")
    check_committed_copy("相对路径")
    print("PASS D05 相对库根在提交后抛错仍保留绝对路径视频、相对封面及标签")

    # 回滚期间目标已被其他文件替换，必须保留对方的文件。
    def replace_then_fail(conn):
        latest = Path(conn.execute("SELECT abs_path FROM media ORDER BY id DESC LIMIT 1").fetchone()[0])
        latest.rename(root / "本次副本.mp4")
        latest.write_bytes(b)
        raise sqlite3.OperationalError("before commit")

    with patch.object(BadCommit, "commit", replace_then_fail), patch.object(db, "connect", side_effect=flaky):
        reply = post(("他人替换.mp4", a, "video/mp4"))
    assert reply["status"] == "unknown" and (db.UPLOAD_DIR / "他人替换.mp4").read_bytes() == b
    assert not query("SELECT id FROM media WHERE name='他人替换'")
    print("PASS D05 回滚时落盘文件已被替换，不删新文件")

    alias = root / "库链接"
    try:
        alias.symlink_to(db.LIBRARY_ROOT, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt" or exc.winerror != 1314:
            raise
        print("SKIP D05 Windows 当前账户无创建目录符号链接权限")
    else:
        with using_root(alias):
            assert post(("链接正常.mp4", a, "video/mp4"), tag_id=1)["status"] == "done"
            with patch.object(db, "connect", side_effect=flaky):
                reply = post(("链接路径.mp4", a, "video/mp4"), tag_id=1)
        assert reply["status"] == "unknown"
        check_committed_copy("链接正常")
        check_committed_copy("链接路径")

        other = root / "另一库"
        other.mkdir()

        def switch_then_fail(conn):
            sqlite3.Connection.commit(conn)
            alias.rename(root / "旧链接")
            alias.symlink_to(other, target_is_directory=True)
            raise sqlite3.OperationalError("after commit")

        with using_root(alias), patch.object(BadCommit, "commit", switch_then_fail), \
                patch.object(db, "connect", side_effect=flaky):
            reply = post(("切换前.mp4", a, "video/mp4"), ("切换后.mp4", b, "video/mp4"), tag_id=1)
        assert [x["status"] for x in reply["items"]] == ["unknown", "failed"], reply
        check_committed_copy("切换前")
        assert not list(other.iterdir())
        print("PASS D05 符号链接库根保留已提交视频，回滚时改指向不在另一库建表、清理或续传")

    image, audio = root / "图.png", root / "音频.m4a"
    utils.run([utils.ffmpeg(), "-v", "error", "-i", str(first), "-frames:v", "1", str(image)])
    utils.run([utils.ffmpeg(), "-v", "error", "-i", str(first), "-i", str(image),
               "-map", "0:a:0", "-map", "1:v:0", "-c", "copy", "-disposition:v", "attached_pic", str(audio)])
    assert any(s.get("disposition", {}).get("attached_pic") for s in utils.probe(audio)["streams"])
    mixed = post(("目录/视频.mp4", a, "video/mp4"), ("链接.url", b"https://example.invalid", "text/plain"),
                 ("文本.txt", b"text", "text/plain"), ("伪视频.mp4", image.read_bytes(), "video/mp4"),
                 ("音乐.mp4", audio.read_bytes(), "video/mp4"), ("真实.mp4", a, "application/octet-stream"),
                 ("视频.mpeg", b, "video/mpeg"))
    assert [x["index"] for x in mixed["errors"]] == list(range(5)), mixed
    assert mixed["succeeded"] == 2
    assert query("PRAGMA integrity_check") == [("ok",)]
    print("PASS D06 拒绝目录路径、链接文字、伪视频、仅封面音频，正常视频入库，SQLite 完整性通过")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="wamx-material-drop-") as directory:
        try:
            exercise(Path(directory).resolve())
        finally:
            gc.collect()  # Windows: 先释放 SQLite 循环引用，再移除临时库。
