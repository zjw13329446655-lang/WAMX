"""v0.9.2 · Margin 激活码 / 试用期 · UI 与纯函数验收（fake bridge，不联网）。

覆盖 vendor/margin-license/references/testing.md 第 1 节：
  [A] 纯函数：激活码格式化/光标、剩余时间换算、文案映射
  [B] 壳桥：浏览器开发版 dev 直通、__WAMX_LICENSE_FAKE__ 假实现注入
  [C] 启动门禁 / 激活页（后续步骤补齐）
  [D] 试用提示 / 浮层 / 运行中到期（后续步骤补齐）

用法：.venv/bin/python work/audit/verify_license_ui.py
测试库建在 work/.cache/license-ui/，临时端口 + 临时库，不碰真实 library / 8765。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "license-ui"
BACKEND = ROOT / "backend"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

SERVER_BOOT = r"""
import os, sys, uvicorn
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_server() -> subprocess.Popen:
    lib = CACHE / "library"
    out = CACHE / "output"
    lib.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    port = free_port()
    global BASE
    BASE = f"http://127.0.0.1:{port}"
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_OUTPUT_DIR=str(out),
               QCMIX_BACKEND=str(BACKEND), QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    for _ in range(100):
        try:
            with urllib.request.urlopen(f"{BASE}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("测试服务启动失败")


def watch(page, tag: str) -> None:
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" and "Failed to load resource" not in m.text else None)


def wait_splash(page) -> None:
    for _ in range(60):
        if page.evaluate("() => { const s = document.querySelector('#splash');"
                         " return !s || getComputedStyle(s).display === 'none'"
                         " || getComputedStyle(s).opacity === '0'; }"):
            return
        time.sleep(0.1)


GATE_OBSERVER = r"""
window.__licenseGateSeen = false;
document.addEventListener("DOMContentLoaded", function () {
  try {
    new MutationObserver(function () {
      if (document.querySelector(".license-gate")) window.__licenseGateSeen = true;
    }).observe(document.documentElement, { childList: true, subtree: true });
  } catch (e) {}
});
window.__openedUrls = [];
window.open = function (u) { window.__openedUrls.push(String(u)); return null; };
"""


def open_page(browser, fake: dict | None = None, width: int = 1366, height: int = 800,
              init_script: str | None = None):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(GATE_OBSERVER)
    if init_script is not None:
        ctx.add_init_script(init_script)
    elif fake is not None:
        ctx.add_init_script("window.__WAMX_LICENSE_FAKE__ = " + json.dumps(fake, ensure_ascii=False) + ";")
    page = ctx.new_page()
    watch(page, "license")
    page.goto(BASE + "/", wait_until="domcontentloaded")
    page.wait_for_function("() => !!window.WAMX_License", timeout=10000)
    return ctx, page


def fake_script(status=None, meta=None, activate=None, status_raw: str | None = None) -> str:
    """构造注入脚本；activate/status_raw 是 JS 表达式（支持函数/延时 Promise/动态 now）。"""
    st = status_raw if status_raw is not None else json.dumps(
        status if status is not None else {"status": "unlicensed", "reason": "no_code"},
        ensure_ascii=False)
    mt = json.dumps(meta if meta is not None else {"device_name": "测试电脑", "trial_days": 1,
                                                  "last_code": None, "checks_online": False}, ensure_ascii=False)
    act = activate if activate is not None else "{ ok: true, seats: 3, failure: null, manage_url: null }"
    return ("window.__licenseActivateCalls = 0;"
            "window.__WAMX_LICENSE_FAKE__ = {"
            f" status: {st}, meta: {mt},"
            f" activate: function (code) {{ window.__licenseActivateCalls++; window.__lastActivateCode = String(code);"
            f" return Promise.resolve({act}); }}"
            "};")


def wait_gate(page, timeout: int = 5000) -> None:
    page.wait_for_selector(".license-gate .license-card", state="visible", timeout=timeout)


def wait_app(page, timeout: int = 8000) -> None:
    page.wait_for_selector(".app-shell", state="visible", timeout=timeout)


def js(page, expr):
    return page.evaluate(expr)


# ── [A] 纯函数 ────────────────────────────────────────────────────────────
def test_pure(page) -> None:
    print("[A] 纯函数：激活码 / 剩余时间 / 文案")
    cases = [
        ("abcde fghjk-mnpqr stvwx", "ABCDEFGHJKMNPQRSTVWX"),
        ("abcd efgh jkmn pqrs tvwx", "ABCDEFGHJKMNPQRSTVWX"),
        ("iIlLoO1234", "1111001234"),
        ("  abcd  ", "ABCD"),
        ("ABCDE-FGHJK-MNPQR-STVWX-XXXXX", "ABCDEFGHJKMNPQRSTVWX"),  # 超过 20 位截断
        ("", ""),
    ]
    for raw, want in cases:
        got = js(page, f"() => window.WAMX_License.normalizeCode({json.dumps(raw)})")
        check(f"normalizeCode({raw!r})", got == want, f"{got!r}")

    check("formatCode 分组", js(page, "() => window.WAMX_License.formatCode('abcdefghjkmnpqrstvwx')") ==
          "ABCDE-FGHJK-MNPQR-STVWX")
    check("formatCode 不满 20 位", js(page, "() => window.WAMX_License.formatCode('abc')") == "ABC")
    check("codeComplete true", js(page, "() => window.WAMX_License.codeComplete('abcde-fghjk-mnpqr-stvwx')") is True)
    check("codeComplete false", js(page, "() => window.WAMX_License.codeComplete('abcde')") is False)

    caret_cases = [
        ("abcde", 5, "ABCDE", 5),
        ("abcde f", 7, "ABCDE-F", 7),
        ("abcde-", 6, "ABCDE", 5),
        ("i1o", 3, "110", 3),
        ("abcd efgh jkmn pqrs tvw", 23, "ABCDE-FGHJK-MNPQR-STVW", 22),
    ]
    for raw, caret, want_value, want_caret in caret_cases:
        got = js(page, f"() => window.WAMX_License.formatCodeWithCaret({json.dumps(raw)}, {caret})")
        check(f"formatCodeWithCaret({raw!r}, {caret})",
              got == {"value": want_value, "caret": want_caret}, json.dumps(got, ensure_ascii=False))

    trial_cases = [
        (0, 0, 1, "ended", "试用已结束", True),
        (100, 100, 1, "ended", "试用已结束", True),
        (100, 100 + 3599, 1, "under-hour", "剩不到 1 小时", True),
        (0, 3600, 1, "hours", "剩 1 小时", True),
        (0, 3601, 1, "hours", "剩 2 小时", True),
        (0, 86400, 1, "hours", "剩 24 小时", True),
        (0, 86401, 2, "days", "剩 2 天", False),
        (0, 2 * 86400, 2, "days", "剩 2 天", False),
    ]
    for now, ends, days, kind, text, warn in trial_cases:
        got = js(page, f"() => window.WAMX_License.trialLeft({now}, {ends}, {days})")
        ok = got and got.get("kind") == kind and got.get("text") == text and got.get("warn") == warn
        check(f"trialLeft({now}, {ends}, {days}) = {text}", ok, json.dumps(got, ensure_ascii=False))

    ratio = js(page, "() => window.WAMX_License.trialLeft(0, 43200, 1).ratio")
    check("trialLeft 比例 = 0.5", abs(ratio - 0.5) < 0.001, str(ratio))
    check("trialLeft 比例夹到 1", js(page, "() => window.WAMX_License.trialLeft(0, 999999999, 1).ratio") == 1.0)
    check("trialLeft trial_days=0 按 1 天", abs(js(page, "() => window.WAMX_License.trialLeft(0, 43200, 0).ratio") - 0.5) < 0.001)

    ts = 1795858535
    want_time = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    got_time = js(page, f"() => window.WAMX_License.formatEndTime({ts})")
    check("formatEndTime 本地时间", got_time == want_time, f"{got_time} vs {want_time}")

    reasons = {
        "no_code": "",
        "invalid_code": "激活码无效，请检查后重新输入。",
        "revoked": "这个激活码已失效。",
        "removed": "这台电脑已被移出设备列表，请重新激活。",
        "needs_online": "已超过一年没有联网校验，请联网后重试。",
        "trial_ended": "试用期已结束，请输入激活码。",
        "unavailable": "无法校验授权，请联系软件开发方。",
    }
    for reason, want in reasons.items():
        got = js(page, f"() => window.WAMX_License.reasonText({json.dumps(reason)})")
        check(f"reasonText({reason})", got == want, got)
    check("reasonText 未知原因 = 空", js(page, "() => window.WAMX_License.reasonText('???')") == "")
    check("trial_ended 用警示色", js(page, "() => window.WAMX_License.reasonWarn('trial_ended')") is True)
    check("no_code 不用警示色", js(page, "() => window.WAMX_License.reasonWarn('no_code')") is False)

    fails = {
        "invalid_code": "激活码无效，请检查后重新输入。",
        "revoked": "这个激活码已失效。",
        "seats_full": "这个激活码的席位已用完。",
        "rate_limited": "尝试太频繁，请稍后再试。",
        "unreachable": "连不上授权服务，请检查网络后重试。",
    }
    for failure, want in fails.items():
        got = js(page, f"() => window.WAMX_License.activateFailureText({json.dumps(failure)})")
        check(f"activateFailureText({failure})", got == want, got)
    check("activateFailureText 未知 = 连不上", js(page, "() => window.WAMX_License.activateFailureText('x')")
          == fails["unreachable"])
    check("SHOP_URL 指向 wamx 购买页",
          js(page, "() => window.WAMX_License.SHOP_URL") ==
          "https://margin.rightkey.studio/shop/wamx")


# ── [B] 壳桥 ──────────────────────────────────────────────────────────────
def test_bridge(browser) -> None:
    print("[B] 壳桥：浏览器 dev 直通 / fake 注入")
    ctx, page = open_page(browser)
    check("浏览器开发版 mode=dev（不门禁）", js(page, "() => window.WAMX_License.bridge().mode") == "dev")
    st = js(page, "() => window.WAMX_License.bridge().status()")
    check("dev 直通：status=licensed", st and st.get("status") == "licensed", json.dumps(st, ensure_ascii=False))
    meta = js(page, "() => window.WAMX_License.bridge().meta()")
    check("dev meta：trial_days=1", meta and meta.get("trial_days") == 1 and meta.get("checks_online") is False,
          json.dumps(meta, ensure_ascii=False))
    ctx.close()

    fake = {
        "status": {"status": "unlicensed", "reason": "invalid_code", "ends_at": None, "detail": None},
        "meta": {"device_name": "假设备", "trial_days": 1, "last_code": "ABCDE-FGHJK-MNPQR-STVWX",
                 "checks_online": True},
        "activate": {"ok": True, "seats": 3, "failure": None, "manage_url": None},
    }
    ctx, page = open_page(browser, fake=fake)
    check("fake 注入 mode=fake", js(page, "() => window.WAMX_License.bridge().mode") == "fake")
    st = js(page, "() => window.WAMX_License.bridge().status()")
    check("fake status 生效", st and st.get("reason") == "invalid_code", json.dumps(st, ensure_ascii=False))
    meta = js(page, "() => window.WAMX_License.bridge().meta()")
    check("fake meta 生效", meta and meta.get("device_name") == "假设备" and meta.get("last_code"),
          json.dumps(meta, ensure_ascii=False))
    act = js(page, "() => window.WAMX_License.bridge().activate('abcde-fghjk-mnpqr-stvwx')")
    check("fake activate 生效", act and act.get("ok") is True and act.get("seats") == 3,
          json.dumps(act, ensure_ascii=False))
    ctx.close()


# ── [C] 启动门禁 / 激活页（fake bridge，不联网）────────────────────────────
def test_gate(browser) -> None:
    print("[C] 启动门禁 / 激活页（fake bridge）")
    GOOD_META = {"device_name": "测试电脑", "trial_days": 1,
                 "last_code": "ABCDE-FGHJK-MNPQR-STVWX", "checks_online": True}

    # 1) 已授权启动：直接进主界面，激活页一帧都不出现
    ctx, page = open_page(browser, init_script=fake_script(status={"status": "licensed"}))
    wait_app(page)
    check("已授权：直接进主界面", page.locator(".app-shell").count() == 1)
    check("已授权：激活页一帧都没出现", page.evaluate("() => window.__licenseGateSeen") is False)
    ctx.close()

    # 2) 没码、读不到机器 ID：立刻显示激活页
    ctx, page = open_page(browser, init_script=fake_script(
        status={"status": "unlicensed", "reason": "no_code"},
        meta={"device_name": "测试电脑", "trial_days": 1, "last_code": None, "checks_online": False}))
    t0 = time.time()
    wait_gate(page)
    cost = time.time() - t0
    check("没码：立刻显示激活页（<1.5s）", cost < 1.5, f"{cost:.2f}s")
    check("没码：不显示错误文案", page.locator(".license-err").inner_text().strip() == "")
    check("激活页：产品名", "WAMX 需要激活" in page.locator(".license-title").inner_text())
    check("激活页：简介", "本地千川素材自动混剪" in page.locator(".license-sub").inner_text())
    check("激活页：购买入口", "前往 Margin 购买" in page.locator(".license-foot").inner_text())
    check("激活页：本机名", "测试电脑" in page.locator(".license-device").inner_text())
    check("门禁时主界面不渲染", page.locator(".app-shell").count() == 0)
    ctx.close()

    # 3) 输入框格式化 + 按钮可用性
    ctx, page = open_page(browser, init_script=fake_script())
    wait_gate(page)
    inp = page.locator(".license-code")
    btn = page.locator(".license-submit")
    inp.fill("abcde")
    check("输入 5 位自动大写", inp.input_value() == "ABCDE", inp.input_value())
    check("不足 20 位按钮不可点", btn.is_disabled())
    inp.fill("abcde fghjk-mnpqr stvwx")
    check("粘贴小写+空格也能识别", inp.input_value() == "ABCDE-FGHJK-MNPQR-STVWX", inp.input_value())
    check("满 20 位按钮可点", not btn.is_disabled())
    inp.fill("iIlLoO2345")
    check("I/L→1、O→0", inp.input_value() == "11110-02345", inp.input_value())
    ctx.close()

    # 4) 激活成功：显示席位数 → 约 1 秒后进主界面
    ctx, page = open_page(browser, init_script=fake_script(activate="{ ok: true, seats: 5, failure: null, manage_url: null }"))
    wait_gate(page)
    page.locator(".license-code").fill("abcde-fghjk-mnpqr-stvwx")
    page.locator(".license-submit").click()
    page.wait_for_selector(".license-done", timeout=3000)
    done_text = page.locator(".license-done").inner_text()
    check("激活成功：显示已激活", "已激活" in done_text, done_text)
    check("激活成功：显示席位数", "5 个席位" in done_text, done_text)
    wait_app(page)
    check("激活成功：约 1 秒后进主界面", page.locator(".app-shell").count() == 1)
    check("激活成功：激活页消失", page.locator(".license-gate").count() == 0)
    ctx.close()

    # 5) 每种启动原因：文案 + 预填上次的码
    reasons = {
        "invalid_code": "激活码无效",
        "revoked": "这个激活码已失效",
        "removed": "这台电脑已被移出设备列表",
        "needs_online": "已超过一年没有联网校验",
        "trial_ended": "试用期已结束",
        "unavailable": "无法校验授权",
    }
    for reason, text in reasons.items():
        ctx, page = open_page(browser, init_script=fake_script(
            status={"status": "unlicensed", "reason": reason, "detail": "配置错误示例"},
            meta=GOOD_META))
        wait_gate(page)
        err = page.locator(".license-err").inner_text().strip()
        check(f"原因 {reason}：显示对应文案", text in err, err)
        check(f"原因 {reason}：预填上次的码",
              page.locator(".license-code").input_value() == "ABCDE-FGHJK-MNPQR-STVWX",
              page.locator(".license-code").input_value())
        if reason == "trial_ended":
            check("原因 trial_ended：警示态", "warn" in (page.locator(".license-err").get_attribute("class") or ""),
                  page.locator(".license-err").get_attribute("class") or "")
        ctx.close()

    # 6) 配置损坏（Unavailable）：不能提交激活
    ctx, page = open_page(browser, init_script=fake_script(
        status={"status": "unlicensed", "reason": "unavailable", "detail": "公钥无效"},
        meta=GOOD_META))
    wait_gate(page)
    check("unavailable：输入框禁用", page.locator(".license-code").is_disabled())
    check("unavailable：激活按钮禁用", page.locator(".license-submit").is_disabled())
    ctx.close()

    # 7) 激活失败的各种提示
    fails = [
        ("invalid_code", "激活码无效", None),
        ("rate_limited", "尝试太频繁", None),
        ("unreachable", "连不上授权服务", None),
        ("seats_full", "席位已用完", "https://margin.rightkey.studio/manage/abc"),
    ]
    for failure, text, manage in fails:
        act = "{ ok: false, seats: null, failure: %s, manage_url: %s }" % (
            json.dumps(failure), json.dumps(manage) if manage else "null")
        ctx, page = open_page(browser, init_script=fake_script(activate=act))
        wait_gate(page)
        page.locator(".license-code").fill("abcde-fghjk-mnpqr-stvwx")
        page.locator(".license-submit").click()
        page.wait_for_function("() => document.querySelector('.license-err').innerText.trim().length > 0", timeout=3000)
        err = page.locator(".license-err").inner_text().strip()
        check(f"激活失败 {failure}：文案", text in err, err)
        if manage:
            check("席位已满：带「管理设备」入口", "管理设备" in err, err)
            page.locator(".license-err .link-btn").click()
            opened = page.evaluate("() => window.__openedUrls")
            check("管理设备：打开服务端给的 manage_url", manage in opened, json.dumps(opened, ensure_ascii=False))
        ctx.close()

    # 8) 激活进行中不能重复提交
    slow_activate = ("new Promise(function (resolve) { setTimeout(function () {"
                     " resolve({ ok: true, seats: 2, failure: null, manage_url: null }); }, 500); })")
    ctx, page = open_page(browser, init_script=fake_script(activate=slow_activate))
    wait_gate(page)
    page.locator(".license-code").fill("abcde-fghjk-mnpqr-stvwx")
    page.locator(".license-submit").click()
    page.wait_for_timeout(120)
    check("激活中：按钮禁用", page.locator(".license-submit").is_disabled())
    check("激活中：显示进行中文案", "正在激活" in page.locator(".license-submit").inner_text())
    page.locator(".license-submit").click(force=True)
    page.wait_for_timeout(700)
    check("激活中：重复点击只调用一次", page.evaluate("() => window.__licenseActivateCalls") == 1,
          page.evaluate("() => window.__licenseActivateCalls"))
    ctx.close()

    # 9) 1024 窄窗：不横向滚动、文字不截断
    ctx, page = open_page(browser, width=1024, height=700, init_script=fake_script(
        status={"status": "unlicensed", "reason": "trial_ended"}, meta=GOOD_META))
    wait_gate(page)
    check("1024：无横向滚动", page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"))
    check("1024：说明文字不截断", page.evaluate(
        "() => Array.from(document.querySelectorAll('.license-notes li,.license-sub,.license-foot')).every("
        "el => el.scrollWidth <= el.clientWidth + 1)"))
    ctx.close()

    # 10) 门禁拦截业务快捷键、Esc 不关闭
    ctx, page = open_page(browser, init_script=fake_script(
        status={"status": "unlicensed", "reason": "no_code"},
        meta={"device_name": "测试电脑", "trial_days": 1, "last_code": None, "checks_online": False}))
    wait_gate(page)
    page.keyboard.press("Escape")
    page.keyboard.press("/")
    page.keyboard.press("?")
    page.wait_for_timeout(200)
    check("门禁：Esc 不关闭激活页", page.locator(".license-gate").count() == 1)
    check("门禁：业务快捷键不生效（无主界面）", page.locator(".app-shell").count() == 0)
    check("门禁：焦点在激活码输入框", page.evaluate("() => document.activeElement && document.activeElement.classList.contains('license-code')"))
    ctx.close()


# ── [D] 试用提示 / 浮层 / 运行中到期 ──────────────────────────────────────
def now_js(offset: int) -> str:
    """JS 表达式：当前时间 + offset 秒（用于 trial ends_at）。"""
    return "Math.floor(Date.now() / 1000) + %d" % offset


def trial_status(offset: int) -> str:
    return "{ status: 'trial', ends_at: " + now_js(offset) + ", reason: null, detail: null }"


def test_trial(browser) -> None:
    print("[D] 试用提示 / 浮层 / 运行中到期（fake bridge）")
    META = {"device_name": "测试电脑", "trial_days": 1,
            "last_code": None, "checks_online": True}

    # 10) 试用启动：直接进主界面，提示带剩余时间
    ctx, page = open_page(browser, init_script=fake_script(status_raw=trial_status(23 * 3600), meta=META))
    wait_app(page)
    check("试用启动：直接进主界面", page.locator(".app-shell").count() == 1)
    check("试用启动：不显示门禁", page.locator(".license-gate").count() == 0)
    pill = page.locator(".trial-pill")
    check("试用提示：常驻胶囊", pill.is_visible())
    check("试用提示：剩 23 小时", "剩 23 小时" in pill.inner_text(), pill.inner_text())
    check("试用提示：最后 24 小时用警示态", "warn" in (pill.get_attribute("class") or ""),
          pill.get_attribute("class") or "")
    check("试用提示：可读 aria/标题", "点击输入激活码" in (pill.get_attribute("aria-label") or ""),
          pill.get_attribute("aria-label") or "")
    check("试用提示：窄于 24 小时不占整行", page.evaluate(
        "() => { const p = document.querySelector('.trial-pill');"
        " const head = document.querySelector('.side-head');"
        " return p && head && p.getBoundingClientRect().height <= 32; }"))

    # 12) 浮层：打开显示试用状态与到期时间；Esc / 关闭按钮 / 点外都能关；键盘不漏到主界面
    pill.click()
    page.wait_for_selector(".license-modal .license-card", state="visible", timeout=3000)
    # 试用截止时间在页面初始化时已确定。打开浮层后重新取时可能跨到下一分钟。
    end_text = page.evaluate("() => window.WAMX_License.formatEndTime(window.__WAMX_LICENSE_FAKE__.status.ends_at)")
    check("浮层：打开", page.locator(".license-modal").count() == 1)
    check("浮层：显示试用状态", "试用中" in page.locator(".license-sub").first.inner_text(),
          page.locator(".license-sub").first.inner_text())
    check("浮层：显示到期时间", end_text and end_text in page.locator(".license-sub").first.inner_text(),
          f"{end_text} / {page.locator('.license-sub').first.inner_text()}")
    check("浮层：自动聚焦输入框", page.evaluate(
        "() => document.activeElement && document.activeElement.classList.contains('license-code')"))
    check("浮层：主界面 inert（不接收输入）", page.evaluate(
        "() => document.querySelector('.app-shell').inert === true"))
    page.keyboard.press("/")
    page.keyboard.press("?")
    page.wait_for_timeout(120)
    check("浮层：业务快捷键不漏到主界面", page.evaluate(
        "() => document.activeElement && document.activeElement.classList.contains('license-code')"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check("浮层：Esc 关闭", page.locator(".license-modal").count() == 0)
    pill.click()
    page.wait_for_selector(".license-modal", state="visible", timeout=3000)
    page.mouse.click(8, 8)  # 点浮层外
    page.wait_for_timeout(150)
    check("浮层：点浮层外关闭", page.locator(".license-modal").count() == 0)
    pill.click()
    page.wait_for_selector(".license-modal", state="visible", timeout=3000)
    page.locator(".license-close").click()
    page.wait_for_timeout(150)
    check("浮层：关闭按钮关闭", page.locator(".license-modal").count() == 0)
    ctx.close()

    # 11) 剩余时间换算（UI 胶囊）：天 / 小时 / 不到 1 小时 / 已结束
    cases = [
        (2 * 86400, "剩 2 天", False),
        (5 * 3600, "剩 5 小时", True),
        (1800, "剩不到 1 小时", True),
        (-60, "试用已结束", True),
    ]
    for offset, want, warn in cases:
        ctx, page = open_page(browser, init_script=fake_script(status_raw=trial_status(offset), meta=META))
        wait_app(page)
        text = page.locator(".trial-pill").inner_text()
        check(f"试用剩余时间 {want}", want in text, text)
        cls = page.locator(".trial-pill").get_attribute("class") or ""
        check(f"试用剩余时间 {want}：警示态={warn}", ("warn" in cls) == warn, cls)
        ctx.close()

    # 14) 运行中到期：只把提示变「试用已结束」，不弹出关不掉的激活页
    ctx, page = open_page(browser, init_script=fake_script(status_raw=trial_status(-60), meta=META))
    wait_app(page)
    check("运行中到期：不弹门禁", page.locator(".license-gate").count() == 0)
    check("运行中到期：主界面仍可用", page.locator(".app-shell").count() == 1)
    pill = page.locator(".trial-pill")
    check("运行中到期：提示变「试用已结束」", "试用已结束" in pill.inner_text(), pill.inner_text())
    check("运行中到期：实心警示态", "ended" in (pill.get_attribute("class") or ""), pill.get_attribute("class") or "")
    pill.click()
    page.wait_for_selector(".license-modal", state="visible", timeout=3000)
    check("运行中到期：点提示打开激活浮层", "试用已结束" in page.locator(".license-sub").first.inner_text())
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check("运行中到期：浮层可关", page.locator(".license-modal").count() == 0)
    ctx.close()

    # 13) 浮层里激活成功：浮层收起、试用提示消失、主界面不受影响
    ctx, page = open_page(browser, init_script=fake_script(status_raw=trial_status(23 * 3600), meta=META,
                                                           activate="{ ok: true, seats: 2, failure: null, manage_url: null }"))
    wait_app(page)
    page.locator(".trial-pill").click()
    page.wait_for_selector(".license-modal", state="visible", timeout=3000)
    page.locator(".license-code").fill("abcde-fghjk-mnpqr-stvwx")
    page.locator(".license-submit").click()
    page.wait_for_selector(".license-done", timeout=3000)
    check("浮层激活成功：显示席位数", "2 个席位" in page.locator(".license-done").inner_text(),
          page.locator(".license-done").inner_text())
    page.wait_for_timeout(1300)
    check("浮层激活成功：浮层收起", page.locator(".license-modal").count() == 0)
    check("浮层激活成功：试用提示消失", page.locator(".trial-pill").count() == 0)
    check("浮层激活成功：主界面仍在", page.locator(".app-shell").count() == 1)
    ctx.close()

    # 浮层激活进行中不能关（Esc/点外）
    slow = ("new Promise(function (resolve) { setTimeout(function () {"
            " resolve({ ok: true, seats: 2, failure: null, manage_url: null }); }, 600); })")
    ctx, page = open_page(browser, init_script=fake_script(status_raw=trial_status(23 * 3600), meta=META,
                                                           activate=slow))
    wait_app(page)
    page.locator(".trial-pill").click()
    page.wait_for_selector(".license-modal", state="visible", timeout=3000)
    page.locator(".license-code").fill("abcde-fghjk-mnpqr-stvwx")
    page.locator(".license-submit").click()
    page.wait_for_timeout(120)
    page.keyboard.press("Escape")
    page.mouse.click(8, 8)
    page.wait_for_timeout(150)
    check("浮层激活中：Esc/点外都不能关", page.locator(".license-modal").count() == 1)
    page.wait_for_timeout(1400)
    check("浮层激活中：完成后自动收起", page.locator(".license-modal").count() == 0)
    ctx.close()


def main() -> int:
    global CACHE
    shutil.rmtree(CACHE, ignore_errors=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    server = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx, page = open_page(browser)
            wait_splash(page)
            test_pure(page)
            ctx.close()
            test_bridge(browser)
            test_gate(browser)
            test_trial(browser)
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    if ERRORS:
        print("console/pageerror：")
        for e in ERRORS:
            print(" ", e)
    sys.exit(0 if passed == total and not ERRORS else 1)


if __name__ == "__main__":
    main()
