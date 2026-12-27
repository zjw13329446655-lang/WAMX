"""Compare 36 Windows source regressions on disposable snapshots. Never package or sign."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "work/audit"))
from verify_release_plan import Samples, rp
import release_ci as ci
from release_evidence import digest, require

REPOSITORY = "zjw13329446655-lang/WAMX-release-rehearsal-20261227"
WORKFLOW = ".github/workflows/compare-isolated.yml"
OVERLAY = (".github", "tools", "work/audit")
LIMIT = 480
# Reviewed product plans from signed baselines. Each tuple pins the product commit,
# original plan, and recomputed plan after the IPC and cross-screen coverage changes.
FIXTURES = {
    "style": ("2896da3b3166f15f4d909510763f594bb10ba30e",
              "3207fcf2a74f9d31c3fc2d7828b43af29214964755e5673561cec76f43e6bb4b",
              "346dabe23f904f39eaabe03ab0ecb70075a06833fef616194cba91198e6e8090"),
    "replay": ("ab77af6f1f12d002edbe8a35140d262736f6286f",
               "c26d45a5114d36ae486ce1444d905ed4b6ff97216af46743e816e1f2c30320b1",
               "a7e5482548dd8f324b0d3acf17ace915898b270554a472db8be5ce76e0c9afcc"),
}


def now():
    return datetime.now(timezone.utc).isoformat()


def emit(name, data):
    print(name, json.dumps(data, separators=(",", ":"), allow_nan=False), flush=True)


def blob(root, commit, path):
    return subprocess.check_output(["git", "show", commit + ":" + path], cwd=root)


def origin():
    env = os.environ
    head = env["GITHUB_SHA"]
    ref = f"refs/heads/codex/isolated-comparison/{head}"
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    require(sys.platform == "win32" and env["RUNNER_ENVIRONMENT"] == "github-hosted" and
            env["GITHUB_ACTIONS"] == "true" and env["GITHUB_EVENT_NAME"] == "push" and
            env["GITHUB_REPOSITORY"] == event["repository"]["full_name"] == REPOSITORY and
            event["repository"]["private"] is True and event["ref"] == env["GITHUB_REF"] == ref and
            env["GITHUB_WORKFLOW_REF"] == f"{REPOSITORY}/{WORKFLOW}@{ref}" and
            event["after"] == env["GITHUB_WORKFLOW_SHA"] == ci.flow.check_source() == head,
            "only a private hosted push of the exact comparison commit is allowed")
    return head


def fixture(sample, case, head):
    """Rebuild the two historical products, then overlay only the pinned engineering trees."""
    git = sample.git
    git("config", "core.autocrlf", "false")
    product_plan = sample.example(case)
    if case == "style":
        # Preserve the exact two Mac fixture commits without publishing their refs.
        parent = sample.base
        author = "WAMX rehearsal <fixture@localhost> 1798357452 +0800"
        for suffix, msg in (("^", "dock shadow only"), ("", "sync six fields, isolated only")):
            tree = git("rev-parse", product_plan["candidate"] + suffix + "^{tree}")
            raw = f"tree {tree}\nparent {parent}\nauthor {author}\ncommitter {author}\n\nfixture: {msg}\n"
            parent = git("hash-object", "-t", "commit", "-w", "--stdin", data=raw.encode())
        product_plan = rp.build_plan(sample.root, parent, sample.original, notes=product_plan["notes"])
    product, original, expected = FIXTURES[case]
    require(product_plan["candidate"] == product and product_plan["digest"] == expected,
            "the historical fixture or product plan changed")
    # Samples materializes both signed pairs in its temporary repo. Keep them outside checkout.
    signed = (sample.original if case == "style" else sample.previous).parent
    for path in (sample.original.parent, sample.previous.parent):
        path.rename(sample.root.parent / path.name)
    signed = sample.root.parent / signed.name
    rp.revalidate(product_plan, sample.root, signed)
    git("read-tree", product)
    git("restore", "--source=" + head, "--staged", "--", *OVERLAY)
    tree = git("write-tree")
    commit = head
    if tree != git("rev-parse", head + "^{tree}"):
        author = "WAMX isolated comparison <paired@example.invalid> 946684800 +0000"
        msg = f"Isolated {case} regression only\n\nProduct: {product}\nEngineering: {head}\n"
        raw = f"tree {tree}\nparent {product}\nauthor {author}\ncommitter {author}\n\n{msg}"
        commit = git("hash-object", "-t", "commit", "-w", "--stdin", data=raw.encode())
    git("read-tree", "--empty")
    git("checkout", "--quiet", "--detach", commit)
    require(not git("remote") and not git("diff", "--name-only", product, commit, "--", ".",
                                         *(":(exclude)" + p for p in OVERLAY)), "unexpected product changes")
    subtrees = {p: git("rev-parse", head + ":" + p) for p in OVERLAY}
    require(all(git("rev-parse", commit + ":" + p) == v for p, v in subtrees.items()),
            "engineering tree mismatch")
    plan = rp.build_plan(sample.root, commit, signed, notes=product_plan["notes"], full=True)
    rp.revalidate(plan, sample.root, signed)
    require(plan["baseline"] == product_plan["baseline"] and plan["mode"] == "full"
            and plan["manifest_sha256"] == product_plan["manifest_sha256"], "inconsistent execution plan")
    suites, _ = ci.groups(plan)
    scripts = {t["id"]: t for t in product_plan["tests"]
               if t["platform"] == "windows" and t["mode"] == "regression" and t["required"]}
    workflow = blob(sample.root, product, ".github/workflows/windows-build.yml").decode("utf-8")
    groups = {"legacy": ["windows:" + name for name in re.findall(r"'(verify_\w+)'", workflow)]}
    groups.update({g: [t["id"] for t in suites[g]] for g in ci.DOMAINS})
    require({g: len(ids) for g, ids in groups.items()} == {"legacy": 36, "platform": 15, "editing": 13, "delivery": 8}
            and len(scripts) == 36 and set(groups["legacy"]) == set(scripts) ==
            {k for g in ci.DOMAINS for k in groups[g]}, "regression inventory mismatch")
    hashes = {}
    for key, entry in scripts.items():
        path = entry["script"]
        require(path == "work/audit/" + key.split(":")[1] + ".py", "script identity mismatch")
        hashes[key] = hashlib.sha256(blob(sample.root, head, path)).hexdigest()
    identity = dict(case=case, engineering=head, subtrees=subtrees, product=product, original_plan=original,
                    product_plan=expected, planner_sha256=product_plan["planner_sha256"],
                    baseline=plan["baseline"], manifest=plan["manifest_sha256"], execution_commit=commit,
                    execution_tree=tree, execution_plan=plan["digest"], groups_sha256=digest(groups),
                    script_limit=LIMIT, eligible_for_signing=False)

    def verify():
        require(git("rev-parse", "HEAD") == commit and not git("status", "--porcelain"),
                "disposable source changed")
        for key, entry in scripts.items():
            path = sample.root / entry["script"]
            require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == hashes[key],
                    "script changed " + key)
        rp.revalidate(plan, sample.root, signed)

    verify()
    return dict(identity=identity, groups=groups, hashes=hashes), scripts, verify


def skip_markers(lines):
    pattern = (r"(?i)^\s*(?:SKIP(?:PED)?\b|OK \(skipped=[1-9]|test_.*\.\.\. skipped\b|[1-9]\d* skipped\b)"
               r"|CDP 模拟不可用[（(]跳过[）)]")
    return [line[:240] for line in lines if re.search(pattern, line)]


def measure(repo, key, script, expected):
    """Keep a failed test red and continue collecting the other original exit codes."""
    require(hashlib.sha256((repo / script).read_bytes()).hexdigest() == expected, "script changed " + key)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "ACTIONS_", "COS_", "TENCENT_"))}
    env.update(PYTHONPATH=str(repo / "backend"), PYTHONDONTWRITEBYTECODE="1", WAMX_JY_SESSION="",
               WAMX_UPDATE_DISABLE="1", HF_HUB_OFFLINE="1")
    if key == "windows:verify_update_core":
        env.pop("WAMX_UPDATE_DISABLE")
    start = now()
    timer = time.monotonic()
    code, error = None, ""
    print("::group::" + key, flush=True)
    with tempfile.TemporaryFile() as log:
        try:
            result = subprocess.run([sys.executable, "-B", "-u", script], cwd=repo, env=env,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=LIMIT)
            code = result.returncode
            if code:
                error = f"exit={code}"
        except subprocess.TimeoutExpired:
            error = f"timeout={LIMIT}s"
        except OSError as exc:
            error = f"{type(exc).__name__}: {exc}"
        elapsed = round(time.monotonic() - timer, 5)
        log.seek(0)
        raw = log.read()
    lines = raw.decode("utf-8", "replace").splitlines()
    for line in lines:
        print("|", line)
    print("::endgroup::", flush=True)
    markers = skip_markers(lines)
    return dict(id=key, sha256=expected, code=code, seconds=elapsed, start=start, error=error,
                log_sha256=hashlib.sha256(raw).hexdigest(), skipped=markers)


def run(case, head, dry):
    with tempfile.TemporaryDirectory(dir=None if dry else os.environ["RUNNER_TEMP"]) as temp:
        sample = Samples(Path(temp))
        expected, scripts, verify = fixture(sample, case, head)
        if dry:
            emit("DRY", expected)
            return 0
        group = os.environ["GROUP"]
        rows = []
        stamp = dict(**expected["identity"], group=group, run=int(os.environ["GITHUB_RUN_ID"]),
                     attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]), start=now())
        emit("FROZEN", stamp)
        for key in expected["groups"][group]:
            row = measure(sample.root, key, scripts[key]["script"], expected["hashes"][key])
            rows.append(row)
            emit("MEASURE", row)
        end = now()
        verify()
        emit("RECEIPT", dict(**stamp, end=end, count=len(rows), rows_sha256=digest(rows), clean=True))
        return int(any(row["code"] != 0 or row["error"] for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="offline verification of both sample plans and trees")
    args = parser.parse_args()
    if args.dry_run:
        head = rp._git(ROOT, "rev-parse", "HEAD").strip()
        for case in FIXTURES:
            run(case, head, True)
        return 0
    return run(os.environ["SAMPLE"], origin(), False)


if __name__ == "__main__":
    sys.exit(main())
