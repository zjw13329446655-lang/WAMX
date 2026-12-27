"""Exercise the rehearsal transport and attempt handling without internet or real credentials."""
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import release_ci as ci
import release_local as local


class WindowProbeTests(unittest.TestCase):
    def test_delayed_native_title_and_ipc_errors(self):
        script = Path(__file__).parent / "fixtures" / "window_probe.cjs"
        subprocess.run(["node", str(script)], check=True, timeout=20)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ctx = dict(repository="test/rehearsal", workflow=ci.WORKFLOW, run_id=110, commit="a" * 40)
        self.plan = dict(digest="d" * 64)
        self.branch = "codex/release-rehearsal/" + self.ctx["commit"]
        env = patch.dict(os.environ, GITHUB_RUN_ATTEMPT="2", GITHUB_REPOSITORY_ID="7",
                         GITHUB_REF_NAME=self.branch, GH_TOKEN="temporary-test-value")
        env.start()
        self.addCleanup(env.stop)
        size = patch.object(ci.flow, "MIN_INSTALLER_SIZE", 8)
        size.start()
        self.addCleanup(size.stop)
        self.folder = self.root / "payload"
        self.folder.mkdir()
        meta = self.root / "test.json"
        ci.write(meta, dict(version=ci.flow.VERSION, build_commit=self.ctx["commit"],
                            build_id=ci.flow.VERSION + "+" + self.ctx["commit"][:12],
                            dirty=False, model=ci.flow.MODEL, build_platform="windows-amd64"))
        setup, program = ci.flow.FILES["windows"]
        (self.folder / setup).write_bytes(b"test installer")
        with zipfile.ZipFile(self.folder / program, "x") as z:
            z.write(meta, "server/BUILD-INFO.json")
            for name in ("WAMX.exe", "server/wamx-server.exe", "web/index.html"):
                z.writestr(name, "test")
        ci.flow.record(self.folder, "windows", meta, self.ctx["commit"])
        self.info = dict(**ci.build_info(self.folder, self.ctx, self.plan),
                         build_attempt=1, tools={"rustc": "test"}, packages_sha256="e"*64)
        self.pack()
        self.api = ci.GitHub(self.ctx, self.request)
        self.calls = []

    def pack(self, extra=None):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            for path in self.folder.iterdir():
                z.write(path, "windows/" + path.name)
            z.writestr("build.json", json.dumps(self.info))
            if extra:
                z.writestr(extra, "unexpected")
        self.archive = stream.getvalue()
        self.spec = dict(id="41", digest=hashlib.sha256(self.archive).hexdigest(), attempt="1", retry="skipped")
        self.meta = dict(id=41, name="candidate-110-1", size_in_bytes=len(self.archive), expired=False,
                         digest="sha256:" + self.spec["digest"], workflow_run=dict(
                             id=110, repository_id=7, head_repository_id=7,
                             head_sha=self.ctx["commit"], head_branch=self.branch))

    def request(self, request, timeout):
        self.assertNotIn("Authorization", request.headers)
        self.assertTrue(request.unredirected_hdrs["Authorization"].startswith("Bearer "))
        self.calls.append(request.full_url)
        stem = "https://api.github.com/repos/test/rehearsal/actions/artifacts/41"
        if request.full_url == stem:
            return io.BytesIO(json.dumps(self.meta).encode())
        self.assertEqual(request.full_url, stem + "/zip")
        return io.BytesIO(self.archive)

    def receive(self):
        return self.api.receive(self.spec, self.plan, self.root / "dest")

    def test_reuse_original_id_on_later_attempt(self):
        ref = self.receive()
        self.assertEqual(ref["build_attempt"], 1)
        self.assertEqual(ref["artifact_id"], 41)
        self.assertEqual(ref["archive_sha256"], self.spec["digest"])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(ci.files(self.root / "dest/windows"), ci.files(self.folder))

    def test_reject_before_download(self):
        for changes in (dict(expired=True), dict(id=50), dict(name="candidate-110-2"), dict(digest="0"*64)):
            with patch.dict(self.meta, changes), self.assertRaises(ValueError):
                self.receive()
        for changes in (dict(id=111), dict(head_sha="b"*40), dict(head_branch="main"), dict(head_repository_id=42)):
            with patch.dict(self.meta["workflow_run"], changes), self.assertRaises(ValueError):
                self.receive()
        self.assertFalse(any(url.endswith("/zip") for url in self.calls))

    def test_outer_and_inner_tamper(self):
        self.archive = b"X" + self.archive[1:]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.receive()
        for field, bad in (("plan_sha256", "f"*64), ("build_attempt", 2), ("files", {}), ("commit", "b"*40)):
            with patch.dict(self.info, {field:bad}), self.assertRaises(ValueError):
                self.pack()
                self.receive()
        self.pack("../escape")
        with self.assertRaises(ValueError):
            self.receive()
        self.assertFalse((self.root / "dest/windows").exists())
        self.assertFalse((self.root / "dest/escape").exists())

    def test_attempts(self):
        jobs = {
            "runs/110/attempts/2/jobs?per_page=100": [("0.9.7", 3, "success")],
            "runs/110/attempts/1/jobs?per_page=100": [("0.9.7", 1, "failure"), ("0.9.12", 2, "success")],
        }
        def get(route):
            rows = [dict(name="test-" + group, id=i, conclusion=status, run_id=110)
                    for group, i, status in jobs[route]]
            return dict(jobs=rows, total_count=len(rows))
        with patch.object(self.api, "get", get):
            result = self.api.jobs()
        self.assertEqual(max(result["0.9.7"]), 2)
        self.assertEqual(list(result["0.9.12"]), [1])

    def test_receipt_reconciliation(self):
        candidate = self.receive()
        ref = {k: v for k, v in candidate.items() if k != "build"}
        item = dict(id="windows:verify_windows_update:legacy:0.9.7", mode="legacy")
        history = dict(vars(ci.cache.package("0.9.7")), ok=True, required=True)
        row = dict(**self.ctx, candidate=candidate, job="0.9.7", attempt=2,
                   plan_sha256=self.plan["digest"], history=[history],
                   results=[dict(id=item["id"], status="passed", exit_code=0)])
        def check(receipt):
            ci.reconcile(self.ctx, dict(**self.plan, history=[history]), "0.9.7", [item], ref, 2, receipt)
        check(row)
        for field, bad in (("attempt", 1), ("results", []), ("history", []), ("run_id", 111),
                           ("candidate", dict(candidate, archive_sha256="0"*64))):
            with self.assertRaises(ValueError):
                check(dict(row, **{field:bad}))
        for bad in ("cancelled", "partial", "skipped", "untested"):
            tampered = deepcopy(row)
            tampered["results"][0]["status"] = bad
            with self.assertRaises(ValueError):
                check(tampered)

    def test_actions_copies_job_ids_but_not_execution(self):
        first = dict(name="test-0.9.12", id=1, run_id=110, run_attempt=1, html_url="original",
                     status="completed", conclusion="success", runner_id=19, runner_name="hosted 19",
                     started_at="08:32:04Z", completed_at="08:34:48Z",
                     steps=[dict(name="Execute tests", started_at="08:33:49Z", conclusion="success")])
        alias = dict(first, id=7, run_attempt=2, html_url="alias")

        def jobs(*latest):
            def get(route):
                batch = [first] if "/1/" in route else list(latest)
                return dict(total_count=len(batch), jobs=batch)
            with patch.object(self.api, "get", get):
                return self.api.jobs()["0.9.12"]

        self.assertEqual(jobs(alias), {1: first})
        for change in (dict(runner_id=23), dict(completed_at="08:34:49Z"), dict(steps=[]),
                       dict(steps=[dict(first["steps"][0], started_at="08:33:50Z")]),
                       dict(conclusion="cancelled"), dict(status="queued")):
            with self.subTest(change=change):
                self.assertIn(2, jobs(dict(alias, **change)))
        with self.assertRaises(ValueError):
            jobs(alias, alias)
        with self.assertRaises(ValueError):
            jobs(dict(alias, run_attempt=1, runner_id=23))
        first["conclusion"] = "failure"
        self.assertEqual(jobs(dict(alias, conclusion="failure")), {1: first})

    def test_only_prelaunch_webkit_compile_timeout_is_recoverable(self):
        marker = "WAMX_WEBKIT_COMPILE_TIMEOUT_BEFORE_LAUNCH"
        plan = dict(self.plan, candidate=self.ctx["commit"], history=[])
        local.ev.write(self.root / "release-plan.json", plan)
        desc = dict(platform="mac", mode="regression", module="trim")
        def fixture(name, output, code):
            path = Path("work/audit") / f"{name}.py"
            script = self.root / path
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(f"print({output!r})\nraise SystemExit({code})\n", encoding="utf-8")
            return dict(desc, id="mac:"+name, script=path.as_posix(), command="python "+path.as_posix())

        cases = [("verify_other", marker, 75), ("verify_clip_webkit", "page timeout", 75),
                 ("verify_clip_webkit", "WKWebView fixture compiled in 2s\n"+marker, 75),
                 ("verify_clip_webkit", marker, 1), ("verify_clip_webkit", "assertion failed", 1)]
        for i, case in enumerate(cases):
            with self.subTest(case=case):
                result = local.run_one(self.root, self.root, plan, fixture(*case), f"bad{i}", 10)
                self.assertEqual(result["status"], "failed")
        test = fixture("verify_clip_webkit", marker, 75)
        other = fixture("verify_other", "pass", 0)
        for i in range(1, 4):
            rows = {t["id"]: local.run_one(self.root, self.root, plan, t, f"run{i}", 10)
                    for t in [test, other]}
            self.assertEqual(rows[test["id"]]["status"], "interrupted")
            self.assertEqual(rows[test["id"]]["attempt"], min(2, i))
            self.assertEqual(bool(rows[test["id"]].get("reused")), i == 3)
            self.assertEqual(bool(rows[other["id"]].get("reused")), i > 1)
            with patch.object(local, "check"):
                local.seal(self.root, self.root, plan, [test, other], rows)
        self.assertEqual(len(list(local.ev.receipt_dir(self.root, test["id"]).glob("*"))), 2)
        self.assertEqual(len(list(local.ev.receipt_dir(self.root, other["id"]).glob("*"))), 1)

    def test_local_receipts_only_after_final_source_and_plan_check(self):
        ev = local.ev
        plan = dict(self.plan, candidate=self.ctx["commit"], history=[])
        test = dict(id="mac:verify_sample", platform="mac", mode="regression", module="ui",
                    command="python work/audit/verify_sample.py", script="work/audit/verify_sample.py")
        bound = ev.binding(plan, test, {})
        script = self.root / test["script"]
        script.parent.mkdir(parents=True)
        script.write_text("print('isolated sample')", encoding="utf-8")
        result = local.run_one(self.root, self.root, plan, test, "sample", 10)
        self.assertEqual(result["status"], "passed")
        results = {test["id"]: result}
        def finish():
            local.seal(self.root, self.root, plan, [test], results)
        with patch.object(local, "git", side_effect=[plan["candidate"], " M sample"]):
            with self.assertRaisesRegex(ValueError, "干净"):
                finish()
        self.assertEqual(ev.latest(self.root, bound)["status"], "untested")
        with patch.object(local, "check"):
            ev.write(self.root / "release-plan.json", dict(plan, digest="changed"))
            with self.assertRaisesRegex(ValueError, "计划变化"):
                finish()
            ev.write(self.root / "release-plan.json", plan)
            with local.exclusive(self.root), self.assertRaisesRegex(ValueError, "已有同一候选"):
                finish()
            self.assertEqual(ev.latest(self.root, bound)["status"], "untested")
            finish()
        self.assertEqual(ev.latest(self.root, bound)["status"], "passed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
