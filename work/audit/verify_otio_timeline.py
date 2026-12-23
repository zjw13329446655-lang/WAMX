"""仅供异机执行的时间线契约用例，不打开素材和剪映。"""
from __future__ import annotations

import json
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from qcmix import otio_timeline as timeline  # noqa: E402


class References:
    def __init__(self):
        self.ids = {}

    def reference(self, source):
        mid = self.ids.setdefault(source["path"], str(uuid.uuid4()))
        return mid, "media/" + mid + Path(source["path"]).suffix


def media(name, kind="video"):
    return dict(kind=kind, duration=60, path="C:/private/" + name,
                width=720, height=1280, has_audio=kind != "image")


def sample(speed=1):
    clips, cursor = [], 0
    for key, left, right in (("A", 2, 5), ("B", 1, 5), ("A", 8, 10)):
        end = cursor + (right - left)
        clips.append(dict(role="main", source=media(key + ".mp4"),
                          start=cursor / speed, end=end / speed, fill="black",
                          trim_in=left, trim_out=right))
        cursor = end
    return dict(width=720, height=1280, ratio="9:16", duration=cursor / speed, speed=speed,
                mirror=False, zoom=1.0, zoom_y=1.0, clips=clips, color=None, audio_norm=False,
                watermark=None, subtitle_block=None, subtitle_style=None, cues=[],
                music=[], music_windows=[], warnings=[])


def music(role, name, start, end, left, right, loop=True):
    return dict(role=role, source=media(name + ".wav", "audio"), start=start, end=end,
                trim_in=left, trim_out=right, volume=0.12, speed=1, loop=loop, fade_in=0, fade_out=0)


def seconds(obj):
    return obj["value"] / obj["rate"]


class TimelineTest(unittest.TestCase):
    def convert(self, record):
        self.bundle = References()
        obj, self.warnings = timeline.build("测试 002", record, self.bundle)
        self.assertNotIn("private", json.dumps(obj))
        self.assertEqual(obj["name"], "测试 002")
        canvas = obj["metadata"]["jianying"]["canvas"]
        self.assertEqual((canvas["width"], canvas["height"]), (record["width"], record["height"]))
        return obj["tracks"]["children"]

    def test_aba(self):
        tracks = self.convert(sample())
        self.assertEqual(len(tracks), 1)
        self.assertEqual(len(self.bundle.ids), 2)
        a, b, c = tracks[0]["children"]
        self.assertEqual(a["media_reference"], c["media_reference"])
        self.assertNotEqual(a["media_reference"], b["media_reference"])
        self.assertEqual(seconds(a["media_reference"]["available_range"]["duration"]), 60)
        self.assertEqual([seconds(x["source_range"]["start_time"]) for x in [a, b, c]], [2, 1, 8])
        self.assertEqual([seconds(x["source_range"]["duration"]) for x in [a, b, c]], [3, 4, 2])

    def test_music(self):
        rec = sample()
        rec["music_windows"] = [[3, 7]]
        rec["music"] = [music("main", "bg", 0, 9, 2, 6), music("clip", "solo", 3, 7, 0, 2)]
        tracks = self.convert(rec)
        self.assertEqual([t["kind"] for t in tracks], ["Video", "Audio", "Audio"])
        main, solo = tracks[1]["children"], tracks[2]["children"]
        self.assertEqual([seconds(c["source_range"]["duration"]) for c in main], [3, 4, 1, 1])
        self.assertEqual(main[1]["OTIO_SCHEMA"], "Gap.1")
        self.assertEqual(seconds(main[2]["source_range"]["start_time"]), 5)
        self.assertEqual([seconds(c["source_range"]["duration"]) for c in solo], [3, 2, 2])
        rec["music_windows"] = [[0, 9]]
        self.assertEqual(len(self.convert(rec)), 2)
        self.assertNotIn("C:/private/bg.wav", self.bundle.ids)

    def test_missing_or_overlapping_ranges(self):
        rec = sample()
        rec["clips"][1]["start"] = 1
        with self.assertRaises(ValueError):
            self.convert(rec)
        rec = sample()
        rec["clips"][1]["trim_in"] = -1
        with self.assertRaises(ValueError):
            self.convert(rec)

    def test_speed_mirror_crop_and_still(self):
        rec = sample(speed=2)
        rec.update(mirror=True, zoom=1.05, zoom_y=1.05)
        rec["clips"][1]["source"].update(width=1280, height=720)
        rec["clips"][1]["fill"] = "crop"
        rec["clips"].append(dict(role="cta", source=media("last.png", "image"),
                                 start=4.5, end=6, fill="black", trim_in=0, trim_out=3))
        rec["duration"] = 6
        wm = media("last.png", "image")
        rec["watermark"] = dict(source=wm, x=0, y=0, width=72, height=128, opacity=0.5)
        video, overlay = self.convert(rec)
        self.assertEqual(len(self.bundle.ids), 3)
        b, still = video["children"][1], video["children"][-1]
        opts = b["metadata"]["jianying"]
        self.assertEqual(seconds(b["source_range"]["duration"]) / opts["speed"], 2)
        self.assertTrue(opts["clip"]["flip"]["horizontal"])
        self.assertGreater(opts["crop"]["left"], 0)
        self.assertNotIn("speed", still["metadata"]["jianying"])
        self.assertEqual(seconds(still["source_range"]["duration"]), 1.5)
        self.assertEqual(seconds(overlay["children"][0]["source_range"]["duration"]), 6)
        self.assertTrue(any("混合" in w and "50%" in w for w in self.warnings))

    def test_volume_curve_after_loop(self):
        rec = sample()
        rec["music"] = [dict(music("main", "bg", 0, 9, 0, 4), fade_in=1.0, fade_out=1.5)]
        track = self.convert(rec)[1]
        clips = track["children"]
        for clip in clips:
            edit = clip["metadata"]["jianying"]
            points = edit["keyframes"]["volume"]
            times = [p["time_us"] for p in points]
            self.assertEqual(sorted(set(times)), times)
            self.assertLess(times[-1], clip["source_range"]["duration"]["value"])
        self.assertAlmostEqual(clips[-1]["metadata"]["jianying"]["keyframes"]["volume"][0]["value"], .08)

    def test_portrait_caption_size_and_position(self):
        for width, height, factor in [(360, 640, 1), (1080, 1920, 1), (640, 360, .5), (720, 720, .5)]:
            for size in (14, 16, 20):
                rec = sample()
                rec.update(width=width, height=height,
                           ratio="9:16" if width < height else "16:9" if width > height else "1:1")
                rec["subtitle_style"] = dict(font_size=size, margin_v=24, play_res_y=288)
                rec["cues"] = [dict(start=0, end=2, text="第一行\n第二行")]
                clip = self.convert(rec)[1]["children"][0]
                metadata = clip["media_reference"]["metadata"]["jianying"]
                self.assertEqual(metadata["font_size"], size * factor)
                self.assertAlmostEqual(clip["metadata"]["jianying"]["clip"]["transform"]["y"],
                                       2 * (24 + size) / 288 - 1)

    def test_editable_text_uses_output_time(self):
        rec = sample(speed=2)
        rec["subtitle_style"] = dict(font_size=16, margin_v=80, bg="semi", stroke=True)
        rec["cues"] = [dict(start=1, end=2, text="第一句\n换行"),
                       dict(start=1.8, end=3, text="重叠"),
                       dict(start=3, end=4.5001, text="结尾")]
        video, first, second = self.convert(rec)
        self.assertEqual(first["kind"], "Video")
        gap, clip, gap2, last = first["children"]
        self.assertEqual(gap["OTIO_SCHEMA"], "Gap.1")
        self.assertEqual(seconds(gap["source_range"]["duration"]), 1)
        self.assertEqual(seconds(clip["source_range"]["duration"]), 1)
        self.assertEqual(seconds(gap2["source_range"]["duration"]), 1)
        self.assertEqual(seconds(last["source_range"]["duration"]), 1.5)
        ref = clip["media_reference"]
        self.assertEqual(ref["OTIO_SCHEMA"], "MissingReference.1")
        self.assertNotIn("target_url", ref)
        text = ref["metadata"]["jianying"]
        self.assertEqual(text["text"], "第一句\n换行")
        self.assertTrue(text["background"]["enabled"])
        self.assertNotIn("font", text)
        self.assertNotIn("speed", clip["metadata"]["jianying"])
        self.assertEqual(seconds(second["children"][0]["source_range"]["duration"]), 1.8)
        self.assertTrue(any("重叠" in w for w in self.warnings))


if __name__ == "__main__":
    unittest.main()
