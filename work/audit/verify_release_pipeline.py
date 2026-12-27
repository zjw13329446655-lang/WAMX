"""使用临时密钥、测试包和内存对象存储验收。没有生产写权限，也无需网络。"""
import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import release_pipeline as flow
from qcmix import _ed25519, mac_update, minisign, update


class Store:
    def __init__(self, pair):
        self.data = dict(zip((flow.MANIFEST, flow.SIGNATURE), pair))
        self.events = []
        self.busy = False

    @contextmanager
    def lock(self):
        if self.busy:
            raise ValueError("second writer")
        self.busy = True
        try:
            yield
        finally:
            self.busy = False

    def exists(self, name):
        return name in self.data

    def read(self, name):
        return self.data[name]

    def put(self, name, contents):
        self.events.append(name)
        self.data[name] = contents

    def upload(self, name, file):
        self.put(name, file.read_bytes())

    def matches(self, name, digest):
        return hashlib.sha256(self.data[name]).hexdigest() == digest


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.head = "ab" * 20
        version = flow.VERSION
        seed, key_id = os.urandom(32), os.urandom(8)
        pub = _ed25519.publickey(seed)
        cls.public = minisign.encode_public_key(pub, key_id)
        tmp_key = cls.base / "test.json"
        tmp_key.write_text(json.dumps(dict(key_id=key_id.hex(), public_key=pub.hex(), secret_key=seed.hex())))
        body = json.dumps(dict(version="0.0.1", schema=1, channel="stable")).encode()
        cls.old = body, minisign.sign_payload(body, seed, pub, key_id, "WAMX update manifest v0.0.1 (stable)").encode()
        with patch.object(flow, "MIN_INSTALLER_SIZE", 8):
            for p, plat in flow.PLATFORMS.items():
                d = cls.base / p
                d.mkdir()
                info = dict(version=version, build_id=f"{version}+{cls.head[:12]}", dirty=False,
                            build_commit=cls.head, build_platform=plat, model=flow.MODEL)
                meta = cls.base / f"{p}.json"
                meta.write_text(json.dumps(info))
                installer, archive = flow.FILES[p]
                (d / installer).write_bytes(b"local installer")
                with zipfile.ZipFile(d / archive, "w") as z:
                    if p == flow.WIN:
                        for name in ("WAMX.exe", "server/wamx-server.exe", "web/index.html"):
                            z.writestr(name, "test")
                        z.writestr("server/BUILD-INFO.json", json.dumps(info))
                    else:
                        root = "WAMX.app/Contents/"
                        z.writestr(root + "MacOS/WAMX", "test")
                        z.writestr(root + "Resources/server/BUILD-INFO.json", json.dumps(info))
                        z.writestr(root + "Info.plist", plistlib.dumps({"CFBundleShortVersionString": version}))
                flow.record(d, p, meta, cls.head)
            # The protocol fixture supplies a synthetic review. verify_release_recovery
            # exercises the complete gate, including real git and the signed baseline.
            review = dict(version=version, commit=cls.head, notes="本地演练", mandatory=False,
                          builds={p: dict(files=flow.evidence.files(cls.base / p),
                                          build_info=flow.read(cls.base / p / "BUILD-INFO.json"))
                                  for p in flow.PLATFORMS})
            with patch.object(flow.gate, "authorize", return_value=review):
                cls.doc = flow.prepare(cls.base, cls.head, tmp_key, "本地演练", False, cls.public)
        cls.candidate = flow.load_candidate(cls.base, cls.head, cls.public)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_both_clients(self):
        for platform, p in [(update.PLATFORM_MACOS, flow.MAC), (update.PLATFORM_WINDOWS, flow.WIN)]:
            with patch.object(update, "__version__", "0.0.1"), patch.object(update, "client_platform", return_value=platform), patch.dict(os.environ, {"WAMX_UPDATE_PROBE": "0"}):
                result = update._build_result(self.doc)
                self.assertTrue(result["can_self_update"])
                self.assertFalse(result["mandatory"])
                installer, archive = flow.FILES[p]
                self.assertTrue(result["download_url"].endswith(installer))
                self.assertEqual(result["program_name"], archive)
                if p == flow.MAC:
                    mac_update.check_download(self.base / p / archive, flow.VERSION, result)
                    with self.assertRaises(ValueError):
                        mac_update.check_download(self.base / p / archive, flow.VERSION,
                                                  dict(result, program_sha256="0" * 64))

    def test_windows_legacy_fallback(self):
        windows = [x for x in self.doc["files"] if x["platform"] == update.PLATFORM_WINDOWS]
        self.assertEqual({x["kind"] for x in windows}, {"installer", "program-v2"})
        # 旧客户端只认识 program。模拟忽略新条目，确认回退链接仍然有效。
        old = dict(self.doc, files=[i for i in self.doc["files"] if i["kind"] != "program-v2"])
        with patch.object(update, "__version__", "0.9.9"), patch.object(
                update, "client_platform", return_value=update.PLATFORM_WINDOWS):
            result = update._build_result(old)
            self.assertEqual(result["status"], "update_available")
            self.assertTrue(result["download_url"].endswith(flow.FILES[flow.WIN][0]))
            self.assertFalse(result["can_self_update"])
            self.assertFalse(result["program_url"])

    def test_promotion(self):
        store = Store(self.old)
        flow.promote(self.candidate, store, self.public)
        self.assertEqual(len(store.events), 6)
        self.assertEqual(store.events[-2:], [flow.SIGNATURE, flow.MANIFEST])
        with self.assertRaises(ValueError):
            flow.promote(self.candidate, store, self.public)
        self.assertEqual(len(store.events), 6)

    def test_tamper(self):
        with self.assertRaises(ValueError):
            flow.signed_manifest(self.candidate[0] + b" ", self.candidate[1], self.public)
        with self.assertRaises(ValueError):
            flow.load_candidate(self.base, self.head)
        path = self.candidate[2][0][0]
        original = path.read_bytes()
        try:
            path.write_bytes(original[::-1])
            with self.assertRaises(ValueError):
                flow.load_candidate(self.base, self.head, self.public)
        finally:
            path.write_bytes(original)

    def test_mixed_builds(self):
        for platform in flow.PLATFORMS:
            with self.assertRaises(ValueError):
                flow.check_artifacts(self.base / platform, platform, "dd" * 20)

    def test_incomplete_upload(self):
        store = Store(self.old)
        store.matches = lambda *_: False
        with self.assertRaises(ValueError):
            flow.promote(self.candidate, store, self.public)
        self.assertNotIn(flow.MANIFEST, store.events)
        self.assertEqual(store.data[flow.SIGNATURE], self.old[1])

    def test_rollback(self):
        class Interrupted(Store):
            def put(inner, key, body):
                if key == flow.MANIFEST and body == self.candidate[0]:
                    raise OSError("simulated")
                super().put(key, body)
        store = Interrupted(self.old)
        with self.assertRaises(OSError):
            flow.promote(self.candidate, store, self.public)
        self.assertEqual((store.read(flow.MANIFEST), store.read(flow.SIGNATURE)), self.old)

    def test_model_migration(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(mac_update, "FILES", {"model.bin": hashlib.sha256(b"ok").hexdigest()}):
            source, data = Path(tmp) / "src", Path(tmp) / "data"
            file = source / "models" / flow.MODEL / "model.bin"
            file.parent.mkdir(parents=True)
            file.write_bytes(b"broken")
            with self.assertRaises(ValueError):
                mac_update.migrate_model(source, data)
            self.assertFalse((data / "models" / flow.MODEL).exists())
            file.write_bytes(b"ok")
            mac_update.migrate_model(source, data)
            mac_update.migrate_model(data / "empty-source", data)
            self.assertEqual((data / "models" / flow.MODEL / file.name).read_bytes(), b"ok")

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_atomic_mac_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "WAMX.app", Path(tmp) / "staged.app"
            for app, name in ((old, "previous"), (new, "next")):
                app.mkdir()
                (app / name).touch()
            def start(app):
                if (app / "next").exists():
                    raise OSError("simulated")
            with self.assertRaises(OSError):
                mac_update.install(old, new, start)
            self.assertTrue((old / "previous").is_file())
            mac_update.install(old, new, lambda _: None)
            self.assertTrue((old / "next").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
