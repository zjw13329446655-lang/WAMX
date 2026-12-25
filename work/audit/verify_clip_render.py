"""0.9.12 T13–16。隔离库中验证同源连续取段、出片、回看、剪映归集和队列复检。

使用项目样片与临时音频测试信号。只生成并校验工程文件，不派发到系统。
"""
from __future__ import annotations

import gc
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
with patch.dict(os.environ, WAMX_JY_SESSION=""):
    from qcmix import api, asr, db, edit_record, library, media_paths, music, selection, tasks, utils


class ClipRenderTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix="wamx-clip-render-"))
        self.addCleanup(gc.collect)
        self.root = root = Path(temp).resolve()
        lib = root / "library"
        self.enterContext(patch.multiple(
            db, DATA_ROOT=root, LIBRARY_ROOT=lib, DB_PATH=lib / "library.db",
            THUMB_DIR=lib / ".thumbs", CLIP_DIR=lib / ".segments",
            COVER_DIR=lib / ".covers", ASSET_DIR=lib / "assets",
            MUSIC_DIR=lib / "music", UPLOAD_DIR=lib / "media", BACKUP_DIR=lib / "backups",
        ))
        self.enterContext(patch.dict(os.environ, QCMIX_DATA_ROOT=str(root),
                                    QCMIX_LIBRARY_DIR=str(lib), QCMIX_OUTPUT_DIR=str(root / "output")))
        for module in (api, asr, utils):
            self.enterContext(patch.object(module, "DATA_ROOT", root))
        self.enterContext(patch.object(tasks, "OUTPUT_ROOT", root / "output"))
        self.enterContext(patch.object(tasks, "enqueue"))
        db.init_db()
        self.client = self.enterContext(TestClient(api.app))
        self.conn = c = self.enterContext(closing(db.connect()))
        folder = root / "样片目录"
        folder.mkdir()
        self.path = folder / "自动拆条子文件.mp4"
        shutil.copyfile(ROOT / "samples/sample_source.mp4", self.path)
        original = root / "母片.mp4"
        shutil.copyfile(self.path, original)
        parent = library.import_file(c, original, make_thumb_img=False)
        self.source = library.import_file(c, self.path, parent_id=parent, tc_start=90, tc_end=108.042,
                                          kind="clip", make_thumb_img=False)
        fid = c.execute("INSERT INTO frameworks(name) VALUES('同源裁剪')").lastrowid
        self.slots = [c.execute(
            "INSERT INTO slots(framework_id,name,position) VALUES(?,?,?)", (fid, f"镜头{i}", i),
        ).lastrowid for i in range(2)]
        self.cid = c.execute(
            "INSERT INTO candidates(slot_id,media_id,letter,position) VALUES(?,?,'a',2)",
            (self.slots[0], self.source),
        ).lastrowid
        c.commit()
        self.item = dict(framework_id=fid, ratios=["9:16"], group_scope="all", count=1,
                         swap_mode="unique", selection_seed="既有序列", name_tpl="同源-{序号}",
                         name_rules=[dict(candidate_ids=[self.cid], text="开场")])
        self.x = self.post("/api/clips", dict(
            media_id=self.source, start="1.23", end="4.56", candidate_id=self.cid,
            slot_id=self.slots[0], expected=dict(media_id=self.source, position=2,
                                                letter="a", trim_in=None, trim_out=None),
        ))["media_id"]
        self.y = self.post("/api/clips", dict(
            media_id=self.source, start="6.20", end="9.80", letter="b", slot_id=self.slots[1],
        ))["media_id"]
        self.assertEqual(tuple(c.execute(
            "SELECT media_id,position,letter,trim_in,trim_out FROM candidates WHERE id=?", (self.cid,),
        ).fetchone()), (self.x, 2, "a", None, None))

    def post(self, url, body):
        response = self.client.post(url, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["data"]

    def submit(self, **options):
        body = dict(items=[dict(self.item)], **options)
        preview = self.post("/api/tasks/preview", body)
        selected = preview["rows"][0]["preview"][0]["segments"]
        self.assertEqual([(s["media_id"], s["source_id"], s["start"], s["end"]) for s in selected],
                         [(self.x, self.source, 1.23, 4.56), (self.y, self.source, 6.2, 9.8)])
        body["items"][0].update(preview["items"][0])
        return self.post("/api/tasks", body)["id"]

    def run_task(self, tid):
        tasks.run_task(tid)
        return self.conn.execute("SELECT status,log FROM tasks WHERE id=?", (tid,)).fetchone()

    def test_mapping(self):
        # 同源多次使用，两个片段分别配测试音。片头和片尾也采用引用片段。
        intro, outro = [self.post("/api/clips", dict(
            media_id=self.source, start=start, end=start + .5,
        ))["media_id"] for start in (10, 12)]
        self.item.update(vary=dict(speed="std", intro=intro, outro=outro))
        tracks = []
        for hz in (1200, 1600):
            path = self.root / f"{hz}.wav"
            utils.run([utils.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       f"sine=frequency={hz}:duration=9", str(path)])
            tracks.append(music.save_music(self.conn, path.name, path.read_bytes())["id"])
        self.conn.commit()
        bgm = dict(enabled=True, track_ids=[tracks[0]], volume=.18, fade_in=0, fade_out=0,
                   clips=[dict(media_id=mid, track_ids=[track]) for mid, track in zip((self.x, self.y), tracks)])
        tid = self.submit(music=bgm, subtitle=dict(gen=dict(en=True, size="l")))
        asr._write_cache(asr._cache_dir() / f"{asr._cache_key(self.path)}.json", {
            "text": "测试", "segments": [
                dict(start=1, end=2.23, text="第一段"), dict(start=5, end=6, text="未采用"),
                dict(start=6.2, end=7.2, text="第二段"),
            ],
        })
        with (patch.dict(tasks.SPEED_LEVELS, std=[1.04]),
              patch.object(asr, "transcribe_cached", wraps=asr.transcribe_cached) as cached,
              patch.object(asr, "transcribe_media", side_effect=AssertionError("不应重新识别")) as model):
            status, log = self.run_task(tid)
            self.assertEqual(status, "done", log)
            cached.assert_called_once_with(self.path)
            model.assert_not_called()
        result = self.conn.execute("SELECT * FROM results WHERE task_id=?", (tid,)).fetchone()
        self.assertIn("开场", result["name"])
        edit = edit_record.load(self.conn, result)
        spans = [(10, 10.5), (1.23, 4.56), (6.2, 9.8), (12, 12.5)]
        self.assertEqual([(c["trim_in"], c["trim_out"]) for c in edit["clips"]], spans)
        self.assertEqual([c["media_id"] for c in edit["clips"]], [intro, self.x, self.y, outro])
        for clip in edit["clips"]:
            self.assertEqual(clip["source"]["media_id"], self.source)
            self.assertEqual(clip["source"]["tc_start"], 90)
            self.assertAlmostEqual(clip["source"]["duration"], utils.duration(self.path), delta=.0005)
        self.assertEqual([m["source"]["track_id"] for m in edit["music"] if m["role"] == "clip"], tracks)
        self.assertEqual([cue["text"] for cue in edit["cues"]], ["第一段", "第二段"])
        shown = self.client.get(f"/api/tasks/{tid}/results").json()["data"][0]["segments"]
        self.assertNotIn("abs_path", json.dumps(shown))
        for seg, cue, start, end in zip(shown, edit["cues"], (.5, 3.83), (3.83, 7.43), strict=True):
            self.assertAlmostEqual(seg["timeline_start"], start/1.04)
            self.assertAlmostEqual(seg["timeline_end"], end/1.04)
            self.assertAlmostEqual(cue["start"], start/1.04, places=3)
        with av.open(result["abs_path"]) as movie:
            rate = movie.streams.audio[0].rate
            sound = np.concatenate([f.to_ndarray()[0] for f in movie.decode(audio=0)])
        for seg, hz in zip(shown, (1200, 1600)):
            start = int((seg["timeline_start"] + .5) * rate)
            waveform = sound[start:start + rate]
            energy = np.abs(np.fft.rfft(waveform)) / rate
            self.assertGreater(energy[hz], .001)
            self.assertGreater(energy[hz], energy[2800 - hz] * 3)
        with av.open(result["abs_path"]) as movie:
            pixels = []
            for f in movie.decode(video=0):
                if len(pixels) < 2 and f.time >= shown[len(pixels)]["timeline_start"] + .25:
                    pixels.append(f.to_image().getpixel((15, 20)))
            self.assertEqual([int(np.argmax(p)) for p in pixels], [0, 1])
        bundle, content = api.jianying._prepare(tid, api.jianying.Item(id=result["id"]))
        output = self.root / "归集.otioz"
        bundle.write(content, output, lambda: False)
        with zipfile.ZipFile(output) as z:
            self.assertIsNone(z.testzip())
            videos = [z.read(n) for n in z.namelist() if n.endswith(".mp4")]
            self.assertEqual(videos, [self.path.read_bytes()])
            main = json.loads(z.read("content.otio"))["tracks"]["children"][0]["children"]
            for clip, (a, b) in zip(main, spans, strict=True):
                self.assertEqual(clip["source_range"]["start_time"]["value"], round(a * 1e6))
                self.assertEqual(clip["source_range"]["duration"]["value"], round((b-a) * 1e6))
        print("同源子文件 | 区间", spans, "主轨起点", [s["timeline_start"] for s in shown],
              "字幕", edit["cues"], "画面 RGB", pixels, "实测配乐 Hz", [1200, 1600],
              "归集完整源数量", len(videos))
        if target := os.environ.get("WAMX_CLIP_ARTIFACTS"):
            folder = Path(target)
            folder.mkdir(parents=True, exist_ok=True)
            # 保存时间线和探测，不附原片或真实目录。
            (folder / "content.otio").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
            probe = utils.probe(Path(result["abs_path"]))
            probe["format"].pop("filename", None)
            evidence = dict(segments=shown, cues=edit["cues"], speed=edit["speed"],
                            roles=[c["role"] for c in edit["clips"]], spans=spans, probe=probe,
                            sampled_rgb=pixels, frequencies=[1200, 1600], packed_videos=len(videos))
            (folder / "clip-result.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8",
            )
        before = self.conn.execute("SELECT payload FROM result_edits WHERE result_id=?", (result["id"],)).fetchone()[0]
        self.conn.execute("UPDATE candidates SET media_id=? WHERE id=?", (self.y, self.cid))
        self.assertEqual(self.conn.execute("SELECT payload FROM result_edits WHERE result_id=?",
                                          (result["id"],)).fetchone()[0], before)
        self.assertEqual(edit_record.load(self.conn, result)["clips"][1]["media_id"], self.x)
        self.path.rename(self.root / "移走原片.mp4")
        with self.assertRaisesRegex(ValueError, "原文件"):
            edit_record.load(self.conn, result)
        self.conn.execute("DELETE FROM result_edits WHERE result_id=?", (result["id"],))
        self.assertTrue(all(s["timeline_start"] is None for s in
                            edit_record.result_segments(self.conn, result["id"], json.loads(result["segments"]))))

    def test_queue(self):
        tid = self.submit()
        queued = json.loads(self.conn.execute("SELECT config FROM tasks WHERE id=?", (tid,)).fetchone()[0])
        self.assertEqual(list(queued[0]["_queued_sources"]), [str(self.source)])
        self.path.parent.rename(self.root / "同级改名")
        media_paths.check(self.conn)
        self.conn.commit()
        with patch.object(asr, "transcribe_cached") as unused:
            status, log = self.run_task(tid)
            self.assertEqual(status, "done", log)
            unused.assert_not_called()
        tid = self.submit()
        self.conn.execute("UPDATE candidates SET letter='c' WHERE id=?", (self.cid,))
        self.conn.commit()
        status, log = self.run_task(tid)
        self.assertEqual(status, "error", log)
        self.assertIn(selection.STALE, log)
        tid = self.submit()
        checked = tasks._checked_plan

        def change_after_freeze(conn, config):
            plan = checked(conn, config)
            conn.execute("UPDATE candidates SET media_id=? WHERE id=?", (self.source, self.cid))
            return plan

        with patch.object(tasks, "_checked_plan", change_after_freeze), patch.object(tasks, "_render") as render:
            status, log = self.run_task(tid)
        render.assert_not_called()
        self.assertIn("重新检查", log)

    def test_upgrade_fills_source_proof(self):
        # 旧库异步补齐摘要只增加证据，不得让同一文件被判为换片。
        source = media_paths.stored(self.conn, self.source)
        old = dict(source)
        old.pop("sha256")
        media_paths.remember(self.conn, self.source, old)
        self.conn.commit()
        tid = self.submit()
        queued = json.loads(self.conn.execute("SELECT config FROM tasks WHERE id=?", (tid,)).fetchone()[0])
        media_paths.remember(self.conn, self.source, source)
        self.conn.commit()
        plan = tasks._checked_plan(self.conn, queued)
        self.assertFalse(tasks._changed_inputs(self.conn, plan.entries[0].picks[0]))

    def test_external_replacement_before_publish(self):
        tid = self.submit()
        verify = tasks._verify_output

        def replace_file(*args, **kwargs):
            verify(*args, **kwargs)
            # 在本次临时副本上换成相同大小和时间、不同文件 ID 的内容。
            other = self.root / "替换物.mp4"
            shutil.copy2(self.path, other)
            other.replace(self.path)

        with patch.object(tasks, "_verify_output", replace_file):
            status, log = self.run_task(tid)
        self.assertEqual(status, "error", log)
        self.assertIn("原片已变化", log)
        self.assertFalse(self.conn.execute("SELECT * FROM results WHERE task_id=?", (tid,)).fetchall())
        self.assertFalse(list((self.root / "output").rglob("*.mp4")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
