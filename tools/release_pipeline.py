"""WAMX 双端发布。Windows 在 Actions 构建，Mac 本地初验，通过后再发布。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import uuid

import release_evidence as evidence
import release_gate as gate
import release_promotion as promotion

from release_model import MODEL, ensure_model, sha
from qcmix import minisign, update
from qcmix.version import __version__ as VERSION
import wamx_update_release as release
import wamx_update_upload as upload
from windows_build import program_zip

ROOT = Path(__file__).resolve().parents[1]
WIN, MAC = "windows", "mac"
PLATFORMS = {WIN: "windows-amd64", MAC: "macos-arm64"}
FILES = {
    WIN: (f"WAMX_{VERSION}_x64-setup.exe", f"wamx-program-{VERSION}.zip"),
    MAC: (f"WAMX-{VERSION}-arm64.dmg", f"wamx-program-{VERSION}-arm64.zip"),
}
MIN_INSTALLER_SIZE = 1_000_000_000
REPO = "zjw13329446655-lang/WAMX"


def require(test, message):
    if not test:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, encoding="utf-8").strip()


def check_source():
    head = git("rev-parse", "HEAD")
    require(not git("status", "--porcelain", "--untracked-files=no"), "有未提交的跟踪文件，拒绝混用源码")
    require(not git("ls-files", "--others", "--exclude-standard", "--",
                    "backend", "web", "desktop", "tools", "vendor", "design/logo"),
            "程序目录含未跟踪文件，请先核对")
    require(os.environ.get("GITHUB_SHA", head) == head, "当前提交与 Actions 提交不一致")
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        require(os.environ.get("GITHUB_REF_NAME") == "v" + VERSION, "发布标签和应用版本不一致")
    return head


def check_build(info, platform, head):
    require(info.get("version") == VERSION and info.get("build_commit") == head
            and info.get("build_platform") == PLATFORMS[platform] and info.get("dirty") is False
            and info.get("build_id") == VERSION + "+" + head[:12] and info.get("model") == MODEL,
            f"{platform} 的版本、提交、构建号、模型或工作区状态不一致")


def check_artifacts(folder, platform, head):
    info = read(folder / "BUILD-INFO.json")
    check_build(info, platform, head)
    installer, bundle = FILES[platform]
    require(set(p.name for p in folder.iterdir()) == {installer, bundle, "BUILD-INFO.json", "SHA256SUMS.txt"},
            f"{folder} 文件清单不一致")
    require(not any(p.is_symlink() for p in folder.iterdir()), "产物必须是独立文件")
    lines = (folder / "SHA256SUMS.txt").read_text("utf-8").splitlines()
    for name in (installer, bundle, "BUILD-INFO.json"):
        require(f"{sha(folder / name)}  {name}" in lines, f"{name} 摘要不一致")
    require((folder / installer).stat().st_size > MIN_INSTALLER_SIZE, "请使用含模型的完整安装包")
    with zipfile.ZipFile(folder / bundle) as z:
        files = set(z.namelist())
        require(z.testzip() is None and len(files) == len(z.namelist()), "程序包 CRC 或文件列表异常")
        if platform == WIN:
            require({n.split("/")[0] for n in files} == {"WAMX.exe", "server", "web"}
                    and {"web/index.html", "server/wamx-server.exe"} <= files, "Windows 程序包结构错误")
            meta = "server/BUILD-INFO.json"
        else:
            require("WAMX.app/Contents/MacOS/WAMX" in files and
                    not any("/Resources/models/" in n for n in files), "Mac 程序包结构错误或带有模型")
            meta = "WAMX.app/Contents/Resources/server/BUILD-INFO.json"
            plist = plistlib.loads(z.read("WAMX.app/Contents/Info.plist"))
            require(plist["CFBundleShortVersionString"] == VERSION, "Mac 应用版本不一致")
        require(json.loads(z.read(meta)) == info, f"{platform} 程序包内的构建记录不一致")
    return info


def record(dest, platform, info_file, head):
    shutil.copyfile(info_file, dest / "BUILD-INFO.json")
    names = (*FILES[platform], "BUILD-INFO.json")
    (dest / "SHA256SUMS.txt").write_text("".join(f"{sha(dest / n)}  {n}\n" for n in names), "utf-8")
    check_artifacts(dest, platform, head)
    print(f"{platform} 验收通过 {head} {dest}")


def build_windows(dest, head):
    require(sys.platform == "win32", "Windows 安装器须在 Windows x64 生成")
    tauri = ROOT / "desktop/tauri"
    target = tauri / "src-tauri/target/release"
    res = tauri / "bundle"
    ensure_model(res / "models" / MODEL)
    require(any((res / "server/_internal/faster_whisper/assets").glob("*.onnx")), "缺少 VAD")
    setups = list((target / "bundle/nsis").glob(f"*_{VERSION}_x64*setup.exe"))
    require(len(setups) == 1, "应有唯一的当次 NSIS 安装器")
    exe = target / "WAMX.exe"
    if not exe.is_file():
        exe = target / "wamx-shell.exe"
    require(exe.is_file(), "缺少 Tauri 主程序")
    dest.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(setups[0], dest / FILES[WIN][0])
    # 与本地 Windows 套件共用压缩实现，不复制模型、工具、库或构建套件。
    require(not (res / "WAMX.exe").exists(), "已有便携程序，请先核对")
    shutil.copyfile(exe, res / "WAMX.exe")
    try:
        program_zip(res, dest / FILES[WIN][1])
    finally:
        (res / "WAMX.exe").unlink(missing_ok=True)
    record(dest, WIN, res / "server/BUILD-INFO.json", head)


def mac_program(app, target):
    """仅为内部 ad-hoc 构建生成独立 app。整包和已签名的原应用保持原样。"""
    details = subprocess.check_output(["codesign", "-dv", app], stderr=subprocess.STDOUT)
    require(b"Signature=adhoc" in details, "正式包请单独签名和公证精简版，不能降级成临时签名")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        small = Path(tmp) / "WAMX.app"
        shutil.copytree(app, small, symlinks=True, ignore=lambda d, _: ["models"]
                        if Path(d) == app / "Contents/Resources" else [])
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", small], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", small], check=True)
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", small, target], check=True)


def build_mac(dest, head):
    require(sys.platform == "darwin" and os.uname().machine == "arm64", "仅支持 Apple Silicon")
    ensure_model(ROOT / "models" / MODEL)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WAMX_BUILD_", "WAMX_COS_"))}
    env.update(WAMX_PY=sys.executable, WAMX_SKIP_SINGLE_INSTANCE="1", WAMX_UPDATE_DISABLE="1", WAMX_BUILD_COMMIT=head)
    subprocess.run(["bash", "tools/build_mac_tauri.sh"], cwd=ROOT, check=True, env=env)
    subprocess.run([sys.executable, "work/audit/verify_mac_tauri.py", "--with-model"],
                   cwd=ROOT, check=True, env=env)
    app = ROOT / "dist-mac/WAMX.app"
    dmg = app.parent / FILES[MAC][0]
    require(dmg.is_file(), "必须生成 DMG，不能使用沙箱降级 ZIP")
    subprocess.run(["hdiutil", "verify", dmg], check=True, stdout=subprocess.DEVNULL)
    ensure_model(app / "Contents/Resources/models" / MODEL)
    dest.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(dmg, dest / dmg.name)
    mac_program(app, dest / FILES[MAC][1])
    record(dest, MAC, app / "Contents/Resources/server/BUILD-INFO.json", head)


def fetch_windows(dest, head, run_id, plan):
    from release_entry import fetch_report
    gh = shutil.which("gh") or str(ROOT / "work/.cache/bin/gh")
    command = [gh, "run"]
    if run_id == "latest":
        query = command + ["list", "--repo", REPO, "--workflow", "windows-build.yml",
                           "--commit", head, "--branch", "main", "--limit", "1",
                           "--json", "databaseId,status,conclusion"]
        for i in range(12):
            runs = json.loads(subprocess.check_output(query))
            if runs:
                break
            if i < 11:
                time.sleep(5)
        require(runs, "未找到本提交对应的 main 构建，请确认已推送并启用 Actions")
        run_id = runs[0]["databaseId"]
        if runs[0]["status"] != "completed":
            subprocess.run(command + ["watch", str(run_id), "--repo", REPO, "--exit-status",
                                      "--interval", "60"], timeout=15000, check=True)
    require(str(run_id).isdecimal(), "运行编号无效")
    api = [gh, "api", f"repos/{REPO}/actions/runs/{run_id}"]
    run = json.loads(subprocess.check_output(api))
    require(run["conclusion"] == "success" and run["status"] == "completed"
            and run["id"] == int(run_id) and run["repository"]["full_name"] == REPO
            and run["head_repository"]["full_name"] == REPO
            and run["path"] == ".github/workflows/windows-build.yml"
            and run["event"] in ("push", "workflow_dispatch") and run["head_sha"] == head
            and run["head_branch"] == "main", "仅接收同仓同提交的主线成功构建")
    data = json.loads(subprocess.check_output([*api[:-1], api[-1] + "/artifacts?per_page=100"]))
    artifact, = [a for a in data["artifacts"] if a["name"] == f"WAMX-windows-{head}"]
    require(data["total_count"] == len(data["artifacts"]) and artifact["expired"] is False
            and artifact["workflow_run"]["id"] == run["id"] and artifact["workflow_run"]["head_sha"] == head
            and artifact["workflow_run"]["head_branch"] == "main"
            and artifact["workflow_run"]["repository_id"] == artifact["workflow_run"]["head_repository_id"]
            == run["repository"]["id"]
            and artifact["created_at"] >= run["run_started_at"]
            and artifact["digest"].startswith("sha256:") and int(artifact["id"]) > 0,
            "制品已过期、来源尝试或摘要不明")
    folder = dest.parent
    path = folder / "artifact.zip"
    with path.open("xb") as out:
        subprocess.run([gh, "api", f"repos/{REPO}/actions/artifacts/{int(artifact['id'])}/zip"],
                       stdout=out, check=True, timeout=1800)
    expected = artifact["digest"][7:]
    require(path.stat().st_size == artifact["size_in_bytes"], "候选大小错误")
    dest.mkdir()
    evidence.check_archive(path, expected, [*FILES[WIN], "BUILD-INFO.json", "SHA256SUMS.txt"], dest)
    check_artifacts(dest, WIN, head)
    return dict(run=run_id, attempt=run["run_attempt"], artifact=artifact["id"],
                workflow=run["path"], archive=path, archive_sha=expected,
                results=fetch_report(gh, run, data["artifacts"], plan, dest))


def signed_manifest(body, signature, key):
    verified = minisign.verify_payload(body, signature.decode("utf-8"), key)
    require(verified["ok"], "更新清单验签失败")
    doc = json.loads(body)
    require(doc.get("channel") == "stable" and doc.get("schema") == release.SCHEMA
            and update.parse_version(doc.get("version", ""))
            and verified["trusted_comment"] == f"WAMX update manifest v{doc['version']} (stable)",
            "更新清单版本或通道不正确")
    return doc


def prepare(base, head, key_path, notes, mandatory, public_key=update.UPDATE_PUBLIC_KEY, *, requested_run=None):
    accepted = gate.authorize(base, head, notes, mandatory, requested_run=requested_run, key=public_key)
    out = base / "candidate"
    if out.exists():
        body, _, _ = load_candidate(base, head, public_key)
        doc = json.loads(body)
        gate.verify_doc(doc, accepted)
        binding = read(base / "signed.json")
        require(binding == {"acceptance": evidence.digest(accepted), "manifest": hashlib.sha256(body).hexdigest()},
                "已有签名与本次验收不一致")
        return doc
    require(not (base / "signed.json").exists() and not out.is_symlink(),
            "已有签发记录但候选缺失，需核对并恢复原签名对")
    require(not os.environ.get("CI") or public_key != update.UPDATE_PUBLIC_KEY, "禁止 CI 正式签名")
    items, builds = [], {}
    for platform in PLATFORMS:
        folder = base / platform
        builds[platform] = check_artifacts(folder, platform, head)
        for name in FILES[platform]:
            path = folder / name
            kind, os_name = release.classify_artifact(name)
            items.append(dict(kind=kind, platform=os_name, name=name, size=path.stat().st_size,
                              sha256=sha(path), _src=path))
    info = {"version": VERSION, "build_commit": head, "build_id": VERSION + "+" + head[:12],
            "platforms": {p: release.manifest_build(b) for p, b in builds.items()}}
    manifest = release.build_manifest(VERSION, "stable", notes, "0.1.0", items,
                                      mandatory=mandatory, build=info)
    body = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    gate.verify_doc(manifest, accepted)
    key = read(key_path)
    require(bytes.fromhex(key["public_key"]) == minisign.parse_public_key(public_key)["public_key"],
            "签名公钥与预期不一致")
    sig = minisign.sign_payload(body, bytes.fromhex(key["secret_key"]), bytes.fromhex(key["public_key"]),
                                bytes.fromhex(key["key_id"]), f"WAMX update manifest v{VERSION} (stable)").encode()
    signed_manifest(body, sig, public_key)
    # 只写清单和签名。大文件保持在经过校验的两个独立目录，不递归上传。
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        staged = Path(tmp) / "pair"
        staged.mkdir()
        (staged / "manifest.json.minisig").write_bytes(sig)
        (staged / "manifest.json").write_bytes(body)
        evidence.write(base / "signed.json", dict(acceptance=evidence.digest(accepted),
                                                  manifest=hashlib.sha256(body).hexdigest()))
        staged.rename(out)
    print(f"候选版 {info['build_id']} · 强制更新 {mandatory} · 仅本地签名")
    return manifest


def load_candidate(base, head, public_key=update.UPDATE_PUBLIC_KEY):
    folder = base / "candidate"
    body = (folder / "manifest.json").read_bytes()
    sig = (folder / "manifest.json.minisig").read_bytes()
    doc = signed_manifest(body, sig, public_key)
    require(doc["version"] == VERSION and doc["build"]["build_commit"] == head,
            "候选版与本次提交不同")
    paths = {name: base / p / name for p, names in FILES.items() for name in names}
    require(len(doc["files"]) == 4 and {x["name"] for x in doc["files"]} == set(paths),
            "双端安装包和程序包必须齐全")
    plan = []
    for item in doc["files"]:
        name = item["name"]
        file = paths[name]
        require(item["path"] == f"releases/stable/{VERSION}/{name}" and "url" not in item and
                release.classify_artifact(name) == (item["kind"], item["platform"]), "不允许的分发路径或平台")
        require(not file.is_symlink() and file.stat().st_size == item["size"] and sha(file) == item["sha256"],
                f"签名后文件发生变化 {name}")
        plan.append((file, item["path"], item["sha256"]))
    return body, sig, plan


MANIFEST = "releases/stable/manifest.json"
SIGNATURE = MANIFEST + ".minisig"


def promote(candidate, store, key=update.UPDATE_PUBLIC_KEY, *, base=None, head=None, confirm=None):
    body, sig, _ = candidate
    doc = signed_manifest(body, sig, key)
    if key != update.UPDATE_PUBLIC_KEY and not isinstance(store, CosStore) and base is None:
        # Original isolated test API. No COS client or production signature is accepted.
        return promotion.switch(candidate, store, key)
    require(base and head and not os.environ.get("CI"), "必须在本地核对验收记录")
    require(hashlib.sha256(body).hexdigest() == confirm, "确认摘要与签名清单不一致")
    require((store is not None and not isinstance(store, CosStore)) or key == update.UPDATE_PUBLIC_KEY,
            "演练不可使用生产存储")
    def recheck():
        if key == update.UPDATE_PUBLIC_KEY:
            require(check_source() == head and base == ROOT / "dist-release" / head, "最终提交或目录不符")
        accepted = gate.authorize(base, head, doc["notes"], doc["mandatory"], key=key, check_live=False)
        gate.verify_doc(doc, accepted)
        require(read(base / "signed.json") == dict(acceptance=evidence.digest(accepted), manifest=confirm),
                "签名与验收记录不一致")
    recheck()
    if store is None:
        store = CosStore()
    return promotion.switch(candidate, store, key, previous=gate.previous(base), journal=base / "promotion",
                            before_switch=recheck)


class CosStore(promotion.RemoteLock):
    def __init__(self):
        self.bucket = upload.DEFAULT_BUCKET
        self.client = upload.make_client(self.bucket, upload.DEFAULT_REGION, timeout=120)

    def read(self, path):
        return update._http_get(f"{update.DEFAULT_BASE_URL}/{path}?check={time.time_ns()}")

    def upload(self, path, file):
        from release_parts import upload as upload_parts
        return upload_parts(self, path, file)

    @staticmethod
    def matches(path, digest):
        import urllib.request
        url = f"{update.DEFAULT_BASE_URL}/{path}?check={time.time_ns()}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Cache-Control": "no-cache"}),
                                    timeout=120) as response:
            require(response.geturl() == url, "回读来源发生变化")
            h = hashlib.sha256()
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                h.update(chunk)
            return response.status == 200 and h.hexdigest() == digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for p in PLATFORMS:
        actions.add_parser(p)
    actions.add_parser("doctor", help="离线检查完整历史、发布依赖与全量清单，不读取生产环境")
    plan = actions.add_parser("plan", help="从已保存的基线冻结全量计划，建议仅供对照")
    plan.add_argument("--notes", required=True)
    stage = actions.add_parser("stage", help="冻结计划、打包 Mac、接收 Windows 并登记回执，不签发")
    stage.add_argument("--notes", required=True)
    stage.add_argument("--run", default="latest")
    receive = actions.add_parser("receive", help="仅接收并保存已验证的 Windows 归档")
    receive.add_argument("--run", required=True)
    for action in ("prepare", "auto"):
        candidate = actions.add_parser(action, help="本地验收和签名" if action == "prepare"
                                       else "本机打包 Mac，等待 Windows 构建并合并验收")
        candidate.add_argument("--run", default="latest" if action == "auto" else None,
                               help="同一提交的运行编号，或 latest 等待主分支运行")
        candidate.add_argument("--key", type=Path, default=release.DEFAULT_KEY)
        candidate.add_argument("--notes", required=True)
        candidate.add_argument("--mandatory", action=argparse.BooleanOptionalAction, default=True)
    publish = actions.add_parser("publish", help="确认后上传 COS，切换正式通道")
    publish.add_argument("--confirm", required=True, help="候选清单 SHA-256 全文")
    args = parser.parse_args()
    head = check_source()
    if args.action == "doctor":
        import release_entry as entry
        plan = entry.archived_plan(ROOT, head)
        print("离线完整性检查", head, plan["baseline_version"], "→", plan["version"],
              "必测", len(plan["required"]), "建议", len(plan["suggested"]), entry.full_scope(plan))
        if update.parse_version(plan["version"]) <= update.parse_version(plan["baseline_version"]):
            print("当前版本不高于签名基线，仅允许开发检查")
        return
    base = ROOT / "dist-release" / head
    with gate.exclusive(base):
        execute(args, base, head)


def execute(args, base, head):
    import release_entry as entry
    if args.action not in PLATFORMS:
        require(not os.environ.get("CI"), "本机验收、签名与发布不能在 CI 执行")
    if args.action in ("plan", "stage", "receive") or (
            args.action in ("auto", "prepare") and not all((base / f).exists() for f in
                                                         (MAC, WIN, "release-plan.json"))):
        plan = entry.local_plan(base, head, getattr(args, "notes", None))
        if args.action == "plan":
            return
    if args.action in PLATFORMS or (args.action in ("auto", "stage") and not (base / MAC).exists()):
        platform = MAC if args.action in ("auto", "stage") else args.action
        parent = base / platform
        require(not parent.exists(), f"已有同一提交的产物，请先核对 {parent}")
        base.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            dest = Path(tmp) / "out"
            (build_mac if platform == MAC else build_windows)(dest, head)
            require(head == check_source(), "构建中源码发生变化")
            dest.rename(parent)
            if platform == MAC:
                evidence.register(base, MAC, head, run=uuid.uuid4().hex, attempt=1,
                                  artifact=uuid.uuid4().hex, workflow="local:build_mac")
            print(parent)
        if args.action in PLATFORMS:
            return
    if args.action in ("auto", "prepare", "receive", "stage"):
        fetched = False
        if args.run and not (base / WIN).exists():
            require(args.run == "latest" or args.run.isdecimal(), "请提供数字运行编号或 latest")
            require(not (base / WIN).exists(), "已有 Windows 产物，禁止覆盖")
            base.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                folder = Path(tmp) / WIN
                info = fetch_windows(folder, head, args.run, plan)
                require(head == check_source(), "接收过程中源码有变化")
                folder.rename(base / WIN)
                evidence.register(base, WIN, head, **info)
                fetched = True
        if fetched or args.action in ("receive", "stage"):
            result = evidence.verify_build(base, WIN, head)
            require(args.run in ("latest", result["run_id"]), "已保存其他运行，禁止覆盖")
            entry.import_report(base, plan, result)
            print(result["artifact_id"], result["id"])
        if args.action in ("receive", "stage"):
            if args.action == "stage":
                evidence.verify_build(base, MAC, head)
                print("双端构建已验，待逐项验收和本机批准。未签发。")
            return
        require(head == check_source(), "构建过程中源码有变化")
        require(args.notes.strip(), "需要填写用户可读的更新说明")
        prepare(base, head, args.key, args.notes.strip(), args.mandatory, requested_run=args.run)
        path = base / "candidate/manifest.json"
        print("请先验收双端，再确认发布", path, sha(path))
        return
    verified = load_candidate(base, head)
    require(hashlib.sha256(verified[0]).hexdigest() == args.confirm, "确认摘要与签名清单不一致")
    print(promote(verified, None, base=base, head=head, confirm=args.confirm))
    print("清单、签名和四包回读通过。仍需验收旧版发现、新版无提示、隔离升级和回退点", VERSION)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        raise SystemExit(f"发布流程停止：{error}") from None
    except Exception as error:
        raise SystemExit(f"发布流程停止：{type(error).__name__}。请核对版本、权限及远端清单。") from None
