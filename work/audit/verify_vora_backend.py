"""Vora 官网适配离线验收。仅挂载独立路由，HTTPS 由内存夹具替代。"""
import gzip
import http.client
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from qcmix import vora  # noqa: E402

ORIGIN = "http://127.0.0.1:18765"
HEADERS = {"Origin": ORIGIN, "X-WAMX-Vora": "1"}
PAGE = "/api/vora/page"
DATA = "/api/vora/data"
RELEASES = "/agent/releases.json"
CUP = "/agent-media/vora-cup"
HTML = b"""<!doctype html><html><head><title>Site</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Demo" onload="this.media='all'">
<script type="module" crossorigin src="/assets/main-1.js"></script>
<link rel="modulepreload" href="/assets/preload.js">
<link rel="stylesheet" href="/assets/style-1.css">
</head><body><div id="root"></div></body></html>"""
MAIN = "/assets/main-1.js"
STYLE = "/assets/style-1.css"
PRELOAD = "/assets/preload.js"
VERSION = "X-WAMX-Vora-Revision"


class Reply(io.BytesIO):
    def __init__(self, body=b"", mime="text/html", status=200, **headers):
        super().__init__(body)
        self.status = status
        self.headers = http.client.HTTPMessage()
        self.headers["Content-Type"] = mime
        for name, value in headers.items():
            self.headers[name] = value
        self.getheader = self.headers.get


class VoraTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(vora.router)
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("禁止联网")))
        self.https = self.enterContext(patch("http.client.HTTPSConnection", side_effect=self.connect))
        self.requests = []
        self.answers = {}
        self.sent = {}
        self.enterContext(patch.object(vora, "_cache", {}))

    def connect(self, host, timeout):
        self.assertEqual(host, "vora.rightkey.studio")
        self.assertTrue(0 < timeout <= 30)
        conn = Mock()
        self.addCleanup(conn.close.assert_called_once)

        def request(method, path, body=None, headers=None):
            self.assertEqual(method, "GET")
            self.assertIsNone(body)
            self.assertEqual(headers["Accept-Encoding"], "gzip")
            self.assertLessEqual(headers.keys(), {"Accept-Encoding", "If-None-Match", "If-Modified-Since"})
            self.sent[path] = headers
            self.requests.append(path)
            answer = self.answers[path]
            if isinstance(answer, Exception):
                raise answer
            answer.seek(0)
            conn.getresponse.return_value = answer

        conn.request.side_effect = request
        return conn

    def post(self, url, **kwargs):
        return self.client.post(url, headers=HEADERS, **kwargs)

    def fixture(self):
        self.answers = {
            "/agent": Reply(gzip.compress(HTML), **{"Content-Encoding": "gzip"}),
            RELEASES: Reply(b'[{"version":"1"}]', "application/json", ETag='"v1"'),
            STYLE: Reply(b".demo{color:red}", "text/css", ETag='"style"'),
            MAIN: Reply(b"import './preload.js';", "application/javascript", ETag='W/"main"'),
            PRELOAD: Reply(b"export const value=1", "text/javascript",
                           **{"Last-Modified": "Tue, 29 Dec 2026 09:45:41 GMT"}),
        }

    def check_page(self, revision=None):
        headers = HEADERS if revision is None else {**HEADERS, VERSION: revision}
        reply = self.client.post(PAGE, headers=headers)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.headers["Cache-Control"], "no-store")
        data = reply.json()["data"]
        self.assertRegex(data["revision"], r"^[a-f0-9]{64}$")
        return data

    def test_fixed_origin_and_recursive_modules(self):
        self.fixture()
        self.client.headers.update({"Authorization": "fixture", "Cookie": "test=1"})
        self.answers[MAIN] = Reply(b"""
            import { value } from './preload.js';
            // import('./disabled.js')
            const preview = "import fs from 'node:fs'";
            const pattern = /('[^']*'?)/g;
            const load = () => import(/* async */ "/assets/player.js");
        """, "text/javascript")
        self.answers["/assets/player.js"] = Reply(b'export * from "./shared.js"', "text/javascript")
        self.answers["/assets/shared.js"] = Reply(b"import '/assets/preload.js'", "text/javascript")
        reply = self.post(PAGE + "?url=https://example.invalid/bad", json={"url": "file:///bad"})
        self.assertEqual(reply.status_code, 200)
        data = reply.json()["data"]
        self.assertEqual(set(data), {"revision", "root", "assets", "releases"})
        self.assertEqual(data["root"], "root")
        self.assertEqual(data["releases"], self.answers[RELEASES].getvalue().decode())
        self.assertEqual([name for name, _ in data["assets"]],
                         ["style-1.css", "preload.js", "shared.js", "player.js", "main-1.js"])
        self.assertEqual(self.requests[0], "/agent")
        self.assertCountEqual(self.requests, self.answers)

    def test_new_deployment_and_same_name_changes(self):
        self.fixture()
        previous = self.check_page()["revision"]
        for path, reply in ((MAIN, Reply(b"const x = 2", "application/javascript")),
                            (STYLE, Reply(b".demo{color:blue}", "text/css")),
                            (RELEASES, Reply(b'[{"version":"2"}]', "application/json"))):
            with self.subTest(path=path):
                self.answers[path] = reply
                data = self.check_page(previous)
                self.assertNotEqual(data["revision"], previous)
                previous = data["revision"]
        self.assertEqual(data["releases"], '[{"version":"2"}]')
        self.answers["/agent"] = Reply(HTML.replace(b"main-1.js", b"next_2.js").replace(b'"root"', b'"app-v2"'))
        del self.answers[MAIN]
        self.answers["/assets/next_2.js"] = Reply(b'import("./extra.js")', "text/javascript")
        self.answers["/assets/extra.js"] = Reply(b"export const ok = true", "text/javascript")
        data = self.check_page(previous)
        self.assertEqual(data["root"], "app-v2")
        self.assertNotEqual(data["revision"], previous)
        self.assertEqual([row[0] for row in data["assets"]][-2:], ["extra.js", "next_2.js"])
        self.assertNotIn(MAIN, vora._cache)

    def test_inline_css_and_same_site_build_paths(self):
        self.fixture()
        base = b"https://vora.rightkey.studio"
        content = (HTML.replace(b"<head>", b"<head><style>main{color:red}</style>")
                   .replace(b"</head>", b"<style>main{color:blue}</style></head>")
                   .replace(MAIN.encode(), base + MAIN.encode())
                   .replace(STYLE.encode(), b"./assets/site.new.min.css"))
        self.answers["/agent"] = Reply(content)
        self.answers["/assets/site.new.min.css"] = self.answers.pop(STYLE)
        self.answers[MAIN] = Reply(b'import "' + base + PRELOAD.encode() + b'"', "text/javascript")
        rows = self.check_page()["assets"]
        self.assertEqual([code for name, code in rows if name.endswith(".css")],
                         ["main{color:red}", ".demo{color:red}", "main{color:blue}"])
        self.assertCountEqual(self.requests, self.answers)
        self.answers["/agent"] = Reply(content.replace(base, base + b".example.invalid"))
        self.assertEqual(self.post(PAGE).status_code, 409)

    def test_download_statistics_do_not_reload_the_site(self):
        self.fixture()
        asset = dict(download_count=12, size=123, browser_download_url="https://example.invalid/v1.dmg")
        record = dict(tag_name="v1", assets=[asset])

        def update(revision=None):
            self.answers[RELEASES] = Reply(json.dumps([record]).encode(), "application/json")
            return self.check_page(revision)

        revision = update()["revision"]
        asset["download_count"] += 1
        self.assertEqual(update(revision), {"revision": revision})
        self.assertEqual(json.loads(update()["releases"]), [record])
        for target, field, value in ((record, "tag_name", "v2"), (asset, "size", 456),
                                     (asset, "browser_download_url", "https://example.invalid/v2.dmg")):
            target[field] = value
            next_revision = update(revision)["revision"]
            self.assertNotEqual(next_revision, revision)
            revision = next_revision

    def test_conditional_get_does_not_mask_errors_or_cache_forever(self):
        self.fixture()
        data = self.check_page()
        revision = data["revision"]
        self.requests.clear()
        for path in (RELEASES, MAIN, STYLE, PRELOAD):
            self.answers[path] = Reply(status=304)
        self.assertEqual(self.check_page(revision), {"revision": revision})
        self.assertCountEqual(self.requests, self.answers)
        self.assertEqual(self.sent[MAIN]["If-None-Match"], 'W/"main"')
        self.assertIn("If-Modified-Since", self.sent[PRELOAD])
        self.assertEqual(self.sent[RELEASES]["If-None-Match"], '"v1"')
        self.assertEqual(self.check_page(), data)
        self.answers[STYLE] = TimeoutError()
        self.assertEqual(self.post(PAGE).status_code, 502)
        self.fixture()
        self.answers[MAIN] = Reply(b"const newCode = true", "text/javascript", ETag='W/"main"')
        with patch.object(vora, "time") as clock:
            clock.monotonic.return_value = vora._cache[MAIN].fetched + 601
            self.assertNotEqual(self.check_page(revision)["revision"], revision)
        self.assertEqual(self.sent[MAIN], {"Accept-Encoding": "gzip"})

    def test_no_store_and_unsolicited_not_modified(self):
        self.fixture()
        self.answers[MAIN] = Reply(b"const x=1", "text/javascript", ETag='"ok"', **{"Cache-Control": "no-store"})
        self.check_page()
        self.answers[MAIN] = Reply(status=304)
        self.assertEqual(self.post(PAGE).status_code, 502)
        self.assertNotIn("If-None-Match", self.sent[MAIN])

    def test_immutable_static_assets_only_for_five_minutes(self):
        self.fixture()
        for reply in self.answers.values():
            reply.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        with patch.object(vora, "time") as clock:
            clock.monotonic.return_value = 100
            revision = self.check_page()["revision"]
            clock.monotonic.return_value = 399
            self.requests.clear()
            self.assertEqual(self.check_page(revision), {"revision": revision})
            self.assertEqual(self.requests, ["/agent", RELEASES])
            self.answers[RELEASES] = Reply(b"[]", "application/json")
            self.assertNotEqual(self.check_page(revision)["revision"], revision)
            clock.monotonic.return_value = 400
            self.requests.clear()
            self.assertEqual(self.check_page()["root"], "root")
            self.assertCountEqual(self.requests, self.answers)
            self.assertEqual(self.sent[MAIN]["If-None-Match"], 'W/"main"')

    def test_short_or_missing_cache_max_age(self):
        self.fixture()
        self.answers[MAIN].headers["Cache-Control"] = "immutable, max-age=10"
        self.answers[MAIN].headers["Age"] = "8"
        self.answers[STYLE].headers["Cache-Control"] = "immutable"
        self.answers[PRELOAD].headers["Cache-Control"] = "immutable, max-age=90, no-cache"
        with patch.object(vora, "time") as clock:
            clock.monotonic.return_value = 100
            self.check_page()
            self.requests.clear()
            clock.monotonic.return_value = 101
            self.check_page()
            self.assertCountEqual(self.requests, ["/agent", RELEASES, STYLE, PRELOAD])
            clock.monotonic.return_value = 102
            self.check_page()
            self.assertIn(MAIN, self.requests)

    def test_large_string_and_comment_not_dependencies(self):
        self.fixture()
        body = b'const sample="' + b"import './bad.js';" * 40000 + b'"; /* import("other") */'
        self.answers[MAIN] = Reply(body + b"import('./preload.js')", "application/javascript")
        self.assertEqual(self.check_page()["assets"][-1][0], "main-1.js")
        self.assertCountEqual(self.requests, self.answers)

    def test_refuse_changed_entry_and_framing_restrictions(self):
        for body in (
                HTML.replace(b'<div id="root">', b'<div id="root">changed'),
                HTML.replace(b'"root"', b'"a b"'), HTML.replace(b'"root"', b'"<script>"'),
                HTML.replace(b"</body>", b'<div id="other"></div></body>'),
                HTML.replace(b'type="module"', b'type="text/javascript"'),
                HTML.replace(b'</script>', b'alert(0)</script>'),
                HTML.replace(b'</head>', b'<script>alert(0)</script></head>'),
                HTML.replace(b'</head>', b'<script type="module" src="/assets/b.js"></script></head>'),
                HTML.replace(b'<head>', b'<head><base href="//example.invalid">'),
                HTML.replace(b'<head>', b'<head><meta http-equiv="Refresh" content="0;url=/bad">'),
                HTML.replace(b'<head>', b'<head><meta http-equiv="content-security-policy">'),
                HTML.replace(b'<body>', b'<body onload="f()">'), HTML.replace(b"<body>", b"<body><iframe>"),
                HTML.replace(MAIN.encode(), b"https://example.invalid/main.js"),
                HTML.replace(MAIN.encode(), b"/assets/../../main.js"),
                HTML.replace(PRELOAD.encode(), b"/assets/demo.exe"),
                HTML.replace(STYLE.encode(), b"/assets/demo.css?to=installer")):
            with self.subTest(body=body):
                self.answers["/agent"] = Reply(body)
                self.assertEqual(self.post(PAGE).status_code, 409)
        for restriction in ({"X-Frame-Options": "DENY"}, {"Refresh": "0"},
                            {"Content-Security-Policy": "frame-ancestors 'none'"}):
            with self.subTest(restriction=restriction):
                self.answers["/agent"] = Reply(HTML, **restriction)
                self.assertEqual(self.post(PAGE).status_code, 409)
        self.assertEqual(set(self.requests), {"/agent"})

    def test_reject_unsupported_imports_before_fetch(self):
        self.fixture()
        for code in (b'import "../a.js"', b'import "/assets/sub/b.js"', b'import("//example.invalid/b.js")',
                     b'export * from "https://example.invalid/x.js"', b'import("./a.js?x=1")',
                     b'import("./a.js#section")', b'import("./a.dmg")', b'import("./%2eb.js")',
                     b'import("./a.js" + suffix)', b'import(url)', b'import "package"',
                     b'import "./main-1.js"'):
            with self.subTest(code=code):
                self.answers[MAIN] = Reply(code, "text/javascript")
                self.assertEqual(self.post(PAGE).status_code, 409)
        self.assertLessEqual(set(self.requests), self.answers.keys())

    def test_module_and_payload_limits(self):
        self.fixture()
        self.answers[MAIN] = Reply(b'import "./dep.js"', "text/javascript")
        with patch.object(vora, "_MAX_DEPTH", 1):
            self.assertEqual(self.post(PAGE).status_code, 409)
        with patch.object(vora, "_MAX_FILES", 3):
            self.assertEqual(self.post(PAGE).status_code, 409)
        with patch.object(vora, "_BUNDLE_LIMIT", len(HTML)):
            self.assertEqual(self.post(PAGE).status_code, 502)
        self.assertNotIn("/assets/dep.js", self.requests)

    def test_metadata_and_asset_validation(self):
        self.fixture()
        for path, reply, status in (
            (RELEASES, Reply(b"not json", "application/json"), 409),
            (RELEASES, Reply(b"{}", "application/json"), 409),
            (RELEASES, Reply(status=307, Location="/setup.exe"), 502),
            (MAIN, Reply(b"\xff", "text/javascript"), 409),
            (MAIN, Reply(b"<html>", "text/html"), 502),
            (STYLE, Reply(status=302, Location="https://example.invalid/style.css"), 502),
        ):
            with self.subTest(path=path), patch.dict(self.answers, {path: reply}):
                self.assertEqual(self.post(PAGE).status_code, status)

    def test_reject_redirect_download_and_transport_errors(self):
        for answer in (Reply(status=302, Location="https://example.invalid/bad.exe"),
                       Reply(mime="application/octet-stream"),
                       Reply(**{"Content-Disposition": "attachment; filename=bad.dmg"}),
                       Reply(**{"Content-Encoding": "unknown"}), Reply(b"x" * 129),
                       Reply(gzip.compress(b"x" * 129), **{"Content-Encoding": "gzip"}),
                       Reply(b"\x1f\x8b\x08" + bytes(7) + b"\x07", **{"Content-Encoding": "gzip"}),
                       TimeoutError(), http.client.RemoteDisconnected()):
            with self.subTest(answer=answer), patch.object(vora, "_LIMIT", 128):
                self.answers["/agent"] = answer
                self.requests.clear()
                self.assertEqual(self.post(PAGE).status_code, 502)
                self.assertEqual(self.requests, ["/agent"])

    def test_local_caller_only(self):
        for url in (PAGE, DATA + RELEASES):
            for headers in ({}, {"Origin": ORIGIN}, {"X-WAMX-Vora": "1"},
                            {**HEADERS, "Origin": "null"}, {**HEADERS, "X-WAMX-Vora": "0"},
                            {**HEADERS, "Origin": "http://127.0.0.1:18766"},
                            {**HEADERS, "Origin": "https://vora.rightkey.studio"},
                            {**HEADERS, "Host": "example.invalid", "Origin": "http://example.invalid"}):
                with self.subTest(url=url, headers=headers):
                    self.assertEqual(self.client.post(url, headers=headers).status_code, 403)
            self.assertEqual(self.client.get(url, headers=HEADERS).status_code, 405)
        self.https.assert_not_called()

    def test_public_animation_and_release_metadata(self):
        for path in (RELEASES, CUP + "/manifest.json", CUP + "/parts/head_keyforms.json",
                     CUP + "/parts/coffee.webp"):
            mime = "image/webp" if path.endswith(".webp") else "application/json"
            body = b"WEBP" if mime == "image/webp" else b"{}"
            self.answers[path] = Reply(body, mime)
            reply = self.post(DATA + path + "?redirect=https://example.invalid/installer")
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(reply.headers["Content-Type"], mime)
            self.assertEqual(reply.content, body)
        self.assertCountEqual(self.requests, self.answers)

    def test_no_arbitrary_url_or_installer(self):
        for path in ("/agent", "/api/library/info", "/agent/releases.json.exe", "/agent/installer.dmg",
                     "/https://example.invalid/file", "//127.0.0.1:8765/api/update/download",
                     CUP + "/parts/%2e%2e%2fmanifest.json", CUP + "/parts/coffee.webp%3fx=1",
                     CUP + "/parts/run.js", CUP + "/parts/setup.exe", CUP + "/parts/head_keyforms.json.zip"):
            with self.subTest(path=path):
                self.assertEqual(self.post(DATA + path).status_code, 404)
        self.https.assert_not_called()

    def test_metadata_cannot_redirect_to_installer(self):
        for reply in (Reply(status=307, Location="/downloads/setup.exe"),
                      Reply(mime="application/json", **{"Content-Disposition": "attachment"}),
                      Reply(mime="text/javascript")):
            self.requests.clear()
            self.answers[RELEASES] = reply
            self.assertEqual(self.post(DATA + RELEASES).status_code, 502)
            self.assertEqual(self.requests, [RELEASES])


if __name__ == "__main__":
    unittest.main(verbosity=2)
