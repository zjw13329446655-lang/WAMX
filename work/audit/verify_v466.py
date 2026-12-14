"""v4.66 · 音乐库标签右键菜单 + 拖拽排序 · 验收脚本。

覆盖：
1) 接口：标签排序分域（只允许同一域 id；混合域 400；未知 id 400；只改本域顺序，另一域不受影响）；
2) UI（Playwright）：音乐标签行右键菜单（重命名 / 删除）、F2 重命名、Shift+F10 打开菜单、
   Alt+↑↓ 排序、拖拽排序（上/下半区落点）、刷新后顺序持久、删除后另一域不受影响；
3) 素材库标签 / 文件夹的右键与拖拽回归（共用同一套行菜单与拖拽逻辑，scope 化后不能退）。

用法：.venv/bin/python work/audit/verify_v466.py
测试库建在 work/.cache/v466/，不碰真实 library。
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
CACHE = ROOT / "work" / ".cache" / "v466"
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
conn = sqlite3.connect(os.path.join(root, "library.db"))
conn.execute("INSERT INTO music(id,name,path,duration) VALUES (1,'曲子A','music/a.mp3',25)")
conn.execute("INSERT INTO music(id,name,path,duration) VALUES (2,'曲子B','music/b.mp3',25)")
conn.execute("INSERT INTO folders(name) VALUES ('甲文件夹')")
conn.execute("INSERT INTO folders(name) VALUES ('乙文件夹')")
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
from playwright.sync_api import sync_playwright
port = sys.argv[1]
BASE = f"http://127.0.0.1:{port}"
out = {"fail": []}
def ck(ok, label, detail=""):
    if not ok:
        out["fail"].append(label + (" | " + str(detail) if detail else ""))
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1366, "height": 768})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" and "Failed to load" not in m.text else None)
    pg.goto(BASE, wait_until="networkidle"); pg.wait_for_timeout(1400)
    pg.click('nav[aria-label="主导航"] button[aria-label="音乐库"]'); pg.wait_for_timeout(900)
    rows = pg.locator("#sidePanel .side-scroll .side-item:has(.dot)")
    order = [x.split("\n")[0] for x in rows.all_inner_texts()]
    ck(order == ["甲标签", "乙标签", "丙标签"], "音乐标签初始顺序", order)

    # 1) 右键菜单：重命名
    pg.locator("#sidePanel .side-item", has_text="乙标签").first.click(button="right"); pg.wait_for_timeout(350)
    items = [x.replace("\n", "/") for x in pg.locator(".row-menu-pop button").all_inner_texts()]
    ck(items == ["重命名", "删除"], "右键菜单项（重命名 / 删除）", items)
    pg.locator(".row-menu-pop button", has_text="重命名").click(); pg.wait_for_timeout(400)
    pg.locator(".modal input.input").first.fill("乙标签改")
    pg.keyboard.press("Enter"); pg.wait_for_timeout(900)
    order = [x.split("\n")[0] for x in rows.all_inner_texts()]
    ck("乙标签改" in order, "菜单重命名生效", order)

    # 2) F2 + Shift+F10
    row = pg.locator("#sidePanel .side-item", has_text="甲标签").first
    row.focus(); pg.wait_for_timeout(150)
    pg.keyboard.press("F2"); pg.wait_for_timeout(400)
    ck(pg.locator(".modal input.input").count() == 1
       and pg.locator(".modal input.input").first.input_value() == "甲标签", "F2 打开重命名弹窗并预填名称",
       pg.locator(".modal input.input").first.input_value() if pg.locator(".modal input.input").count() else "")
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
    row.focus(); pg.wait_for_timeout(150)
    pg.keyboard.press("Shift+F10"); pg.wait_for_timeout(350)
    ck(pg.locator(".row-menu-pop").count() == 1, "Shift+F10 打开行菜单")
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)

    # 3) Alt+↓ 排序（甲 → 第二位）
    rows.first.focus(); pg.wait_for_timeout(150)
    pg.keyboard.press("Alt+ArrowDown"); pg.wait_for_timeout(900)
    order = [x.split("\n")[0] for x in rows.all_inner_texts()]
    ck(order[0] == "乙标签改" and order[1] == "甲标签", "Alt+↓ 音乐标签排序", order)

    # 4) 拖拽：第一行拖到最后一行下半区
    box = rows.last.bounding_box()
    rows.first.drag_to(rows.last, target_position={"x": 40, "y": box["height"] - 3})
    pg.wait_for_timeout(900)
    order = [x.split("\n")[0] for x in rows.all_inner_texts()]
    ck(order[-1] == "乙标签改", "拖拽音乐标签到末尾", order)

    # 5) 刷新后持久
    pg.reload(wait_until="networkidle"); pg.wait_for_timeout(1300)
    pg.click('nav[aria-label="主导航"] button[aria-label="音乐库"]'); pg.wait_for_timeout(800)
    order = [x.split("\n")[0] for x in rows.all_inner_texts()]
    ck(order[-1] == "乙标签改", "刷新后顺序持久", order)

    # 6) 右键删除
    pg.locator("#sidePanel .side-item", has_text="丙标签").first.click(button="right"); pg.wait_for_timeout(300)
    pg.locator(".row-menu-pop button", has_text="删除").click(); pg.wait_for_timeout(400)
    ck(pg.locator("#confirm-title").inner_text() == "删除标签", "删除前有危险确认", pg.locator("#confirm-title").inner_text())
    pg.locator(".modal-foot button", has_text="确认删除").click(); pg.wait_for_timeout(900)
    order = [x.split("\n")[0] for x in rows.all_inner_texts()]
    ck("丙标签" not in order, "右键删除音乐标签", order)

    # 7) 素材库回归：标签右键 + 拖拽、文件夹拖拽
    pg.click('nav[aria-label="主导航"] button[aria-label="素材库"]'); pg.wait_for_timeout(800)
    lib_rows = pg.locator("#sidePanel .side-scroll .side-item:has(.dot)")
    lib_order = [x.split("\n")[0] for x in lib_rows.all_inner_texts()]
    ck(lib_order == ["素材甲", "素材乙"], "素材标签初始顺序", lib_order)
    pg.locator("#sidePanel .side-item", has_text="素材乙").first.click(button="right"); pg.wait_for_timeout(350)
    ck([x.replace("\n", "/") for x in pg.locator(".row-menu-pop button").all_inner_texts()] == ["重命名", "删除"],
       "素材标签右键菜单正常")
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
    lib_box = lib_rows.last.bounding_box()
    lib_rows.first.drag_to(lib_rows.last, target_position={"x": 40, "y": lib_box["height"] - 3})
    pg.wait_for_timeout(800)
    lib_order = [x.split("\n")[0] for x in lib_rows.all_inner_texts()]
    ck(lib_order == ["素材乙", "素材甲"], "素材标签拖拽排序正常", lib_order)
    frows = pg.locator("#sidePanel .side-scroll .side-item").filter(has_text="文件夹")
    f_order0 = [x.split("\n")[0] for x in frows.all_inner_texts()]
    real_folders = [x for x in f_order0 if x != "新建文件夹"]
    if len(real_folders) == 2:
        # 只在前两个真实文件夹之间拖拽（新建文件夹是追加行，固定末尾）
        first = pg.locator("#sidePanel .side-item", has_text=real_folders[0]).first
        last = pg.locator("#sidePanel .side-item", has_text=real_folders[1]).first
        fbox = last.bounding_box()
        first.drag_to(last, target_position={"x": 40, "y": fbox["height"] - 3})
        pg.wait_for_timeout(800)
        f_order1 = [x.split("\n")[0] for x in frows.all_inner_texts()]
        ck(f_order1[:2] == list(reversed(real_folders)) and f_order1[-1] == "新建文件夹",
           "文件夹拖拽排序正常", f_order1)
    ck(not errs, "UI 无 console/pageerror", errs[:5])
    b.close()
print("RESULT:" + json.dumps(out, ensure_ascii=False))
"""


def test_api(port: int) -> None:
    print("\n[1] 标签排序接口分域")
    ids = {}
    for name in ("甲标签", "乙标签", "丙标签"):
        st, d = req(port, "POST", "/api/tags", {"name": name, "scope": "music"})
        ids[name] = d["data"]["id"]
    for name in ("素材甲", "素材乙"):
        st, d = req(port, "POST", "/api/tags", {"name": name, "scope": "media"})
        ids[name] = d["data"]["id"]
    music_ids = [ids["丙标签"], ids["甲标签"], ids["乙标签"]]
    st, d = req(port, "POST", "/api/tags/reorder", {"ids": music_ids})
    check(st == 200, "音乐标签排序接口 200", d)
    st, d = req(port, "GET", "/api/tags?scope=music")
    got = [t["name"] for t in d["data"]]
    check(got == ["丙标签", "甲标签", "乙标签"], "音乐顺序按提交写回", got)
    st, d = req(port, "GET", "/api/tags")
    gotm = [t["name"] for t in d["data"]]
    check(gotm == ["素材甲", "素材乙"], "素材标签顺序不受音乐排序影响", gotm)
    st, d = req(port, "POST", "/api/tags/reorder", {"ids": [ids["甲标签"], ids["素材甲"]]})
    check(st == 400 and "标签域" in d.get("detail", ""), "混合两域 id 被拒绝", d)
    st, d = req(port, "POST", "/api/tags/reorder", {"ids": [999999]})
    check(st == 400 and d.get("detail") == "标签不存在", "未知 id 被拒绝", d)
    # UI 用：复位为 甲/乙/丙
    req(port, "POST", "/api/tags/reorder", {"ids": [ids["甲标签"], ids["乙标签"], ids["丙标签"]]})


def test_ui(port: int) -> None:
    print("\n[2] UI 整链（Playwright）")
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
        "音乐标签初始顺序", "右键菜单项（重命名 / 删除）", "菜单重命名生效",
        "F2 打开重命名弹窗并预填名称", "Shift+F10 打开行菜单", "Alt+↓ 音乐标签排序",
        "拖拽音乐标签到末尾", "刷新后顺序持久", "删除前有危险确认", "右键删除音乐标签",
        "素材标签初始顺序", "素材标签右键菜单正常", "素材标签拖拽排序正常",
        "文件夹拖拽排序正常", "UI 无 console/pageerror",
    ]
    fails = data["fail"]
    for label in labels:
        bad = next((f for f in fails if f.startswith(label)), None)
        if bad is None and any(label in f for f in fails):
            bad = next(f for f in fails if label in f)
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
