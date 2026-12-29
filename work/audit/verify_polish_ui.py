"""成片页实测。从临时库获取预检数据，禁止生成工程、打开本机应用或发起导入。"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

import verify_delivery_ui as delivery
import verify_p0_task_status as tasks


def extra_rows(db, src):
    """多行成片只用于布局检查，共用同一个临时文件。"""
    subprocess.run([tasks.ffmpeg_bin(), "-v", "error", "-i", str(src), "-frames:v", "1",
                    str(db.parent / "thumb.jpg")], check=True)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE media SET thumb='thumb.jpg' WHERE id=1")
        conn.execute("UPDATE results SET cover='thumb.jpg' WHERE name='来源缺失'")
        tid = conn.execute("INSERT INTO tasks(name,config,status,progress,planned,total,done) "
                           "VALUES('多行成片','[]','done',1,18,18,18)").lastrowid
        conn.executemany(
            """INSERT INTO results(task_id,index_num,name,abs_path,duration,width,height,ratio,
                                  framework_id,segments)
               SELECT ?,?,?,abs_path,duration,width,height,ratio,framework_id,segments
               FROM results WHERE name='章节定位'""",
            ((tid, i, f"样片 {i + 1:02d}") for i in range(18)))


def screenshot(page, dest, name, panel):
    expect(panel).to_be_visible()
    # 关闭预览后的卡片回缩由独立计时器回收，禁用截图动画不会自动移除它。
    expect(page.locator(".shared-card, .shared-thumb")).to_have_count(0, timeout=1800)
    panel.evaluate("""async el => {
        const finite = el.getAnimations().filter(a => isFinite(a.effect.getTiming().iterations));
        await Promise.allSettled(finite.map(a => a.finished));
    }""")
    page.screenshot(path=dest / f"{name}.png", animations="disabled")
    assert panel.evaluate("""box => {
        const r = box.getBoundingClientRect();
        return r.left >= -1 && r.top >= -1 && r.bottom <= innerHeight+1 && r.right <= innerWidth+1 &&
          (box.matches('[role=toolbar]') || [box, ...box.querySelectorAll('.modal-body,.preview-side')]
            .every(el => el.scrollWidth <= el.clientWidth+1));
    }"""), (name, panel.bounding_box())


def dock_style(dock, tick):
    expect(dock).to_be_visible()
    expect(tick.locator("svg")).to_have_css("opacity", "1")
    gradient = tick.evaluate("e => getComputedStyle(e).backgroundImage")
    assert "gradient" in gradient, gradient
    style = dock.evaluate("""bar => {
      const read = (el, props) => props.map(k => getComputedStyle(el)[k]);
      const face = bar.querySelector('.lib-dock-tool:not(.is-active) .lib-dock-face');
      return [
        ...read(bar,['backgroundColor','boxShadow','backdropFilter']),
        ...read(face,['backgroundImage','borderRadius']),
        ...read(face.querySelector('svg'),['width','height','stroke'])
      ];
    }""")
    sizes = dock.evaluate("""bar => [parseFloat(getComputedStyle(bar).borderRadius),
        parseFloat(getComputedStyle(bar.querySelector('.lib-dock-face')).width)]""")
    return gradient, tick.evaluate("e => getComputedStyle(e).color"), style, sizes


def library(page, dest):
    lib = page.locator("[data-page=lib]")
    expect(lib.locator(".media-collection .card")).to_have_count(2)
    lib.get_by_role("button", name="多选", exact=True).click()
    lib.get_by_role("button", name="全选", exact=True).click()
    dock = lib.locator(".lib-selection-dock[role=toolbar]")
    screenshot(page, dest, "01-素材库多选", dock)
    baseline = dock_style(dock, lib.locator(".card.sel .card-check").first)
    page.keyboard.press("Escape")
    expect(dock).to_be_hidden()
    return baseline


def results(page, dest, baseline):
    cards = page.locator(".r-card")
    expect(cards).to_have_count(3)
    page.locator(".tab-tools").get_by_role("button", name="多选", exact=True).click()
    count = page.locator(".res-footer-count")
    expect(count).to_have_text("已选 0 / 3")
    expect(page.get_by_role("toolbar", name="成片批量操作")).to_have_count(0)
    cards.first.click()
    dock = page.locator(".lib-selection-dock[role=toolbar]:visible")
    selected = page.locator(".r-card.selected[aria-pressed=true]")
    expect(selected).to_have_count(1)
    expect(count).to_have_text("已选 1 / 3")
    screenshot(page, dest, "02-成片多选", dock)
    actual = dock_style(dock, selected.locator(".r-check"))
    assert baseline[:-1] == actual[:-1], (baseline, actual)
    # 小窗口成片栏有更紧凑的按钮间距，图标尺寸与颜色仍须完全相同。
    tol = 5 if page.viewport_size["width"] <= 1120 else 0
    assert all(abs(x-y) <= tol for x, y in zip(baseline[-1], actual[-1])), (baseline, actual)
    for name in ("重命名", "回传素材库", "发送到剪映", "导出清单", "删除"):
        expect(dock.get_by_role("button", name=re.compile(name))).to_be_enabled()
    tools = dock.locator("button.lib-dock-tool:enabled")
    assert tools.evaluate_all("""buttons => buttons.every(el => {
       const r = el.getBoundingClientRect();
       return el.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2));
    })"""), "成片操作被遮挡"
    tools.first.focus()
    page.keyboard.press("ArrowRight")
    expect(tools.nth(1)).to_be_focused()
    page.keyboard.press("End")
    expect(tools.last).to_be_focused()
    # 使用真实确认弹窗，始终点取消，确保无副作用并保留原选择。
    for label, title in (("重命名", "批量重命名 · 1 条成片"), ("回传素材库", "回传素材库"),
                         ("删除", "删除 1 条成片")):
        dock.get_by_role("button", name=re.compile(label)).click()
        confirm = page.get_by_role("dialog", name=title)
        expect(confirm).to_be_visible()
        if label == "删除":
            expect(confirm.locator("input[type=checkbox]")).not_to_be_checked()
        confirm.get_by_role("button", name="取消", exact=True).click()
        expect(confirm).to_be_hidden()
        expect(count).to_have_text("已选 1 / 3")
    send = dock.get_by_role("button", name=re.compile("发送到剪映"))
    send.hover()
    expect(send.locator(".lib-dock-blip")).to_have_css("opacity", "1")
    screenshot(page, dest, "03-成片悬停", dock)
    page.keyboard.press("ControlOrMeta+a")
    expect(selected).to_have_count(3)
    expect(count).to_have_text("已选 3 / 3")
    send.click()
    panel = page.locator(".jy-box")
    expect(panel.locator(".jy-row")).to_have_count(3)
    expect(panel).to_contain_text("不可用")
    expect(panel).to_contain_text("没有完整剪辑记录")
    expect(panel.locator(".btn-primary")).to_be_disabled()
    # 一条只含章节坐标，一条来源失效，只有估算记录可在核对警告后继续。
    expect(panel.locator(".ui-jy-chip.is-block")).to_have_text("阻断不可发 2")
    expect(panel.locator(".ui-jy-chip.is-warn")).to_have_text("含警告 1")
    expect(panel.locator(".btn-primary")).to_have_text("仅继续可用项（1）")
    screenshot(page, dest, "04-混合预检", panel)
    panel.get_by_role("checkbox").check()
    expect(panel.locator(".btn-primary")).to_be_enabled()
    panel.get_by_role("button", name="取消", exact=True).click()
    expect(selected).to_have_count(3)
    page.keyboard.press("Escape")
    expect(dock).to_be_hidden()
    expect(selected).to_have_count(0)


def long_list(page, dest):
    page.locator(".task-side-panel .tab", has_text="最近任务").click()
    page.locator(".task-row", has_text="多行成片").get_by_role("button", name="查看成片").click()
    cards = page.locator(".r-card")
    expect(cards).to_have_count(18)
    page.locator(".tab-tools").get_by_role("button", name="多选", exact=True).click()
    cards.first.click()
    footer = page.locator(".res-selection-footer")
    dock = footer.get_by_role("toolbar", name="成片批量操作")
    expect(footer).to_be_in_viewport(ratio=.98)
    before = dock.bounding_box()
    cards.last.evaluate("el => el.scrollIntoView({block:'end',behavior:'instant'})")
    # 最后一排还要能继续向上滚动，直到卡片和浮坞不再重叠。
    cards.last.evaluate("""el => {
        let box=el.parentElement;
        while (box && !/auto|scroll/.test(getComputedStyle(box).overflowY)) box=box.parentElement;
        if (box) box.scrollTo({top:box.scrollHeight,behavior:'instant'});
    }""")
    screenshot(page, dest, "09-多行成片末排", dock)
    after = dock.bounding_box()
    last = cards.last.bounding_box()
    assert abs(before["y"] - after["y"]) < 2, (before, after)
    assert last["y"] + last["height"] <= after["y"] + 1, (last, after)
    expect(cards.last).to_be_in_viewport(ratio=.98)
    footer.get_by_role("button", name="全选", exact=True).click()
    expect(footer.locator(".res-footer-count")).to_have_text("已选 18 / 18")
    footer.get_by_role("button", name="取消", exact=True).click()
    expect(footer).to_be_hidden()


def chapters(page, dest, preview):
    page.locator(".r-card", has_text="章节定位").click()
    items = preview.locator(".seg-item")
    expect(items).to_have_count(3)
    video = preview.locator(".video-area video")
    page.wait_for_function("document.querySelector('.video-area video')?.readyState >= 2")
    meta = preview.locator(".preview-side .res-pv-meta-row")
    expect(meta).to_contain_text(re.compile(r"00:06\.00.*9:16.*3 段", re.S))
    assert meta.evaluate("""el => new Set(
      [...el.querySelectorAll('span')].map(s=>Math.round(s.getBoundingClientRect().y))
    ).size === 1""")
    expect(preview.locator(".modal-head").get_by_role("button", name="在剪映中编辑")).to_be_visible()
    expect(items.first).to_contain_text("来源 #1")
    expect(preview).not_to_contain_text("估算")
    bar = preview.get_by_role("group", name="成片章节进度条")
    main = bar.locator("button[aria-pressed]")
    expect(main).to_have_count(3)
    main.first.click()
    expect(items.first).to_have_attribute("aria-pressed", "true")
    assert abs(video.evaluate("e => e.currentTime") - .9) < .06
    main.last.press("Enter")
    expect(items.last).to_have_attribute("aria-pressed", "true")
    assert abs(video.evaluate("e => e.currentTime") - 1.84) < .002
    items.nth(1).click()
    expect(main.nth(1)).to_have_attribute("aria-pressed", "true")
    assert abs(video.evaluate("e => e.currentTime") - 1.4) < .002
    screenshot(page, dest, "05-成片预览", preview.locator(".modal-box"))
    video.evaluate("e => e.currentTime = 1.6")
    expect(preview.locator("[aria-pressed=true].seg-item,[aria-pressed=true].ui-chapter-seg")).to_have_count(0)
    preview.get_by_role("button", name="关闭").click()


def precheck(page, dest, preview):
    panel = page.locator(".jy-box")
    launch = preview.get_by_role("button", name="在剪映中编辑")
    send = panel.locator(".modal-foot .btn-primary")
    cancel = panel.get_by_role("button", name="取消", exact=True)
    warning = panel.locator("input[type=checkbox]")
    close = preview.get_by_role("button", name="关闭")
    page.locator(".r-card", has_text="来源缺失").click()
    launch.click()
    expect(panel.locator(".jy-row")).to_contain_text("不可用")
    expect(send).to_be_disabled()
    expect(panel.get_by_role("button", name="重新检查")).to_be_enabled()
    screenshot(page, dest, "06-素材失效", panel)
    details = panel.locator("details.jy-details")
    expect(details.locator("p").first).not_to_be_visible()
    details.locator("summary").click()
    expect(details.locator("p").first).to_be_visible()
    expect(details).to_contain_text("完整候选源文件")
    expect(details).to_contain_text("保留工程包")
    cancel.click()
    close.click()

    page.locator(".r-card", has_text="历史估算").click()
    expect(preview).to_contain_text("估算")
    launch.click()
    expect(panel.locator(".jy-row")).to_contain_text("没有完整剪辑记录")
    expect(warning).not_to_be_checked()
    expect(send).to_be_disabled()
    screenshot(page, dest, "07-警告待确认", panel)
    warning.check()
    expect(send).to_be_enabled()
    cancel.click()
    launch.click()
    expect(warning).not_to_be_checked()
    expect(send).to_be_disabled()
    cancel.click()
    close.click()

    page.locator(".task-side-panel .tab", has_text="最近任务").click()
    page.locator(".task-row", has_text="仅竖版").get_by_role("button", name="查看成片").click()
    page.locator(".r-card").click()
    launch.click()
    expect(send).to_have_text("生成并发送")
    expect(send).to_be_enabled()
    expect(warning).to_have_count(0)
    screenshot(page, dest, "08-可发送", panel)
    cancel.click()
    close.click()


def run(page, base, dest, theme, nav):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def local_only(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(base + "/"):
            return route.abort()
        if ("/jianying/" in path and not re.fullmatch(r"/api/tasks/\d+/jianying/preview", path)
                or path.endswith(("/open", "/dispatch", "/claim", "/finish", "/batch-delete",
                                  "/batch-to-library", "/batch-rename"))):
            errors.append(path)
            return route.abort()
        return route.continue_()

    page.route("**/*", local_only)
    page.set_default_timeout(8000)
    page.add_init_script(f"""localStorage.setItem('wamx-theme', '{theme}');
        localStorage.setItem('wamx-nav', '{nav}');
        localStorage.setItem('wamx-side', 'open');""")
    tasks.open_fixture_url(page, base + "/?shell=tauri&frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    expect(page.locator("html")).to_have_attribute("data-theme", theme)
    # 只在浏览器加载之后提供一个拒绝所有命令的壳替身，绝不链接真实桌面桥。
    page.evaluate("""() => {
      window.denied = [];
      window.__TAURI__ = {core:{async invoke(cmd) { window.denied.push(cmd); throw Error(cmd) }}};
    }""")
    baseline = library(page, dest)
    page.locator(f".{nav} [aria-label=任务后台]").click()
    page.locator("[data-page=task] .content-head button", has_text="查看队列").click()
    page.locator(".task-row", has_text="历史成片").get_by_role("button", name="查看成片").click()
    results(page, dest, baseline)
    preview = page.locator("[aria-labelledby=preview-title]")
    chapters(page, dest, preview)
    precheck(page, dest, preview)
    long_list(page, dest)
    assert not errors, errors
    denied = page.evaluate("window.denied")
    assert not denied, denied
    print("PASS", dest.name, "多选与勾选同款、章节联动、剪映预检、无派发")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", type=Path)
    from tempfile import TemporaryDirectory
    scratch = TemporaryDirectory(prefix="wamx-ui-")
    shots = (parser.parse_args().shots or Path(scratch.name)).resolve()
    shots.mkdir(parents=True, exist_ok=True)
    root = tasks.CACHE = Path(mkdtemp(dir=shots, prefix="fixture-"))
    db = root / "lib" / "library.db"
    (root / "data").mkdir()
    os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), WAMX_DATA_ROOT=str(root / "data"),
                      QCMIX_LIBRARY_DIR=str(db.parent), QCMIX_OUTPUT_DIR=str(root / "out"),
                      WAMX_JY_SESSION="", WAMX_UPDATE_DISABLE="1")
    src = root / "测试原件.mp4"
    tasks.make_video(src, 180, 320, seconds=6)
    port = tasks.free_port()
    with tasks.clip_server(db.parent, port):
        delivery.seed(root, port, db, src)
        extra_rows(db, src)
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            for width, height, nav in ((1024, 700, "dock"), (1366, 800, "rail"),
                                       (1024, 700, "rail"), (1366, 800, "dock")):
                for theme in ("light", "dark"):
                    dest = shots / f"{width}x{height}-{theme}-{nav}"
                    dest.mkdir(exist_ok=True)
                    with browser.new_context(viewport=dict(width=width, height=height),
                                             color_scheme=theme, service_workers="block") as context:
                        page = context.new_page()
                        try:
                            run(page, f"http://127.0.0.1:{port}", dest, theme, nav)
                        except Exception:
                            page.screenshot(path=dest / "失败.png", animations="disabled")
                            raise


if __name__ == "__main__":
    main()
