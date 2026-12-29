"""服务入口：启动本地素材库 Web 服务（仅 127.0.0.1）并自动打开浏览器。

用法：python -m qcmix.serve   （或双击 start.command / start_windows.bat）
桌面壳托管（Tauri v2）：WAMX_SIDECAR=1 python -m qcmix.serve（只跑服务，不开浏览器/窗口）

事件循环（2026-12-14）：Windows 上 uvicorn 默认用 Proactor 事件循环，部分机器/安全软件环境
会报 WinError 10014（AcceptEx 路径），表现为壳「本地服务 30 秒未就绪」。这里默认在 Windows
切 WindowsSelectorEventLoopPolicy；`WAMX_LOOP=proactor` 可回退旧行为（排障用）。
"""
from __future__ import annotations

import logging
import os
import sqlite3
import sys
import threading
import time
import webbrowser

import uvicorn

from . import build_info, db, library, tasks
from .api import app
from .utils import DATA_ROOT

LOG_KEEP_DAYS = 7


def loop_kind(platform: str | None = None) -> str:
    """事件循环策略：selector / proactor / default（platform 参数只为测试注入）。"""
    forced = (os.environ.get("WAMX_LOOP") or "").strip().lower()
    if forced in ("proactor", "selector"):
        return forced
    plat = platform if platform is not None else sys.platform
    return "selector" if plat.startswith("win") else "default"


def configure_event_loop(platform: str | None = None) -> str:
    """按平台设置事件循环策略，返回实际生效的名字（启动日志里打印，真机排障用）。

    Windows 默认 Proactor；个别机器/安全软件下 AcceptEx 会报 WinError 10014，
    所以默认切 Selector（不支持 asyncio 子进程，但本项目没有用——ffmpeg 是同步 subprocess）。
    """
    kind = loop_kind(platform)
    if kind == "proactor":
        return "proactor"
    if kind != "selector":
        return "default"
    try:
        import asyncio

        policy_cls = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
        if policy_cls is None:
            # 非 Windows：没有这个策略类，保持默认（macOS/Linux 的默认循环本来就是 selector 家族）
            return "default"
        asyncio.set_event_loop_policy(policy_cls())
        return "selector"
    except Exception as exc:  # 切循环失败不能影响启动
        print(f"事件循环切换失败，回退默认：{exc}")
        return "default"


def _force_utf8_stdio() -> None:
    """Windows 控制台默认 GBK：初始化数据库/打印中文路径时可能 UnicodeEncodeError。
    统一改成 UTF-8 + replace，保证日志不会因为一个生僻字把程序打断。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


class _Tee:
    """把 stdout/stderr 同时写控制台和日志文件；控制台为 None（windowed 打包）时只写文件。"""

    def __init__(self, *streams):
        self._streams = [s for s in streams if s is not None]

    def write(self, data):
        for stream in self._streams:
            try:
                stream.write(data)
            except Exception:
                pass
        return len(data)

    def flush(self):
        for stream in self._streams:
            try:
                stream.flush()
            except Exception:
                pass

    def isatty(self):
        return False

    @property
    def encoding(self):
        return "utf-8"


def _setup_file_log() -> str:
    """日志落盘：logs/wamx-YYYYMMDD.log，保留 7 天。

    公测用户报“出片失败”时，控制台关掉就什么都没有了；这里把 stdout/stderr、
    uvicorn 的错误日志和未捕获异常都写一份到 exe 同级的 logs/ 里。
    失败（目录不可写等）不能影响启动，所以整体 try 住。
    """
    try:
        log_dir = DATA_ROOT / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - LOG_KEEP_DAYS * 86400
        for old in log_dir.glob("wamx-*.log"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
        path = log_dir / f"wamx-{time.strftime('%Y%m%d')}.log"
        handle = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = _Tee(sys.stdout, handle)
        sys.stderr = _Tee(sys.stderr, handle)
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        return str(path)
    except Exception:
        return ""


def _port_busy(host: str, port: int) -> bool:
    """端口是否已被占用（已有 WAMX 实例或其他程序）。"""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        return s.connect_ex((host, port)) == 0


def _wamx_running(host: str, port: int) -> bool:
    """端口上是不是一个已经在运行的 WAMX（/api/health 可用）。"""
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=0.8) as r:
            return r.status == 200
    except Exception:
        return False


def _alert(title: str, message: str) -> None:
    """打包成 .app 后没有终端，端口冲突时弹系统对话框（非 mac / 开发环境静默跳过）。"""
    if not getattr(sys, "frozen", False) or sys.platform != "darwin":
        return
    try:
        import subprocess

        subprocess.run(
            ["osascript", "-e",
             'display dialog "%s" buttons {"好"} default button 1 with title "%s"' % (message, title)],
            capture_output=True, timeout=5,
        )
    except Exception:
        pass


def _sidecar_mode() -> bool:
    """Tauri 壳托管的无界面模式（v4.78 W0）。

    由桌面壳以子进程方式启动，只跑本地 HTTP 服务：不开浏览器、不开原生窗口，
    不打印「关闭窗口即退出」。壳负责轮询 ``/api/health``、加载页面、退出时结束本进程。
    端口冲突时按「已有 WAMX 在跑 → 退出 0（壳直接加载已有实例）」/「其他程序占用 → 退出 2」区分。
    """
    return os.environ.get("WAMX_SIDECAR") == "1"


def _desktop_mode() -> bool:
    """是否用原生窗口（WKWebView）承载界面。

    - 打包后的 macOS 客户端默认用原生窗口，不再弹浏览器；
    - 开发时可用 WAMX_WINDOW=1 预览窗口模式；WAMX_BROWSER=1 强制浏览器。
    - sidecar 模式（Tauri 壳托管）永远不用内置窗口，返回 False。
    """
    if _sidecar_mode():
        return False
    if os.environ.get("WAMX_BROWSER") == "1":
        return False
    if sys.platform != "darwin":
        return False
    return os.environ.get("WAMX_WINDOW") == "1" or getattr(sys, "frozen", False)


def _glass_mode() -> str:
    """与 Tauri 同用固定的工作台背景。仅显式请求时使用 macOS 原生材质。"""
    forced = (os.environ.get("WAMX_GLASS") or "").strip().lower()
    if sys.platform == "darwin" and forced in ("native", "on"):
        return "native"
    return "brand"


def _run_desktop(url: str, log_path: str) -> None:
    """先起本地服务（后台线程），再用 pywebview 开一个原生窗口加载同一界面。"""
    import threading
    import time
    import urllib.request

    def _server() -> None:
        uvicorn.run(app, host="127.0.0.1", port=_port_from_env(), log_level="warning")

    threading.Thread(target=_server, daemon=True, name="wamx-http").start()

    ready = False
    for _ in range(120):   # 最多等 30s（首次启动要迁移/建库）
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=0.8) as r:
                ready = r.status == 200
                if ready:
                    break
        except Exception:
            pass
        time.sleep(0.25)
    if not ready:
        _alert("WAMX 启动失败", "本地服务未能在 30 秒内就绪，请查看 logs/ 下的运行日志。")
        return
    try:
        import webview
    except Exception as e:  # 没装 pywebview（开发环境）→ 回退浏览器
        print(f"未能加载原生窗口（{e}），改用浏览器。")
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
        while True:
            time.sleep(3600)

    # v4.79：壳层带 shell/glass 参数，页面在样式表之前落 data-shell/data-glass
    # brand 与正式桌面应用使用同一套内置明暗渐变。
    glass = _glass_mode()
    shell_url = f"{url}/?shell=pywebview&glass={glass}"
    print(f"窗口模式：关闭窗口即退出应用。（背景：{'系统材质透桌面' if glass == 'native' else '内置工作台背景'}）")

    def _open(target: str, native: bool) -> None:
        kwargs = dict(width=1366, height=800, min_size=(1024, 700), text_select=True)
        if native:
            # transparent：窗口不画底色、WKWebView 不画白底；
            # vibrancy：Cocoa 在 webview 下方插 NSVisualEffectView，模糊窗口背后的桌面。
            kwargs.update(transparent=True, vibrancy=True)
        webview.create_window("WAMX", target, **kwargs)
        if sys.platform == "darwin":
            # 开发预览（WAMX_WINDOW=1）不是 .app，macOS 可能不把窗口拉到前台；
            # 显式激活一次，保证窗口首次出现即前台（打包版无副作用）。
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except Exception:
                pass
        webview.start()

    try:
        _open(shell_url, glass == "native")
    except Exception as e:
        if glass == "native":
            print(f"系统材质不可用（{e}），改用内置品牌浅底。")
            _open(f"{url}/?shell=pywebview&glass=brand", False)
        else:
            raise
    # 窗口关闭：结束进程（服务在后台线程里，直接退出）
    os._exit(0)


def _port_from_env() -> int:
    return int(os.environ.get("QCMIX_PORT", "8765"))


def prepare_library():
    """在端口检查通过后升级，备份或校验失败时保留旧库并中止启动。"""
    existed = db.DB_PATH.is_file()
    previous = db.schema_version() if existed else 0
    if previous > db.SCHEMA_VERSION:
        raise ValueError("素材库来自更新的版本，请升级 WAMX 后再打开")
    backup = None
    if existed and previous < db.SCHEMA_VERSION:
        backup = db.backup_if_due(force=True)
        if not backup:
            raise OSError(f"升级前备份失败，请检查 {db.BACKUP_DIR} 后重试")
    elif existed:
        try:
            backup = db.backup_if_due()
        except (OSError, sqlite3.Error) as exc:
            logging.warning("未能完成日常备份，请检查 %s 后重试。%s", db.BACKUP_DIR, exc)
    library.migrate(prepare=True)
    return backup


def main() -> None:
    _force_utf8_stdio()
    log_path = _setup_file_log()
    # A6b 构建溯源：启动日志第一行（同时进控制台与 logs/wamx-*.log），排障时先看这行
    print(build_info.log_line())
    loop_used = configure_event_loop()
    print(f"asyncio 事件循环：{loop_used}（WAMX_LOOP={os.environ.get('WAMX_LOOP') or 'auto'}）")

    host = "127.0.0.1"
    port = int(os.environ.get("QCMIX_PORT", "8765"))
    # 先查端口再碰数据库：双开时第二个实例不能执行「未完成任务标记中断」，
    # 否则会把正在运行的实例的排队/出片任务误标成已中断（Windows 双击也会遇到）。
    if _port_busy(host, port):
        url = f"http://{host}:{port}"
        if _wamx_running(host, port):
            if _sidecar_mode():
                # 壳轮询 health 会成功，直接复用已在运行的 WAMX；本进程安静退出即可
                print(f"WAMX 已在运行，sidecar 退出，复用已有实例：{url}")
            elif _desktop_mode():
                print("WAMX 已在运行，请在 Dock 中切换窗口。")
                _alert("WAMX 已在运行", "WAMX 已经启动，请在 Dock 或程序坞中切换窗口。")
            else:
                # 双击已运行的 app：不再报「已不能再打开」，直接把浏览器拉到正在运行的实例
                print(f"WAMX 已在运行，已打开浏览器：{url}")
                webbrowser.open(url)
            return
        print(f"WAMX 无法启动：端口 {port} 已被其他程序占用。")
        print(f"请关闭占用该端口的程序，或设置环境变量 QCMIX_PORT 换一个端口后重试：")
        print(f'  QCMIX_PORT=8766 WAMX')
        if log_path:
            print(f"日志：{log_path}")
        _alert("WAMX 无法启动",
               f"端口 {port} 已被其他程序占用。请关闭占用该端口的程序，或设置环境变量 QCMIX_PORT 后重试。")
        if _sidecar_mode():
            raise SystemExit(2)   # 壳据此弹「端口被占用」错误，而不是干等健康检查超时
        return

    try:
        backup = prepare_library()
    except Exception as exc:
        message = f"素材库未能打开 {db.LIBRARY_ROOT}。请检查空间与写入权限后重试。{exc}"
        print(message)
        _alert("素材库启动失败", message)
        raise SystemExit(2) from exc
    if backup:
        print(f"资源库已备份：{backup}")
    # 上次关窗/断电时没跑完的任务：队列已随进程消失，必须落库标成「已中断」，
    # 否则任务行会永远停在「出片中」（已产出的成片记录保留，可重跑）。
    interrupted = tasks.recover_interrupted()
    # 拆条同样仅在当前进程运行。旧进程退出后不让遗留标志阻塞路径恢复。
    with db.connect() as conn:
        conn.execute("UPDATE media SET split_status='error' WHERE split_status='processing'")
    if _sidecar_mode():
        from .agent import start_desktop
        start_desktop()
    from . import media_paths
    threading.Thread(target=media_paths.fill_fingerprints, daemon=True, name="wamx-source-hash").start()
    if interrupted:
        print(f"发现 {interrupted} 个上次未完成的任务，已标记为「已中断」（记录保留，可重跑）")

    url = f"http://{host}:{port}"
    print(f"WAMX · 素材库已启动: {url}  （仅本机可访问，无任何联网请求）")
    if log_path:
        print(f"日志：{log_path}")
    if _sidecar_mode():
        # Tauri 壳托管：窗口/退出由壳负责，本进程只提供 HTTP 服务（阻塞到壳结束它）
        print("sidecar 模式：窗口与退出由桌面壳负责。")
        uvicorn.run(app, host=host, port=port, log_level="warning")
        return
    if _desktop_mode():
        print("关闭窗口即退出软件。")
        _run_desktop(url, log_path or "")
        return
    print("关闭本窗口即退出软件。")
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
