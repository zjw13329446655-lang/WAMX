"""T08–T14. Tiny synthetic packages, temporary signing key and fault-injected memory store only."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from verify_release_pipeline import Store
import release_pipeline as flow
import release_cache as cache
import release_gate as gate
import release_retention as retention
import release_plan as planner
import release_evidence as ev
from qcmix import _ed25519, minisign

ROOT = flow.ROOT
HEAD = cache.package("0.9.13").commit
NOTES = "隔离回放投递与多选"
RUN = "810001"
OLD = "0.9.12"


def mark(test, **fields):
    print(json.dumps(dict(test=test, production=False, storage="isolated", **fields),
                     sort_keys=True, ensure_ascii=False), flush=True)


def payload(path, platform, head, version):
    info = dict(version=version, build_id=f"{version}+{head[:12]}", dirty=False,
                build_commit=head, build_platform=flow.PLATFORMS[platform], model=flow.MODEL)
    with zipfile.ZipFile(path, "x") as z:
        if platform == "windows":
            for name in ("WAMX.exe", "server/wamx-server.exe", "web/index.html"):
                z.writestr(name, "rehearsal")
            z.writestr("server/BUILD-INFO.json", json.dumps(info))
        else:
            root = "WAMX.app/Contents/"
            z.writestr(root + "MacOS/WAMX", "rehearsal")
            z.writestr(root + "Resources/server/BUILD-INFO.json", json.dumps(info))
            z.writestr(root + "Info.plist", plistlib.dumps({"CFBundleShortVersionString": version}))
    return info


def make_previous(base, key, public):
    folder = base / "previous-stable"
    folder.mkdir()
    doc = ev.read(cache.HISTORY)[OLD]["manifest"]
    sources = {}
    for item in doc["files"]:
        path = folder / item["name"]
        platform = "windows" if item["platform"].startswith("windows") else "mac"
        kind = "installer" if item["kind"] == "installer" else "program"
        if kind == "program":
            payload(path, platform, doc["build"]["build_commit"], OLD)
        else:
            path.write_bytes(b"old installer")
        item.update(size=path.stat().st_size, sha256=ev.sha(path))
        sources[platform, kind] = path
    body = json.dumps(doc, ensure_ascii=False).encode()
    signature = minisign.sign_payload(body, *key, f"WAMX update manifest v{OLD} (stable)").encode()
    (folder / "manifest.json").write_bytes(body)
    (folder / "manifest.json.minisig").write_bytes(signature)
    for (platform, kind), path in sources.items():
        item = cache.package(OLD, kind, platform, folder, public_key=public)
        target = folder / "files" / platform / item.name
        target.parent.mkdir(parents=True, exist_ok=True)
        path.rename(target)
    return body, signature


def build(base, platform, attempt):
    folder = base / platform
    folder.mkdir()
    installer, archive = flow.FILES[platform]
    (folder / installer).write_bytes(f"mock {platform} installer {attempt}".encode())
    meta = payload(folder / archive, platform, HEAD, flow.VERSION)
    ev.write(base / "meta.json", meta)
    flow.record(folder, platform, base / "meta.json", HEAD)
    fields = dict(run=RUN, attempt=attempt, artifact=str(91000 + attempt), reason="fixture" if attempt > 1 else "")
    if platform == "windows":
        outer = base / "input.zip"
        with zipfile.ZipFile(outer, "x") as z:
            for p in folder.iterdir():
                z.write(p, p.name)
        fields.update(archive=outer, archive_sha=ev.sha(outer), workflow=".github/workflows/windows-build.yml")
    else:
        fields.update(workflow="local:build_mac", artifact="fixture-mac")
    return ev.register(base, platform, HEAD, **fields)


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.template = Path(temp.name)
        seed, key_id = os.urandom(32), os.urandom(8)
        pub = _ed25519.publickey(seed)
        cls.public = minisign.encode_public_key(pub, key_id)
        ev.write(cls.template / "test-key.json", dict(key_id=key_id.hex(), public_key=pub.hex(), secret_key=seed.hex()))
        cls.old = make_previous(cls.template, (seed, pub, key_id), cls.public)
        mini = patch.object(flow, "MIN_INSTALLER_SIZE", 8)
        mini.start()
        cls.addClassCleanup(mini.stop)
        # Reproduce a fixed past snapshot even after the product advances.
        for attr, value in (("VERSION", "0.9.13"),
                            ("FILES", {p: tuple(cache.package("0.9.13", k, p).name for k in
                                               ("installer", "program")) for p in flow.PLATFORMS})):
            mock = patch.object(flow, attr, value)
            mock.start()
            cls.addClassCleanup(mock.stop)
        cls.plan = planner.build_plan(ROOT, HEAD, cls.template / "previous-stable", notes=NOTES,
                                      public_key=cls.public)
        planner.freeze(cls.plan, cls.template)
        cls.builds = {p: build(cls.template, p, 1) for p in flow.PLATFORMS}
        cls.tests = {t["id"]: t for t in cls.plan["tests"] if t["required"]}
        cls.legacy = "windows:verify_windows_update:legacy:0.9.7"
        cls.current = "windows:verify_windows_update:current:0.9.12"
        assert not cls.plan["blockers"] and cls.current in cls.tests and cls.legacy in cls.tests

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "fixture"
        shutil.copytree(self.template, self.base)
        self.key = self.base / "test-key.json"
        self.trace = self.base / "log.txt"
        self.live = patch.object(gate, "public_pair", return_value=self.old)
        self.live.start()
        self.addCleanup(self.live.stop)
        self.builds = deepcopy(self.builds)

    def note(self, name, status="passed", attempt=1):
        bound = ev.binding(self.plan, self.tests[name], self.builds)
        self.trace.write_text(f"synthetic {name} {status} {attempt}", "utf-8")
        return ev.record(self.base, bound, run=RUN, job=name, attempt=attempt, log=self.trace,
                         status=status, exit_code=0 if status == "passed" else 1, detail="fault injection")

    def fill(self, except_name=None):
        for name in self.tests:
            if name != except_name:
                self.note(name)

    def report(self):
        return ev.summarize(self.base, self.plan, self.builds)

    def review(self):
        decision = gate.evaluate(self.base, HEAD, NOTES, False, key=self.public)
        ev.write(self.base / "acceptance.json", decision)
        return decision

    def sign(self, run=RUN):
        return flow.prepare(self.base, HEAD, self.key, NOTES, False, self.public, requested_run=run)

    def approved(self):
        self.fill()
        self.review()
        self.sign()
        return flow.load_candidate(self.base, HEAD, self.public)

    def test_T08_block_product_failure(self):
        self.fill(self.legacy)
        self.note(self.legacy, "failed")
        self.note(self.legacy, "passed", 2)
        self.assertEqual(self.report()["missing"], {self.legacy: "failed"})
        with self.assertRaisesRegex(ValueError, "0.9.7"):
            self.sign()
        restored = ev.verify_build(self.base, "windows", HEAD)
        mark("T08", retained=restored["archive_sha256"], rejected=self.legacy, attempts=2)
        self.assertFalse((self.base / "signed.json").exists())

    def test_T09_retry_only_interrupted_job(self):
        self.fill(self.legacy)
        self.note(self.legacy, "interrupted")
        first = self.report()
        self.assertEqual(first["missing"], {self.legacy: "interrupted"})
        self.note(self.legacy, attempt=2)
        second = self.report()
        self.assertFalse(second["missing"])
        self.assertEqual(first["builds"], second["builds"])
        changed = [k for k in self.tests if first["results"][k] != second["results"][k]]
        self.assertEqual(changed, [self.legacy])
        self.assertEqual(second["results"][self.current]["attempt"], 1)
        self.assertEqual(ev.verify_build(self.base, "windows", HEAD), self.builds["windows"])
        mark("T09", run=RUN, attempts=[1, 2], changed=changed, unchanged=len(self.tests)-1,
             build=self.builds["windows"], extra_builds=0, new_summaries=1)

    def test_T10_tag(self):
        self.fill()
        accepted = self.review()
        doc = self.sign()
        self.assertFalse(doc["mandatory"])
        tag = "v" + flow.VERSION
        first = gate.tag_receipt(self.base, tag, HEAD, accepted)
        with patch.object(flow.minisign, "sign_payload", side_effect=AssertionError("duplicate sign")):
            self.assertEqual(self.sign(), doc)
            self.assertEqual(gate.tag_receipt(self.base, tag, HEAD, accepted), first)
        with self.assertRaises(ValueError):
            gate.tag_receipt(self.base, tag, "a"*40, accepted)
        with self.assertRaises(ValueError):
            gate.tag_receipt(self.base, "v0.9.11", HEAD, accepted)
        with gate.exclusive(self.base), self.assertRaises(ValueError), gate.exclusive(self.base):
            self.fail("second local writer")
        (self.base / "candidate").rename(self.base / "missing-pair")
        with patch.object(flow.minisign, "sign_payload", side_effect=AssertionError("duplicate sign")):
            with self.assertRaisesRegex(ValueError, "已有签发记录"):
                self.sign()
        mark("T10", reuse=first, extra_builds=0, extra_signatures=0, uploads=0)

    def test_T11_identity(self):
        self.fill()
        decision = self.review()
        win = self.builds["windows"]
        with self.assertRaises(ValueError):
            ev.verify_build(self.base, "windows", "f"*40)
        with self.assertRaises(ValueError):
            self.sign("990001")
        with self.assertRaises(ValueError):
            flow.prepare(self.base, HEAD, self.key, NOTES, True, self.public)
        damaged = self.base / "archives" / (win["archive_sha256"] + ".zip")
        original = damaged.read_bytes()
        damaged.write_bytes(original[::-1])
        with self.assertRaises(ValueError):
            self.sign()
        damaged.write_bytes(original)
        index = self.base / "builds/windows.json"
        expired = dict(win, expires_at=time.time()-1)
        expired.pop("id")
        ev.write(index, dict(expired, id=ev.digest(expired)))
        with self.assertRaisesRegex(ValueError, "过期"):
            self.sign()
        ev.write(index, win)
        (self.base / "windows").rename(self.base / "superseded")
        self.builds["windows"] = build(self.base, "windows", 2)
        report = self.report()
        self.assertIn(self.current, report["missing"])
        self.assertNotIn("windows:verify_build_info", report["missing"])
        self.assertNotIn("mac:B09", report["missing"])
        self.assertIn("mac:B02", report["missing"])
        with self.assertRaises(ValueError):
            self.sign()
        mark("T11", invalidated=sorted(report["missing"]), original=decision["builds"]["windows"]["id"],
             replacement=self.builds["windows"]["id"])

    def test_T12_missing(self):
        candidate = self.approved()
        name = "mac:B09"
        for i, status in enumerate(("skipped", "cancelled", "partial", "untested", "n/a"), 2):
            self.note(name, status, i)
            self.assertEqual(self.report()["missing"], {name: status})
        folder = self.note(name, attempt=7)
        (folder / "log").unlink()
        self.assertEqual(self.report()["missing"], {name: "invalid"})
        # Enter the same paths as CLI auto/prepare with both directories populated.
        from argparse import Namespace
        original_prepare = flow.prepare
        def with_test_key(*args, **kwargs):
            return original_prepare(*args, public_key=self.public, **kwargs)
        with patch.dict(os.environ, CI=""), patch.object(flow, "check_source", return_value=HEAD), \
                patch.object(flow, "prepare", side_effect=with_test_key):
            for mode, run in (("auto", "latest"), ("prepare", RUN), ("prepare", None)):
                args = Namespace(action=mode, run=run, key=self.key, notes=NOTES, mandatory=False)
                with self.assertRaisesRegex(ValueError, "mac:B09"):
                    flow.execute(args, self.base, HEAD)
            store = Store(self.old)
            with self.assertRaisesRegex(ValueError, "mac:B09"):
                flow.promote(candidate, store, self.public, base=self.base, head=HEAD,
                             confirm=hashlib.sha256(candidate[0]).hexdigest())
            self.assertFalse(store.events)
        mark("T12", rejected=["auto", "prepare --run", "prepare existing", "publish"],
             missing=self.report()["missing"], writes=0)

    def test_T13_upload(self):
        candidate = self.approved()
        paths = [x[1] for x in candidate[2]]
        class Interrupted(Store):
            partial = True
            def upload(inner, name, file):
                if name == paths[2] and inner.partial:
                    inner.partial = False
                    raise ConnectionResetError("multipart interrupted")
                super().upload(name, file)
        store = Interrupted(self.old)
        def promote():
            with patch.dict(os.environ, CI=""):
                return flow.promote(candidate, store, self.public, base=self.base, head=HEAD,
                                    confirm=hashlib.sha256(candidate[0]).hexdigest())
        with self.assertRaises(ConnectionResetError):
            promote()
        self.assertEqual(store.events, paths[:2])
        self.assertEqual(promote(), "pending-client-verification")
        self.assertEqual(promote(), "pending-client-verification")
        self.assertEqual(store.events, paths + [flow.SIGNATURE, flow.MANIFEST])
        # Model the separate post-release operator records. No native OS is claimed.
        latest = self.base / "post-release.json"
        self.assertFalse(latest.exists())
        folder = self.base / "synthetic-clients"
        folder.mkdir()
        claim = dict(commit=HEAD, manifest=hashlib.sha256(candidate[0]).hexdigest(), results={})
        for p in flow.PLATFORMS:
            for case in ("discovery", "platform-selection", "no-repeat", "isolated-upgrade", "rollback"):
                log = folder / f"{p}-{case}.log"
                log.write_text(f"synthetic {p} {case}", encoding="utf-8")
                claim["results"][p + ":" + case] = dict(mode="native", log=log.name, status="passed",
                                                         sha256=ev.sha(log))
            program = flow.FILES[p][1]
            claim["results"][p + ":platform-selection"].update(name=program,
                                                                package_sha256=ev.sha(self.base / p / program))

        def complete(matches=store.matches):
            ev.write(folder / "post-check.json", claim)
            gate.complete(self.base, HEAD, folder, matches, key=self.public)

        case = claim["results"]["windows:isolated-upgrade"]
        with patch.object(gate, "public_pair", return_value=candidate[:2]):
            case["mode"] = "simulated"
            with self.assertRaisesRegex(ValueError, "非实装"):
                complete()
            case["mode"] = "native"
            selection = claim["results"].pop("windows:platform-selection")
            with self.assertRaisesRegex(ValueError, "缺项"):
                complete()
            claim["results"]["windows:platform-selection"] = selection
            for bad in (dict(name=flow.FILES["mac"][1]), dict(package_sha256="0" * 64)):
                with patch.dict(selection, bad), self.assertRaisesRegex(ValueError, "平台选包错误"):
                    complete()
            complete()
            first = ev.read(latest)
            self.assertEqual(first["status"], "verified")
            self.assertEqual(set(first["readbacks"]), set(paths))
            self.assertEqual(len(first["pairs"]), 2)
            self.assertEqual(set(first["logs"]), set(claim["results"]))
            archive = self.base / "post-release" / first["attempt"] / "result.json"
            self.assertEqual(ev.read(archive), first)

            def failure(path, digest):
                self.assertEqual(ev.read(latest)["status"], "checking")
                if path == paths[2]:
                    raise TimeoutError("post-check interrupted")
                return store.matches(path, digest)

            with self.assertRaises(TimeoutError):
                complete(failure)
            failed = ev.read(latest)
            self.assertEqual(failed["status"], "failed")
            self.assertNotEqual(first["attempt"], failed["attempt"])
            self.assertEqual(set(failed["readbacks"]), set(paths[:2]))
            complete()
            self.assertEqual(ev.read(latest)["status"], "verified")
            (folder / selection["log"]).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "已变化"):
                complete()
            self.assertEqual(ev.read(latest)["status"], "failed")
            self.assertEqual(ev.read(archive), first)
            for name, path in first["logs"].items():
                self.assertEqual(ev.sha(self.base / path), claim["results"][name]["sha256"])
        self.assertEqual(store.events, paths + [flow.SIGNATURE, flow.MANIFEST])
        mark("T13", attempts=3, reused=paths[:2], events=store.events, archived_logs=len(first["logs"]),
             readback_files=len(first["readbacks"]), interrupted=failed["status"], journal_entries=len(list(
             (self.base / "promotion").glob("*-verified.json"))))

    def test_T12_legacy_tools_cannot_write_stable(self):
        from argparse import Namespace
        import wamx_update_release as legacy
        import wamx_update_upload as upload
        args = Namespace(bucket=upload.DEFAULT_BUCKET, region=upload.DEFAULT_REGION, src=self.base,
                         dest_prefix="releases/stable", dry_run=False)
        with patch.object(upload, "collect", return_value=[
                (self.base / "meta.json", "releases/stable/manifest.json.minisig")]), patch.object(upload, "make_client") as client:
            with self.assertRaisesRegex(SystemExit, "release_pipeline"):
                upload.cmd_upload(args)
            args.bucket = upload.DEFAULT_BUCKET.upper()
            with self.assertRaisesRegex(SystemExit, "release_pipeline"):
                upload.cmd_upload(args)
            client.assert_not_called()
        self.assertEqual(legacy.DEFAULT_KEY.name, "wamx-update-secret.json")
        with self.assertRaisesRegex(ValueError, "真实退出码"):
            ev.record(self.base, ev.binding(self.plan, self.tests[self.current], self.builds),
                      run=RUN, job=self.current, attempt=1, status="passed", log=self.base / "meta.json")

    def test_T14_uncertain_switch(self):
        candidate = self.approved()
        body, sig, _ = candidate
        class Fault(Store):
            def put(inner, name, data):
                if name == flow.MANIFEST:
                    raise TimeoutError("between writes")
                super().put(name, data)
        store = Fault(self.old)
        with self.assertRaises(TimeoutError):
            flow.promote(candidate, store, self.public)
        self.assertEqual((store.read(flow.MANIFEST), store.read(flow.SIGNATURE)), self.old)
        flow.signed_manifest(*self.old, self.public)
        class Concurrent(Store):
            def put(inner, name, data):
                super().put(name, data)
                if name == flow.SIGNATURE:
                    inner.data[flow.MANIFEST] = b"another writer"
        third = Concurrent(self.old)
        with self.assertRaises(ValueError):
            flow.promote(candidate, third, self.public)
        self.assertEqual(third.read(flow.MANIFEST), b"another writer")
        self.assertNotIn(flow.MANIFEST, third.events)
        with third.lock(), self.assertRaises(ValueError):
            flow.promote(candidate, third, self.public)
        class LostAck(Store):
            def put(inner, name, data):
                super().put(name, data)
                if name == flow.MANIFEST:
                    raise TimeoutError("written but ack lost")
        lost = LostAck(self.old)
        self.assertEqual(flow.promote(candidate, lost, self.public), "pending-client-verification")
        self.assertEqual(lost.events.count(flow.MANIFEST), 1)
        self.assertEqual((lost.read(flow.MANIFEST), lost.read(flow.SIGNATURE)), (body, sig))
        # A fresh process encountering an unknown mixed pair may not write anything.
        mixed = Store((self.old[0], sig))
        journal = self.base / "promotion"
        with self.assertRaisesRegex(ValueError, "缺少本次切换证据"):
            flow.promotion.switch(candidate, mixed, self.public, previous=self.old, journal=journal)
        self.assertFalse(mixed.events)
        class AbruptStop(Store):
            def put(inner, name, data):
                if name == flow.MANIFEST:
                    raise KeyboardInterrupt("process stopped between writes")
                super().put(name, data)
        interrupted = AbruptStop(self.old)
        with self.assertRaises(KeyboardInterrupt):
            flow.promotion.switch(candidate, interrupted, self.public, previous=self.old, journal=journal)
        self.assertEqual(interrupted.data[flow.SIGNATURE], sig)
        with self.assertRaisesRegex(ValueError, "已恢复旧签名对"):
            flow.promotion.switch(candidate, mixed, self.public, previous=self.old, journal=journal)
        self.assertEqual(mixed.events, [flow.SIGNATURE])
        self.assertEqual(mixed.read(flow.SIGNATURE), self.old[1])
        mixed.data[flow.SIGNATURE] = sig
        with self.assertRaisesRegex(ValueError, "缺少本次切换证据"):
            flow.promotion.switch(candidate, mixed, self.public, previous=self.old, journal=journal)
        self.assertEqual(mixed.events, [flow.SIGNATURE])
        mixed.data[flow.SIGNATURE] = self.old[1]
        self.assertEqual(flow.promotion.switch(candidate, mixed, self.public, previous=self.old,
                                               journal=journal), "pending-client-verification")
        mark("T14", restored_old=True, concurrent_writer_preserved=True, lost_ack_manifest_writes=1)

    def test_T14_no_replay_after_operator_rollback(self):
        candidate = self.approved()
        store = Store(self.old)
        ev.write(self.base / "post-release.json", dict(status="failed", pairs=[]))
        def publish():
            with patch.dict(os.environ, CI=""):
                return flow.promote(candidate, store, self.public, base=self.base, head=HEAD,
                                    confirm=hashlib.sha256(candidate[0]).hexdigest())
        self.assertEqual(publish(), "pending-client-verification")
        writes = list(store.events)
        with patch.object(store, "lock", side_effect=AssertionError("unexpected write lock")):
            self.assertEqual(publish(), "pending-client-verification")
            store.data[flow.MANIFEST] = self.old[0]  # rollback still in progress
            with self.assertRaisesRegex(ValueError, "禁止使用原授权重放"):
                publish()
            store.data[flow.SIGNATURE] = self.old[1]
            with self.assertRaisesRegex(ValueError, "禁止使用原授权重放"):
                publish()
        self.assertEqual(store.events, writes)
        self.assertEqual((store.read(flow.MANIFEST), store.read(flow.SIGNATURE)), self.old)
        ev.write(self.base / "post-release/1/result.json", dict(status="failed", pairs=[
            dict(manifest=ev.sha(self.base / "candidate/manifest.json"),
                 signature=ev.sha(self.base / "candidate/manifest.json.minisig"))]))
        with self.assertRaisesRegex(ValueError, "禁止使用原授权重放"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old,
                                  journal=self.base / "empty-journal")
        self.assertEqual(store.events, writes)
        mark("T14", repeated_publish_writes=0, rollback_replay_writes=0)

    def test_T14_failed_public_check_still_consumes_switch(self):
        candidate = self.approved()
        journal = self.base / "promotion"
        class LostAck(Store):
            def put(inner, name, data):
                super().put(name, data)
                if name == flow.MANIFEST:
                    raise TimeoutError("written but ack lost")
            def matches(inner, name, digest):
                return inner.read(flow.MANIFEST) == self.old[0] and super().matches(name, digest)
        store = LostAck(self.old)
        with self.assertRaisesRegex(ValueError, "公网回读不符"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal)
        self.assertTrue(list(journal.glob("*-switched.json")))
        self.assertFalse(list(journal.glob("*-public-files-checked.json")))
        store.data[flow.MANIFEST], store.data[flow.SIGNATURE] = self.old
        writes = list(store.events)
        with self.assertRaisesRegex(ValueError, "禁止使用原授权重放"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal)
        self.assertEqual(store.events, writes)
        # Process termination immediately after the PUT can leave no local observation
        # of the new pair. Do not treat a later operator rollback as a fresh attempt.
        class CrashAfterPut(Store):
            def put(inner, name, data):
                super().put(name, data)
                if name == flow.MANIFEST:
                    raise KeyboardInterrupt("no local ACK or readback")
        crashed = CrashAfterPut(self.old)
        journal = self.base / "crash"
        with self.assertRaises(KeyboardInterrupt):
            flow.promotion.switch(candidate, crashed, self.public, previous=self.old, journal=journal)
        crashed.data[flow.MANIFEST], crashed.data[flow.SIGNATURE] = self.old
        writes = list(crashed.events)
        with self.assertRaisesRegex(ValueError, "清单写入结果不确定"):
            flow.promotion.switch(candidate, crashed, self.public, previous=self.old, journal=journal)
        self.assertEqual(crashed.events, writes)

    def test_T14_only_latest_open_switch_allows_recovery(self):
        candidate = self.approved()
        body, sig, _ = candidate
        journal = self.base / "promotion"
        checksum = flow.promotion.checksum
        pending = dict(stage="switching", candidate=checksum(body), signature=checksum(sig),
                       previous=checksum(self.old[0]), previous_signature=checksum(self.old[1]))
        ev.write(journal / "1-switching.json", pending)
        ev.write(journal / "2-switching.json", dict(pending, candidate="0" * 64))
        store = Store((self.old[0], sig))
        with self.assertRaisesRegex(ValueError, "缺少本次切换证据"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal)
        self.assertFalse(store.events)
        # A different writer wins after the final gate, before we submit the signature.
        store.data[flow.SIGNATURE] = self.old[1]
        def changed():
            store.data[flow.SIGNATURE] = sig
        with self.assertRaisesRegex(ValueError, "并发写入"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal,
                                  before_switch=changed)
        self.assertNotIn(flow.SIGNATURE, store.events)
        self.assertNotIn(flow.MANIFEST, store.events)
        with self.assertRaisesRegex(ValueError, "缺少本次切换证据"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal)
        self.assertEqual(store.read(flow.SIGNATURE), sig)
        # Even byte-identical data may have come from another writer winning the CAS.
        class PreconditionFailed(Exception):
            def get_status_code(self):
                return 412
        def refused(name, value, expected):
            self.assertEqual((name, value, expected), (flow.SIGNATURE, sig, self.old[1]))
            store.data[name] = value
            raise PreconditionFailed()
        store.data[flow.SIGNATURE] = self.old[1]
        store.conditional_put = refused
        with self.assertRaises(PreconditionFailed):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal)
        with self.assertRaisesRegex(ValueError, "缺少本次切换证据"):
            flow.promotion.switch(candidate, store, self.public, previous=self.old, journal=journal)
        self.assertEqual(store.read(flow.SIGNATURE), sig)


class RetentionTests(unittest.TestCase):
    """No production calls. Signed metadata and tiny local fixtures only."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        idle = patch.object(retention, "_idle")
        self.idle = idle.start()
        self.addCleanup(idle.stop)
        self.items = [cache.package(v, "installer", "mac") for v in ("0.9.8", "0.9.9")]
        self.files = []
        for item in self.items:
            p = self.root / item.commit / item.platform / item.name
            p.parent.mkdir(parents=True)
            p.write_bytes(b"fixture")
            self.files.append(p)

    def test_post_check_is_the_only_trigger(self):
        result = dict(status="verified")
        with patch.object(flow, "ROOT", self.root), patch.object(flow, "check_source", return_value=HEAD), \
                patch.dict(os.environ, CI=""), patch.object(sys, "argv", ["gate", "post-check", "logs"]), \
                patch.object(gate, "complete", side_effect=ValueError("incomplete")) as verify, \
                patch.object(retention, "after_verified") as cleanup:
            with self.assertRaisesRegex(ValueError, "incomplete"):
                gate.main()
            cleanup.assert_not_called()
            verify.side_effect = None
            verify.return_value = result
            cleanup.side_effect = TimeoutError()
            gate.main()
            cleanup.assert_called_once_with(self.root / "dist-release" / HEAD, HEAD, result)
            self.assertEqual(result, {"status": "verified"})

    def test_signed_selection_protects_both_plans_and_newest_versions(self):
        history = self.root / "history.json"
        ev.write(history, {v: record for v, record in ev.read(cache.HISTORY).items()
                           if cache.update.parse_version(v) <= (0, 9, 13)})
        patcher = patch.object(cache, "HISTORY", history)
        patcher.start()
        self.addCleanup(patcher.stop)
        old = cache.package("0.9.12", "installer", "mac")
        program = cache.package("0.9.7")
        plan = dict(version="0.9.14", candidate="f"*40, baseline_version="0.9.13",
                    baseline=HEAD, history=[dict(name=old.name, kind="installer", required=True)])
        projected = dict(history=[dict(name=program.name, kind="program", required=True)])
        selection = retention._selection(plan, projected)
        self.assertIn(old, selection)  # 仅列入回源实测，独立回退文件从不参与
        self.assertNotIn(program, selection)
        self.assertIn(self.items[0], selection)
        self.assertFalse(any(x.version == "0.9.13" for x in selection))
        for invalid in (dict(baseline_version="0.9.12"), dict(version="0.9.13"),
                        dict(history=[]), dict(baseline="a"*40)):
            with self.assertRaises(ValueError):
                retention._selection(plan | invalid, projected)

    def test_history_projection_keeps_upgrade_inputs(self):
        # Use the checked-in signed baseline without pretending this is a new release.
        record = ev.read(cache.HISTORY)["0.9.13"]
        ev.write(self.root / "manifest.json", record["manifest"])
        (self.root / "manifest.json.minisig").write_bytes(record["signature"].encode())
        projected = planner.build_plan(ROOT, HEAD, self.root, full=True, minimum=4)
        self.assertFalse(projected["blockers"])
        self.assertEqual(projected["baseline"], HEAD)
        self.assertIn(cache.package("0.9.7").name, {r["name"] for r in projected["history"]})
        self.assertTrue(all(r["required"] for r in projected["history"]))

    def test_b10_and_promotion_must_match(self):
        base = self.root
        pair = (b"body", b"sig")
        body, sig = (hashlib.sha256(v).hexdigest() for v in pair)
        obs = dict(manifest=body, signature=sig)
        result = dict(status="verified", commit=HEAD, manifest=body, attempt="x",
                      logs=list(range(10)), readbacks=list(range(4)), pairs=[obs, obs])
        ev.write(base / "post-release.json", result)
        ev.write(base / "post-release/x/result.json", result)
        event = dict(stage="public-files-checked", candidate=body, signature=sig,
                     manifest_read=body, signature_read=sig)
        ev.write(base / "promotion/10-public-files-checked.json", event)
        with patch.object(flow, "check_source", return_value=HEAD), patch.object(gate, "public_pair", return_value=pair) as get:
            retention._confirmed(base, HEAD, result, pair)
            get.return_value = (b"changed", b"sig")
            with self.assertRaises(ValueError):
                retention._confirmed(base, HEAD, result, pair)
            get.return_value = pair
            ev.write(base / "promotion/11-conflict.json", event | dict(stage="conflict"))
            with self.assertRaises(ValueError):
                retention._confirmed(base, HEAD, result, pair)
            with self.assertRaises(ValueError):
                retention._confirmed(base, HEAD, result | dict(status="failed"), pair)

    def run_clean(self, confirm=lambda: None, *, remote=None, local=None):
        report = dict(items=[])
        with patch.object(flow, "git", side_effect=lambda cmd, *a: "file" if cmd == "check-ignore" else ""), \
                patch.object(cache, "verify", side_effect=local), patch.object(cache, "verify_remote", side_effect=remote):
            retention._clean(self.root, self.items, confirm, report, lambda: None)
        return report["items"]

    @unittest.skipUnless(os.name == "posix", "仅限 Mac 发版机的本地文件操作")
    def test_removes_only_exact_files_and_retry_is_empty(self):
        protected = [self.root / n / self.items[0].name for n in
                     ("previous-stable/files/mac", "archives", "candidate", "unknown")]
        for p in protected:
            p.parent.mkdir(parents=True)
            p.write_bytes(b"retain")
        seen = []
        rows = self.run_clean(lambda: self.assertEqual(seen, self.items), remote=seen.append)
        self.assertEqual([x["status"] for x in rows], ["removed", "removed"])
        self.assertTrue(all(not p.exists() for p in self.files))
        self.assertTrue(all(p.read_bytes() == b"retain" for p in protected))
        self.assertEqual(self.run_clean(), [])

    @unittest.skipUnless(os.name == "posix", "仅限 Mac 发版机的本地文件操作")
    def test_any_failed_recovery_or_late_change_stops_before_deletion(self):
        with self.assertRaises(TimeoutError):
            self.run_clean(remote=[None, TimeoutError()])
        with self.assertRaises(ValueError):
            self.run_clean(local=[None, ValueError()])
        with self.assertRaises(ValueError):
            self.run_clean(confirm=lambda: ev.require(False, "stable changed"))
        self.idle.side_effect = ValueError("mounted")
        with self.assertRaisesRegex(ValueError, "mounted"):
            self.run_clean()
        self.idle.side_effect = None
        with self.assertRaises(ValueError):
            self.run_clean(remote=lambda _: self.files[0].write_bytes(b"replaced"))
        self.assertTrue(all(p.exists() for p in self.files))

    @unittest.skipUnless(os.name == "posix", "仅限 Mac 发版机的本地文件操作")
    def test_links_and_tracked_files_are_preserved(self):
        p = self.files[0]
        with patch.object(flow, "git", return_value="tracked"), self.assertRaises(ValueError):
            retention._clean(self.root, self.items, None, dict(items=[]), lambda: None)
        alias = self.root / "alias"
        os.link(p, alias)
        with self.assertRaises(ValueError):
            self.run_clean()
        alias.unlink()
        folder = p.parent
        folder.rename(alias)
        folder.symlink_to(alias, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.run_clean()
        self.assertEqual(p.read_bytes(), b"fixture")
        self.assertTrue(self.files[1].exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
