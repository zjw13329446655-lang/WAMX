"""Windows x64 一键构建。读取同目录 kit.json，只在本机生成产物和小型报告。"""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
LEGACY = ROOT.parent / "WAMX-tauri-windows-kit"
CACHE = ROOT / ".wamx-cache"
OUT = ROOT / "out"
MODEL = "whisper-medium"
REPORT = {}


def digest(file):
    with file.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def step(name):
    REPORT["step"] = name
    print("\n==", name, "==", flush=True)


def verify(root, kit):
    check(re.fullmatch(r"\d+\.\d+\.\d+", kit["version"]), "版本号格式错误")
    check(re.fullmatch(r"[0-9a-f]{40}", kit["commit"]), "提交号不完整")
    for name, expected in kit["sha256"].items():
        path = root / name
        check(path.resolve().is_relative_to(root.resolve()) and digest(path) == expected,
              f"文件缺失或校验失败，请重新解压 {name}")


def program_zip(portable, dest):
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(portable / "WAMX.exe", "WAMX.exe")
        for folder in ("server", "web"):
            for file in sorted((portable / folder).rglob("*")):
                if file.is_file():
                    z.write(file, file.relative_to(portable).as_posix())
    with zipfile.ZipFile(dest) as z:
        names = set(z.namelist())
        check({n.split("/")[0] for n in names} == {"WAMX.exe", "server", "web"}
              and {"web/index.html", "server/wamx-server.exe", "server/BUILD-INFO.json"} <= names
              and z.testzip() is None, "程序更新包不完整")


def setup_env():
    legacy_cache = LEGACY / ".wamx-cache"
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("WAMX_", "QCMIX_", "PYTHONPATH", "PYTHONHOME", "CARGO_TARGET_DIR"))}
    for key, name in (("TEMP", "tmp"), ("TMP", "tmp"), ("PYINSTALLER_CONFIG_DIR", "pyi"),
                      ("PIP_CACHE_DIR", "pip"), ("npm_config_cache", "npm")):
        d = CACHE / name
        if name in {"pip", "npm"} and (legacy_cache / name).is_dir():
            d = legacy_cache / name
        d.mkdir(exist_ok=True, parents=True)
        env[key] = str(d)
    for d in (legacy_cache, CACHE):
        if (d / "cargo/bin/cargo.exe").is_file() and (d / "rustup/toolchains").is_dir():
            env.update(CARGO_HOME=str(d / "cargo"), RUSTUP_HOME=str(d / "rustup"))
            env["PATH"] = str(d / "cargo/bin") + os.pathsep + env["PATH"]
            break
    env.setdefault("npm_config_registry", "https://registry.npmmirror.com")
    env.setdefault("PIP_INDEX_URL", "https://pypi.tuna.tsinghua.edu.cn/simple")
    env.update(PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONNOUSERSITE="1",
               CARGO_TERM_COLOR="never", CARGO_TARGET_DIR=str(CACHE / "target"))
    return env


def ffmpeg_dir():
    # 优先复用上次验证过的静态二进制，缺少任意文件才下载。
    files = ["ffmpeg.exe", "ffprobe.exe"]
    dest = CACHE / "ffmpeg"
    for path in (ROOT / "tools/ffmpeg/win-amd64", LEGACY / "tools/ffmpeg/win-amd64",
                 LEGACY / "out/portable/tools/ffmpeg/win-amd64", dest):
        if all((path / f).is_file() for f in files):
            return path
    dest.mkdir(parents=True, exist_ok=True)
    url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
    print("下载 Windows FFmpeg")
    with tempfile.TemporaryDirectory(dir=CACHE) as temp:
        pack = Path(temp) / "ffmpeg.zip"
        with urllib.request.urlopen(url, timeout=120) as source, pack.open("wb") as out:
            shutil.copyfileobj(source, out)
        with zipfile.ZipFile(pack) as z:
            for name in files:
                entry = next(x for x in z.infolist() if x.filename.endswith("/bin/" + name))
                with z.open(entry) as input_file, (Path(temp) / name).open("wb") as target:
                    shutil.copyfileobj(input_file, target)
        for name in files:
            os.replace(Path(temp) / name, dest / name)
    return dest


def prepare_nsis(env):
    # Tauri 在当前用户的缓存中查找 NSIS 和 WebView2 引导程序，不运行安装程序。
    tauri = Path(env["LOCALAPPDATA"]) / "tauri"
    tauri.mkdir(exist_ok=True, parents=True)
    nsis = tauri / "nsis-3.13"
    plugin = tauri / "NSIS-plugins/nsis_tauri_utils-0.6.1"
    for target, marker, name in [
        (tauri, nsis / "makensis.exe", "nsis-3.13.zip"),
        (plugin, plugin / "Plugins/x86-unicode/nsis_tauri_utils.dll", "nsis_tauri_utils.zip"),
    ]:
        if not marker.is_file():
            with zipfile.ZipFile(ROOT / "nsis" / name) as z:
                z.extractall(target)
        check(marker.is_file(), f"缺少 {marker.name}")
    bootstrap = "MicrosoftEdgeWebview2Setup.exe"
    if not (tauri / bootstrap).is_file():
        shutil.copyfile(ROOT / "nsis" / bootstrap, tauri / bootstrap)
    env["NSIS_PATH"] = str(nsis)


def run(args, env, cwd, log):
    print("+", *map(str, args), flush=True)
    with log.open("ab") as fp:
        result = subprocess.run(args, cwd=cwd, env=env, stdout=fp, stderr=subprocess.STDOUT)
    check(result.returncode == 0, f"{Path(args[0]).name} 返回 {result.returncode}，详见本机 build.log")


def build(kit, dest, src, log):
    version = kit["version"]
    step("1/6 核对套件和工具")
    check(os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64")
          and sys.maxsize > 2**32 and sys.version_info >= (3, 11), "需要 Windows x64 和 Python 3.11+ x64")
    verify(ROOT, kit)
    with zipfile.ZipFile(ROOT / "source.zip") as z:
        z.extractall(src)
    env = setup_env()
    cargo = shutil.which("cargo.exe", path=env["PATH"])
    check(cargo, r"未找到 Rust，请保留同盘 WAMX-tauri-windows-kit\.wamx-cache")
    run([cargo, "--version"], env, src, log)
    npx = shutil.which("npx.cmd", path=env["PATH"])
    ff = ffmpeg_dir()
    ffmpeg = ff / "ffmpeg.exe"
    description = subprocess.check_output([ffmpeg, "-version"], env=env).decode(errors="replace")
    filters = subprocess.check_output([ffmpeg, "-hide_banner", "-filters"], env=env)
    check(b" subtitles " in filters, "FFmpeg 不含字幕滤镜")
    run([ff / "ffprobe.exe", "-version"], env, src, log)
    prepare_nsis(env)
    step("2/6 准备 Python 和离线识别依赖")
    # 利用上一版的 Python 和已安装依赖。无完整环境时在新目录安装，不改旧版虚拟环境。
    py = Path(sys.executable)
    imports = "import PyInstaller, fastapi, uvicorn, multipart, faster_whisper, onnxruntime, av, scenedetect, cv2"
    if py.parent.name.lower() != "scripts" or subprocess.run(
            [py, "-c", imports], env=env, cwd=src, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL).returncode:
        venv = ROOT / ".venv"
        py = venv / "Scripts/python.exe"
        if not py.exists():
            run([sys.executable, "-m", "venv", venv], env, src, log)
        run([py, "-m", "pip", "install", ".", "pyinstaller"], env, src, log)
        run([py, "-c", imports], env, src, log)
    env.update(PYTHONPATH=str(src / "backend"), WAMX_BUILD_COMMIT=kit["commit"],
               WAMX_BUILD_MODEL=MODEL, WAMX_BUILD_PLATFORM="windows-amd64",
               WAMX_BUILD_FFMPEG=description.splitlines()[0], WAMX_EXE_NAME="wamx-server", WAMX_CONSOLE="0")
    step("3/6 构建后端和字幕资源")
    info = src / "work/.cache/build-info"
    run([py, "-m", "qcmix.build_info", "--write", info], env, src, log)
    run([py, "-m", "PyInstaller", "--noconfirm", "--clean", "WAMX.spec"], env, src, log)
    tauri = src / "desktop/tauri"
    bundle = tauri / "bundle"
    bundle.mkdir()
    shutil.move(src / "dist/wamx-server", bundle / "server")
    for name in ("BUILD-INFO.json", "BUILD-INFO.txt"):
        shutil.copyfile(info / name, bundle / "server" / name)
        shutil.copyfile(info / name, dest / name)
    check((bundle / "server/wamx-server.exe").is_file() and
          any((bundle / "server/_internal/faster_whisper/assets").glob("*.onnx")), "后端或 VAD 模型缺失")
    shutil.copytree(src / "web", bundle / "web")
    tools = bundle / "tools"
    (tools / "fonts").mkdir(parents=True)
    shutil.copyfile(src / "tools/fonts.conf", tools / "fonts/fonts.conf")
    binaries = tools / "ffmpeg/win-amd64"
    binaries.mkdir(parents=True)
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copyfile(ff / exe, binaries / exe)
    for name in kit["sha256"]:
        if name.startswith("model/"):
            model = bundle / "models" / MODEL
            model.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, model / Path(name).name)

    step("4/6 编译 Tauri 和 NSIS 安装包，详细进度见 build.log")
    releases = (Path(env["CARGO_TARGET_DIR"]) / "release", tauri / "src-tauri/target/release")
    previous = {f: f.stat().st_mtime_ns for release in releases for f in release.glob("bundle/nsis/*.exe")}
    if npx:
        args = [npx, "--yes", "@tauri-apps/cli@2", "build", "--bundles", "nsis"]
    else:
        args = [cargo, "tauri", "build", "--bundles", "nsis"]
    run(args, env, tauri, log)
    setups = [f for release in releases for f in release.glob(f"bundle/nsis/*_{version}_x64*setup.exe")
              if f.stat().st_mtime_ns != previous.get(f)]
    check(len(setups) == 1 and setups[0].stat().st_size > 1_000_000_000,
          "未找到本次生成且包含完整模型的 x64 安装包")
    installer = dest / setups[0].name
    release = setups[0].parents[2]
    shutil.copyfile(setups[0], installer)
    step("5/6 生成便携目录、应用内更新包和校验值")
    portable = dest / "portable"
    shutil.move(bundle, portable)
    shutil.copyfile(release / "WAMX.exe", portable / "WAMX.exe")
    program = dest / f"wamx-program-{version}.zip"
    program_zip(portable, program)
    files = [installer, program, portable / "WAMX.exe"]
    hashes = {p.relative_to(dest).as_posix(): digest(p) for p in files}
    REPORT["sha256"] = hashes
    (dest / "SHA256SUMS.txt").write_text("".join(f"{v}  {k}\n" for k, v in hashes.items()), "utf-8")
    step("6/6 隔离测试库验收，等待两个测试窗口自行退出")
    from verify_packaged import validate
    REPORT["test"] = validate(portable, ROOT / "speech.mp4", version, kit["commit"])


def redact(text):
    for path in (str(ROOT), str(LEGACY), str(Path.home())):
        text = re.sub(re.escape(path), "<local>", text, flags=re.I)
    text = re.sub(r"https?://[^\s]+", "<url>", text, flags=re.I)
    return "\n".join(s for s in text.splitlines() if not re.search(
        r"authorization|password|token=|secret|api_key|license\.json|private.key", s, re.I))


def report(dest, log):
    # 只回传元数据与失败时的脱敏构建尾日志，不打包素材、转写缓存、授权文件或用户目录。
    target = OUT / "WAMX-report.zip"
    local = dest / "WAMX-report.zip"
    with zipfile.ZipFile(local, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.json", json.dumps(REPORT, indent=2, ensure_ascii=False))
        if log.is_file() and not REPORT["success"]:
            with log.open("rb") as fp:
                fp.seek(max(0, log.stat().st_size - 16384))
                z.writestr("build-tail.txt", redact(fp.read().decode("utf-8", errors="replace")))
        for name in ("BUILD-INFO.json", "SHA256SUMS.txt"):
            if (dest / name).is_file():
                z.write(dest / name, name)
    shutil.copyfile(local, target)
    print("请回传", target)
    print("本次输出目录", dest)


def main():
    start = time.time()
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-" + str(os.getpid())
    dest = OUT / stamp
    dest.mkdir(exist_ok=False, parents=True)
    log = dest / "build.log"
    print("本机日志", log, flush=True)
    REPORT.update(success=False, os=platform.system(), release=platform.version(),
                  arch=platform.machine(), python=platform.python_version(), run=stamp)
    try:
        kit = json.loads((ROOT / "kit.json").read_text(encoding="utf-8"))
        REPORT.update(version=kit["version"], commit=kit["commit"])
        CACHE.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="s-", dir=CACHE, ignore_cleanup_errors=True) as temp:
            build(kit, dest, Path(temp), log)
        REPORT["success"] = True
        print("自动检查通过。请另行确认安装器和桌面外观。")
    except (Exception, KeyboardInterrupt):
        REPORT["error"] = redact(traceback.format_exc())[-4000:]
        print("构建或验收未完成", REPORT["error"])
    finally:
        REPORT["seconds"] = round(time.time() - start)
        report(dest, log)
    return 0 if REPORT["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
