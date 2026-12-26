"""工作台回归。临时库验证分组补缺、计划数量、比例与任务成片联动。"""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from fixtures.seed_library import seed_minimal_library
import verify_p0_task_status as tasks

SHOTS = tasks.ROOT / 'work' / 'ui-shots' / 'production'


def seed(lib):
    seed_minimal_library(lib)
    with sqlite3.connect(lib / 'library.db') as db:
        db.execute("UPDATE frameworks SET name='山野系列'")
        fid = db.execute("INSERT INTO frameworks (name) VALUES ('户外保温杯')").lastrowid
        for i, name in enumerate(['开场引入', '产品展示', '卖点演示', '场景延伸', '片尾定格']):
            sid = db.execute("INSERT INTO slots (framework_id,name,position) VALUES (?,?,?)",
                             (fid, name, i)).lastrowid
            for pos, letter in enumerate(['a', '' if i == 2 else 'b', 'c']):
                db.execute("INSERT INTO candidates (slot_id,media_id,letter,position) VALUES (?,?,?,?)",
                           (sid, pos % 2 + 1, letter, pos))


def check_selection(page):
    for selector in ('.config-col .check input:checked + .box', '.swap-card.on', '.ratio-card.on'):
        target = page.locator(selector).first
        expect(target).to_be_visible()
        assert 'linear-gradient' in target.evaluate('el => getComputedStyle(el).backgroundImage'), selector
    assert page.locator('.ratio-card:not(.on)').first.evaluate(
        'el => getComputedStyle(el).backgroundImage') == 'none'


def exercise(page, port, lib):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(5500)
    page.goto(f'http://127.0.0.1:{port}/?frame=frameless')
    page.locator(".rail [aria-label='任务后台']").click()
    rows = page.locator('.config-col .fw-row')
    for i in range(2):
        rows.nth(i).locator('.fw-name').click()
        rows.nth(i).locator('.stepper input').fill('10')
        rows.nth(i).locator('.stepper input').press("Tab")
    page.locator('.ratio-card', has_text='16:9').click()
    page.locator('.swap-card', has_text='固定首条').click()
    page.locator('.swap-head-group button', has_text='B 组').click()
    expect(page.locator('.check-plan')).to_have_text("40 条成片")
    expect(page.locator('.check-card strong')).to_have_text('20 条缺少候选')
    expect(page.locator('.check-totals b').first).to_have_text('20 条')
    expect(page.locator('.check-notices small')).to_contain_text('10 条将使用跨比例素材')
    check_selection(page)
    page.screenshot(path=SHOTS / 'form.png')
    page.locator('.task-footer button', has_text='去补候选').click()
    expect(page.locator('.fw-cell[aria-pressed=true]')).to_have_text('待补')
    expect(page.locator('.fw-cell[aria-pressed=true]')).to_have_attribute('aria-label', '卖点演示 · b 组 · 0 个可用候选')
    for width, height in ((1280, 904), (1024, 720), (1366, 768)):
        page.set_viewport_size({'width': width, 'height': height})
        page.wait_for_timeout(350)
        assert page.locator('.fw-table-wrap').evaluate("el=>el.scrollHeight - el.clientHeight <= 2")
        assert page.locator('.fw-suggestion').bounding_box()['y'] + page.locator('.fw-suggestion').bounding_box()['height'] < height - 12
        page.screenshot(path=SHOTS / f'framework-{width}.png')
    page.locator('.fw-suggestion button', has_text='移至 b 组').click()
    expect(page.locator('.fw-cell[aria-pressed=true]')).to_have_text('1')
    page.locator('[data-page=fw] .content-head button', has_text='返回出片检查').click()
    expect(page.locator('.check-card strong')).to_have_text('框架检查通过')
    expect(page.locator('.check-totals b').first).to_have_text('40 条')
    page.locator('.ratio-mixed input').click(force=True)
    expect(page.locator('.check-card strong')).to_have_text('20 条缺少候选')
    page.locator('.ratio-mixed input').click(force=True)
    page.locator('.swap-head-group button', has_text='C 组').click()
    expect(page.locator('.check-card strong')).to_have_text('20 条缺少候选')
    for mode in ('轮换', '随机'):
        page.locator('.swap-card', has_text=mode).click()
        expect(page.locator('.swap-head-group button[aria-pressed=true]')).to_contain_text('C 组')
        expect(page.locator('.check-totals b').first).to_have_text('20 条')
    page.locator('.swap-head-group button', has_text='全部已分组').click()
    expect(page.locator('.check-totals b').first).to_have_text('40 条')
    rows.first.locator('.stepper input').fill('50')
    rows.first.locator('.stepper input').press("Tab")
    expect(page.locator('.check-card')).to_contain_text('单任务最多生成 100 条')
    page.locator('.task-next').click()
    expect(page.locator('.pd-start')).to_be_disabled()
    page.locator('.pd-close').click()
    rows.first.locator('.stepper input').fill('10')
    rows.first.locator('.stepper input').press("Tab")
    page.locator('.swap-card', has_text='固定首条').click()
    page.locator('.swap-head-group button', has_text='B 组').click()
    page.set_viewport_size({'width':1024,'height':720})
    page.evaluate("document.documentElement.setAttribute('data-theme','dark')")
    page.wait_for_timeout(450)
    check_selection(page)
    page.screenshot(path=SHOTS / 'form-dark.png')
    page.locator('[data-page=task] .content-head button', has_text='查看队列').click()
    expect(page.locator('.recent-grid button')).to_have_count(2)
    page.screenshot(path=SHOTS / 'queue.png')
    page.locator('.recent-grid button').first.click()
    page.keyboard.press('Escape')
    page.locator('.queue-recent button', has_text='查看全部').click()
    expect(page.locator('.r-card').first).to_be_visible()
    page.locator('[data-page=task] .content-head button', has_text='创建任务').click()
    expect(page.locator('.check-totals b').first).to_have_text('40 条')
    # 外部移动尚未重扫的源文件后，两框架的 b 组均不再可用。
    (lib/'media'/'fixture-clip-2.mp4').rename(lib/'media'/'moved.mp4')
    page.locator('[aria-label="重新检查文件"]').click()
    expect(page.locator('.check-totals b').first).to_have_text('0 条')
    expect(page.locator('.check-card strong')).to_have_text('40 条缺少候选')
    page.locator('.task-next').click()
    expect(page.locator('.pd-start')).to_be_disabled()
    page.locator('.pd-close').click()

    # 真实提交 1 个框架 × 1 条 × 2 种尺寸，并验证跨比例关闭时仅产出竖屏。
    rows.first.locator('.fw-name').click()
    rows.last.locator('.stepper input').fill('1')
    rows.last.locator('.stepper input').press("Tab")
    page.locator('.swap-head-group button', has_text='A 组').click()
    page.locator('.ratio-mixed-label').click()
    expect(page.locator('.check-plan')).to_have_text('2 条成片')
    expect(page.locator('.check-card strong')).to_have_text('1 条缺少候选')
    page.locator('.task-next').click()
    expect(page.locator('.pd-meta')).to_have_text('计划 2 条')
    expect(page.locator('.pd-foot-note')).to_contain_text('预计跳过 1 条')
    page.locator('.pd-start').click()
    submitted = page.locator('.task-row').first
    expect(submitted).to_contain_text('部分完成', timeout=30000)
    expect(submitted).to_contain_text('已生成 1 / 计划 2 · 跳过 1')
    expect(page.locator('.recent-grid button')).to_have_count(1)
    submitted.locator('.t-reason').click()
    expect(page.get_by_text('在 16:9 下无可用候选', exact=False).first).to_be_visible()
    assert not errors, errors


def main():
    SHOTS.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as root:
        tasks.CACHE = Path(root)
        lib = tasks.CACHE/'library'
        seed(lib)
        port = tasks.free_port()
        server = tasks.start_server(lib, port)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={'width':1280,'height':904})
                try:
                    exercise(page, port, lib)
                except Exception:
                    page.screenshot(path=SHOTS / 'error.png')
                    raise
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    print("PASS 任务检查、分组补缺、结果导航、源文件失效、多尺寸提交与部分完成")


if __name__ == '__main__':
    main()
