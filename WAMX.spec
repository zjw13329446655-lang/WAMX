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
from PyInstaller.utils.hooks import collect_submodules

EXE_NAME = os.environ.get("WAMX_EXE_NAME", "WAMX")
CONSOLE = os.environ.get("WAMX_CONSOLE", "1") == "1"

HERE = os.path.abspath(os.getcwd())

hiddenimports = collect_submodules("uvicorn") + [
    "qcmix.serve",
    "qcmix.api",
    "qcmix.db",
    "qcmix.library",
    "qcmix.tasks",
    "qcmix.segmentation",
    "qcmix.naming",
    "qcmix.assets",
    "qcmix.music",
    "qcmix.results_ops",
    "qcmix.asr",
    "qcmix.transcribe",
    "qcmix.subtitles",
]

excludes = [
    "torch", "transformers",
    "matplotlib", "tkinter", "PyQt5", "PySide6", "IPython", "pytest",
]

a = Analysis(
    ["run_wamx.py"],
    pathex=[HERE, os.path.join(HERE, "backend")],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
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
