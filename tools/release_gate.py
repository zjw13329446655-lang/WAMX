"""Local review, tag de-duplication and acceptance gates. No signing or upload APIs."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.request

import release_cache
import release_evidence as ev
import release_plan
from release_evidence import require
from release_model import sha
from qcmix import update


@contextmanager
def exclusive(base):
    lock = base / ".operator-lock"
    base.mkdir(parents=True, exist_ok=True)
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError(f"已有同一候选操作，请核对 {lock}") from None
    try:
        yield
    finally:
        lock.rmdir()


def public_pair():
    def get(name):
        url = f"{update.DEFAULT_BASE_URL}/releases/stable/{name}?verify={time.time_ns()}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Cache-Control": "no-cache"}),
                                    timeout=45) as r:
            require(r.status == 200 and r.geturl() == url, "回读来源错误")
            return r.read(1024**2)
    return get("manifest.json"), get("manifest.json.minisig")


def previous(base):
    folder = base / "previous-stable"
    return (folder / "manifest.json").read_bytes(), (folder / "manifest.json.minisig").read_bytes()


def snapshot(base, archive):
    """Download only the public signature pair. Verify and stage all four rollback files."""
    import release_pipeline as flow
    pair = public_pair()
    doc = flow.signed_manifest(*pair, update.UPDATE_PUBLIC_KEY)
    folder = base / "previous-stable"
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in zip(("manifest.json", "manifest.json.minisig"), pair):
        path = folder / name
        if not path.exists():
            with path.open("xb") as out:
                out.write(data)
        require(path.read_bytes() == data and not path.is_symlink(), "已冻结的旧签名对不一致")
    for p in flow.PLATFORMS:
        for kind in ("program", "installer"):
            item = release_cache.package(doc["version"], kind, p, folder)
            # A rollback copy must not depend on cache generation or eviction policy.
            target = folder / "files" / p / item.name
            target.parent.mkdir(exist_ok=True, parents=True)
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    release_cache.fetch(item, Path(tmp), archive).rename(target)
            release_cache.verify(item, target)
    require(public_pair() == pair, "保存回退点期间基线发生变化")
    return folder / "manifest.json"


def check_backup(base, plan, key):
    import release_pipeline as flow
    pair = previous(base)
    old = flow.signed_manifest(*pair, key)
    require(len(old["files"]) == 4 and old["build"]["build_commit"] == plan["baseline"]
            and old["version"] == plan["baseline_version"]
            and hashlib.sha256(pair[0]).hexdigest() == plan["manifest_sha256"], "回退基线错误")
    folder = base / "previous-stable"
    for p in flow.PLATFORMS:
        for kind in ("program", "installer"):
            item = release_cache.package(old["version"], kind, p, folder, public_key=key)
            release_cache.verify(item, folder / "files" / p / item.name)
    return pair


def evaluate(base, head, notes, mandatory, *, requested_run=None, key=update.UPDATE_PUBLIC_KEY,
             repo=None, check_live=True):
    """Never trust an uploaded green flag, hand-edited test list, or same-named directory."""
    import release_pipeline as flow
    plan = ev.read(base / "release-plan.json")
    release_plan.revalidate(plan, repo or flow.ROOT, base / "previous-stable/manifest.json", public_key=key)
    require(plan["candidate"] == head and plan["version"] == flow.VERSION
            and update.parse_version(flow.VERSION) > update.parse_version(plan["baseline_version"]),
            "候选提交或版本错误，不能重复发布或降级")
    require(type(mandatory) is bool and notes.strip() and notes.strip() == plan["notes"],
            "更新说明或策略与计划不符")
    builds, errors = {}, {}
    for platform in flow.PLATFORMS:
        try:
            builds[platform] = ev.verify_build(base, platform, head)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors[platform] = str(exc)
    result = ev.summarize(base, plan, builds)
    require(not errors, f"无效构建 {errors}")
    require(not result["missing"], f"未完成必测项 {result['missing']}")
    win = builds[flow.WIN]
    if plan["engineering"]:
        # 优化入口的 Windows 自动项必须来自同一正式运行。老版本快照仍可离线回放。
        import release_entry
        release_entry.import_report(base, plan, win, verify_only=True)
    require(requested_run in (None, "latest", win["run_id"]), "指定运行与已验收制品不同")
    pair = check_backup(base, plan, key)
    if check_live:
        require(public_pair() == pair, "最新 stable 已改变，须重新规划")
    return dict(schema=1, commit=head, version=plan["version"], plan_sha256=plan["digest"],
                baseline_sha256=plan["manifest_sha256"], signature_sha256=hashlib.sha256(pair[1]).hexdigest(),
                mandatory=mandatory, notes=notes.strip(), builds=builds, results_sha256=ev.digest(result))


def authorize(base, head, notes, mandatory, *, requested_run=None, check_live=True,
              key=update.UPDATE_PUBLIC_KEY, repo=None):
    expected = evaluate(base, head, notes, mandatory, requested_run=requested_run, key=key,
                        repo=repo, check_live=check_live)
    require(ev.read(base / "acceptance.json") == expected, "已确认的验收记录、说明或更新策略发生变化")
    return expected


def verify_doc(doc, receipt):
    import release_pipeline as flow
    require(doc["mandatory"] is receipt["mandatory"] and doc["notes"] == receipt["notes"]
            and doc["min_supported"] == "0.1.0" and doc["build"]["version"] == receipt["version"]
            and doc["build"]["build_id"] == receipt["version"] + "+" + receipt["commit"][:12]
            and doc["version"] == receipt["version"] and doc["build"]["build_commit"] == receipt["commit"]
            and doc["build"]["platforms"] == {
                p: flow.release.manifest_build(b["build_info"]) for p, b in receipt["builds"].items()},
            "已签名清单与双端构建、策略或说明不符")
    wanted = {name: receipt["builds"][p]["files"][name] for p in flow.PLATFORMS for name in flow.FILES[p]}
    require(len(doc["files"]) == 4 and wanted == {
        x["name"]: dict(size=x["size"], sha256=x["sha256"]) for x in doc["files"]
    }, "四包摘要或大小与验收记录不一致")


def tag_receipt(base, tag, resolved, accepted):
    require(tag == "v" + accepted["version"] and resolved == accepted["commit"], "标签与已验收提交不符")
    path = base / "provenance" / (tag + ".json")
    identity = dict(tag=tag, commit=resolved, acceptance=ev.digest(accepted),
                    plan=accepted["plan_sha256"], artifacts={p: b["id"] for p, b in accepted["builds"].items()})
    if path.exists():
        require(ev.read(path) == identity, "同一标签已有不同的验收集合")
    else:
        ev.write(path, identity)
    return identity


def complete(base, head, folder, matches, *, key=update.UPDATE_PUBLIC_KEY):
    """B10 closure is a separate, read-only network operation requiring client evidence."""
    import shutil
    import release_pipeline as flow

    current = base / "post-release.json"
    history = base / "post-release"
    require(not history.is_symlink(), "回读归档目录不能为链接")
    history.mkdir(exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix=f"{time.time_ns()}-", dir=history))
    # Retire even a legacy receipt before reading inputs. An interruption must fail closed.
    if current.exists():
        current.replace(attempt / "previous.json")
    result = dict(commit=head, attempt=attempt.name, started=time.time(), status="checking",
                  logs={}, readbacks={}, pairs=[])

    def save():
        result["at"] = time.time()
        ev.write(attempt / "result.json", result)
        ev.write(current, result)

    save()
    try:
        body, sig, files = flow.load_candidate(base, head, key)
        checksum = result["manifest"] = hashlib.sha256(body).hexdigest()
        doc = flow.signed_manifest(body, sig, key)
        accepted = authorize(base, head, doc["notes"], doc["mandatory"], check_live=False, key=key)
        verify_doc(doc, accepted)
        require(ev.read(base / "signed.json") == dict(acceptance=ev.digest(accepted), manifest=checksum),
                "签名记录与验收不同")
        claim = ev.read(folder / "post-check.json")
        require(claim["commit"] == head and claim["manifest"] == checksum, "客户端结果与清单不符")
        required = {f"{p}:{case}" for p in flow.PLATFORMS
                    for case in ("discovery", "platform-selection", "no-repeat", "isolated-upgrade", "rollback")}
        require(set(claim["results"]) == required, "发布后客户端复验缺项")
        baseline = update.parse_version(ev.read(base / "release-plan.json")["baseline_version"])
        for platform, threshold in ((flow.WIN, (0, 9, 10)), (flow.MAC, (0, 9, 7))):
            chosen = claim["results"][platform + ":platform-selection"]
            name = flow.FILES[platform][1 if baseline >= threshold else 0]
            require(chosen.get("name") == name and chosen.get("package_sha256") ==
                    accepted["builds"][platform]["files"][name]["sha256"], f"客户端平台选包错误 {platform}")
        for name, item in claim["results"].items():
            log = folder / item["log"]
            require(item["status"] == "passed" and item["mode"] == "native"
                    and log.resolve().is_relative_to(folder.resolve()) and not log.is_symlink()
                    and log.is_file() and log.stat().st_size and sha(log) == item["sha256"],
                    f"客户端证据缺失、非实装或已变化 {name}")
            archived = attempt / (name.replace(":", "-") + ".log")
            shutil.copyfile(log, archived)
            require(sha(archived) == item["sha256"], f"复制期间客户端证据变化 {name}")
            result["logs"][name] = archived.relative_to(base).as_posix()
        result["receipt"] = claim

        def check_live():
            pair = public_pair()
            result["pairs"].append(dict(at=time.time(), manifest=hashlib.sha256(pair[0]).hexdigest(),
                                        signature=hashlib.sha256(pair[1]).hexdigest()))
            require(pair == (body, sig), "线上签名对与候选不同或复核中版本变化")

        check_live()
        for file, path, checksum_file in files:
            require(matches(path, checksum_file), f"未通过独立公网回读 {path}")
            result["readbacks"][path] = dict(at=time.time(), size=file.stat().st_size, sha256=checksum_file)
            save()
        check_live()
        for name, path in result["logs"].items():
            require(sha(base / path) == claim["results"][name]["sha256"], f"归档证据已改变 {name}")
    except Exception as error:
        result.update(status="failed", error=f"{type(error).__name__}: {error}")
        save()
        raise
    result["status"] = "verified"
    save()
    return result


def main():
    import release_pipeline as flow
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    pre = actions.add_parser("snapshot")
    pre.add_argument("--archive", type=Path, help="只读 dist-release")
    review = actions.add_parser("review")
    review.add_argument("--mandatory", action=argparse.BooleanOptionalAction, required=True)
    review.add_argument("--accept", help="确认首次 review 输出的验收摘要")
    tag = actions.add_parser("tag")
    tag.add_argument("name")
    post = actions.add_parser("post-check")
    post.add_argument("folder", type=Path)
    args = cli.parse_args()
    require(not os.environ.get("CI"), "验收决定只能在本机生成")
    head = flow.check_source()
    base = flow.ROOT / "dist-release" / head
    with exclusive(base):
        if args.action == "snapshot":
            print(snapshot(base, args.archive))
        elif args.action == "post-check":
            verified = complete(base, head, args.folder, flow.CosStore.matches)
            print("已核对 B10 线上签名、四包和双端客户端记录")
            # Only the real, local post-check has this side effect. A cleanup
            # failure must never invalidate B10 or cause a second promotion.
            try:
                import release_retention
                release_retention.after_verified(base, head, verified)
            except Exception as error:
                print(f"本地整理已停止，请核对保留记录。{type(error).__name__}。无需重新发布。")
        elif args.action == "review":
            plan = ev.read(base / "release-plan.json")
            result = evaluate(base, head, plan["notes"], args.mandatory)
            checksum = ev.digest(result)
            print(result["commit"], result["version"], result["notes"], "mandatory", result["mandatory"], checksum)
            ev.write(base / "review.json", result)
            if args.accept:
                require(args.accept == checksum, "复核摘要不一致")
                path = base / "acceptance.json"
                require(not path.exists() or ev.read(path) == result, "该提交已有不同验收决定")
                ev.write(path, result)
        else:
            require(re.fullmatch(r"v\d+\.\d+\.\d+", args.name), "标签名称不正确")
            resolved = flow.git("rev-parse", "--verify", "refs/tags/" + args.name + "^{commit}")
            saved = ev.read(base / "acceptance.json")
            approved = authorize(base, head, saved["notes"], saved["mandatory"], check_live=False)
            print(tag_receipt(base, args.name, resolved, approved))


if __name__ == "__main__":
    main()
