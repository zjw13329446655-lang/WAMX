# DEPRECATED(v4.63)：任务页改为「创建第一步 + C 全屏抽屉」后，本脚本依赖的 .pack-* / .task-start 等选择器已失效；
# 请用 work/audit/verify_v463_s3_ui.py、verify_v463_s4s5_ui.py、verify_v463_s8_ui.py。保留此文件仅用于历史版本回归。
"""v4.58 C1 UI 验收：任务页「输出与包装」面板 + 出片 + 封面卡 + 深/浅/1024 截图。

对 8799 临时实例（库副本）操作，不碰真实 library。
前置：
  1) cp -R library work/.cache/ui-lib && mkdir -p work/.cache/ui-out
  2) QCMIX_LIBRARY_DIR=$PWD/work/.cache/ui-lib QCMIX_OUTPUT_DIR=$PWD/work/.cache/ui-out QCMIX_PORT=8799 \
     .venv/bin/python work/audit/launch_c1_ui_server.py   # 后台起临时实例
用法：.venv/bin/python work/audit/verify_c1_ui.py
输出：work/ui-shots/c1-v4.58/*.png；进程内断言写 stdout（CHECK name==preview / cover / config）。
"""
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8799"
SHOTS = Path(__file__).resolve().parent.parent / "ui-shots" / "c1-v4.58"
SHOTS.mkdir(parents=True, exist_ok=True)
ERRORS: list[str] = []


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())["data"]


def seed_framework() -> int:
    """建一个只有 1 个槽位、2 个 a 组候选的干净框架（现有框架有空槽位会跳过出片）。"""
    fws = api("/api/frameworks")
    for f in fws:
        if f["name"] == "C1验收框架" and f["cand_count"] >= 1:
            return f["id"]
    fid = api("/api/frameworks", "POST", {"name": "C1验收框架"})["id"]
    sid = api(f"/api/frameworks/{fid}/slots", "POST", {"name": "钩子"})["id"]
    items = api("/api/media?kind=video&ratio=9:16&limit=4")["items"]
    ids = [m["id"] for m in items[:2]]
    api(f"/api/slots/{sid}/candidates", "POST", {"media_ids": ids})
    detail = api(f"/api/frameworks/{fid}")
    for c in detail["slots"][0]["candidates"]:
        api(f"/api/candidates/{c['id']}", "PATCH", {"letter": "a"})
    print("seeded framework", fid, "media", ids)
    return fid


def new_context(browser, width, height, theme):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(
        "try { localStorage.setItem('wamx-theme', '%s'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}" % theme
    )
    return ctx


def watch(page, tag):
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type in ("error",) else None)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))


def goto_task(page):
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_timeout(700)
    page.locator(".rail [aria-label='任务后台'], [aria-label='任务后台']").first.click()
    page.wait_for_timeout(900)


def shot(page, name, full=False):
    page.wait_for_timeout(350)
    path = SHOTS / name
    page.screenshot(path=str(path), full_page=full)
    print("shot", path)


def main() -> int:
    fid = seed_framework()
    with sync_playwright() as p:
        browser = p.chromium.launch()

        # ---------- 1366 浅色：收起 / 展开 / 交互出片 ----------
        ctx = new_context(browser, 1366, 768, "light")
        page = ctx.new_page()
        watch(page, "light-1366")
        goto_task(page)
        shot(page, "01-1366-light-collapsed.png")
        check1 = page.locator(".pack-sum").inner_text()
        print("summary:", check1)

        page.click(".pack-head")
        page.wait_for_timeout(700)
        page.evaluate("document.querySelector('.config-col').scrollTop = 99999")
        page.locator(".pack-panel").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        shot(page, "02-1366-light-open.png")
        page.locator(".pack-panel").screenshot(path=str(SHOTS / "02b-1366-light-panel.png"))
        preview_default = page.locator(".pack-preview").inner_text()
        print("preview(default):", preview_default)

        # 选框架 + 条数 1，让预览用真实框架名
        row = page.locator(".fw-row:has-text('C1验收框架')").first
        row.click()
        row.locator(".stepper button").nth(1).click()
        page.wait_for_timeout(600)
        preview_after_fw = page.locator(".pack-preview").inner_text()
        print("preview(after fw):", preview_after_fw)

        # 命名预设 → 带日期；预览应带 8 位日期
        page.select_option(".pack-select", "date")
        page.wait_for_timeout(800)
        preview_date = page.locator(".pack-preview").inner_text()
        print("preview(date):", preview_date)

        # 音量归一开、封面第 0.5 秒
        page.locator(".pack-switch-label").click()
        print("audio norm checked:", page.locator(".pack-switch-label input").is_checked())
        page.locator(".pack-seg").nth(1).locator("button:has-text('第 N 秒')").click()
        page.locator(".pack-sec").fill("0.5")
        page.locator(".pack-sec").dispatch_event("change")
        page.wait_for_timeout(400)
        page.evaluate("document.querySelector('.config-col').scrollTop = 99999")
        page.wait_for_timeout(300)
        shot(page, "03-1366-light-configured.png")
        page.locator(".pack-panel").screenshot(path=str(SHOTS / "03b-1366-light-panel-configured.png"))

        # 收起看摘要行
        page.click(".pack-head")
        page.wait_for_timeout(400)
        summary2 = page.locator(".pack-sum").inner_text()
        print("summary2:", summary2)
        print("CHECK summary no dup:", "封面封面" not in summary2 and "封面" in summary2)
        shot(page, "04-1366-light-collapsed-summary.png")

        # 开始出片
        page.click(".task-start")
        page.wait_for_timeout(1200)
        tid = None
        for _ in range(60):
            tasks = api("/api/tasks?limit=3")
            if tasks:
                tid = tasks[0]["id"]
                if tasks[0]["status"] in ("done", "error", "cancelled"):
                    break
            time.sleep(1)
        task = api(f"/api/tasks/{tid}")
        print("task:", task["id"], task["status"], (task.get("log") or "").replace("\n", " | ")[:400])
        results = api(f"/api/tasks/{tid}/results")
        print("results:", [(r["name"], r["cover"]) for r in results])
        cfg = task["config"][0]
        print("config opts:", {k: cfg.get(k) for k in
                               ("name_tpl", "audio_norm", "fill", "cover_mode", "cover_sec")})

        # 队列行 + 成片卡（封面帧）
        shot(page, "05-1366-light-queue.png")
        page.locator(".tabs .tab:has-text('成片')").click()
        page.wait_for_timeout(1200)
        shot(page, "06-1366-light-results-cover.png")
        new_card = page.locator(".r-card:has-text('20261209_C1验收框架')").first
        new_card.scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        new_card.screenshot(path=str(SHOTS / "06b-1366-light-cover-card.png"))
        card_src = new_card.locator(".thumb img").evaluate("e => e.currentSrc || e.src")
        print("new result card cover src:", card_src)
        api_cover = api(f"/api/tasks/{tid}/results")[0]["cover"]
        print("api cover:", api_cover, "| cover endpoint ok:", card_src.endswith("/cover"))
        expected_stem = preview_date.split("预览：")[-1].replace(".mp4", "").strip()
        ok_name = any(r["name"] == expected_stem for r in results)
        ok_cover = all(r["cover"] for r in results) and len(results) > 0
        ok_cfg = cfg.get("audio_norm") is True and cfg.get("cover_mode") == "sec" \
            and abs(float(cfg.get("cover_sec") or 0) - 0.5) < 1e-6 and cfg.get("fill") == "blur" \
            and str(cfg.get("name_tpl") or "").startswith("{日期}")
        print("CHECK name==preview:", ok_name, "| cover:", ok_cover, "| config:", ok_cfg)
        ctx.close()

        # ---------- 1366 深色 ----------
        ctx = new_context(browser, 1366, 768, "dark")
        page = ctx.new_page()
        watch(page, "dark-1366")
        goto_task(page)
        page.click(".pack-head")
        page.wait_for_timeout(700)
        page.evaluate("document.querySelector('.config-col').scrollTop = 99999")
        page.locator(".pack-panel").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        shot(page, "07-1366-dark-open.png")
        page.locator(".pack-panel").screenshot(path=str(SHOTS / "07b-1366-dark-panel.png"))
        page.click(".pack-head")
        page.wait_for_timeout(300)
        shot(page, "08-1366-dark-collapsed.png")
        ctx.close()

        # ---------- 1024 浅色 / 深色 ----------
        for theme in ("light", "dark"):
            ctx = new_context(browser, 1024, 768, theme)
            page = ctx.new_page()
            watch(page, f"{theme}-1024")
            goto_task(page)
            page.click(".pack-head")
            page.wait_for_timeout(700)
            page.evaluate("document.querySelector('.config-col').scrollTop = 99999")
            page.locator(".pack-panel").scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            shot(page, f"09-1024-{theme}-open.png", full=True)
            page.locator(".pack-panel").screenshot(path=str(SHOTS / f"09b-1024-{theme}-panel.png"))
            ctx.close()

        # ---------- 1024 视口下横向溢出检查 ----------
        ctx = new_context(browser, 1024, 768, "light")
        page = ctx.new_page()
        watch(page, "overflow-1024")
        goto_task(page)
        page.click(".pack-head")
        page.wait_for_timeout(600)
        overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        print("1024 horizontal overflow:", overflow)
        ctx.close()
        browser.close()

    print("\nCONSOLE ERRORS:", len(ERRORS))
    for e in ERRORS[:20]:
        print(" ", e)
    return 0 if not ERRORS else 1


if __name__ == "__main__":
    raise SystemExit(main())
