"""沿用 work/audit 合成素材与临时库，验证路径恢复、引用和改类。"""
from __future__ import annotations

import gc
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi import UploadFile
from fastapi.testclient import TestClient

from verify_p0_task_status import clip_workspace

ROOT = Path(__file__).resolve().parents[2]
with (patch.object(sys, "path", [str(ROOT / "backend"), *sys.path]),
      patch.dict(os.environ, WAMX_JY_SESSION="")):
    from qcmix import api, db, library, media_paths, tasks


_suite_root = None


def run_database_suite():
    """Windows 的请求线程可能在用例结束后仍持有 SQLite 句柄。由父进程收尾。"""
    global _suite_root
    if sys.platform == "win32":
        if sys.argv[1:2] != ["--database-worker"]:
            with clip_workspace("wamx-db-suite-") as root:
                result = subprocess.run([sys.executable, "-B", sys.argv[0],
                                         "--database-worker", str(root), *sys.argv[1:]])
            # 不重跑用例。保留断言退出码，工作目录删除失败也必须报错。
            raise SystemExit(result.returncode)
        _suite_root = Path(sys.argv[2])
        del sys.argv[1:3]
    unittest.main(verbosity=2)


class LibraryTest(unittest.TestCase):
    def setUp(self):
        # ClipTest 共用此夹具。每例独立建库，仍按后进先出关闭连接和客户端。
        self.root = root = (self.enterContext(clip_workspace("wamx-paths-"))
                            if _suite_root is None else
                            Path(tempfile.mkdtemp(prefix="wamx-paths-", dir=_suite_root)))
        self.addCleanup(gc.collect)
        lib = root / "library"
        self.enterContext(patch.multiple(
            db, DATA_ROOT=root, LIBRARY_ROOT=lib, DB_PATH=lib / "library.db",
            THUMB_DIR=lib / ".thumbs", CLIP_DIR=lib / ".segments", COVER_DIR=lib / ".covers",
            ASSET_DIR=lib / "assets", UPLOAD_DIR=lib / "media", MUSIC_DIR=lib / "music",
            BACKUP_DIR=lib / "backups"))
        self.enterContext(patch.object(tasks, "OUTPUT_ROOT", root / "output"))
        self.enterContext(patch.object(api.jianying, "ROOT", root / "jianying"))
        db.init_db()
        library.migrate()
        db.set_schema_version()
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)
        self.conn = c = db.connect()
        self.addCleanup(c.close)
        self.parent = root / "上级"
        self.old = self.parent / "新建文件夹"
        self.new = self.parent / "1"
        self.path = self.file(self.old / "样本.mp4")
        self.mid = library.import_file(c, self.path, folder_id=3, name="人工名称", kind="clip")
        c.execute("UPDATE media SET rating=5,note='原备注' WHERE id=?", (self.mid,))
        c.execute("INSERT INTO media_tags(media_id,tag_id) VALUES(?,?)",
                  (self.mid, c.execute("INSERT INTO tags(name) VALUES('原标签')").lastrowid))
        self.fid = c.execute("INSERT INTO frameworks(name) VALUES('原框架')").lastrowid
        self.sid, self.cid = self.add_slot(self.mid)
        self.scan_root(self.parent)
        c.commit()

    def file(self, path: Path, sample="sA.mp4"):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "samples" / sample, path)
        return path

    def scan_root(self, path):
        return self.conn.execute("INSERT INTO scan_roots(dir) VALUES(?)", (str(path),)).lastrowid

    def roots(self):
        return {Path(r[0]) for r in self.conn.execute("SELECT dir FROM scan_roots")}

    def add_slot(self, mid):
        sid = self.conn.execute("INSERT INTO slots(framework_id,name,position) VALUES(?,'槽',1)",
                                (self.fid,)).lastrowid
        cid = self.conn.execute("INSERT INTO candidates(slot_id,media_id,letter,position,trim_in,trim_out) "
                                "VALUES(?,?,'a',1,2,5)", (sid, mid)).lastrowid
        return sid, cid

    def original(self, path, kind="clip"):
        row = library.get_media(self.conn, self.mid)
        self.assertEqual((str(path), "人工名称", 3, 5, "原备注", kind, "ok"),
                         tuple(row[k] for k in ("abs_path", "name", "folder_id", "rating", "note", "kind", "status")))
        self.assertIn("原标签", [t["name"] for t in row["tags"]])
        cand = api._fw_detail(self.conn, self.fid)["slots"][0]["candidates"][0]
        self.assertEqual((self.cid, self.mid, 2, 5, True),
                         tuple(cand[k] for k in ("id", "media_id", "trim_in", "trim_out", "available")))
        self.assertEqual(self.client.get(f"/api/media/{self.mid}/file").content, path.read_bytes())

    def check_paths(self):
        response = self.client.post("/api/library/check")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def test_upgrade_old_libraries_and_restart(self):
        from qcmix import serve
        for version in (5, 6, 7, None):
            with self.subTest(version=version):
                root = self.root / ("v" + str(version))
                with patch.multiple(db, LIBRARY_ROOT=root, DB_PATH=root / "library.db",
                                    BACKUP_DIR=root / "backups", CLIP_DIR=root / ".segments"):
                    if version:
                        base = (ROOT / "work/audit/fixtures/legacy_media.sql").read_text(encoding="utf-8")
                        base = base.split(f"-- v{version + 1}")[0]
                        with db.connect() as c:
                            c.executescript(base)
                            c.execute("INSERT INTO media(id,name,abs_path,kind,rating,size_bytes) "
                                      "VALUES(1,'保留名称',?,'clip',5,?)",
                                      (str(self.path), self.path.stat().st_size))
                            c.execute("INSERT INTO tasks(name,config,status) VALUES('老任务','[]','done')")
                            if version in (6, 7):
                                c.execute("INSERT INTO result_edits VALUES(100,'旧记录')")
                            c.execute(f"PRAGMA user_version={version}")
                        c.close()
                        with patch.object(db, "backup_if_due", side_effect=OSError("无可用空间")):
                            with self.assertRaises(OSError):
                                serve.prepare_library()
                        self.assertEqual(db.schema_version(), version)
                    backup = serve.prepare_library()
                    if version:
                        with sqlite3.connect(backup) as before:
                            self.assertEqual(db.schema_version(before), version)
                            tables = {r[0] for r in before.execute("SELECT name FROM sqlite_master")}
                            self.assertEqual("result_edits" in tables, version in (6, 7))
                            self.assertEqual("media_identity" in tables, version == 7)
                            self.assertNotIn("clips", tables)
                            self.assertEqual("kind_manual" in [r[1] for r in before.execute("PRAGMA table_info(media)")], version == 7)
                            self.assertEqual(before.execute("PRAGMA quick_check").fetchone()[0], "ok")
                        before.close()
                        media_paths.fill_fingerprints()
                        self.assertIsNone(serve.prepare_library())
                    else:
                        self.assertIsNone(backup)
                        serve.prepare_library()
                    self.assertIsNone(serve.prepare_library())
                    with db.connect() as c:
                        self.assertEqual(db.schema_version(c), 8)
                        self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                        self.assertEqual(c.execute("SELECT count(*) FROM result_edits").fetchone()[0],
                                         int(version in (6, 7)))
                        if version:
                            row = c.execute("SELECT name,rating,kind,kind_manual FROM media").fetchone()
                            self.assertEqual(tuple(row), ("保留名称", 5, "clip", 0))
                            self.assertEqual(media_paths.stored(c, 1)["sha256"], media_paths.fingerprint(self.path))
                            self.assertEqual(c.execute("SELECT name FROM tasks").fetchone()[0], "老任务")
                    c.close()

    def test_case_only_folder_rename(self):
        a, b = self.parent / "Clips", self.parent / "CLIPS"
        p = self.file(a / "case.mp4")
        mid = library.import_file(self.conn, p)
        self.scan_root(a)
        self.conn.commit()
        a.rename(b)
        self.assertEqual(self.check_paths()["moved"], 1)
        self.assertEqual(library.get_media(self.conn, mid)["abs_path"], str(b / p.name))
        self.assertIn(str(b), [str(x) for x in self.roots()])
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        self.assertEqual(self.check_paths()["changed"], 0)

    def test_missing_upload_path_and_thumb_reserved(self):
        def upload():
            f = UploadFile(io.BytesIO(self.path.read_bytes()), filename="复制.mp4")
            result = api.upload([f], folder=None, kind="clip")["data"]
            self.assertFalse(result["errors"])
            return library.get_media(self.conn, result["ids"][0])
        first = upload()
        original = Path(first["abs_path"])
        away = original.rename(self.root / "库外.mp4")
        self.assertEqual(self.check_paths()["missing"], 1)
        second = upload()
        self.assertNotEqual(first["abs_path"], second["abs_path"])
        self.assertFalse(original.exists())
        thumb = db.LIBRARY_ROOT / first["thumb"]
        before = thumb.read_bytes()
        self.file(original, "sB.mp4")
        with self.assertRaises(ValueError):
            library.import_file(self.conn, original)
        self.assertEqual(before, thumb.read_bytes())
        original.rename(self.root / "异片.mp4")
        away.rename(original)
        self.assertEqual(self.check_paths()["recovered"], 1)
        self.assertEqual(library.get_media(self.conn, first["id"]), first)

    def test_offline_and_linked_ancestor(self):
        self.old.rename(self.new)
        with patch.object(media_paths, "_missing_status", return_value="offline"):
            self.assertEqual(self.check_paths()["offline"], 1)
            stats = api.stats()["data"]
            self.assertEqual((stats["offline"], stats["missing"]), (1, 0))
        try:
            self.old.symlink_to(self.new, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("当前 Windows 账户没有临时符号链接权限")
            raise
        self.assertEqual(self.check_paths()["review"], 1)
        self.assertEqual(self.client.get(f"/api/media/{self.mid}/file").status_code, 404)
        self.old.unlink()
        self.assertEqual(self.check_paths()["moved"], 1)
        self.original(self.new / self.path.name)

    def test_scan_root_and_ancestor_rename(self):
        self.scan_root(self.old)
        self.conn.commit()
        self.old.rename(self.new)
        self.assertEqual(self.check_paths()["moved"], 1)
        self.assertEqual(self.roots(), {self.parent, self.new})
        self.original(self.new / self.path.name)
        parent2 = self.parent.rename(self.root / "上级改名")
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        self.assertEqual(self.roots(), {parent2, parent2 / self.new.name})
        library.migrate()
        self.assertEqual(self.check_paths()["changed"], 0)
        self.original(parent2 / self.new.name / self.path.name)
        self.assertEqual(library.list_media(self.conn)[1], 1)

    def test_copy_and_subdirectory_rename(self):
        copies = []
        for k in ("clip", "video"):
            f = UploadFile(io.BytesIO(self.path.read_bytes()), filename=self.path.name)
            copies.append(api.upload([f], kind=k)["data"]["ids"][0])
        self.old.rename(self.new)
        self.assertEqual(self.check_paths()["moved"], 1)
        self.assertEqual(self.roots(), {self.parent})
        for mid in copies:
            p = Path(library.get_media(self.conn, mid)["abs_path"])
            self.assertTrue(p.is_relative_to(db.UPLOAD_DIR) and p.is_file())
        self.original(self.new / self.path.name)
        self.assertEqual(library.scan_dir(self.conn, self.parent, kind="video", skip_unchanged=False)["added"], 0)
        self.original(self.new / self.path.name)
        self.assertEqual(library.list_media(self.conn)[1], 3)

    def test_direct_import_and_distinct_copies(self):
        self.old.rename(self.new)
        mid = library.import_file(self.conn, self.new / self.path.name, kind="video")
        self.assertEqual(mid, self.mid)
        self.conn.commit()
        self.original(self.new / self.path.name)
        self.file(self.path)
        self.assertEqual(library.rescan(self.conn)["added"], 1)
        self.assertEqual(library.list_media(self.conn)[1], 2)

    def test_restore_and_replacement(self):
        away = self.path.rename(self.root / "临时.mp4")
        self.assertEqual(self.check_paths()["missing"], 1)
        self.assertFalse(api._fw_detail(self.conn, self.fid)["slots"][0]["candidates"][0]["available"])
        shutil.copy2(away, self.path)  # 字节、时间、尺寸相同，文件身份不同
        self.assertEqual(self.check_paths()["review"], 1)
        self.assertEqual(self.client.get(f"/api/media/{self.mid}/file").status_code, 404)
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        self.path.rename(self.root / "替换物.mp4")
        away.rename(self.path)
        self.assertEqual(self.check_paths()["recovered"], 1)
        self.original(self.path)

    def duplicate(self):
        self.old.rename(self.new)
        c = self.conn
        new_id = c.execute("INSERT INTO media(name,abs_path,kind,size_bytes,duration,width,height,fps,has_audio) "
                           "SELECT ?,?,kind,size_bytes,duration,width,height,fps,has_audio FROM media WHERE id=?",
                           (self.path.stem, str(self.new / self.path.name), self.mid)).lastrowid
        c.execute("INSERT INTO media_tags(media_id,tag_id) VALUES(?,?)",
                  (new_id, c.execute("INSERT INTO tags(name) VALUES('新标签')").lastrowid))
        c.execute("UPDATE media SET status='missing' WHERE id=?", (self.mid,))
        c.commit()
        library.migrate()  # 旧版本留下的新卡在升级时仍在线
        return new_id

    def test_confirmed_duplicate_and_archive(self):
        other = self.duplicate()
        _, cid = self.add_slot(other)
        self.conn.commit()
        self.assertEqual(self.check_paths()["merged"], {str(other): self.mid})
        self.original(self.new / self.path.name)
        self.assertEqual(library.list_media(self.conn)[1], 1)
        self.assertEqual(len(library.get_media(self.conn, self.mid)["tags"]), 2)
        self.assertEqual(self.conn.execute("SELECT media_id FROM candidates WHERE id=?", (cid,)).fetchone()[0],
                         self.mid)
        self.assertTrue(self.conn.execute("SELECT payload FROM media_archive WHERE media_id=?", (other,)).fetchone())
        with sqlite3.connect(next(db.BACKUP_DIR.glob("before-merge-*.db"))) as backup:
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM media").fetchone()[0], 2)
        backup.close()

    def test_54_to_53_reopen(self):
        for i in range(52):
            p = self.file(self.parent / f"{i}.mp4")
            self.conn.execute("INSERT INTO media(name,abs_path,size_bytes,thumb) VALUES(?,?,?,'已探测')",
                              (p.stem, str(p), p.stat().st_size))
        self.conn.commit()
        other = self.duplicate()
        self.assertEqual(library.list_media(self.conn)[1], 54)
        self.assertEqual(api.stats()["data"]["missing"], 1)
        self.assertEqual(self.check_paths()["merged"], {str(other): self.mid})
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        db.init_db()
        library.migrate()
        self.assertEqual(self.check_paths()["changed"], 0)
        self.assertEqual(library.list_media(self.conn)[1], 53)
        self.assertFalse(api.stats()["data"]["missing"])
        self.original(self.new / self.path.name)

    def test_duplicate_conflicts(self):
        other = self.duplicate()
        c = self.conn
        c.execute("UPDATE media SET rating=4 WHERE id=?", (other,))
        c.commit()
        self.assertEqual(self.check_paths()["review"], 1)
        c.execute("UPDATE media SET rating=0 WHERE id=?", (other,))
        c.execute("INSERT INTO tasks(name,status,config) VALUES('历史','done',?)",
                  (json.dumps([dict(vary=dict(intro=other))]),))
        c.commit()
        self.assertFalse(self.check_paths()["merged"])
        self.assertEqual(library.list_media(c)[1], 2)
        self.assertTrue((self.new / self.path.name).is_file())

    def test_rollback_merge(self):
        self.duplicate()
        with patch.object(db, "backup_before_merge", side_effect=OSError):
            self.assertEqual(self.client.post("/api/library/check").status_code, 409)
        self.assertEqual(library.list_media(self.conn)[1], 2)
        self.conn.execute("CREATE TRIGGER fail_move BEFORE UPDATE OF abs_path ON media BEGIN "
                          "SELECT RAISE(ABORT,'test rollback'); END")
        self.assertEqual(self.client.post("/api/library/check").status_code, 409)
        self.assertEqual(library.list_media(self.conn)[1], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM media_archive").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM media_tags").fetchone()[0], 2)

    def test_busy_and_rescan(self):
        self.old.rename(self.new)
        self.conn.execute("UPDATE media SET split_status='processing' WHERE id=?", (self.mid,))
        self.conn.commit()
        self.assertTrue(self.check_paths()["deferred"])
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        self.conn.execute("UPDATE media SET split_status='done' WHERE id=?", (self.mid,))
        self.conn.commit()
        self.assertEqual(self.check_paths()["moved"], 1)
        self.original(self.new / self.path.name)


    def move_elsewhere(self, folder=None):
        target = self.root / "另一处" / "文件夹"
        target.parent.mkdir(exist_ok=True)
        (folder or self.old).rename(target)
        self.check_paths()
        return target

    def preview(self, target, folder=None):
        response = self.client.post("/api/library/relink/preview", json={
            "directory": str(folder or self.old), "destination": str(target)})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def confirm(self, preview, code=200, legacy=False):
        response = self.client.post("/api/library/relink/confirm", json={
            **{k: preview[k] for k in ("directory", "destination", "token")}, "confirm_legacy": legacy})
        self.assertEqual(response.status_code, code, response.text)
        return response.json().get("data")

    def test_relink_mixed_folder_cancel_confirm_and_rescan(self):
        self.scan_root(self.old)
        for sub in ("子目录", "缺失", "同名不符"):
            self.file(self.old / sub / "素材.mp4")
        self.assertEqual(library.scan_dir(self.conn, self.old)["added"], 3)
        target = self.move_elsewhere()
        (target / "缺失" / "素材.mp4").rename(self.root / "暂存.mp4")
        changed = target / "同名不符" / "素材.mp4"
        info = changed.stat()
        changed.write_bytes(b"x" * info.st_size)
        os.utime(changed, ns=(info.st_atime_ns, info.st_mtime_ns))
        before = tuple(self.conn.iterdump())
        groups = self.client.get("/api/library/relink/groups").json()["data"]
        self.assertIn(dict(directory=str(self.old), count=4), groups)
        plan = self.preview(target)
        self.assertEqual([plan[k] for k in ("ready", "missing", "review", "confirmable")], [2, 1, 1, 0])
        self.assertEqual(before, tuple(self.conn.iterdump()))
        self.assertEqual(self.confirm(plan)["linked"], 2)
        self.original(target / self.path.name)
        self.assertEqual(self.roots(), {self.parent, target})
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        self.assertEqual(library.list_media(self.conn)[1], 4)
        self.assertEqual(library.list_media(self.conn, status="missing")[1], 2)
        target = target.rename(target.with_name("关联后改名"))
        self.assertEqual(self.check_paths()["moved"], 2)
        self.assertEqual(self.roots(), {self.parent, target})
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        (self.root / "暂存.mp4").rename(target / "缺失" / "素材.mp4")
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        self.assertEqual(self.confirm(self.preview(target))["linked"], 1)
        self.assertEqual(library.list_media(self.conn, status="missing")[1], 1)

    def test_nested_root_only_and_round_trip(self):
        from qcmix import edit_record
        source = dict(edit_record.identity(self.path), kind="video", media_id=self.mid)
        self.scan_root(self.old)
        self.conn.commit()
        new = self.root / "新上级"
        target = new / self.old.name
        shutil.copytree(self.old, target, copy_function=shutil.copyfile)
        self.old.rename(self.root / "暂存目录")
        self.check_paths()
        self.assertEqual(self.confirm(self.preview(new, self.parent))["linked"], 1)
        self.assertEqual(self.roots(), {self.parent, target})
        self.assertEqual(library.rescan(self.conn)["added"], 0)
        shutil.copytree(target, self.old, copy_function=shutil.copyfile)
        target.rename(self.root / "再暂存")
        self.check_paths()
        self.assertEqual(self.confirm(self.preview(self.old, target))["linked"], 1)
        self.assertEqual(self.roots(), {self.parent, self.old})
        self.original(self.path)
        edit_record._check_source(self.conn, source)
        self.assertEqual(source["file_id"], edit_record.identity(self.path)["file_id"])

    def test_relink_changed_after_preview(self):
        target = self.move_elsewhere()
        plan = self.preview(target)
        self.assertEqual(plan["ready"], 1)
        (target / self.path.name).rename(self.root / "原件.mp4")
        self.file(target / self.path.name, "sB.mp4")
        self.confirm(plan, 409)
        self.assertEqual(library.get_media(self.conn, self.mid)["abs_path"], str(self.path))
        self.assertFalse(self.preview(target)["ready"])
        self.assertEqual(self.client.post("/api/library/relink/preview", json=dict(
            directory=str(self.old), destination="../")).status_code, 400)

    def test_block_during_use_and_recheck(self):
        target = self.move_elsewhere()
        plan = self.preview(target)
        with patch.object(api.jianying, "using_sources", return_value=True):
            self.confirm(plan, 409)
        tid = self.conn.execute("INSERT INTO tasks(name,config,status) VALUES('出片','[]','running')").lastrowid
        self.conn.commit()
        self.confirm(plan, 409)
        self.conn.execute("UPDATE tasks SET status='done' WHERE id=?", (tid,))
        self.conn.commit()
        self.assertEqual(self.confirm(plan)["linked"], 1)
        self.assertEqual(self.roots(), {self.parent})

    def test_legacy_double_requires_confirmation(self):
        self.conn.execute("DELETE FROM media_identity WHERE media_id=?", (self.mid,))
        self.conn.commit()
        other = self.duplicate()
        self.assertFalse(self.check_paths()["merged"])
        plan = self.preview(self.new)
        self.assertEqual((plan["ready"], plan["review"], plan["confirmable"]), (0, 1, 1), plan)
        self.confirm(plan, 409)
        self.assertEqual(self.confirm(plan, legacy=True)["merged"], {str(other): self.mid})
        self.assertTrue(media_paths.stored(self.conn, self.mid)["unverified_move"])
        self.original(self.new / self.path.name)

    def test_cross_volume_content_and_replacement(self):
        from qcmix import edit_record
        source = dict(edit_record.identity(self.path), kind="video", media_id=self.mid)
        t = self.root / "另一块盘"
        # 复制后移走旧原件，模拟文件系统文件号、时间均变化的跨盘情形
        shutil.copytree(self.old, t, copy_function=shutil.copyfile)
        self.old.rename(self.root / "模拟卸载")
        self.check_paths()
        plan = self.preview(t)
        self.assertEqual(self.confirm(plan)["linked"], 1)
        self.original(t / self.path.name)
        edit_record._check_source(self.conn, source)
        self.assertEqual(source["path"], str(t / self.path.name))
        f = t / self.path.name
        original = f.rename(t / "原件.mp4")
        shutil.copy2(original, f)
        with self.assertRaises(ValueError):
            edit_record._check_source(self.conn, source)

    def change(self, mids, kind, status=200):
        response = self.client.post("/api/media/change-kind", json=dict(ids=mids, kind=kind))
        self.assertEqual(response.status_code, status, response.text)
        return response.json().get("data")

    def test_change_kind_and_queue(self):
        other = library.import_file(self.conn, self.file(self.old / "第二条.mp4"))
        self.conn.commit()
        row = library.get_media(self.conn, self.mid)
        original = self.path.read_bytes()
        item = dict(framework_id=self.fid, count=1, group_scope="a", ratios=[row["ratio"]],
                    swap_mode="fixed", selection_seed="fixed", name_tpl="样本-{序号}",
                    name_rules=[dict(candidate_ids=[self.cid], text="加字", position="before_seq")])
        config = [dict(item, **tasks._selection_plan(self.conn, [item]).items[0])]
        with (patch.object(library.utils, "run", side_effect=AssertionError("改类不应转码")),
              patch.object(shutil, "copyfile", side_effect=AssertionError("改类不应复制"))):
            result = self.change([self.mid, other, self.mid], "video")
            self.assertEqual((result["changed"], result["skipped"]), (1, 1))
            self.assertEqual(library.list_media(self.conn, kind="clip")[1], 0)
            plan = tasks._checked_plan(self.conn, config)
            self.assertEqual(plan.entries[0].picks[0][0]["id"], self.cid)
            self.assertEqual(self.change([other, self.mid], "clip")["changed"], 2)
            self.assertEqual(api.stats()["data"]["clips"], 2)
            self.assertEqual(len(list(self.old.glob("*.mp4"))), 2)
        self.assertEqual(row, library.get_media(self.conn, self.mid))
        self.assertEqual(original, self.path.read_bytes())
        self.assertEqual(library.scan_dir(self.conn, self.parent, kind="video", skip_unchanged=False)["added"], 0)
        self.original(self.path)
        self.assertEqual(self.client.get("/api/media?kind=clip&status=ok").json()["data"]["total"], 2)

    def test_queued_move_rechecks_everything_except_proven_path(self):
        item = dict(framework_id=self.fid, count=1, group_scope="a", ratios=["9:16"],
                    swap_mode="fixed", selection_seed="move", name_tpl="测试-{序号}",
                    name_rules=[dict(candidate_ids=[self.cid], text="命中", position="before_seq")])
        preview = self.client.post("/api/tasks/preview", json=dict(items=[item])).json()["data"]
        body = dict(items=[dict(item, **preview["items"][0])])
        with patch.object(tasks, "enqueue"):
            tid = self.client.post("/api/tasks", json=body).json()["data"]["id"]
        config = json.loads(self.conn.execute("SELECT config FROM tasks WHERE id=?", (tid,)).fetchone()[0])
        self.old.rename(self.new)
        self.assertEqual(self.check_paths()["moved"], 1)
        self.assertEqual(self.client.post("/api/tasks", json=body).status_code, 409)
        picked = tasks._checked_plan(self.conn, config).entries[0].picks[0][0]
        self.assertEqual(picked["abs_path"], str(self.new / self.path.name))
        target = self.root / "新盘"
        shutil.copytree(self.new, target, copy_function=shutil.copyfile)
        self.new.rename(self.root / "临时移出")
        self.check_paths()
        self.assertEqual(library.scan_dir(self.conn, target)["added"], 0)
        self.assertEqual(self.confirm(self.preview(target, self.new))["linked"], 1)
        self.change([self.mid], "video")
        self.conn.execute("UPDATE candidates SET trim_in=1 WHERE id=?", (self.cid,))
        self.conn.commit()
        with self.assertRaises(ValueError):
            tasks._checked_plan(self.conn, config)
        self.conn.execute("UPDATE candidates SET trim_in=2 WHERE id=?", (self.cid,))
        self.conn.commit()
        tasks.run_task(tid)
        row = self.conn.execute("SELECT * FROM results WHERE task_id=?", (tid,)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("命中", row["name"])
        self.assertAlmostEqual(row["duration"], 3, delta=.1)
        self.assertEqual(self.conn.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()[0], "done")

    def test_change_is_atomic_and_skips_processing(self):
        other = library.import_file(self.conn, self.file(self.old / "第二条.mp4"), kind="clip")
        self.conn.execute("UPDATE media SET split_status='processing' WHERE id=?", (other,))
        self.conn.commit()
        self.change([self.mid, other], "video", 409)
        self.change([self.mid, 0], "video", 409)
        self.change([self.mid], "unknown", 409)
        self.original(self.path)

    def test_repeated_results_return_respects_changed_kind(self):
        from qcmix import results_ops
        p = self.file(self.root / "出片" / "已出片.mp4")
        c = self.conn
        tid = c.execute("INSERT INTO tasks(name,config,status) VALUES('历史','[]','done')").lastrowid
        rid = c.execute("INSERT INTO results(task_id,index_num,name,abs_path) VALUES(?,1,'成片',?)",
                        (tid, str(p))).lastrowid
        c.commit()
        first = results_ops.to_library(c, [rid])
        mid = first["media_ids"][0]
        self.change([mid], "clip")
        c.execute("UPDATE media SET name='自己命名',rating=4 WHERE id=?", (mid,))
        c.commit()
        result = results_ops.to_library(c, [rid])
        self.assertEqual((result["updated"], result["added"], result["media_ids"]), (1, 0, [mid]))
        after = library.get_media(c, mid)
        self.assertEqual((after["kind"], after["name"], after["rating"]), ("clip", "自己命名", 4))

    def split_sample(self):
        parent = library.import_file(self.conn, self.file(self.old / "母片.mp4", "sample_source.mp4"))
        self.conn.commit()
        library.split_to_clips(self.conn, parent)
        rows = self.conn.execute("SELECT * FROM media WHERE parent_id=? ORDER BY tc_start", (parent,)).fetchall()
        self.assertEqual(len(rows), 3)
        return parent, rows

    def test_split_converted_child_survives_resplit_and_removal(self):
        parent, rows = self.split_sample()
        mid, back = rows[0]["id"], rows[1]["id"]
        p, q = Path(rows[0]["abs_path"]), Path(rows[1]["abs_path"])
        prev = (p.read_bytes(), q.read_bytes(), p.stat().st_ino, q.stat().st_ino)
        self.conn.execute("UPDATE media SET split_status='processing' WHERE id=?", (parent,))
        self.conn.commit()
        self.change([mid], "video", 409)
        self.assertEqual(self.client.delete(f"/api/media/{mid}").status_code, 409)
        self.conn.execute("UPDATE media SET split_status='done' WHERE id=?", (parent,))
        self.conn.commit()
        self.change([mid, back], "video")
        self.change([back], "clip")
        self.assertEqual(self.client.post(f"/api/media/{mid}/split").status_code, 409)
        self.assertEqual(self.client.post(f"/api/media/{parent}/split").status_code, 200)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM media WHERE parent_id=?", (parent,)).fetchone()[0], 3)
        # 镜头分界改变，全新的片段与旧片段编号相同，也不能写到旧文件。
        from qcmix import segmentation
        with patch.object(segmentation, "detect_scenes", return_value=[segmentation.Scene(0, 0., 1.5)]):
            library.split_to_clips(self.conn, parent)
        self.change([parent], "clip")
        library.delete_media(self.conn, parent)
        self.assertEqual((p.read_bytes(), q.read_bytes(), p.stat().st_ino, q.stat().st_ino), prev)
        for old, kind in zip(rows, ("video", "clip")):
            new = library.get_media(self.conn, old["id"])
            self.assertEqual(new["kind"], kind)
            for key in ("parent_id", "tc_start", "tc_end", "abs_path", "id"):
                self.assertEqual(new[key], old[key])
            self.assertTrue(self.client.get(f"/api/media/{new['id']}/file").is_success)

    def test_child_edit_after_remove_parent(self):
        parent, children = self.split_sample()
        child = children[1]
        mid = child["id"]
        original = Path(child["abs_path"]).read_bytes()
        self.conn.execute("UPDATE candidates SET media_id=?, trim_in=0.25, trim_out=1.25 WHERE id=?",
                          (mid, self.cid))
        self.conn.commit()
        item = dict(framework_id=self.fid, ratios=[child["ratio"]], count=1,
                    swap_mode="fixed", group_scope="a", name_tpl="子片-{序号}")
        preview = self.client.post("/api/tasks/preview", json=dict(items=[item])).json()["data"]
        with patch.object(tasks, "enqueue"):
            tid = self.client.post("/api/tasks", json=dict(items=[dict(item, **preview["items"][0])])).json()["data"]["id"]
        tasks.run_task(tid)
        result = self.conn.execute("SELECT * FROM results WHERE task_id=?", (tid,)).fetchone()
        before = self.conn.execute("SELECT payload FROM result_edits WHERE result_id=?", (result["id"],)).fetchone()[0]
        self.change([mid], "video")
        library.split_to_clips(self.conn, parent)
        library.delete_media(self.conn, parent, remove_file=True)
        self.assertTrue(self.check_paths()["changed"] == 0)
        self.assertEqual(library.get_media(self.conn, mid)["parent_id"], parent)
        self.assertEqual(self.conn.execute("SELECT payload FROM result_edits WHERE result_id=?",
                                          (result["id"],)).fetchone()[0], before)
        item = api.jianying.Item(id=result["id"])
        bundle, content = api.jianying._prepare(tid, item)
        dest = self.root / "改类后 50%#加+号.otioz"
        bundle.write(content, dest, lambda: False)
        with zipfile.ZipFile(dest) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual([z.read(n) for n in z.namelist() if n.startswith("media/")], [original])
            clip = json.loads(z.read("content.otio"))["tracks"]["children"][0]["children"][0]
            self.assertEqual(clip["source_range"]["start_time"]["value"], 250000)
            self.assertEqual(clip["source_range"]["duration"]["value"], 1000000)

    def test_split_failure_and_explicit_parent_file_deletion(self):
        from qcmix import segmentation
        parent, rows = self.split_sample()
        self.change([rows[0]["id"]], "video")
        child = Path(rows[0]["abs_path"])
        saved = child.read_bytes()
        with (patch.object(segmentation, "detect_scenes", return_value=[segmentation.Scene(0, 0., 1.)]),
              patch.object(library, "persist_media", side_effect=ValueError("模拟写库失败")),
              self.assertRaisesRegex(ValueError, "模拟写库失败")):
            library.split_to_clips(self.conn, parent)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM media WHERE parent_id=?", (parent,)).fetchone()[0], 3)
        library.delete_media(self.conn, parent, remove_file=True)
        self.assertEqual(child.read_bytes(), saved)
        self.assertTrue(library.get_media(self.conn, rows[0]["id"]))

    def test_no_symlink_or_unrelated_duplicate(self):
        target = self.move_elsewhere()
        p = target / self.path.name
        alt = p.rename(self.root / "指向.mp4")
        try:
            p.symlink_to(alt)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("当前 Windows 账户没有临时符号链接权限")
            raise
        plan = self.preview(target)
        self.assertEqual((plan["review"], plan["ready"], plan["confirmable"]), (1, 0, 0))
        self.confirm(plan, 409)
        self.assertEqual(library.list_media(self.conn)[1], 1)


if __name__ == "__main__":
    run_database_suite()
