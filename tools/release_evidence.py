"""Local, append-only test receipts and content-bound candidate provenance.

This directory is trusted operator input. Only use it on the release machine.
CI archives are never allowed to carry a local acceptance decision.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

from release_model import sha


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8"))


def write(path, value):
    """Never expose a partially written receipt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write((json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode())
    os.replace(stream.name, path)


def files(folder):
    return {p.name: {"size": p.stat().st_size, "sha256": sha(p)}
            for p in sorted(folder.iterdir()) if p.is_file() and not p.is_symlink()}


def check_archive(path, expected, names, dest=None):
    """The exact archive is pinned independently of the per-file checksum list."""
    require(not path.is_symlink() and sha(path) == expected, "候选归档 SHA-256 不符")
    entries = {}
    with zipfile.ZipFile(path) as z:
        require(len(names) == len(z.namelist()) and set(z.namelist()) == set(names),
                "归档含意外文件或重复条目")
        for item in z.infolist():
            require(0 < item.file_size <= 5 * 1024**3, "归档文件大小异常")
            require(not set(item.filename.split("/")) & {"", ".", ".."}
                    and "\\" not in item.filename and ":" not in item.filename,
                    "归档条目路径异常")
            with z.open(item) as inp:
                if dest:
                    require((dest / item.filename).resolve().is_relative_to(dest.resolve()),
                            "拒绝从归档写到其他位置")
                    with (dest / item.filename).open("xb") as out:
                        shutil.copyfileobj(inp, out, 1024**2)
                else:
                    entries[item.filename] = {"size": item.file_size,
                                              "sha256": hashlib.file_digest(inp, "sha256").hexdigest()}
    return entries


def fingerprint(repo):
    names = ["pyproject.toml", "desktop/tauri/src-tauri/Cargo.lock", "tools/release_model.py",
             "backend/qcmix/model_files.py"]
    return digest({n: sha(repo / n) for n in names})


def register(base, platform, head, *, run, attempt, artifact, workflow, archive=None,
             archive_sha=None, expires=None, reason="", results=None):
    import release_pipeline as flow

    require(platform in flow.PLATFORMS and re.fullmatch("[0-9a-f]{40}", head), "候选身份错误")
    folder = base / platform
    require(not folder.is_symlink(), "不能复用链接目录")
    meta = flow.check_artifacts(folder, platform, head)
    inventory = files(folder)
    index = base / "builds" / (platform + ".json")
    archive_dir = base / "archives"
    archive_dir.mkdir(parents=True, exist_ok=True)
    if index.exists():
        require(reason.strip(), "再次构建需要说明原因")
    require(run and artifact and int(attempt) > 0 and workflow, "缺少构建来源")
    if platform == flow.WIN:
        require(archive and archive_sha and str(run).isdecimal() and str(artifact).isdecimal()
                and workflow == ".github/workflows/windows-build.yml", "须使用已核对的 Windows 制品")
        require(check_archive(archive, archive_sha, inventory) == inventory, "归档和接收目录内容不同")
        target = archive_dir / (archive_sha + ".zip")
        if archive != target and not target.exists():
            archive.replace(target)
    else:
        require(workflow == "local:build_mac" and not archive, "无效的 Mac 来源")
        with tempfile.TemporaryDirectory(dir=archive_dir) as tmp:
            path = Path(tmp) / "mac.zip"
            with zipfile.ZipFile(path, "x", allowZip64=True) as z:
                for name in inventory:
                    z.write(folder / name, name)
            archive_sha = sha(path)
            path.replace(archive_dir / (archive_sha + ".zip"))
    require(sha(archive_dir / (archive_sha + ".zip")) == archive_sha, "归档保存失败")
    info = dict(platform=platform, commit=head, run_id=str(run), attempt=int(attempt),
                artifact_id=str(artifact), workflow=workflow, archive_sha256=archive_sha,
                files=inventory, build_info=meta, dependencies=fingerprint(flow.ROOT),
                stored_at=time.time(), expires_at=expires, reason=reason)
    if results is not None:
        require(platform == flow.WIN and results.is_file() and not results.is_symlink(), "验收回执来源错误")
        info["results_sha256"] = sha(results)
        target = archive_dir / (info["results_sha256"] + ".json")
        if not target.exists():
            results.replace(target)
        require(not target.is_symlink() and sha(target) == info["results_sha256"], "回执保存失败")
    info["id"] = digest(info)
    if index.exists():
        previous = read(index)
        write(index.parent / "superseded" / (digest(previous) + ".json"), previous)
    write(index, info)
    return info


def verify_build(base, platform, head):
    import release_pipeline as flow

    build = read(base / "builds" / (platform + ".json"))
    require(type(build["attempt"]) is int and build["attempt"] >= 1
            and build["run_id"] and build["artifact_id"]
            and ((platform == flow.WIN and build["run_id"].isdecimal()
                  and build["artifact_id"].isdecimal()
                  and build["workflow"] == ".github/workflows/windows-build.yml")
                 or (platform == flow.MAC and build["workflow"] == "local:build_mac")),
            "构建工作流或编号不符")
    require(build["id"] == digest({k: v for k, v in build.items() if k != "id"})
            and build["platform"] == platform and build["commit"] == head
            and build["dependencies"] == fingerprint(flow.ROOT), f"{platform} 构建来源已变化")
    require(build["expires_at"] is None or time.time() < build["expires_at"], "候选已过期")
    folder = base / platform
    require(not folder.is_symlink() and flow.check_artifacts(folder, platform, head) == build["build_info"]
            and files(folder) == build["files"], f"{platform} 产物已替换")
    value = build["archive_sha256"]
    require(re.fullmatch("[0-9a-f]{64}", value)
            and check_archive(base / "archives" / (value + ".zip"), value, build["files"]) == build["files"],
            f"{platform} 归档损坏")
    return build


def binding(plan, test, builds):
    """Source-only regression survives a rebuild. Installed checks never do."""
    platform = test["platform"]
    independent = test["mode"] in ("regression", "engineering", "native", "static") or test.get("needs") == ["plan"]
    refs = {} if independent else {platform: builds[platform]["id"]}
    if test["id"].split(":")[-1] in ("B01", "B02", "B10"):
        refs = {p: builds[p]["id"] for p in ("mac", "windows")}
    sources = {item["name"]: item["sha256"] for item in plan["history"]
               if test.get("source") and item["version"] == test["source"]
               and item["platform"] == platform and item["required"]}
    return dict(id=test["id"], commit=plan["candidate"], plan=plan["digest"], command=test.get("command", ""),
                builds=refs, sources=sources)


def receipt_dir(base, name):
    return base / "evidence" / digest(name)


STATUSES = ("passed", "failed", "interrupted", "skipped", "cancelled", "partial", "untested", "n/a")


def record(base, bound, *, run, job, attempt, status, log, detail="", elapsed=None, exit_code=None):
    require(str(run).strip() and str(job).strip() and int(attempt) > 0 and status in STATUSES,
            "无效的验收记录")
    require(log.is_file() and not log.is_symlink() and log.stat().st_size, "证据文件缺失")
    require(status == "passed" or detail.strip(), "非通过项必须保留原因")
    require(status != "passed" or exit_code in (None, 0), "有失败退出码")
    if status == "passed" and bound["command"]:
        require(type(exit_code) is int and exit_code == 0, "命令测试须记录真实退出码")
    folder = receipt_dir(base, bound["id"]) / (str(time.time_ns()) + "-" + uuid.uuid4().hex)
    folder.mkdir(parents=True)
    shutil.copyfile(log, folder / "log")
    row = dict(binding=bound, run_id=str(run), job=job, attempt=int(attempt), status=status,
               log_sha256=sha(folder / "log"), detail=detail, elapsed=elapsed, exit_code=exit_code)
    write(folder / "result.json", dict(row, digest=digest(row)))
    return folder


def latest(base, bound):
    paths = sorted(receipt_dir(base, bound["id"]).glob("*"))
    result = {"status": "untested", "detail": "缺少匹配本次计划和候选的记录"}
    attempts = {}
    for folder in paths:
        row = read(folder / "result.json")
        checksum = row.pop("digest")
        require(digest(row) == checksum and row["binding"]["id"] == bound["id"], "验收记录被修改")
        # A product failure is terminal for this commit, even with new packaging or notes.
        if row["status"] == "failed" and row["binding"]["commit"] == bound["commit"]:
            return row
        if row["binding"] != bound:
            continue
        job = (row["run_id"], row["job"])
        require(row["attempt"] > attempts.get(job, 0), "尝试号重复或倒退")
        attempts[job] = row["attempt"]
        result = dict(row, evidence=str(folder.relative_to(base)))
    if "evidence" in result:
        log = base / result["evidence"] / "log"
        require(not log.is_symlink() and log.stat().st_size and sha(log) == result["log_sha256"],
                "验收证据已失效")
    return result


def summarize(base, plan, builds):
    rows = {}
    tests = {t["id"]: t for t in plan["tests"]}
    for name in plan["required"]:
        try:
            rows[name] = latest(base, binding(plan, tests[name], builds))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            rows[name] = dict(status="invalid", detail=str(exc))
    missing = {name: r["status"] for name, r in rows.items() if r["status"] != "passed"}
    result = dict(candidate=plan["candidate"], plan=plan["digest"], builds=builds, results=rows,
                  missing=missing, blockers=plan.get("blockers", []))
    write(base / "reports" / (str(time.time_ns()) + ".json"), result)
    return result


def main():
    import release_plan
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path, help="dist-release/<commit>")
    cli.add_argument("--id")
    cli.add_argument("--status", choices=STATUSES)
    cli.add_argument("--log", type=Path)
    cli.add_argument("--run")
    cli.add_argument("--job")
    cli.add_argument("--attempt", type=int)
    cli.add_argument("--detail", default="")
    cli.add_argument("--exit-code", type=int)
    args = cli.parse_args()
    plan = read(args.base / "release-plan.json")
    release_plan.verify_plan(plan)
    builds = {p: verify_build(args.base, p, plan["candidate"]) for p in ("mac", "windows")
              if (args.base / "builds" / (p + ".json")).exists()}
    if args.id:
        require(args.id in plan["required"] and args.run and args.job and args.attempt
                and args.log and args.status, "请指定计划内项目、运行、作业、尝试、证据、状态")
        test = next(t for t in plan["tests"] if t["id"] == args.id)
        from release_gate import exclusive
        with exclusive(args.base):
            print(record(args.base, binding(plan, test, builds), run=args.run, job=args.job,
                         attempt=args.attempt, log=args.log, detail=args.detail, status=args.status,
                         exit_code=args.exit_code))
    else:
        summary = summarize(args.base, plan, builds)
        print(json.dumps(summary["missing"], ensure_ascii=False, indent=2))
        sys.exit(int(bool(summary["missing"] or summary["blockers"])))


if __name__ == "__main__":
    main()
