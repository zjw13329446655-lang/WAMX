"""全量发布入口。CI 只作验收，本机独立复算并登记回执，不产生签发授权。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import release_ci as ci
import release_evidence as ev
import release_plan as plans
from release_evidence import require

flow = ci.flow
WORKFLOW = ".github/workflows/windows-build.yml"
MIRROR = "zjw13329446655-lang/WAMX-release-rehearsal-20261227"
MIRROR_ID = 1513474957
# 只列会被打包程序、工作流或测试夹具直接读取的非套件文件。
ASSETS = {
    "WAMX.spec", "WAMX-mac.spec", "run_wamx.py", "tools/release_history.json",
    "tools/release_tests.json", "tools/release_entry.py", "tools/release_ci.py",
    "tools/release_local.py", "tools/release_cache.py", "tools/release_pipeline.py",
    "tools/release_gate.py", "tools/release_retention.py", "tools/release_evidence.py", "tools/release_plan.py",
    "tools/release_promotion.py", "tools/release_model.py", "tools/build_windows_tauri.ps1",
    "tools/build_mac_tauri.sh", "tools/release_parts.py", "tools/wamx_update_release.py",
    "tools/wamx_update_upload.py", "tools/wamx_update_key.py", "work/audit/fixtures/observe_legacy.js",
    "tools/fetch_ffmpeg_win.ps1", "tools/windows_build.py", WORKFLOW, ci.WORKFLOW,
    ".github/actions/wamx-history/action.yml", ".github/actions/wamx-tools/action.yml",
    "work/audit/clip_webkit.swift", "work/audit/fixtures/legacy_media.sql",
    "work/audit/fixtures/agent_packaged.py",
    "work/audit/fixtures/seed_library.py", "work/audit/fixtures/webview_selection.js",
    "work/audit/fixtures/window_probe.cjs", "vendor/margin-license/sdk/license/Cargo.toml",
    "samples/sA.mp4", "samples/sB.mp4", "samples/sC.mp4", "samples/sample_source.mp4",
    *plans.VERSION_FILES,
}


def check_assets(repo, head):
    tracked = set(plans._git(repo, "ls-tree", "-rz", "--name-only", head).split("\0"))
    missing = sorted(ASSETS - tracked)
    require(not missing, f"发布依赖缺失 {missing}")
    require(plans._git(repo, "rev-parse", "--is-shallow-repository").strip() == "false",
            "发布验收需要完整 Git 历史")
    for version in ("0.9.11", "0.9.12", "0.9.13"):
        plans._git(repo, "merge-base", "--is-ancestor", ci.cache.package(version).commit, head)


def full_scope(plan):
    """CI 不读取本机更新文案。只剔除建议和解释，执行命令、历史包、依赖与来源全部绑定。"""
    plans.verify_plan(plan)
    require(not plan["blockers"] and plan["engineering"] and plan["level"] != "L0"
            and plan["required"] == [t["id"] for t in plan["tests"]],
            f"全量计划被阻断 {plan['blockers']}")
    for platform, count in (("windows", 36), ("mac", 49)):
        rows = [t for t in plan["tests"] if t["platform"] == platform]
        require({t["id"] for t in rows if t["mode"] == "base"} ==
                {f"{platform}:B{i:02}" for i in range(1, 11)}
                and sum(t["mode"] == "regression" for t in rows) >= count, "基础项或完整回归缺失")
    ci.groups(plan)
    identity = {k: plan[k] for k in ("schema", "rules_version", "catalog_sha256", "planner_sha256",
                "candidate", "version", "baseline", "baseline_version", "manifest_sha256", "required", "post_release")}
    for kind in ("tests", "history"):
        identity[kind] = [{k: v for k, v in t.items() if k not in ("suggested", "reason")} for t in plan[kind]]
    return ev.digest(identity)


def archived_plan(repo, head, *, replay=False):
    check_assets(repo, head)
    history = ev.read(ci.cache.HISTORY)
    version = "0.9.12" if replay else max(history, key=flow.update.parse_version)
    with tempfile.TemporaryDirectory() as name:
        path = Path(name) / "manifest.json"
        ev.write(path, history[version]["manifest"])
        path.with_suffix(".json.minisig").write_bytes(history[version]["signature"].encode())
        plan = plans.build_plan(repo, head, path)
    full_scope(plan)
    require(plan["baseline"] == ci.cache.package(version).commit and plan["version"] == flow.VERSION,
            "签名归档或候选版本错误")
    return plan


def newer(plan):
    require(flow.update.parse_version(plan["version"]) > flow.update.parse_version(plan["baseline_version"]),
            "候选版本须高于已签名基线，禁止重复发布或降级")


def local_plan(base, head, notes=None, *, repo=None):
    """只使用本地已验签的回退快照。相同输入可重入，任何变化均保留原记录。"""
    repo = repo or flow.ROOT
    manifest = base / "previous-stable/manifest.json"
    path = base / "release-plan.json"
    require(manifest.is_file(), "须先保存 previous-stable 已签名基线和回退文件")
    existing = ev.read(path) if path.exists() else None
    if existing is not None:
        plans.revalidate(existing, repo, manifest)
        plan = existing
        require(plan["candidate"] == head and (notes is None or plan["notes"] == notes.strip()),
                "原计划候选或说明不同，禁止覆盖")
    else:
        require(notes and notes.strip(), "须先用 plan --notes 冻结完整计划")
        plan = plans.build_plan(repo, head, manifest, notes=notes.strip())
    require(plan["notes"].strip(), "需要填写更新说明")
    scope = full_scope(plan)
    newer(plan)
    require(full_scope(archived_plan(repo, head)) == scope, "本地快照与托管归档执行范围不一致")
    if existing is None:
        plans.freeze(plan, base)
    else:
        require((base / "发布验收计划.md").read_bytes() == plans.summary(plan).encode(), "计划说明缺失或已修改")
    print(f"完整必测 {len(plan['required'])} 项，建议 {len(plan['suggested'])} 项，仅供对照。范围 {scope}")
    return plan


def context():
    env = os.environ
    head, repo, ref = env["GITHUB_SHA"], env["GITHUB_REPOSITORY"], env["GITHUB_REF"]
    event = ev.read(Path(env["GITHUB_EVENT_PATH"]))
    info = event["repository"]
    require(env["RUNNER_ENVIRONMENT"] == "github-hosted" and env["GITHUB_WORKFLOW_SHA"] == head
            and env["GITHUB_WORKFLOW_REF"] == f"{repo}/{WORKFLOW}@{ref}" and flow.check_source() == head
            and info["full_name"] == repo and int(env["GITHUB_REPOSITORY_ID"]) == info["id"],
            "拒绝错误工作流或提交")
    if repo == MIRROR:
        require(info["private"] is True and info["id"] == MIRROR_ID and env["GITHUB_EVENT_NAME"] == "push"
                and event["created"] is True and ref == f"refs/heads/codex/isolated-check/{head}",
                "仅允许私有镜像的新建独立检查分支")
    else:
        require(repo == flow.REPO and ref == "refs/heads/main"
                and env["GITHUB_EVENT_NAME"] in ("push", "workflow_dispatch"), "须为正式仓库主线")
    return dict(repository=repo, commit=head, workflow=WORKFLOW, run_id=int(env["GITHUB_RUN_ID"]))


def freeze(ctx):
    replay = ctx["repository"] == MIRROR
    plan = archived_plan(flow.ROOT, ctx["commit"], replay=replay)
    newer(plan)
    suites, installs = ci.groups(plan)
    ci.outputs(digest=plan["digest"], scope=full_scope(plan), suites=json.dumps(list(suites)),
               installs=json.dumps(list(installs)), attempt=ci.attempt())
    plans.freeze(plan, ci.temp() / "frozen-plan")
    print(f"scope={full_scope(plan)} required={len(plan['required'])} advice={len(plan['suggested'])}")


def regressions(api, plan):
    suites, _ = ci.groups(plan)
    jobs = api.jobs()
    results = []
    for group in [*suites, "packages"]:
        attempts = jobs[group]
        for n, job in attempts.items():
            if job["conclusion"] == "failure":
                previous = api.get(f"jobs/{job['id']}")
                require(not any(s["name"] == "Execute tests" and s["conclusion"] == "failure"
                                for s in previous["steps"]), f"{group} 第 {n} 次断言失败，须新提交")
        if group == "packages":
            continue
        number = max(attempts)
        require(attempts[number]["conclusion"] == "success", f"{group} 尚未通过")
        row = api.receipt(group, number)
        ci.reconcile(api.ctx, plan, group, suites[group], None, number, row)
        require(all(t["status"] == "passed" for t in row["results"]), f"{group} 有未通过项")
        results.append(row)
    ev.write(ci.temp() / "regression-results.json", results)


def install(ctx, plan):
    """公开仓库全程在同一临时机保管候选。每条安装路径单独检查空目录及来源。"""
    folder = flow.ROOT / "dist-release" / ctx["commit"] / "windows"
    candidate = dict(build=ci.build_info(folder, ctx, plan))
    rows = ev.read(ci.temp() / "regression-results.json")
    _, installs = ci.groups(plan)
    for group in installs:
        inputs = [ev.read(p) for p in sorted((ci.temp() / "verified" / group).glob("history-*.json"))]
        rows.append(ci.test_group(ctx, plan, group, candidate=candidate, history_rows=inputs))
    require(candidate["build"] == ci.build_info(folder, ctx, plan), "试装前后包摘要不一致")
    report = dict(**ctx, attempt=ci.attempt(), scope=full_scope(plan), plan=plan["digest"],
                  files=candidate["build"]["files"], groups=rows)
    verified_results(report, ctx, ci.attempt(), plan, report["files"])
    ev.write(ci.temp() / "windows-results.json", report)


def verified_results(report, ctx, number, plan, files):
    """同一校验逻辑用于公开交付前和本机接收后。永不把人工项或 Mac 项记为通过。"""
    require(ctx["repository"] == flow.REPO and ctx["workflow"] == WORKFLOW
            and ctx["commit"] == plan["candidate"] and all(report[k] == v for k, v in ctx.items())
            and report["attempt"] == number and report["scope"] == full_scope(plan)
            and report["plan"] == plan["digest"] and report["files"] == files, "验收来源或范围不符")
    suites, installs = ci.groups(plan)
    expected = suites | installs
    require(sorted(r["job"] for r in report["groups"]) == sorted(expected), "验收分组缺失或重复")
    results = []
    candidate = None
    for row in report["groups"]:
        group, attempt = row["job"], row["attempt"]
        require(type(attempt) is int and 1 <= attempt <= number, "验收尝试号异常")
        if group in installs:
            require(attempt == number and row["candidate"]["build"]["files"] == files, "试装所用候选错误")
            if candidate is None:
                candidate = row["candidate"]
        ci.reconcile(ctx, plan, group, expected[group], candidate, attempt, row)
        for t in row["results"]:
            require(t["status"] == "passed" and type(t["exit_code"]) is int and t["exit_code"] == 0
                    and type(t.get("seconds")) in (float, int) and 0 <= t["seconds"] < 24 * 3600,
                    "托管验收缺少成功退出码")
            results.append((t, group, attempt))
    return results


def fetch_report(gh, run, artifacts, plan, dest):
    """仅在正式仓库的成功运行及其平铺四文件归档已独立核对后使用。"""
    number, head = run["run_attempt"], run["head_sha"]
    name = f"windows-results-{run['id']}-{number}"
    artifact, = [a for a in artifacts if a["name"] == name]
    src = artifact["workflow_run"]
    require(src["id"] == run["id"] and src["head_sha"] == head and src["head_branch"] == "main"
            and src["repository_id"] == src["head_repository_id"] == run["repository"]["id"]
            and artifact["expired"] is False and artifact["created_at"] >= run["run_started_at"]
            and 0 < artifact["size_in_bytes"] <= 8 * 1024**2 and artifact["digest"].startswith("sha256:"),
            "验收回执过期或来源错误")
    path = dest.parent / "windows-results.zip"
    with path.open("xb") as stream:
        subprocess.run([gh, "api", f"repos/{flow.REPO}/actions/artifacts/{int(artifact['id'])}/zip"],
                       stdout=stream, timeout=120, check=True)
    require(path.stat().st_size == artifact["size_in_bytes"], "回执大小错误")
    ev.check_archive(path, artifact["digest"][7:], ["windows-results.json"], path.parent)
    report_path = path.parent / "windows-results.json"
    report = ev.read(report_path)
    hosted = archived_plan(flow.ROOT, head)
    require(full_scope(hosted) == full_scope(plan), "本机计划和托管执行范围不一致")
    ctx = dict(repository=flow.REPO, commit=head, workflow=WORKFLOW, run_id=run["id"])
    verified_results(report, ctx, number, hosted, ev.files(dest))
    return report_path


def import_report(base, plan, build, *, verify_only=False):
    """从经正式入口验证并保存摘要的原始结果逐项登记，可在登记中断后继续。"""
    require(isinstance(build.get("results_sha256"), str) and len(build["results_sha256"]) == 64
            and all(c in "0123456789abcdef" for c in build["results_sha256"]), "缺少正式托管验收摘要")
    path = base / "archives" / (build["results_sha256"] + ".json")
    require(not path.is_symlink() and ev.sha(path) == build["results_sha256"], "原始验收记录缺失或损坏")
    report = ev.read(path)
    hosted = archived_plan(flow.ROOT, build["commit"])
    require(full_scope(hosted) == full_scope(plan), "登记时验收范围改变")
    ctx = dict(repository=flow.REPO, commit=build["commit"], workflow=build["workflow"],
               run_id=int(build["run_id"]))
    results = verified_results(report, ctx, build["attempt"], hosted, build["files"])
    tests = {t["id"]: t for t in plan["tests"]}
    for item, job, number in results:
        bound = ev.binding(plan, tests[item["id"]], {"windows": build})
        last = ev.latest(base, bound)
        if last["status"] == "passed":
            require(last["run_id"] == build["run_id"] and last["job"] == job and last["attempt"] == number
                    and last["log_sha256"] == build["results_sha256"], "同项已有其他来源的回执")
            continue
        require(not verify_only, "正式回执尚未登记")
        require(last["status"] == "untested" and "evidence" not in last, f"需人工复核 {item['id']}")
        ev.record(base, bound, run=build["run_id"], job=job, attempt=number, status="passed",
                  log=path, exit_code=item["exit_code"], elapsed=item["seconds"])
    print(f"已核对 Windows 回执 {len(results)} 项。基础项、专项和 Mac 仍须独立验收。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "restore", "test", "history", "collect", "install", "check"))
    parser.add_argument("args", nargs="*")
    args = parser.parse_args()
    ctx = context()
    if args.action == "freeze":
        freeze(ctx)
        return
    api = ci.GitHub(ctx)
    path = ci.temp() / "release-plan.json"
    if args.action == "restore":
        frozen = json.loads(os.environ["FROZEN"])
        plan = api.restore_plan(frozen)
        require(full_scope(plan) == frozen["scope"], "冻结范围错误")
        newer(plan)
        ev.write(path, plan)
        return
    plan = ev.read(path)
    require(plan["candidate"] == ctx["commit"] and full_scope(plan) == os.environ["EXPECTED_SCOPE"],
            "执行时计划与冻结范围不同")
    newer(plan)
    if ctx["repository"] == MIRROR:
        require(args.action == "check", "私库检查不得构建正式包")
        # 仅验证接入改动，不能写正式回执，也不会执行候选构建和历史下载。
        require(full_scope(archived_plan(flow.ROOT, ctx["commit"], replay=True)) == full_scope(plan),
                "镜像重算失败")
        for name in ("release_ci", "windows_update", "update_core", "library_controls_ui", "jianying_ui"):
            print(f"::group::verify_{name}", flush=True)
            subprocess.run([sys.executable, f"work/audit/verify_{name}.py"], cwd=flow.ROOT, check=True)
            print("::endgroup::", flush=True)
        print(f"PASS isolated integration scope={full_scope(plan)} required={len(plan['required'])}")
    elif args.action == "collect":
        regressions(api, plan)
    elif args.action == "test":
        group, = args.args
        require(group in ci.groups(plan)[0], "仅允许完整回归组")
        ci.test_group(ctx, plan, group)
    elif args.action == "history":
        version, kind = args.args
        require(version in ci.groups(plan)[1] and version != "fresh", "历史版本未登记")
        ci.history(version, kind, receipt_dir=ci.temp() / "verified" / version)
    elif args.action == "install":
        install(ctx, plan)
    else:
        raise ValueError("入口与工作流不匹配")


if __name__ == "__main__":
    main()
