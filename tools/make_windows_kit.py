"""从已提交的应用源码和指定的离线资源生成 Windows 构建套件。"""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    "WAMX.spec", "pyproject.toml", "run_wamx.py", "README.md", "backend/qcmix", "web",
    "desktop/tauri/package.json", "desktop/tauri/dist", "desktop/tauri/src-tauri",
    "vendor/margin-license/sdk/license", "design/logo/wamx-appicon.ico", "tools/fonts.conf",
]
MODEL = ["model.bin", "config.json", "configuration.json", "vocabulary.txt", "tokenizer.json"]
NSIS = ["MicrosoftEdgeWebview2Setup.exe", "nsis-3.13.zip", "nsis_tauri_utils.zip"]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def digest(file):
    with file.open("rb") as fp:
        return file_digest(fp, "sha256").hexdigest()


def make(ref, model, offline, sample, destination):
    commit = git("rev-parse", "--verify", ref + "^{commit}").decode().strip()
    version = json.loads(git("show", commit + ":desktop/tauri/src-tauri/tauri.conf.json"))["version"]
    base = f"WAMX-{version}-Windows/"
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"WAMX-{version}-Windows-kit.zip"
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        stage = Path(tmp)
        source = stage / "source.zip"
        git("archive", "--format=zip", "-o", str(source), commit, "--", *SOURCES)
        files = {"source.zip": source, "speech.mp4": sample, "windows_build.py": ROOT / "tools/windows_build.py",
                 "verify_packaged.py": ROOT / "work/audit/verify_packaged.py",
                 "README.md": ROOT / "docs/Windows-构建机-上手指南.md"}
        files.update({"model/" + n: model / n for n in MODEL})
        files.update({"nsis/" + n: offline / n for n in NSIS})
        cmd = stage / "Build-WAMX.cmd"
        cmd.write_text((ROOT / "tools/Build-WAMX.cmd").read_text("ascii"), encoding="ascii", newline="\r\n")
        files[cmd.name] = cmd
        manifest = {"commit": commit, "version": version, "sha256": {k: digest(v) for k, v in files.items()}}
        archive = stage / target.name
        with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=1) as kit:
            kit.writestr(base + "kit.json", json.dumps(manifest, indent=2))
            for name, path in files.items():
                kit.write(path, base + name, compress_type=ZIP_STORED if name.endswith(".zip") else ZIP_DEFLATED)
        with ZipFile(archive) as check:
            if check.testzip() is not None:
                raise ValueError("套件 CRC 校验失败")
        archive.rename(target)
        print(target, digest(target))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", dest="ref", required=True)
    for arg in ["model", "offline", "sample", "destination"]:
        parser.add_argument("--" + arg, type=Path, required=True)
    make(**vars(parser.parse_args()))
