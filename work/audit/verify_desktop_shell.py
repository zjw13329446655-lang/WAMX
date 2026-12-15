"""v4.78 · 桌面壳（Tauri v2）sidecar 契约验收（W0 Spike）。

不依赖 Tauri 二进制即可跑的部分：
1) sidecar 模式启动：`WAMX_SIDECAR=1 python -m qcmix.serve` → /api/health 200、首页 HTML 含 WAMX；
2) 进程结束：SIGTERM 后 5s 内退出、端口释放（壳退出即 sidecar 退出）；
3) 端口冲突：已有 WAMX 在跑 → 第二个 sidecar 退出 0（壳直接复用）；其他程序占用 → 退出 2（壳弹错误）；
4) 不弹浏览器/不开内置窗口（sidecar 模式下 `_desktop_mode()` 必须 False）。

若已构建 Tauri 壳（`desktop/tauri/src-tauri/target/{debug,release}/wamx-shell*`）：
5) 壳启动 → 自动拉起 sidecar → health 200；关闭壳（SIGTERM）→ sidecar 也随之退出、端口释放；
6) 二次启动同一壳 → 单实例激活（若实现）或至少不残留第二份 sidecar。

用法：.venv/bin/python work/audit/verify_desktop_shell.py
测试库/输出都建在 work/.cache/desktop-shell/ 下，不碰真实 library；用随机空闲端口。
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "desktop-shell"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(ok, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http_ok(port: int, path: str = "/api/health", timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_http(port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if http_ok(port):
            return True
        time.sleep(0.25)
    return False


def wait_exit(proc: subprocess.Popen, timeout: float = 8.0) -> int | None:
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def start_sidecar(port: int, lib: Path, out: Path, log: Path) -> subprocess.Popen:
    env = dict(os.environ)
    env.update({
        "QCMIX_LIBRARY_DIR": str(lib),
        "QCMIX_OUTPUT_DIR": str(out),
        "QCMIX_PORT": str(port),
        "WAMX_SIDECAR": "1",
        "PYTHONUNBUFFERED": "1",
    })
    handle = open(log, "w", encoding="utf-8")
    return subprocess.Popen([PY, "-m", "qcmix.serve"], cwd=str(ROOT), env=env,
                            stdout=handle, stderr=subprocess.STDOUT)


def test_sidecar_basics() -> None:
    print("[A] sidecar 模式：启动 / 健康 / 页面 / 退出")
    port = free_port()
    tmp = Path(tempfile.mkdtemp(prefix="wamx-shell-", dir=str(CACHE)))
    lib, out = tmp / "library", tmp / "output"
    log = tmp / "sidecar.log"
    proc = None
    try:
        proc = start_sidecar(port, lib, out, log)
        ok = wait_http(port)
        check(ok, "sidecar 启动后 /api/health 200（≤30s）", str(port))
        if not ok:
            return
        body = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3).read().decode("utf-8", "replace")
        check("<title>WAMX" in body, "首页 HTML 含 WAMX 标题", str(len(body)))
        check((lib / "library.db").is_file(), "临时库已建（数据目录=QCMIX_LIBRARY_DIR）")
        data = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3).read())
        check(bool(data.get("ok", True)) or "status" in data, "health JSON 可解析", str(data)[:80])
        proc.send_signal(signal.SIGTERM)
        code = wait_exit(proc, 8)
        check(code is not None, "SIGTERM 后 8s 内退出", f"exit={code}")
        check(not port_open(port), "退出后端口释放")
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def test_sidecar_port_conflict() -> None:
    print("[B] sidecar 端口冲突：已有 WAMX → 退出 0；其他程序占用 → 退出 2")
    port = free_port()
    tmp = Path(tempfile.mkdtemp(prefix="wamx-shell-", dir=str(CACHE)))
    lib, out = tmp / "library", tmp / "output"
    first = None
    try:
        first = start_sidecar(port, lib, out, tmp / "a.log")
        if not wait_http(port):
            check(False, "第一个 sidecar 启动（冲突测试前置）")
            return
        second = start_sidecar(port, tmp / "lib2", tmp / "out2", tmp / "b.log")
        code = wait_exit(second, 10)
        check(code == 0, "已有 WAMX 时第二个 sidecar 退出 0（壳复用已有实例）", f"exit={code}")
        # 非 WAMX 程序占用端口
        port2 = free_port()
        dummy = subprocess.Popen([PY, "-c",
                                  "import socket,time;s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
                                  f"s.bind(('127.0.0.1',{port2}));s.listen(5);time.sleep(30)"])
        try:
            time.sleep(0.5)
            third = start_sidecar(port2, tmp / "lib3", tmp / "out3", tmp / "c.log")
            code3 = wait_exit(third, 10)
            check(code3 == 2, "其他程序占用端口时 sidecar 退出 2（壳弹错误）", f"exit={code3}")
        finally:
            dummy.kill()
    finally:
        if first and first.poll() is None:
            first.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def test_desktop_mode_flag() -> None:
    print("[C] sidecar 模式不打开内置窗口/浏览器（_desktop_mode=False）")
    code = ("import sys; sys.path.insert(0, %r);"
            "from qcmix import serve;"
            "print('sidecar_mode=', serve._sidecar_mode());"
            "print('desktop_mode=', serve._desktop_mode())"
            % str(ROOT / "backend"))
    env = dict(os.environ, WAMX_SIDECAR="1")
    p = subprocess.run([PY, "-c", code], capture_output=True, text=True, env=env)
    out = (p.stdout or "").strip()
    check("sidecar_mode= True" in out, "WAMX_SIDECAR=1 识别为 sidecar 模式", out)
    check("desktop_mode= False" in out, "sidecar 模式不启用内置窗口/浏览器", out)


def find_tauri_bin() -> Path | None:
    base = ROOT / "desktop" / "tauri" / "src-tauri" / "target"
    names = ["wamx-shell", "wamx-shell.exe", "WAMX.exe", "WAMX"]
    for profile in ("release", "debug"):
        for name in names:
            for cand in (base / profile / name, base / profile / f"{name}.app"):
                if cand.is_file():
                    return cand
    return None


def smoke_json_path() -> Path:
    """壳的冒烟状态文件（数据根 = 仓库根，因为测试不设 WAMX_DATA_ROOT）。"""
    root = Path(os.environ.get("WAMX_DATA_ROOT") or ROOT)
    return root / "logs" / "shell-smoke.json"


def external_wamx_running() -> bool:
    """检测是否已有 WAMX 客户端在运行（单实例锁 com.wamx.local 会拦截测试壳，导致假失败）。"""
    if os.environ.get("WAMX_SKIP_SINGLE_INSTANCE") == "1":
        # v0.9.5 追加：壳支持 WAMX_SKIP_SINGLE_INSTANCE=1（验收时与运行中的客户端共存）
        return False
    try:
        out = subprocess.check_output(["pgrep", "-f", "Contents/MacOS/WAMX"], text=True)
        return bool(out.strip())
    except Exception:
        return False


def skip_if_external_running() -> bool:
    if external_wamx_running():
        print("  SKIP 检测到已运行的 WAMX 实例（单实例锁会拦截测试壳）——请先退出 Mac 客户端再跑")
        return True
    return False


def run_shell_smoke(extra_env: dict | None = None) -> tuple[subprocess.Popen, str, Path]:
    """起一次 Tauri 壳（smoke 模式，页面就绪 1.5s 后自动退出），返回 (proc, log_text, smoke_json)。"""
    CACHE.mkdir(parents=True, exist_ok=True)   # verify_update_shell 会 import 本函数，不能依赖 main() 先建目录
    bin_path = find_tauri_bin()
    assert bin_path, "Tauri 壳二进制不存在"
    port = free_port()
    tmp = Path(tempfile.mkdtemp(prefix="wamx-shell-gui-", dir=str(CACHE)))
    lib, out = tmp / "library", tmp / "output"
    log = tmp / "shell.log"
    marker = smoke_json_path()
    if marker.is_file():
        marker.unlink()
    env = dict(os.environ)
    env.pop("WAMX_GLASS", None)
    env.update({
        "QCMIX_LIBRARY_DIR": str(lib),
        "QCMIX_OUTPUT_DIR": str(out),
        "WAMX_PORT": str(port),
        "WAMX_SHELL_SMOKE": "1",
        "WAMX_DEV_PYTHON": PY,
        "WAMX_DEV_ROOT": str(ROOT),
        # v0.9.5 追加：测试壳跳过单实例锁（用户客户端在跑时也能验收；各自临时数据根/端口）
        "WAMX_SKIP_SINGLE_INSTANCE": "1",
    })
    env.update(extra_env or {})
    handle = open(log, "w", encoding="utf-8")
    proc = subprocess.Popen([str(bin_path)], cwd=str(ROOT), env=env,
                            stdout=handle, stderr=subprocess.STDOUT)
    return proc, str(log), marker


def test_tauri_shell() -> None:
    if skip_if_external_running():
        return
    print("[D] Tauri 壳（若已构建）：壳拉起 sidecar → 页面就绪 → 自动退出 → sidecar 清理")
    bin_path = find_tauri_bin()
    if not bin_path:
        print("  SKIP 未找到 Tauri 壳二进制（先在 desktop/tauri/src-tauri 执行 cargo build）")
        return
    proc, log_path, marker = run_shell_smoke()
    log = Path(log_path)
    try:
        # 端口从日志里拿不到，改用「等 smoke 文件 + 进程退出」为主，顺带用二次读 health
        code = wait_exit(proc, 90)
        check(code == 0, "壳在页面就绪后自动退出（smoke 模式，exit=0）", f"exit={code}")
        text = log.read_text(errors="replace") if log.is_file() else ""
        check("页面加载完成: http://127.0.0.1" in text, "壳内 WebView 真实加载了 127.0.0.1 页面")
        check("SMOKE: 页面就绪" in text, "壳日志包含 smoke 就绪标记")
        check("shell=tauri" in text, "导航 URL 带壳参数 shell=tauri", _first(text, "shell=tauri"))
        check("glass=brand" in text, "默认导航 URL 使用固定工作台背景",
              _first(text, "glass="))
        state = json.loads(marker.read_text()) if marker.is_file() else {}
        check(state.get("glass") == "brand" and state.get("material") is None,
              "默认不启用系统材质", str(state.get("glass")))
        check("shell=tauri" in str(state.get("url", "")), "冒烟状态 url 与日志一致", str(state.get("url"))[:80])
        # v4.80 无边框圆角窗口
        check("frame=frameless" in text, "导航 URL 带无边框窗口参数 frame=frameless", _first(text, "frame="))
        check(state.get("frame") == "frameless", "冒烟状态 frame=frameless", str(state.get("frame")))
        check("IPC 探针窗口标题：WAMX-IPC-PROBE" in text, "无边框窗口按钮的 Tauri IPC 通路可用（页面 setTitle/isMaximized 成功）",
              _first(text, "IPC 探针"))
        check("WAMX-IPC-PROBE-ok" in text or "WAMX-IPC-PROBE-max" in text, "IPC 探针未报 fail",
              _first(text, "IPC 探针"))
        print(f"   INFO 本机玻璃形态：glass={state.get('glass')} material={state.get('material')}")
        check(not _lingering_sidecar(log), "壳退出后无残留 sidecar 端口", "见日志")
    finally:
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(Path(log_path).parent, ignore_errors=True)


def test_tauri_glass_brand_override() -> None:
    if skip_if_external_running():
        return
    print("[E] 壳层兼容显式指定 WAMX_GLASS=brand")
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    proc, log_path, marker = run_shell_smoke({"WAMX_GLASS": "brand"})
    try:
        code = wait_exit(proc, 90)
        check(code == 0, "强制 brand：壳正常退出", f"exit={code}")
        text = Path(log_path).read_text(errors="replace") if Path(log_path).is_file() else ""
        check("glass=brand" in text, "强制 brand：导航 URL 带 glass=brand", _first(text, "glass="))
        state = json.loads(marker.read_text()) if marker.is_file() else {}
        check(state.get("glass") == "brand", "强制 brand：冒烟状态 glass=brand", str(state.get("glass")))
        check(not state.get("material"), "强制 brand：material 为空（不施加系统材质）", str(state.get("material")))
    finally:
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(Path(log_path).parent, ignore_errors=True)


def test_tauri_decorated_fallback() -> None:
    if skip_if_external_running():
        return
    print("[F] 壳层 WAMX_FRAMELESS=0 退回系统标题栏（无边框出问题时的排障开关）")
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    proc, log_path, marker = run_shell_smoke({"WAMX_FRAMELESS": "0"})
    try:
        code = wait_exit(proc, 90)
        check(code == 0, "退回标题栏：壳正常退出", f"exit={code}")
        text = Path(log_path).read_text(errors="replace") if Path(log_path).is_file() else ""
        check("frame=frameless" not in text, "退回标题栏：导航 URL 不带 frame 参数", _first(text, "glass="))
        state = json.loads(marker.read_text()) if marker.is_file() else {}
        check(state.get("frame") == "decorated", "退回标题栏：冒烟状态 frame=decorated", str(state.get("frame")))
        check("窗口形态 系统标题栏" in text, "退回标题栏：外壳日志标注系统标题栏", _first(text, "窗口形态"))
    finally:
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(Path(log_path).parent, ignore_errors=True)


def _first(text: str, needle: str) -> str:
    for line in text.splitlines():
        if needle in line:
            return line.strip()[-90:]
    return ""


def _lingering_sidecar(log: Path) -> str:
    """壳退出后如果还有 qcmix.serve 子进程（本次测试起的），返回其命令行供排查。"""
    text = log.read_text(errors="replace") if log.is_file() else ""
    return "" if "sidecar 已启动" not in text or "结束 sidecar" in text else "sidecar 未清理"


def run_shell_plain(extra_env: dict | None = None) -> tuple[subprocess.Popen, Path, Path, int]:
    """起一次 Tauri 壳（常规模式，不自动退出），返回 (proc, data_root, log, port)。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    bin_path = find_tauri_bin()
    assert bin_path, "Tauri 壳二进制不存在"
    port = free_port()
    tmp = Path(tempfile.mkdtemp(prefix="wamx-shell-crash-", dir=str(CACHE)))
    data = tmp / "data"
    data.mkdir(parents=True, exist_ok=True)
    log = tmp / "shell.log"
    env = dict(os.environ)
    env.update({
        "WAMX_DATA_ROOT": str(data),
        "WAMX_PORT": str(port),
        "WAMX_DEV_PYTHON": PY,
        "WAMX_DEV_ROOT": str(ROOT),
        "WAMX_SKIP_SINGLE_INSTANCE": "1",
    })
    env.pop("WAMX_SHELL_SMOKE", None)
    env.update(extra_env or {})
    handle = open(log, "w", encoding="utf-8")
    proc = subprocess.Popen([str(bin_path)], cwd=str(ROOT), env=env,
                            stdout=handle, stderr=subprocess.STDOUT)
    return proc, data, log, port


def test_sidecar_crash_recovery() -> None:
    """v0.9.5 W1：本地服务（sidecar）意外退出 → 壳保持运行并显示错误页（重启按钮）。"""
    print("[G] sidecar 意外退出 → 错误页 + 重启按钮（W1）")
    if skip_if_external_running():
        return
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    proc, data, log, port = run_shell_plain()
    try:
        deadline = time.time() + 60
        ready = False
        while time.time() < deadline:
            if http_ok(port):
                ready = True
                break
            time.sleep(0.2)
        check(ready, "壳启动后本地服务就绪（/api/health 200）", str(port))
        if not ready:
            return
        # 等壳自身的启动健康检查先通过，再模拟崩溃：
        # 否则可能撞上壳的「启动期 sidecar 退出」分支（报「没有就绪」），
        # 而不是 W1 的「意外退出」监控分支（两者共享 30s 启动窗口，属测试竞态）。
        crash_log = data / "logs" / "desktop-shell.log"
        shell_ready = False
        end = time.time() + 10
        while time.time() < end:
            if crash_log.is_file() and "健康检查通过" in crash_log.read_text(errors="replace"):
                shell_ready = True
                break
            time.sleep(0.1)
        check(shell_ready, "壳自身健康检查已通过（再模拟崩溃）", "desktop-shell.log 含「健康检查通过」")
        if not shell_ready:
            return
        # 只取 LISTEN 的进程（普通 lsof -ti 会把客户端连接也算进来，会杀错进程）
        pid = None
        for _ in range(20):
            try:
                out = subprocess.check_output(
                    ["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"], text=True).strip()
                if out:
                    pid = int(out.splitlines()[0])
                    break
            except Exception:
                pass
            time.sleep(0.2)
        check(pid is not None, "找到 sidecar 监听进程", str(pid))
        if pid is None:
            return
        os.kill(pid, signal.SIGKILL)  # 模拟崩溃
        time.sleep(3.0)
        shell_log = crash_log
        text = shell_log.read_text(errors="replace") if shell_log.is_file() else ""
        check("本地服务意外退出" in text, "壳日志记录「本地服务意外退出」",
              text.strip().splitlines()[-1][:120] if text.strip() else "no log")
        check("（显示错误页）" in text, "壳切到错误页（注入重启按钮）",
              text.strip().splitlines()[-1][:120] if text.strip() else "no log")
        check(proc.poll() is None, "壳保持运行（不自动退出，用户可点重启）")
        check(not port_open(port), "sidecar 被杀后端口释放")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        # 清理可能残留的 sidecar
        try:
            out = subprocess.check_output(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"],
                                          text=True).strip()
            for line in out.splitlines():
                os.kill(int(line), signal.SIGKILL)
        except Exception:
            pass
        shutil.rmtree(data.parent, ignore_errors=True)


def test_window_state_memory() -> None:
    """v0.9.5 W1：窗口位置/尺寸记忆（启动恢复 + 退出保存）。"""
    print("[H] 窗口位置/尺寸记忆（W1）")
    if skip_if_external_running():
        return
    bin_path = find_tauri_bin()
    if not bin_path:
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-shell-winstate-", dir=str(CACHE)))
    data = tmp / "data"
    data.mkdir(parents=True, exist_ok=True)
    seeded = {"x": 120, "y": 140, "w": 1200.0, "h": 760.0, "maximized": False}
    (data / "window-state.json").write_text(json.dumps(seeded), encoding="utf-8")
    port = free_port()
    log = tmp / "shell.log"
    env = dict(os.environ, WAMX_DATA_ROOT=str(data), WAMX_PORT=str(port),
               WAMX_DEV_PYTHON=PY, WAMX_DEV_ROOT=str(ROOT), WAMX_SHELL_SMOKE="1")
    handle = open(log, "w", encoding="utf-8")
    proc = subprocess.Popen([str(bin_path)], cwd=str(ROOT), env=env,
                            stdout=handle, stderr=subprocess.STDOUT)
    code = wait_exit(proc, 90)
    handle.close()
    try:
        check(code == 0, "壳正常退出（smoke）", f"exit={code}")
        shell_log = data / "logs" / "desktop-shell.log"
        text = shell_log.read_text(errors="replace") if shell_log.is_file() else ""
        check("窗口状态恢复" in text and "x=120" in text and "y=140" in text,
              "启动时恢复上次窗口位置/尺寸",
              " ".join([ln for ln in text.splitlines() if "窗口状态恢复" in ln])[:120])
        saved = data / "window-state.json"
        detail = ""
        ok = False
        if saved.is_file():
            try:
                st = json.loads(saved.read_text(encoding="utf-8"))
                ok = all(k in st for k in ("x", "y", "w", "h", "maximized"))
                detail = json.dumps(st, ensure_ascii=False)[:120]
            except Exception as exc:
                detail = str(exc)
        check(ok, "退出时保存窗口状态（window-state.json 字段齐全）", detail)
        check("窗口状态已保存" in text, "壳日志记录「窗口状态已保存」")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_app_menu() -> None:
    """v0.9.5 W1：macOS 应用菜单安装（WAMX / 编辑 / 窗口）。"""
    print("[I] macOS 应用菜单（W1）")
    if sys.platform != "darwin":
        print("  SKIP 非 macOS")
        return
    if skip_if_external_running():
        return
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    proc, log_path, marker = run_shell_smoke()
    log = Path(log_path)
    try:
        code = wait_exit(proc, 90)
        text = log.read_text(errors="replace") if log.is_file() else ""
        check(code == 0, "壳正常退出（smoke）", f"exit={code}")
        check("应用菜单已安装" in text, "启动时安装 macOS 应用菜单（WAMX/编辑/窗口）",
              " ".join([ln for ln in text.splitlines() if "应用菜单" in ln])[:100])
    finally:
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(log.parent, ignore_errors=True)


def main() -> int:
    print("v4.78/v4.79 桌面壳 sidecar 契约与玻璃形态验收")
    CACHE.mkdir(parents=True, exist_ok=True)
    test_sidecar_basics()
    test_sidecar_port_conflict()
    test_desktop_mode_flag()
    test_tauri_shell()
    test_tauri_glass_brand_override()
    test_tauri_decorated_fallback()
    test_sidecar_crash_recovery()
    test_window_state_memory()
    test_app_menu()
    passed = sum(1 for ok, *_ in RESULTS if ok)
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n结果：{passed}/{len(RESULTS)} 通过")
    for label in failed:
        print("  -", label)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
