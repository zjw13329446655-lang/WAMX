"""0.9.12 选材与片段事务、来源保护。所有文件位于一次性测试库。"""
import os
import shutil
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import verify_library_paths as paths
from qcmix import api, clips, db, library, media_paths, results_ops, segmentation, serve


class ClipTest(unittest.TestCase):
    # 沿用旧路径测试的隔离根、样片、名为「原框架」的 A 组旧裁剪 2–5 秒。
    setUp = paths.LibraryTest.setUp
    file = paths.LibraryTest.file
    add_slot = paths.LibraryTest.add_slot
    scan_root = paths.LibraryTest.scan_root
    check_paths = paths.LibraryTest.check_paths
    split_sample = paths.LibraryTest.split_sample
    move_elsewhere = paths.LibraryTest.move_elsewhere
    preview = paths.LibraryTest.preview
    confirm = paths.LibraryTest.confirm

    def save(self, start=1.23, end=4.56, **kw):
        result = self.client.post("/api/clips", json={"media_id": self.mid, "start":start, "end":end, **kw})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()["data"]

    def add(self, ids, **kw):
        r = self.client.post(f"/api/slots/{self.sid}/candidates", json={"media_ids":ids, **kw})
        self.assertTrue(r.is_success, r.text)
        return r.json()["data"]

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM clips").fetchone()[0]

    def test_t01_t03_all_pages_and_idempotency(self):
        c = self.conn
        c.execute("DELETE FROM candidates")
        c.execute("UPDATE slots SET auto_rule=?", ('{"tags":["原标签"]}',))
        c.commit()
        ids = [self.save(n/100, (n+100)/100)["media_id"]
               for n in range(205)]
        self.assertEqual(len(set(ids)), 205)
        first = api.media_list(slot_id=self.sid, limit=120)["data"]
        selected = [m["id"] for m in first["items"]]
        self.assertEqual(self.add(selected)["added"], 120)
        more = api.media_list(slot_id=self.sid, added="fresh")["data"]
        self.assertEqual(more["items"][0]["id"], ids[-121])
        self.assertEqual(more["counts"], dict(added=120, all=206, fresh=86))
        batch = [*selected[:8], *ids[:22]]
        preview = self.add(batch, preview=True)
        self.assertEqual((preview["added"], preview["existing"]), (22, 8))
        self.assertEqual(self.add(batch*2)["added"], 22)
        self.assertEqual(self.add([], rule=True)["added"], 64)
        self.assertEqual(self.add([], rule=True)["added"], 0)
        def add_one(_):
            return self.add([ids[0]], repeat_ids=ids[:1], request_id="同一次主动再加")
        with ThreadPoolExecutor(6) as pool:
            self.assertTrue(all(r["repeated"] == 1 for r in pool.map(add_one, range(12))))
        self.assertEqual(c.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], 207)
        self.assertEqual(api.media_list(slot_id=self.sid, added="added")["data"]["total"], 206)
        c.execute("DELETE FROM candidates WHERE media_id=?", (ids[0],))
        c.commit()
        self.assertEqual(api.media_list(slot_id=self.sid, added="fresh")["data"]["total"], 1)
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(r["added"] for r in pool.map(lambda _: self.add(ids[:1]),range(8))), 1)
        other = c.execute("INSERT INTO slots(framework_id,name,position) VALUES(?,'另一槽',2)", (self.fid,)).lastrowid
        c.commit()
        self.assertEqual(api.media_list(slot_id=other, added="added")["data"]["total"], 0)

    def test_t02_t11_identity_legacy_and_conflicts(self):
        existing = self.save(2, 5)["media"]
        self.assertEqual(self.add([existing["id"]])["existing"], 1)
        self.assertEqual(api.media_list(slot_id=self.sid, added="added")["data"]["total"], 1)
        other = self.save(slot_id=self.sid, letter="b")["media_id"]
        expected = dict(self.conn.execute("SELECT * FROM candidates WHERE id=?", (self.cid,)).fetchone())
        replace = dict(slot_id=self.sid, candidate_id=self.cid, expected=expected)
        self.assertEqual(self.save(**replace)["action"], "conflict")
        self.assertEqual(self.save(**replace)["groups"], ["b"])
        # 幂等比较必须使用相同的剩余空间。警告由每次请求的实时可用字节生成。
        usage = shutil._ntuple_diskusage(8 << 30, 4 << 30, 4 << 30)
        with patch.object(db.shutil, "disk_usage", return_value=usage):
            result = self.save(**replace, allow_duplicate=True, request_id="a")
            self.assertEqual(self.save(**replace, allow_duplicate=True, request_id="a"), result)
        self.assertEqual(result["space_level"], 1)
        self.assertIn("4096 MB", result["warning"])
        # 空间变化时，除当前警告数值外，复读的业务回执仍须逐字段相同。
        smaller = shutil._ntuple_diskusage(8 << 30, 5 << 30, 3 << 30)
        with patch.object(db.shutil, "disk_usage", return_value=smaller):
            again = self.save(**replace, allow_duplicate=True, request_id="a")
        self.assertEqual(again, dict(result, warning=result["warning"].replace("4096 MB", "3072 MB")))
        self.assertEqual(result["action"], "replaced")
        self.assertEqual(self.count(), 2)
        self.assertEqual(tuple(self.conn.execute(
            "SELECT media_id,letter,position,trim_in,trim_out FROM candidates WHERE id=?", (self.cid,)).fetchone()),
            (other, "a", 1, None, None))
        self.assertEqual(self.client.post("/api/clips", json=dict(
            media_id=self.mid, start=0, end=1, **replace)).status_code,409)
        self.assertEqual(self.count(),2)
        self.assertEqual(self.add([self.mid])["added"], 1)
        item = api.media_list(slot_id=self.sid, origin="file")["data"]["items"][0]
        self.assertTrue(item["added"])
        self.assertEqual(len(item["ranges"]),1)
        self.assertEqual(item["ranges"][0]["groups"], ["a","b"])

    def test_t04_interrupted_upgrade_and_restore(self):
        root = self.root/"旧库"
        sql = (paths.ROOT/"work/audit/fixtures/legacy_media.sql").read_text(encoding="utf-8")
        with patch.multiple(db, LIBRARY_ROOT=root, DB_PATH=root/"library.db", BACKUP_DIR=root/"备份",
                            CLIP_DIR=root/".segments", MUSIC_DIR=root/"music"):
            with db.connect() as c:
                c.executescript(sql + "PRAGMA user_version=7;")
                c.execute("INSERT INTO tasks(name,config,status) VALUES('旧结果','[]','done')")
            c.close()
            child = self.file(root/"clips"/"1"/"旧子片.mp4")
            with patch.object(media_paths,"seed_legacy",side_effect=sqlite3.OperationalError("迁移中断")):
                with self.assertRaises(sqlite3.OperationalError):
                    serve.prepare_library()
            self.assertTrue(child.is_file())
            self.assertFalse(db.CLIP_DIR.exists())
            with db.connect() as c:
                self.assertEqual(db.schema_version(c), 7)
                self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='clips'").fetchone())
            c.close()
            with patch.object(db.shutil,"disk_usage",return_value=shutil._ntuple_diskusage(100,99,1)):
                with self.assertRaisesRegex(OSError, "素材库升级"):
                    serve.prepare_library()
            backup = serve.prepare_library()
            self.assertEqual(db.schema_version(), 8)
            self.assertFalse(serve.prepare_library())
            self.assertTrue(child.is_file())
            self.assertTrue(backup.name.startswith("before-upgrade-"))
            with patch.object(db, "backup_if_due", side_effect=OSError("空间不足")):
                self.assertIsNone(serve.prepare_library())
            with patch.object(Path, "replace", side_effect=PermissionError("拒绝写入")):
                with self.assertRaises(PermissionError):
                    db.backup_if_due(force=True)
            self.assertFalse(list(db.BACKUP_DIR.glob("*.partial")))
            restored = shutil.copyfile(backup, root/"隔离恢复.db")
            with sqlite3.connect(restored) as before:
                self.assertEqual(db.schema_version(before), 7)
                self.assertEqual(before.execute("SELECT name FROM tasks").fetchone()[0], "旧结果")
                self.assertEqual(before.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            before.close()

    def test_t05_t08_relative_concurrent_precision(self):
        with ThreadPoolExecutor(4) as pool:
            ids = set(pool.map(lambda _: self.save()["media_id"],range(8)))
        self.assertEqual(len(ids),1)
        original = ids.pop()
        self.assertEqual(self.save()["media"]["duration"], 3.33)
        self.assertEqual(self.count(),1)
        self.client.patch(f"/api/media/{original}",json=dict(name="独立",rating=3,tags=["新标签"]))
        again = self.save()["media"]
        self.assertEqual((again["name"],again["rating"],again["tags"][0]["name"]), ("独立",3,"新标签"))
        self.assertEqual(self.conn.execute("SELECT rating FROM media WHERE id=?", (self.mid,)).fetchone()[0],5)
        self.assertNotEqual(self.save(1.24)["media_id"],original)
        self.assertEqual(self.save(1.24)["media"]["tags"][0]["name"],"原标签")
        self.assertTrue(self.client.get(f"/api/thumb/{original}").is_success)
        for a,b in [(0,.49),(-1,2),("",2),("NaN",3),("Infinity",2), (True,3), (2,1),(0,99),(1.234,2)]:
            r=self.client.post("/api/clips",json=dict(media_id=self.mid,start=a,end=b))
            self.assertIn(r.status_code,(409,422), r.text)
        self.assertEqual(self.save(0,.5)["media"]["duration"],.5)
        # 单测用元数据表示长视频与非整帧片尾，不读取超出样片的画面。
        self.conn.execute("UPDATE media SET duration=20.043 WHERE id=?", (self.mid,))
        self.conn.commit()
        outer = self.save(10,20)["media_id"]
        self.assertEqual(self.save(2,6,relative=True,media_id=outer)["media_id"], self.save(12,16)["media_id"])
        self.assertEqual(self.save(0,20.04,to_end=True)["media_id"], self.mid)
        self.assertNotEqual(self.save(0,20.04)["media_id"], self.mid)
        m = library.import_file(self.conn,self.file(self.old/"新文件.mp4"))
        self.assertGreater(m, max(r[0] for r in self.conn.execute("SELECT id FROM clips")))

    def test_t06_physical_and_logical_removal(self):
        mid = self.save(slot_id=self.sid)["media_id"]
        self.assertEqual(self.client.delete(f"/api/media/{mid}?remove_file=true").status_code,409)
        self.assertEqual(self.client.delete(f"/api/media/{self.mid}?remove_file=true").status_code,409)
        url = "/api/media/removal"
        ids = [mid,self.mid]
        data = self.client.post(url,json=dict(ids=ids)).json()["data"]
        self.assertEqual((data["references"],data["sources"],data["dependents"]), (1,1,1))
        self.assertEqual(len(data["bindings"]), 2)
        self.assertEqual(self.client.post(url,json=dict(ids=ids,token=data["token"])).status_code,409)
        self.assertEqual(self.count(),1)
        rid = self.conn.execute("INSERT INTO results(task_id,index_num,name,abs_path) VALUES(1,1,'回传',?)",
                                (str(self.path),)).lastrowid
        self.conn.commit()
        for op in (lambda: results_ops.batch_delete(self.conn,[rid],True),
                   lambda: results_ops.batch_rename(self.conn,[rid],"前缀","","")):
            with self.assertRaisesRegex(ValueError,"引用片段"):
                op()
            self.conn.rollback()
        self.assertTrue(self.client.delete(f"/api/media/{mid}").is_success)
        self.assertEqual(self.count(),0)
        self.assertTrue(self.path.is_file())

    def test_t06_changed_path_and_cascade_confirmation(self):
        original = library.removal_preview(self.conn, [self.mid])
        self.old.rename(self.new)
        self.assertEqual(self.check_paths()["moved"],1)
        with self.assertRaisesRegex(ValueError, "重新确认"):
            library.remove_many(self.conn, [self.mid], token=original["token"], remove_file=True)
        self.assertTrue((self.new / self.path.name).is_file())
        parent, rows = self.split_sample()
        child = rows[1]["id"]
        mid = self.save(.5, 1.5, media_id=child)["media_id"]
        ids = [mid, parent]
        preview = library.removal_preview(self.conn, ids)
        self.assertNotIn(child, preview["children"])
        library.remove_many(self.conn, ids, token=preview["token"])
        self.assertTrue(library.get_media(self.conn, child))
        self.assertIsNone(library.get_media(self.conn, mid))

    def test_t06_recovery_status_and_relink(self):
        ids = [self.save(a,4.56)["media_id"] for a in [1.23,1.24]]
        def check(state):
            self.assertEqual([library.get_media(self.conn,i)["status"] for i in ids],[state]*2)
        self.old.rename(self.new)
        self.assertEqual(self.check_paths()["moved"],1)
        check("ok")
        self.assertEqual(library.rescan(self.conn)["added"],0)
        target=self.move_elsewhere(self.new)
        check("missing")
        self.assertEqual(self.add(ids)["unavailable"],2)
        self.assertEqual(self.confirm(self.preview(target,self.new))["linked"],1)
        check("ok")
        for mid in ids:
            self.assertEqual(Path(library.get_media(self.conn,mid)["abs_path"]).parent,target)
        with patch.object(media_paths,"_stat",side_effect=PermissionError):
            self.check_paths()
            check("offline")
        self.check_paths()
        check("ok")
        (target/self.path.name).write_bytes(b"changed")
        self.assertEqual(self.client.get(f"/api/media/{ids[0]}/file").status_code,404)
        self.check_paths()
        check("review")

    def test_t05_t06_split_child_protection(self):
        parent,rows=self.split_sample()
        child = rows[1]["id"]
        mid = self.save(.5,1.5,media_id=child)["media_id"]
        for kind in ("video","clip"):
            library.change_kind(self.conn,[mid],kind)
        with patch.object(segmentation,"detect_scenes",return_value=[segmentation.Scene(0,0,1.5)]):
            library.split_to_clips(self.conn,parent)
        library.delete_media(self.conn,parent)
        got=library.get_media(self.conn,mid)
        self.assertTrue(Path(got["abs_path"]).is_file())
        self.assertEqual((got["source_id"],got["clip_in"],got["clip_out"]), (child,.5,1.5))

    def test_t15_legacy_thumbnail_uses_effective_range(self):
        key = f"/api/thumb/{self.mid}?candidate_id={self.cid}"
        response = self.client.get(key)
        self.assertEqual(response.status_code,200)
        same = self.save(2,5)["media_id"]
        self.assertEqual(response.content,self.client.get(f"/api/thumb/{same}").content)
        self.assertEqual(len(list(db.THUMB_DIR.glob("clip-*.jpg"))),1)
        self.assertEqual(self.client.get(f"/api/thumb/{same}?candidate_id={self.cid}").status_code,404)
        self.assertEqual(self.client.patch(f"/api/candidates/{self.cid}",
                                           json=dict(trim_in=.5,trim_out=1.5)).status_code,200)
        self.assertEqual(self.client.get(key).status_code,200)
        self.assertEqual(len(list(db.THUMB_DIR.glob("clip-*.jpg"))),2)

    def test_t12_sqlite_full(self):
        for i in range(4):
            self.save(i, i + 1, slot_id=self.sid)
        conn = self.conn
        conn.executescript("""
            CREATE TABLE fill_page(payload BLOB);
            CREATE TRIGGER quota AFTER INSERT ON candidates
            BEGIN INSERT INTO fill_page VALUES(zeroblob(1048576)); END;
        """)
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        conn.execute(f"PRAGMA max_page_count={pages}")
        before = tuple(conn.iterdump())
        spec = dict(media_id=self.mid, start=4, end=5, letter="c", slot_id=self.sid, request_id="配额")
        with self.assertRaises(sqlite3.OperationalError) as failure:
            clips.save(conn, spec)
        self.assertEqual(failure.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
        self.assertFalse(conn.in_transaction)
        self.assertEqual(tuple(conn.iterdump()), before)
        conn.execute("DROP TRIGGER quota")
        conn.execute(f"PRAGMA max_page_count={pages+512}")
        result = clips.save(conn, spec)
        self.assertEqual(result, clips.save(conn, spec))
        self.assertEqual(self.count(),5)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM candidates WHERE letter='c'").fetchone()[0],1)

    def test_t12_t19_write_failure_rolls_back_one_segment(self):
        for n in range(4):
            self.save(n,n+1,slot_id=self.sid)
        before = tuple(self.conn.iterdump())
        spec = dict(media_id=self.mid,start=4,end=5,letter="c",slot_id=self.sid,request_id="第五次")
        for failure in [patch.object(clips,"_append",side_effect=sqlite3.OperationalError("database or disk is full")),
                        patch.object(db.shutil,"disk_usage",return_value=shutil._ntuple_diskusage(100,99,1))]:
            with failure:
                r = self.client.post("/api/clips",json=spec)
                self.assertEqual(r.status_code,507,r.text)
                # JSON 文本会把 Windows 目录分隔符转义为双反斜线。
                self.assertIn(str(db.LIBRARY_ROOT), r.json()["detail"])
                self.assertEqual(api.media_list()["data"]["total"],5)
            self.assertEqual(tuple(self.conn.iterdump()),before)
        with patch.object(db.shutil,"disk_usage",return_value=shutil._ntuple_diskusage(1<<30,0,64<<20)):
            result=self.save(**spec)
            self.assertIn("64 MB",result["warning"])
            mid=result["media_id"]
            self.assertEqual(self.client.get(f"/api/thumb/{mid}").status_code,404)
        self.assertEqual(self.save(**spec)["media_id"],mid)
        self.assertEqual(self.count(),5)
        self.assertEqual(self.client.get(f"/api/thumb/{mid}").status_code,200)
        self.path.write_bytes(b"change")
        r=self.client.post("/api/clips",json=dict(media_id=self.mid,start=1,end=4))
        self.assertEqual(r.status_code,409)
        self.assertEqual(self.count(),5)


if __name__ == "__main__":
    paths.run_database_suite()
