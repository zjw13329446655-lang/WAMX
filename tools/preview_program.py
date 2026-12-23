"""老机构建入口。校验本地源码快照，在预览标记写入前导出独立的 Windows 程序 ZIP。

只使用已有构建工具中的纯文件函数。这里没有签名、上传、安装或更新客户端的操作。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import tomllib
import zipfile

from windows_build import check, digest, program_zip, verify

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "WAMX.spec", "pyproject.toml", "run_wamx.py", "backend/qcmix/version.py",
    "backend/qcmix/media_paths.py", "backend/qcmix/relink.py", "backend/qcmix/jianying.py",
    "web/index.html", "web/static/app.js", "web/static/library.js", "web/static/jianying.js",
    "web/static/style.css", "tools/fonts.conf", "tools/build_jianying_preview.ps1",
    "tools/preview_program.py", "tools/windows_build.py", "desktop/tauri/src-tauri/Cargo.lock",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def version(root):
    shell = root / "desktop/tauri/src-tauri"
    value = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"$', (root / "backend/qcmix/version.py").read_text("utf-8"), re.M)
    check(value, "无法识别应用版本")
    app = value[1]
    lock = tomllib.loads((shell / "Cargo.lock").read_text("utf-8"))
    versions = [
        tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"],
        read(shell.parent / "package.json")["version"],
        tomllib.loads((shell / "Cargo.toml").read_text("utf-8"))["package"]["version"],
        read(shell / "tauri.conf.json")["version"],
    ]
    versions.extend(p["version"] for p in lock["package"] if p["name"] == "wamx-shell")
    check(versions == [app] * 5, "版本入口不一致，请重新完整解压")
    return app


def files(root):
    for file in root.rglob("*"):
        info = file.lstat()
        check(not stat.S_ISLNK(info.st_mode)
              and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
              f"构建目录不能包含链接 {file.name}")
        if stat.S_ISREG(info.st_mode):
            yield file


def source_info(root):
    app = version(root)
    manifest = root.parent / "build-source.json"
    if not manifest.is_file() and (root / ".git").exists():
        # 单独在开发树调用时只做带时间戳的预览，绝不将未提交内容标成干净构建。
        base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        check(re.fullmatch(r"[0-9a-f]{40}", base), "缺少实际开发基线")
        return dict(version=app, base=base, commit=None)
    kit = read(manifest)
    check(kit["version"] == app and re.fullmatch(r"[0-9a-f]{40}", kit["base"])
          and kit["commit"] != kit["base"] and REQUIRED <= kit["sha256"].keys(), "源码快照清单不完整")
    check({f.relative_to(root).as_posix() for f in files(root)} == set(kit["sha256"]),
          "source 文件列表变化，请在新目录完整解压，不要混入旧文件")
    verify(root, kit)
    bundle = root.parent / "source.bundle"
    check(digest(bundle) == kit["bundle_sha256"], "本地构建快照校验失败")
    with bundle.open("rb") as f:
        header = f.read(4096).split(b"\n\n", 1)[0].splitlines()
    check(any(line.startswith((kit["commit"] + " refs/heads/").encode("ascii")) for line in header)
          and any(line.startswith(("-" + kit["base"] + " ").encode("ascii")) for line in header),
          "源码提交与基线不一致")
    return kit


def check_work(work, kit):
    # 在新建的构建目录执行，尚未运行 PyInstaller 或 Cargo。
    if not kit["commit"]:
        return
    for f in files(work):
        name = f.relative_to(work).as_posix()
        check(kit["sha256"].get(name) == digest(f), f"构建副本不一致 {name}")


def check_x64(exe):
    with exe.open("rb") as f:
        check(f.read(2) == b"MZ", f"不是可执行程序 {exe.name}")
        f.seek(60)
        f.seek(int.from_bytes(f.read(4), "little"))
        check(f.read(6) == b"PE\0\0\x64\x86", f"程序不是 Windows x64 {exe.name}")


def make_program(portable, out, kit):
    commit = kit["commit"]
    app = kit["version"]
    check(commit, "开发树预览不生成热更新候选")
    meta = portable / "server/BUILD-INFO.json"
    build = read(meta)
    check(build["version"] == app and build["build_platform"] == "windows-amd64"
          and build["build_commit"] == commit and build["dirty"] is False
          and build["build_id"] == f"{app}+{commit[:12]}"
          and read(portable / "server/_internal/BUILD-INFO.json") == build,
          "服务构建与源码快照不一致，已阻止生成更新包")
    for name in ("WAMX.exe", "server/wamx-server.exe"):
        check_x64(portable / name)
    expected = {n: h for n, h in kit["sha256"].items() if n.startswith("web/")}
    check({p.relative_to(portable).as_posix(): digest(p) for p in files(portable / "web")} == expected,
          "打包网页与本轮源码不一致")
    for path in files(portable / "server"):
        rel = path.relative_to(portable)
        check(not set(p.lower() for p in rel.parts) & {"test-data", "models", ".keys", ".git", "jianying"}
              and path.suffix.lower() not in {".db", ".otioz", ".log", ".mp4", ".key"},
              f"服务包含无关文件 {rel}")
    out.mkdir()
    program = out / f"wamx-program-{app}.zip"
    program_zip(portable, program)
    with zipfile.ZipFile(program) as z:
        names = set()
        for entry in z.infolist():
            name = entry.filename
            check(name == entry.orig_filename and name.casefold() not in names
                  and not any(c in name for c in '\\:*?"<>|')
                  and all(p not in ("", ".", "..") and p.rstrip(" .") == p
                          and not PureWindowsPath(p).is_reserved() for p in name.split("/")),
                  "程序包内有重复或不兼容路径")
            names.add(name.casefold())
        check(json.loads(z.read("server/BUILD-INFO.json")) == build, "程序包构建标记发生变化")
    (out / meta.name).write_bytes(meta.read_bytes())
    checksum = digest(program)
    (out / "SHA256SUMS.txt").write_text(
        f"{checksum}  {program.name}\n{digest(meta)}  {meta.name}\n", encoding="utf-8")
    report = dict(kind="program-v2", platform="windows-x86_64", version=app, build_id=build["build_id"],
                  commit=commit, model=build["model"], file=program.name, size=program.stat().st_size,
                  sha256=checksum, signed=False, published=False)
    (out / "CANDIDATE.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--portable", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    kit = source_info(ROOT)
    if args.work:
        check_work(args.work, kit)
    if args.portable and args.out:
        print(json.dumps(make_program(args.portable, args.out, kit)))
    else:
        print(json.dumps({k: kit[k] for k in ("version", "base", "commit")}))


if __name__ == "__main__":
    main()
