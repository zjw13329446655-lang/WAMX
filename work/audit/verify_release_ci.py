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


class FullEntryTests(unittest.TestCase):
    """The integration fixtures use only Git objects, archive signatures and synthetic results."""

    @classmethod
    def setUpClass(cls):
        import release_entry as entry
        from verify_release_plan import Samples
        cls.entry = entry
        cls.head = ci.flow.git("rev-parse", "HEAD")
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.sample = Samples(Path(folder.name))
        cls.plan = entry.archived_plan(ROOT, cls.head)
        cls.ctx = dict(repository=ci.flow.REPO, commit=cls.head, workflow=entry.WORKFLOW, run_id=44)
        cls.files = {"synthetic": dict(size=5, sha256="a" * 64)}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_complete_scope_and_advice(self):
        entry, plan = self.entry, self.plan
        suites, installs = ci.groups(plan)
        self.assertEqual(len(plan["required"]), len(plan["tests"]))
        self.assertEqual(set(installs), {"fresh", "0.9.7", "0.9.10", "0.9.11", "0.9.12", "0.9.13"})
        self.assertEqual(sum(len(suites[g]) for g in ci.DOMAINS), 48 if plan.get("agent") else 36)
        self.assertEqual(len([t for t in plan["tests"] if t["mode"] == "base"]), 20)
        # A later style-only cycle can have a much shorter suggestion. Both runners must ignore it.
        style = deepcopy(plan)
        style.update(level="L1", modules=["ui"])
        for t in style["tests"]:
            if t["mode"] != "base":
                t["suggested"] = False
        style["suggested"] = [t["id"] for t in style["tests"] if t["suggested"]]
        style["digest"] = entry.plans.plan_digest(style)
        self.assertEqual(entry.full_scope(style), entry.full_scope(plan))
        self.assertEqual([t["id"] for vs in ci.groups(style) for group in vs.values() for t in group],
                         [t["id"] for vs in ci.groups(plan) for group in vs.values() for t in group])
        for name in ("mac:B10", "windows:verify_update_core", "mac:verify_release_plan"):
            reduced = deepcopy(style)
            next(t for t in reduced["tests"] if t["id"] == name)["required"] = False
            reduced["required"].remove(name)
            reduced["digest"] = entry.plans.plan_digest(reduced)
            with self.assertRaises(ValueError):
                entry.full_scope(reduced)

    def test_slimming_must_not_remove_inputs(self):
        for name in ("samples/sA.mp4", "work/audit/fixtures/observe_legacy.js", "tools/release_history.json"):
            head = self.sample.commit({name: None}, self.head)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "发布依赖缺失"):
                self.entry.check_assets(self.sample.root, head)

    def test_future_candidate_with_local_snapshot(self):
        import shutil
        entry, sample = self.entry, self.sample
        shutil.copytree(sample.original.parent, self.base / "previous-stable")
        if self.plan["version"] == self.plan["baseline_version"]:
            with self.assertRaisesRegex(ValueError, "高于"):
                entry.local_plan(self.base, self.head, "不可重复发布")
            self.assertFalse((self.base / "release-plan.json").exists())
        # Only edit disposable git objects, never the checkout or its version.
        version = self.plan["version"]
        target = version.rsplit(".", 1)[0] + "." + str(int(version.split(".")[-1]) + 1)
        edits = {}
        for path in entry.plans.VERSION_FILES:
            text = entry.plans._git(ROOT, "show", self.head + ":" + path)
            self.assertEqual(text.count(f'"{version}"'), 1)
            edits[path] = text.replace(f'"{version}"', f'"{target}"')
        head = sample.commit(edits, self.head)
        with patch.object(ci.flow, "VERSION", target):
            frozen = entry.local_plan(self.base, head, "隔离检查", repo=sample.root)
            self.assertEqual(frozen, entry.local_plan(self.base, head, repo=sample.root))
            with self.assertRaisesRegex(ValueError, "禁止覆盖"):
                entry.local_plan(self.base, head, "擅改文案", repo=sample.root)
            self.assertEqual(frozen, ci.read(self.base / "release-plan.json"))
            self.assertEqual(frozen["mode"], "shadow")

    def report(self):
        ctx, plan, files = self.ctx, self.plan, self.files
        rows = []
        suites, installs = ci.groups(plan)
        for name, tests in (suites | installs).items():
            row = dict(**ctx, job=name, attempt=2 if name in installs else 1, plan_sha256=plan["digest"],
                       results=[dict(id=t["id"], status="passed", exit_code=0, seconds=.1) for t in tests])
            if name in installs:
                row.update(candidate=dict(build=dict(**ctx, plan_sha256=plan["digest"], files=files)),
                           history=[dict(h, ok=True) for h in plan["history"]
                                    if h["platform"] == "windows" and h["version"] == name])
            rows.append(row)
        return dict(**ctx, attempt=2, plan=plan["digest"], scope=self.entry.full_scope(plan),
                    files=files, groups=rows)

    def test_results_are_bound_to_platform_source_and_archive(self):
        def validate(data):
            return self.entry.verified_results(data, self.ctx, 2, self.plan, self.files)
        report = self.report()
        self.assertEqual(len(validate(report)), 60 if self.plan.get("agent") else 48)
        for edit in (
            lambda r: r.update(repository=self.entry.MIRROR),
            lambda r: r.update(scope="b" * 64),
            lambda r: r.update(attempt=1),
            lambda r: r["groups"].pop(),
            lambda r: r["groups"].append(r["groups"][0]),
            lambda r: r["groups"][0]["results"][0].update(exit_code=1),
            lambda r: r["groups"][0]["results"][0].update(id="mac:B10"),
            lambda r: r["groups"][-1].update(attempt=1),
            lambda r: r["groups"][-1]["history"].pop(),
            lambda r: r["groups"][-1]["candidate"]["build"].update(files={}),
        ):
            bad = deepcopy(report)
            edit(bad)
            with self.assertRaises(ValueError):
                validate(bad)

    def test_reimport_is_idempotent_without_authorizing_missing_items(self):
        entry, plan = self.entry, self.plan
        report = self.base / "original.json"
        ci.write(report, self.report())
        checksum = ci.sha(report)
        folder = self.base / "archives"
        folder.mkdir()
        report = report.rename(folder / (checksum + ".json"))
        build = dict(commit=self.head, results_sha256=checksum, workflow=entry.WORKFLOW,
                     id="c" * 64, run_id="44", attempt=2, files=self.files)
        with patch.object(entry, "archived_plan", return_value=plan):
            entry.import_report(self.base, plan, build)
            entry.import_report(self.base, plan, build)
            entry.import_report(self.base, plan, build, verify_only=True)
            receipts = 60 if self.plan.get("agent") else 48
            self.assertEqual(len(list((self.base / "evidence").glob("*/*/result.json"))), receipts)
            result = entry.ev.summarize(self.base, plan, {"windows": build})
            self.assertEqual(len(result["missing"]), len(plan["required"]) - receipts)
            self.assertIn("windows:B05", result["missing"])
            self.assertIn("mac:B10", result["missing"])
            report.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "损坏"):
                entry.import_report(self.base, plan, build, verify_only=True)

    def test_flat_delivery_and_results_must_be_from_same_successful_attempt(self):
        # Use two independent small zip fixtures, the same layout as the official entry.
        entry, flow = self.entry, ci.flow
        payload = self.base / "payload"
        payload.mkdir()
        setup, program = flow.FILES["windows"]
        meta = self.base / "meta.json"
        ci.write(meta, dict(version=flow.VERSION, build_commit=self.head, build_id=flow.VERSION + "+" + self.head[:12],
                            dirty=False, model=flow.MODEL, build_platform="windows-amd64"))
        (payload / setup).write_bytes(b"temporary synthetic installer")
        with zipfile.ZipFile(payload / program, "x") as z:
            z.write(meta, "server/BUILD-INFO.json")
            for name in ("WAMX.exe", "server/wamx-server.exe", "web/index.html"):
                z.writestr(name, "test")
        with patch.object(flow, "MIN_INSTALLER_SIZE", 8):
            flow.record(payload, "windows", meta, self.head)
        self.files = entry.ev.files(payload)
        results = self.base / "windows-results.json"
        ci.write(results, self.report())
        src = dict(id=44, head_sha=self.head, head_branch="main", repository_id=7, head_repository_id=7)
        repo = dict(full_name=flow.REPO, id=7)
        run = dict(id=44, head_sha=self.head, head_branch="main", run_attempt=2, run_started_at="2026-01-02",
                   repository=repo, head_repository=repo, path=entry.WORKFLOW, event="push",
                   conclusion="success", status="completed")
        bundles, artifacts = {}, []
        for index, (name, paths) in enumerate(((f"WAMX-windows-{self.head}", list(payload.iterdir())),
                                               ("windows-results-44-2", [results])), 1):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as z:
                for file in paths:
                    z.write(file, file.name)
            body = bundles[str(index)] = stream.getvalue()
            artifacts.append(dict(id=index, name=name, workflow_run=dict(src), expired=False, created_at="2026-01-03",
                                  digest="sha256:" + hashlib.sha256(body).hexdigest(), size_in_bytes=len(body)))

        def query(args):
            self.assertIn(f"repos/{flow.REPO}/actions/runs/44", args[-1])
            return json.dumps(run if args[-1].endswith("/44") else dict(artifacts=artifacts, total_count=2))

        def download(args, *, stdout, check, timeout):
            self.assertTrue(args[-1].startswith(f"repos/{flow.REPO}/actions/artifacts/"))
            stdout.write(bundles[args[-1].split("/")[-2]])

        def receive():
            with tempfile.TemporaryDirectory(dir=self.base) as folder:
                dest = Path(folder) / "windows"
                info = flow.fetch_windows(dest, self.head, "44", self.plan)
                self.assertEqual(ci.read(info["results"]), self.report())
                self.assertEqual(info["archive_sha"], ci.sha(info["archive"]))
                self.assertEqual(entry.ev.files(dest), self.files)

        # tempfile on Windows may consult subprocess APIs. Only replace the CLI in this block.
        with patch.object(flow, "MIN_INSTALLER_SIZE", 8), patch.object(entry, "archived_plan", return_value=self.plan), \
                patch.object(subprocess, "check_output", query), patch.object(subprocess, "run", download):
            receive()
            for obj, changes in [(repo, dict(full_name=entry.MIRROR)), (run, dict(conclusion="failure")),
                                 (run, dict(head_branch="v" + flow.VERSION)), (artifacts[1], dict(expired=True)),
                                 (artifacts[1], dict(digest="sha256:" + "0" * 64)),
                                 (artifacts[1]["workflow_run"], dict(head_repository_id=71)),
                                 (artifacts[0], dict(created_at="2025-12-01"))]:
                with patch.dict(obj, changes), self.assertRaises(ValueError):
                    receive()

    def test_previous_business_failure_is_terminal(self):
        from unittest.mock import Mock
        api = Mock(ctx=self.ctx)
        suites, _ = ci.groups(self.plan)
        rows = {row["job"]: row for row in self.report()["groups"]}
        jobs = {name: {1: dict(id=i, conclusion="success")} for i, name in enumerate(suites)}
        jobs["packages"] = {1: dict(id=10, conclusion="failure"), 2: dict(id=11, conclusion=None)}
        api.jobs.return_value = jobs
        api.receipt.side_effect = lambda name, number: rows[name]
        api.get.return_value = dict(steps=[dict(name="Execute tests", conclusion="failure")])
        with patch.object(ci, "temp", return_value=self.base):
            with self.assertRaisesRegex(ValueError, "断言失败"):
                self.entry.regressions(api, self.plan)
            api.get.return_value = dict(steps=[dict(name="Cache restore", conclusion="failure")])
            self.entry.regressions(api, self.plan)
        self.assertEqual(len(ci.read(self.base / "regression-results.json")), len(suites))

    def test_stage_reuses_verified_builds_without_signing(self):
        from argparse import Namespace
        from contextlib import ExitStack
        flow = ci.flow
        for platform in flow.PLATFORMS:
            (self.base / platform).mkdir()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, CI=""))
            stack.enter_context(patch.object(self.entry, "local_plan", return_value=self.plan))
            verify = stack.enter_context(patch.object(flow.evidence, "verify_build",
                                         return_value=dict(run_id="44", artifact_id="21", id="synthetic")))
            loaded = stack.enter_context(patch.object(self.entry, "import_report"))
            unused = [stack.enter_context(patch.object(flow, name))
                      for name in ("prepare", "promote", "fetch_windows", "build_mac")]
            args = Namespace(action="stage", notes="临时夹具", run="44")
            flow.execute(args, self.base, self.head)
            self.assertEqual([c.args[1] for c in verify.call_args_list], ["windows", "mac"])
            loaded.assert_called_once()
            args.run = "55"
            with self.assertRaisesRegex(ValueError, "其他运行"):
                flow.execute(args, self.base, self.head)
            for fn in unused:
                fn.assert_not_called()

    def test_private_entry_cannot_impersonate_main(self):
        entry = self.entry
        event = self.base / "event.json"
        repo = dict(private=True, full_name=entry.MIRROR, id=entry.MIRROR_ID)
        ci.write(event, dict(repository=repo, created=True))
        ref = f"refs/heads/codex/isolated-check/{self.head}"
        with patch.dict(os.environ, GITHUB_SHA=self.head, GITHUB_REPOSITORY=entry.MIRROR,
                        GITHUB_REPOSITORY_ID=str(entry.MIRROR_ID), GITHUB_EVENT_NAME="push",
                        GITHUB_EVENT_PATH=str(event), GITHUB_RUN_ID="11", RUNNER_ENVIRONMENT="github-hosted",
                        GITHUB_REF=ref, GITHUB_WORKFLOW_SHA=self.head,
                        GITHUB_WORKFLOW_REF=f"{entry.MIRROR}/{entry.WORKFLOW}@{ref}"), \
                patch.object(ci.flow, "check_source", return_value=self.head):
            self.assertEqual(entry.context()["repository"], entry.MIRROR)
            for change in ({"private": False}, {"id": 1}, {"full_name": ci.flow.REPO}):
                ci.write(event, dict(repository={**repo, **change}, created=True))
                with self.assertRaises(ValueError):
                    entry.context()
            ci.write(event, dict(repository=repo, created=True))
            with patch.dict(os.environ, GITHUB_REF="refs/heads/main",
                            GITHUB_WORKFLOW_REF=f"{entry.MIRROR}/{entry.WORKFLOW}@refs/heads/main"), \
                    self.assertRaises(ValueError):
                entry.context()


if __name__ == "__main__":
    unittest.main(verbosity=2)
