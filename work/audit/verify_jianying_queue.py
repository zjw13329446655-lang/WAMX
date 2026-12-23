"""异机可选的剪映队列验收。隔离 SQLite 和数据根，使用内存 HTTP 客户端。

同一线程分步驱动真实队列。时间线、媒体归集和桌面调用均为替身，
临时目录中仅写占位字节，不创建真实工程、不打开文件夹或发起系统导入。
"""
from __future__ import annotations

import gc
import queue
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from qcmix import jianying as jy  # noqa: E402

ESTIMATE = 8192
PLACEHOLDER = b"mock bytes only"
SESSION = "ui-shell-test-session"
HEADER = {"X-Wamx-Jy-Session": SESSION}
FIVE = [1003, 1017, 1035, 1068, 1092]


class StepQueue(queue.Queue):
    def get(self):
        return super().get(block=False)


class QueueTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix="wamx-jy-"))
        # 在 Windows 清理临时目录前释放 SQLite 的循环引用和文件句柄。
        self.addCleanup(gc.collect)
        self.root = Path(temp).resolve()
        self.out = self.root / "jianying"
        self.enterContext(patch.multiple(
            jy, DATA_ROOT=self.root, ROOT=self.out, _previews={}, _jobs={}, _queue=StepQueue(),
            _SESSION=SESSION, _worker=Mock(**{"is_alive.return_value": True}),
        ))
        self.enterContext(patch.multiple(
            jy.db, LIBRARY_ROOT=self.root, DB_PATH=self.root / "library.db",
        ))
        self.rows = [(1000 + n, 41, n, f"样片 {n:03d} %#", "done") for n in range(1, 101)]
        self.rows.extend([
            (2001, 42, 1, "另一任务", "done"), (2002, 41, 102, "未完成", "pending"),
            (2003, 41, 103, "../越界", "done"), (2004, 41, 104, "不可用", "done"),
        ])
        with closing(jy.db.connect()) as db:
            db.executescript(jy.db.SCHEMA)
            db.executemany(
                "INSERT INTO results(id,task_id,index_num,name,status,abs_path) VALUES(?,?,?,?,?,'')",
                self.rows,
            )
            db.commit()
        self.disk = self.enterContext(patch.object(jy.shutil, "disk_usage"))
        self.disk.return_value.free = ESTIMATE * 200
        self.launch = self.enterContext(patch.object(jy.subprocess, "Popen"))
        self.load = self.enterContext(patch.object(jy.edit_record, "load", side_effect=self.record))
        self.enterContext(patch.object(
            jy.otio_timeline, "build", side_effect=lambda name, record, bundle: (record, ["核对字幕"]),
        ))
        bundle = self.enterContext(patch.object(jy.otioz, "Bundle"))
        bundle.return_value.estimate.return_value = ESTIMATE
        bundle.return_value.write.side_effect = self.write
        self.written = []
        self.cancel_during_write = None
        self.cancel_after_write = None
        self.observed_states = []
        app = FastAPI()
        app.include_router(jy.router)
        self.http = TestClient(app)
        self.addCleanup(self.http.close)

    @staticmethod
    def record(conn, result):
        if result["id"] == 2004:
            raise ValueError("主轨失效")
        return {"rid": result["id"]}

    def write(self, content, dest, cancelled):
        rid = content["rid"]
        job_id = dest.parent.parent.name
        if rid == self.cancel_during_write:
            self.observed_states.append(jy._jobs[job_id].items[rid].state)
            jy.cancel(job_id, rid)
            self.observed_states.append(cancelled())
            raise InterruptedError
        self.assertFalse(cancelled())
        with dest.open("xb") as handle:
            handle.write(PLACEHOLDER)
        self.written.append(rid)
        if rid == self.cancel_after_write:
            jy.cancel(job_id, rid)
            self.observed_states.append(jy._jobs[job_id].items[rid].state)

    def drain(self):
        # _run 处理完所有已提交批次，下一次 get() 抛出 Empty 结束这一次驱动。
        with self.assertRaises(queue.Empty):
            jy._run()
        self.assertEqual(jy._queue.unfinished_tasks, 0)

    def post(self, path, body=None, *, code=200, headers=None):
        res = self.http.post(path, json=body, headers=headers)
        self.assertEqual(res.status_code, code, res.text)
        if code == 200:
            self.assertTrue(res.json()["ok"])
            return res.json()["data"]

    def preview(self, ids, tid=41):
        return self.post(f"/api/tasks/{tid}/jianying/preview", {"ids": ids})

    def start(self, ids, token, tid=41, code=200):
        return self.post(f"/api/tasks/{tid}/jianying/start", {"ids": ids, "token": token}, code=code)

    def begin(self, ids):
        token = self.preview(ids)["token"]
        return self.start(ids, token)["job_id"]

    def items(self, job):
        res = self.http.get(f"/api/jianying/{job}")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["data"]["items"]

    def test_explicit_ids_required(self):
        for body, expected in [({}, 422), ({"ids": []}, 400), ({"ids": [True]}, 422),
                               ({"ids": ["1003"]}, 422), ({"ids": list(range(101))}, 400)]:
            self.post("/api/tasks/41/jianying/preview", body, code=expected)
        self.post("/api/tasks/41/jianying/start", {"ids": FIVE}, code=422)
        self.start([], "unknown", code=400)
        self.assertEqual(self.http.get("/api/jianying/no-such-job").status_code, 404)
        self.load.assert_not_called()
        self.assertFalse(self.out.exists())
        self.assertTrue(jy._queue.empty())

    def test_100_choose_5_order_duplicate_and_idempotency(self):
        ids = FIVE + [FIVE[1], FIVE[0]]
        check = self.preview(ids)
        self.assertEqual([i["id"] for i in check["items"]], FIVE)
        self.assertEqual(check["total_bytes"], ESTIMATE * 5)
        self.assertEqual(check["items"][0]["warnings"], ["核对字幕"])
        self.assertFalse(self.out.exists())
        token = check["token"]
        self.start(FIVE[::-1], token, code=409)
        self.start(FIVE, token, tid=42, code=409)
        job = self.start(ids, token)["job_id"]
        self.assertRegex(job, r"^[0-9a-f]{32}$")
        self.assertEqual(self.start(ids, token)["job_id"], job)
        self.start(FIVE, self.preview(FIVE)["token"], code=409)
        self.assertEqual(jy._queue.qsize(), 1)
        self.assertTrue(all(i["state"] == "queued" for i in self.items(job)))
        self.drain()
        self.assertEqual(self.written, FIVE)
        for item in self.items(job):
            self.assertEqual(item["state"], "ready")
            self.assertEqual(item["bytes"], len(PLACEHOLDER))
            self.assertEqual(Path(item["path"]), self.out / job / str(item["id"]) / (item["name"] + ".otioz"))
        self.assertEqual(len(list(self.out.rglob("*.otioz"))), 5)
        self.launch.assert_not_called()

    def test_partial_foreign_missing_invalid_and_unavailable(self):
        bad = [2001, 2002, 2003, 2004, 2145, 0, -5, 2**63]
        self.start(bad, self.preview(bad)["token"], code=400)
        ids = [1007, *bad, 1002]
        data = self.preview(ids)
        self.assertEqual(data["total_bytes"], ESTIMATE * 2)
        self.assertEqual([i["id"] for i in data["items"] if i["error"]], bad)
        self.assertFalse(data["items"][1]["name"])  # 不能透露另一任务的成片名。
        job = self.start(ids, data["token"])["job_id"]
        self.drain()
        self.assertEqual(self.written, [1007, 1002])
        self.assertEqual([i["id"] for i in self.items(job) if i["state"] == "failed"], bad)

    def test_foreign_busy_item_does_not_block_valid_items(self):
        other = self.preview([2001], tid=42)
        self.start([2001], other["token"], tid=42)
        job = self.begin([2001, 1003])
        self.drain()
        self.assertEqual(self.written, [2001, 1003])
        self.assertEqual([i["state"] for i in self.items(job)], ["failed", "ready"])

    def test_expiry_space_and_rename_after_preview(self):
        ids = [1005, 1009]
        token = self.preview(ids)["token"]
        jy._previews[token].created -= 1801
        self.start(ids, token, code=409)
        token = self.preview(ids)["token"]
        self.disk.return_value.free = ESTIMATE
        self.start(ids, token, code=409)
        self.assertTrue(jy._queue.empty())
        job = self.begin([1002])
        self.disk.return_value.free = 1
        self.drain()
        self.assertEqual(self.items(job)[0]["state"], "failed")
        self.disk.return_value.free = ESTIMATE * 4
        job = self.begin(ids)
        with closing(jy.db.connect()) as db:
            db.execute("UPDATE results SET name='新名称' WHERE id=1005")
            db.commit()
        self.drain()
        self.assertEqual([i["state"] for i in self.items(job)], ["failed", "ready"])
        self.assertEqual(self.written, [1009])
        self.assertEqual(self.preview([1005])["items"][0]["name"], "新名称")

    def test_cancel_before_during_and_after_packing(self):
        job = self.begin([1005, 1008, 1010, 1012])
        base = f"/api/jianying/{job}"
        self.post(base + "/1008/cancel")
        self.cancel_during_write = 1005
        self.cancel_after_write = 1012
        self.drain()
        self.assertEqual(self.written, [1010, 1012])
        self.assertEqual(self.observed_states, ["packing", True, "packing"])
        self.post(base + "/1010/cancel")
        self.assertEqual([i["state"] for i in self.items(job)], ["cancelled"] * 4)
        for row in self.items(job)[2:]:
            self.assertEqual(Path(row["path"]).read_bytes(), PLACEHOLDER)
        for rid in (1005, 1008, 1010, 1012):
            self.post(f"{base}/{rid}/claim", {"retry": True}, headers=HEADER, code=409)
        self.post(base + "/1013/open", code=404)
        self.launch.assert_not_called()

    def test_session_claim_ack_manual_retry_and_ambiguous_timeout(self):
        job = self.begin([1041])
        base = f"/api/jianying/{job}/1041/"
        self.post(base + "claim", {"retry": False}, headers=HEADER, code=409)
        self.drain()
        for key in (None, {"X-Wamx-Jy-Session": "wrong"}):
            self.post(base + "claim", {"retry": False}, headers=key, code=403)
        with patch.object(jy, "_SESSION", ""):
            self.post(base + "claim", {"retry": False}, headers=HEADER, code=403)
        self.post(base + "claim", {"retry": 1}, headers=HEADER, code=422)
        data = self.post(base + "claim", {"retry": False}, headers=HEADER)
        self.assertEqual(data, {"path": self.items(job)[0]["path"], "bytes": len(PLACEHOLDER)})
        self.assertEqual(self.items(job)[0]["state"], "dispatching")
        self.post(base + "cancel", code=409)
        self.post(base + "finish", {"sent": True}, code=403)
        self.post(base + "claim", {"retry": True}, headers=HEADER, code=409)
        self.post(base + "finish", {"sent": False}, headers=HEADER)
        self.assertEqual(self.items(job)[0]["state"], "ready")
        self.assertTrue(self.items(job)[0]["error"])
        self.post(base + "claim", {"retry": False}, headers=HEADER, code=409)
        self.post(base + "claim", {"retry": True}, headers=HEADER)
        self.post(base + "finish", {"sent": True}, headers=HEADER)
        self.assertEqual(self.items(job)[0]["state"], "sent")
        self.post(base + "cancel", code=409)
        self.post(base + "claim", {"retry": False}, headers=HEADER, code=409)
        self.post(base + "claim", {"retry": True}, headers=HEADER)
        jy._jobs[job].items[1041].claimed_at -= 61
        self.assertTrue(self.items(job)[0]["error"])
        self.post(base + "claim", {"retry": False}, headers=HEADER, code=409)
        self.post(base + "finish", {"sent": True}, headers=HEADER, code=409)
        self.assertEqual(self.written, [1041])

    def test_open_and_dispatch_verify_existing_package(self):
        job = self.begin([1017])
        base = f"/api/jianying/{job}/1017/"
        self.drain()
        path = Path(self.items(job)[0]["path"])
        self.post(base + "open")
        self.assertEqual(self.launch.call_args.args[0][1:], [str(path.parent)])
        path.write_bytes(b"replaced")
        self.post(base + "open", code=409)
        self.post(base + "claim", {"retry": True}, headers=HEADER, code=409)
        self.assertEqual(self.launch.call_count, 1)

    def test_unpolled_dispatch_timeout_after_reload(self):
        ids = [1003]
        job = self.begin(ids)
        self.drain()
        base = f"/api/jianying/{job}/1003/"
        self.post(base + "claim", {"retry": False}, headers=HEADER)
        self.start(ids, self.preview(ids)["token"], code=409)
        # 重载后网页不知道旧 job_id，不能依赖继续读取旧队列来解除超时。
        item = jy._jobs[job].items[1003]
        item.claimed_at -= 61
        check = self.preview(ids)
        self.assertTrue(check["repeat"])
        self.assertEqual(item.state, "sent")
        self.assertIn("未收到系统回执", item.error)
        self.post(base + "claim", {"retry": False}, headers=HEADER, code=409)
        self.assertTrue(jy._queue.empty())
        self.assertEqual(self.written, ids)
        self.start(ids, check["token"])
        self.drain()
        self.assertEqual(self.written, ids * 2)

    def test_parallel_prechecks_reject_stale_confirmation(self):
        ids = [1003, 1004]
        stale = self.preview(ids)
        self.assertFalse(stale["repeat"])
        job = self.begin([1003])
        self.drain()
        base = f"/api/jianying/{job}/1003/"
        self.post(base + "claim", {"retry": False}, headers=HEADER)
        self.post(base + "finish", {"sent": True}, headers=HEADER)
        self.start(ids, stale["token"], code=409)
        self.assertTrue(self.preview(ids)["repeat"])
        self.assertFalse(self.preview([1004])["repeat"])
        self.assertFalse(self.preview([1003, 2001], tid=42)["repeat"])
        self.assertEqual(self.written, [1003])
        self.assertTrue(jy._queue.empty())

    def test_browser_repeat_requires_current_preview_even_after_first_repeat(self):
        ids = [1017]
        self.begin(ids)
        self.drain()
        first, second = self.preview(ids), self.preview(ids)
        self.assertTrue(first["repeat"])
        self.assertTrue(second["repeat"])
        again = self.start(ids, first["token"])["job_id"]
        self.drain()
        self.assertEqual(self.start(ids, first["token"])["job_id"], again)
        self.start(ids, second["token"], code=409)
        self.assertEqual(self.written, ids * 2)
        self.assertTrue(jy._queue.empty())
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
