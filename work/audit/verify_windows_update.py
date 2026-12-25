"""Windows 更新。普通测试使用隔离文件，--packaged 仅在 Windows CI 试装后运行。"""
from __future__ import annotations

from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from qcmix import model_files, update, windows_update
from qcmix.version import __version__ as VERSION

OLD_SHA = "97a8ea15104846688d9f9b2e68636be400fc547815d04c2d2620e79158fab21f"
NATIVE_SHA = "7f44cd700ba91d299059cdad9e0a55cec561f49182505df7098de92ed8035b5b"
# Verified stable manifest (268c298347dc), Windows program-v2. Pin even after promotion.
V7_SHA = "19c3a311e21f692e0b831cd0f437d6635b2073e7dce85cc21538cda0d7f76dc7"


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

    def test_preview_exports_only_program_files(self):
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import preview_program
        finally:
            sys.path.pop(0)
        self.assertEqual(preview_program.version(ROOT), VERSION)
        portable, out = self.folder / "portable", self.folder / "hot-update"
        for sub in ("server/_internal", "web/static", "tools", "test-data/library", "models"):
            (portable / sub).mkdir(parents=True)
        # 仅供检查头部与 ZIP 预检的占位数据，不启动程序。
        pe = b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0\x64\x86"
        for name in ("WAMX.exe", "server/wamx-server.exe"):
            (portable / name).write_bytes(pe)
        for name in ("tools/ffmpeg.exe", "models/model.bin", "test-data/library/library.db",
                     "Start-WAMX-Preview.cmd", "web/index.html", "web/static/library.js"):
            (portable / name).write_text("test", encoding="utf-8")
        meta = dict(self.meta, model="none")
        for name in ("server/BUILD-INFO.json", "server/_internal/BUILD-INFO.json"):
            (portable / name).write_text(json.dumps(meta), encoding="utf-8")
        kit = dict(commit=meta["build_commit"], version=VERSION, sha256={
            name: digest(portable / name) for name in ("web/index.html", "web/static/library.js")})
        with self.assertRaises(RuntimeError):
            preview_program.make_program(portable, out, dict(kit, commit=None))
        with self.assertRaises(RuntimeError):
            preview_program.make_program(portable, out, dict(kit, sha256={}))
        extra = portable / "server/用户文件.db"
        extra.write_bytes(b"dummy")
        with self.assertRaises(RuntimeError):
            preview_program.make_program(portable, out, kit)
        extra.rename(portable / "test-data/用户文件.db")
        sidecar = portable / "server/BUILD-INFO.json"
        sidecar.write_text(json.dumps(dict(meta, dirty=True)), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            preview_program.make_program(portable, out, kit)
        sidecar.write_text(json.dumps(meta), encoding="utf-8")
        self.assertFalse(out.exists())
        report = preview_program.make_program(portable, out, kit)
        self.assertFalse(report["signed"] or report["published"])
        self.assertEqual(report["kind"], "program-v2")
        archive = out / report["file"]
        self.assertEqual(report["sha256"], digest(archive))
        self.assertEqual(windows_update.prepare(archive, self.stage, VERSION, selection(archive)), meta["build_id"])
        self.assertEqual({p.name for p in self.stage.iterdir()}, {"web", "server", "WAMX.exe"})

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


def smoke_env(data):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return dict(os.environ, WAMX_UPDATE_DISABLE="1", WAMX_SKIP_SINGLE_INSTANCE="1", WAMX_SHELL_SMOKE="1",
                WAMX_PORT=str(port), WAMX_DATA_ROOT=str(data), WAMX_FRAMELESS="1",
                QCMIX_LIBRARY_DIR=str(data / "library"), QCMIX_OUTPUT_DIR=str(data / "output"),
                WEBVIEW2_USER_DATA_FOLDER=str(data / "wv2"))


def check_navigation(data, version, env):
    logs = data / "logs"
    state = json.loads((logs / "shell-smoke.json").read_bytes())
    assert state["page_loaded"] and state["url"].startswith(f"http://127.0.0.1:{env['WAMX_PORT']}/?")
    assert state["url"].endswith("&v=" + version), state
    log = (logs / "desktop-shell.log").read_text(encoding="utf-8")
    probe = log.rsplit("页面导航完成：" + state["url"], 1)
    assert len(probe) == 2 and any("WAMX-IPC-PROBE-" + s in probe[1] for s in ("max", "ok")), log[-1200:]
    print(f"WebView2 page loaded, IPC passed: {state['url']}", flush=True)


def launch(program, data, version, env):
    """Use the same WebView2 profile and loopback origin across the upgrade."""
    (data / "logs/shell-smoke.json").unlink(missing_ok=True)
    with subprocess.Popen([program / "WAMX.exe"], cwd=program, env=env) as client:
        try:
            def read(url):
                with closing(http.client.HTTPConnection("127.0.0.1", int(env["WAMX_PORT"]), timeout=5)) as conn:
                    conn.request("GET", url)
                    response = conn.getresponse()
                    assert response.status == 200 and response.getheader("Cache-Control") == "no-store", url
                    return response.read()

            deadline = time.monotonic() + 90
            while True:
                try:
                    html = read("/?shell=tauri&v=" + version)
                    break
                except (OSError, http.client.HTTPException):
                    assert client.poll() is None and time.monotonic() < deadline, "packaged server unavailable"
                    time.sleep(0.1)
            assets = ["app.js", "library.js"]
            if version == VERSION:
                assets += ["video.js", "clip-export.js", "video.css", "clip-export.css"]
            for name in assets:
                url = f"/static/{name}?v={version}"
                assert url.encode() in html and read(url) == (program / "web/static" / name).read_bytes(), url
            assert client.wait(timeout=45) == 0
            check_navigation(data, version, env)
        finally:
            if client.poll() is None:
                client.kill()
    time.sleep(2)  # Let the WebView2 profile close before reusing the directory.


def seed_history(db):
    assert db.is_file()
    sample = db.parent / "历史来源.mp4"
    shutil.copyfile(ROOT / "samples/sA.mp4", sample)
    with closing(sqlite3.connect(db)) as c, c:
        assert c.execute("PRAGMA user_version").fetchone() == (7,)
        c.execute("INSERT INTO media(id,name,abs_path,kind,duration,rating,size_bytes) VALUES(1,'旧片',?,'clip',5,5,?)",
                  (str(sample), sample.stat().st_size))
        c.execute("INSERT INTO frameworks(id,name) VALUES(1,'历史框架')")
        c.execute("INSERT INTO slots(id,framework_id,name,position) VALUES(1,1,'开场',0)")
        c.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position,trim_in,trim_out) "
                  "VALUES(7,1,1,'a',0,1.2,4.5),(8,1,1,'a',1,1.2,4.5)")


def check_history(db, version):
    assert db.is_file()
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert c.execute("PRAGMA user_version").fetchone() == (version,)
        assert c.execute("SELECT name,rating FROM media WHERE id=1").fetchone() == ("旧片", 5)
        rows = c.execute("SELECT id,slot_id,media_id,letter,position,trim_in,trim_out "
                         "FROM candidates ORDER BY id").fetchall()
        assert rows == [(7, 1, 1, "a", 0, 1.2, 4.5), (8, 1, 1, "a", 1, 1.2, 4.5)], rows
        tables = {t[0] for t in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert ("clips" in tables) == (version == 8)


def packaged(installed: Path, candidate: Path):
    """Exercise the original installer path and the native updaters on temporary clients."""
    assert os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
    assert candidate.name == f"wamx-program-{VERSION}.zip"
    for folder in ("library", "output"):
        assert (installed / folder / "keep.txt").read_bytes() == b"untouched"
    print("NSIS in-place installation over 0.9.7 preserved library and output")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
        launch(installed, Path(tmp), VERSION, smoke_env(Path(tmp)))
    check_native_update(installed, candidate, legacy_archive(), "0.9.7", OLD_SHA)
    for previous, checksum in (("0.9.10", NATIVE_SHA), ("0.9.11", V7_SHA)):
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
            old = Path(tmp) / f"wamx-program-{previous}.zip"
            url = update.DEFAULT_BASE_URL + f"/releases/stable/{previous}/" + old.name
            subprocess.run(["curl.exe", "-fsSL", "--retry", "3", "--max-time", "300", url, "-o", old], check=True)
            check_native_update(installed, candidate, old, previous, checksum)


def check_native_update(installed: Path, candidate: Path, old: Path, previous: str, checksum: str):
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
        root = Path(tmp) / "中文 内测 [WAMX]"
        assert digest(old) == checksum
        with zipfile.ZipFile(old) as z:
            z.extractall(root)
        assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == previous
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
        env = smoke_env(root)
        db = root / "library/library.db"
        if previous == "0.9.11":
            # NSIS 已校验过模型。测试树与试装目录同卷，仅链接只读资源，避免再拷贝 1.5 GB。
            for folder in ("models", "tools"):
                shutil.copytree(installed / folder, root / folder, copy_function=os.link, dirs_exist_ok=True)
            launch(root, root, previous, env)
            seed_history(db)
            check_history(db, 7)
            run_helper(root, installed, candidate, previous, env, rollback=True)
            check_history(db, 7)
        build = run_helper(root, installed, candidate, previous, env)
        if previous == "0.9.11":
            check_history(db, 8)
            backup, = (db.parent / "backups").glob("before-upgrade-*.db")
            check_history(backup, 7)
            launch(root, root, VERSION, env)
            check_history(db, 8)
            assert list((db.parent / "backups").glob("before-upgrade-*.db")) == [backup]
            assert digest(db.parent / "历史来源.mp4") == digest(ROOT / "samples/sA.mp4")
            for name, sha in model_files.FILES.items():
                assert digest(root / "models" / model_files.MODEL / name) == sha
            print("PASS 0.9.11 rollback + v7 backup, v8 migration, duplicate trims, WebView2 restart and model")
        print(f"Windows {previous} -> {build}: native staged update, restart and data checks passed")


def run_helper(root, installed, candidate, previous, env, rollback=False):
    state = root / "logs/shell-smoke.json"
    state.unlink(missing_ok=True)
    parent = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    try:
        session = root / f".wamx-update-{parent.pid}-{time.time_ns()}"
        session.mkdir()
        build = windows_update.prepare(candidate, session / "new", VERSION, selection(candidate))
        helper = session / "wamx-updater.exe"
        # 0.9.10 已经有原生更新助手，从该版真正的程序中复制。0.9.7 沿用安装后助手。
        shell = installed if previous == "0.9.7" else root
        shutil.copyfile(shell / "WAMX.exe", helper)
        worker = subprocess.Popen([helper, "--finish-windows-update", str(parent.pid), VERSION, root],
                                  cwd=root, env=env)
        try:
            end = time.monotonic() + 20
            while not (session / "READY").exists():
                assert worker.poll() is None and time.monotonic() < end, "no READY"
                time.sleep(0.1)
            assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == previous
            if rollback:
                # READY 后模拟暂存网页丢失。助手已移动 server 时必须回滚三项并重开旧版。
                (session / "new/web").rename(session / "missing-web")
            (session / "COMMIT").write_bytes(b"1")
            parent.communicate(timeout=15)
            code = worker.wait(timeout=120)
            if rollback:
                assert code == 1
                assert "已恢复原文件" in (root / "updates/update.log").read_text(encoding="utf-8")
                end = time.monotonic() + 90
                while not state.is_file():
                    assert time.monotonic() < end, "rollback did not relaunch the previous version"
                    time.sleep(0.2)
                time.sleep(5)
                check_navigation(root, previous, env)
                assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == previous
                return
            assert code == 0
            assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["build_id"] == build
            log = (root / "updates/update.log").read_text(encoding="utf-8")
            print(log, flush=True)
            assert f"已确认 v{VERSION}" in log
            for folder in ("library", "output", "models", "tools", "updates"):
                assert (root / folder / "keep.txt").read_bytes() == b"untouched"
            assert not (session / "backup").exists()
            time.sleep(6)  # allow smoke-mode WebView and sidecar to release their handles
            if previous == "0.9.11":
                check_navigation(root, VERSION, env)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait()
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait()
    return build


if __name__ == "__main__":
    if sys.argv[1:2] == ["--seed"]:
        seed_old(Path(sys.argv[2]).resolve())
    elif sys.argv[1:2] == ["--packaged"]:
        packaged(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    else:
        unittest.main()
