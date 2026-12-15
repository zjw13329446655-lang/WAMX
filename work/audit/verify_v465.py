"""v4.65 · 音乐库多选 + 标签分域 · 验收脚本。

覆盖：
1) 迁移三分支（只被素材用 / 只被音乐用 / 两边都用）+ 新库 schema（scope + 同域唯一、同名可跨域）；
2) 标签 API 分域（列表 / 新建 / 同域查重 / 音乐只能挂音乐标签 / 重命名 / 删除 / stats 只计素材）；
3) UI 整链（Playwright）：两库标签互不串台、音乐多选批量条、批量打标签、批量删除、标签管理两域、
   「出片中的卡不动」（回执改浮层黑卡且不打断进度卡）。

用法：.venv/bin/python work/audit/verify_v465.py
所有测试库都建在 work/.cache/v465/ 下，不碰真实 library。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v465"
BACKEND = ROOT / "backend"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


# ---------------- 1) 迁移 ----------------

MIG_BOOT = r"""
import json, os, sqlite3, sys
from pathlib import Path
root = Path(os.environ["QCMIX_LIBRARY_DIR"])
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library  # noqa: E402
db.init_db()
conn = sqlite3.connect(root / "library.db")
# 还原成 v3 旧结构：tags.name 全局唯一、没有 scope
conn.executescript('''
DROP TABLE IF EXISTS tags;
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                  color TEXT DEFAULT '#3b82f6', sort_order INTEGER NOT NULL DEFAULT 0);
''')
conn.execute("INSERT INTO tags(id,name) VALUES (1,'素材A')")
conn.execute("INSERT INTO tags(id,name) VALUES (2,'音乐A')")
conn.execute("INSERT INTO tags(id,name) VALUES (3,'共用')")
conn.execute("INSERT INTO media_tags(media_id,tag_id) VALUES (1,1)")
conn.execute("INSERT INTO media_tags(media_id,tag_id) VALUES (1,3)")
conn.execute("INSERT INTO music(id,name,path) VALUES (1,'曲子','music/x.mp3')")
conn.execute("INSERT INTO music_tags(music_id,tag_id) VALUES (1,2)")
conn.execute("INSERT INTO music_tags(music_id,tag_id) VALUES (1,3)")
conn.commit()
conn.execute("PRAGMA user_version=3")
conn.commit()
conn.close()
library.migrate()
db.set_schema_version()
conn = sqlite3.connect(root / "library.db"); conn.row_factory = sqlite3.Row
out = {
    "user_version": conn.execute("PRAGMA user_version").fetchone()[0],
    "tags": [dict(r) for r in conn.execute("SELECT id,name,scope,sort_order FROM tags ORDER BY scope,id")],
    "music_tags": [dict(r) for r in conn.execute("SELECT * FROM music_tags ORDER BY tag_id")],
    "media_tags": [dict(r) for r in conn.execute("SELECT * FROM media_tags ORDER BY tag_id")],
}
print("JSON:" + json.dumps(out, ensure_ascii=False))
"""


def run_migration() -> dict:
    lib = CACHE / "lib_mig"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    r = subprocess.run([PY, "-c", MIG_BOOT], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit("迁移子进程失败：\n" + r.stderr[-2000:])
    for line in r.stdout.splitlines():
        if line.startswith("JSON:"):
            return json.loads(line[5:])
    raise SystemExit("迁移无输出：\n" + r.stdout[-1000:])


def test_migration() -> None:
    print("\n[1] 迁移 v3 → v4")
    out = run_migration()
    tags = {t["id"]: t for t in out["tags"]}
    music_ids = [t["tag_id"] for t in out["music_tags"]]
    media_ids = [t["tag_id"] for t in out["media_tags"]]
    # v0.9.6 起 SCHEMA_VERSION=5（P0-A2 任务状态）；迁移目标跟当前值走
    check(out["user_version"] == 5, "user_version 升到 5", out["user_version"])
    check(tags[1]["scope"] == "media", "只被素材用的标签保持 media")
    check(tags[2]["scope"] == "music", "只被音乐用的标签转为 music（保 id 2）")
    check(tags[3]["scope"] == "media", "两边都用的标签：素材侧保留原行 media")
    music_copy = [t for t in out["tags"] if t["name"] == "共用" and t["scope"] == "music"]
    check(len(music_copy) == 1, "两边都用的标签：为音乐建了同名副本")
    check(sorted(music_ids) == sorted([2, music_copy[0]["id"]]), "music_tags 指向音乐域标签", str(music_ids))
    check(sorted(media_ids) == [1, 3], "媒体关联未受影响（id 不变）", str(media_ids))
    for scope in ("media", "music"):
        rows = [t for t in out["tags"] if t["scope"] == scope]
        orders = sorted(t["sort_order"] for t in rows)
        check(orders == list(range(len(orders))), f"{scope} 域 sort_order 重新编号", str(orders))

    # 新库 schema：同域唯一、跨域同名可并存
    lib = CACHE / "lib_fresh"
    shutil.rmtree(lib, ignore_errors=True)
    boot = r"""
import os, sqlite3, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db
db.init_db()
conn = sqlite3.connect(os.path.join(os.environ["QCMIX_LIBRARY_DIR"], "library.db"))
cols = [r[1] for r in conn.execute("PRAGMA table_info(tags)")]
conn.execute("INSERT INTO tags(name,scope) VALUES ('同名','media')")
conn.execute("INSERT INTO tags(name,scope) VALUES ('同名','music')")
dup = False
try:
    conn.execute("INSERT INTO tags(name,scope) VALUES ('同名','music')")
except sqlite3.IntegrityError:
    dup = True
print("COLS:" + ",".join(cols))
print("DUP:" + str(dup))
"""
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    r = subprocess.run([PY, "-c", boot], capture_output=True, text=True, env=env)
    ok = r.returncode == 0 and "COLS:id,name,color,sort_order,scope" in r.stdout and "DUP:True" in r.stdout
    check(ok, "新库 tags 带 scope + 同域唯一（同名可跨域并存）", (r.stdout + r.stderr)[-200:])


# ---------------- 2) API ----------------

def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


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
# 两首音乐（文件不存在也可，只测元数据/标签）
conn.execute("INSERT INTO music(id,name,path,duration) VALUES (1,'曲子A','music/a.mp3',25)")
conn.execute("INSERT INTO music(id,name,path,duration) VALUES (2,'曲子B','music/b.mp3',25)")
# 一条出片中的任务 + 一条成片（验证「出片中的卡不动」）
conn.execute("INSERT INTO tasks(name,config,status,progress,total,done) VALUES ('演示出片任务','[]','running',0.42,10,4)")
conn.execute("INSERT INTO results(task_id,index_num,name,abs_path,duration,width,height,ratio,status) "
             "VALUES (1,1,'演示成片','/tmp/demo.mp4',8,720,1280,'9:16','done')")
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


def test_api(port: int) -> None:
    print("\n[2] 标签 API 分域")
    st, d = req(port, "GET", "/api/tags")
    check(st == 200 and d["data"] == [], "空库素材标签为空")
    st, d = req(port, "POST", "/api/tags", {"name": "同名", "scope": "media"})
    check(st == 200, "新建素材标签", d)
    media_tag = d["data"]["id"]
    st, d = req(port, "POST", "/api/tags", {"name": "同名", "scope": "music"})
    check(st == 200, "音乐域可建同名标签", d)
    music_tag = d["data"]["id"]
    st, d = req(port, "POST", "/api/tags", {"name": "同名", "scope": "media"})
    check(st == 400 and d.get("detail") == "标签已存在", "素材域同名拒绝", d)
    st, d = req(port, "GET", "/api/tags?scope=music")
    names = [t["name"] for t in d["data"]]
    check(st == 200 and names == ["同名"] and d["data"][0]["scope"] == "music", "音乐标签列表独立", names)
    st, d = req(port, "PATCH", "/api/music/1", {"tag_ids": [media_tag]})
    check(st == 400 and "音乐库与素材库标签已分开" in d.get("detail", ""), "音乐不能挂素材标签", d)
    st, d = req(port, "PATCH", "/api/music/1", {"tag_ids": [music_tag]})
    check(st == 200 and [t["name"] for t in d["data"]["tags"]] == ["同名"], "音乐挂音乐标签", d["data"].get("tags"))
    st, d = req(port, "PATCH", f"/api/tags/{music_tag}", {"name": "音乐标签2"})
    check(st == 200 and d["data"]["scope"] == "music", "音乐标签重命名", d)
    st, d = req(port, "GET", "/api/stats")
    check(d["data"]["tags"] == 1, "stats.tags 只计素材标签", d["data"]["tags"])
    st, d = req(port, "DELETE", f"/api/tags/{music_tag}")
    st2, d2 = req(port, "GET", "/api/music")
    check(st == 200 and not d2["data"]["items"][0]["tags"], "删除音乐标签只摘音乐关联", d2["data"]["items"][0]["tags"])
    st, d = req(port, "GET", "/api/tags")
    check(len(d["data"]) == 1 and d["data"][0]["name"] == "同名", "素材标签不受影响", d["data"])


# ---------------- 3) UI ----------------

UI_TEST = r"""
import json, sys
from playwright.sync_api import sync_playwright
port = sys.argv[1]
BASE = f"http://127.0.0.1:{port}"
MUS = ".page[data-page='music']"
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
    pg.goto(BASE, wait_until="networkidle"); pg.wait_for_timeout(1500)
    # 两库标签互不串台
    lib_items = [x.replace("\n", "/") for x in pg.locator("#sidePanel .side-item").all_inner_texts()]
    ck(any("素材标签" in x for x in lib_items) and not any("音乐标签" in x for x in lib_items), "素材库侧栏只列素材标签", lib_items)
    pg.click('nav[aria-label="主导航"] button[aria-label="音乐库"]'); pg.wait_for_timeout(900)
    mus_items = [x.replace("\n", "/") for x in pg.locator("#sidePanel .side-item").all_inner_texts()]
    ck(any("音乐标签" in x for x in mus_items) and not any("素材标签" in x for x in mus_items), "音乐库侧栏只列音乐标签", mus_items)
    # 多选 + 批量打标签
    pg.locator(MUS + ' .music-tools button[title="多选（Esc 退出）"]').click(); pg.wait_for_timeout(300)
    ck(pg.locator(".batch-bar").count() == 1, "音乐多选批量条出现")
    rows = pg.locator(MUS + " .music-row")
    rows.nth(0).click(); rows.nth(1).click(); pg.wait_for_timeout(300)
    ck("已选 2 / 2" in pg.locator(".batch-cnt").inner_text(), "选中两首", pg.locator(".batch-cnt").inner_text())
    pg.locator(".batch-bar button", has_text="打标签").click(); pg.wait_for_timeout(500)
    chips = pg.locator(".modal .tag-pick .chip").all_inner_texts()
    ck(chips == ["音乐标签"], "批量打标签只出现音乐标签", chips)
    pg.locator(".modal .tag-pick .chip").first.click()
    pg.locator(".modal .modal-foot button", has_text="应用").click(); pg.wait_for_timeout(1200)
    tags_now = [t.inner_text() for t in pg.locator(MUS + " .music-row .music-tags").all()]
    ck(tags_now == ["音乐标签", "音乐标签"], "批量打标签生效", tags_now)
    pg.locator(MUS + " .music-row").first.click()
    pg.locator(".music-batch button", has_text="移除标签").click()
    pg.locator(".modal .tag-pick .chip").first.click()
    pg.locator(".modal .modal-foot button", has_text="移除标签").click()
    pg.wait_for_timeout(600)
    tags_after = pg.locator(MUS + " .music-row .music-tags").all_inner_texts()
    ck(tags_after == ["—", "音乐标签"], "批量移除标签不影响未选曲目", tags_after)
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
    # 批量删除
    pg.locator(MUS + ' .music-tools button[title="多选（Esc 退出）"]').click(); pg.wait_for_timeout(300)
    pg.locator(MUS + " .music-row").nth(1).click(); pg.wait_for_timeout(200)
    pg.locator(".batch-bar button", has_text="删除").click(); pg.wait_for_timeout(400)
    pg.locator(".modal-foot button", has_text="确认删除").click(); pg.wait_for_timeout(1500)
    ck(pg.locator(MUS + " .music-row").count() == 1, "批量删除生效（2 → 1）", pg.locator(MUS + " .music-row").count())
    # 标签管理两域
    pg.locator("#sidePanel button[aria-label='音乐标签管理']").click(); pg.wait_for_timeout(400)
    ck(pg.locator("#tags-title").inner_text() == "音乐标签管理", "音乐标签管理标题", pg.locator("#tags-title").inner_text())
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
    # 出片中的卡不动
    pg.click('nav[aria-label="主导航"] button[aria-label="任务后台"]'); pg.wait_for_timeout(1000)
    card = pg.locator(".stats-box.bc").inner_text()
    ck("正在出片" in card, "黑卡显示出片进度", card.replace("\n", " | "))
    pg.locator(".page[data-page='task'] .content-head button", has_text="查看队列").click()
    pg.locator(".page[data-page='task'] .tabs .tab", has_text="成片").first.click(); pg.wait_for_timeout(700)
    pg.locator(".page[data-page='task'] button", has_text="导出清单").first.click(); pg.wait_for_timeout(700)
    ck(pg.locator(".bc-notice").count() == 1, "通知改浮层黑卡出现", pg.locator(".bc-notice").inner_text())
    card2 = pg.locator(".stats-box.bc").inner_text()
    ck("正在出片" in card2, "浮层出现时黑卡仍是出片进度（卡不动）", card2.replace("\n", " | "))
    nb = pg.locator(".bc-notice").bounding_box(); cb = pg.locator(".stats-box.bc").bounding_box()
    ck(bool(nb and cb and nb["y"] + nb["height"] <= cb["y"]), "浮层叠在卡上方而不是盖住", f"{nb} vs {cb}")
    pg.wait_for_timeout(4300)
    ck(pg.locator(".bc-notice").count() == 0 and "正在出片" in pg.locator(".stats-box.bc").inner_text(), "4s 后浮层消失、进度卡不受影响")
    ck(not errs, "UI 无 console/pageerror", errs[:5])
    b.close()
print("RESULT:" + json.dumps(out, ensure_ascii=False))
"""


def test_ui(port: int) -> None:
    print("\n[3] UI 整链（Playwright）")
    env = dict(os.environ, QCMIX_BACKEND=str(BACKEND))
    r = subprocess.run([PY, "-c", UI_TEST, str(port)], capture_output=True, text=True, env=env, cwd=str(ROOT))
    if r.returncode != 0:
        check(False, "UI 子进程执行", (r.stderr or r.stdout)[-800:])
        return
    data = None
    for line in r.stdout.splitlines():
        if line.startswith("RESULT:"):
            data = json.loads(line[7:])
    if data is None:
        check(False, "UI 结果解析", (r.stdout + r.stderr)[-800:])
        return
    checks = [
        "素材库侧栏只列素材标签", "音乐库侧栏只列音乐标签", "音乐多选批量条出现", "选中两首",
        "批量打标签只出现音乐标签", "批量打标签生效", "批量移除标签不影响未选曲目", "批量删除生效（2 → 1）",
        "音乐标签管理标题", "黑卡显示出片进度", "通知改浮层黑卡出现",
        "浮层出现时黑卡仍是出片进度（卡不动）", "浮层叠在卡上方而不是盖住",
        "4s 后浮层消失、进度卡不受影响", "UI 无 console/pageerror",
    ]
    fails = data["fail"]
    for label in checks:
        bad = next((f for f in fails if f.startswith(label)), None)
        check(bad is None, label, bad or "")
    # 额外失败项
    for f in fails:
        if not any(f.startswith(c) for c in checks):
            check(False, "未预期 UI 失败", f)


def prepare_lib(name: str, tags: list[tuple[str, str]] | None = None) -> Path:
    lib = CACHE / name
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    boot = r"""
import os, sqlite3, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db
db.init_db(); db.set_schema_version()
conn = sqlite3.connect(os.path.join(os.environ["QCMIX_LIBRARY_DIR"], "library.db"))
for name, scope in %r:
    conn.execute("INSERT INTO tags(name,scope) VALUES (?,?)", (name, scope))
conn.commit()
"""
    subprocess.run([PY, "-c", boot % (tags or [])], check=True, env=env)
    return lib


def run_suite(name: str, tags: list[tuple[str, str]] | None, fn) -> None:
    lib = prepare_lib(name, tags)
    port = free_port()
    proc = start_server(lib, port)
    try:
        fn(port)
    finally:
        proc.kill()
        time.sleep(0.3)


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    test_migration()
    run_suite("lib_api", None, test_api)
    run_suite("lib_ui", [("素材标签", "media"), ("音乐标签", "music")], test_ui)

    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
