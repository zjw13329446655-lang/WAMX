# DEPRECATED(v4.63)：任务页改为「创建第一步 + C 全屏抽屉」后，本脚本依赖的 .pack-* / .task-start 等选择器已失效；
# 请用 work/audit/verify_v463_s3_ui.py、verify_v463_s4s5_ui.py、verify_v463_s8_ui.py。保留此文件仅用于历史版本回归。
"""v4.61 C3 UI 验收：框架库候选卡裁剪（按钮/摘要/弹窗）+ 出片验证裁剪生效。

对 8799 临时实例（库副本）操作，不碰真实 library。
前置：
  1) cp -R library work/.cache/ui-lib && mkdir -p work/.cache/ui-out
  2) QCMIX_LIBRARY_DIR=$PWD/work/.cache/ui-lib QCMIX_OUTPUT_DIR=$PWD/work/.cache/ui-out QCMIX_PORT=8799 \
     .venv/bin/python work/audit/launch_c1_ui_server.py
用法：.venv/bin/python work/audit/verify_c3_ui.py
输出：work/ui-shots/c3-v4.61/*.png；断言写 stdout。
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from qcmix import utils  # noqa: E402

BASE = "http://127.0.0.1:8799"
SHOTS = ROOT / "work" / "ui-shots" / "c3-v4.61"
SHOTS.mkdir(parents=True, exist_ok=True)
ERRORS: list[str] = []
FAILS: list[str] = []


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())["data"]


TRIM_BTN = lambda page: page.locator(".cand:has-text('e_28') .ctrim").first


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


def goto(page, nav_label):
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_timeout(700)
    page.locator(f"[aria-label='{nav_label}']").first.click()
    page.wait_for_timeout(900)


def open_fw_candidates(page, fw_name="C1验收框架"):
    page.locator(f".side-item:has-text('{fw_name}')").first.click()
    page.wait_for_timeout(800)
    page.locator(".cand").first.wait_for(timeout=8000)


def main() -> int:
    # 找到临时库里的验收框架与候选
    fws = api("/api/frameworks")
    fw = next((f for f in fws if f["name"] == "C1验收框架"), None)
    if fw is None:
        print("缺少 C1验收框架，请先跑 verify_c1_ui.py 初始化临时库")
        return 1
    detail = api(f"/api/frameworks/{fw['id']}")
    cand = next(c for c in detail["slots"][0]["candidates"] if c["media_name"] == "e_28")
    dur = float(cand["duration"] or 0)
    tin, tout = (2.0, min(6.0, round(dur * 10) / 10)) if dur > 6.5 else (0.0, dur)
    print(f"候选 {cand['media_name']} 时长 {dur}s，将裁剪 {tin}–{tout}s")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
        ctx.add_init_script("try { localStorage.setItem('wamx-theme','light'); } catch (e) {}")
        page = ctx.new_page()
        watch(page, "c3-1366")
        goto(page, "框架库")
        open_fw_candidates(page)

        # 1) 打开裁剪弹窗
        TRIM_BTN(page).click()
        page.wait_for_timeout(900)
        shot(page, "01-trim-modal-1366-light.png")
        # 2) 非法短片段：保存按钮禁用
        sec = page.locator(".trim-sec")
        sec.nth(0).fill("1.0"); sec.nth(0).dispatch_event("change")
        sec.nth(1).fill("1.2"); sec.nth(1).dispatch_event("change")
        page.wait_for_timeout(300)
        disabled_short = page.locator(".modal-foot .btn-primary").is_disabled()
        # 3) 合法裁剪
        sec.nth(0).fill(str(tin)); sec.nth(0).dispatch_event("change")
        sec.nth(1).fill(str(tout)); sec.nth(1).dispatch_event("change")
        page.wait_for_timeout(300)
        sum_text = page.locator(".trim-sum").inner_text()
        shot(page, "02-trim-modal-set.png")
        page.locator(".modal-foot .btn-primary").click()
        page.wait_for_timeout(1500)
        CN = page.locator(".cand:has-text('e_28')")
        note = CN.locator(".ctrim-note").inner_text() if CN.locator(".ctrim-note").count() else ""
        cdur = CN.locator(".cdur").inner_text()
        print("裁剪后卡片摘要:", note, "| 时长:", cdur, "| 短片段时保存禁用:", disabled_short)
        ok_card = note.startswith("取 ") and "–" in note
        shot(page, "03-candidate-trimmed.png", el=CN.first)

        # 4) 出片验证：任务页选择该框架，1 条
        goto(page, "任务后台")
        page.locator(".fw-row:has-text('C1验收框架')").first.click()
        page.locator(".fw-row:has-text('C1验收框架') .stepper button").nth(1).click()
        page.wait_for_timeout(400)
        page.locator(".task-start").click()
        page.wait_for_timeout(1000)
        tasks_list = api("/api/tasks?limit=2")
        tid = tasks_list[0]["id"]
        task = tasks_list[0]
        for _ in range(180):
            t = api(f"/api/tasks/{tid}")
            if t["status"] in ("done", "error", "cancelled"):
                task = t
                break
            time.sleep(1)
        results = api(f"/api/tasks/{tid}/results")
        print("任务:", tid, task["status"], "| 成片时长:", [r["duration"] for r in results])
        log = task.get("log") or ""
        ok_dur = bool(results) and abs(results[0]["duration"] - (tout - tin)) <= 0.3
        ok_log = "裁剪" in log
        seg = (results[0]["segments"] or [{}])[0] if results else {}
        ok_seg = abs(float(seg.get("duration") or 0) - (tout - tin)) <= 0.15
        print("CHECK card=", ok_card, "dur=", ok_dur, "log=", ok_log, "seg=", ok_seg)
        FAILS.extend(k for k, v in (("card", ok_card), ("dur", ok_dur), ("log", ok_log),
                                    ("seg", ok_seg)) if not v)
        page.locator(".tabs .tab:has-text('成片')").click()
        page.wait_for_timeout(1200)
        shot(page, "04-result-card.png")
        ctx.close()

        # 5) 1366 深色 + 1024 浅色：裁剪弹窗
        for width, theme in ((1366, "dark"), (1024, "light")):
            ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
            ctx.add_init_script(f"try {{ localStorage.setItem('wamx-theme','{theme}'); }} catch (e) {{}}")
            page = ctx.new_page()
            watch(page, f"c3-{width}-{theme}")
            goto(page, "框架库")
            open_fw_candidates(page)
            TRIM_BTN(page).click()
            page.wait_for_timeout(800)
            shot(page, f"05-trim-modal-{width}-{theme}.png")
            overflow = page.evaluate("() => document.documentElement.scrollWidth - "
                                     "document.documentElement.clientWidth")
            if overflow > 0:
                FAILS.append(f"overflow-{width}-{theme}:{overflow}")
            ctx.close()

        # 6) 清除裁剪（回整段）
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
        page = ctx.new_page()
        watch(page, "c3-clear")
        goto(page, "框架库")
        open_fw_candidates(page)
        TRIM_BTN(page).click()
        page.wait_for_timeout(600)
        clear_btn = page.locator(".modal-foot .btn-ghost", has_text="清除裁剪")
        has_clear = clear_btn.count() > 0
        if has_clear:
            clear_btn.first.click()
            page.wait_for_timeout(1400)
        note_after = page.locator(".cand:has-text('e_28') .ctrim-note").count()
        print("清除裁剪入口:", has_clear, "| 清除后摘要数:", note_after)
        if not has_clear or note_after != 0:
            FAILS.append("clear-trim")
        shot(page, "06-trim-cleared.png")
        ctx.close()
        browser.close()

    print("\nFAILS:", FAILS)
    print("CONSOLE ERRORS:", len(ERRORS))
    for e in ERRORS[:15]:
        print(" ", e)
    return 1 if FAILS or ERRORS else 0


if __name__ == "__main__":
    raise SystemExit(main())
