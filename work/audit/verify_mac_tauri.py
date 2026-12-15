"""v0.9.5 · macOS Tauri 客户端验收（.app 结构 / Info.plist / 资源 / 签名 / 冒烟 / 数据根）。

覆盖：
  [A] .app 结构：Contents/MacOS/WAMX、Info.plist、Resources/{server,web,tools,models,AppIcon}
  [B] 版本口径：Info.plist 版本 = backend/qcmix/version.py；identifier / 最低系统版本
  [C] 资源完整：sidecar 可执行、web/index.html、ffmpeg/ffprobe 可执行、图标
  [D] 签名：codesign --verify（ad-hoc）
  [E] 冒烟：壳 → sidecar → 页面 → 退出码 0 → 端口释放；数据根用 WAMX_DATA_ROOT 临时目录，不污染真实数据
  [F] 数据隔离：.app 包里不写 library/output/logs（数据必须在用户目录）

用法：bash tools/build_mac_tauri.sh --no-model --no-dmg
      .venv/bin/python work/audit/verify_mac_tauri.py [--with-model]
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "dist-mac" / "WAMX.app"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def code_version() -> str:
    sys.path.insert(0, str(ROOT / "backend"))
    from qcmix.version import __version__
    return __version__


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    return port


def main() -> None:
    with_model = "--with-model" in sys.argv
    print("[A] .app 结构")
    check("WAMX.app 存在", APP.is_dir(), str(APP))
    exe = APP / "Contents" / "MacOS" / "WAMX"
    plist_path = APP / "Contents" / "Info.plist"
    res = APP / "Contents" / "Resources"
    check("可执行 Contents/MacOS/WAMX", exe.is_file() and os.access(exe, os.X_OK), str(exe))
    check("Info.plist 存在", plist_path.is_file())
    check("资源目录存在", res.is_dir())

    print("[B] Info.plist 版本 / 标识")
    pl = plistlib.loads(plist_path.read_bytes()) if plist_path.is_file() else {}
    ver = code_version()
    check("CFBundleShortVersionString = version.py", pl.get("CFBundleShortVersionString") == ver,
          f'{pl.get("CFBundleShortVersionString")} / {ver}')
    check("CFBundleVersion 同步", str(pl.get("CFBundleVersion")) == ver, str(pl.get("CFBundleVersion")))
    check("CFBundleIdentifier = com.wamx.local", pl.get("CFBundleIdentifier") == "com.wamx.local",
          str(pl.get("CFBundleIdentifier")))
    check("CFBundleExecutable = WAMX", pl.get("CFBundleExecutable") == "WAMX")
    check("LSMinimumSystemVersion = 11.0", pl.get("LSMinimumSystemVersion") == "11.0",
          str(pl.get("LSMinimumSystemVersion")))

    print("[C] 资源完整")
    sidecar = res / "server" / "wamx-server"
    check("sidecar 可执行", sidecar.is_file() and os.access(sidecar, os.X_OK), str(sidecar))
    check("web/index.html 存在", (res / "web" / "index.html").is_file())
    check("web/static/app.js 存在", (res / "web" / "static" / "app.js").is_file())
    for name in ("ffmpeg", "ffprobe"):
        p = res / "tools" / "ffmpeg" / "darwin-arm64" / name
        check(f"{name} 可执行", p.is_file() and os.access(p, os.X_OK), str(p))
    check("字体配置存在", (res / "tools" / "fonts" / "fonts.conf").is_file())
    check("离线字幕 VAD 模型随包", any((res / "server/_internal/faster_whisper/assets").glob("*.onnx")))
    check("AppIcon.icns 存在", (res / "AppIcon.icns").is_file())
    model = res / "models" / "whisper-medium" / "model.bin"
    if with_model:
        check("whisper-medium 模型随包", model.is_file(), str(model))
    else:
        print("  INFO 未校验模型（--no-model 构建）")
    check(".app 内没有可写数据目录（library/output/logs 不写进包）",
          not any((APP / "Contents" / n).exists() for n in ("library", "output", "logs")))

    print("[D] ad-hoc 签名")
    r = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(APP)],
                       capture_output=True, text=True)
    check("codesign --verify 通过", r.returncode == 0, (r.stderr or "").strip()[:120])
    r = subprocess.run(["codesign", "-dv", str(APP)], capture_output=True, text=True)
    check("签名为 ad-hoc（Signature=adhoc）", "adhoc" in (r.stderr or ""), (r.stderr or "").splitlines()[-1:] and (r.stderr or "").strip().splitlines()[-1:][0][:80])

    print("[E] 冒烟：壳 → sidecar → 页面 → 退出清理")
    port = free_port()
    data = Path(tempfile.mkdtemp(prefix="wamx-mac-verify-"))
    env = dict(os.environ, WAMX_SHELL_SMOKE="1", WAMX_PORT=str(port), WAMX_DATA_ROOT=str(data))
    env.pop("WAMX_GLASS", None)
    proc = subprocess.Popen([str(exe)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        out, _ = proc.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        proc.kill(); out, _ = proc.communicate()
        check("冒烟 120s 内退出", False)
        out = ""
    else:
        check("冒烟退出码 0", proc.returncode == 0, f"exit={proc.returncode}")
    smoke = data / "logs" / "shell-smoke.json"
    check("冒烟状态文件生成", smoke.is_file(), str(smoke))
    if smoke.is_file():
        d = json.loads(smoke.read_text(encoding="utf-8"))
        check("页面真实加载（page_loaded）", d.get("page_loaded") is True, json.dumps(d, ensure_ascii=False)[:120])
        check("导航 URL 带壳参数", "shell=tauri" in (d.get("url") or ""), str(d.get("url")))
        check("窗口形态 frameless", d.get("frame") == "frameless", str(d.get("frame")))
        check("默认使用固定工作台背景", d.get("glass") == "brand" and d.get("material") is None
              and "glass=brand" in d.get("url", ""))
    check("数据根 logs 生成（用户目录/临时目录可写）", (data / "logs").is_dir(), str(data / "logs"))
    for sub in ("library", "output"):
        print(f"  INFO 数据根 {sub} 存在：{(data / sub).is_dir()}（后端首次启动会创建）")
    time.sleep(1)
    check("退出后端口释放（sidecar 已清理）", not listener(port))

    print("[G] 数据根默认路径（HOME 重定向，模拟真实用户目录）")
    fake_home = Path(tempfile.mkdtemp(prefix="wamx-mac-home-"))
    port2 = free_port()
    env2 = {k: v for k, v in os.environ.items() if k != "WAMX_DATA_ROOT"}
    env2.update(HOME=str(fake_home), WAMX_SHELL_SMOKE="1", WAMX_PORT=str(port2), WAMX_GLASS="native")
    proc2 = subprocess.Popen([str(exe)], env=env2, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        out2, _ = proc2.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        proc2.kill(); out2, _ = proc2.communicate()
        check("默认数据根冒烟 120s 内退出", False)
    else:
        check("默认数据根冒烟退出码 0", proc2.returncode == 0, f"exit={proc2.returncode}")
    default_root = fake_home / "Library" / "Application Support" / "WAMX"
    check("默认数据根 = ~/Library/Application Support/WAMX", default_root.is_dir(), str(default_root))
    smoke2 = default_root / "logs" / "shell-smoke.json"
    check("默认数据根下写出冒烟状态", smoke2.is_file(), str(smoke2))
    if smoke2.is_file():
        d2 = json.loads(smoke2.read_text(encoding="utf-8"))
        log = (default_root / "logs" / "desktop-shell.log").read_text(encoding="utf-8")
        check("指定原生材质时同步 30pt 圆角", d2.get("glass") == "native" and
              d2.get("material") == "vibrancy" and "macOS vibrancy radius=30pt" in log)
    check("壳日志打印资源根 = .app/Contents/Resources",
          "Contents/Resources" in out2, (out2 or "")[-160:])
    shutil.rmtree(fake_home, ignore_errors=True)

    print("[F] 数据隔离")
    check(".app 内未被写入日志", not list(APP.rglob("*.log")))
    shutil.rmtree(data, ignore_errors=True)

    total = len(RESULTS)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("  FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


def listener(port: int) -> bool:
    s = socket.socket()
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


if __name__ == "__main__":
    main()
