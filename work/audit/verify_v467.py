"""v4.67 · 任务页移除「输出与包装」摘要条 · 验收脚本。

覆盖：
1) 接口 sanity：临时库 1 框架 1 候选可被任务页读到；
2) UI：任务页无 `.packbar`；页头唯一「下一步：输出与包装」入口；点它打开抽屉；
   摘要只在抽屉右侧卡片（5 行）；Esc 关闭抽屉且焦点回「下一步」；
   不打开抽屉按 Ctrl/⌘+Enter 仍可快捷出片（拦截 POST，不落库）并给出回执；
   1024 无横向滚动、console 0 报错。

用法：.venv/bin/python work/audit/verify_v467.py
测试库建在 work/.cache/v467/，不碰真实 library。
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
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v467"
BACKEND = ROOT / "backend"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def req(port: int, method: str, path: str, body=None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


SERVER_BOOT = r"""
import os, sys, sqlite3, uvicorn
root = os.environ["QCMIX_LIBRARY_DIR"]
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
# 用实际可读文件走路径校验和任务预检。空文件和虚构路径不能代表可出片候选。
import shutil
from pathlib import Path
conn = db.connect()
for tag in "A":
    sample = Path(os.environ["QCMIX_BACKEND"]).parent / "samples" / f"s{tag}.mp4"
    target = Path(root) / sample.name
    shutil.copyfile(sample, target)
    library.import_file(conn, target, kind="clip", name="素材" + tag)
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (1,1,1,'a',0)")
conn.commit()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def start_server(lib: Path, port: int) -> subprocess.Popen:
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND), QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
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


UI_TEST = r"""
import json, sys
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright
port = sys.argv[1]
BASE = f"http://127.0.0.1:{port}"
TASK = ".page[data-page='task']"
out = {"fail": []}
def ck(label, ok, detail=""):
    if not ok:
        out["fail"].append(label + (" | " + str(detail) if detail else ""))
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1366, "height": 768})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" and "Failed to load" not in m.text else None)
    posted = {"n": 0}

    def on_tasks(route):
        r = route.request
        if r.method == "POST" and r.url.rstrip("/").endswith("/api/tasks"):
            posted["n"] += 1
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "data": {"id": 88888}}))
        else:
            route.continue_()

    pg.route("**/api/tasks*", on_tasks)
    pg.goto(BASE, wait_until="networkidle"); pg.wait_for_timeout(1200)
    pg.click('nav[aria-label="主导航"] button[aria-label="任务后台"]'); pg.wait_for_timeout(900)

    # 1) 摘要条已移除
    ck("任务页无包装摘要条（.packbar=0）", pg.locator(".packbar").count() == 0)
    head = pg.locator(TASK + " .content-head")
    ck("底栏包装入口「下一步：输出与包装」",
       pg.locator(".task-footer .task-next").count() == 1 and "下一步：输出与包装" in pg.locator(".task-footer .task-next").inner_text())
    ck("第一步无「开始出片」按钮", head.locator(".task-start").count() == 0)
    # 2) 选 1 条框架 → 预计产出
    row = pg.locator(".config-col .fw-row", has_text="验收框架").first
    with pg.expect_response("**/api/tasks/preview") as preview:
        row.locator(".fw-pick").click()
    plan = preview.value.json()["data"]
    ck("出片前检查有 1 条可用且未被阻止", not plan["blocked"] and plan["total"] - plan["skipped"] == 1, plan)
    ck("预计产出 1 条", "1" in pg.locator(".check-plan").inner_text(), pg.locator(".check-plan").inner_text())
    # 3) 下一步打开抽屉；摘要只在卡片
    pg.locator(".task-next").click(); pg.wait_for_timeout(600)
    ck("点「下一步」打开抽屉", pg.locator(".pack-drawer").count() == 1)
    ks = [x.strip() for x in pg.locator(".pd-sum-k").all_inner_texts()]
    ck("摘要卡片 5 行（命名/BGM/字幕/水印/片尾）",
       ks == ["命名", "BGM", "字幕", "水印", "片尾"], "/".join(ks))
    # 4) Esc 关闭 → 焦点回下一步
    pg.keyboard.press("Escape")
    drawer = pg.locator(".pack-drawer")
    try:
        drawer.wait_for(state="detached", timeout=3000)
        closed = drawer.count() == 0
    except PlaywrightTimeoutError:
        closed = False
    ck("Esc 关闭抽屉", closed, "3 秒内未确认抽屉移除")
    ck("关闭后焦点回「下一步」",
       pg.evaluate("document.activeElement && document.activeElement.classList.contains('task-next')"))
    # 5) 不打开抽屉 Ctrl/⌘+Enter 快捷出片（拦截 POST）
    pg.locator(TASK + " .task-next").focus()
    pg.wait_for_timeout(200)
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(1200)
    ck("Ctrl/⌘+Enter 直接出片（抽屉未开）", posted["n"] == 1 and pg.locator(".pack-drawer").count() == 0,
       f"posts={posted['n']}")
    _t = (pg.locator(".kreceipt").inner_text() if pg.locator(".kreceipt").count()
          else (pg.locator(".bc-notice").inner_text() if pg.locator(".bc-notice").count() else ""))
    ck("快捷出片回执「任务 88888 已提交」", "88888" in _t and "已提交" in _t, _t)
    ck("回执后仍无摘要条", pg.locator(".packbar").count() == 0)
    # 6) 1024 无横向滚动
    pg.set_viewport_size({"width": 1024, "height": 768}); pg.wait_for_timeout(400)
    ck("1024 无横向滚动", pg.evaluate("()=>document.documentElement.scrollWidth") <= 1024)
    ck("UI 无 console/pageerror", not errs, errs[:5])
    b.close()
print("RESULT:" + json.dumps(out, ensure_ascii=False))
"""


def test_api(port: int) -> None:
    print("\n[1] 临时库 sanity")
    st, d = req(port, "GET", "/api/frameworks")
    check(st == 200 and len(d["data"]) == 1 and d["data"][0]["name"] == "验收框架", "框架可读", d)
    st, d = req(port, "GET", "/api/tasks?limit=5")
    check(st == 200 and d["data"] == [], "任务列表初始为空", d)


def test_ui(port: int) -> None:
    print("\n[2] UI（Playwright）")
    env = dict(os.environ, QCMIX_BACKEND=str(BACKEND))
    r = subprocess.run([PY, "-c", UI_TEST, str(port)], capture_output=True, text=True, env=env, cwd=str(ROOT))
    if r.returncode != 0:
        check(False, "UI 子进程执行", (r.stderr or r.stdout)[-900:])
        return
    data = None
    for line in r.stdout.splitlines():
        if line.startswith("RESULT:"):
            data = json.loads(line[7:])
    if data is None:
        check(False, "UI 结果解析", (r.stdout + r.stderr)[-900:])
        return
    labels = [
        "任务页无包装摘要条（.packbar=0）", "底栏包装入口「下一步：输出与包装」",
        "第一步无「开始出片」按钮", "预计产出 1 条", "点「下一步」打开抽屉",
        "摘要卡片 5 行（命名/BGM/字幕/水印/片尾）", "Esc 关闭抽屉", "关闭后焦点回「下一步」",
        "Ctrl/⌘+Enter 直接出片（抽屉未开）", "快捷出片回执「任务 88888 已提交」",
        "回执后仍无摘要条", "1024 无横向滚动", "UI 无 console/pageerror",
    ]
    fails = data["fail"]
    for label in labels:
        bad = next((f for f in fails if f.startswith(label)), None)
        check(bad is None, label, bad or "")
    for f in fails:
        if not any(label in f for label in labels):
            check(False, "未预期 UI 失败", f)


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']); from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env)
    port = free_port()
    proc = start_server(lib, port)
    try:
        test_api(port)
        test_ui(port)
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
