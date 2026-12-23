"""交换包边界测试，使用临时目录和占位字节，不依赖剪映、FFmpeg 或真实素材。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from qcmix import edit_record, otioz  # noqa: E402


def timeline(*urls):
    children = [{"OTIO_SCHEMA": "Clip.1", "media_reference": {"target_url": url}} for url in urls]
    return {"OTIO_SCHEMA": "Timeline.1", "name": "小样",
            "tracks": {"OTIO_SCHEMA": "Stack.1",
                       "children": [{"OTIO_SCHEMA": "Track.1", "children": children}]}}


class BundleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wamx-otioz-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.dest = self.root / "中 文% #.otioz"
        self.source = self.root / "原始.mp4"
        self.source.write_bytes(b"full source")
        self.bundle = otioz.Bundle()

    def ref(self, path):
        return self.bundle.reference(dict(edit_record.identity(path), kind="video"))

    def test_reuse_same_file_only(self):
        other = self.root / "second" / self.source.name
        other.parent.mkdir()
        other.write_bytes(b"different")
        aid, a = self.ref(self.source)
        bid, b = self.ref(other)
        self.assertEqual(self.ref(self.source), (aid, a))
        self.assertNotEqual(aid, bid)
        content = timeline(a, b, a)
        estimate = self.bundle.estimate(content)
        self.bundle.write(content, self.dest, lambda: False)
        self.assertGreaterEqual(estimate, self.dest.stat().st_size)
        with zipfile.ZipFile(self.dest) as z:
            self.assertCountEqual(z.namelist(), ["content.otio", a, b])
            self.assertEqual(z.read(a), b"full source")
            self.assertEqual(z.read(b), b"different")
            self.assertEqual(json.loads(z.read("content.otio")), content)
            self.assertTrue(a.startswith("media/") and a.endswith(".mp4"))
            self.assertNotIn(str(self.root), json.dumps(content))
        with self.assertRaises(ValueError):
            self.bundle.write(content, self.dest, lambda: False)

    def test_bad_reference_or_unused_media(self):
        _, url = self.ref(self.source)
        for extra in ("../other.mp4", str(self.source), "media/../other.mp4", "https://example.org"):
            with self.assertRaises(ValueError):
                self.bundle.write(timeline(url, extra), self.dest, lambda: False)
        with self.assertRaises(ValueError):
            self.bundle.estimate(timeline())
        self.assertFalse(self.dest.exists())

    def test_cancel_and_source_changed(self):
        _, url = self.ref(self.source)
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            return calls >= 4

        with patch.object(otioz, "CHUNK", 3), self.assertRaises(InterruptedError):
            self.bundle.write(timeline(url), self.dest, cancelled)
        self.source.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.bundle.write(timeline(url), self.dest, lambda: False)
        self.assertFalse(self.dest.exists())
        self.assertEqual(list(self.root.glob("*.part")), [])

    def test_link_is_rejected(self):
        link = self.root / "link.mp4"
        try:
            link.symlink_to(self.source)
        except OSError:
            self.skipTest("系统不允许创建临时符号链接")
        with self.assertRaises(ValueError):
            self.ref(link)


if __name__ == "__main__":
    unittest.main()
