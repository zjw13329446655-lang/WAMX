"""T13 ordinary-bucket multipart faults. All responses are in memory, even when testing the SDK."""
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import release_parts as parts
import release_pipeline as flow
from qcmix import _ed25519, minisign


def etag(data):
    return '"' + hashlib.md5(data, usedforsecurity=False).hexdigest() + '"'


class MemoryStore:
    bucket = "fixture-1234567890"

    def __init__(self):
        self.client = self
        self.parts = {}
        self.calls = []
        self.creates = self.commits = self.checks = 0
        self.interrupt = None
        self.race = None
        self.remote = None
        self.versioning = {"VersioningConfiguration": None}

    def get_bucket_versioning(self, *, Bucket):
        return self.versioning

    def ensure_owner(self):
        self.checks += 1
        if self.race == "owner" and self.checks == 2:
            raise ValueError("lost ownership")

    def exists(self, path):
        return self.remote is not None or self.race == "before" and self.checks == 1

    def create_multipart_upload(self, *, Bucket, Key, ForbidOverwrite, **kwargs):
        self.creates += 1
        if ForbidOverwrite != "true":
            raise AssertionError("unconditional create")
        self.session = dict(Bucket=Bucket, Key=Key, UploadId="my-id")
        return self.session

    def list_parts(self, *, PartNumberMarker, MaxParts, **session):
        if session != self.session:
            raise AssertionError("foreign session")
        # Deliberately return small pages to exercise continuation markers.
        numbers = sorted(i for i in self.parts if i > PartNumberMarker)
        rows = [dict(PartNumber=str(i), Size=str(len(self.parts[i])), ETag=etag(self.parts[i]))
                for i in numbers[:1]]
        return dict(**session, Part=rows, IsTruncated="true" if len(numbers) > 1 else "false",
                    NextPartNumberMarker=rows[0]["PartNumber"] if rows else "0")

    def upload_part(self, *, Body, PartNumber, EnableMD5, **session):
        if session != self.session or EnableMD5 is not True:
            raise AssertionError("invalid part request")
        self.calls.append(PartNumber)
        if PartNumber == self.interrupt:
            raise ConnectionResetError("interrupted part")
        self.parts[PartNumber] = Body
        return {"ETag": etag(Body)}

    def complete_multipart_upload(self, *, MultipartUpload, ForbidOverwrite, **session):
        if session != self.session or ForbidOverwrite != "true":
            raise AssertionError("unconditional or foreign completion")
        if self.race == "commit":
            self.remote = b"concurrent"
            raise FileExistsError("conditional completion rejected")
        self.commits += 1
        entries = MultipartUpload["Part"]
        ordered = [dict(PartNumber=n, ETag=etag(self.parts[n])) for n in sorted(self.parts)]
        if entries != ordered:
            raise AssertionError("wrong order or ETag")
        self.remote = b"".join(self.parts[n] for n in sorted(self.parts))
        return {"ETag": "complete"}


class MultipartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seed, kid = os.urandom(32), os.urandom(8)
        pub = _ed25519.publickey(seed)
        cls.key = (seed, pub, kid)
        mock = patch.object(parts.update, "UPDATE_PUBLIC_KEY", minisign.encode_public_key(pub, kid))
        mock.start()
        cls.addClassCleanup(mock.stop)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = MemoryStore()
        self.base = Path(temp.name) / ("a"*40)
        self.file = self.base / "windows" / flow.FILES["windows"][0]
        self.file.parent.mkdir(parents=True)
        (self.base / "candidate").mkdir()
        self.file.write_bytes(b"one tiny multipart upload for T13!")
        self.path = f"releases/stable/{flow.VERSION}/{self.file.name}"
        self.sign("test")
        mock = patch.multiple(parts, PART_SIZE=8, WORKERS=2)
        mock.start()
        self.addCleanup(mock.stop)

    def sign(self, note):
        items = []
        for names in flow.FILES.values():
            for name in names:
                kind, platform = flow.release.classify_artifact(name)
                items.append(dict(name=name, kind=kind, platform=platform, size=self.file.stat().st_size,
                                  sha256=parts.sha(self.file)))
        doc = flow.release.build_manifest(flow.VERSION, "stable", note, "0.1.0", items, mandatory=False,
                                          build=dict(build_commit=self.base.name))
        body = json.dumps(doc).encode()
        sig = minisign.sign_payload(body, *self.key, f"WAMX update manifest v{flow.VERSION} (stable)")
        (self.base / "candidate/manifest.json").write_bytes(body)
        (self.base / "candidate/manifest.json.minisig").write_bytes(sig.encode())
        parts.write(self.base / "signed.json", {"manifest": hashlib.sha256(body).hexdigest()})

    def upload(self):
        return parts.upload(self.store, self.path, self.file)

    def interrupt(self):
        self.store.interrupt = 4
        with self.assertRaises(ConnectionResetError):
            self.upload()
        self.store.interrupt = None
        self.assertEqual(self.store.commits, 0)

    def test_T13_reuse_verified_parts(self):
        self.interrupt()
        result = self.upload()
        self.assertEqual(self.store.remote, self.file.read_bytes())
        self.assertEqual((result["parts"], result["reused"]), (5, 3))
        self.assertEqual((self.store.creates, self.store.commits), (1, 1))
        self.assertEqual(Counter(self.store.calls), Counter([1, 2, 3, 4, 4, 5]))
        print("T13 isolated multipart", result, "sent", sorted(self.store.calls))

    def test_corrupt_prior_part(self):
        self.interrupt()
        self.store.parts[1] = b"BAD PART"
        with self.assertRaisesRegex(ValueError, "ETag"):
            self.upload()
        self.assertEqual(self.store.commits, 0)

    def test_new_signed_candidate_cannot_reuse_old_session(self):
        self.interrupt()
        self.sign("different release notes")
        with self.assertRaisesRegex(ValueError, "分片记录"):
            self.upload()
        self.assertEqual(self.store.commits, 0)

    def test_invalid_signature_or_source(self):
        path = self.base / "candidate/manifest.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "验签"):
            self.upload()
        self.sign("test")
        self.file.write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "候选"):
            self.upload()
        self.assertEqual(self.store.creates, 0)

    def test_versioning_required(self):
        for bad in (None, {}, {"Status": "Suspended"}, {"Status": "Enabled"}, {"VersioningConfiguration": 0}):
            self.store.versioning = bad
            with self.assertRaises(ValueError):
                self.upload()
        self.assertEqual(self.store.creates, 0)

    def test_lock_and_concurrent_target(self):
        for race in ("owner", "before", "commit"):
            self.store.checks = 0
            self.store.race = race
            with self.assertRaises((ValueError, FileExistsError)):
                self.upload()
        self.assertEqual(self.store.remote, b"concurrent")
        self.assertEqual(self.store.commits, 0)

    @unittest.skipUnless(importlib.util.find_spec("qcloud_cos"), "optional COS SDK unavailable")
    def test_sdk_wire_headers_no_network(self):
        from qcloud_cos import CosConfig, CosS3Client
        client = CosS3Client(CosConfig(Region="ap-chengdu", SecretId="fixture", SecretKey="fixture"))
        self.store.client = client
        posted = []
        def send(method, headers, params, **kwargs):
            identity = f"<Bucket>{self.store.bucket}</Bucket><Key>{self.path}</Key><UploadId>local</UploadId>"
            if "versioning" in params:
                return SimpleNamespace(content=b"<VersioningConfiguration/>")
            if method == "POST":
                posted.append(headers["x-cos-forbid-overwrite"])
                if "uploads" in params:
                    return SimpleNamespace(content=f"<Result>{identity}</Result>".encode())
                return SimpleNamespace(headers={}, content=b"<Result><ETag>ok</ETag></Result>")
            if method == "GET":
                return SimpleNamespace(content=f"<Result>{identity}<IsTruncated>false</IsTruncated></Result>".encode())
            if method == "PUT":
                self.assertIn("Content-MD5", headers)
                return SimpleNamespace(headers={"ETag": etag(kwargs["data"])})
            raise AssertionError(method)
        with patch.object(client, "send_request", side_effect=send):
            self.assertEqual(self.upload()["parts"], 5)
        self.assertEqual(posted, ["true", "true"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
