"""P0-A2 · 任务状态如实 · 验收脚本。

覆盖（临时库 + 临时端口，不碰真实 library/）：
1) DB 迁移 v4 → v5：tasks 增加 planned/skipped/failed，旧行 planned 回填 total；
2) 全跳过（只放 a 组、任务指定 c 组 2 条）→ status=error、planned=2、skipped=2、0 产出；
3) 部分产出（竖版可用、方版缺候选且关闭跨比例回退）→ status=partial、1/2、skipped=1；
4) 渲染中取消 → 终态 cancelled（不被 done 覆盖），已产出成片保留，planned 不变；
5) 计划数提交后不变（运行中/结束后 total == planned）；
6) UI（Playwright）：partial 行「部分完成 + 已生成 1 / 计划 2 · 跳过 1」、cancelling 行
   「正在取消…」禁用按钮、cancelled 行「已取消」。

用法：.venv/bin/python work/audit/verify_p0_task_status.py
临时库：work/.cache/p0-task-status/（成功后删除）。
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
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "p0-task-status"
BACKEND = ROOT / "backend"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def ffmpeg_bin() -> str:
    sys.path.insert(0, str(BACKEND))
    from qcmix import utils

    return utils.ffmpeg()


def make_video(path: Path, w: int, h: int, seconds: float = 2.0) -> None:
    subprocess.run([
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate=25:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    ], check=True)


# ---------------- 1) 迁移 ----------------

MIG_BOOT = r"""
import json, os, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db()
conn = db.connect()
# 把新库退回 v4 形态：去掉 v5 三列，留一条旧任务（total=7，旧语义是实际产出）
conn.execute("DROP TRIGGER IF EXISTS results_delete_edit")
conn.execute("DROP TABLE IF EXISTS result_edits")
for col in ("planned", "skipped", "failed"):
    try:
        conn.execute(f"ALTER TABLE tasks DROP COLUMN {col}")
    except Exception:
        pass
conn.execute("INSERT INTO tasks(name, config, status, progress, total, done) "
             "VALUES ('旧任务', '[]', 'done', 1.0, 7, 7)")
conn.commit()
conn.execute("PRAGMA user_version = 4")
conn.commit()
conn.close()
library.migrate()
library.migrate()
db.set_schema_version()
conn = db.connect()
cols = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)")]
row = conn.execute("SELECT total, planned, skipped, failed FROM tasks WHERE name='旧任务'").fetchone()
rid = conn.execute("INSERT INTO results(task_id,index_num,name,abs_path) VALUES(1,0,'A','a.mp4')").lastrowid
conn.execute("INSERT INTO result_edits(result_id,payload) VALUES(?, '{}')", (rid,))
conn.execute("UPDATE results SET name='B' WHERE id=?", (rid,))
kept = conn.execute("SELECT COUNT(*) FROM result_edits").fetchone()[0]
conn.execute("DELETE FROM results WHERE id=?", (rid,))
deleted = conn.execute("SELECT COUNT(*) FROM result_edits").fetchone()[0]
out = {"user_version": db.schema_version(conn), "schema": db.SCHEMA_VERSION, "cols": cols,
       "edits": [kept, deleted],
       "old": [row["total"], row["planned"], row["skipped"], row["failed"]]}
conn.close()
print("JSON:" + json.dumps(out, ensure_ascii=False))
"""


def test_migration() -> None:
    print("\n[1] DB 迁移 v4 → 当前版本")
    lib = CACHE / "lib_mig"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    r = subprocess.run([PY, "-c", MIG_BOOT], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        check(False, "迁移子进程成功", r.stderr[-800:])
        return
    out = json.loads([x for x in r.stdout.splitlines() if x.startswith("JSON:")][0][5:])
    check(out["user_version"] == out["schema"] >= 6, "user_version 升到当前版本", out["user_version"])
    check(out["edits"] == [1, 0], "重命名保留剪辑记录，删除成片同步清理", out["edits"])
    for col in ("planned", "skipped", "failed"):
        check(col in out["cols"], f"tasks 有 {col} 列", out["cols"])
    check(out["old"][1] == 7 and out["old"][2] == 0 and out["old"][3] == 0,
          "旧任务 planned 回填 total、计数归零", out["old"])


# ---------------- 2-4) 任务状态 ----------------

SERVER_BOOT = r"""
import os, sys, uvicorn
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
from qcmix.api import app
if sys.argv[1:] == ["--drain"]:
    import threading
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning"))
    def stop_on_eof():
        sys.stdin.buffer.read(1)
        server.should_exit = True
    threading.Thread(target=stop_on_eof, daemon=True).start()
    server.run()
else:
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def open_fixture_page(page, base):
    open_fixture_url(page, base + "/?frame=frameless&glass=brand")


def open_fixture_url(page, url):
    """给首次本地导航独立的加载时限，保留各脚本原来的交互等待和断言。"""
    started = time.monotonic()
    try:
        response = page.goto(url, timeout=30000)
        assert response is not None and response.status == 200, "本地测试首页响应异常"
    finally:
        print(f"Initial page load: {time.monotonic() - started:.3f}s", flush=True)


def start_server(lib: Path, port: int, *, drain=False) -> subprocess.Popen:
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib),
               QCMIX_DATA_ROOT=str(CACHE / "data"), QCMIX_OUTPUT_DIR=str(CACHE / "out"),
               QCMIX_BACKEND=str(BACKEND), QCMIX_PORT=str(port))
    # 同 CPython multiprocessing 的 Windows venv 启动方式。直接持有服务进程，
    # 避免 terminate / wait 只等到启动器退出，清理临时库时 SQLite 仍占用文件。
    executable = PY
    if sys.platform == "win32" and os.path.normcase(PY) != os.path.normcase(sys._base_executable):
        executable = sys._base_executable
        env["__PYVENV_LAUNCHER__"] = PY
    args = [executable, "-c", SERVER_BOOT]
    if drain:
        args.append("--drain")
    proc = subprocess.Popen(args, stdin=subprocess.PIPE if drain else None,
                            stdout=subprocess.DEVNULL, stderr=None if drain else subprocess.DEVNULL, env=env)
    for _ in range(100):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    proc.wait(timeout=10)
    raise SystemExit("测试服务启动失败")


@contextmanager
def clip_server(lib: Path, port: int):
    """浏览器先断开，服务再正常退出，等待后台缩略图线程及其 FFmpeg 结束。"""
    proc = start_server(lib, port, drain=True)
    try:
        yield
    finally:
        proc.stdin.close()
        try:
            code = proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            raise
        if code:
            raise RuntimeError(f"临时服务退出失败 {proc.pid=} {code=}")
        print(f"已等待精裁服务及后台线程退出 {proc.pid=}", flush=True)


@contextmanager
def clip_workspace(prefix):
    tmp = TemporaryDirectory(prefix=prefix)
    try:
        yield Path(tmp.name).resolve()
    finally:
        # 只处理本次临时目录的 Windows 共享/锁冲突，其他错误及超限均抛出。
        from verify_windows_update import retry_locked
        retry_locked(tmp.cleanup)


def scanned_video(job, get, video):
    """核对该次扫描已提交唯一的合成样片。必须在打开首页、触发路径检查前完成。"""
    deadline = time.monotonic() + 30
    while True:
        report = get("/api/scan/status")
        assert report["job_id"] == job, report
        if not report["running"]:
            break
        assert time.monotonic() < deadline, report
        time.sleep(.05)
    print("精裁样片扫描", report, flush=True)
    assert report["ok"] and not report["errors"] and not report["canceled"], report
    assert report["total"] == report["done"] == report["written"] == report["added"] == 1, report
    data = get("/api/media")
    assert data["total"] == len(data["items"]) == 1, (report, data)
    item, = data["items"]
    assert Path(item["abs_path"]).samefile(video) and item["status"] == "ok", item
    return item


def req(port: int, method: str, path: str, body=None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def seed(lib: Path, portrait: Path) -> int:
    conn = sqlite3.connect(lib / "library.db", timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "INSERT INTO media (name, abs_path, kind, duration, width, height, fps, has_audio, "
        "size_bytes, ratio, status) VALUES (?, ?, 'video', 2.0, 72, 128, 25, 1, ?, '9:16', 'ok')",
        (portrait.stem, str(portrait), portrait.stat().st_size),
    )
    mid = cur.lastrowid
    fw = conn.execute("INSERT INTO frameworks (name) VALUES ('P0框架')").lastrowid
    slot = conn.execute(
        "INSERT INTO slots (framework_id, name, position) VALUES (?, '槽1', 0)", (fw,)
    ).lastrowid
    conn.execute("INSERT INTO candidates (slot_id, media_id, letter, position) VALUES (?, ?, 'a', 0)",
                 (slot, mid))
    conn.commit()
    conn.close()
    return fw


def create_task(port: int, fid: int, name: str, count: int, ratios: list[str],
                group: str = "a", allow_mixed: bool = False) -> int:
    st, d = req(port, "POST", "/api/tasks", {
        "name": name,
        "items": [{
            "framework_id": fid, "count": count, "swap_mode": "fixed", "fixed_group": group,
            "ratios": ratios, "vary": {}, "name_tpl": "", "audio_norm": False,
            "fill": "black", "cover_mode": "first", "cover_sec": 0.0,
            "watermark": {}, "cta": {}, "allow_mixed_ratio": allow_mixed,
        }],
    })
    if st != 200:
        raise SystemExit(f"创建任务失败：{st} {d}")
    return d["data"]["id"]


def get_task(port: int, tid: int) -> dict:
    st, d = req(port, "GET", f"/api/tasks/{tid}")
    return d.get("data") or {}


def get_results(port: int, tid: int) -> list[dict]:
    st, d = req(port, "GET", f"/api/tasks/{tid}/results")
    return d.get("data") or []


TERMINAL = {"done", "partial", "error", "cancelled", "interrupted"}


def wait_task(port: int, tid: int, timeout: float = 180.0,
              ready=None) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        t = get_task(port, tid)
        if ready is not None and ready(t):
            return t
        if ready is None and t.get("status") in TERMINAL:
            return t
        time.sleep(0.15)
    raise SystemExit(f"任务 {tid} 等待超时（{timeout}s）：{get_task(port, tid).get('status')}")


def status_text(st: dict) -> str:
    return json.dumps({k: st.get(k) for k in
                       ("status", "total", "planned", "skipped", "failed", "done", "progress")},
                      ensure_ascii=False)


def test_status(port: int, fid: int) -> None:
    print("\n[2] 全跳过 → error（计划数 2 / 跳过 2 / 产出 0）")
    t1 = create_task(port, fid, "P0-全跳过", 2, ["9:16"], group="c")
    s1 = wait_task(port, t1)
    check(s1["status"] == "error", "终态 error（不是 done）", status_text(s1))
    check(s1["planned"] == 2 and s1["total"] == 2, "planned/total = 2（提交后不变）", status_text(s1))
    check(s1["skipped"] == 2, "跳过计数 = 2", status_text(s1))
    check(not get_results(port, t1), "无成片记录", len(get_results(port, t1)))
    check(abs(float(s1["progress"]) - 1.0) < 1e-6, "进度 = 处理 2/计划 2", s1["progress"])
    check("无可用候选" in (s1.get("log") or "") or "组候选" in (s1.get("log") or ""),
          "日志写明缺候选原因", (s1.get("log") or "").splitlines()[-3:])
    check("[失败]" in (s1.get("log") or ""), "日志有 [失败] 收尾行")

    print("\n[3] 部分产出 → partial（竖版 1/2，方版缺候选）")
    t2 = create_task(port, fid, "P0-部分", 1, ["9:16", "1:1"], group="a")
    s2 = wait_task(port, t2)
    check(s2["status"] == "partial", "终态 partial", status_text(s2))
    check(s2["planned"] == 2 and s2["total"] == 2, "planned/total = 2", status_text(s2))
    check(s2["skipped"] == 1, "跳过计数 = 1", status_text(s2))
    check(len(get_results(port, t2)) == 1, "已产出 1 条成片", len(get_results(port, t2)))
    check(abs(float(s2["progress"]) - 1.0) < 1e-6, "进度 = 处理 2/计划 2", s2["progress"])
    check("[部分完成]" in (s2.get("log") or "") and "已生成 1/2" in (s2.get("log") or ""),
          "日志有 [部分完成] 已生成 1/2", (s2.get("log") or "").splitlines()[-2:])

    print("\n[4] 渲染中取消 → cancelled（不被 done 覆盖，产出保留）")
    t3 = create_task(port, fid, "P0-中止", 12, ["9:16"], group="a")
    running = wait_task(port, t3, ready=lambda t: (t.get("status") == "running"
                                                   and len(get_results(port, t3)) >= 1), timeout=120)
    check(running["planned"] == 12 and running["total"] == 12,
          "运行中 planned/total 仍为 12", status_text(running))
    check(len(get_results(port, t3)) >= 1, "取消前已产出 ≥1 条", len(get_results(port, t3)))
    st, _ = req(port, "POST", f"/api/tasks/{t3}/cancel")
    check(st == 200, "取消接口 200", st)
    immediate = get_task(port, t3)
    check(immediate["status"] in ("cancelling", "cancelled"),
          "取消后先进入 cancelling/cancelled", immediate["status"])
    s3 = wait_task(port, t3)
    time.sleep(0.6)  # 再查一次：确认没有被迟到的收尾覆盖成 done
    again = get_task(port, t3)
    n3 = len(get_results(port, t3))
    check(s3["status"] == "cancelled" and again["status"] == "cancelled",
          "终态 cancelled 且稳定（未变 done）", [s3["status"], again["status"]])
    check(n3 >= 1, "已产出的成片保留", n3)
    check(again["planned"] == 12 and again["total"] == 12,
          "取消后 planned/total 仍是 12（不是产出数）", status_text(again))
    check("[取消]" in (again.get("log") or ""), "日志有 [取消] 收尾行")

    # UI：插一条 cancelling 行，验证前端三态文案
    conn = sqlite3.connect(CACHE / "library" / "library.db", timeout=30)
    conn.execute(
        "INSERT INTO tasks(name, config, status, progress, total, planned, skipped, failed, done) "
        "VALUES ('P0-取消中', '[]', 'cancelling', 0.333, 3, 3, 0, 0, 1)"
    )
    conn.commit()
    conn.close()
    test_ui(port)


def test_ui(port: int) -> None:
    print("\n[5] UI（Playwright）：partial / cancelling / cancelled 文案")
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        check(False, "Playwright 可用", e)
        return
    base = f"http://127.0.0.1:{port}"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
        ctx.add_init_script(
            "try { localStorage.setItem('wamx-theme','light'); localStorage.setItem('wamx-nav','rail');"
            " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}"
        )
        page = ctx.new_page()
        page.goto(base + "/", wait_until="networkidle")
        page.wait_for_timeout(1200)
        page.locator(".rail [aria-label='任务后台']").click()
        page.locator("[data-page=task] .content-head button", has_text="查看队列").click()
        page.wait_for_timeout(900)
        rows = page.locator(".task-row")
        check(rows.count() >= 4, "任务队列渲染出 4 条", rows.count())

        partial = page.locator(".task-row", has_text="P0-部分").first
        ptxt = partial.inner_text()
        check("部分完成" in ptxt, "partial 徽标文案", ptxt.replace("\n", " | "))
        check("已生成 1 / 计划 2" in ptxt and "跳过 1" in ptxt,
              "partial 显示「已生成 1 / 计划 2 · 跳过 1」", ptxt.replace("\n", " | "))
        check(partial.locator(".progress.partial").count() == 1, "partial 进度条类名")

        cancelling = page.locator(".task-row", has_text="P0-取消中").first
        ctxt = cancelling.inner_text()
        check("正在取消…" in ctxt, "cancelling 徽标/按钮文案", ctxt.replace("\n", " | "))
        btn = cancelling.locator("button", has_text="正在取消…")
        check(btn.count() == 1 and btn.first.is_disabled(), "cancelling 按钮禁用")

        cancelled = page.locator(".task-row", has_text="P0-中止").first
        xtxt = cancelled.inner_text()
        check("已取消" in xtxt and "已出片" not in xtxt, "cancelled 文案（不是已出片）",
              xtxt.replace("\n", " | "))
        check(cancelled.locator(".progress.fail").count() == 1, "cancelled 进度条走灰")

        partial.screenshot(path=str(CACHE / "ui-partial.png"))
        ctx.close()
        browser.close()


def main() -> int:
    print("== P0-A2 任务状态如实 ==")
    shutil.rmtree(CACHE, ignore_errors=True)
    (CACHE / "src").mkdir(parents=True)
    (CACHE / "library").mkdir(parents=True)
    test_migration()
    if [r for r in RESULTS if not r[0] and "迁移" in r[1]]:
        print("\n迁移失败，跳过后续（先修迁移）")
        return 1

    portrait = CACHE / "src" / "竖版.mp4"
    make_video(portrait, 72, 128, 2.0)
    lib = CACHE / "library"
    port = free_port()
    proc = start_server(lib, port)
    try:
        fid = seed(lib, portrait)
        test_status(port, fid)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    failed = [r for r in RESULTS if not r[0]]
    print(f"\n== P0-A2 结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过 ==")
    if failed:
        print("失败项：")
        for _ok, label, detail in failed:
            print(f"  - {label}  [{detail}]")
        print(f"临时库保留在：{CACHE}")
        return 1
    shutil.rmtree(CACHE, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
