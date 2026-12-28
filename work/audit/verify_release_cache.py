"""T04–T07。临时目录、内存传输和注入时钟，无外部请求或签发。"""
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import release_cache as cache


class Response(io.BytesIO):
    def __init__(self, data, code=200, tag='"old"', interval=None, error=None):
        super().__init__(data)
        self.status = code
        self.error = error
        self.headers = {"ETag": tag, "Content-Range": interval}

    def read(self, size):
        data = super().read(size)
        if not data and self.error:
            raise self.error
        return data


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.payload = b"local installer fixture"
        self.item = replace(cache.package("0.9.12", "installer"), size=len(self.payload),
                            sha256=hashlib.sha256(self.payload).hexdigest(), url="https://fixture.invalid/file")
        self.requests, self.delays = [], []

    def fetch(self, *answers, item=None, root=None, **kwargs):
        replies = iter(answers)

        def transport(request, timeout):
            self.requests.append(request)
            self.assertLessEqual(timeout, 60)
            answer = next(replies)
            if isinstance(answer, Exception):
                raise answer
            return answer

        def report(record):
            self.report = record
            print(json.dumps(dict(test=self.id(), production=False, **record), ensure_ascii=False), flush=True)

        return cache.fetch(item or self.item, root or self.root, open_url=transport, sleep=self.delays.append,
                           log=report, **kwargs)

    def test_T04_signed_history(self):
        items = [cache.package(f"0.9.{v}", kind, platform) for v in range(7, 14)
                 for platform in ("windows", "mac") for kind in ("program", "installer")]
        self.assertEqual(len({i.key for i in items}), 28)
        self.assertTrue(all(i.key.endswith(i.sha256) and i.url.startswith("https://") for i in items))
        self.assertEqual(sum(cache.package("0.9." + v).size for v in ("7", "10", "11", "12")) +
                         cache.package("0.9.12", "installer").size, 2307102556)
        with patch.dict(os.environ, {"WAMX_HISTORY_GENERATION": "2"}):
            self.assertIn("history-v2-", self.item.key)
        with self.assertRaises(ValueError):
            cache.package("0.9.7/../")
        pair = json.loads(cache.HISTORY.read_bytes())["0.9.12"]
        (self.root / "manifest.json.minisig").write_bytes(pair["signature"].encode())
        body = (json.dumps(pair["manifest"], ensure_ascii=False, indent=2) + "\n").encode()
        path = self.root / "manifest.json"
        path.write_bytes(body)
        self.assertEqual(cache.package("0.9.12", manifest=self.root), cache.package("0.9.12"))
        with self.assertRaises(ValueError):
            cache.package("0.9.13", manifest=self.root)
        with self.assertRaises(ValueError):
            cache.package("0.9.12", manifest=self.root, public_key="wrong")
        path.write_bytes(body + b" ")
        with self.assertRaises(ValueError):
            cache.package("0.9.12", manifest=self.root)

    def test_T04_cold_atomic(self):
        path = self.fetch(Response(self.payload))
        self.assertTrue(self.report["save"])
        self.assertEqual(self.report["bytes"], len(self.payload))
        self.assertEqual(list(path.parent.iterdir()), [path])
        cache.verify(self.item, path)

    def remote(self, payload, *, item=None, origin=None):
        item = item or replace(self.item, url=cache.package("0.9.12", "installer").url)
        reply = Response(payload)
        reply.geturl = lambda: origin or item.url
        with patch.object(cache, "package", return_value=item), \
                patch.object(cache.urllib.request, "build_opener") as build, \
                patch.object(cache, "fetch", wraps=cache.fetch) as fetch:
            transport = build.return_value.open
            transport.return_value = reply
            self.assertIsNone(cache.verify_remote(item))
            self.assertIsInstance(build.call_args.args[0], cache._NoRedirect)
            request, = transport.call_args.args
            self.assertEqual((request.get_method(), request.full_url), ("GET", item.url))
            self.assertEqual(request.get_header("Cache-control"), "no-cache")
            root = fetch.call_args.args[1]
            self.assertFalse(root.exists())
            return root

    def test_remote_fresh_download_only(self):
        self.assertNotEqual(self.remote(self.payload), self.remote(self.payload))
        item = cache.package("0.9.12", "installer")
        with patch.object(cache.urllib.request, "build_opener") as build:
            for bad in (replace(item, url=self.item.url), replace(item, sha256="0" * 64)):
                with self.assertRaisesRegex(ValueError, "签名历史"):
                    cache.verify_remote(bad)
            build.assert_not_called()

            def local_only(spec, root, **kwargs):
                kwargs["log"](dict(source="cache", ok=True, bytes=spec.size))
                return root / spec.key / spec.name

            with patch.object(cache, "fetch", side_effect=local_only), self.assertRaisesRegex(ValueError, "完整恢复"):
                cache.verify_remote(item)

    def test_remote_rejects_changed_origin_or_content(self):
        with self.assertRaisesRegex(ValueError, "来源改变"):
            self.remote(self.payload, origin=self.item.url)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.remote(self.payload[::-1])
        with self.assertRaisesRegex(ValueError, "超过清单长度"):
            self.remote(self.payload + b"!")
        with self.assertRaisesRegex(ValueError, "重定向"):
            cache._NoRedirect().redirect_request()

    def test_remote_program_checks_build_identity(self):
        item = cache.package("0.9.12", "program", "mac")
        for commit in (item.commit, "a" * 40):
            info = dict(version=item.version, build_commit=commit, dirty=False, build_platform="macos-arm64",
                        build_id=f"{item.version}+{commit[:12]}")
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as z:
                z.writestr("WAMX.app/Contents/Resources/server/BUILD-INFO.json", json.dumps(info))
            payload = buffer.getvalue()
            spec = replace(item, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            if commit == item.commit:
                self.remote(payload, item=spec)
            else:
                with self.assertRaisesRegex(ValueError, "来源不符"):
                    self.remote(payload, item=spec)

    def test_T05_another_runner(self):
        path = self.fetch(Response(self.payload))
        another = self.root / "other"
        (another / self.item.key).mkdir(parents=True)
        restored = another / self.item.key / self.item.name
        shutil.copyfile(path, restored)
        self.assertEqual(self.fetch(root=another), restored)
        self.assertFalse(self.report["save"])
        self.assertEqual((self.report["bytes"], len(self.requests)), (0, 1))

    def test_T06_refill_only_corrupt_item(self):
        path = self.fetch(Response(self.payload))
        other = replace(self.item, version="0.9.11")
        good = self.fetch(Response(self.payload), item=other)
        for corrupt in (b"", self.payload[:-1], self.payload[::-1]):
            path.write_bytes(corrupt)
            self.assertEqual(self.fetch(Response(self.payload)), path)
            self.assertTrue(self.report["warnings"])
            self.assertEqual(path.read_bytes(), self.payload)
            self.assertEqual(self.fetch(item=other), good)
        self.assertEqual(len(self.requests), 5)

    def test_T06_reject_bad_origin(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.fetch(Response(self.payload[::-1]))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(list((self.root / self.item.key).iterdir()), [])
        self.assertFalse(self.report["save"])
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("server/BUILD-INFO.json", '{"version": "0.9.11"}')
        invalid = replace(self.item, kind="program", size=len(data.getvalue()),
                          sha256=hashlib.sha256(data.getvalue()).hexdigest())
        with self.assertRaisesRegex(ValueError, "版本"):
            self.fetch(Response(data.getvalue()), item=invalid)

    def test_T07_range(self):
        end = len(self.payload) - 1
        path = self.fetch(Response(self.payload[:5], error=ConnectionResetError()),
                          Response(self.payload[5:], 206, interval=f"bytes 5-{end}/{end+1}"))
        self.assertEqual(self.requests[1].get_header("Range"), "bytes=5-")
        self.assertEqual(self.requests[1].get_header("If-range"), '"old"')
        self.assertEqual((self.report["bytes"], self.delays, path.read_bytes()), (end+1, [5], self.payload))

    def test_T07_changed_or_bad_range(self):
        for tag, interval in (('"changed"', f"bytes 5-{len(self.payload)-1}/{len(self.payload)}"),
                              ('"old"', "bytes 4-8/9")):
            path = self.fetch(Response(b"other", error=TimeoutError()),
                              Response(b"ignore", 206, tag=tag, interval=interval), Response(self.payload))
            self.assertIsNone(self.requests[-1].get_header("Range"))
            self.assertEqual(path.read_bytes(), self.payload)
            path.unlink()

    def test_T07_full_restart(self):
        for tag in ('"old"', 'W/"weak"'):
            path = self.fetch(Response(b"other", tag=tag), Response(self.payload, tag='"changed"'))
            expected = "bytes=5-" if tag == '"old"' else None
            self.assertEqual(self.requests[-1].get_header("Range"), expected)
            self.assertEqual(path.read_bytes(), self.payload)
            path.unlink()

    def test_T07_limit(self):
        with self.assertRaisesRegex(TimeoutError, "6 次"):
            self.fetch(*[TimeoutError() for _ in range(6)])
        self.assertEqual(self.delays, [5, 15, 30, 60, 120])
        self.assertFalse(self.report["save"])
        self.assertEqual(len(self.requests), 6)
        self.assertFalse((self.root / self.item.key / self.item.name).exists())

    def test_T07_service_limit_and_permanent_error(self):
        def http_error(code):
            return urllib.error.HTTPError(self.item.url, code, "", {"Retry-After": "17"}, None)
        with self.assertRaises(urllib.error.HTTPError):
            self.fetch(http_error(403))
        with self.assertRaises(TimeoutError):
            self.fetch(http_error(503), timeout=15)
        self.fetch(http_error(429), Response(self.payload))
        self.assertEqual(self.delays, [17])


if __name__ == "__main__":
    unittest.main(verbosity=2)
