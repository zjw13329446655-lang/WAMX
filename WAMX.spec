# -*- mode: python ; coding: utf-8 -*-
# WAMX · Windows 便携版 PyInstaller 配置（onedir）
# 用法：pyinstaller --noconfirm --clean WAMX.spec
# 注意：web/、tools/ffmpeg/win-amd64/ 与 models/ 不打进 _internal，构建后由
# tools/build_windows.bat 复制到 exe 同级（与 utils.PROJECT_ROOT 的 sys.frozen 逻辑一致）。
# v4.63：音频/字幕功能上线，ASR 依赖（faster-whisper / ctranslate2 / av / onnxruntime）
#         必须打进包；模型（models/whisper-medium 或 whisper-small）由构建脚本复制。
# v4.78：同一份 spec 也用于 Tauri 壳的 sidecar（PyInstaller onedir，无控制台）：
#   WAMX_EXE_NAME=wamx-server WAMX_CONSOLE=0 pyinstaller --noconfirm --clean WAMX.spec
import os
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

EXE_NAME = os.environ.get("WAMX_EXE_NAME", "WAMX")
CONSOLE = os.environ.get("WAMX_CONSOLE", "1") == "1"

HERE = os.path.abspath(os.getcwd())
# 共用虚拟环境里可能还有其他工作树的可编辑安装。导入钩子、依赖图和
# 最终 PYZ 均以当前打包工作树为准，避免只有 BUILD-INFO 指向本次提交。
BACKEND = Path(HERE).resolve() / "backend"
sys.path.insert(0, str(BACKEND))
AGENT_MODULES = (
    "qcmix.agent", "qcmix.agent_rpc", "qcmix.agent_library", "qcmix.agent_ingest",
    "qcmix.agent_media", "qcmix.agent_plans", "qcmix.agent_frameworks",
    "qcmix.agent_packaging", "qcmix.agent_outputs",
)

hiddenimports = collect_submodules("uvicorn") + [
    *AGENT_MODULES,
    "qcmix.serve",
    "qcmix.api",
    "qcmix.db",
    "qcmix.library",
    "qcmix.clips",
    "qcmix.cut",
    "qcmix.clip_export",
    "qcmix.media_paths",
    "qcmix.relink",
    "qcmix.tasks",
    "qcmix.segmentation",
    "qcmix.naming",
    "qcmix.assets",
    "qcmix.music",
    "qcmix.results_ops",
    "qcmix.edit_record",
    "qcmix.jianying",
    "qcmix.otio_timeline",
    "qcmix.otioz",
    "qcmix.asr",
    "qcmix.transcribe",
    "qcmix.subtitles",
]

excludes = [
    "torch", "transformers",
    "matplotlib", "tkinter", "PyQt5", "PySide6", "IPython", "pytest",
]

# A6b 构建溯源（2026-12-14）：构建脚本会先把 BUILD-INFO.json/txt 生成到
# work/.cache/build-info/（python -m qcmix.build_info --write …），这里把它**存在才加**
# 进 _internal/（运行时 qcmix.build_info 用 sys._MEIPASS 找到它）。
# 兜底：构建脚本没预生成时（kit 的 build.ps1 / CI 直接调 pyinstaller），打包前自己生成一次
# ——CI 有 git checkout 时能拿到真实 commit；kit 无 .git 时 commit 为空但平台/时间可查。
# 任何失败都只告警，不阻塞打包（与旧流程向后兼容）。
def _ensure_build_info():
    staging = os.path.join(HERE, "work", ".cache", "build-info")
    if os.path.exists(os.path.join(staging, "BUILD-INFO.json")):
        return
    import subprocess
    import sys as _sys
    env = dict(os.environ)
    backend = os.path.join(HERE, "backend")
    env["PYTHONPATH"] = backend + ((os.pathsep + env["PYTHONPATH"]) if env.get("PYTHONPATH") else "")
    try:
        subprocess.run([_sys.executable, "-m", "qcmix.build_info", "--write", staging],
                       cwd=HERE, env=env, check=True, timeout=120,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001 —— 构建溯源不能阻断打包
        print("WARN: BUILD-INFO 自动生成失败（包内将不含构建溯源）：%s" % exc)


def _build_info_datas():
    _ensure_build_info()
    out = []
    for name in ("BUILD-INFO.json", "BUILD-INFO.txt"):
        path = os.path.join(HERE, "work", ".cache", "build-info", name)
        if os.path.exists(path):
            out.append((path, "."))
    return out


# faster-whisper 在转写时按路径读取 VAD 模型，模块导入成功也可能缺少该文件。
vad_assets = collect_data_files("faster_whisper", includes=["assets/*.onnx"])
if not vad_assets:
    raise RuntimeError("faster-whisper 未安装语音检测模型，无法构建离线字幕功能")

a = Analysis(
    ["run_wamx.py"],
    pathex=[str(BACKEND), HERE],
    binaries=[],
    datas=_build_info_datas() + vad_assets,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
bundled = set()
for module, source, _kind in a.pure:
    if module == "qcmix" or module.startswith("qcmix."):
        if not Path(source).resolve(strict=True).is_relative_to(BACKEND / "qcmix"):
            raise RuntimeError(f"{module} 未从本次打包工作树读取")
        bundled.add(module)
missing = {*AGENT_MODULES, "qcmix.serve", "qcmix.api", "qcmix.version"} - bundled
if missing:
    raise RuntimeError(f"随包服务模块缺失 {sorted(missing)}")
print(f"已核验 {len(bundled)} 个 qcmix 模块来自当前工作树，含本机连接器")
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=EXE_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # 内测版默认留控制台看报错；Tauri sidecar 用 WAMX_CONSOLE=0 关掉
    console=CONSOLE,
    disable_windowed_traceback=False,
    icon="design/logo/wamx-appicon.ico" if os.path.exists("design/logo/wamx-appicon.ico") else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=EXE_NAME,
)
