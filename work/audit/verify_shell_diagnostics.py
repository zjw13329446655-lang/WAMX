"""v0.9.5 · 启动失败诊断验收（2026-12-14：错误页 / 日志尾部 / 指引 / 换端口 / 日志完整性）。

覆盖：
  [A] 事件循环策略：Windows 默认 selector、WAMX_LOOP=proactor 回退（纯函数 + 源码守卫）
  [B] 正常启动日志完整：desktop-shell.log（启动 sidecar/pid/健康检查/页面加载/界面就绪）
      + desktop-sidecar.log（sidecar 输出、asyncio 事件循环）
  [C] 端口被其他程序占用：sidecar exit=2 → 快速错误页（不干等 30 秒）+ error-report.json 指引/retry_port
  [D] sidecar 启动即崩溃：错误页含退出码 + 日志尾部（捕获 stderr 报错）
  [E] 运行中 sidecar 崩溃：错误页 + error-report.json（标题/日志尾部/指引）
  [F] 错误页渲染（Playwright）：标题/指引/日志尾部/四个按钮、HTML 转义、按钮 IPC 参数
  [G] 源码/ACL 守卫：build.rs 命令清单、capabilities 权限、错误页 diag 模块存在

用法：.venv/bin/python work/audit/verify_shell_diagnostics.py
前置：`cd desktop/tauri/src-tauri && cargo build --release`（改了壳必须重编）。
测试库/输出都在 work/.cache/shell-diagnostics/ 下；用随机空闲端口；不碰 8765/真实 library。
"""
from __future__ import annotations

import json
import os
import re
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
CACHE = ROOT / "work" / ".cache" / "shell-diagnostics"
SHOTS = ROOT / "work" / "ui-shots" / "v0.9.5"
sys.path.insert(0, str(ROOT / "work" / "audit"))
sys.path.insert(0, str(ROOT / "backend"))

from verify_desktop_shell import (  # noqa: E402
    find_tauri_bin,
    free_port,
    http_ok,
    port_open,
    skip_if_external_running,
    wait_http,
)

RESULTS: list[tuple[bool, str, str]] = []


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


# ── 壳启动辅助（支持指定端口/额外 env，便于模拟端口被占用）──────────────────
def start_shell(port: int, data_root: Path, extra_env: dict | None = None) -> tuple[subprocess.Popen, Path]:
    bin_path = find_tauri_bin()
    assert bin_path, "Tauri 壳二进制不存在"
    data_root.mkdir(parents=True, exist_ok=True)
    log = data_root.parent / (data_root.name + ".stdout.log")
    env = dict(os.environ)
    env.update(
        {
            "WAMX_DATA_ROOT": str(data_root),
            "WAMX_PORT": str(port),
            "WAMX_DEV_PYTHON": sys.executable,
            "WAMX_DEV_ROOT": str(ROOT),
        }
    )
    env.pop("WAMX_SHELL_SMOKE", None)
    env.update(extra_env or {})
    handle = open(log, "w", encoding="utf-8")
    proc = subprocess.Popen([str(bin_path)], cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT)
    return proc, log


def stop_shell(proc: subprocess.Popen, port: int) -> None:
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
    # 清理可能残留的 sidecar（壳被强杀时 sidecar 进程组可能还在）
    try:
        out = subprocess.check_output(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], text=True
        ).strip()
        for line in out.splitlines():
            try:
                pid = int(line)
                if pid == os.getpid():   # 端口被本测试进程的哑 socket 占住时别杀自己
                    continue
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    except Exception:
        pass


def wait_file(path: Path, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.is_file():
            return True
        time.sleep(0.2)
    return False


def read_text(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except Exception:
        return ""


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


# ── [A] 事件循环策略 ───────────────────────────────────────────────────────
def test_loop_policy() -> None:
    print("[A] 事件循环策略：Windows 默认 selector + WAMX_LOOP 回退")
    from qcmix import serve

    saved = {k: os.environ.get(k) for k in ("WAMX_LOOP",)}
    try:
        os.environ.pop("WAMX_LOOP", None)
        check("darwin 默认 default（保持原行为）", serve.loop_kind("darwin") == "default", serve.loop_kind("darwin"))
        check("win32 默认 selector（绕开 Proactor/10014）", serve.loop_kind("win32") == "selector", serve.loop_kind("win32"))
        os.environ["WAMX_LOOP"] = "proactor"
        check("WAMX_LOOP=proactor 回退", serve.loop_kind("win32") == "proactor", serve.loop_kind("win32"))
        os.environ["WAMX_LOOP"] = "selector"
        check("WAMX_LOOP=selector 强制", serve.loop_kind("darwin") == "selector", serve.loop_kind("darwin"))
        os.environ.pop("WAMX_LOOP", None)
        check("configure_event_loop 在非 Windows 回退 default（不抛异常）",
              serve.configure_event_loop("darwin") == "default")
        src = (ROOT / "backend" / "qcmix" / "serve.py").read_text(encoding="utf-8")
        check("serve.py 调用 WindowsSelectorEventLoopPolicy",
              "WindowsSelectorEventLoopPolicy" in src and "set_event_loop_policy" in src)
        check("serve.py 启动打印实际事件循环（排障用）", "asyncio 事件循环：" in src)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ── [B] 正常启动日志完整性 ─────────────────────────────────────────────────
def test_normal_startup_logs() -> None:
    print("[B] 正常启动：壳日志 + sidecar 日志完整")
    if skip_if_external_running():
        return
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-diag-ok-", dir=str(CACHE)))
    data = tmp / "data"
    port = free_port()
    proc, _ = start_shell(port, data)
    try:
        ready = wait_http(port, 60)
        check("壳启动后本地服务就绪", ready, str(port))
        if not ready:
            return
        time.sleep(1.5)
        log = read_text(data / "logs" / "desktop-shell.log")
        for needle, label in [
            ("启动 sidecar（端口", "shell 日志：启动 sidecar（端口/资源根/数据根）"),
            ("sidecar 已启动 pid=", "shell 日志：sidecar 已启动 pid"),
            ("健康检查通过", "shell 日志：健康检查通过（含耗时）"),
            ("页面加载完成: http://127.0.0.1", "shell 日志：页面加载完成"),
            ("页面导航完成：http://127.0.0.1", "桌面壳已完成页面导航"),
            ("&v=" + json.loads((ROOT / "desktop/tauri/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"],
             "桌面入口使用当前版本的地址"),
        ]:
            check(label, needle in log, log.strip().splitlines()[-1][:100] if log.strip() else "no log")
        side = read_text(data / "logs" / "desktop-sidecar.log")
        check("sidecar 日志：stdout/stderr 已落盘", "WAMX · 素材库已启动" in side, str(len(side)))
        check("sidecar 日志：记录实际事件循环（排障）", "asyncio 事件循环：" in side,
              next((ln for ln in side.splitlines() if "事件循环" in ln), ""))
        check("正常启动不产生 error-report.json", not (data / "logs" / "error-report.json").is_file())
    finally:
        stop_shell(proc, port)
        shutil.rmtree(tmp, ignore_errors=True)


# ── [C] 端口被其他程序占用 ────────────────────────────────────────────────
def test_port_occupied() -> None:
    print("[C] 端口被其他程序占用：快速错误页（不干等 30 秒）")
    if skip_if_external_running():
        return
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-diag-busy-", dir=str(CACHE)))
    data = tmp / "data"
    # 用一个哑 socket 占住端口
    dummy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    dummy.bind(("127.0.0.1", 0))
    dummy.listen(5)
    port = dummy.getsockname()[1]
    proc, _ = start_shell(port, data)
    started = time.time()
    try:
        report_path = data / "logs" / "error-report.json"
        ok = wait_file(report_path, timeout=20)
        elapsed = time.time() - started
        check("端口被占用时出现错误页（error-report.json）", ok, f"{elapsed:.1f}s")
        check("不干等 30 秒（≤8s 给结论）", ok and elapsed <= 8.0, f"{elapsed:.1f}s")
        report = read_json(report_path)
        check("报告：标题 = WAMX 无法启动", report.get("title") == "WAMX 无法启动", str(report.get("title")))
        check("报告：摘要含「端口…已被其他程序占用」",
              "占用" in str(report.get("summary", "")) and str(port) in str(report.get("summary", "")),
              str(report.get("summary", ""))[:80])
        check("报告：给出换端口建议（retry_port = 端口+1）", report.get("retry_port") == port + 1,
              str(report.get("retry_port")))
        check("报告：指引含安全软件白名单", any("白名单" in h for h in report.get("hints", [])),
              str(report.get("hints", []))[:120])
        check("报告：日志尾部含端口冲突原因", "其他程序占用" in str(report.get("log_tail", "")),
              str(report.get("log_tail", ""))[:100])
        log = read_text(data / "logs" / "desktop-shell.log")
        check("shell 日志：记录 sidecar 已退出（exit=2）",
              "本地服务启动失败：sidecar 已退出（exit=2）" in log, log.strip().splitlines()[-1][:100] if log.strip() else "")
        check("shell 日志：记录显示错误页（retry_port）", "显示错误页：" in log and "retry_port=Some" in log)
        check("壳保持运行（错误页可交互）", proc.poll() is None)
    finally:
        stop_shell(proc, port)
        dummy.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ── [D] sidecar 启动即崩溃 ────────────────────────────────────────────────
def test_sidecar_crash_at_start() -> None:
    print("[D] sidecar 启动即崩溃：错误页带退出码 + stderr 日志尾部")
    if skip_if_external_running():
        return
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-diag-crash-", dir=str(CACHE)))
    data = tmp / "data"
    fake = tmp / "fake-sidecar.sh"
    fake.write_text(
        "#!/bin/bash\n"
        'echo "fake-sidecar: 模拟 Python import 崩溃" >&2\n'
        'echo "ModuleNotFoundError: No module named \'uvicorn\'" >&2\n'
        "exit 3\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    port = free_port()
    proc, _ = start_shell(port, data, {"WAMX_SIDECAR_BIN": str(fake)})
    started = time.time()
    try:
        report_path = data / "logs" / "error-report.json"
        ok = wait_file(report_path, timeout=20)
        elapsed = time.time() - started
        check("启动崩溃时出现错误页（error-report.json）", ok, f"{elapsed:.1f}s")
        check("不干等 30 秒（≤8s 给结论）", ok and elapsed <= 8.0, f"{elapsed:.1f}s")
        report = read_json(report_path)
        check("报告：摘要含退出码 3", "退出码 3" in str(report.get("summary", "")),
              str(report.get("summary", ""))[:80])
        check("报告：日志尾部捕获 stderr（Traceback/ModuleNotFoundError）",
              "ModuleNotFoundError" in str(report.get("log_tail", "")),
              str(report.get("log_tail", ""))[:120])
        check("报告：仍给出可操作指引", len(report.get("hints", [])) >= 2, str(len(report.get("hints", []))))
        log = read_text(data / "logs" / "desktop-shell.log")
        check("shell 日志：记录 sidecar 已退出（exit=3）",
              "sidecar 已退出（exit=3）" in log, log.strip().splitlines()[-1][:100] if log.strip() else "")
        check("壳保持运行（错误页可交互）", proc.poll() is None)
    finally:
        stop_shell(proc, port)
        shutil.rmtree(tmp, ignore_errors=True)


# ── [E] 运行中 sidecar 崩溃 ───────────────────────────────────────────────
def test_sidecar_crash_runtime() -> None:
    print("[E] 运行中 sidecar 崩溃：错误页 + error-report.json")
    if skip_if_external_running():
        return
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-diag-rt-", dir=str(CACHE)))
    data = tmp / "data"
    port = free_port()
    proc, _ = start_shell(port, data)
    try:
        ready = wait_http(port, 60)
        check("壳启动后本地服务就绪", ready, str(port))
        if not ready:
            return
        # 等壳自身的启动健康检查先通过，再模拟崩溃：
        # 否则可能撞上「启动期 sidecar 退出」分支（报「没有就绪」），
        # 而不是 W1 的「意外退出」监控分支（两者共享 30s 启动窗口，属测试竞态）。
        early_log = data / "logs" / "desktop-shell.log"
        shell_ready = False
        end = time.time() + 10
        while time.time() < end:
            if early_log.is_file() and "健康检查通过" in early_log.read_text(errors="replace"):
                shell_ready = True
                break
            time.sleep(0.1)
        check("壳自身健康检查已通过（再模拟崩溃）", shell_ready,
              "desktop-shell.log 含「健康检查通过」")
        if not shell_ready:
            return
        pid = None
        for _ in range(30):
            try:
                out = subprocess.check_output(
                    ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], text=True
                ).strip()
                if out:
                    pid = int(out.splitlines()[0])
                    break
            except Exception:
                pass
            time.sleep(0.2)
        check("找到 sidecar 监听进程", pid is not None, str(pid))
        if pid is None:
            return
        os.kill(pid, signal.SIGKILL)
        report_path = data / "logs" / "error-report.json"
        ok = wait_file(report_path, timeout=15)
        check("崩溃后出现错误页（error-report.json）", ok)
        report = read_json(report_path)
        check("报告：标题 = WAMX 本地服务已停止", report.get("title") == "WAMX 本地服务已停止",
              str(report.get("title")))
        check("报告：摘要含「本地服务意外退出」", "本地服务意外退出" in str(report.get("summary", "")),
              str(report.get("summary", ""))[:80])
        check("报告：日志尾部非空", bool(str(report.get("log_tail", "")).strip()))
        check("壳保持运行（可点重启）", proc.poll() is None)
        log = read_text(data / "logs" / "desktop-shell.log")
        check("shell 日志：记录意外退出 + 显示错误页",
              "本地服务意外退出" in log and "（显示错误页）" in log)
    finally:
        stop_shell(proc, port)
        shutil.rmtree(tmp, ignore_errors=True)


# ── [H] 退出链路（先隐窗 + 后台清理 + 毫秒日志）────────────────────────────
def test_quit_path() -> None:
    print("[H] 退出链路：先隐藏窗口 → 后台清理 sidecar → 退出（毫秒日志）")
    if not find_tauri_bin():
        print("  SKIP 未找到 Tauri 壳二进制")
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-diag-quit-", dir=str(CACHE)))
    data = tmp / "data"
    port = free_port()
    started = time.time()
    proc, _ = start_shell(port, data, {"WAMX_CLOSE_PROBE": "1"})
    try:
        code = proc.wait(timeout=60)
        elapsed = time.time() - started
        check("CLOSE-PROBE 场景正常退出（exit=0）", code == 0, f"exit={code}")
        log = read_text(data / "logs" / "desktop-shell.log")
        check("日志进入关窗处理（CloseRequested）", "关闭请求（CloseRequested）：先隐藏窗口" in log)
        check("先隐藏窗口再清理（不再主线程同步杀进程）",
              "退出：窗口已隐藏、窗口状态已保存" in log)
        check("毫秒级时间戳（t=秒.毫秒）", re.search(r"t=\d+\.\d{3} \[shell\]", log) is not None,
              (re.search(r"t=\d+\.\d{3}", log).group(0) if re.search(r"t=\d+\.\d{3}", log) else "no ts"))
        # hide + 保存状态耗时应远小于 1s（实测 Mac 约 30ms）
        m = re.search(r"窗口已隐藏、窗口状态已保存（(\d+)ms）", log)
        hide_ms = int(m.group(1)) if m else -1
        check("隐藏窗口+保存状态 ≤ 300ms（用户视角立即关闭）", 0 <= hide_ms <= 300, f"{hide_ms}ms")
        m2 = re.search(r"sidecar 清理完成（(\d+)ms）", log)
        kill_ms = int(m2.group(1)) if m2 else -1
        check("sidecar 清理 ≤ 2000ms（Mac SIGTERM 路径；Windows Job Object 更快）",
              0 <= kill_ms <= 2000, f"{kill_ms}ms")
        check("退出日志包含「退出应用」", "退出：sidecar 清理完成" in log)
        check("退出后端口释放、无 sidecar 残留", not port_open(port), f"port={port}")
        check("退出耗时在合理范围（≤ 10s）", elapsed <= 10.0, f"{elapsed:.2f}s")
    finally:
        stop_shell(proc, port)
        shutil.rmtree(tmp, ignore_errors=True)


# ── [F] 错误页渲染（Playwright + 从 diagnostics.rs 提取真实 JS）─────────────
def extract_error_page_js() -> str:
    src = (ROOT / "desktop" / "tauri" / "src-tauri" / "src" / "diagnostics.rs").read_text(encoding="utf-8")
    m = re.search(r'const ERROR_PAGE_JS: &str = r#"(.*?)"#;', src, re.S)
    if not m:
        return ""
    return m.group(1)


def test_error_page_render() -> None:
    print("[F] 错误页渲染（真实 ERROR_PAGE_JS + 注入恶意日志验证转义）")
    js = extract_error_page_js()
    check("能从 diagnostics.rs 提取 ERROR_PAGE_JS", bool(js), f"{len(js)} 字符")
    if not js:
        return
    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    payload = {
        "title": "WAMX 无法启动",
        "summary": "本地服务启动失败：端口 8765 已被其他程序占用。",
        "detail": "detail 行",
        "hints": ["指引一：关闭占用端口的程序", "指引二：把安装目录加入白名单"],
        "log_tail": "第 1 行\n<script>window.__XSS__ = 1;</script>\n<img src=x onerror=\"window.__XSS__ = 2\">",
        "log_file": "/tmp/wamx-logs",
        "retry_port": 8766,
    }
    init = """
      window.__WAMX_CALLS__ = [];
      window.__TAURI__ = { core: { invoke: function (cmd, args) {
        window.__WAMX_CALLS__.push({ cmd: cmd, args: args || null });
        return Promise.resolve(null);
      } } };
    """
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1366, "height": 800}, device_scale_factor=2)
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(init)
        page.goto("about:blank")
        page.evaluate("(payload) => { window.__PAYLOAD__ = payload; }", payload)
        page.evaluate("() => { window.__WAMX_ERR_JS__ = " + json.dumps(js) + "; }")
        page.evaluate("() => { new Function(window.__WAMX_ERR_JS__.replace('__PAYLOAD__', JSON.stringify(window.__PAYLOAD__)))(); }")
        page.wait_for_timeout(400)

        check("错误页标题渲染", page.locator(".wrap h2").inner_text().strip() == "WAMX 无法启动",
              page.locator(".wrap h2").inner_text().strip())
        check("摘要渲染（含端口）", "8765" in page.locator(".sum").inner_text())
        check("指引列表渲染 2 条", page.locator("ol li").count() == 2, str(page.locator("ol li").count()))
        check("日志尾部渲染在 pre 里", page.locator("pre").count() == 1)
        # 日志尾部默认折叠在 <details> 里（页面更干净），点开后再断言内容
        page.locator("details summary").first.click()
        page.wait_for_timeout(200)
        pre_text = page.locator("pre").inner_text()
        check("日志尾部内容完整", "第 1 行" in pre_text and "ModuleNotFoundError" not in pre_text)
        check("HTML 转义：日志里的 <script> 不被执行/不渲染成标签",
              page.evaluate("() => window.__XSS__") is None
              and page.locator("pre script").count() == 0
              and page.locator("pre img").count() == 0)
        check("日志目录提示渲染", "/tmp/wamx-logs" in page.locator(".path").inner_text())
        for btn, label in [
            ("#wamx-restart", "重启应用"),
            ("#wamx-open-logs", "打开日志文件夹"),
            ("#wamx-retry-port", "换端口重试（retry_port 存在时）"),
            ("#wamx-quit", "关闭应用"),
        ]:
            check(f"按钮存在：{label}", page.locator(btn).count() == 1)
        page.locator("#wamx-restart").click()
        page.locator("#wamx-open-logs").click()
        page.locator("#wamx-retry-port").click()
        page.locator("#wamx-quit").click()
        page.wait_for_timeout(300)
        calls = page.evaluate("() => window.__WAMX_CALLS__ || []")
        cmds = [c.get("cmd") for c in calls]
        check("点重启 → 调 restart_app", "restart_app" in cmds, str(cmds))
        check("点打开日志 → 调 open_logs_dir", "open_logs_dir" in cmds, str(cmds))
        check("点换端口 → 调 restart_app_with_port(8766)",
              any(c.get("cmd") == "restart_app_with_port" and (c.get("args") or {}).get("port") == 8766
                  for c in calls), str(calls)[:160])
        check("点关闭 → 调 quit_app", "quit_app" in cmds, str(cmds))
        check("错误页无 console/pageerror", not errors, str(errors)[:160])
        page.screenshot(path=str(SHOTS / "error-page.png"))
        browser.close()
    check("错误页截图已生成", (SHOTS / "error-page.png").is_file(), str(SHOTS / "error-page.png"))


# ── [G] 源码 / ACL 守卫 ───────────────────────────────────────────────────
def test_source_guards() -> None:
    print("[G] 源码 / ACL 守卫")
    root = ROOT / "desktop" / "tauri" / "src-tauri"
    main_src = (root / "src" / "main.rs").read_text(encoding="utf-8")
    diag = (root / "src" / "diagnostics.rs").read_text(encoding="utf-8")
    build_rs = (root / "build.rs").read_text(encoding="utf-8")
    caps = (root / "capabilities" / "default.json").read_text(encoding="utf-8")
    check("main.rs 声明 diagnostics 模块", "mod diagnostics;" in main_src)
    check("错误页 JS 含 esc() 转义", "function esc(" in diag)
    check("错误页落盘 error-report.json", "error-report.json" in diag)
    for cmd in ("restart_app_with_port", "open_logs_dir", "quit_app"):
        check(f"invoke_handler 注册 {cmd}", f"{cmd}," in main_src or f"{cmd}\n" in main_src)
        check(f"build.rs 声明 {cmd}", cmd in build_rs)
        perm = "allow-" + cmd.replace("_", "-")
        check(f"capabilities 放行 {perm}", perm in caps)
    check("壳日志统一走 log_shell/shell_log（不再只 eprintln）",
          "fn shell_log(" in main_src and "shell_log(" in main_src)
    check("启动期 sidecar 退出即给结论（take_sidecar_exit）", "fn take_sidecar_exit" in main_src)
    check("崩溃监控在服务就绪后才启动", "服务就绪后才启动崩溃监控" in main_src)


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    test_loop_policy()
    test_normal_startup_logs()
    test_port_occupied()
    test_sidecar_crash_at_start()
    test_sidecar_crash_runtime()
    test_quit_path()
    test_error_page_render()
    test_source_guards()
    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
