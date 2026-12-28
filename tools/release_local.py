"""Run the frozen Mac regression list in an isolated checkout. Never build or sign."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import release_evidence as ev
from release_gate import exclusive


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, encoding="utf-8").strip()


def check(repo, head):
    ev.require(git(repo, "rev-parse", "HEAD") == head and not git(repo, "status", "--porcelain"),
               "需要与计划相同的干净独立副本")
    ev.require(not any((repo / path).exists() for path in
                       ("library", "output", "work/.keys", "work/.data", "window-state.json")),
               "请使用不含资料、授权或密钥的隔离副本")


def isolated_env(repo, tmp, name):
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k in {
        "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "SHELL", "TERM", "__CF_USER_TEXT_ENCODING", "SYSTEMROOT",
        "PLAYWRIGHT_BROWSERS_PATH", "QCMIX_FFMPEG_DIR", "XPC_FLAGS", "XPC_SERVICE_NAME"}}
    env.update(HOME=str(home), TMPDIR=os.environ.get("TMPDIR", "/tmp"), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=str(repo / "backend"), PYTHONNOUSERSITE="1",
               HF_HUB_OFFLINE="1", WAMX_JY_SESSION="", RUN=str(tmp),
               PLAYWRIGHT_BROWSERS_PATH=env.get("PLAYWRIGHT_BROWSERS_PATH",
                                                str(Path.home() / "Library/Caches/ms-playwright")),
               WAMX_DATA_ROOT=str(tmp / "data"), QCMIX_DATA_ROOT=str(tmp / "data"),
               QCMIX_OUTPUT_DIR=str(tmp / "out"), QCMIX_LIBRARY_DIR=str(tmp / "library"),
               NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
    if name != "verify_update_core":
        env["WAMX_UPDATE_DISABLE"] = "1"
    for key in ("RENAME", "CONTROLS", "ORDER", "DROP", "TRIM_CONTROLS", "G5",
                "DELIVERY", "INTERACTIONS", "DOCK", "CLIP"):
        env["WAMX_" + key + "_SHOTS"] = str(tmp / "shots")
    (tmp / "shots").mkdir()
    return env


def run_one(repo, base, plan, test, run, timeout):
    bound = ev.binding(plan, test, {})
    old = ev.latest(base, bound)
    if old["status"] in ("passed", "failed") or (old["status"] == "interrupted" and old["attempt"] >= 2):
        return dict(old, reused=True)
    rel = Path(test["script"])
    if test["id"] == "mac:static":
        name = "static"
        command = ["git", "diff", "--check", plan["baseline"], plan["candidate"]]
    else:
        sdk = test["id"] == "mac:test_release_parts" and rel == Path("work/audit/test_release_parts.py")
        ev.require(rel.parent == Path("work/audit") and (rel.name.startswith("verify_") or sdk)
                   and rel.suffix == ".py" and not (repo / rel).is_symlink(), "回归入口不符合目录")
        name = rel.stem
        command = [sys.executable, "-u", str(rel)]
        if sdk:
            # 缺少 SDK 的 unittest 会跳过传输层断言。与冻结的执行要求一致，先确认能导入。
            command = [sys.executable, "-u", "-c",
                       "import qcloud_cos, runpy, sys; sys.path.insert(0, 'work/audit'); "
                       "runpy.run_path('work/audit/test_release_parts.py', run_name='__main__')"]
    attempt = old.get("attempt", 0) + 1
    root = base / "sessions" / run / name
    root.mkdir(parents=True)
    log = root / "run.log"
    start = time.monotonic()
    print("START", run, name, attempt, flush=True)
    detail = ""
    with log.open("x", encoding="utf-8") as out:
        print(run, plan["candidate"], name, attempt, file=out, flush=True)
        try:
            code = subprocess.run(command, cwd=repo,
                                  env=isolated_env(repo, root, name), timeout=timeout, stdout=out,
                                  stderr=subprocess.STDOUT).returncode
            status = "passed" if code == 0 else "failed"
            if code:
                detail = f"exit={code}"
            if (code == 75 and test["id"] == "mac:verify_clip_webkit"
                    and rel == Path("work/audit/verify_clip_webkit.py")):
                out.flush()
                lines = log.read_bytes().splitlines()
                if (lines[-1:] == [b"WAMX_WEBKIT_COMPILE_TIMEOUT_BEFORE_LAUNCH"]
                        and not any(line.startswith(b"WKWebView fixture compiled") for line in lines)):
                    status, detail = "interrupted", "swiftc timeout before WKWebView launch"
        except (subprocess.TimeoutExpired, OSError) as exc:
            code, status, detail = None, "interrupted", str(exc)
        elapsed = time.monotonic() - start
        print(status, detail, elapsed, file=out)
    print(status, run, name, f"{elapsed:.2f}", flush=True)
    return dict(run=run, job=test["module"], attempt=attempt, status=status, log=log,
                elapsed=elapsed, exit_code=code, detail=detail)


def seal(repo, base, plan, tests, results):
    """Keep raw session logs private to the run until source and plan are rechecked."""
    with exclusive(base):
        check(repo, plan["candidate"])
        ev.require(ev.read(base / "release-plan.json") == plan, "本机回归期间计划变化")
        for test in tests:
            name = test["id"]
            receipt = results[name]
            if receipt["status"] == "invalid":
                continue
            bound = ev.binding(plan, test, {})
            reused = receipt.get("reused", False)
            if not reused:
                ev.record(base, bound, **receipt)
            results[name] = dict(ev.latest(base, bound), reused=reused)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 7))
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--engineering-only", action="store_true", help="只补工程检查，不代表完成全量回归")
    args = parser.parse_args()
    repo, base = args.repo.resolve(), args.base.resolve()
    ev.require(sys.platform == "darwin" and repo != Path(__file__).resolve().parents[1],
               "请使用独立的 Mac 验收副本")
    plan = ev.read(base / "release-plan.json")
    import release_entry
    release_entry.full_scope(plan)
    ev.require(git(Path(__file__).resolve().parents[1], "rev-parse", "HEAD") == plan["candidate"],
               "调度工具与验收提交不一致")
    check(repo, plan["candidate"])
    modes = {"static", "engineering"}
    if not args.engineering_only:
        modes.add("regression")
    tests = [t for t in plan["tests"] if t["platform"] == "mac" and t["mode"] in modes
             and t["id"] in plan["required"]]
    ev.require(tests, "计划内无本机回归")
    run = time.strftime("mac-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    started = time.monotonic()
    # Start historically slow suites early. Each test uses an independent HOME and data root.
    slow = ("verify_v463_s4s5_ui", "verify_interactions_ui", "verify_clips_ui")
    tests.sort(key=lambda t: Path(t["script"]).stem not in slow)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = {}
        # WebKit 真实播放期间不再同时打开其他测试窗口。遮挡和产品断言仍按失败记录。
        for webkit in (False, True):
            pending = {t["id"]: pool.submit(run_one, repo, base, plan, t, run, args.timeout)
                       for t in tests if (t["id"] == "mac:verify_clip_webkit") == webkit}
            for name, future in pending.items():
                try:
                    results[name] = future.result()
                except Exception as exc:
                    results[name] = dict(status="invalid", detail=str(exc))
    seal(repo, base, plan, tests, results)
    elapsed = time.monotonic() - started
    report = dict(run=run, commit=plan["candidate"], plan=plan["digest"], results=results,
                  elapsed=elapsed, workers=args.workers,
                  total_seconds=sum(r.get("elapsed", 0) for r in results.values() if not r.get("reused")))
    ev.write(base / (run + ".json"), report)
    bad = [name for name, row in results.items() if row["status"] != "passed"]
    print(run, "seconds", elapsed, "failed", bad, flush=True)
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
