"""Private Windows rehearsal only. No signing, promotion or production credentials.

Each matrix leaf is a separate hosted VM. Download immutable artifacts by ID
and verify their archive SHA-256 before reading any member. Only summary may
discover *receipts* by exact name, scoped to the job attempt in this run.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

import release_cache as cache
import release_pipeline as flow
from release_evidence import check_archive, digest, files, fingerprint, read, require, write
from release_model import sha

WORKFLOW = ".github/workflows/release-rehearsal.yml"
ROOT = flow.ROOT
ENV = os.environ
INSTALL = {"fresh", "current", "legacy"}
DOMAINS = {"platform": {"release", "library", "drop", "ui", "dock"},
           "editing": {"selection", "trim", "export", "av"},
           "delivery": {"music", "delivery", "jianying"}}


def same_execution(original, current):
    """Actions can copy a job into a rerun with a new ID, URL and run_attempt.

    Keep the original receipt only if the hosted execution, including every
    step and its timestamps, is identical. Never fall back on a missing receipt.
    """
    fields = ("name", "run_id", "runner_id", "runner_name", "started_at", "completed_at",
              "status", "conclusion", "steps")
    return (original.get("status") == "completed" and original.get("conclusion") in ("success", "failure")
            and all(original.get(k) and original[k] == current.get(k) for k in fields))


def temp():
    return Path(ENV["RUNNER_TEMP"])


def outputs(**values):
    with open(ENV["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        for key, value in values.items():
            require(not re.search(r"[\r\n]", str(value)), "invalid output")
            print(f"{key}={value}", file=stream)


def context():
    head, repo, ref = ENV["GITHUB_SHA"], ENV["GITHUB_REPOSITORY"], ENV["GITHUB_REF"]
    event = read(Path(ENV["GITHUB_EVENT_PATH"]))
    require(event["repository"]["private"] is True and repo.lower() != flow.REPO.lower()
            and ENV["RUNNER_ENVIRONMENT"] == "github-hosted"
            and ENV["GITHUB_WORKFLOW_REF"] == f"{repo}/{WORKFLOW}@{ref}"
            and ENV["GITHUB_WORKFLOW_SHA"] == head and flow.check_source() == head,
            "只允许在独立私有镜像的干净托管机演练")
    push = ENV["GITHUB_EVENT_NAME"] == "push" and ref == f"refs/heads/codex/release-rehearsal/{head}"
    manual = (ENV["GITHUB_EVENT_NAME"] == "workflow_dispatch"
              and ref == "refs/heads/codex/release-pipeline-optimization"
              and event["inputs"]["candidate_sha"] == head)
    require(push or manual, "分支或演练提交错误")
    return dict(repository=repo, commit=head, workflow=WORKFLOW, run_id=int(ENV["GITHUB_RUN_ID"]))


def attempt():
    return int(ENV["GITHUB_RUN_ATTEMPT"])


def groups(plan):
    import release_plan
    required = release_plan.WINDOWS_SUITES | (release_plan.AGENT_SUITES if plan.get("agent") else set())
    suites, installs = {}, {}
    for t in plan["tests"]:
        if t["platform"] != "windows" or t["id"] not in plan["required"]:
            continue
        mode = t["mode"]
        if mode in INSTALL:
            group = t["source"] or "fresh"
            require(group in {"fresh", "0.9.7", "0.9.10", "0.9.11", "0.9.12", "0.9.13"}
                    and group not in installs, "不支持或重复的升级来源")
            installs[group] = [t]
        elif mode in {"regression", "engineering"} or t["id"] in {"windows:static", "windows:cargo-test"}:
            if mode == "regression":
                group, = [g for g, domains in DOMAINS.items() if t["module"] in domains]
            else:
                group = "rust" if t["id"] == "windows:cargo-test" else "engineering"
            suites.setdefault(group, []).append(t)
    require(set(installs) == {"fresh", plan["baseline_version"], "0.9.7", "0.9.10", "0.9.11", "0.9.12"}
            and "rust" in suites
            and sorted(t["id"] for k in DOMAINS for t in suites.get(k, []))
            == sorted("windows:verify_" + name for name in required),
            "完整回归或安装矩阵不全，请核对目录")
    return suites, installs


def freeze(ctx):
    import release_plan
    version = ENV["BASELINE"]
    require(version in {"0.9.12", "0.9.13"} and
            flow.update.parse_version(version) < flow.update.parse_version(flow.VERSION),
            "必须从早于候选的已签名版本演练")
    archived = read(cache.HISTORY)[version]
    manifest = temp() / "manifest.json"
    write(manifest, archived["manifest"])
    manifest.with_suffix(".json.minisig").write_bytes(archived["signature"].encode())
    plan = release_plan.build_plan(ROOT, ctx["commit"], manifest)
    release_plan.verify_plan(plan)
    require(not plan["blockers"] and plan["baseline"] == cache.package(version).commit
            and plan["required"] == [t["id"] for t in plan["tests"]], "验收计划存在阻断")
    suites, installs = groups(plan)
    release_plan.freeze(plan, temp() / "frozen-plan")
    outputs(digest=plan["digest"], suites=json.dumps(list(suites)), installs=json.dumps(list(installs)),
            attempt=attempt())


def history(version, kind, *, receipt_dir=None):
    spec = cache.package(version, kind)
    expected, = [i for i in read(temp() / "release-plan.json")["history"]
                 if i["platform"] == "windows" and i["required"] and
                 i["version"] == version and i["kind"] == kind]
    require(all(getattr(spec, k) == expected[k] for k in ("name", "sha256", "size", "commit", "manifest_sha256")),
            "历史包与计划不符")
    folder = temp() / "wamx-history"
    path = folder / spec.key / spec.name
    require(not folder.is_symlink() and not path.parent.is_symlink(), "缓存目录异常")
    if ENV.get("RESTORED") != "true" and path.is_file():
        # Never use a prefix fallback as an exact cache hit.
        path.unlink()
    reports = []
    try:
        cache.fetch(spec, folder, log=reports.append)
    finally:
        if reports:
            row = dict(reports[-1], exact_hit=ENV.get("RESTORED") == "true",
                       cache_restore=ENV.get("RESTORE_RESULT"))
            write((receipt_dir or temp()) / f"history-{kind}.json", row)
            print(json.dumps(row, ensure_ascii=False))
            for error in row["warnings"]:
                print("::warning::" + error)
    outputs(save=str(row["save"] and not row["exact_hit"]).lower())


def build_info(folder, ctx, plan):
    info = flow.check_artifacts(folder, flow.WIN, ctx["commit"])
    return dict(**ctx, platform=flow.WIN, plan_sha256=plan["digest"], build_info=info,
                files=files(folder), dependencies=fingerprint(ROOT))


def record(ctx, plan):
    root = ROOT / "dist-release" / ctx["commit"]
    info = build_info(root / "windows", ctx, plan)
    versions = sorted((d.name, d.version) for d in importlib.metadata.distributions())
    tools = {k: subprocess.check_output([k, "--version"], text=True).strip()
             for k in ("node", "cargo", "rustc", "pyinstaller")}
    write(root / "build.json", dict(**info, build_attempt=attempt(), tools=tools, packages_sha256=digest(versions)))
    outputs(attempt=attempt())


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(newurl.startswith("https://"), "拒绝非 HTTPS 重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHub:
    def __init__(self, ctx, opener=None):
        self.ctx = ctx
        self.opener = opener or urllib.request.build_opener(SecureRedirect()).open

    def get(self, route, dest=None, limit=8 * 1024**2):
        url = f"https://api.github.com/repos/{self.ctx['repository']}/actions/{route}"
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        # GitHub redirects archive downloads to a signed storage URL. Do not forward the token.
        req.add_unredirected_header("Authorization", "Bearer " + ENV["GH_TOKEN"])
        with self.opener(req, timeout=120) as response:
            if dest is None:
                return json.loads(response.read(limit))
            with dest.open("xb") as out:
                for block in iter(lambda: response.read(1024**2), b""):
                    require(out.tell() + len(block) <= limit, "下载超过制品长度")
                    out.write(block)
                require(out.tell() == limit, "制品长度不足")

    def metadata(self, spec, label):
        number, original = int(spec["id"]), int(spec["attempt"])
        expected = spec["digest"].removeprefix("sha256:")
        require(number > 0 and 1 <= original <= attempt() and re.fullmatch("[a-f0-9]{64}", expected),
                "制品标识或来源尝试编号无效")
        data = self.get(f"artifacts/{number}")
        run = data["workflow_run"]
        require(data["id"] == number and data["expired"] is False
                and data["name"] == f"{label}-{self.ctx['run_id']}-{original}"
                and data["digest"] == "sha256:" + expected and run["id"] == self.ctx["run_id"]
                and run["head_sha"] == self.ctx["commit"] and run["head_branch"] == ENV["GITHUB_REF_NAME"]
                and run["repository_id"] == run["head_repository_id"] == int(ENV["GITHUB_REPOSITORY_ID"]),
                "拒绝过期、摘要错误或来源不符的制品")
        return dict(artifact_id=number, archive_sha256=expected, archive_bytes=data["size_in_bytes"],
                    build_attempt=original)

    def download(self, spec, label, path, limit=8 * 1024**2):
        ref = self.metadata(spec, label)
        require(0 < ref["archive_bytes"] <= limit, "归档大小异常")
        start = time.monotonic()
        self.get(f"artifacts/{ref['artifact_id']}/zip", path, ref["archive_bytes"])
        require(sha(path) == ref["archive_sha256"], "GitHub 外层制品 SHA-256 不一致")
        print(f"{label} {ref} download_seconds={time.monotonic()-start:.2f}")
        return ref

    def document(self, spec, label, member):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.zip"
            self.download(spec, label, path)
            with zipfile.ZipFile(path) as z:
                require(z.namelist().count(member) == 1 and z.getinfo(member).file_size <= 8 * 1024**2,
                        "证据条目缺失、重复或过大")
                return json.loads(z.read(member))

    def restore_plan(self, spec):
        import release_plan
        plan = self.document(spec, "plan", "release-plan.json")
        release_plan.verify_plan(plan)
        require(plan["digest"] == spec["plan"] and plan["candidate"] == self.ctx["commit"]
                and not plan["blockers"], "计划与本次运行不符")
        return plan

    def receive(self, spec, plan, base):
        base.mkdir(parents=True, exist_ok=True)
        label = "retry" if spec["retry"] == "success" else "candidate"
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            data = Path(tmp)
            path = data / "candidate.zip"
            ref = self.download(spec, label, path, 5 * 1024**3)
            names = ["windows/" + n for n in (*flow.FILES[flow.WIN], "BUILD-INFO.json", "SHA256SUMS.txt")]
            (data / "windows").mkdir()
            check_archive(path, ref["archive_sha256"], names + ["build.json"], data)
            info = read(data / "build.json")
            observed = build_info(data / "windows", self.ctx, plan)
            require(info["build_attempt"] == ref["build_attempt"] and info["tools"]
                    and re.fullmatch("[a-f0-9]{64}", info["packages_sha256"])
                    and all(info[k] == value for k, value in observed.items()), "候选内层记录与实际内容不符")
            require(not (base / "windows").exists(), "拒绝覆盖已有候选")
            (data / "windows").rename(base / "windows")
            return dict(**ref, build=info)

    def jobs(self):
        """Per-attempt endpoint avoids mistaking old successes for cancelled retries."""
        run = self.ctx["run_id"]
        result = {}
        for number in range(1, attempt() + 1):
            rows = self.get(f"runs/{run}/attempts/{number}/jobs?per_page=100")
            require(rows["total_count"] == len(rows["jobs"]), "作业列表不完整")
            seen = set()
            for job in rows["jobs"]:
                if job["name"].startswith("test-"):
                    effective = job.get("run_attempt") or number
                    by_attempt = result.setdefault(job["name"][5:], {})
                    require(job["name"] not in seen and 1 <= effective <= number and job["run_id"] == run,
                            "作业身份重复或错误")
                    seen.add(job["name"])
                    if by_attempt and same_execution(by_attempt[max(by_attempt)], job):
                        continue
                    require(effective == number, "不能把变更的执行信息归到旧作业")
                    by_attempt[effective] = job
        return result

    def receipt(self, group, number):
        label = f"result-{group}"
        name = f"{label}-{self.ctx['run_id']}-{number}"
        data = self.get(f"runs/{self.ctx['run_id']}/artifacts?name={name}&per_page=100")
        selected, = [x for x in data["artifacts"] if x["name"] == name]
        return self.document(dict(id=selected["id"], digest=selected["digest"], attempt=number),
                             label, "results.json")


def test_group(ctx, plan, group, *, candidate=None, history_rows=None):
    suites, installs = groups(plan)
    items = (suites | installs)[group]
    installed = group in installs
    result = dict(**ctx, plan_sha256=plan["digest"], job=group, attempt=attempt(), results=[])
    if installed:
        result["candidate"] = candidate if candidate is not None else read(temp() / "candidate.json")
        result["history"] = history_rows if history_rows is not None else [
            read(p) for p in sorted(temp().glob("history-*.json"))]
    for t in items:
        if t["id"] == "windows:static":
            args = ["git", "diff", "--check", plan["baseline"], ctx["commit"]]
            print(" ".join(args), flush=True)
        elif group == "rust":
            args = ["cargo", "test", "--locked", "--manifest-path", "desktop/tauri/src-tauri/Cargo.toml"]
        else:
            require(re.fullmatch(r"work/audit/verify_\w+\.py", t["script"]), "计划脚本路径异常")
            args = [sys.executable, t["script"]]
            if installed:
                args += ["--job", group, str(temp() / "wamx-install-check"),
                         str(ROOT / "dist-release" / ctx["commit"] / "windows")]
        print("::group::" + t["id"], flush=True)
        started = time.monotonic()
        code = subprocess.run(args, cwd=ROOT).returncode
        print("::endgroup::", flush=True)
        result["results"].append(dict(id=t["id"], status="passed" if code == 0 else "failed",
                                      exit_code=code, seconds=round(time.monotonic() - started, 3)))
        write(temp() / "results.json", result)
    require(all(t["status"] == "passed" for t in result["results"]), group + " 有未通过项")
    return result


def reconcile(ctx, plan, group, items, candidate, number, row):
    require(all(row[k] == v for k, v in ctx.items()) and row["plan_sha256"] == plan["digest"]
            and row["job"] == group and row["attempt"] == number, "测试记录来源错误")
    require(sorted(t["id"] for t in row["results"]) == sorted(t["id"] for t in items),
            "组内项目缺失或重复")
    if items[0]["mode"] in INSTALL:
        ref = row["candidate"]
        require(candidate and all(ref[k] == v for k, v in candidate.items())
                and ref["build"]["plan_sha256"] == plan["digest"]
                and all(ref["build"][k] == v for k, v in ctx.items()), "测试使用了其他候选")
        def identity(source):
            return tuple(source[k] for k in ("name", "platform", "version", "kind", "size",
                                             "sha256", "commit", "manifest_sha256"))
        actual = {identity(s) for s in row["history"] if s["ok"]}
        expected = {identity(s) for s in plan["history"] if s["required"]
                    and s["platform"] == "windows" and s["version"] == group}
        require(actual == expected and len(actual) == len(row["history"]), "历史输入缺少或错误")
    for t in row["results"]:
        require(t["status"] in {"passed", "failed"} and (t["exit_code"] == 0) == (t["status"] == "passed"),
                f"{t['id']} 覆盖或退出码不符")


def collect(api, plan, report, candidate):
    suites, installs = groups(plan)
    jobs = api.jobs()
    assigned = set()
    for group, items in (suites | installs).items():
        assigned.update(t["id"] for t in items)
        number, job = 0, {}
        try:
            number = max(jobs[group])
            job = jobs[group][number]
            receipt = api.receipt(group, number)
            reconcile(api.ctx, plan, group, items, candidate, number, receipt)
            if group in installs:
                build = receipt["candidate"]["build"]
                require(report.setdefault("build", build) == build, "作业使用的包文件摘要不同")
                report["history"].extend(receipt["history"])
            # An assertion failure cannot be erased by rerunning the same source.
            for old, previous in jobs[group].items():
                if old < number and previous["conclusion"] == "failure":
                    prior = api.get(f"jobs/{previous['id']}")
                    if any(s["name"] == "Execute tests" and s["conclusion"] == "failure"
                           for s in prior["steps"]):
                        report["errors"].append(f"{group} 第 {old} 次断言失败，需新提交")
            for t in receipt["results"]:
                report["results"].append(dict(**t, job=group, attempt=number, log=job["html_url"]))
                if t["status"] != "passed":
                    report["errors"].append(t["id"])
            if job["conclusion"] != "success":
                report["errors"].append(f"{group}: {job['conclusion']}")
        except Exception as exc:
            status = job.get("conclusion") or "untested"
            if status == "success":
                status = "invalid"
            report["errors"].append(f"{group}: {status} ({type(exc).__name__})")
            for t in items:
                report["results"].append(dict(id=t["id"], job=group, attempt=number,
                                              status=status, log=job.get("html_url")))
    report["not_executed_by_this_workflow"] = sorted(set(plan["required"]) - assigned)


def summary(api, needs):
    errors = [f"{k}: {v['result']}" for k, v in needs.items() if v["result"] != "success"]
    report = dict(**api.ctx, attempt=attempt(), results=[], history=[], errors=errors, eligible_for_signing=False)
    try:
        plan = api.restore_plan(needs["plan"]["outputs"])
        report.update(plan_sha256=plan["digest"], baseline=plan["baseline"], baseline_version=plan["baseline_version"])
        candidate = None
        if needs["build"]["result"] == "success":
            spec = needs["build"]["outputs"]
            candidate = api.metadata(spec, "retry" if spec["retry"] == "success" else "candidate")
            report.update(candidate)
        collect(api, plan, report, candidate)
    except Exception as error:
        errors.append("汇总中断 " + type(error).__name__)
        raise
    finally:
        report["windows_automation_passed"] = not errors
        write(temp() / "windows-summary.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    require(not errors, "Windows 演练有未完成项")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "restore-plan", "record", "history", "receive", "test", "summary"])
    parser.add_argument("args", nargs="*")
    cli = parser.parse_args()
    ctx = context()
    api = GitHub(ctx)
    if cli.action == "freeze":
        freeze(ctx)
    elif cli.action == "restore-plan":
        write(temp() / "release-plan.json", api.restore_plan(json.loads(ENV["FROZEN"])))
    elif cli.action == "history":
        history(*cli.args)
    elif cli.action == "summary":
        summary(api, json.loads(ENV["NEEDS"]))
    else:
        import release_plan
        plan = read(temp() / "release-plan.json")
        release_plan.verify_plan(plan)
        require(plan["candidate"] == ctx["commit"], "提交与计划不同")
        if cli.action == "record":
            record(ctx, plan)
        if cli.action == "receive":
            ref = api.receive(json.loads(ENV["BUILD"]), plan, ROOT / "dist-release" / ctx["commit"])
            write(temp() / "candidate.json", ref)
        if cli.action == "test":
            test_group(ctx, plan, *cli.args)


if __name__ == "__main__":
    main()
