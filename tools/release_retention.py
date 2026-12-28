"""正式 post-check 后的本地保留策略。只访问公开的签名清单和版本化包。"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile

import release_cache as cache
import release_evidence as ev
import release_gate as gate
import release_plan as plans
from release_evidence import require
from qcmix import update


def _selection(plan, projected):
    """从已签名的正式历史枚举，不遍历目录、不按修改时间或文件名猜测版本。"""
    previous, current = plan["baseline_version"], plan["version"]
    versions = sorted(ev.read(cache.HISTORY), key=update.parse_version)
    require(versions[-1] == previous and update.parse_version(previous) < update.parse_version(current)
            and cache.package(previous).commit == plan["baseline"], "签名历史末版与回退点不符")
    require(plan["history"] and projected["history"], "缺少历史依赖")
    # 老安装样本由历史取包入口按需恢复。两版之外的安装包也必须实际
    # 通过同一入口从 COS 取回才可移除。独立回退快照永不参与轮换。
    needed = set()
    for p in (plan, projected):
        for row in p["history"]:
            require(row["kind"] in ("program", "installer") and row["required"] is True,
                    "未识别的历史依赖")
            if row["kind"] == "program":
                needed.add(row["name"])
    result = []
    for version in versions:
        for platform in plans.PLATFORMS:
            for kind in ("installer", "program"):
                item = cache.package(version, kind, platform)
                if version == previous or item.name in needed:
                    continue
                require(update.parse_version(version) < update.parse_version(previous)
                        and item.commit not in (plan["candidate"], plan["baseline"]), "历史版本身份冲突")
                result.append(item)
    return result


def _identity(path):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and path.resolve(strict=True) == path
            and s.st_uid == os.getuid(), "路径、归属或链接异常")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _idle(paths):
    check = subprocess.run(["/usr/sbin/lsof", "-nP", "-t", *paths], capture_output=True, timeout=30)
    require(check.returncode == 1 and not check.stdout and not check.stderr, "文件正在使用或无法确认占用")
    images = plistlib.loads(subprocess.check_output(["/usr/bin/hdiutil", "info", "-plist"], timeout=30))
    require(not any(image.get("image-path") in paths for image in images["images"]), "旧镜像仍在挂载")


def _remove(root, item, expected):
    # 逐层打开目录，避免通过被替换的上级链接删除目录之外的文件。
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for segment in (item.commit, item.platform):
            child = os.open(segment, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        path = root / item.commit / item.platform / item.name
        require(_identity(path) == expected and os.path.samestat(path.parent.stat(), os.fstat(fd)),
                "删除前文件或上级目录变化")
        os.unlink(item.name, dir_fd=fd)
    finally:
        os.close(fd)


def _clean(root, candidates, confirm, report, save):
    """分两步。先校验所有候选，再复核线上状态，任何回源失败都不进入删除阶段。"""
    import release_pipeline as flow
    pending = []
    for item in candidates:
        path = root / item.commit / item.platform / item.name
        if not os.path.lexists(path):
            continue
        row = dict(path=str(path.relative_to(root)), url=item.url, sha256=item.sha256,
                   size=item.size, status="checking")
        report["items"].append(row)
        save()
        identity = _identity(path)
        require(not flow.git("ls-files", "--", str(path))
                and flow.git("check-ignore", "--", str(path)), "文件受 Git 管理或不在忽略目录")
        cache.verify(item, path)
        cache.verify_remote(item)
        row["status"] = "recoverable"
        pending.append((item, identity, row))
        save()
    if pending:
        confirm()
        for item, identity, _ in pending:
            require(_identity(root / item.commit / item.platform / item.name) == identity,
                    "回源期间本地文件变化")
        _idle([str(root / item.commit / item.platform / item.name) for item, _, _ in pending])
    for item, identity, row in pending:
        row["status"] = "removing"
        save()
        _remove(root, item, identity)
        row["status"] = "removed"
        save()


def _confirmed(base, head, result, pair):
    import release_pipeline as flow
    require(flow.check_source() == head and result["status"] == "verified"
            and result["commit"] == head and ev.read(base / "post-release.json") == result
            and ev.read(base / "post-release" / result["attempt"] / "result.json") == result,
            "B10 记录不一致")
    body, sig = pair
    manifest = hashlib.sha256(body).hexdigest()
    signature = hashlib.sha256(sig).hexdigest()
    require(result["manifest"] == manifest and len(result["readbacks"]) == 4
            and len(result["logs"]) == 10 and len(result["pairs"]) == 2
            and all(p["manifest"] == manifest and p["signature"] == signature for p in result["pairs"]),
            "签名对或双端复验缺失")
    journal = max((base / "promotion").glob("*-*.json"), key=lambda p: int(p.name.split("-", 1)[0]))
    event = ev.read(journal)
    require(journal.resolve() == journal and event["stage"] == "public-files-checked"
            and event["candidate"] == event["manifest_read"] == manifest
            and event["signature"] == event["signature_read"] == signature, "正式发布记录不符")
    require(gate.public_pair() == pair, "线上已变化，保留所有旧包")


def after_verified(base, head, result):
    """由本机正式入口持有操作锁调用。清理记录独立于 B10 和切换日志。"""
    import release_pipeline as flow
    require(sys.platform == "darwin" and not os.environ.get("CI") and base == flow.ROOT / "dist-release" / head
            and base.resolve(strict=True) == base and (base / ".operator-lock").is_dir(),
            "仅允许在本机 Mac 发布目录整理")
    directory = base / "retention"
    directory.mkdir(exist_ok=True)
    require(directory.resolve() == directory, "整理目录不允许链接")
    record = Path(tempfile.mkdtemp(dir=directory)) / "result.json"
    report = dict(commit=head, attempt=result["attempt"], status="checking", items=[])

    def save():
        ev.write(record, report)

    save()
    print(f"本地保留记录 {record}")
    try:
        pair = tuple((base / "candidate" / name).read_bytes()
                     for name in ("manifest.json", "manifest.json.minisig"))
        doc = flow.signed_manifest(*pair, update.UPDATE_PUBLIC_KEY)
        _confirmed(base, head, result, pair)
        plan = ev.read(base / "release-plan.json")
        plans.revalidate(plan, flow.ROOT, base / "previous-stable")
        require(plan["engineering"] and plan["candidate"] == head == doc["build"]["build_commit"]
                and plan["version"] == doc["version"] == flow.VERSION
                and plan["digest"] == ev.read(base / "acceptance.json")["plan_sha256"], "验收范围变化")
        # 仅推导本版成为升级来源时需要的包，不冻结或批准未来版本。
        projected = plans.build_plan(flow.ROOT, head, base / "candidate", minimum=4, full=True)
        require(not projected["blockers"] and projected["baseline"] == head
                and projected["manifest_sha256"] == result["manifest"], "无法确认后续历史输入")
        candidates = _selection(plan, projected)
        report.update(versions=[plan["version"], plan["baseline_version"]],
                      required=sorted({x["name"] for p in (plan, projected) for x in p["history"]}))

        def confirm():
            require(ev.read(base / "release-plan.json") == plan, "整理期间计划发生变化")
            gate.check_backup(base, plan, update.UPDATE_PUBLIC_KEY)
            require(flow.load_candidate(base, head)[:2] == pair, "本地正式包变化")
            _confirmed(base, head, result, pair)

        _clean(base.parent, candidates, confirm, report, save)
        report["status"] = "completed"
    except Exception as error:
        report.update(status="stopped", error=type(error).__name__)
        raise
    finally:
        save()
    print(f"已清理本地旧包 {len(report['items'])} 件，保留回退点、验收所需程序包及未识别文件。")
