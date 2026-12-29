"""Windows 更新。普通测试只使用隔离文件，NSIS 和原生助手只在 Windows CI 运行。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, ExitStack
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
import threading
import time
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools"))
import release_cache
from qcmix import model_files, update, windows_update
from qcmix.version import __version__ as VERSION

# 旧工作流按 0.9.12 → 0.9.13 回放。签名、精确大小及 SHA-256 由历史清单提供。
V8_VERSION = "0.9.12"
V8_SOURCES = (V8_VERSION, "0.9.13")
LEGACY_SOURCES = ("0.9.7", "0.9.10", "0.9.11")


def history(version, kind="program"):
    item = release_cache.package(version, kind)
    root = Path(os.environ["RUNNER_TEMP"]) / "wamx-history"
    return release_cache.fetch(item, root)


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def selection(file):
    return dict(status="update_available", latest=VERSION, platform=update.PLATFORM_WINDOWS,
                can_self_update=True, program_name=file.name, program_size=file.stat().st_size,
                program_sha256=digest(file))


def failed_executable_launch(log):
    # 故意写坏的临时 EXE 在 Windows 上可触发格式错误或机器类型不匹配。
    _, start, attempt = log.rpartition(f"主程序已退出，开始安装 v{VERSION}")
    failure, restored, _ = attempt.partition("已恢复原文件")
    return bool(start and restored and any(
        "更新失败" in line and ("(os error 193)" in line or "(os error 216)" in line)
        for line in failure.splitlines()
    ))


class PrepareTests(unittest.TestCase):
    def test_ipc_probe_requires_a_final_result(self):
        initial = "WAMX-IPC-PROBE"
        final = initial + "-ok"
        label = "IPC 探针窗口标题："
        self.assertTrue(probe_complete(label + final, set()))
        self.assertTrue(probe_complete(label + initial, {initial, final}))
        self.assertFalse(probe_complete(label + initial, {initial}))
        self.assertTrue(probe_complete(label + initial, {initial}, confirmed=final))
        self.assertFalse(probe_complete(label + initial, set(), confirmed=final))
        self.assertFalse(probe_complete(label + initial, {initial + "-max"}, confirmed=final))
        self.assertFalse(probe_complete(label + initial + "-fail", {initial}, confirmed=final))
        self.assertFalse(probe_complete("", {final}))
        self.assertFalse(probe_complete(label + initial + "-fail", {final}))
        self.assertFalse(probe_complete(label + initial, {initial + "-fail", final}))
        self.assertFalse(probe_complete(label + final + "-other", set()))
        self.assertFalse(probe_complete(label + final, {initial + "-max"}))
        self.assertFalse(probe_complete(label + final, {initial + "-unknown"}))
        self.assertFalse(probe_complete(label + initial, {initial + "-fail", initial, final}))
        self.assertFalse(probe_complete(label + initial + "\n" + label + final, {final}))

    def test_legacy_receipt_cannot_satisfy_candidate_or_conflicting_titles(self):
        initial = {"title": "WAMX-IPC-PROBE", "status": "resolved"}
        done = dict(initial, title=initial["title"] + "-ok")
        data = dict(url="exact", writes=[initial, done])
        self.assertEqual(legacy_terminal([data], "0.9.11", "exact"), done["title"])
        for version in (VERSION, "0.9.7"):
            with self.assertRaises(AssertionError):
                legacy_terminal([data], version, "exact")
        for bad in ([], [data, data], [dict(data, url="wrong")],
                    [dict(data, writes=[initial, dict(done, status="rejected")])],
                    [dict(data, writes=[initial, dict(done, title=initial["title"]+"-fail")])],
                    [dict(data, writes=[initial, initial])], [dict(data, writes=[done, initial])]):
            with self.assertRaises(AssertionError):
                legacy_terminal(bad, "0.9.11", "exact")

    def test_failed_executable_launch(self):
        start = f"主程序已退出，开始安装 v{VERSION}\n"
        restored = "\n已恢复原文件，重新启动旧版"
        for code in (193, 216):
            self.assertTrue(failed_executable_launch(start + f"更新失败 (os error {code})" + restored))
        for other in ("更新失败 (os error 5)", "更新失败 (os error 2160)",
                      "更新失败\n(os error 216)", "已恢复原文件\n更新失败 (os error 193)"):
            self.assertFalse(failed_executable_launch(start + other + restored))
        prior = start + "更新失败 (os error 216)" + restored
        self.assertFalse(failed_executable_launch(prior + start + "更新失败 (os error 5)" + restored))

    def test_only_clean_expired_shell_sample_can_be_probed_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            logs = root / "logs"
            logs.mkdir()
            env = {"WAMX_PORT": "9999", "RUNNER_TEMP": folder}
            url = "http://127.0.0.1:9999/?probe=1&v=" + VERSION
            state = json.dumps(dict(page_loaded=True, url=url))
            (logs / "shell-smoke.json").write_text(state)
            pending = "WAMX-IPC-PROBE"
            log = f"页面导航完成：{url}\nIPC 探针窗口标题：{pending}\n结束 sidecar 完成"
            path = logs / "desktop-shell.log"
            def check(text, seen):
                path.write_text(text, encoding="utf-8")
                check_navigation(root, VERSION, env, seen)
            with self.assertRaises(ProbeWindowExpired):
                check(log, {pending})
            for text, seen in [(log, set()), (log, {pending, pending+"-fail"}),
                               (log.replace(pending, pending+"-fail"), {pending}),
                               (log.split("结束")[0], {pending}), (log.replace(url, "wrong"), {pending})]:
                with self.assertRaises(AssertionError):
                    check(text, seen)
            args = (root, root, VERSION, env)
            with patch(__name__ + "._launch_once", side_effect=[ProbeWindowExpired(), None,
                                                               ProbeWindowExpired()]) as launch_one, \
                    patch("time.sleep"):
                launch(*args)
                self.assertEqual(launch_one.call_count, 2)
                with self.assertRaises(ProbeWindowExpired):
                    launch(*args)
                self.assertEqual(launch_one.call_count, 3)
            with patch(__name__ + "._launch_once", side_effect=AssertionError()) as launch_one:
                with self.assertRaises(AssertionError):
                    launch(*args)
                launch_one.assert_called_once()

    def test_nsis_bundle_marker(self):
        raw = b"MZ__TAURI_BUNDLE_TYPE_VAR_UNK\0__TAURI_BUNDLE_TYPE_VAR_NSS"
        self.assertEqual(nsis_shell(raw), raw.replace(b"UNK", b"NSS"))
        for invalid in (b"MZ", raw + raw, nsis_shell(raw)):
            with self.assertRaises(AssertionError):
                nsis_shell(invalid)

    def test_installer_scope(self):
        # 即便在托管 runner 运行回归套件，也必须拒绝其他位置。
        other = ROOT / "not-an-install-directory"
        with self.assertRaises(RuntimeError):
            seed_old(other)
        with self.assertRaises(RuntimeError):
            install_v8(other, ROOT)
        with self.assertRaises(RuntimeError):
            packaged(other, ROOT)

        for job in ("fresh", *LEGACY_SOURCES, *V8_SOURCES):
            with self.subTest(job=job), self.assertRaises(RuntimeError):
                installation_job(job, other, ROOT)

    def test_source_version(self):
        for source in (*LEGACY_SOURCES, V8_VERSION):
            validate_source(source, "0.9.13")
        for source in ("0.9.13", "0.9.14", "0.9.9", "undefined"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                validate_source(source, "0.9.13")

    def test_isolated_dispatch(self):
        """只验证调度、隔离与顺序。安装、升级及 WebView2 仍由托管机分别实测。"""
        import release_pipeline as flow
        module = sys.modules[__name__]
        dest = self.folder / "wamx-install-check"
        head = "e" * 40
        out = ROOT / "dist-release" / head / "windows"
        for job, expected in [
            ("fresh", ["fresh_install"]),
            ("0.9.12", ["upgrade_v8"]),
            ("0.9.13", ["upgrade_v8"]),
            ("combined-v8", ["upgrade_v8", "fresh_install"]),
            ("0.9.7", ["seed_old", "install", "check_payload", "check_overlay", "check_legacy"]),
            ("0.9.10", ["install", "check_payload", "check_legacy"]),
            ("0.9.11", ["install", "check_payload", "check_legacy"]),
        ]:
            with self.subTest(job=job), ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=str(self.folder), GITHUB_SHA=head))
                stack.enter_context(patch.object(module, "VERSION", "0.9.14"))
                stack.enter_context(patch.object(module, "isolated_runner", return_value=self.folder))
                stack.enter_context(patch.object(flow, "check_source", return_value=head))
                check = stack.enter_context(patch.object(flow, "check_artifacts"))
                stack.enter_context(patch.object(module, "digest", return_value="fixture"))
                calls = Mock()
                for name in ("fresh_install", "upgrade_v8", "seed_old", "install",
                             "check_payload", "check_overlay", "check_legacy"):
                    fn = stack.enter_context(patch.object(module, name))
                    calls.attach_mock(fn, name)
                calls.install.side_effect = lambda _exe, path: path.mkdir()
                installation_job(job, dest, out)
                check.assert_called_once_with(out, flow.WIN, head)
                self.assertEqual([call[0] for call in calls.mock_calls], expected)
                if job in LEGACY_SOURCES:
                    self.assertEqual(calls.check_legacy.call_args.args[-1], job)
                if job in V8_SOURCES:
                    self.assertEqual(calls.upgrade_v8.call_args.args[-1], job)
                self.assertFalse(dest.exists())

    def test_temporary_lock(self):
        locked = PermissionError("fixture")
        locked.winerror = 32
        with patch.object(time, "sleep") as sleep:
            action = Mock(side_effect=[locked, 42])
            self.assertEqual(retry_locked(action), 42)
            sleep.assert_called_once_with(1)
            action = Mock(side_effect=locked)
            with self.assertRaises(PermissionError):
                retry_locked(action)
            self.assertEqual(action.call_count, 4)
            action = Mock(side_effect=AssertionError("data"))
            with self.assertRaises(AssertionError):
                retry_locked(action)
            self.assertEqual(action.call_count, 1)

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

    def test_v8_history(self):
        from qcmix import db
        library = self.folder / "library"
        library.mkdir()
        path = library / "library.db"
        with closing(sqlite3.connect(path)) as c:
            c.executescript(db.SCHEMA + "\nPRAGMA user_version=8;")
        before = seed_v8(self.folder)
        with closing(sqlite3.connect(path)) as c:
            c.executescript(db.SCHEMA)
            check_v8(self.folder, before)
            c.execute("DELETE FROM settings WHERE key='output_root'")
            c.commit()
            with self.assertRaisesRegex(AssertionError, "output_root"):
                check_v8(self.folder, before)
            c.execute("INSERT INTO settings VALUES('output_root',?)", before["output_root"])
            c.execute("UPDATE candidates SET letter='b' WHERE id=7")
            c.commit()
            with self.assertRaisesRegex(AssertionError, "candidates"):
                check_v8(self.folder, before)
            c.execute("UPDATE candidates SET letter='a' WHERE id=7")
            c.commit()
        (self.folder / "output/历史成片.mp4").write_bytes(b"changed")
        with self.assertRaisesRegex(AssertionError, "历史成片"):
            check_v8(self.folder, before)

    def test_damaged_payload(self):
        expected = self.package()
        with self.archive.open("r+b") as stream:
            stream.write(b"xx")
        with self.assertRaisesRegex(ValueError, "完整性"):
            windows_update.prepare(self.archive, self.stage, VERSION, expected)
        self.assertFalse(self.stage.exists())


def isolated_runner(dest: Path):
    """历史安装和新装路径仅限托管 Windows 验收机的指定临时目录。"""
    if (not __debug__ or sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise RuntimeError("仅可在隔离的 GitHub Windows runner 试装")
    runner = Path(os.environ["RUNNER_TEMP"]).resolve()
    if dest != runner / "wamx-install-check":
        raise RuntimeError("试装路径不在指定的临时目录内")
    return runner


def seed_old(dest: Path):
    """Set up old files before the NSIS /D= test. Use only a fresh CI directory."""
    isolated_runner(dest)
    if dest.exists():
        raise RuntimeError("试装目录已存在")
    old = history("0.9.7")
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
                QCMIX_DATA_ROOT=str(data), WAMX_JY_SESSION="",
                QCMIX_LIBRARY_DIR=str(data / "library"), QCMIX_OUTPUT_DIR=str(data / "output"),
                WEBVIEW2_USER_DATA_FOLDER=str(data / "wv2"))


class ProbeWindowExpired(TimeoutError):
    """The smoke host closed normally before the pending IPC returned."""


def probe_complete(log, observed, *, confirmed=None):
    # Legacy probes send the initial title concurrently. A real terminal
    # title can therefore precede the pending value sampled by the shell.
    label = "IPC 探针窗口标题："
    titles = [s.split(label, 1)[1] for s in log.splitlines() if label in s]
    good = {"WAMX-IPC-PROBE-max", "WAMX-IPC-PROBE-ok"}
    values = set(titles) | set(observed)
    if confirmed is not None:
        if confirmed not in good or not observed:
            return False
        values.add(confirmed)
    return len(titles) == 1 and values <= good | {"WAMX-IPC-PROBE"} and len(values & good) == 1


def observe_smoke(*, client=None, relaunched=None, seconds=45, ready=None, stop=None):
    """Probe only our child PID or the helper's unique isolated WAMX executable."""
    import ctypes
    from ctypes import wintypes as wt
    assert (client is None) != (relaunched is None)
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    kernel.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
    visitor = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user.EnumWindows.argtypes = (visitor, wt.LPARAM)
    user.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
    user.GetWindowTextW.argtypes = (wt.HWND, wt.LPWSTR, ctypes.c_int)
    seen = set()
    owners = set()

    def matches(pid):
        if client is not None:
            return pid == client.pid
        proc = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not proc:
            return False
        try:
            size = wt.DWORD(32768)
            path = ctypes.create_unicode_buffer(size.value)
            return (kernel.QueryFullProcessImageNameW(proc, 0, path, ctypes.byref(size))
                    and Path(path.value) == relaunched)
        finally:
            kernel.CloseHandle(proc)

    windows, trace, errors = {}, [], []
    owner_windows = set()

    @visitor
    def collect(window, _):
        try:
            pid = wt.DWORD()
            user.GetWindowThreadProcessId(window, ctypes.byref(pid))
            if matches(pid.value):
                windows[window] = pid.value
        except Exception as error:
            errors.append(error)
            return False
        return True

    started = time.perf_counter()
    deadline = started + seconds
    scan, absent = started, None
    text = ctypes.create_unicode_buffer(128)
    if ready:
        ready.set()
    while time.perf_counter() < deadline:
        if stop and stop.is_set():
            break
        if client is not None and client.poll() is not None:
            break
        now = time.perf_counter()
        if now >= scan:
            windows.clear()
            if not user.EnumWindows(collect, 0):
                raise errors[0] if errors else ctypes.WinError(ctypes.get_last_error())
            scan = now + (0.08 if windows else 0.02)
        # Re-enumerating the desktop per sample would miss millisecond-long
        # titles. Only read handles already bound to our isolated binary.
        for hwnd, expected in windows.items():
            pid = wt.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != expected or not user.GetWindowTextW(hwnd, text, len(text)):
                continue
            value = text.value
            if value.startswith("WAMX-IPC-PROBE"):
                owners.add(expected)
                owner_windows.add(hwnd)
                seen.add(value)
                if not trace or trace[-1][1] != value:
                    trace.append([round(1000 * (now - started), 3), value])
        if windows:
            absent = None
        elif owners:
            absent = absent or now
            if client is None and now - absent > 0.3:
                break
        # Sleep() can lose the entire interval between two consecutive
        # WM_SETTEXTs. Poll only our windows, stop spinning once a terminal
        # state has been captured or the short startup interval is over.
        if not windows:
            time.sleep(0.006)
        elif seen - {"WAMX-IPC-PROBE"} or (trace and now - started > trace[0][0] / 1000 + 2):
            time.sleep(0.003)
    print(f"IPC native pid={sorted(owners)} observations={sorted(seen)} timeline_ms={trace}", flush=True)
    assert len(owners) <= 1 and len(owner_windows) <= 1, "IPC 实测包含多个实例或窗口"
    if client is not None:
        assert client.wait(timeout=0.1) == 0
    else:
        assert owners and absent, "未确认助手重启窗口的身份或退出"
    return seen


def check_port_closed(env):
    """Check the IPv4 listener table. TIME_WAIT sockets are not listeners."""
    import ctypes
    from ctypes import wintypes as wt

    port = int(env["WAMX_PORT"])
    get_table = ctypes.WinDLL("iphlpapi").GetTcpTable
    get_table.argtypes = (ctypes.c_void_p, ctypes.POINTER(wt.DWORD), wt.BOOL)
    get_table.restype = wt.DWORD
    deadline = time.monotonic() + 8
    size = wt.DWORD(0)
    while time.monotonic() < deadline:
        data = ctypes.create_string_buffer(size.value) if size.value else None
        rc = get_table(data, ctypes.byref(size), False)
        if rc == 122:  # ERROR_INSUFFICIENT_BUFFER, including the initial size query
            continue
        if rc:
            raise ctypes.WinError(rc)
        raw = data.raw
        count = int.from_bytes(raw[:4], "little")
        assert 4 + 20 * count <= len(raw)
        # MIB_TCPROW starts with state, local address and network-order port.
        if not any(int.from_bytes(raw[i:i+4], "little") == 2 and
                   int.from_bytes(raw[i+8:i+10], "big") == port
                   for i in range(4, 4 + 20 * count, 20)):
            print("PASS sidecar port released", port, flush=True)
            return
        time.sleep(0.1)
    raise AssertionError("退出后 sidecar 仍占用端口")


def check_navigation(data, version, env, observed, receipts=None):
    logs = data / "logs"
    state = json.loads((logs / "shell-smoke.json").read_bytes())
    assert state["page_loaded"] and state["url"].startswith(f"http://127.0.0.1:{env['WAMX_PORT']}/?")
    assert state["url"].endswith("&v=" + version), state
    log = (logs / "desktop-shell.log").read_text(encoding="utf-8")
    probe = log.rsplit("页面导航完成：" + state["url"], 1)
    terminal = None
    if receipts is not None:
        terminal = legacy_terminal(receipts, version, state["url"])
        print("IPC legacy same-window original writes (temporary observer page)", receipts, flush=True)
        assert observed and observed <= {"WAMX-IPC-PROBE", terminal}
        assert len(probe) == 2 and "结束 sidecar 完成" in probe[1]
        if observed == {"WAMX-IPC-PROBE"}:
            print("IPC legacy native title pending, terminal proven by original setTitle receipt", flush=True)
    if terminal is None and len(probe) == 2 and observed == {"WAMX-IPC-PROBE"}:
        label = "IPC 探针窗口标题："
        titles = [s.split(label, 1)[1] for s in probe[1].splitlines() if label in s]
        if titles == ["WAMX-IPC-PROBE"] and "结束 sidecar 完成" in probe[1]:
            raise ProbeWindowExpired(state["url"] + probe[1][-1200:])
    assert len(probe) == 2 and probe_complete(probe[1], observed, confirmed=terminal), log[-1200:]
    print(f"WebView2 page loaded, IPC passed: {state['url']}", flush=True)


def launch(program, data, version, env):
    """Use the same WebView2 profile and loopback origin across the upgrade."""
    try:
        _launch_once(program, data, version, env)
    except ProbeWindowExpired as exc:
        # One new process per hosted job, only after clean shutdown. Never
        # repeat a helper-driven restart, migration, installer or assertion.
        record = Path(env["RUNNER_TEMP"]) / "wamx-ipc-pending.log"
        if record.exists():
            raise
        with record.open("x", encoding="utf-8") as stream:
            stream.write(str(exc))
        print(f"IPC sample expired, one fresh shell process required: {exc}", flush=True)
        time.sleep(3)
        _launch_once(program, data, version, env)
        print("IPC passed on the single additional process", flush=True)


def _launch_once(program, data, version, env):
    (data / "logs/shell-smoke.json").unlink(missing_ok=True)
    with historical_observer(program, version, env) as (env, receipts), \
            ThreadPoolExecutor(max_workers=1) as observer, \
            subprocess.Popen([program / "WAMX.exe"], cwd=program, env=env) as client:
        try:
            observations = observer.submit(observe_smoke, client=client, seconds=135)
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
                assets += ["video.js", "clip-export.js", "video.css", "clip-export.css",
                           "ui-interactions.js", "ui-interactions.css"]
            for name in assets:
                url = f"/static/{name}?v={version}"
                assert url.encode() in html and read(url) == (program / "web/static" / name).read_bytes(), url
            observed = observations.result()
            check_port_closed(env)
            check_navigation(data, version, env, observed, receipts)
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


def seed_v8(data):
    """只向旧程序刚建的空库添加合成记录。原片和历史输出均为项目样片的副本。"""
    path = data / "library/library.db"
    assert path.is_file()
    sample, output = data / "library/冬日 原片.mp4", data / "output/历史成片.mp4"
    preferred = data / "自选 输出目录"
    preferred.mkdir()
    (preferred / "保留.txt").write_bytes(b"isolated-preference-only")
    output.parent.mkdir(exist_ok=True)
    for dest in (sample, output):
        with (ROOT / "samples/sA.mp4").open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    rules = [dict(candidate_ids=[7], text="冬日", position="before_seq")]
    config = [dict(framework_id=1, count=1, ratios=["9:16"], name_tpl="{框架}_{序号}", name_rules=rules)]
    with closing(sqlite3.connect(path)) as c, c:
        assert c.execute("PRAGMA user_version").fetchone() == (8,)
        assert c.execute("SELECT COUNT(*) FROM media").fetchone() == (0,)
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('output_root',?)", (str(preferred),))
        c.execute("INSERT INTO folders(id,name,sort_order) VALUES(1,'冬日',1),(2,'夏日',0)")
        c.execute("INSERT INTO tags(id,name,sort_order,scope) VALUES"
                  "(1,'近景',1,'media'),(2,'远景',0,'media'),(3,'节奏',1,'music'),(4,'轻快',0,'music')")
        c.execute("INSERT INTO media(id,folder_id,name,abs_path,kind,duration,width,height,fps,ratio,"
                  "has_audio,rating,size_bytes) VALUES(1,1,'原片',?,'video',6,720,1280,25,'9:16',1,5,?)",
                  (str(sample), sample.stat().st_size))
        c.execute("UPDATE sqlite_sequence SET seq=2 WHERE name='media'")
        c.execute("INSERT INTO clips(id,source_id,start_us,end_us,folder_id,name,rating,note) "
                  "VALUES(2,1,1250000,4750000,2,'原片 · 裁剪 01',5,'精裁备注')")
        c.execute("INSERT INTO clip_numbers VALUES(1,1)")
        c.execute("INSERT INTO media_tags VALUES(1,1),(2,1),(2,2)")
        c.execute("INSERT INTO frameworks(id,name,note) VALUES(1,'旧框架','保留这段备注')")
        c.execute("INSERT INTO slots(id,framework_id,name,position) VALUES(1,1,'结尾',1),(2,1,'开场',0)")
        c.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position,trim_in,trim_out) VALUES"
                  "(7,2,2,'a',0,NULL,NULL),(8,2,1,'',1,NULL,NULL),(9,1,1,'a',0,0.25,1.25),"
                  "(10,1,2,'c',1,NULL,NULL)")
        c.execute("INSERT INTO tasks(id,name,config,status,total,planned,done,output_dir) "
                  "VALUES(1,'历史任务',?,'done',1,1,1,?)",
                  (json.dumps(config, ensure_ascii=False), str(output.parent)))
        c.execute("INSERT INTO results(id,task_id,index_num,name,abs_path,framework_id,duration,ratio) "
                  "VALUES(1,1,1,?,?,1,6,'9:16')", (output.name, str(output)))
    return snapshot_v8(data)


def snapshot_v8(data):
    path = data / "library/library.db"
    assert path.is_file()
    records = {}
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert c.execute("PRAGMA user_version").fetchone() == (8,)
        for table in ("folders", "tags", "media", "clips", "clip_numbers", "media_tags",
                      "frameworks", "slots", "candidates", "tasks", "results"):
            records[table] = c.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        records["media_sequence"] = c.execute("SELECT seq FROM sqlite_sequence WHERE name='media'").fetchone()
        records["output_root"] = c.execute("SELECT value FROM settings WHERE key='output_root'").fetchone()
        records["intervals"] = c.execute(
            "SELECT id,source_id,clip_in,clip_out,duration FROM media_items ORDER BY id").fetchall()
    for name in ("library/冬日 原片.mp4", "output/历史成片.mp4", "自选 输出目录/保留.txt"):
        records[name] = digest(data / name)
    return records


def check_v8(data, before):
    after = snapshot_v8(data)
    for key, expected in before.items():
        assert after[key] == expected, f"v8 数据发生变化 {key}"


def nsis_shell(program):
    # Tauri 制作 NSIS 时把唯一的 UNK 标记改为 NSS。严格限定替换位置，
    # 只对安装器落盘的主程序生效，程序 ZIP 的替换与回退仍逐字节比对。
    marker = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
    assert program.count(marker) == 1, "程序 ZIP 的 Tauri 包类型标记不唯一或缺失"
    return program.replace(marker, b"__TAURI_BUNDLE_TYPE_VAR_NSS")


def check_program(root, archive, version, head, *, nsis=False):
    """逐文件比对实际安装内容和同提交的程序 ZIP，包括两处构建记录。"""
    with zipfile.ZipFile(archive) as bundle:
        info = json.loads(bundle.read("server/BUILD-INFO.json"))
        assert info["version"] == version and info["build_commit"] == head and info["dirty"] is False
        assert info["build_platform"] == "windows-amd64" and info["model"] == model_files.MODEL
        assert info["build_id"] == f"{version}+{head[:12]}"
        assert json.loads(bundle.read("server/_internal/BUILD-INFO.json")) == info
        for entry in bundle.infolist():
            if nsis and entry.filename == "WAMX.exe":
                assert (root / entry.filename).read_bytes() == nsis_shell(bundle.read(entry)), entry.filename
                continue
            with bundle.open(entry) as src:
                assert digest(root / entry.filename) == hashlib.file_digest(src, "sha256").hexdigest(), entry.filename


def check_payload(root, archive, version, head, *, nsis=False):
    check_program(root, archive, version, head, nsis=nsis)
    for name, sha in model_files.FILES.items():
        assert digest(root / "models" / model_files.MODEL / name) == sha, name
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        assert (root / "tools/ffmpeg/win-amd64" / exe).is_file()
    print(f"PASS {version} installed payload, model and BUILD-INFO {head}", flush=True)


def receipt_server(origin):
    import secrets
    from http.server import BaseHTTPRequestHandler, HTTPServer

    route = "/" + secrets.token_hex(16)
    receipts = []

    class Receipt(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if self.path != route or self.headers.get("Origin") != origin or not 0 < n <= 4096:
                self.send_error(403)
                return
            receipts.append(json.loads(self.rfile.read(n)))
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.end_headers()

    endpoint = HTTPServer(("127.0.0.1", 0), Receipt)
    endpoint.timeout = 0.5
    return endpoint, receipts, f"http://127.0.0.1:{endpoint.server_port}{route}"


@contextmanager
def historical_observer(program, version, env):
    """Use the installed executable, server and DB, with an observer on a temporary web copy."""
    if version == VERSION or version not in {"0.9.11", "0.9.12", "0.9.13"}:
        yield env, None
        return
    runner = isolated_runner(Path(os.environ["RUNNER_TEMP"]).resolve() / "wamx-install-check")
    assert program.resolve().is_relative_to(runner) and env["WAMX_SHELL_SMOKE"] == "1"
    frame = program / "web/static/frame.js"
    original = "56b67f3b37d4bb901298504b296527e2703d5b1235b48df954c8a39309d02aa9"
    assert digest(frame) == original
    origin = f"http://127.0.0.1:{env['WAMX_PORT']}"
    with install_scratch(runner) as resources:
        web = resources / "web"
        shutil.copytree(program / "web", web)
        for name in ("tools", "models"):
            if (program / name).is_dir():
                shutil.copytree(program / name, resources / name, copy_function=os.link)
        marker = b'<script src="/static/frame.js">'
        index = web / "index.html"
        html = index.read_bytes()
        assert html.count(marker) == 1 and digest(web / "static/frame.js") == original
        index.write_bytes(html.replace(marker, b'<script src="/static/ipc-observe.js"></script>' + marker))
        endpoint, receipts, address = receipt_server(origin)
        with endpoint:
            script = Path(__file__).parent / "fixtures/observe_legacy.js"
            with (web / "static/ipc-observe.js").open("x", encoding="utf-8") as js:
                js.write("window.wamxProbeReceipt=" + json.dumps(address) + ";\n" + script.read_text(encoding="utf-8"))
            thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
            thread.start()
            try:
                yield dict(env, WAMX_RESOURCE_ROOT=str(resources),
                           WAMX_SIDECAR_BIN=str(program / "server/wamx-server.exe")), receipts
            finally:
                endpoint.shutdown()
                thread.join()
        assert digest(frame) == digest(web / "static/frame.js") == original


def legacy_terminal(receipts, version, url):
    assert version != VERSION and version in {"0.9.11", "0.9.12", "0.9.13"}
    assert len(receipts) == 1 and receipts[0]["url"] == url, "原版 IPC 缺少唯一回执"
    initial, final = receipts[0]["writes"]
    assert initial == {"title": "WAMX-IPC-PROBE", "status": "resolved"}
    assert final["status"] == "resolved" and final["title"] in ("WAMX-IPC-PROBE-ok", "WAMX-IPC-PROBE-max")
    return final["title"]


def webview_fixture(web, origin):
    """给临时页面副本添加测试入口。只监听本机，回执限本轮页面和随机路径。"""
    import base64
    endpoint, receipts, address = receipt_server(origin)
    videos = [base64.b64encode((ROOT / "samples" / name).read_bytes()).decode() for name in ("sA.mp4", "sB.mp4")]
    config = dict(videos=videos + ["YWJj"], report=address)
    fixture = (Path(__file__).parent / "fixtures/webview_selection.js").read_text(encoding="utf-8")
    with (web / "static/wamx-ui-check.js").open("x", encoding="utf-8") as script:
        script.write("window.wamxUiTest=" + json.dumps(config) + ";\n" + fixture)
    index = web / "index.html"
    html = index.read_bytes()
    marker = b'<script src="/static/theme.js">'
    assert html.count(marker) == 1
    index.write_bytes(html.replace(marker, b'<script src="/static/wamx-ui-check.js"></script>' + marker))
    return endpoint, receipts


def webview_ui(dest, data):
    runner = isolated_runner(dest)
    assert data.resolve().is_relative_to(runner)
    data.mkdir()
    resources = data / "resources"
    for folder in ("server", "models", "tools"):
        shutil.copytree(dest / folder, resources / folder, copy_function=os.link)
    shutil.copytree(dest / "web", resources / "web")
    env = smoke_env(data)
    env.pop("WAMX_SHELL_SMOKE")
    env["WAMX_RESOURCE_ROOT"] = str(resources)
    origin = f"http://127.0.0.1:{env['WAMX_PORT']}"
    endpoint, receipts = webview_fixture(resources / "web", origin)
    with endpoint, subprocess.Popen([dest / "WAMX.exe"], cwd=dest, env=env) as client:
        try:
            deadline = time.monotonic() + 180
            while not receipts:
                assert client.poll() is None and time.monotonic() < deadline, "No WebView2 UI receipt"
                endpoint.handle_request()
            result, = receipts
            print("WebView2 receipt (installed shell, temporary test page)", result, flush=True)
            assert client.wait(timeout=30) == 0
            assert result["page"].startswith(origin + "/?shell=tauri&") and result["page"].endswith("&v=" + VERSION)
            assert result.get("ok") and result["posts"] == 1
            assert result["tools"] == ["快速查看", "添加标签", "移动到文件夹", "加入框架", "设为五星", "批量重命名", "更多操作"]
            with closing(sqlite3.connect(data / "library/library.db")) as db:
                assert db.execute("SELECT rating FROM media").fetchall() == [(5,), (5,)]
            print("PASS UI (test license fixture): DOM drop twice, 1 POST, 2 valid + 1 invalid, "
                  "Ctrl select, 7 tools, Esc focus and 2 ratings saved. Explorer drag not tested.", flush=True)
        finally:
            if client.poll() is None:
                client.kill()
                client.wait(timeout=15)
            time.sleep(5)  # WebView2 releases its cache after the shell exits.


def retry_locked(action):
    """只复试已退出进程的文件占用，不重跑安装、业务断言或程序启动。"""
    for wait in (1, 2, 4, None):
        try:
            return action()
        except OSError as error:
            if getattr(error, "winerror", None) not in (32, 33) or wait is None:
                raise
            print(f"文件仍被占用，{wait}s 后重试清理: {error}", flush=True)
            time.sleep(wait)


@contextmanager
def install_scratch(runner):
    tmp = tempfile.TemporaryDirectory(dir=runner)
    try:
        yield Path(tmp.name)
    finally:
        retry_locked(tmp.cleanup)


def validate_source(previous, version):
    if (previous not in (*V8_SOURCES, *LEGACY_SOURCES)
            or update.parse_version(previous) >= update.parse_version(version)):
        raise ValueError(f"无对应隔离用例或升级来源不早于目标版本 {previous} -> {version}")


def install(exe, dest):
    isolated_runner(dest)
    # NSIS 的 /D= 必须是最后一个参数且路径不加引号。
    print(f"NSIS {exe.name} -> {dest}", flush=True)
    subprocess.run(f'"{exe}" /S /D={dest}', executable=exe, check=True, timeout=360)
    assert (dest / "WAMX.exe").is_file(), "安装器未写入指定临时目录"


def upgrade_v8(dest, head, setup, candidate, version):
    from fixtures.agent_packaged import run as check_connector

    baseline = release_cache.package(version)
    assert head != baseline.commit
    with install_scratch(isolated_runner(dest)) as tmp:
        # Windows 默认把 library、output 置于安装目录，覆盖时不能绕开它们。
        env = smoke_env(dest)
        previous = history(version, "installer")
        old = history(version)
        install(previous, dest)
        check_payload(dest, old, version, baseline.commit, nsis=True)
        launch(dest, dest, version, env)
        before = seed_v8(dest)
        launch(dest, dest, version, env)
        check_v8(dest, before)
        # 独立程序升级分支使用旧安装的模型和工具，完整覆盖分支仍从原始旧版开始。
        check_native_update(dest, candidate, old, version, baseline.sha256)
        check_payload(dest, old, version, baseline.commit, nsis=True)
        install(setup, dest)
        check_payload(dest, candidate, VERSION, head, nsis=True)
        check_v8(dest, before)
        for _ in range(2):
            launch(dest, dest, VERSION, env)
            check_v8(dest, before)
        check_connector(dest, tmp / "agent-nsis", VERSION, head)
        check_v8(dest, before)
        print(f"PASS NSIS {version} -> {VERSION}, v8 history and second start", flush=True)
        retry_locked(lambda: dest.rename(tmp / "checked-upgrade"))


def check_offline_render(dest, head, tmp):
    """Use the installed FFmpeg and server. The source cannot already contain text."""
    import verify_packaged
    ffmpeg = dest / "tools/ffmpeg/win-amd64/ffmpeg.exe"
    sample = tmp / "speech.mp4"
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "color=0x001537:s=360x640:r=25:d=6", "-i", ROOT / "samples/sA.mp4",
                    "-map", "0:v", "-map", "1:a", "-t", "6", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", sample], timeout=90, check=True)
    pixels = subprocess.check_output([ffmpeg, "-nostdin", "-v", "error", "-i", sample,
                                      "-vf", "fps=2,format=gray", "-f", "rawvideo", "-"], timeout=60)
    assert pixels and max(pixels) < 80, "字幕测试底图应为纯深色"
    result = verify_packaged.render(dest, tmp / "offline", sample, VERSION, head)
    assert 5.5 < result["seconds"] < 6.5 and result["transcript"].strip()
    print("PASS installed offline render", json.dumps(dict(**result, source=digest(sample),
                                                           input_peak=max(pixels))), flush=True)


def fresh_install(dest, head, setup, candidate, *, offline=False):
    from fixtures.agent_packaged import run as check_connector

    with install_scratch(isolated_runner(dest)) as tmp:
        assert not dest.exists()
        install(setup, dest)
        check_payload(dest, candidate, VERSION, head, nsis=True)
        env = smoke_env(tmp)
        for _ in range(2):
            launch(dest, tmp, VERSION, env)
            assert (tmp / "library/library.db").is_file()
            with closing(sqlite3.connect(tmp / "library/library.db")) as db:
                assert db.execute("SELECT COUNT(*) FROM media").fetchone() == (0,)
        print("PASS NSIS isolated empty library on first and second start", flush=True)
        print(f"PASS NSIS {VERSION} clean install path and new library", flush=True)
        check_connector(dest, tmp / "agent-fresh", VERSION, head)
        webview_ui(dest, tmp / "webview-test")
        if offline:
            check_offline_render(dest, head, tmp)
        check_payload(dest, candidate, VERSION, head, nsis=True)
        retry_locked(lambda: dest.rename(tmp / "checked-fresh"))


def check_overlay(installed):
    for folder in ("library", "output"):
        assert (installed / folder / "keep.txt").read_bytes() == b"untouched"
    print("NSIS in-place installation over 0.9.7 preserved library and output")
    with install_scratch(isolated_runner(installed)) as tmp:
        launch(installed, tmp, VERSION, smoke_env(tmp))


def check_legacy(installed, candidate, previous):
    validate_source(previous, VERSION)
    check_native_update(installed, candidate, history(previous), previous, release_cache.package(previous).sha256)


def installation_job(job, dest, out):
    """每个独立作业从空白托管机开始。combined-v8 仅供旧工作流的原顺序回放。"""
    runner = isolated_runner(dest)
    if dest.exists() or dest.is_symlink() or (Path(os.environ["LOCALAPPDATA"]) / "WAMX").exists():
        raise RuntimeError("试装环境不为空")
    if job != "fresh":
        validate_source(V8_VERSION if job == "combined-v8" else job, VERSION)
    import release_pipeline as flow
    head = flow.check_source()
    assert head == os.environ["GITHUB_SHA"]
    assert out == ROOT / "dist-release" / head / "windows"
    flow.check_artifacts(out, flow.WIN, head)
    setup, candidate = (out / name for name in flow.FILES[flow.WIN])
    if job in V8_SOURCES or job == "combined-v8":
        upgrade_v8(dest, head, setup, candidate, V8_VERSION if job == "combined-v8" else job)
    if job in ("fresh", "combined-v8"):
        fresh_install(dest, head, setup, candidate, offline=job == "fresh")
    if job in LEGACY_SOURCES:
        # 旧版未提供完整的媒体工具和模型。每台机器都装一份已核对的候选作测试宿主。
        with install_scratch(runner) as tmp:
            if job == "0.9.7":
                seed_old(dest)
            install(setup, dest)
            check_payload(dest, candidate, VERSION, head, nsis=True)
            if job == "0.9.7":
                assert digest(dest / "server/BUILD-INFO.json") == digest(out / "BUILD-INFO.json")
                check_overlay(dest)
            check_legacy(dest, candidate, job)
            retry_locked(lambda: dest.rename(tmp / "checked-history"))


def install_v8(dest, out):
    installation_job("combined-v8", dest, out)


def packaged(installed: Path, candidate: Path):
    """兼容旧入口，沿用 --seed 后的 NSIS 目录，一次验证三条历史路径。"""
    isolated_runner(installed)
    assert candidate.name == f"wamx-program-{VERSION}.zip"
    check_overlay(installed)
    for previous in LEGACY_SOURCES:
        check_legacy(installed, candidate, previous)


def check_native_update(installed: Path, candidate: Path, old: Path, previous: str, checksum: str):
    from fixtures.agent_packaged import run as check_connector

    with install_scratch(isolated_runner(installed)) as tmp:
        root = tmp / "中文 内测 [WAMX]"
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
        if previous == "0.9.11" or previous in V8_SOURCES:
            # NSIS 已校验过模型。测试树与试装目录同卷，仅链接只读资源，避免再拷贝 1.5 GB。
            for folder in ("models", "tools"):
                shutil.copytree(installed / folder, root / folder, copy_function=os.link, dirs_exist_ok=True)
            launch(root, root, previous, env)
        if previous == "0.9.11":
            seed_history(db)
            check_history(db, 7)
            run_helper(root, installed, candidate, previous, env, rollback="swap")
            check_payload(root, old, previous, release_cache.package(previous).commit)
            check_history(db, 7)
        if previous in V8_SOURCES:
            before = seed_v8(root)
            launch(root, root, previous, env)
            check_v8(root, before)
            # 禁用在线通道时打包服务会先拒绝清单。另用正确候选摘要检验受损的等长副本。
            expected = selection(candidate)
            shutil.copyfile(candidate, bad)
            with bad.open("r+b") as stream:
                stream.write(b"xx")
            stage = root / "rejected"
            try:
                windows_update.prepare(bad, stage, VERSION, expected)
            except ValueError as error:
                assert "完整性" in str(error) and not stage.exists()
            else:
                raise AssertionError("损坏的程序包未被拒绝")
            check_payload(root, old, previous, release_cache.package(previous).commit)
            check_v8(root, before)
            run_helper(root, installed, candidate, previous, env, rollback="launch")
            check_payload(root, old, previous, release_cache.package(previous).commit)
            check_v8(root, before)
            print(f"PASS {previous} damaged ZIP rejected, launch failure restored old app and v8 data", flush=True)
        build = run_helper(root, installed, candidate, previous, env)
        if previous in V8_SOURCES:
            check_payload(root, candidate, VERSION, os.environ["GITHUB_SHA"])
            check_v8(root, before)
            launch(root, root, VERSION, env)
            check_v8(root, before)
            check_connector(root, tmp / "agent-zip", VERSION, os.environ["GITHUB_SHA"])
            check_v8(root, before)
            print(f"PASS {previous} helper, v8 clips, tags, grouping, name rules, output and WebView2 restart")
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


def run_helper(root, installed, candidate, previous, env, rollback=None):
    with historical_observer(root, previous if rollback else VERSION, env) as (settings, receipts):
        return _run_helper(root, installed, candidate, previous, settings, rollback, receipts)


def _run_helper(root, installed, candidate, previous, env, rollback, receipts):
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
        observer = ThreadPoolExecutor(max_workers=1)
        stop = threading.Event()
        try:
            end = time.monotonic() + 20
            while not (session / "READY").exists():
                assert worker.poll() is None and time.monotonic() < end, "no READY"
                time.sleep(0.1)
            assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == previous
            if rollback == "swap":
                # READY 后模拟暂存网页丢失。助手已移动 server 时必须回滚三项并重开旧版。
                (session / "new/web").rename(session / "missing-web")
            elif rollback == "launch":
                # 完整替换后启动失败。只损坏已解包的临时副本，候选包和旧程序不动。
                (session / "new/WAMX.exe").write_bytes(b"invalid executable for rollback test")
            if rollback or previous == "0.9.11" or previous in V8_SOURCES:
                # The smoke file is written *after* sampling. Observe the actual
                # helper child from before COMMIT, including early title writes.
                ready = threading.Event()
                future = observer.submit(observe_smoke, relaunched=root / "WAMX.exe",
                                         seconds=140, ready=ready, stop=stop)
                assert ready.wait(timeout=5), "未启动回退窗口监测"
            (session / "COMMIT").write_bytes(b"1")
            parent.communicate(timeout=15)
            code = worker.wait(timeout=120)
            if rollback:
                assert code == 1
                log = (root / "updates/update.log").read_text(encoding="utf-8")
                print(log, flush=True)
                end = time.monotonic() + 90
                while not state.is_file():
                    assert time.monotonic() < end, "rollback did not relaunch the previous version"
                    time.sleep(0.2)
                observed = future.result(timeout=140)
                check_port_closed(env)
                check_navigation(root, previous, env, observed, receipts)
                assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["version"] == previous
                assert "已恢复原文件" in log
                if rollback == "launch":
                    assert failed_executable_launch(log), "未到达预期的 Windows 非法可执行程序启动失败"
                return
            assert code == 0
            assert json.loads((root / "server/BUILD-INFO.json").read_bytes())["build_id"] == build
            log = (root / "updates/update.log").read_text(encoding="utf-8")
            print(log, flush=True)
            assert f"已确认 v{VERSION}" in log
            for folder in ("library", "output", "models", "tools", "updates"):
                assert (root / folder / "keep.txt").read_bytes() == b"untouched"
            assert not (session / "backup").exists()
            if previous == "0.9.11" or previous in V8_SOURCES:
                observed = future.result(timeout=140)
                check_port_closed(env)
                check_navigation(root, VERSION, env, observed)
            else:
                time.sleep(6)  # allow smoke-mode WebView and sidecar to release their handles
        finally:
            stop.set()
            observer.shutdown(wait=True)
            if worker.poll() is None:
                worker.kill()
                worker.wait()
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait()
    return build


if __name__ == "__main__":
    if sys.argv[1:2] == ["--job"]:
        if len(sys.argv) != 5 or sys.argv[2] not in ("fresh", *V8_SOURCES, *LEGACY_SOURCES):
            raise SystemExit("用法: --job <fresh|0.9.7|0.9.10|0.9.11|0.9.12|0.9.13> DEST OUT")
        installation_job(sys.argv[2], Path(sys.argv[3]).resolve(), Path(sys.argv[4]).resolve())
    elif sys.argv[1:2] == ["--install-v8"]:
        install_v8(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    elif sys.argv[1:2] == ["--seed"]:
        seed_old(Path(sys.argv[2]).resolve())
    elif sys.argv[1:2] == ["--packaged"]:
        packaged(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    else:
        unittest.main()
