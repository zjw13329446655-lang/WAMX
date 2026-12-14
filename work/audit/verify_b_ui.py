# DEPRECATED(v4.63)：任务页改为「创建第一步 + C 全屏抽屉」后，本脚本依赖的 .pack-* / .task-start 等选择器已失效；
# 请用 work/audit/verify_v463_s3_ui.py、verify_v463_s4s5_ui.py、verify_v463_s8_ui.py。保留此文件仅用于历史版本回归。
"""v4.62 B 成片管理闭环 · UI 验收（多选 / 批量重命名 / 导出清单 / 回传素材库 / 删除）。

对 8799 临时实例（库副本）操作，不碰真实 library。
前置：
  1) cp -R library work/.cache/ui-lib && mkdir -p work/.cache/ui-out
  2) QCMIX_LIBRARY_DIR=$PWD/work/.cache/ui-lib QCMIX_OUTPUT_DIR=$PWD/work/.cache/ui-out QCMIX_PORT=8799 \
     .venv/bin/python work/audit/launch_c1_ui_server.py
用法：.venv/bin/python work/audit/verify_b_ui.py
输出：work/ui-shots/b-v4.62/*.png；断言写 stdout。
"""
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8799"
SHOTS = Path(__file__).resolve().parent.parent / "ui-shots" / "b-v4.62"
SHOTS.mkdir(parents=True, exist_ok=True)
ERRORS: list[str] = []
FAILS: list[str] = []


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())["data"]


def watch(page, tag):
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" else None)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))


def shot(page, name, el=None, full=False):
    page.wait_for_timeout(350)
    path = SHOTS / name
    if el is not None:
        el.screenshot(path=str(path))
    else:
        page.screenshot(path=str(path), full_page=full)
    print("shot", path.name)


def make_fixture_task() -> tuple[int, list[int]]:
    """造一个有 2 条成片的任务（直接走 API，UI 测试只关心管理操作）。"""
    fws = api("/api/frameworks")
    fw = next((f for f in fws if f["name"] == "C1验收框架"), None)
    if fw is None:
        raise RuntimeError("临时库缺少 C1验收框架，请先跑 verify_c1_ui.py 初始化")
    # 用已裁剪的候选更快：优先找带 trim 的；否则原片
    detail = api(f"/api/frameworks/{fw['id']}")
    cand = next((c for c in detail["slots"][0]["candidates"] if c["media_name"] == "e_28"),
                detail["slots"][0]["candidates"][0])
    if cand.get("trim_in") is None:
        api(f"/api/candidates/{cand['id']}", "PATCH",
            {"trim_in": 2.0, "trim_out": 6.0})
    tid = api("/api/tasks", "POST", {"items": [{
        "framework_id": fw["id"], "count": 2, "swap_mode": "cycle", "fixed_group": "a",
        "ratios": ["9:16"], "vary": {},
    }]})["id"]
    for _ in range(180):
        t = api(f"/api/tasks/{tid}")
        if t["status"] in ("done", "error", "cancelled"):
            break
        time.sleep(1)
    results = api(f"/api/tasks/{tid}/results")
    print("fixture task:", tid, t["status"], "| results:", [r["name"] for r in results])
    return tid, [r["id"] for r in results]


def main() -> int:
    tid, res_ids = make_fixture_task()
    if not res_ids:
        print("fixture 没有产出成片，终止")
        return 1
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
        ctx.add_init_script("try { localStorage.setItem('wamx-theme','light'); } catch (e) {}")
        page = ctx.new_page()
        watch(page, "b-1366")
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(700)
        page.locator(".rail [aria-label='任务后台'], [aria-label='任务后台']").first.click()
        page.wait_for_timeout(1000)
        page.locator(".task-row").first.click()          # 最新任务
        page.wait_for_timeout(500)
        page.locator(".tabs .tab:has-text('成片')").click()
        page.wait_for_timeout(1200)
        n_cards = page.locator(".r-card").count()
        print("成片卡数:", n_cards)
        shot(page, "01-results-tab.png")

        # 多选
        page.locator(".tab-tools button:has-text('多选')").click()
        page.wait_for_timeout(400)
        page.locator(".r-card").nth(0).click()
        page.locator(".r-card").nth(1).click()
        page.wait_for_timeout(400)
        cnt = page.locator(".batch-bar .batch-cnt b").inner_text()
        print("已选:", cnt)
        ok_sel = cnt == str(min(2, n_cards))
        shot(page, "02-multiselect.png")

        # 批量重命名
        page.locator(".batch-bar .bbtn:has-text('重命名')").click()
        page.wait_for_timeout(600)
        page.locator(".rename-field input").first.fill("B批_")
        page.wait_for_timeout(900)
        preview = page.locator(".rename-preview").inner_text() if page.locator(".rename-preview").count() else ""
        print("重命名预览:", preview)
        shot(page, "03-rename-dialog.png")
        ok_preview = "B批_" in preview
        page.locator(".modal-foot .btn-primary:has-text('重命名')").click()
        page.wait_for_timeout(2000)
        results = api(f"/api/tasks/{tid}/results")
        names = [r["name"] for r in results]
        files_ok = all(Path(r["abs_path"]).is_file() for r in results)
        print("重命名后:", names, "| 文件存在:", files_ok)
        ok_rename = all(n.startswith("B批_") for n in names) and files_ok

        # 导出清单（选中 2 条）
        page.locator(".batch-bar .bbtn:has-text('导出清单')").click()
        page.wait_for_timeout(1500)
        task = api(f"/api/tasks/{tid}")
        out_dir = Path(task["output_dir"]) / f"task_{tid}"
        csvs = sorted(out_dir.glob("成片清单_*.csv"))
        print("导出 CSV:", [c.name for c in csvs])
        ok_csv = False
        if csvs:
            raw = csvs[-1].read_bytes()
            text = raw.decode("utf-8-sig")
            ok_csv = raw[:3] == b"\xef\xbb\xbf" and len(text.splitlines()) == 3
        shot(page, "04-after-export.png")

        # 回传素材库（两条仍选中）
        media_before = len(api("/api/media?kind=video&limit=500")["items"])
        page.locator(".batch-bar .bbtn:has-text('回传素材库')").click()
        page.wait_for_timeout(600)
        shot(page, "05-confirm-to-library.png")
        page.locator(".modal-foot .btn-primary").last.click()
        page.wait_for_timeout(2500)
        media_after = api("/api/media?kind=video&limit=500")["items"]
        names_in_lib = [m["name"] for m in media_after if m["name"].startswith("B批_")]
        print("素材库 B批_ 记录:", names_in_lib, "| 前后数量:", media_before, "->", len(media_after))
        ok_lib = len(names_in_lib) >= min(2, n_cards)

        # 删除 1 条（仅记录，保留文件）
        page.locator(".r-card").nth(0).click()   # 取消第一条选中，只留第二条
        page.wait_for_timeout(400)
        left_sel = page.locator(".batch-bar .batch-cnt b").inner_text()
        page.locator(".batch-bar .bbtn.danger:has-text('删除')").click()
        page.wait_for_timeout(600)
        shot(page, "06-confirm-delete.png")
        page.locator(".modal-foot .btn-danger-solid").last.click()
        page.wait_for_timeout(2500)
        results_after = api(f"/api/tasks/{tid}/results")
        print("删除后剩余:", [r["name"] for r in results_after], "| 删除前已选:", left_sel)
        ok_del = len(results_after) == n_cards - 1
        # 退出多选
        page.locator(".batch-bar .bbtn:has-text('取消')").click()
        page.wait_for_timeout(400)
        ok_exit = page.locator(".batch-bar").count() == 0
        print("CHECK sel=", ok_sel, "preview=", ok_preview, "rename=", ok_rename,
              "csv=", ok_csv, "lib=", ok_lib, "del=", ok_del, "exit=", ok_exit)
        for k, v in (("sel", ok_sel), ("preview", ok_preview), ("rename", ok_rename),
                     ("csv", ok_csv), ("lib", ok_lib), ("del", ok_del), ("exit", ok_exit)):
            if not v:
                FAILS.append(k)
        ctx.close()

        # 1366 深色 / 1024 浅色：多选态 + 批量条
        for width, theme in ((1366, "dark"), (1024, "light")):
            ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
            ctx.add_init_script(f"try {{ localStorage.setItem('wamx-theme','{theme}'); }} catch (e) {{}}")
            page = ctx.new_page()
            watch(page, f"b-{width}-{theme}")
            page.goto(BASE + "/", wait_until="networkidle")
            page.wait_for_timeout(700)
            page.locator("[aria-label='任务后台']").first.click()
            page.wait_for_timeout(900)
            page.locator(".task-row").first.click()
            page.wait_for_timeout(400)
            page.locator(".tabs .tab:has-text('成片')").click()
            page.wait_for_timeout(1000)
            page.locator(".tab-tools button:has-text('多选')").click()
            page.wait_for_timeout(300)
            if page.locator(".r-card").count():
                page.locator(".r-card").first.click()
            page.wait_for_timeout(300)
            shot(page, f"07-{width}-{theme}-multiselect.png")
            page.locator(".batch-bar .bbtn:has-text('重命名')").click()
            page.wait_for_timeout(600)
            shot(page, f"08-{width}-{theme}-rename.png")
            overflow = page.evaluate("() => document.documentElement.scrollWidth - "
                                     "document.documentElement.clientWidth")
            if overflow > 0:
                FAILS.append(f"overflow-{width}-{theme}:{overflow}")
            ctx.close()
        browser.close()

    print("\nFAILS:", FAILS)
    print("CONSOLE ERRORS:", len(ERRORS))
    for e in ERRORS[:15]:
        print(" ", e)
    return 1 if FAILS or ERRORS else 0


if __name__ == "__main__":
    raise SystemExit(main())
