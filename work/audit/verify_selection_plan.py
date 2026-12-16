"""一期选片。独立临时库、真实 HTTP 处理和 SQLite，控制入队和渲染故障。
真实文件编码、流与画面另见 verify_selection_render.py。
"""
from __future__ import annotations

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

TMP = tempfile.TemporaryDirectory(prefix="wamx-selection-plan-")
ROOT = Path(TMP.name)
os.environ.update(QCMIX_DATA_ROOT=str(ROOT), QCMIX_LIBRARY_DIR=str(ROOT / "library"),
                  QCMIX_OUTPUT_DIR=str(ROOT / "output"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from qcmix import api, db, selection, tasks  # noqa: E402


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
        db.init_db()
        cls.client = TestClient(api.app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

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
            path = ROOT / f"clip-{self.conn.total_changes}-{slot}"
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
                                                          "output_dir": str(ROOT / "no-write")})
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
        self.assertEqual(self.plan(group_scope="all").summary["capacity"], 36)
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
        self.assertEqual(self.plan(group_scope="all").summary["capacity"], 108)
        self.assertEqual(self.plan().summary["capacity"], 72)
        cycle = self.plan(swap_mode="cycle")
        self.assertEqual(cycle.picks[0][0]["id"], self.plan(swap_mode="fixed").picks[0][0]["id"])
        self.assertNotEqual(cycle.picks[0][0]["id"], cycle.picks[1][0]["id"])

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
            self.assertFalse((ROOT / "no-write").exists())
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
        self.assertFalse((ROOT / "output" / f"task_{tid}").exists())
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
        self.submit(dict(req, output_dir=str(ROOT / "valid-dir")))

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
    try:
        unittest.main(verbosity=2)
    finally:
        TMP.cleanup()
