# DEPRECATED(v4.63)：任务页改为「创建第一步 + C 全屏抽屉」后，本脚本依赖的 .pack-* / .task-start 等选择器已失效；
# 请用 work/audit/verify_v463_s3_ui.py、verify_v463_s4s5_ui.py、verify_v463_s8_ui.py。保留此文件仅用于历史版本回归。
"""v4.60 C2 UI 验收：包装分区 + 素材库弹窗 + 上传/选择/管理 + 出片（水印/片尾 CTA）。

对 8799 临时实例（库副本）操作，不碰真实 library。
前置：
  1) cp -R library work/.cache/ui-lib && mkdir -p work/.cache/ui-out
  2) QCMIX_LIBRARY_DIR=$PWD/work/.cache/ui-lib QCMIX_OUTPUT_DIR=$PWD/work/.cache/ui-out QCMIX_PORT=8799 \
     .venv/bin/python work/audit/launch_c1_ui_server.py   # 后台起临时实例
用法：.venv/bin/python work/audit/verify_c2_ui.py
输出：work/ui-shots/c2-v4.60/*.png；断言写 stdout。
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
SHOTS = ROOT / "work" / "ui-shots" / "c2-v4.60"
SHOTS.mkdir(parents=True, exist_ok=True)
UPLOAD_PNG = ROOT / "work" / ".cache" / "c2" / "upload_test.png"
ERRORS: list[str] = []
FAILS: list[str] = []


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())["data"]


def seed_framework() -> int:
    fws = api("/api/frameworks")
    for f in fws:
        if f["name"] == "C1验收框架" and f["cand_count"] >= 1:
            return f["id"]
    raise RuntimeError("临时库缺少 C1验收框架，请先跑 verify_c1_ui.py 初始化")


def seed_assets() -> None:
    assets = api("/api/assets")
    names = {a["name"] for a in assets}
    if "wm_magenta" in names and "cta_blue" in names:
        return
    files = [ROOT / "work" / "cache" / "c2" / "wm_magenta.png",
             ROOT / "work" / "cache" / "c2" / "cta_blue.png"]
    for f in files:
        subprocess.run(["curl", "-s", "-o", "/dev/null", "-X", "POST", "-F", f"files=@{f}",
                        BASE + "/api/assets"], check=True)


def watch(page, tag):
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" else None)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))


def shot(page, name, full=False, el=None):
    page.wait_for_timeout(350)
    path = SHOTS / name
    if el is not None:
        el.screenshot(path=str(path))
    else:
        page.screenshot(path=str(path), full_page=full)
    print("shot", path.name)


def goto_task(page):
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_timeout(700)
    page.locator(".rail [aria-label='任务后台'], [aria-label='任务后台']").first.click()
    page.wait_for_timeout(900)


def scroll_pack(page):
    page.evaluate("document.querySelector('.config-col').scrollTop = 99999")
    page.locator(".pack-panel").scroll_into_view_if_needed()
    page.wait_for_timeout(250)


def main() -> int:
    fid = seed_framework()
    seed_assets()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
        ctx.add_init_script("try { localStorage.setItem('wamx-theme','light');"
                            "localStorage.setItem('wamx-task-advanced','open'); } catch (e) {}")
        page = ctx.new_page()
        watch(page, "c2-1366")
        goto_task(page)
        scroll_pack(page)
        shot(page, "01-panel-pack-empty.png", el=page.locator(".pack-panel"))

        # ── 水印：打开素材弹窗 → 上传 → 自动选中 → 再选回品红图 ──
        page.locator(".pack-panel .asset-thumb").nth(0).click()
        page.wait_for_timeout(500)
        shot(page, "02-asset-picker.png")
        before_n = len(api("/api/assets"))
        page.locator(".asset-file").set_input_files(str(UPLOAD_PNG))
        page.wait_for_timeout(1500)
        after = api("/api/assets")
        picked = page.locator(".pack-panel .pack-row:has-text('水印') .pack-hint").first.inner_text()
        print("upload: assets", before_n, "->", len(after), "| 自动选中:", picked)
        ok_upload = len(after) == before_n + 1 and picked.startswith("upload_test")
        # 上传后自动选中并关闭弹窗；重新打开选回 wm_magenta（像素验收需要固定颜色）
        page.locator(".pack-panel .asset-thumb").nth(0).click()
        page.wait_for_timeout(500)
        page.locator(".asset-item:has-text('wm_magenta')").first.click()
        page.wait_for_timeout(400)
        scroll_pack(page)
        shot(page, "03-wm-selected.png", el=page.locator(".pack-panel"))
        # 九宫格 → 右下；大小 → 大；透明度 → 高
        page.locator(".wm-cell").nth(8).click()
        page.locator(".seg:has-text('小')").first.locator("button").nth(2).click()  # 大
        page.locator(".seg:has-text('低')").first.locator("button").nth(2).click()    # 高
        page.wait_for_timeout(400)
        shot(page, "04-wm-position-size-opacity.png", el=page.locator(".pack-panel"))

        # ── 片尾 CTA：选图 → 2s ──
        page.locator(".pack-panel .asset-thumb").nth(1).click()
        page.wait_for_timeout(500)
        page.locator(".asset-item:has-text('cta_blue')").first.click()
        page.wait_for_timeout(400)
        page.locator(".seg:has-text('2s')").first.locator("button").nth(0).click()
        page.wait_for_timeout(300)
        scroll_pack(page)
        shot(page, "05-pack-configured.png", el=page.locator(".pack-panel"))

        # ── 设置里的「包装素材」管理弹窗 ──
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        scroll_pack(page)
        page.click(".pack-head")
        page.wait_for_timeout(400)
        summary = page.locator(".pack-sum").inner_text() if page.locator(".pack-sum").count() else ""
        print("collapsed summary:", summary)
        ok_summary = "水印开" in summary and "片尾2s" in summary
        shot(page, "06-page-task.png")

        # ── 出片 ──
        row = page.locator(".fw-row:has-text('C1验收框架')").first
        row.click()
        row.locator(".stepper button").nth(1).click()
        page.wait_for_timeout(500)
        page.click(".task-start")
        page.wait_for_timeout(1200)
        tid = None
        for _ in range(180):
            tasks = api("/api/tasks?limit=3")
            if tasks:
                tid = tasks[0]["id"]
                if tasks[0]["status"] in ("done", "error", "cancelled"):
                    break
            time.sleep(1)
        task = api(f"/api/tasks/{tid}")
        results = api(f"/api/tasks/{tid}/results")
        cfg = task["config"][0]
        print("task:", tid, task["status"], "| dur:", [r["duration"] for r in results])
        print("watermark cfg:", cfg.get("watermark"), "| cta cfg:", cfg.get("cta"))
        log = task.get("log") or ""
        print("log tail:", log.replace("\n", " | ")[-200:])

        res = results[0]
        rpath = Path(res["abs_path"])
        dur = utils.duration(rpath)
        W, H = int(res.get("width") or 0), int(res.get("height") or 0)
        if W <= 0 or H <= 0:
            vinfo = [x for x in utils.probe(rpath)["streams"] if x["codec_type"] == "video"][0]
            W, H = int(vinfo["width"]), int(vinfo["height"])
        ww = max(16, int(W * 0.25) // 2 * 2)
        wh = max(2, int(round(ww * 100 / 200 / 2) * 2))
        mx, my = max(8, round(W * 0.03)), max(8, round(H * 0.03))
        wx, wy = W - ww - mx, H - wh - my
        px = subprocess.run([
            utils.ffmpeg(), "-v", "error", "-ss", "1.0", "-i", str(rpath), "-frames:v", "1",
            "-vf", f"crop=1:1:{wx + ww // 2}:{wy + wh // 2},format=rgb24", "-f", "rawvideo", "-"],
            capture_output=True).stdout[:3]
        last = subprocess.run([
            utils.ffmpeg(), "-v", "error", "-sseof", "-0.4", "-i", str(rpath), "-frames:v", "1",
            "-vf", "crop=1:1:540:960,format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout[:3]
        # 无 CTA 的历史结果作为时长基线
        base_dur = None
        for t in api("/api/tasks?limit=40"):
            try:
                c = t.get("config")
                if isinstance(c, str):
                    c = json.loads(c)
                if c and not c[0].get("cta") and t["status"] == "done" and t["id"] != tid:
                    rs = api(f"/api/tasks/{t['id']}/results")
                    if rs:
                        base_dur = rs[0]["duration"]
                        break
            except Exception:
                continue
        print("base_dur:", base_dur, "| new dur:", round(dur, 2),
              "| TL px:", tuple(px), "| last frame px:", tuple(last))
        ok_wm = px[0] > 200 and px[1] < 60 and px[2] > 200  # 100% 品红水印
        ok_cta = last[2] > 120 and last[0] < 90 and last[1] < 90  # 片尾蓝底
        ok_dur = base_dur is not None and 1.5 <= (dur - base_dur) <= 2.6
        ok_cfg = (cfg.get("watermark") or {}).get("position") == 9 and cfg.get("cta", {}).get("seconds") == 2
        ok_log = "水印 9 号位" in log and "片尾 CTA 2s" in log
        print(f"CHECK wm={ok_wm} cta={ok_cta} dur={ok_dur} cfg={ok_cfg} log={ok_log} "
              f"upload={ok_upload} summary={ok_summary}")
        FAILS.extend(tag for tag, ok in (
            ("wm", ok_wm), ("cta", ok_cta), ("dur", ok_dur), ("cfg", ok_cfg),
            ("log", ok_log), ("upload", ok_upload), ("summary", ok_summary)) if not ok)

        # 队列 / 成片截图
        shot(page, "07-queue.png")
        page.locator(".tabs .tab:has-text('成片')").click()
        page.wait_for_timeout(1200)
        card = page.locator(".r-card:has-text('20261209_C1验收框架')").first
        if card.count():
            card.scroll_into_view_if_needed()
            shot(page, "08-result-card.png", el=card)
        ctx.close()

        # ── 设置 → 包装素材管理 弹窗 ──
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
        ctx.add_init_script("try { localStorage.setItem('wamx-theme','dark'); } catch (e) {}")
        page = ctx.new_page()
        watch(page, "c2-manage")
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(700)
        page.locator("[aria-label='更多']").first.click()
        page.wait_for_timeout(300)
        page.locator("[role='menuitem']:has-text('设置')").first.click()
        page.wait_for_timeout(400)
        page.locator(".set-row:has-text('包装素材') button").click()
        page.wait_for_timeout(800)
        shot(page, "09-manage-assets-dark.png")
        ctx.close()

        # ── 1366 / 1280 / 1024 × 浅/深：包装展开态元素截图 ──
        for width, theme in ((1366, "light"), (1366, "dark"), (1280, "light"),
                             (1024, "light"), (1024, "dark")):
            ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
            ctx.add_init_script(f"try {{ localStorage.setItem('wamx-theme','{theme}');"
                                f"localStorage.setItem('wamx-task-advanced','open'); }} catch (e) {{}}")
            page = ctx.new_page()
            watch(page, f"m{width}-{theme}")
            goto_task(page)
            scroll_pack(page)
            # 选一张水印 + 一张片尾，展示完整包装区
            page.locator(".pack-panel .asset-thumb").nth(0).click()
            page.wait_for_timeout(500)
            page.locator(".asset-grid .asset-item").first.click()
            page.wait_for_timeout(300)
            page.locator(".pack-panel .asset-thumb").nth(1).click()
            page.wait_for_timeout(500)
            page.locator(".asset-grid .asset-item").nth(1).click()
            page.wait_for_timeout(300)
            scroll_pack(page)
            shot(page, f"10-{width}-{theme}-pack.png", el=page.locator(".pack-panel"))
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
