# -*- mode: python ; coding: utf-8 -*-
# WAMX · macOS 客户端构建（PyInstaller onedir + .app 外壳）
# 用法：.venv/bin/pyinstaller --noconfirm --clean --distpath dist-mac --workpath work/.cache/pyinstaller-mac WAMX-mac.spec
# 说明：
# - web/、tools/、models/、library/ 不打进 _internal，构建后由脚本复制到 Contents/MacOS/；
# - 内测 Mac 版仅需 arm64；正式 Mac 出包再做签名/公证；
# - 与 Windows 的 WAMX.spec 保持同一份 hiddenimports/excludes 口径。
import os
from PyInstaller.utils.hooks import (
    collect_submodules, collect_data_files, collect_dynamic_libs,
)

HERE = os.path.abspath(os.getcwd())

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("faster_whisper")
    # 原生窗口（pywebview + pyobjc/WKWebView）
    + collect_submodules("webview")
    + collect_submodules("AppKit")
    + collect_submodules("Foundation")
    + collect_submodules("WebKit")
    + collect_submodules("Quartz")
    + collect_submodules("Security")
    + collect_submodules("PyObjCTools")
    + collect_submodules("objc")
) + [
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
    "faster_whisper",
    "ctranslate2",
    "av",
    "onnxruntime",
    "tokenizers",
    "huggingface_hub",
]

datas = (
    collect_data_files("faster_whisper")
    + collect_data_files("ctranslate2")
    + collect_data_files("onnxruntime")
)
binaries = (
    collect_dynamic_libs("ctranslate2")
    + collect_dynamic_libs("onnxruntime")
    + collect_dynamic_libs("av")
    + collect_dynamic_libs("tokenizers")
)

excludes = [
    "torch", "transformers", "matplotlib", "tkinter", "PyQt5", "PySide6",
    "IPython", "pytest",
]

a = Analysis(
    ["run_wamx.py"],
    pathex=[HERE, os.path.join(HERE, "backend")],
    binaries=binaries,
    datas=datas,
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
    name="WAMX",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,         # GUI 形态：Dock 有图标、可 Cmd+Q 退出；双击第二次 = 打开浏览器（不再报错）
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="arm64",
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="WAMX",
)

ICON = "design/logo/wamx-appicon.icns"
app = BUNDLE(
    coll,
    name="WAMX.app",
    icon=ICON if os.path.exists(ICON) else None,
    bundle_identifier="com.wamx.local",
    version="4.68.0",
    info_plist={
        "CFBundleName": "WAMX",
        "CFBundleDisplayName": "WAMX",
        "CFBundleShortVersionString": "4.68.0",
        "CFBundleVersion": "4.68.0",
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "LSBackgroundOnly": False,
    },
)
