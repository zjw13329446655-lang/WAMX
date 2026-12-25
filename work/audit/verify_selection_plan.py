"""一期选片。独立临时库、真实 HTTP 处理和 SQLite，控制入队和渲染故障。
真实文件编码、流与画面另见 verify_selection_render.py。
"""
from __future__ import annotations

import gc
import itertools
import json
import math
import os
import random
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

# api 首次导入会加载剪映路由并取走会话变量，测试不使用外部会话。
with (patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "backend"), *sys.path]),
      patch.dict(os.environ, WAMX_JY_SESSION="")):
    from qcmix import api, db, naming, selection, tasks


class IndexTest(unittest.TestCase):
    def test_all_prefixes(self):
        cases = positions = 0
        for length in range(1, 6):
            for sizes in itertools.product(range(1, 6), repeat=length):
                n = math.prod(sizes)
                counts = [[0] * size for size in sizes]
                seen = set()
                for row in selection.index_rows(sizes, n):
                    seen.add(row)
                    for i, k in enumerate(row):
                        counts[i][k] += 1
                        if max(counts[i]) - min(counts[i]) > 1:
                            self.fail((sizes, counts, row))
                self.assertEqual(len(seen), n, sizes)
                cases += 1
                positions += n
        print(f"前缀均衡与全轮唯一性：{cases} 种规模，{positions} 个位置")
        for sizes in ((1, 1), (2, 2), (2, 3, 4), (3, 3, 3), (4, 6, 8)):
            self.assertEqual(set(selection.index_rows(sizes, math.prod(sizes))),
                             set(itertools.product(*map(range, sizes))))


class SelectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 同进程的其他测试可能已导入 db、tasks，单改环境变量不会重算模块路径。
        # 在任何 SQLite 连接之前切换，初始化失败也由 unittest 逆序恢复。
        temp = cls.enterClassContext(tempfile.TemporaryDirectory(prefix="wamx-selection-plan-"))
        # 在 Windows 清理临时目录前释放 SQLite 的循环引用和文件句柄。
        cls.addClassCleanup(gc.collect)
        cls.root = root = Path(temp).resolve()
        library, output = root / "library", root / "output"
        cls.enterClassContext(patch.dict(os.environ, QCMIX_DATA_ROOT=str(root),
                                        QCMIX_LIBRARY_DIR=str(library), QCMIX_OUTPUT_DIR=str(output)))
        cls.enterClassContext(patch.multiple(
            db, DATA_ROOT=root, LIBRARY_ROOT=library, DB_PATH=library / "library.db",
            THUMB_DIR=library / ".thumbs", CLIP_DIR=library / ".segments",
            COVER_DIR=library / ".covers", ASSET_DIR=library / "assets",
            MUSIC_DIR=library / "music", UPLOAD_DIR=library / "media", BACKUP_DIR=library / "backups",
        ))
        cls.enterClassContext(patch.object(tasks, "OUTPUT_ROOT", output))
        for module in (api, tasks.utils, tasks.asr):
            cls.enterClassContext(patch.object(module, "DATA_ROOT", root))
        db.init_db()
        cls.client = TestClient(api.app)
        cls.addClassCleanup(cls.client.close)

    def setUp(self):
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        enqueue = patch.object(tasks, "enqueue")
        self.enqueued = enqueue.start()
        self.addCleanup(enqueue.stop)
        self.fid, self.slots = self.framework([1, 4, 3, 3])
        self.item = dict(framework_id=self.fid, ratios=["9:16"], count=36, group_scope="a",
                         swap_mode="unique", selection_seed="test")

    def framework(self, sizes):
        fid = self.conn.execute("INSERT INTO frameworks(name) VALUES ('样本')").lastrowid
        slots = []
        for i, n in enumerate(sizes):
            sid = self.conn.execute(
                "INSERT INTO slots(framework_id,name,position) VALUES (?,?,0)",
                (fid, f"镜头 {i+1}")).lastrowid
            slots.append(sid)
            for _ in range(n):
                self.add(sid)
        self.conn.commit()
        return fid, slots

    def add(self, slot, letter="a", ratio="9:16", mid=None, trim=(None, None)):
        if not mid:
            path = self.root / f"clip-{self.conn.total_changes}-{slot}"
            path.write_bytes(b"clip")
            mid = self.conn.execute(
                "INSERT INTO media(name,abs_path,duration,ratio,width,height) "
                "VALUES ('同名',?,2.043,?,180,320)", (str(path), ratio)).lastrowid
        self.conn.execute(
            "INSERT INTO candidates(slot_id,letter,media_id,position,trim_in,trim_out) "
            "VALUES (?,?,?,0,?,?)", (slot, letter, mid, *trim))
        self.conn.commit()
        return mid

    def plan(self, **opts):
        return tasks._selection_plan(self.conn, [dict(self.item, **opts)]).entries[0]

    def preview(self, *items):
        res = self.client.post("/api/tasks/preview", json={"items": list(items) or [self.item],
                                                          "output_dir": str(self.root / "no-write")})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["data"]

    def request(self, *items):
        items = list(items) or [self.item]
        tokens = self.preview(*items)["items"]
        return dict(items=[dict(it, **token) for it, token in zip(items, tokens)])

    def submit(self, body, expected=200):
        before = self.conn.execute("SELECT count(*) FROM tasks").fetchone()[0]
        self.enqueued.reset_mock()
        res = self.client.post("/api/tasks", json=body)
        self.assertEqual(res.status_code, expected, res.text)
        if expected == 200:
            tid = res.json()["data"]["id"]
            self.enqueued.assert_called_once_with(tid)
            return tid
        self.enqueued.assert_not_called()
        self.assertEqual(before, self.conn.execute("SELECT count(*) FROM tasks").fetchone()[0])

    def task(self, tid):
        return dict(self.conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())

    def test_custom_name_preserves_existing_files(self):
        # 已有成片避让为「试拍_2」后，流拷贝清单和任务收尾都不能碰同名文档。
        tid = self.submit(self.request(dict(self.item, count=1, name_tpl="试拍")))
        dest = self.root / "output" / f"task_{tid}"
        dest.mkdir(parents=True)
        old, note = dest / "试拍.mp4", dest / "试拍_2.txt"
        old.write_bytes(b"old video")
        note.write_bytes(b"old notes")
        existing = [dest / ".subs" / "keep.srt", dest / ".bgm-local.wav"]
        existing[0].parent.mkdir()
        for file in existing:
            file.write_bytes(b"keep")
        manifests = []

        def fail_render(cmd):
            if "concat" in cmd:
                manifests.append(Path(cmd[cmd.index("-i") + 1]))
            raise RuntimeError("模拟流拷贝失败、重编码失败")

        with (patch.object(tasks.utils, "ffmpeg", return_value="ffmpeg"),
              patch.object(tasks.utils, "probe", return_value={}),
              patch.object(tasks.utils, "run", fail_render)):
            tasks.run_task(tid)
        self.assertEqual(len(manifests), 1)
        self.assertNotEqual(manifests[0], note)
        self.assertFalse(manifests[0].exists())
        self.assertEqual(old.read_bytes(), b"old video")
        self.assertEqual(note.read_bytes(), b"old notes")
        for file in existing:
            self.assertEqual(file.read_bytes(), b"keep")

    def test_name_rule_order_and_literals(self):
        tpl = "样片-2026.12.21-画面甲-测试-样本乙-{序号}"
        rules = [dict(candidate_ids=[4, 3], text="实测", position="before_seq"),
                 dict(candidate_ids=[2], text="素材丙", position="before_seq")]
        words = naming.matched_words(rules, [{"id": 2}, {"id": 3}, {"id": 4}])
        self.assertEqual(naming.render_stem(tpl, seq=2, words=words),
                         "样片-2026.12.21-画面甲-测试-样本乙-素材丙-实测-002")
        self.assertEqual(naming.render_stem(tpl, words=naming.matched_words(rules, [{"id": 1}])),
                         "样片-2026.12.21-画面甲-测试-样本乙-001")
        self.assertEqual(naming.matched_words(rules, [{"candidate_id": 2}]), [("素材丙", "before_seq")])
        self.assertEqual(naming.render_stem("样片_{序号}_{序号}", words=words), "样片_素材丙_实测_001_001")
        self.assertEqual(naming.render_stem("样片 {序号}", words=words), "样片 素材丙 实测 001")
        self.assertEqual(naming.render_stem("样片-", words=words), "样片-素材丙-实测")
        self.assertEqual(naming.render_stem("样片 ", words=words), "样片 素材丙 实测")
        self.assertEqual(naming.render_stem("{序号}", words=[("{日期}/测试", "before_seq")]), "{日期}-测试-001")
        positions = [("甲", "start"), ("乙", "before_seq"), ("丙", "after_seq"), ("丁", "end")]
        self.assertEqual(naming.render_stem("片_{序号}_{比例}", ratio="9:16", words=positions),
                         "甲-片_乙_001_丙_9x16-丁")
        self.assertEqual(naming.render_stem("{序号}", words=positions), "甲-乙-001-丙-丁")
        self.assertEqual(naming.render_stem("片", words=positions), "甲-片-乙-丙-丁")
        long = naming.render_stem("a" * 110 + "_{序号}_{比例}", ratio="9:16", words=words)
        self.assertLessEqual(len(long), 120)
        self.assertTrue(long.endswith("素材丙_实测_001_9x16"))

    def test_long_name_keeps_matched_words_and_sequence(self):
        first, second = "甲组" + "甲" * 36 + "甲尾", "乙组" + "乙" * 36 + "乙尾"
        for tpl in ("长" * 115 + "_{序号}", "{序号}_" + "长" * 115, "长" * 120):
            for positions in itertools.product(naming.RULE_POSITIONS, repeat=2):
                with self.subTest(tpl=tpl, positions=positions):
                    words = list(zip((first, second), positions))
                    stem = naming.render_stem(tpl, seq=12, words=words)
                    self.assertLessEqual(len(stem), naming.MAX_STEM)
                    self.assertIn(first, stem)
                    self.assertIn(second, stem)
                    self.assertEqual(stem.count("012"), int("{序号}" in tpl))
        stem = naming.render_stem("长" * 115 + "_{序号}", seq=12,
                                  words=[(first, "before_seq"), (second, "before_seq")])
        self.assertTrue(stem.endswith(f"_{first}_{second}_012"))

    def test_long_name_preview_keeps_sequence_on_miss(self):
        fid, (slot,) = self.framework([2])
        cid = self.conn.execute("SELECT max(id) FROM candidates WHERE slot_id=?", (slot,)).fetchone()[0]
        item = dict(self.item, framework_id=fid, swap_mode="cycle", count=2,
                    name_tpl="长" * 111 + "{日期}_{序号}",
                    name_rules=[dict(candidate_ids=[cid], text="实测", position="before_seq")])
        preview = self.preview(item)["name_samples"]
        self.assertEqual([s["matched"] for s in preview], [False, True])
        self.assertTrue(preview[0]["name"].endswith("_001.mp4"))
        self.assertTrue(preview[1]["name"].endswith("_实测_002.mp4"))
        self.assertTrue(all(len(s["name"]) <= naming.MAX_STEM + 4 for s in preview))

    def test_name_rule_late_match_preview_and_save(self):
        fid, (slot,) = self.framework([6])
        cid = self.conn.execute("SELECT max(id) FROM candidates WHERE slot_id=?", (slot,)).fetchone()[0]
        item = dict(self.item, framework_id=fid, swap_mode="cycle", count=6)
        token = self.preview(item)["items"][0]
        rule = dict(candidate_ids=[cid], text="甲", position="before_seq")
        item.update(name_tpl="样片-{序号}", name_rules=[rule])
        self.assertEqual(self.preview(item)["items"][0], token)
        body = dict(items=[dict(item, **token)])
        samples = self.client.post("/api/naming/preview", json=body).json()["data"]["samples"]
        self.assertEqual([s["name"] for s in samples], ["样片-001.mp4", "样片-甲-006.mp4"])
        saved = json.loads(self.task(self.submit(body))["config"])
        self.assertEqual(saved[0]["name_rules"], [rule])
        # 候选同素材同裁剪时去重只保留首个，不把名字转移给它。
        mid = self.conn.execute("SELECT media_id FROM candidates WHERE id=?", (cid,)).fetchone()[0]
        self.add(slot, mid=mid)
        self.submit(body, 409)
        duplicate = self.conn.execute("SELECT max(id) FROM candidates WHERE slot_id=?", (slot,)).fetchone()[0]
        rule["candidate_ids"] = [duplicate]
        item["swap_mode"] = "unique"
        unchanged = self.request(item)
        miss = self.client.post("/api/naming/preview", json=unchanged).json()["data"]["samples"]
        self.assertEqual([s["matched"] for s in miss], [False])

    def test_name_rule_validation_and_replay(self):
        cid = self.plan().picks[0][0]["id"]
        rule = dict(candidate_ids=[cid], text="实测", position="before_seq")
        for rules in ([rule, rule], [dict(rule, candidate_ids=[])], [dict(rule, text=" ")],
                      [dict(rule, position="unknown")], [dict(rule, text="字" * 61)],
                      [dict(rule, candidate_ids=[-1])]):
            body = self.request()
            body["items"][0]["name_rules"] = rules
            self.submit(body, 400)
        for slot in self.slots:
            self.add(slot, "b")
        changed = self.request(dict(self.item, count=1, group_scope="b", name_rules=[rule]))
        samples = self.client.post("/api/naming/preview", json=changed).json()["data"]["samples"]
        self.assertEqual([s["matched"] for s in samples], [False])
        self.conn.execute("DELETE FROM candidates WHERE id=?", (cid,))
        self.conn.commit()
        self.add(self.slots[0])
        stale = self.client.post("/api/tasks/preview", json=changed)
        self.assertEqual(stale.status_code, 400)
        self.assertIn("已失效", stale.json()["detail"])

    def test_four_slots_and_legacy_scope(self):
        for slot in self.slots:
            for letter in ("b", "c", ""):
                self.add(slot, letter)
        state = random.getstate()
        for mode in selection.MODES:
            e = self.plan(swap_mode=mode)
            self.assertEqual(e.summary["capacity"], 36)
            self.assertTrue(all(c["letter"] == "a" for row in e.picks for c in row))
            self.assertEqual(e.picks, self.plan(swap_mode=mode).picks)
            if mode == "cycle":
                self.assertEqual(e.picks[0], e.picks[12])
                self.assertEqual(e.picks[0], e.picks[24])
                self.assertEqual(e.summary["distinct"], 12)
            elif mode == "fixed":
                self.assertEqual(e.summary["distinct"], 1)
        self.assertEqual(state, random.getstate())
        for n in (1, 9, 12, 13, 30, 35, 36):
            e = self.plan(count=n)
            self.assertEqual(e.summary["distinct"], n)
            if n >= 9:
                self.assertEqual(len({(r[2]["id"], r[3]["id"]) for r in e.picks[:9]}), 9)
            if n == 30:
                self.assertEqual([sorted(Counter(c["id"] for c in col).values())
                                  for col in zip(*e.picks)],
                                 [[30], [7, 7, 8, 8], [10, 10, 10], [10, 10, 10]])
        self.assertNotEqual(self.plan().picks, self.plan(selection_seed="another").picks)
        for mode in ("fixed", "cycle", "random"):
            old = dict(self.item, swap_mode=mode, fixed_group="b" if mode == "fixed" else "a")
            del old["group_scope"]
            tid = self.submit(dict(items=[old]))
            saved = json.loads(self.task(tid)["config"])
            self.assertNotIn("group_scope", saved[0])
            entry = tasks._checked_plan(self.conn, saved).entries[0]
            labels = {c["letter"] for row in entry.picks for c in row}
            self.assertEqual(labels, {"b"} if mode == "fixed" else {"a", "b", "c"})
        all_item = dict(self.item, swap_mode="fixed", group_scope="all", fixed_group="c")
        saved = json.loads(self.task(self.submit(self.request(all_item)))["config"])
        self.assertNotIn("fixed_group", saved[0])
        self.assertEqual(saved[0]["group_scope"], "all")

    def test_overflow_and_limits(self):
        for n in (37, 50, 72, 73, 100):
            item = dict(self.item, count=n)
            row = self.preview(item)["rows"][0]
            self.assertTrue(row["blocked"])
            self.assertEqual(row["overflow"], n - 36)
            self.submit(self.request(item), 400)
            item["overflow_policy"] = selection.REPEAT
            self.submit(self.request(item))
            entry = self.plan(**item)
            self.assertEqual(entry.summary["repeated"], n - 36)
            for i in range(0, n, 36):
                keys = [tuple(map(selection.segment_key, r)) for r in entry.picks[i:i+36]]
                self.assertEqual(len(set(keys)), min(n-i, 36))
                if i:
                    self.assertNotEqual(entry.picks[i-1], entry.picks[i])
        self.submit(self.request())
        for opts in (dict(count=0), dict(count=101), dict(count=51, ratios=["9:16","1:1"]),
                     dict(group_scope="x"), dict(group_scope=None), dict(swap_mode="other"),
                     dict(ratios=[]), dict(ratios=["9:16"]*2), dict(ratios=["bad"]),
                     dict(framework_id=-1), dict(overflow_policy="ignore")):
            body = dict(items=[dict(self.item, **opts)])
            self.submit(body, 400)
            self.assertEqual(self.client.post("/api/tasks/preview", json=body).status_code, 400)
        for value in (True, 0.5):
            self.submit(dict(items=[dict(self.item, count=value)]), 422)
        self.submit(dict(items=[self.item]), 409)
        self.submit(dict(items=[{k:v for k,v in self.item.items() if k!="group_scope"}]), 400)

    def test_duplicate_trims_and_file_states(self):
        slot = self.slots[0]
        mid = self.plan().picks[0][0]["media_id"]
        self.add(slot, mid=mid)
        self.add(slot, "b", mid=mid, trim=(0, 2))
        # v1 视 2.00 和真实末尾 2.043 相同，v2 只合并完全相同的有效区间。
        self.assertEqual(self.plan(group_scope="all").summary["capacity"], 72)
        self.add(slot, "b", mid=mid, trim=(0, 2.05))
        self.assertEqual(self.plan(group_scope="all").summary["capacity"], 72)
        rotation = self.plan(group_scope="all", swap_mode="cycle")
        self.assertEqual(rotation.picks[1][0]["source_duration"], 2.043)
        self.assertEqual({row[0]["trim_out"] for row in rotation.picks}, {None, 2, 2.043})
        for _ in range(2):
            self.add(slot, mid=mid, trim=(0.1, 1.8))
        self.assertEqual(self.plan().summary["capacity"], 72)
        self.add(slot, "c")
        self.add(slot, "")
        bad = self.add(slot)
        self.conn.execute("UPDATE media SET status='missing' WHERE id=?", (bad,))
        self.add(slot, mid=9999999)
        gone = self.add(slot)
        Path(self.conn.execute("SELECT abs_path FROM media WHERE id=?", (gone,)).fetchone()[0]).unlink()
        self.assertEqual(self.plan(group_scope="all").summary["capacity"], 144)
        self.assertEqual(self.plan().summary["capacity"], 72)
        cycle = self.plan(swap_mode="cycle")
        self.assertEqual(cycle.picks[0][0]["id"], self.plan(swap_mode="fixed").picks[0][0]["id"])
        self.assertNotEqual(cycle.picks[0][0]["id"], cycle.picks[1][0]["id"])

    def test_source_centiseconds_and_version(self):
        x = dict(source_id=13, media_id=14, clip_in=5.98, clip_out=9.9,
                 source_duration=18.042344, duration=3.92)
        same = dict(media_id=13, trim_in=5.98, trim_out=9.9, duration=18.042344)
        self.assertEqual(selection.segment_key(x), selection.segment_key(same))
        self.assertNotEqual(selection.segment_key(x), selection.segment_key(dict(x, clip_in=5.99)))
        self.assertNotEqual(selection.segment_key(x), selection.segment_key(dict(x, clip_out=9.91)))
        self.assertNotEqual(selection.segment_key(x), selection.segment_key(dict(x, source_id=99)))
        fid, slots = self.framework([3, 4, 3, 2])
        params = dict(self.item, framework_id=fid, count=72, group_scope="all")
        before = self.plan(**params)
        mid = before.picks[0][0]["media_id"]
        for group in ("b", "c"):
            self.add(slots[0], group, mid=mid)
        after = self.plan(**params)
        self.assertEqual(after.summary["capacity"], 72)
        self.assertEqual(before.picks, after.picks)
        self.assertEqual(len({tuple(map(selection.segment_key, r)) for r in after.picks}), 72)
        old = self.request(params)["items"]
        old[0]["selection_version"] = 1
        with self.assertRaisesRegex(ValueError, selection.STALE):
            tasks._checked_plan(self.conn, old)

    def test_gaps_ratios_and_large_space(self):
        for sizes in ([], [0], [0, 0]):
            fid, slots = self.framework(sizes)
            for slot in slots:
                self.add(slot, "")
            item = dict(self.item, framework_id=fid, overflow_policy=selection.REPEAT)
            p = self.preview(item)
            self.assertEqual((p["skipped"], p["rows"][0]["capacity"]), (36, 0))
            self.submit(self.request(item), 400)
        fid, (slot,) = self.framework([0])
        wide = self.add(slot, ratio="16:9")
        b = self.add(slot, "b")
        self.assertEqual(self.plan(framework_id=fid).picks[0][0]["media_id"], wide)
        self.assertTrue(self.plan(framework_id=fid).summary["slots"][0]["cross_ratio"])
        self.assertEqual(self.plan(framework_id=fid, group_scope="all").picks[0][0]["media_id"], b)
        self.assertFalse(self.plan(framework_id=fid, allow_mixed_ratio=False).picks)
        a = self.add(slot)
        self.assertEqual(self.plan(framework_id=fid).picks[0][0]["media_id"], a)
        item = dict(self.item, count=10, ratios=["9:16", "1:1"], allow_mixed_ratio=False)
        other = dict(item, framework_id=fid, count=2)
        p = self.preview(item, other)
        self.assertEqual((p["total"], p["skipped"], p["blocked"]), (24, 12, True))
        self.submit(self.request(item, other), 400)
        self.submit(self.request(item, dict(other, overflow_policy=selection.REPEAT)))
        fid, _ = self.framework([10]*20)
        row = self.preview(dict(self.item, framework_id=fid, count=100))["rows"][0]
        self.assertEqual((row["capacity"], row["distinct"]), (str(10**20), 100))

    def test_preview_and_worker_revalidation(self):
        for change in ("position=1", "trim_in=0.2,trim_out=1.7", "letter='b'"):
            req = self.request()
            self.assertFalse((self.root / "no-write").exists())
            self.conn.execute(f"UPDATE candidates SET {change} WHERE slot_id=?", (self.slots[1],))
            self.conn.commit()
            self.submit(req, 409)
        self.conn.execute("UPDATE candidates SET letter='a' WHERE slot_id=?", (self.slots[1],))
        self.conn.commit()
        req = self.request()
        tid = self.submit(req)
        path = Path(self.plan().picks[0][0]["abs_path"])
        path.rename(path.with_suffix(".moved"))
        self.submit(req, 409)
        with patch.object(tasks, "_render") as render:
            tasks.run_task(tid)
            render.assert_not_called()
        t = self.task(tid)
        self.assertEqual(t["status"], "error")
        self.assertIn(selection.STALE, t["log"])
        self.assertFalse((self.root / "output" / f"task_{tid}").exists())
        path.with_suffix(".moved").rename(path)
        self.submit(self.request())
        req = self.request()
        self.conn.execute("DELETE FROM frameworks WHERE id=?", (self.fid,))
        self.conn.commit()
        self.submit(req, 409)

    def test_missing_packaging_and_stale_parameters(self):
        req = self.request()
        for change in (dict(count=10), dict(ratios=["1:1"]), dict(group_scope="all"),
                       dict(overflow_policy=selection.REPEAT), dict(selection_version=123),
                       dict(selection_seed="changed"), dict(allow_mixed_ratio=False)):
            self.submit({"items": [{**req["items"][0], **change}]}, 409)
        mark = self.conn.execute("INSERT INTO assets(name,path) VALUES ('水印','lost.png')").lastrowid
        song = self.conn.execute("INSERT INTO music(name,path) VALUES ('背景','lost.wav')").lastrowid
        self.conn.commit()
        for key in ("watermark", "cta"):
            self.submit({"items": [{**req["items"][0], key: {"asset_id": mark}}]}, 400)
        self.submit(dict(req, music=dict(enabled=True, track_ids=[song])), 400)
        self.submit(dict(req, output_dir="relative/path"), 400)
        self.submit(dict(req, output_dir=str(self.root / "valid-dir")))

    def test_failure_positions_and_subtitle_scope(self):
        item = dict(self.item, count=3)
        picked = self.plan(count=3).picks
        expected = {s["abs_path"] for row in picked for s in row}
        self.assertLess(len(expected), 11)
        for failures in ((2,), (1,2,3)):
            req = self.request(item)
            req["subtitle"] = {"gen":{"en":True}}
            tid = self.submit(req)
            paths = set()
            def transcribe(path):
                paths.add(str(path))
                if str(path) not in expected or len(failures) == 3:
                    raise ValueError("识别故障")
                return {"segments":[]}
            def render(segs, path, **kwargs):
                if (picked.index(segs) + 1) in failures:
                    raise RuntimeError("测试编码失败")
                return "copy"
            with (patch.object(tasks.asr, "transcribe_cached", transcribe),
                  patch.object(tasks, "_render", render), patch.object(tasks, "_verify_output"),
                  patch.object(tasks, "_make_cover", return_value=("", "")),
                  patch.object(tasks.utils, "duration", return_value=8)):
                tasks.run_task(tid)
            t = self.task(tid)
            self.assertEqual((t["failed"], t["done"]), (len(failures), 3))
            self.assertIn("第 2 条", t["log"])
            if len(failures) == 1:
                self.assertEqual(paths, expected)
                self.assertNotIn("识别故障", t["log"])
                self.assertEqual(t["status"], "partial")
                seqs = [json.loads(row[0])[0]["seq"] for row in self.conn.execute(
                    "SELECT segments FROM results WHERE task_id=? ORDER BY index_num",(tid,))]
                self.assertEqual(seqs, [1, 3])
            else:
                self.assertEqual(t["status"], "error")
                self.assertIn("识别故障", t["log"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
