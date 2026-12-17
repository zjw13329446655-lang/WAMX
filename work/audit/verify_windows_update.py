"""Windows 更新。普通测试使用隔离文件，--packaged 仅在 Windows CI 试装后运行。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from qcmix import update, windows_update
from qcmix.version import __version__ as VERSION

OLD_SHA = "97a8ea15104846688d9f9b2e68636be400fc547815d04c2d2620e79158fab21f"


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def selection(file):
    return dict(status="update_available", latest=VERSION, platform=update.PLATFORM_WINDOWS,
                can_self_update=True, program_name=file.name, program_size=file.stat().st_size,
                program_sha256=digest(file))


class PrepareTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="WAMX 中文 目录 [2026] ")
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name)
        self.archive = self.folder / f"wamx-program-{VERSION}.zip"
        self.stage = self.folder / "new"
        self.meta = dict(version=VERSION, build_id=VERSION + "+" + "a"*12,
                         build_commit="a"*40, build_platform="windows-amd64", dirty=False)

    def package(self, extra=None):
        with zipfile.ZipFile(self.archive, "w") as z:
            for entry in windows_update.REQUIRED:
                z.writestr(entry, json.dumps(self.meta) if entry.endswith(".json") else "program")
            if extra:
                # Windows 的 writestr(str, ...) 会在测试读取前就把反斜杠规范化。
                # 直接保留待测的原始条目名，保证两端生成相同的样本。
                item = zipfile.ZipInfo(extra)
                item.filename = extra
                z.writestr(item, "unexpected")
        if extra:
            with zipfile.ZipFile(self.archive) as z:
                self.assertEqual(z.infolist()[-1].orig_filename, extra)
        return selection(self.archive)

    def test_unicode_stage(self):
        result = self.package("web/中文 文件.js")
        self.assertEqual(windows_update.prepare(self.archive, self.stage, VERSION, result), self.meta["build_id"])
        self.assertTrue((self.stage / "web/中文 文件.js").is_file())

    def test_digest_and_signature(self):
        result = self.package()
        for override in (dict(program_size=0), dict(program_sha256="0"*64),
                         dict(latest="0.9.9"), dict(status="error"), dict(can_self_update=False)):
            with self.assertRaises(ValueError):
                windows_update.prepare(self.archive, self.stage, VERSION, result | override)
            self.assertFalse(self.stage.exists())

    def test_stale_build(self):
        self.meta["version"] = "0.0.0"
        with self.assertRaises(ValueError):
            windows_update.prepare(self.archive, self.stage, VERSION, self.package())
        self.assertFalse(self.stage.exists())

    def test_zip_layout(self):
        for entry in ["web/../library/db", "web/../../output/x", "web\\evil", "server/CON.txt",
                      "server/a:stream", "models/model.bin", "web/INDEX.HTML", "server/x./file"]:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                windows_update.prepare(self.archive, self.stage, VERSION, self.package(entry))
            self.assertFalse(self.stage.exists())


def legacy_archive():
    return Path(os.environ["RUNNER_TEMP"]) / "wamx-program-0.9.7.zip"


def seed_old(dest: Path):
    """Set up old files before the NSIS /D= test. Use only a fresh CI directory."""
    assert os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
    assert dest.parent == Path(os.environ["RUNNER_TEMP"]).resolve() and not dest.exists()
    old = legacy_archive()
    url = update.DEFAULT_BASE_URL + "/releases/stable/0.9.7/" + old.name
    subprocess.run(["curl.exe", "-fsSL", "--retry", "3", "--max-time", "300", url, "-o", old], check=True)
    assert digest(old) == OLD_SHA
    with zipfile.ZipFile(old) as z:
        z.extractall(dest)
    assert json.loads((dest / "server/BUILD-INFO.json").read_bytes())["version"] == "0.9.7"
    for folder in ("library", "output"):
        (dest / folder).mkdir()
        (dest / folder / "keep.txt").write_bytes(b"untouched")


def packaged(installed: Path, candidate: Path):
    """Use an actual 0.9.7 program directory. Only simulate the old shell's exit signal."""
    assert os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
    assert candidate.name == f"wamx-program-{VERSION}.zip"
    for folder in ("library", "output"):
        assert (installed / folder / "keep.txt").read_bytes() == b"untouched"
    print("NSIS in-place installation over 0.9.7 preserved library and output")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
        directory = Path(tmp)
        root = directory / "中文 内测 [WAMX]"
        old = legacy_archive()
        assert digest(old) == OLD_SHA
        with zipfile.ZipFile(old) as z:
            z.extractall(root)
        assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == "0.9.7"
        for folder in ("library", "output", "models", "tools", "updates"):
            (root / folder).mkdir()
            (root / folder / "keep.txt").write_bytes(b"untouched")
        # Preflight errors from the actual packaged server must be recoverable.
        bad = root / "updates" / candidate.name
        bad.write_bytes(b"bad")
        # Use the installed server with its own sibling session directory for this negative test.
        with tempfile.TemporaryDirectory(prefix=".wamx-update-", dir=installed) as check:
            failure = subprocess.run([installed / "server/wamx-server.exe", "--prepare-windows-update",
                                      VERSION, bad, check], timeout=30, env=dict(os.environ,
                                      QCMIX_DATA_ROOT=str(root), WAMX_UPDATE_DISABLE="1"))
            assert failure.returncode and (Path(check) / "error.txt").is_file()
            assert not (Path(check) / "new").exists()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, WAMX_UPDATE_DISABLE="1", WAMX_SKIP_SINGLE_INSTANCE="1", WAMX_SHELL_SMOKE="1",
                   WAMX_PORT=str(port), WAMX_DATA_ROOT=str(root))
        parent = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        try:
            session = root / f".wamx-update-{parent.pid}-42"
            session.mkdir()
            build = windows_update.prepare(candidate, session / "new", VERSION, selection(candidate))
            helper = session / "wamx-updater.exe"
            shutil.copyfile(installed / "WAMX.exe", helper)
            worker = subprocess.Popen([helper, "--finish-windows-update", str(parent.pid), VERSION, root],
                                      cwd=root, env=env)
            try:
                end = time.monotonic() + 20
                while not (session / "READY").exists():
                    assert worker.poll() is None and time.monotonic() < end, "no READY"
                    time.sleep(0.1)
                assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == "0.9.7"
                (session / "COMMIT").write_bytes(b"1")
                parent.communicate(timeout=15)
                assert worker.wait(timeout=120) == 0
                assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["build_id"] == build
                log = (root / "updates/update.log").read_text(encoding="utf-8")
                print(log, flush=True)
                assert f"已确认 v{VERSION}" in log
                for folder in ("library", "output", "models", "tools", "updates"):
                    assert (root / folder / "keep.txt").read_bytes() == b"untouched"
                assert not (session / "backup").exists()
                time.sleep(6)  # allow smoke-mode WebView and sidecar to release their handles
            finally:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait()
        finally:
            if parent.poll() is None:
                parent.kill()
                parent.wait()
        print(f"Windows 0.9.7 -> {build}: native staged update, restart and data checks passed")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--seed"]:
        seed_old(Path(sys.argv[2]).resolve())
    elif sys.argv[1:2] == ["--packaged"]:
        packaged(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    else:
        unittest.main()
