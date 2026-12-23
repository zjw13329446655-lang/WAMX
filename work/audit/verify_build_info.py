"""A6b 构建溯源 · 后端验收（纯 Python，不需要 Playwright / 真机；预计 < 10s）。

覆盖：
A) build_info() 字段齐全、类型正确、不抛错；build_id == {version}+{commit[:12]}；
   连续两次调用 build_id/build_commit 一致；log_line() 可用（启动日志用）；
B) 无 WAMX_BUILD_* 环境变量时 build_commit == `git rev-parse HEAD`，
   dirty 与 `git status --porcelain` 一致（布尔，不写死 true/false）；
B2) 包旁 BUILD-INFO.json（打包后口径）优先于源码 git fallback，且环境变量仍最高优先
    （用 QCMIX_PROJECT_ROOT 模拟安装包资源根，不依赖真打包）；
B3) 打包态候选路径（子进程模拟 sys.frozen）：PyInstaller `_internal/` datas 能读到；
    sidecar 同目录的 BUILD-INFO 优先于 `_internal/`（--skip-sidecar 重打时脚本会刷新它）；
C) WAMX_BUILD_COMMIT 注入覆盖 git fallback（build_id 随之变化），移除后回到 git；
D) CLI `python -m qcmix.build_info --write DIR`：stdout 是 JSON，
   落盘 BUILD-INFO.json / BUILD-INFO.txt 且字段齐全（写 work/.cache/build_info/）；
E) 发布工具 tools/wamx_update_release.py `--expect-commit`：commit 不符时非零退出、
   打印两边值、不生成 releases/（临时目录 + 假产物，不碰仓库 releases/）；
F) 正常发布时 manifest 追加 additive `build` 对象（签名有效、旧字段不变）；
G) 版本口径统一：qcmix.__version__ / version.py / package.json / tauri.conf.json / pyproject，
   且 /api/version 用的 update.version_info() 带 build_* 字段（旧字段语义不变）。

用法：.venv/bin/python work/audit/verify_build_info.py
不碰真实 library / 8765 / releases/ / dist*；环境变量注入都在本进程/子进程里，测完还原。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import qcmix                                   # noqa: E402
import qcmix.build_info as build_mod           # noqa: E402
from qcmix import minisign, update, _ed25519   # noqa: E402
from qcmix.version import __version__ as CODE_VERSION  # noqa: E402

CACHE = ROOT / "work" / ".cache" / "build_info"
RESULTS: list[tuple[bool, str, str]] = []

#: 构建脚本注入用到的环境变量（验收开始前先清掉，保证走「源码 fallback」分支）
BUILD_ENV_KEYS = (
    "WAMX_BUILD_ID", "WAMX_BUILD_COMMIT", "WAMX_BUILD_TIME", "WAMX_BUILD_PLATFORM",
    "WAMX_BUILD_MODEL", "WAMX_BUILD_DIRTY", "WAMX_BUILD_FFMPEG", "WAMX_BUILD_INFO_FILE",
)
REQUIRED_FIELDS = ("build_id", "build_commit", "build_time", "build_platform", "model")
STR_FIELDS = ("build_id", "build_commit", "build_time", "build_platform", "model",
              "version", "python", "source")


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


# ── 工具 ─────────────────────────────────────────────────────────────────
def _git(*args: str) -> str:
    try:
        proc = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _clean_env() -> dict:
    """子进程环境：去掉构建注入变量，PYTHONPATH 指向 backend（保证能 import qcmix）。"""
    env = {k: v for k, v in os.environ.items() if k not in BUILD_ENV_KEYS}
    env["PYTHONPATH"] = str(ROOT / "backend")
    return env


def _clear_build_env() -> None:
    for key in BUILD_ENV_KEYS:
        os.environ.pop(key, None)


def _parse_iso(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _run(cmd: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout,
                          env=_clean_env())


# ── A. 字段 / 类型 / 稳定性 ──────────────────────────────────────────────
def test_fields() -> None:
    print("[A] build_info() 字段 / 类型 / 稳定性")
    info = build_mod.build_info()
    check("build_info() 返回 dict", isinstance(info, dict), type(info).__name__)
    missing = [key for key in REQUIRED_FIELDS if key not in info]
    check("必需字段齐全", not missing, f"缺 {missing}" if missing else ", ".join(REQUIRED_FIELDS))
    bad_types = [key for key in STR_FIELDS if not isinstance(info.get(key), str)]
    check("字符串字段类型正确", not bad_types, f"非 str：{bad_types}")
    check("dirty 是 bool", isinstance(info.get("dirty"), bool), repr(info.get("dirty")))
    check("build_id == {version}+{commit[:12]}",
          str(info["build_id"]) == f"{CODE_VERSION}+{str(info['build_commit'])[:12]}",
          str(info["build_id"]))
    check("build_platform 非空", bool(str(info["build_platform"]).strip()), str(info["build_platform"]))
    check("model 非空", bool(str(info["model"]).strip()), str(info["model"]))
    check("build_time 是 ISO8601", _parse_iso(info["build_time"]), str(info["build_time"]))
    check("version == version.py", info.get("version") == CODE_VERSION, str(info.get("version")))

    again = build_mod.build_info()
    check("连续两次 build_id 一致", again.get("build_id") == info.get("build_id"), str(info.get("build_id")))
    check("连续两次 build_commit 一致",
          again.get("build_commit") == info.get("build_commit"), str(info.get("build_commit"))[:12])

    line = build_mod.log_line()
    check("log_line() 是一行且含 build_id",
          isinstance(line, str) and "\n" not in line and str(info["build_id"]) in line,
          line[:120])


# ── B. 源码 fallback = git ──────────────────────────────────────────────
def test_git_fallback() -> None:
    print("[B] 源码 fallback = git（无构建注入环境变量）")
    head = _git("rev-parse", "HEAD")
    check("仓库有 HEAD（git rev-parse）", bool(head), head[:12] if head else "（无 git 仓库）")
    info = build_mod.build_info()
    if head and info["build_commit"] != head:
        # 并发提交时（其他代理/主代理正在 commit）重取一次，避免偶发
        info = build_mod.build_info()
    check("无环境变量时 build_commit == git rev-parse HEAD",
          bool(head) and info["build_commit"] == head,
          f'{str(info["build_commit"])[:12]} / {head[:12]}')
    check("source 为 git（源码 fallback 生效）", info.get("source") == "git", str(info.get("source")))

    status = _git("status", "--porcelain")
    expected_dirty = bool(status)
    if info["dirty"] != expected_dirty:
        status = _git("status", "--porcelain")
        info = build_mod.build_info()
        expected_dirty = bool(status)
    check("dirty 是布尔且与 git status 一致",
          isinstance(info["dirty"], bool) and info["dirty"] == expected_dirty,
          f'dirty={info["dirty"]} / status非空={expected_dirty}')


# ── B2. 包旁 BUILD-INFO.json（打包后口径）──────────────────────────────
def test_packaged_file(tmp: Path) -> None:
    print("[B2] 包旁 BUILD-INFO.json 优先于源码 git（打包后口径）")
    pkg_root = tmp / "pkg-root"
    pkg_root.mkdir()
    commit = "abcdef123456" + "0" * 28
    payload = {
        "build_id": f"{CODE_VERSION}+{commit[:12]}",
        "build_commit": commit,
        "build_time": "2026-01-01T00:00:00Z",
        "build_platform": "windows-amd64",
        "model": "whisper-small",
        "dirty": False,
        "version": CODE_VERSION,
    }
    (pkg_root / "BUILD-INFO.json").write_text(json.dumps(payload), encoding="utf-8")

    old_root = os.environ.get("QCMIX_PROJECT_ROOT")
    os.environ["QCMIX_PROJECT_ROOT"] = str(pkg_root)
    try:
        info = build_mod.build_info()
        os.environ["WAMX_BUILD_MODEL"] = "whisper-medium"
        try:
            info_env = build_mod.build_info()
        finally:
            os.environ.pop("WAMX_BUILD_MODEL", None)
        preview_id = f"{CODE_VERSION}+{commit[:7]}-preview-20261223-081500-123"
        preview = dict(payload, dirty=True, build_id=preview_id)
        info_file = pkg_root / "BUILD-INFO.json"
        info_file.write_text(json.dumps(preview), encoding="utf-8")
        check("预览构建保留时间与进程号", build_mod.build_info()["build_id"] == preview_id)
        info_file.write_text(json.dumps(dict(preview, version="0.0.0")), encoding="utf-8")
        check("忽略其他版本的预览标识", build_mod.build_info()["build_id"] == payload["build_id"])
        info_file.write_text(json.dumps(dict(preview, dirty=False)), encoding="utf-8")
        check("干净构建继续采用标准标识", build_mod.build_info()["build_id"] == payload["build_id"])
    finally:
        if old_root is None:
            os.environ.pop("QCMIX_PROJECT_ROOT", None)
        else:
            os.environ["QCMIX_PROJECT_ROOT"] = old_root

    check("包旁 BUILD-INFO.json 生效（source=file）", info["source"] == "file", str(info["source"]))
    check("包旁文件的 commit/时间/平台/模型生效",
          info["build_commit"] == commit
          and info["build_time"] == payload["build_time"]
          and info["build_platform"] == payload["build_platform"]
          and info["model"] == payload["model"],
          f'{str(info["build_commit"])[:12]} / {info["build_time"]} / {info["build_platform"]} / {info["model"]}')
    check("dirty 用包旁文件里的布尔值",
          isinstance(info["dirty"], bool) and info["dirty"] is False, repr(info["dirty"]))
    check("环境变量优先级仍高于包旁文件", info_env["model"] == "whisper-medium", info_env["model"])
    check("移除 QCMIX_PROJECT_ROOT 后回到 git fallback",
          build_mod.build_info()["source"] == "git", build_mod.build_info()["source"])

    # 旧包对照：没有 BUILD-INFO、没有 .git 的解压目录不应崩，commit 为空（与新版一眼可辨）
    old_pkg = tmp / "old-package-no-info"
    old_pkg.mkdir()
    os.environ["QCMIX_PROJECT_ROOT"] = str(old_pkg)
    try:
        old_info = build_mod.build_info()
    finally:
        if old_root is None:
            os.environ.pop("QCMIX_PROJECT_ROOT", None)
        else:
            os.environ["QCMIX_PROJECT_ROOT"] = old_root
    check("旧包（无 BUILD-INFO / 无 git）降级不崩、commit 为空",
          old_info["build_commit"] == "" and old_info["build_id"].endswith("+nogit")
          and old_info["dirty"] is False and old_info["source"] == "none",
          f'build_id={old_info["build_id"]} source={old_info["source"]}')


# ── C. 环境变量注入覆盖 git fallback ─────────────────────────────────────
# ── B3. 打包态候选路径（模拟 frozen）────────────────────────────────────
def test_frozen_candidates(tmp: Path) -> None:
    print("[B3] 打包态候选路径（模拟 sys.frozen：_internal/ 与 sidecar 同目录）")
    pkg = tmp / "fake-frozen"
    server = pkg / "server"
    internal = server / "_internal"
    internal.mkdir(parents=True)
    commit_internal = "111111111111" + "0" * 28
    commit_sidecar = "222222222222" + "0" * 28
    payload = {
        "build_id": f"{CODE_VERSION}+{commit_internal[:12]}",
        "build_commit": commit_internal,
        "build_time": "2026-01-02T00:00:00Z",
        "build_platform": "macos-arm64",
        "model": "whisper-medium",
        "dirty": False,
        "version": CODE_VERSION,
    }
    (internal / "BUILD-INFO.json").write_text(json.dumps(payload), encoding="utf-8")
    payload_sidecar = {**payload, "build_id": f"{CODE_VERSION}+{commit_sidecar[:12]}",
                       "build_commit": commit_sidecar, "model": "whisper-small"}
    exe = server / "wamx-server"
    exe.write_bytes(b"")          # 仅作为 sys.executable 的路径占位（不执行）

    snippet = (
        "import json, sys\n"
        "sys.frozen = True\n"
        "sys.executable = sys.argv[1]\n"
        "sys._MEIPASS = sys.argv[2]\n"
        "sys.path.insert(0, sys.argv[3])\n"
        "from qcmix.build_info import build_info\n"
        "print(json.dumps(build_info(), ensure_ascii=False))\n"
    )

    def run_frozen() -> dict:
        env = _clean_env()
        env.pop("QCMIX_PROJECT_ROOT", None)
        proc = subprocess.run(
            [sys.executable, "-c", snippet, str(exe), str(internal), str(ROOT / "backend")],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, env=env,
        )
        try:
            return json.loads(proc.stdout)
        except ValueError:
            return {"_error": (proc.stderr or proc.stdout or "").strip()[-300:]}

    info_internal = run_frozen()
    check("只读 _internal/BUILD-INFO.json（PyInstaller datas）",
          info_internal.get("build_commit") == commit_internal,
          str(info_internal.get("build_commit", info_internal.get("_error", "")))[:120])

    (server / "BUILD-INFO.json").write_text(json.dumps(payload_sidecar), encoding="utf-8")
    info_sidecar = run_frozen()
    check("sidecar 同目录 BUILD-INFO 优先于 _internal/",
          info_sidecar.get("build_commit") == commit_sidecar,
          str(info_sidecar.get("build_commit", info_sidecar.get("_error", "")))[:120])


# ── C. 环境变量注入覆盖 git fallback ─────────────────────────────────────
def test_env_override() -> None:
    print("[C] 环境变量注入覆盖 git fallback")
    injected = "0123456789abcdef0123456789abcdef01234567"
    env_backup = {key: os.environ.get(key) for key in BUILD_ENV_KEYS}
    os.environ["WAMX_BUILD_COMMIT"] = injected
    os.environ["WAMX_BUILD_MODEL"] = "whisper-small"
    os.environ["WAMX_BUILD_PLATFORM"] = "windows-amd64"
    os.environ["WAMX_BUILD_TIME"] = "2026-12-14T00:00:00Z"
    try:
        info = build_mod.build_info()
    finally:
        for key, value in env_backup.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    check("build_commit == 注入值", info["build_commit"] == injected, str(info["build_commit"])[:12])
    check("build_id 随注入 commit 变化",
          info["build_id"] == f"{CODE_VERSION}+{injected[:12]}", str(info["build_id"]))
    check("model/platform/time 注入生效",
          info["model"] == "whisper-small" and info["build_platform"] == "windows-amd64"
          and info["build_time"] == "2026-12-14T00:00:00Z",
          f'{info["model"]} / {info["build_platform"]} / {info["build_time"]}')
    check("source 为 env", info["source"] == "env", str(info["source"]))

    head = _git("rev-parse", "HEAD")
    after = build_mod.build_info()
    if head and after["build_commit"] != head:
        after = build_mod.build_info()
    check("移除环境变量后回到 git fallback",
          bool(head) and after["build_commit"] == head, str(after["build_commit"])[:12])


# ── D. CLI --write ──────────────────────────────────────────────────────
def test_cli_write() -> None:
    print("[D] CLI --write：BUILD-INFO.json / BUILD-INFO.txt")
    out = CACHE / "cli-write"
    shutil.rmtree(out, ignore_errors=True)
    proc = _run([sys.executable, "-m", "qcmix.build_info", "--write", str(out)])
    detail = "" if proc.returncode == 0 else (proc.stderr or proc.stdout or "").strip()[-200:]
    check("CLI 退出码 0", proc.returncode == 0, detail)
    try:
        printed = json.loads(proc.stdout)
    except ValueError:
        printed = None
    check("stdout 是 JSON 且字段齐全",
          isinstance(printed, dict) and all(key in printed for key in REQUIRED_FIELDS),
          str(proc.stdout[:100]))

    json_path = out / "BUILD-INFO.json"
    txt_path = out / "BUILD-INFO.txt"
    check("BUILD-INFO.json 已生成", json_path.is_file(), str(json_path))
    check("BUILD-INFO.txt 已生成", txt_path.is_file(), str(txt_path))
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        data = {}
        check("BUILD-INFO.json 可解析", False, str(exc))
    else:
        check("BUILD-INFO.json 可解析且字段齐全",
              all(key in data for key in REQUIRED_FIELDS), ", ".join(data.keys())[:120])
        check("BUILD-INFO.json 与 CLI 输出一致",
              isinstance(printed, dict) and data.get("build_commit") == printed.get("build_commit"),
              str(data.get("build_commit"))[:12])

    text = txt_path.read_text(encoding="utf-8") if txt_path.is_file() else ""
    missing = [key for key in REQUIRED_FIELDS if f"{key}:" not in text]
    check("BUILD-INFO.txt 含全部关键字段", not missing, f"缺 {missing}" if missing else ", ".join(REQUIRED_FIELDS))
    check("BUILD-INFO.txt 含实际 build_id",
          bool(data.get("build_id")) and str(data["build_id"]) in text, str(data.get("build_id")))
    check("--write 目标是 work/.cache/build_info/",
          CACHE in out.parents, str(out))


# ── E. 发布工具 --expect-commit 不符 → 拒绝 ─────────────────────────────
def test_release_expect_commit(tmp: Path) -> None:
    print("[E] 发布工具 --expect-commit：commit 不符 → 非零退出")
    artifacts = tmp / "artifacts-mismatch"
    artifacts.mkdir()
    (artifacts / f"WAMX_{CODE_VERSION}_x64-setup.exe").write_bytes(b"dummy")
    head = _git("rev-parse", "HEAD")
    wrong = "f" * 40
    out = tmp / "rel-mismatch"
    proc = _run([
        sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
        "--artifacts", str(artifacts), "--version", CODE_VERSION,
        "--expect-commit", wrong, "--key", str(tmp / "no-such-key.json"),
        "--out", str(out),
    ])
    combined = (proc.stdout or "") + (proc.stderr or "")
    check("commit 不符时非零退出", proc.returncode != 0, f"exit={proc.returncode}")
    check("打印两边值（--expect-commit 与构建 commit）",
          wrong in combined and bool(re.search(r"[0-9a-f]{40}", combined)),
          combined.strip().splitlines()[0] if combined.strip() else "")
    check("输出说明拒绝原因", "build_commit 不一致" in combined,
          (combined.strip().splitlines()[0] if combined.strip() else "")[:120])
    check("不符时没有生成 releases/", not (out / "releases").exists(), str(out))
    check("期望 commit 未被误认为 HEAD", bool(head) and wrong not in (head,), head[:12])


# ── F. 正常发布：manifest 带 additive build 对象 ────────────────────────
def test_release_manifest(tmp: Path) -> None:
    print("[F] 正常发布：manifest 追加 additive build 对象")
    key_path = tmp / "minisign-key.json"
    seed = os.urandom(32)
    key_id = os.urandom(8)
    pub = _ed25519.publickey(seed)
    key_path.write_text(json.dumps({
        "secret_key": seed.hex(), "public_key": pub.hex(), "key_id": key_id.hex(),
    }), encoding="utf-8")

    artifacts = tmp / "artifacts-ok"
    artifacts.mkdir()
    for name in (f"WAMX_{CODE_VERSION}_x64-setup.exe",
                 f"WAMX-{CODE_VERSION}-arm64.dmg",
                 f"wamx-program-{CODE_VERSION}.zip"):
        (artifacts / name).write_bytes(b"dummy")
    head = _git("rev-parse", "HEAD")
    out = tmp / "rel-ok"
    proc = _run([
        sys.executable, str(ROOT / "tools" / "wamx_update_release.py"), "build",
        "--artifacts", str(artifacts), "--version", CODE_VERSION,
        "--expect-commit", head, "--notes", "A6b 构建溯源验收",
        "--key", str(key_path), "--out", str(out),
    ])
    combined = (proc.stdout or "") + (proc.stderr or "")
    detail = "" if proc.returncode == 0 else combined.strip()[-240:]
    check("commit 匹配时发布成功", proc.returncode == 0, detail)

    manifest_path = out / "releases" / "stable" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        manifest = {}
        check("manifest 已生成且可解析", False, str(exc))
        return
    build = manifest.get("build") or {}
    check("manifest 有 build 对象", isinstance(build, dict) and bool(build), str(type(build)))
    check("build.build_commit == git HEAD",
          build.get("build_commit") == head, f'{str(build.get("build_commit"))[:12]} / {head[:12]}')
    check("build 字段齐全",
          all(key in build for key in REQUIRED_FIELDS), ", ".join(build.keys())[:120])
    check("build.build_id == {version}+{commit[:12]}",
          build.get("build_id") == f"{CODE_VERSION}+{head[:12]}", str(build.get("build_id")))
    check("旧 manifest 字段不变（schema/version/files）",
          manifest.get("schema") == 1 and manifest.get("version") == CODE_VERSION
          and len(manifest.get("files") or []) == 3,
          f'schema={manifest.get("schema")} version={manifest.get("version")} files={len(manifest.get("files") or [])}')
    validated, why = update._validate_manifest(manifest)
    check("旧客户端解析不因 build 字段失败（additive）",
          validated is not None, f"拒绝原因：{why}")
    sig_text = ""
    try:
        sig_text = (out / "releases" / "stable" / "manifest.json.minisig").read_text(encoding="utf-8")
    except OSError:
        pass
    verified = minisign.verify_payload(manifest_path.read_bytes(), sig_text,
                                       minisign.encode_public_key(pub, key_id))
    check("manifest 签名有效（build 字段被签入）", verified["ok"], verified["reason"])


# ── G. 版本口径 + /api/version 可加字段 ─────────────────────────────────
def test_versions() -> None:
    print("[G] 版本口径统一 + /api/version 追加 build_*")
    pkg = json.loads((ROOT / "desktop" / "tauri" / "package.json").read_text(encoding="utf-8"))
    conf = json.loads((ROOT / "desktop" / "tauri" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    check("qcmix.__version__ == version.py", qcmix.__version__ == CODE_VERSION,
          f"{qcmix.__version__} / {CODE_VERSION}")
    check("desktop/tauri/package.json == version.py（不再是 0.1.0）",
          pkg.get("version") == CODE_VERSION, f'{pkg.get("version")} / {CODE_VERSION}')
    check("tauri.conf.json == version.py", conf.get("version") == CODE_VERSION,
          f'{conf.get("version")} / {CODE_VERSION}')
    check("pyproject.toml == version.py", f'version = "{CODE_VERSION}"' in pyproject, CODE_VERSION)

    vi = update.version_info()
    old_fields = ("version", "channel", "platform", "manifest_url", "update_disabled", "ttl")
    check("version_info() 旧字段语义不变",
          vi.get("version") == CODE_VERSION and all(key in vi for key in old_fields),
          ", ".join(old_fields))
    build_fields = ("build_id", "build_commit", "build_time", "build_platform", "model")
    check("version_info() 追加 build_* / model（/api/version additive）",
          all(key in vi for key in build_fields), ", ".join(build_fields))
    head = _git("rev-parse", "HEAD")
    check("version_info().build_commit 与 HEAD 一致",
          not head or vi.get("build_commit") == head, str(vi.get("build_commit"))[:12])


def main() -> int:
    _clear_build_env()
    CACHE.mkdir(parents=True, exist_ok=True)
    print(f"WAMX A6b 构建溯源验收（版本 {CODE_VERSION}，根 {ROOT}）")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-a6b-", dir=str(CACHE)))
    try:
        test_fields()
        test_git_fallback()
        test_packaged_file(tmp)
        test_frozen_candidates(tmp)
        test_env_override()
        test_cli_write()
        test_release_expect_commit(tmp)
        test_release_manifest(tmp)
        test_versions()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
