"""多选浮坞 A 方案。仅测实际渲染和指针命中，WAMX_DOCK_SHOTS 可选保存整窗截图。"""
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from verify_interactions_ui import seed_minimal_library, server


LABELS = ["快速查看", "添加标签", "移动到文件夹", "加入框架", "设为五星", "批量重命名", "更多操作"]
COUNT = 28  # 两种视图均需滚动，低于一页素材的加载上限。


def populate(lib):
    seed_minimal_library(lib)
    with closing(sqlite3.connect(lib / "library.db")) as conn, conn:
        for i in range(3, COUNT + 1):
            path = lib / "media" / f"镜头-{i:02}.mp4"
            shutil.copyfile(lib / "media" / "fixture-clip-1.mp4", path)
            conn.execute("""INSERT INTO media
                (name, abs_path, kind, thumb, status, width, height, duration, ratio, size_bytes)
                SELECT ?, ?, kind, thumb, status, width, height, duration, ratio, size_bytes
                FROM media WHERE id=1""", (path.stem, str(path)))


def shot(page, name):
    if path := os.environ.get("WAMX_DOCK_SHOTS"):
        folder = Path(path)
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / f"{name}.png")


def settle(locator):
    # 等指针的下一帧写入和实际过渡结束，避免在 CSS 弹性入场中途取样。
    locator.evaluate("""async el => {
      await document.fonts.ready;
      const frame = () => new Promise(requestAnimationFrame);
      await frame();
      await frame();
      await Promise.allSettled(el.getAnimations({subtree:true})
        .filter(a => a.effect.getTiming().iterations !== Infinity).map(a => a.finished));
      await frame();
    }""")


# 同一帧记录热区、内部 SVG 的可见矩形、浮动文字及遮挡。尺寸取自布局，不读控制动画的 CSS 变量。
MEASURE = """(bar, labels) => {
    const rect = el => el.getBoundingClientRect();
    const box = el => {
        const r = rect(el);
        return [r.x + r.width/2, r.y + r.height/2, r.width, r.height];
    };
    const sheet = bar.closest('.lib-sheet');
    const buttons = [...bar.querySelectorAll('button')];
    const tips = [];
    for (const el of bar.querySelectorAll('*')) {
        if (el.childElementCount || !labels.includes(el.textContent.trim())) continue;
        const r = rect(el);
        if (!r.width || !r.height || getComputedStyle(el).visibility !== 'visible') continue;
        let opacity = 1, clipped = false;
        for (let p=el; p; p=p.parentElement) {
            const s = getComputedStyle(p), b = rect(p);
            opacity *= Number(s.opacity);
            if (s.overflowX !== 'visible' && (r.left < b.left-1 || r.right > b.right+1)) clipped = true;
            if (s.overflowY !== 'visible' && (r.top < b.top-1 || r.bottom > b.bottom+1)) clipped = true;
        }
        if (opacity < .5) continue;
        const range = document.createRange();
        range.selectNodeContents(el);
        const t = range.getBoundingClientRect();
        tips.push({label:el.textContent.trim(), center:box(el)[0], bottom:r.bottom,
            fits:!clipped && r.left>=rect(sheet).left && r.right<=rect(sheet).right
                && r.top>=rect(sheet).top && t.left>=r.left-1 && t.right<=r.right+1
                && t.top>=r.top-1 && t.bottom<=r.bottom+1});
    }
    return {
        bar:box(bar), sheet:box(sheet), tips,
        gap:rect(sheet.querySelector('.lib-footer')).top-rect(bar).bottom,
        hit:buttons.map(box), icon:buttons.map(b => box(b.querySelector('svg'))),
        reachable:buttons.every(b => {
            const [x,y]=box(b);
            return document.elementFromPoint(x,y)?.closest('button') === b;
        })
    };
}"""


def check_position(m):
    x, _, width, _ = m["bar"]
    sheet_x, _, sheet_w, _ = m["sheet"]
    assert abs(x - sheet_x) <= 1 and width < sheet_w, m
    assert 14 <= m["gap"] <= 22 and m["reachable"], m
    assert len(m["hit"]) == len(LABELS) and all(r[2] > 0 and r[3] > 0 for r in m["icon"]), m


def check_hover(page, bar, name, reduced, sweep):
    page.mouse.move(8, 8)
    settle(page.locator(".app-shell"))
    rest = bar.evaluate(MEASURE, LABELS)
    check_position(rest)
    assert not rest["tips"], rest
    shot(page, name + "-静止")
    for target in (range(len(LABELS)) if sweep else [2]):
        x, y, *_ = rest["hit"][target]
        page.mouse.move(x, y, steps=6)
        settle(bar)
        m = bar.evaluate(MEASURE, LABELS)
        check_position(m)
        assert all(abs(a - b) < .5 for old, new in zip(rest["hit"], m["hit"])
                   for a, b in zip(old, new)), ("按钮热区漂移", target, m)
        assert len(m["tips"]) == 1, (target, m)
        tip = m["tips"][0]
        assert tip["label"] == LABELS[target] and tip["fits"] and abs(tip["center"] - x) <= 2, tip
        assert tip["bottom"] <= m["icon"][target][1] - m["icon"][target][3] / 2, tip
        scales = [b[2] / a[2] for a, b in zip(rest["icon"], m["icon"])]
        lift = [a[1] - b[1] for a, b in zip(rest["icon"], m["icon"])]
        if reduced:
            assert all(abs(s - 1) < .01 for s in scales) and max(map(abs, lift)) < .5, (scales, lift)
        else:
            assert abs(scales[target] - 1.4) <= .015 and abs(lift[target] - 15) <= 1, (target, scales, lift)
            for i, scale in enumerate(scales):
                if abs(i - target) == 1:
                    assert 1.005 < scale < 1.3, (target, scales)
                elif abs(i - target) > 1:
                    assert abs(scale - 1) < .015, (target, scales)
        if target == 2:
            shot(page, name + "-悬停")
            print(name, "中心偏差", round(m["bar"][0] - m["sheet"][0], 2),
                  "实测倍率", [round(s, 3) for s in scales], "抬升", round(lift[target], 2))
    page.mouse.move(8, 8)
    settle(bar)
    end = bar.evaluate(MEASURE, LABELS)
    assert not end["tips"] and all(abs(a - b) < .5 for old, new in zip(rest["icon"], end["icon"])
                                   for a, b in zip(old, new)), ("移出未复原", end)


def check_last_row(page, bar, name):
    body = page.locator(".lib-sheet > .content-body")
    body.evaluate("el => el.scrollTo({top:el.scrollHeight, behavior:'instant'})")
    settle(body)
    info = bar.evaluate("""bar => {
        const body = bar.closest('.lib-sheet').querySelector('.content-body');
        const cards = [...body.querySelectorAll('.media-collection .card')].map(el=>el.getBoundingClientRect());
        const last = cards.filter(r => Math.abs(r.top-cards.at(-1).top)<1);
        const top = body.querySelector('.lib-cols') || body;
        return {scroll:body.scrollTop, rows:last.length,
            gap:bar.getBoundingClientRect().top-Math.max(...last.map(r=>r.bottom)),
            inset:last[0].top-(top===body ? top.getBoundingClientRect().top : top.getBoundingClientRect().bottom)};
    }""")
    assert info["scroll"] > 0 and info["gap"] >= -1 and info["inset"] >= -1, (name, info)
    shot(page, name + "-末行")
    print("PASS", name, "滚动到末行无遮挡", info)


def run(browser, base, width, height, theme, reduced):
    name = f"{width}x{height}-{theme}-" + ("reduce" if reduced else "normal")
    with browser.new_context(viewport=dict(width=width, height=height), color_scheme=theme,
                             reduced_motion="no-preference") as ctx:
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(8000)
        page.add_init_script(f"""localStorage.setItem('wamx-side','open');
            localStorage.setItem('wamx-nav','rail');
            localStorage.setItem('wamx-theme','{theme}');
            localStorage.setItem('wamx-motion','{"reduce" if reduced else "auto"}');
            localStorage.setItem('wamx-transparency','{"solid" if reduced else "glass"}');""")
        page.goto(base + "/?frame=frameless&glass=brand")
        page.locator("#splash").wait_for(state="hidden")
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
        lib = page.locator("[data-page=lib]")
        expect(lib.locator(".media-collection .card")).to_have_count(COUNT)
        lib.get_by_role("button", name="多选", exact=True).click()
        lib.get_by_role("button", name="全选", exact=True).click()
        bar = lib.locator(".lib-selection-dock[role=toolbar]")
        expect(bar).to_be_visible()
        for i, label in enumerate(LABELS):
            expect(bar.locator("button").nth(i)).to_have_accessible_name(label)
        check_hover(page, bar, name + "-网格", reduced, sweep=True)
        check_last_row(page, bar, name + "-网格")
        lib.locator(".panel-toggle").click()
        expect(lib.locator(".panel-toggle")).to_have_attribute("aria-expanded", "false")
        check_hover(page, bar, name + "-收起侧栏", reduced, sweep=False)
        lib.locator(".panel-toggle").click()
        expect(lib.locator(".panel-toggle")).to_have_attribute("aria-expanded", "true")
        lib.get_by_role("button", name="列表视图", exact=True).click()
        expect(lib.locator(".media-collection.lib-list")).to_be_visible()
        page.locator(".rail [aria-label=更多]").click()
        page.get_by_role("menuitem", name="停靠到底部").click()
        expect(page.locator(".dock[role=navigation]")).to_be_visible()
        check_hover(page, bar, name + "-列表底部导航", reduced, sweep=False)
        check_last_row(page, bar, name + "-列表底部导航")
        assert not errors, errors


def main():
    with TemporaryDirectory(prefix="wamx-dock-geometry-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(QCMIX_LIBRARY_DIR=str(lib), QCMIX_DATA_ROOT=str(root / "data"),
                          WAMX_DATA_ROOT=str(root / "data"), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        populate(lib)
        port = server.free_port()
        proc = server.start_server(lib, port)
        try:
            with sync_playwright() as pw, pw.chromium.launch() as browser:
                for case in [(1366, 800, "light", False), (1024, 700, "dark", False),
                             (1366, 800, "dark", True), (1024, 700, "light", True)]:
                    run(browser, f"http://127.0.0.1:{port}", *case)
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
