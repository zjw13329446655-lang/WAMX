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


def _ensure_build_info():
    """A6b 兜底：构建脚本没预生成 BUILD-INFO 时，打包前自己生成一次（失败只告警）。"""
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
    """A6b 构建溯源（2026-12-14）：BUILD-INFO 存在才打进 _internal/（缺失不报错）。"""
    _ensure_build_info()
    out = []
    for name in ("BUILD-INFO.json", "BUILD-INFO.txt"):
        path = os.path.join(HERE, "work", ".cache", "build-info", name)
        if os.path.exists(path):
            out.append((path, "."))
    return out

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
    + _build_info_datas()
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
