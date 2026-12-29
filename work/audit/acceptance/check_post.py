"""B10, isolated GitHub-hosted Windows only. Run after the stable switch.
No release credentials, signing, COS writes, mirrors or update overrides.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import sys
import threading
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

HEAD = "1ee4de087afff27b0103e8d40abfb3a14258eda7"
PREVIOUS = "ab77af6f1f12d002edbe8a35140d262736f6286f"
CURRENT, OLD = "0.9.14", "0.9.13"
ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT / "work/audit"))
import verify_windows_update as w
from qcmix import update
from release_pipeline import signed_manifest

TEMP = Path(os.environ["RUNNER_TEMP"]).resolve()
OUT = TEMP / "checks/post-win"
CLIENT = TEMP / "wamx-install-check"
OLD_PARTS, NEW_PARTS = TEMP / "b10-before", TEMP / "b10-after"
PARTS = ("WAMX.exe", "server", "web")
FEED = update.DEFAULT_BASE_URL + "/releases/stable/manifest.json"
EXPECTED = {
    "installer": ("WAMX_0.9.14_x64-setup.exe", 1661891381,
                  "6bf624481a38d95e069368efc7af3ac24b8d5f54ca0d6b79cdd2b18144e86385"),
    "program": ("wamx-program-0.9.14.zip", 168249341,
                "5404b040e3d4e004942cf27972de2facca7e6fc870109a3f31a98474140fbb0c"),
}
CASES = ("discovery", "platform-selection", "isolated-upgrade", "no-repeat", "rollback")
events = []
case_name = "all"


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def mark(what, **kw):
    row = dict(at=time.time(), case=case_name, event=what, **kw)
    print(json.dumps(row, ensure_ascii=False), flush=True)
    events.append(row)
    (OUT / "steps.json").write_bytes(encode(events))


def guard(pin):
    w.isolated_runner(CLIENT)
    assert re.fullmatch(r"[0-9a-f]{64}", pin)
    assert sp.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == HEAD
    assert not sp.check_output(["git", "status", "--porcelain"]).strip()
    assert w.ROOT == ROOT and w.VERSION == CURRENT and update.channel() == "stable"
    assert update.manifest_url() == FEED and update.signature_url() == FEED + ".minisig"
    assert update.client_platform() == update.PLATFORM_WINDOWS and update.public_key() == update.UPDATE_PUBLIC_KEY
    for key, value in os.environ.items():
        if value and (key.startswith(("WAMX_UPDATE_", "COS_SECRET", "TENCENTCLOUD_SECRET", "AWS_SECRET"))
                      or key in {"WAMX_DISABLE_UPDATE", "WAMX_RESOURCE_ROOT", "WAMX_SIDECAR_BIN",
                                 "GH_TOKEN", "GITHUB_TOKEN", "ACCEPT_BODY", "ACCEPT_SIG",
                                 "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}):
            raise RuntimeError("Unexpected override or credential: " + key)
    for path in (CLIENT, OLD_PARTS, NEW_PARTS, OUT):
        assert not os.path.lexists(path) and path.resolve() == path
    OUT.mkdir(parents=True)


def public_pair(pin, label):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), w.release_cache._NoRedirect())

    def get(url):
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"})
        with opener.open(req, timeout=45) as res:
            assert res.status == 200 and res.url == url and url.startswith("https://")
            data = res.read(1024 * 1024)
            assert 0 < len(data) < 1024 * 1024
            return data

    body, sig = get(FEED), get(FEED + ".minisig")
    actual = hashlib.sha256(body).hexdigest()
    mark("stable GET", phase=label, url=FEED, manifest=actual, signature=hashlib.sha256(sig).hexdigest())
    assert actual == pin, "Public manifest does not match this promotion"
    doc = signed_manifest(body, sig, update.UPDATE_PUBLIC_KEY)
    assert doc["version"] == CURRENT and doc["mandatory"] is False and len(doc["files"]) == 4
    assert doc["build"]["build_commit"] == HEAD
    pair = OUT / "stable"
    if label == "before":
        pair.mkdir()
        (pair / "manifest.json").write_bytes(body)
        (pair / "manifest.json.minisig").write_bytes(sig)
    assert (pair / "manifest.json").read_bytes() == body and (pair / "manifest.json.minisig").read_bytes() == sig
    packages = {}
    for platform in ("windows", "mac"):
        for kind in ("program", "installer"):
            item = w.release_cache.package(CURRENT, kind, platform, manifest=pair)
            assert item.commit == HEAD and item.manifest_sha256 == pin
            if platform == "windows":
                assert (item.name, item.size, item.sha256) == EXPECTED[kind]
                packages[kind] = item
    mark("verified stable signature, comment, build and four identities", phase=label)
    return doc, packages["program"], packages["installer"]


@contextmanager
def sidecar(env, version):
    cfg = dict(env, QCMIX_PROJECT_ROOT=str(CLIENT), QCMIX_PORT=env["WAMX_PORT"], WAMX_SIDECAR="1")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), w.release_cache._NoRedirect())

    def api(name, post=False):
        url = "http://127.0.0.1:" + env["WAMX_PORT"] + "/api/" + name
        with opener.open(url, data=b"" if post else None, timeout=45) as res:
            doc = json.load(res)
            assert res.status == 200 and doc["ok"] is True
            return doc["data"]

    proc = sp.Popen([CLIENT / "server/wamx-server.exe"], env=cfg, cwd=CLIENT)
    try:
        limit = time.monotonic() + 75
        while time.monotonic() < limit and proc.poll() is None:
            try:
                if api("health")["ready"]:
                    break
            except OSError:
                pass
            time.sleep(.2)
        else:
            raise TimeoutError("No installed Windows sidecar")
        details = api("version")
        mark("installed service", pid=proc.pid, version=details)
        assert details["version"] == version and details["platform"] == update.PLATFORM_WINDOWS
        assert details["build_commit"] == (HEAD if version == CURRENT else PREVIOUS)
        assert details["channel"] == "stable" and details["manifest_url"] == FEED and not details["update_disabled"]
        assert Path(api("library/info")["root"]).resolve() == CLIENT / "library"
        yield proc, api
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=30)
        w.check_port_closed(env)


def discover_download(api, doc, program, installer):
    global case_name
    found = api("update/check?force=true")
    mark("old service forced check", response=found)
    assert found["status"] == "update_available" and not found["cached"] and found["latest"] == CURRENT
    assert found["current"] == OLD and found["notes"] == doc["notes"][:2000] and found["mandatory"] is False
    assert found["channel"] == "stable" and found["platform"] == update.PLATFORM_WINDOWS
    case_name = "platform-selection"
    mark("selected Windows signed program-v2 and installer", response=found)
    assert found["program_name"] == program.name and found["program_url"] == program.url
    assert found["can_self_update"] and found["program_sha256"] == program.sha256
    assert found["program_size"] == program.size and found["file_name"] == installer.name
    assert found["download_url"] == installer.url and found["sha256"] == installer.sha256
    assert found["size"] == installer.size and found["file_platform"] == update.PLATFORM_WINDOWS
    target = CLIENT / "updates" / program.name
    assert not os.path.lexists(target) and target.resolve() == target
    req = api("update/download", True)
    mark("native downloader started", response=req)
    deadline = time.monotonic() + 540
    while req["status"] not in ("error", "ready", "cancelled"):
        assert time.monotonic() < deadline
        time.sleep(.25)
        req = api("update/download/status")
    mark("native downloader terminal state", response=req)
    assert req["status"] == "ready" and Path(req["path"]).resolve() == target
    assert req["version"] == CURRENT and req["name"] == program.name
    assert req["downloaded"] == req["total"] == program.size and req["percent"] == 100
    w.release_cache.verify(program, target)
    mark("downloaded Windows program-v2", name=target.name, bytes=target.stat().st_size, sha256=w.digest(target))
    return target


def apply(server, target, env, rollback=False):
    # Match B08. The test drives READY/COMMIT and exits the actual .13 sidecar.
    # The installed verifier, swap, startup acknowledgement and IPC are real.
    session = CLIENT / f".wamx-update-{server.pid}-{time.time_ns()}"
    session.mkdir()
    verifier = CLIENT / "server/wamx-server.exe"
    result = sp.run([verifier, "--prepare-windows-update", CURRENT, target, session],
                    env=dict(env, QCMIX_PROJECT_ROOT=str(CLIENT), PYINSTALLER_RESET_ENVIRONMENT="1"),
                    cwd=CLIENT, timeout=180)
    if result.returncode and (session / "error.txt").exists():
        mark("verifier error", reason=(session / "error.txt").read_text(encoding="utf8"))
    result.check_returncode()
    w.check_program(session / "new", target, CURRENT, HEAD)
    helper = session / "wamx-updater.exe"
    shutil.copyfile(CLIENT / "WAMX.exe", helper)
    assert w.digest(helper) == w.digest(CLIENT / "WAMX.exe")
    mark("installed .13 verifier and original helper", verifier=w.digest(verifier),
         helper=w.digest(helper), rollback=rollback, pid=server.pid)
    version = OLD if rollback else CURRENT
    state = CLIENT / "logs/shell-smoke.json"
    state.unlink(missing_ok=True)
    log = CLIENT / "updates/update.log"
    previous = log.read_bytes() if log.exists() else b""
    settings = dict(env, WAMX_UPDATE_DISABLE="1") if rollback else env
    with w.historical_observer(CLIENT, version, settings) as (settings, receipts):
        worker = sp.Popen([helper, "--finish-windows-update", str(server.pid), CURRENT, CLIENT],
                          env=settings, cwd=CLIENT)
        stop = threading.Event()
        try:
            deadline = time.monotonic() + 20
            while not (session / "READY").exists():
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(.1)
            assert server.poll() is None and json.loads((CLIENT / "server/BUILD-INFO.json").read_bytes())["version"] == OLD
            if rollback:
                # Exclusively the new staged executable inside this disposable session.
                fixture = session / "new/WAMX.exe"
                assert fixture.resolve() == fixture and fixture.is_file() and fixture.stat().st_nlink == 1
                fixture.write_bytes(b"invalid executable for isolated recovery test")
                mark("isolated staged launch failure injected after READY")
            with ThreadPoolExecutor(max_workers=1) as pool:
                ready = threading.Event()
                obs = pool.submit(w.observe_smoke, relaunched=CLIENT / "WAMX.exe", seconds=140, ready=ready, stop=stop)
                assert ready.wait(timeout=5)
                (session / "COMMIT").write_bytes(b"1")
                server.terminate()
                server.wait(timeout=20)
                code = worker.wait(timeout=130)
                assert code == int(rollback), code
                observed = obs.result(timeout=140)
            w.check_port_closed(env)
            w.check_navigation(CLIENT, version, env, observed, receipts)
            raw = log.read_bytes()
            assert raw.startswith(previous)
            appended = raw[len(previous):].decode("utf8")
            if rollback:
                assert w.failed_executable_launch(appended) and "已恢复原文件" in appended
            else:
                assert "已确认 v" + CURRENT in appended and not (session / "backup").exists()
            mark("automatic helper restart and IPC", version=version, exit=code, titles=sorted(observed),
                 state=json.loads(state.read_bytes()), receipts=receipts, native_log=appended)
        finally:
            stop.set()
            if worker.poll() is None:
                worker.kill()
                worker.wait()
    time.sleep(2)


def retained(before, phase):
    w.check_v8(CLIENT, before)
    snapshot = w.snapshot_v8(CLIENT)
    mark("v8 integrity and all records matched", phase=phase,
         digest=hashlib.sha256(encode(snapshot)).hexdigest(), keys=sorted(snapshot))


def no_repeat(api):
    for endpoint, cached in (("update/check?force=true", False), ("update/check", True)):
        status = api(endpoint)
        mark("installed .14 same-version check", endpoint=endpoint, response=status)
        assert status["status"] == "up_to_date" and status["latest"] == status["current"] == CURRENT
        assert status["channel"] == "stable" and status["platform"] == update.PLATFORM_WINDOWS
        assert status["cached"] is cached and not status["can_self_update"] and not status["mandatory"]
        assert not status["program_url"] and not status["download_url"] and not status.get("prompt")
    assert api("update/download/status")["status"] == "idle"


def finish(pin, program):
    # This is the Windows-only input fragment. Never write a combined post-check
    # or mutate any central release receipt. Do not emit this file on failures.
    claim = dict(commit=HEAD, manifest=pin, results={})
    for case in CASES:
        path = OUT / ("windows-" + case + ".log")
        data = dict(commit=HEAD, manifest=pin, case=case, events=[
            row for row in events if row["case"] in ("all", case)])
        path.write_bytes(encode(data))
        result = dict(status="passed", mode="native", log=path.name, sha256=w.digest(path))
        if case == "platform-selection":
            result.update(name=program.name, package_sha256=program.sha256)
        claim["results"]["windows:" + case] = result
    tmp = OUT / "windows.json.part"
    tmp.write_bytes(encode(claim))
    tmp.rename(OUT / "windows.json")


def run(pin):
    global case_name
    mark("Windows B10", commit=HEAD, manifest=pin, run=os.environ["GITHUB_RUN_ID"],
         attempt=os.environ["GITHUB_RUN_ATTEMPT"], audit=os.environ["GITHUB_SHA"],
         script=w.digest(Path(__file__)), product=w.digest(Path(w.__file__)),
         scope="native sidecar and helper, test-driven confirmation, historical IPC observer for .13 only")
    doc, program, installer = public_pair(pin, "before")
    old, setup = w.history(OLD), w.history(OLD, "installer")
    for kind, path in (("program", old), ("installer", setup)):
        item = w.release_cache.package(OLD, kind)
        assert item.commit == PREVIOUS
        w.release_cache.verify(item, path)
        mark("verified .13 history", kind=kind, sha256=w.digest(path), manifest=item.manifest_sha256, commit=item.commit)
    w.install(setup, CLIENT)
    w.check_payload(CLIENT, old, OLD, PREVIOUS, nsis=True)
    OLD_PARTS.mkdir()
    for part in PARTS:
        copy = shutil.copytree if (CLIENT / part).is_dir() else shutil.copyfile
        copy(CLIENT / part, OLD_PARTS / part)
    w.check_program(OLD_PARTS, old, OLD, PREVIOUS, nsis=True)
    offline = w.smoke_env(CLIENT)
    env = dict(offline)
    del env["WAMX_UPDATE_DISABLE"]
    w.launch(CLIENT, CLIENT, OLD, offline)
    before = w.seed_v8(CLIENT)
    retained(before, "pre-upgrade")
    with sidecar(env, OLD) as (proc, api):
        case_name = "discovery"
        target = discover_download(api, doc, program, installer)
        case_name = "all"
        public_pair(pin, "pre-commit")
        case_name = "isolated-upgrade"
        apply(proc, target, env)
    w.check_payload(CLIENT, target, CURRENT, HEAD)
    retained(before, "automatic .14 restart")
    case_name = "no-repeat"
    with sidecar(env, CURRENT) as (_, api):
        no_repeat(api)
    w.launch(CLIENT, CLIENT, CURRENT, env)
    retained(before, "second .14 launch with updates enabled")
    cache = json.loads((CLIENT / update.CACHE_FILE).read_bytes())["result"]
    assert cache["status"] == "up_to_date" and cache["current"] == cache["latest"] == CURRENT
    mark("second .14 WebView2 and IPC, normal channel", cache=cache)
    case_name = "rollback"
    # Offline restore of the actual NSIS-installed .13 payload, retaining the
    # upgraded database and profile. Never edit a stable pointer or an old ZIP.
    NEW_PARTS.mkdir()
    for part in PARTS:
        w.retry_locked(lambda: (CLIENT / part).rename(NEW_PARTS / part))
        w.retry_locked(lambda: (OLD_PARTS / part).rename(CLIENT / part))
    w.check_payload(CLIENT, old, OLD, PREVIOUS, nsis=True)
    w.launch(CLIENT, CLIENT, OLD, offline)
    retained(before, "restored original .13 installation and rebooted same library")
    w.release_cache.verify(program, target)
    with sidecar(env, OLD) as (proc, _):
        apply(proc, target, env, rollback=True)
    w.check_payload(CLIENT, old, OLD, PREVIOUS, nsis=True)
    w.release_cache.verify(program, target)
    retained(before, "original helper recovered .13 and restarted after isolated fault")
    case_name = "all"
    public_pair(pin, "after")
    mark("all five Windows checks complete", terminal=OLD)
    archive_logs()
    finish(pin, program)


def archive_logs():
    for path in (TEMP / "wamx-ipc-pending.log", CLIENT / "updates/update.log",
                 CLIENT / "logs/desktop-shell.log", CLIENT / "logs/shell-smoke.json"):
        if path.is_file() and path.resolve() == path:
            shutil.copyfile(path, OUT / path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-sha256", required=True)
    pin = parser.parse_args().manifest_sha256.lower()
    guard(pin)
    try:
        run(pin)
    except Exception:
        (OUT / "failure.log").write_text(traceback.format_exc(), encoding="utf8")
        archive_logs()
        raise
