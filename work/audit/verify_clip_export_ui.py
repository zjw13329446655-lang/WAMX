"""0.9.12 T17/T18/T22。隔离服务和真实浏览器，桌面目录选择器用替身。"""
from __future__ import annotations

import gc
import os
import shutil
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as tasks

ROOT = Path(__file__).resolve().parents[2]


def exercise(page, url: str, target: Path):
    errors, writes = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda req: writes.append(req.url) if req.method in ("POST", "PUT") else None)
    page.set_default_timeout(15000)
    tasks.open_fixture_url(page, url)
    page.locator("#splash").wait_for(state="hidden")
    page.evaluate("""target => window.__TAURI__ = {core:{async invoke(cmd, args) {
        if (cmd !== "plugin:dialog|open" || !args.options.directory || args.options.multiple) throw Error();
        return target;
    }}}""", str(target))
    page.locator(".media-collection .card", has_text="裁剪 01").first.dblclick()
    page.locator(".review-head").get_by_text("导出 MP4", exact=True).click()
    dialog = page.locator(".clip-export")
    expect(dialog).to_contain_text("3.33 秒")
    expect(dialog.get_by_label("本次目录")).to_be_focused()
    dialog.get_by_label("本次目录").fill(str(target))
    name = dialog.get_by_label("文件名")
    name.fill("NUL")
    expect(dialog.get_by_role("alert")).to_contain_text("保留名")
    name.fill("展示片段")
    expect(dialog).to_contain_text("展示片段_2.mp4")
    expect(dialog).to_contain_text("重扫")
    for w, h in ((1024, 700), (1366, 768)):
        page.set_viewport_size(dict(width=w, height=h))
        for theme in ("light", "dark"):
            page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
            assert dialog.locator(".modal-box").evaluate("""el => {
              const r = el.getBoundingClientRect(), b = el.querySelector('.modal-body');
              return r.top >= 0 && r.bottom <= innerHeight && b.scrollWidth <= b.clientWidth;
            }""")
            if dest := os.environ.get("WAMX_CLIP_EVIDENCE"):
                page.screenshot(path=Path(dest) / f"export-{theme}-{w}.png", animations="disabled")
    button = dialog.get_by_role("button", name="导出 MP4")
    expect(button).to_be_enabled()
    # 在预检和实际导出之间移走目标目录，已保存的草稿和入口应可恢复。
    moved = target.with_name("离线")
    target.rename(moved)
    button.click()
    expect(dialog).to_contain_text("导出失败", timeout=10000)
    expect(name).to_have_value("展示片段")
    expect(dialog.get_by_label("本次目录")).to_have_value(str(target))
    assert not target.exists()
    moved.rename(target)
    dialog.get_by_role("button", name="重新检查目录", exact=True).click()
    expect(button).to_be_enabled()
    button.click()
    expect(dialog).to_contain_text("导出完成", timeout=20000)
    expect(dialog).to_contain_text("展示片段_2.mp4")
    assert (target / "展示片段.mp4").read_bytes() == b"keep"
    assert (target / "展示片段_2.mp4").stat().st_size > 1024
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(page.locator(".review")).to_be_visible()
    # 素材库右键进入同一工具。确认只读文件夹选择结果，不触发任务设置路径。
    page.keyboard.press("Escape")
    expect(page.locator(".review")).to_have_count(0)
    page.locator(".media-collection .card", has_text="裁剪 01").first.click(button="right")
    page.locator(".lib-popup").get_by_text("导出片段为 MP4", exact=True).click()
    dialog.get_by_text("选择文件夹", exact=True).click()
    expect(dialog.get_by_label("本次目录")).to_have_value(str(target))
    expect(button).to_be_enabled()
    dialog.get_by_text("取消", exact=True).click()
    expect(dialog).to_have_count(0)
    assert sum(u.endswith("/clip-exports/start") for u in writes) == 2
    assert not any(u.endswith("/settings/output") for u in writes)
    assert not errors, errors
    print("PASS Chromium 1024×700 / 1366×768 明暗、快速查看、右键菜单、重名预览、保留名、目标目录离线、重试、真实导出、Esc、模拟选择器，默认输出目录无写入")


def standalone(page, path):
    page.goto(path.as_uri())
    video = page.locator("video")
    video.evaluate("async v => { v.muted = true; await v.play(); }")
    page.wait_for_function("document.querySelector('video').currentTime > 0.25", timeout=6000)
    info = video.evaluate("""v => {
        const data = [v.videoWidth, v.videoHeight, v.duration];
        v.currentTime = v.duration - 0.2;
        return data;
    }""")
    page.wait_for_function("document.querySelector('video').ended", timeout=6000)
    assert info[:2] == [720, 1280] and abs(info[2] - 3.33) < .05, info
    print("PASS 关闭服务、移走原片后，独立 Chromium 播放器从磁盘打开 MP4，实播、跳转和播至尾部", info)


def main():
    with TemporaryDirectory(prefix="wamx-export-ui-") as td:
        tmp = Path(td).resolve()
        tasks.CACHE = tmp
        os.environ.update(QCMIX_DATA_ROOT=str(tmp), QCMIX_LIBRARY_DIR=str(tmp / "lib"),
                          QCMIX_OUTPUT_DIR=str(tmp / "out"), WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        sys.path.insert(0, str(ROOT / "backend"))
        from qcmix import clips, db, library
        target = tmp / "成品位置"
        target.mkdir()
        (target / "展示片段.mp4").write_bytes(b"keep")
        src = tmp / "产品展示 01.mp4"
        shutil.copyfile(ROOT / "samples" / "sample_source.mp4", src)
        db.init_db()
        with closing(db.connect()) as conn:
            mid = library.import_file(conn, src, make_thumb_img=False)
            conn.execute("INSERT INTO scan_roots(dir) VALUES(?)", (str(target),))
            conn.commit()
            clips.save(conn, dict(media_id=mid, start=1.23, end=4.56))
        # Windows 上释放 init_db 内部连接的循环引用，避免清理时锁住临时库。
        gc.collect()
        port = tasks.free_port()
        service = tasks.start_server(tmp / "lib", port)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1024, "height": 700})
                try:
                    exercise(page, f"http://127.0.0.1:{port}/?shell=tauri", target)
                    page.close()
                    service.terminate()
                    service.wait(timeout=10)
                    src.rename(src.with_suffix(".moved"))
                    standalone(browser.new_page(), target / "展示片段_2.mp4")
                finally:
                    browser.close()
        finally:
            if service.poll() is None:
                service.terminate()
                service.wait(timeout=10)


if __name__ == "__main__":
    main()
