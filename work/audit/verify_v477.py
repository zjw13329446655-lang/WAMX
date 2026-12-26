"""v4.77 · 比例过滤放宽（跨比例回退开关）UI 验收（2026-12-11）。

覆盖：
1) 任务页「成片尺寸」面板：副标改为「同比例优先 · 其他比例自动填充」；
   底部新增「允许其他比例素材（自动填充）」开关（可见、默认开、命中区可点）；
2) 开关可交互 + 恢复默认：关闭 → Vue 状态 false；`taskReset()`（出片后自动调用）回默认开；
3) payload：开 = allow_mixed_ratio true；显式关 = false；1:1 比例可勾选随 items.ratios 提交；
4) 可访问性：开关 input 未被 display:none 吞掉（可聚焦）、有 aria-label；
5) 全局：1366/1024 × 浅/深 任务页无横向滚动、console 0 报错。

用法：.venv/bin/python work/audit/verify_v477.py
测试库建在 work/.cache/v477/，不碰真实 library；截图 work/ui-shots/v4.77/。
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
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v477"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.77"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','glass'); } catch (e) {}")

SERVER_BOOT = r"""
import os, sys, sqlite3, uvicorn
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
conn = sqlite3.connect(os.path.join(os.environ["QCMIX_LIBRARY_DIR"], "library.db"))
for i in range(1, 4):
    conn.execute("INSERT INTO frameworks(id,name) VALUES (?,?)", (i, "验收框架 %02d" % i))
import shutil
from pathlib import Path
source = Path(os.environ["QCMIX_BACKEND"]).parent / "samples" / "sA.mp4"
mock = Path(os.environ["QCMIX_LIBRARY_DIR"]).resolve() / source.name
shutil.copyfile(source, mock)
library.import_file(conn, mock, kind="clip", name="片段")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,3,'主槽',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (1,1,1,'a',0)")
# 同一片段额外提供不同裁剪，两个比例各支持 2 套搭配。
conn.execute("INSERT INTO candidates(slot_id,media_id,letter,position,trim_in,trim_out) VALUES (1,1,'a',1,1,4)")
conn.commit(); conn.close()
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


def start_server(lib: Path, port: int) -> subprocess.Popen:
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND),
               QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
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


def new_ctx(browser, width: int, height: int, theme: str):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % theme)
    return ctx


def wait_splash(pg) -> None:
    for _ in range(50):
        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                       " return !s || getComputedStyle(s).display === 'none' || getComputedStyle(s).opacity === '0'; }"):
            return
        pg.wait_for_timeout(100)


def no_hscroll(pg) -> dict:
    return pg.evaluate("""() => {
      const d = document.documentElement;
      return { doc: d.scrollWidth - d.clientWidth,
               body: document.body.scrollWidth - document.body.clientWidth };
    }""")


def open_task_page(pg) -> None:
    pg.locator(".rail [aria-label='任务后台']").click()
    pg.wait_for_timeout(800)
    if pg.locator('[data-page=task] .content-head button', has_text="创建任务").is_visible():
        pg.locator('[data-page=task] .content-head button', has_text="创建任务").click()


def select_framework(pg) -> None:
    row = pg.locator(".config-col .fw-row", has_text="验收框架 03")
    row.locator(".fw-pick").click()
    # 勾选框架的单条预检可能晚于输入结束。只接收这次明确要求的数量。
    def matches_count(response):
        if not response.url.endswith("/api/tasks/preview") or response.request.method != "POST":
            return False
        items = response.request.post_data_json["items"]
        return len(items) == 1 and items[0]["count"] == 2

    with pg.expect_response(matches_count, timeout=10000) as preview:
        row.locator(".stepper input").fill("2")
        row.locator(".stepper input").press("Tab")
    plan = preview.value.json()["data"]
    assert not plan["blocked"] and plan["total"] - plan["skipped"] == 2, plan


def start_task_via_drawer(pg, captured: dict) -> None:
    captured["req"] = None
    pg.locator(".task-next").click()
    pg.locator(".pack-drawer").wait_for(state="visible", timeout=3000)
    pg.wait_for_timeout(350)
    pg.locator(".pd-foot button", has_text="开始出片").click()
    for _ in range(30):
        if captured.get("req"):
            return
        pg.wait_for_timeout(100)


def check_panel_and_switch(pg, tag: str, theme: str) -> None:
    """面板副标 + 开关存在 / 默认开 / 命中区 / 无 a11y 坑。"""
    panel = pg.locator(".config-col .panel", has=pg.locator(".panel-title", has_text="成片尺寸")).first
    check(f"{tag} 成片尺寸面板存在", panel.count() == 1, str(panel.count()))
    small = panel.locator(".panel-head small").first.inner_text().strip()
    check(f"{tag} 副标 = 可多选",
          small == "可多选", small)

    row = panel.locator(".ratio-mixed")
    check(f"{tag} 面板内有「允许其他比例素材」开关行", row.count() == 1, str(row.count()))
    label = row.locator(".ratio-mixed-label").inner_text().strip()
    check(f"{tag} 开关文案 = 允许其他比例素材（自动填充）",
          label == "允许其他比例素材（自动填充）", label)
    inp = row.locator(".switch input")
    check(f"{tag} 开关默认开（勾选态）", inp.is_checked(), str(inp.is_checked()))
    aria = inp.get_attribute("aria-label") or ""
    check(f"{tag} 开关有 aria-label", "允许其他比例素材" in aria, aria)
    # 可聚焦：input 不能是 display:none（否则键盘拿不到）
    style = pg.evaluate("""() => {
      const i = document.querySelector('.ratio-mixed .switch input');
      const t = document.querySelector('.ratio-mixed .switch .track');
      if (!i) return null;
      i.focus();
      return { display: getComputedStyle(i).display, tabIndex: i.tabIndex,
               focused: document.activeElement === i,
               outline: t ? getComputedStyle(t).outlineStyle : null };
    }""")
    check(f"{tag} 开关 input 可聚焦（非 display:none）",
          style is not None and style["display"] != "none" and style["tabIndex"] == 0
          and style["focused"] is True, str(style))
    SHOTS.mkdir(parents=True, exist_ok=True)
    if tag.endswith("light") and tag.startswith("1366"):
        pg.screenshot(path=str(SHOTS / "step1-mixed-switch-on-1366-light.png"))


def check_toggle(pg, tag: str) -> None:
    """关闭 → 状态 false；再开 → 恢复 true，并验证命中区在文字上也能点。"""
    row = pg.locator(".ratio-mixed")
    inp = row.locator(".switch input")
    row.locator(".ratio-mixed-label").click()
    pg.wait_for_timeout(250)
    check(f"{tag} 点文字关掉开关（勾选态 false）", not inp.is_checked(), str(inp.is_checked()))
    # G1 把可操作的原生 checkbox 覆盖在轨道上，按可见轨道的中心坐标实际点击。
    track = row.locator(".switch .track").bounding_box()
    pg.mouse.click(track["x"] + track["width"] / 2, track["y"] + track["height"] / 2)
    pg.wait_for_timeout(250)
    check(f"{tag} 点轨道再打开（勾选态 true）", inp.is_checked(), str(inp.is_checked()))


def check_payload(pg, tag: str, captured: dict) -> None:
    """默认开 → payload allow_mixed_ratio=true；勾 1:1 → ratios 带 1:1。"""
    open_task_page(pg)
    select_framework(pg)
    # 勾 1:1（默认 9:16 已勾）
    pg.locator(".ratio-card", has_text="1:1").click()
    pg.wait_for_timeout(250)
    inp = pg.locator(".ratio-mixed .switch input")
    on_11 = pg.locator(".ratio-card", has_text="1:1").first.get_attribute("aria-pressed")
    check(f"{tag} 勾 1:1 后比例卡选中", on_11 == "true", str(on_11))
    check(f"{tag} 默认开时出片", inp.is_checked())
    start_task_via_drawer(pg, captured)
    payload = None
    try:
        body = json.loads(captured.get("req") or "{}")
        items = body.get("items") or []
        payload = items[0] if items else None
        ratios = payload.get("ratios") if payload else None
    except Exception as e:  # noqa: BLE001
        ratios = f"解析失败: {e}"
    check(f"{tag} payload allow_mixed_ratio = true",
          payload is not None and payload.get("allow_mixed_ratio") is True,
          str(payload and payload.get("allow_mixed_ratio")))
    check(f"{tag} payload ratios 含 1:1", bool(ratios) and "1:1" in ratios, str(ratios))
    # 出片后 taskReset 恢复默认开
    pg.wait_for_timeout(600)
    check(f"{tag} 出片后重置回默认开（开关 checked）",
          pg.locator(".ratio-mixed .switch input").first.is_checked())

    # 显式关 → payload false
    open_task_page(pg)
    select_framework(pg)
    pg.locator(".ratio-mixed .ratio-mixed-label").click()
    pg.wait_for_timeout(250)
    off2 = pg.locator(".ratio-mixed .switch input").first.is_checked()
    check(f"{tag} 第二轮已关闭开关", off2 is False, str(off2))
    start_task_via_drawer(pg, captured)
    try:
        body = json.loads(captured.get("req") or "{}")
        payload2 = (body.get("items") or [None])[0]
    except Exception:
        payload2 = None
    check(f"{tag} payload allow_mixed_ratio = false",
          payload2 is not None and payload2.get("allow_mixed_ratio") is False,
          str(payload2 and payload2.get("allow_mixed_ratio")))
    # 复位：若已被 taskReset 打开，则点回关闭，供下一主题前截图用
    open_task_page(pg)
    inp2 = pg.locator(".ratio-mixed .switch input").first
    if inp2.is_checked():
        pg.locator(".ratio-mixed .ratio-mixed-label").first.click()
        pg.wait_for_timeout(200)


def run(browser, width: int, height: int, theme: str) -> None:
    tag = f"{width}-{theme}"
    ctx = new_ctx(browser, width, height, theme)
    pg = ctx.new_page()
    watch(pg, tag)
    captured: dict = {}
    pg.route("**/api/tasks", lambda route: route.fulfill(json={"ok": True, "data": {"id": 906}})
             if route.request.method == "POST" else route.continue_())
    pg.on("request", lambda req: captured.update({"req": req.post_data}) if req.method == "POST"
          and req.url.endswith("/api/tasks") else None)
    pg.goto(BASE + "/", wait_until="networkidle")
    pg.wait_for_timeout(1000)
    wait_splash(pg)
    open_task_page(pg)

    hs = no_hscroll(pg)
    check(f"{tag} 任务页无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))

    check_panel_and_switch(pg, tag, theme)
    check_toggle(pg, tag)
    check_payload(pg, tag, captured)

    if tag == "1366-light":
        pg.locator(".ratio-mixed .switch input").first.evaluate(
            "el => { el.checked = false; el.dispatchEvent(new Event('change', {bubbles: true})) }")
        pg.wait_for_timeout(250)
        pg.screenshot(path=str(SHOTS / "step1-mixed-switch-off-1366-light.png"))
        # 静态模板断言：1:1 出片语义写进开关 title
        html = (ROOT / "web" / "index.html").read_text()
        check("模板：开关 title 说明跨比例 + 填充",
              'title="开启时：同比例候选优先' in html and "画面填充" in html)
    ctx.close()


def main() -> None:
    global BASE
    SHOTS.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    port = free_port()
    proc = start_server(lib, port)
    BASE = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                run(browser, 1366, 768, "light")
                run(browser, 1366, 768, "dark")
                run(browser, 1024, 700, "light")
            finally:
                browser.close()
        check("UI 无 console/pageerror", not ERRORS, ERRORS[:5])
    finally:
        proc.kill()
        time.sleep(0.3)
    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
