"""隔离素材库的输出预设 UI 验收。真实保存、重新加载、双框架任务与回退。"""
from __future__ import annotations

import argparse
from contextlib import closing
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as tasks
from fixtures.seed_library import seed_minimal_library


def run(page, port, shots):
    errors, submitted = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: submitted.append(req.post_data_json)
            if req.method == "POST" and req.url.endswith("/api/tasks") else None)
    page.set_default_timeout(6500)
    page.add_init_script("""localStorage.setItem('wamx-nav','rail');
        localStorage.setItem('wamx-motion','reduce');localStorage.setItem('wamx-theme','light')""")
    preset = page.locator("select[aria-label=输出预设]")
    scope = page.locator("select[aria-label=预设范围]")
    naming = page.locator("select[aria-label=命名预设]")
    drawer = page.locator(".pack-drawer")
    key = "/api/settings/pack-presets"
    def persisted():
        return tasks.req(port, "GET", key)[1]["data"]
    def choose():
        tasks.open_fixture_url(page, f"http://127.0.0.1:{port}/")
        page.locator(".rail [aria-label=任务后台]").click()
        page.locator(".config-col .fw-row").first.click()
        page.locator(".config-col .fw-row").nth(1).click()
        page.locator(".task-next").click()
        expect(scope).to_be_enabled()
        expect(page.locator(".pd-start")).to_be_enabled()

    def name(button, title):
        drawer.get_by_role("button", name=button, exact=True).click()
        page.locator("#name-input").fill(title)
        with page.expect_response(lambda res: res.url.endswith(key) and res.request.method == "PUT") as update:
            page.locator("#name-input").press("Enter")
        assert update.value.ok, update.value.text()
        expect(preset).to_be_enabled()
        expect(preset.locator("option:checked")).to_have_text(title)
        return preset.input_value()

    def select(section):
        page.locator(".pd-nav-item[data-sec=" + section + "]").click()

    def confirm():
        with page.expect_response(lambda res: res.url.endswith(key) and res.request.method == "PUT") as update:
            page.locator("[aria-labelledby=confirm-title] .modal-foot button").last.click()
        assert update.value.ok, update.value.text()
        expect(preset).to_be_enabled()

    try:
        choose()
        expect(preset).to_have_value("")
        naming.select_option("date")
        page.locator(".pd-sec .switch").first.click()
        unified = name("保存为预设", "日常发布")
        assert persisted()["bindings"] == {"global": unified}
        scope.select_option("2")
        expect(naming).to_have_value("date")
        naming.select_option("short")
        select("visual")
        drawer.get_by_role("button", name="黑边", exact=True).click()
        select("subtitle")
        drawer.locator("label.switch").filter(has=page.locator("input[aria-label=原片字幕遮挡]")).click()
        select("spec")
        scope.select_option("")
        expect(naming).to_have_value("date")
        scope.select_option("2")
        expect(naming).to_have_value("short")
        second = name("保存为预设", "竖屏商品")
        assert persisted()["bindings"] == {"global": unified, "2": second}
        name("重命名当前预设", "商品展示")
        naming.select_option("custom")
        tpl = drawer.locator("input[aria-label=命名模板]").last
        tpl.fill("展示_{条目}_{序号}")
        drawer.get_by_role("button", name="更新当前预设").click()
        confirm()
        expect(drawer.locator(".pd-preset-status")).to_have_count(0)
        expect(drawer.locator(".pd-file")).to_contain_text("展示_")
        page.screenshot(path=shots/"presets.png")
        print("PASS 统一及单框架保存、改名更新和草稿隔离", flush=True)
        choose()
        expect(preset).to_have_value(unified)
        scope.select_option("2")
        expect(preset).to_have_value(second)
        expect(tpl).to_have_value("展示_{条目}_{序号}")
        page.set_viewport_size({"width": 1024, "height": 700})
        page.evaluate("document.documentElement.setAttribute('data-theme','dark')")
        select("visual")
        expect(drawer.get_by_role("button", name="黑边", exact=True)).to_have_class("on")
        assert drawer.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
        page.screenshot(path=shots/"presets-small.png")
        with page.expect_response(lambda res: res.url.endswith("/api/tasks") and res.request.method == "POST") as task:
            drawer.locator(".pd-start").click()
        assert task.value.ok, task.value.text()
        tid = task.value.json()["data"]["id"]
        data = submitted[-1]
        assert data["subtitle"]["block"]["en"]
        items = {it["framework_id"]: it for it in data["items"]}
        assert items[1]["fill"] == "blur" and items[1]["name_tpl"].startswith("{日期}")
        assert items[2]["fill"] == "black" and items[2]["name_tpl"] == "展示_{条目}_{序号}"
        assert not items[2]["subtitle"]["block"]["en"] and "subtitle" not in items[1]
        assert all(it["audio_norm"] and it["count"] == 1 for it in items.values())
        expect(drawer).to_have_count(0)
        print("PASS 重启恢复、小屏、两套配置同批提交", flush=True)
        choose()
        scope.select_option("2")
        with page.expect_response(lambda res: res.url.endswith(key) and res.request.method == "PUT"):
            preset.select_option("")
        expect(naming).to_have_value("date")
        assert persisted()["bindings"] == {"global": unified}
        with page.expect_response(lambda res: res.url.endswith(key) and res.request.method == "PUT"):
            preset.select_option(second)
        expect(naming).to_have_value("custom")
        drawer.get_by_role("button", name="删除当前预设").click()
        confirm()
        expect(naming).to_have_value("date")
        assert len(persisted()["profiles"]) == 1 and persisted()["bindings"] == {"global": unified}
        print("PASS 恢复跟随、套用、删除和绑定解除", flush=True)
        finished = tasks.wait_task(port, tid, timeout=90)
        assert finished["status"] == "done", finished
        results = tasks.get_results(port, tid)
        assert len(results) == 2 and any(r["name"].startswith("展示_") for r in results), results
        print("PASS 两条真实成片", flush=True)
        # 模拟另一个窗口保存同一份配置，旧 revision 不得覆盖已有预设或丢失未保存草稿。
        saved = persisted()
        assert tasks.req(port, "PUT", key, saved)[0] == 200
        naming.select_option("short")
        drawer.get_by_role("button", name="保存为预设").click()
        page.locator("#name-input").fill("并发草稿")
        page.locator("#name-input").press("Enter")
        expect(drawer.locator(".pd-preset-error")).to_be_visible()
        drawer.get_by_role("button", name="重试").click()
        expect(preset).to_be_enabled()
        expect(naming).to_have_value("short")
        assert persisted()["profiles"] == saved["profiles"]
        print("PASS 并发写入冲突，重新加载时保留本次草稿", flush=True)
        # 再次刷新，确认预设已删除但任务历史仍按出片时的配置重跑。
        choose()
        page.keyboard.press("Escape")
        page.locator('[data-page="task"] .content-head button', has_text="查看队列").click()
        page.locator(".task-row").first.locator(".task-rerun").click()
        expect(page.locator(".replay-start")).to_be_enabled()
        expect(page.locator(".replay-item").filter(has_text="新品展示").first).to_contain_text("字幕遮挡关")
        with page.expect_response(lambda res: res.url.endswith("/api/tasks") and res.request.method == "POST") as rerun:
            page.locator(".replay-start").click()
        assert rerun.value.ok, rerun.value.text()
        config = {it["framework_id"]: it for it in submitted[-1]["items"]}
        assert config[2]["name_tpl"] == "展示_{条目}_{序号}" and config[2]["fill"] == "black"
        assert config[2]["music"] == {} and not config[2]["subtitle"]["block"]["en"]
        assert "subtitle" not in config[1] and submitted[-1]["subtitle"]["block"]["en"]
        replay_id = rerun.value.json()["data"]["id"]
        assert tasks.wait_task(port, replay_id, timeout=90)["status"] == "done"
        assert len(tasks.get_results(port, replay_id)) == 2
        print("PASS 删除预设后历史任务按原配置再出两条成片", flush=True)
        assert not errors, errors
    except Exception:
        print("页面错误", errors, page.locator(".plan-row").all_text_contents()[:2], flush=True)
        page.screenshot(path=shots/"error.png")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", type=Path)
    scratch = TemporaryDirectory(prefix="wamx-ui-")
    shots = (parser.parse_args().shots or Path(scratch.name)).resolve()
    shots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=shots,prefix="pack-ui-") as tmp:
        tasks.CACHE = root = Path(tmp).resolve()
        lib, port = root/"lib", tasks.free_port()
        (root/"data").mkdir()
        os.environ.update(QCMIX_DATA_ROOT=str(root/"data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root/"out"), WAMX_UPDATE_DISABLE="1")
        seed_minimal_library(lib)
        with closing(sqlite3.connect(lib/"library.db")) as db, db:
            db.execute("UPDATE frameworks SET name='日常分享'")
            db.execute("INSERT INTO frameworks(name) VALUES('新品展示')")
            db.execute("INSERT INTO slots(framework_id,name,position) VALUES(2,'展示',0)")
            db.execute("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES(2,2,'a',0)")
        with tasks.clip_server(lib, port):
            with sync_playwright() as pw, pw.chromium.launch() as browser:
                run(browser.new_page(viewport=dict(width=1366, height=800)), port, shots)


if __name__ == "__main__":
    main()
