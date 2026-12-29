"""v4.63 S3 布局壳 UI 验收（可独立复跑）。

覆盖：左轨 5 项 + 音乐库页壳（S4 接入真实数据后为四态之一）/ 任务第一步瘦身（摘要条 + 紧凑换片卡）/
C 全屏抽屉（5 分区 + 摘要卡 + 底条 + 1024 折叠 + 键盘焦点 + 嵌套弹窗）/ 提交选片计划与原有包装字段 /
素材库·框架库·任务页回归。

默认使用独立测试库与随机端口。WAMX_BASE_URL 可显式指定已有的测试实例。
出片请求用 page.route 截获，不会真的落任务。
用法：.venv/bin/python work/audit/verify_v463_s3_ui.py
输出：work/ui-shots/v4.63/s3/*.png + stdout 的 CHECK 行与总结。
"""
import base64
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
BASE = os.environ.get("WAMX_BASE_URL", "").rstrip("/")
SHOTS = ROOT / "work" / "ui-shots" / "v4.63" / "s3"
SHOTS.mkdir(parents=True, exist_ok=True)

CHECKS: list[tuple[str, bool, str]] = []
ERRORS: list[str] = []
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")


def check(name: str, ok: bool, detail: str = "") -> bool:
    CHECKS.append((name, bool(ok), detail))
    print(("CHECK ok   " if ok else "CHECK FAIL ") + name + (("  [" + detail + "]") if detail else ""))
    return bool(ok)


def watch(page, tag: str) -> None:
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" else None)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))


def new_ctx(browser, width: int, theme: str, extra_js: str = ""):
    ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
    ctx.add_init_script((INIT_JS % theme) + extra_js)
    return ctx


def shot(page, name: str, el=None) -> None:
    page.wait_for_timeout(250)
    path = SHOTS / name
    if el is not None:
        el.screenshot(path=str(path))
    else:
        page.screenshot(path=str(path))
    print("shot", path.name)


# 显式提供测试地址时才连接已有实例。
SERVER_PROC = None


def _http_ok(base: str) -> bool:
    try:
        with urllib.request.urlopen(base + "/api/health", timeout=0.8) as r:
            return r.status == 200
    except Exception:
        return False


def _free_port() -> int:
    # S8 也会扫描 8801 起的端口，避免同时启动时两个测试实例误用同一个库。
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _prepare_library(lib: Path, out: Path) -> None:
    if lib.exists():
        shutil.rmtree(lib)
    lib.mkdir(parents=True)
    from fixtures.seed_library import seed_minimal_library
    seed_minimal_library(lib)
    # 2 段原片加 4 个不同裁剪，满足默认组合去重的 6 条预检。
    with sqlite3.connect(lib / "library.db") as db:
        db.execute("UPDATE candidates SET letter='a'")
        db.executemany(
            "INSERT INTO candidates (slot_id,media_id,letter,position,trim_in,trim_out) "
            "VALUES (1,?,'a',?,?,?)",
            [(1, 2, 0, 1), (1, 3, 1, 2), (2, 4, 0, 1), (2, 5, 1, 2)])
        (lib / "wamx-logo.png").write_bytes(PNG_1PX)
        db.execute("INSERT INTO assets (id,name,path) VALUES (99,'wamx-logo','wamx-logo.png')")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)


def start_temp_server() -> str:
    """起一个只读临时实例（临时样本），返回 base URL。"""
    global SERVER_PROC
    cache = ROOT / "work" / ".cache" / "s3-ui"
    lib, out = cache / "library", cache / "output"
    cache.mkdir(parents=True, exist_ok=True)
    _prepare_library(lib, out)
    port = _free_port()
    env = {**os.environ, "QCMIX_LIBRARY_DIR": str(lib), "QCMIX_OUTPUT_DIR": str(out),
           "QCMIX_DATA_ROOT": str(cache / "data"), "QCMIX_PORT": str(port), "PYTHONUNBUFFERED": "1"}
    SERVER_PROC = subprocess.Popen(
        [sys.executable, str(ROOT / "work" / "audit" / "launch_c1_ui_server.py")],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    while time.time() < deadline:
        if SERVER_PROC.poll() is not None:
            break
        if _http_ok(base):
            print("临时实例:", base, flush=True)
            return base
        time.sleep(0.15)
    raise RuntimeError("临时实例 30 秒内未就绪（看 work/.cache/s3-ui 或手工跑 launch_c1_ui_server.py）")


def stop_temp_server() -> None:
    global SERVER_PROC
    if SERVER_PROC is not None:
        try:
            SERVER_PROC.terminate()
            SERVER_PROC.wait(timeout=8)
        except Exception:
            try:
                SERVER_PROC.kill()
            except Exception:
                pass
        SERVER_PROC = None


def goto_root(page) -> None:
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_timeout(800)


def goto_task(page) -> None:
    goto_root(page)
    page.locator(".rail [aria-label='任务后台']").click()
    page.wait_for_timeout(900)


def select_task(page, n: int = 6) -> None:
    """勾选第一个框架并分配 n 条（只改前端状态，不落库）。"""
    if page.locator('[data-page=task] .content-head button', has_text="创建任务").is_visible():
        page.locator('[data-page=task] .content-head button', has_text="创建任务").click()
    page.locator(".config-col .fw-row").first.click()
    page.wait_for_timeout(200)
    for _ in range(n-1):
        page.locator(".config-col .fw-row .stepper button").nth(1).click()
    page.wait_for_timeout(300)


def open_drawer(page) -> None:
    page.locator(".task-next").click()
    page.wait_for_timeout(400)


def no_hscroll(page) -> dict:
    return page.evaluate("""() => {
      const d = document.documentElement;
      const drawer = document.querySelector('.pack-drawer');
      const form = document.querySelector('.pd-form');
      return {
        doc: d.scrollWidth - d.clientWidth,
        body: document.body.scrollWidth - document.body.clientWidth,
        drawer: drawer ? drawer.scrollWidth - drawer.clientWidth : 0,
        form: form ? form.scrollWidth - form.clientWidth : 0,
      };
    }""")


def summary_pair(page):
    """v4.67 起第一步摘要条已移除；摘要只有抽屉右侧卡片，按「k v · k v」格式拼出文本。"""
    ks = [x.strip() for x in page.locator(".pd-sum-k").all_inner_texts()]
    vs = [x.strip() for x in page.locator(".pd-sum-v").all_inner_texts()]
    rows = [f"{k} {v}" for k, v in zip(ks, vs)]
    return " · ".join(rows), rows


# ────────────────────────────────────────────────────────────
# 1) 1366 浅色：第一步 + 抽屉全项 + 键盘焦点 + 嵌套弹窗
# ────────────────────────────────────────────────────────────
def run_1366_light(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "1366-light")
    goto_root(pg)

    navs = pg.locator(".rail-nav .rail-btn")
    check("nav 左轨 5 项", navs.count() == 5, f"count={navs.count()}")
    music_btn = pg.locator(".rail-nav .rail-btn[aria-label='音乐库']")
    check("nav 音乐库图标为双八分音符（2 个圆音符）",
          music_btn.count() == 1 and music_btn.locator("svg circle").count() == 2)
    check("nav 顺序 素材库/框架库/音乐库/任务后台/Vora Agent",
          pg.evaluate("[...document.querySelectorAll('.rail-nav .rail-btn')].map(b=>b.getAttribute('aria-label')).join('/')")
          == "素材库/框架库/音乐库/任务后台/Vora Agent")

    # 音乐库页壳（S4 后是真实数据页：四态之一 + 页头工具行）
    music_btn.click()
    pg.wait_for_timeout(1200)
    mp = pg.locator(".page[data-page='music']")
    check("音乐库页可见（S4 真实页）", mp.is_visible())
    states = (int(mp.locator(".music-row").count() > 0) + int(mp.locator(".music-empty").count() > 0)
              + int(mp.locator(".music-skeleton").count() > 0) + int(mp.locator(".error-banner").count() > 0))
    check("音乐库渲染四态之一（有数据/空/加载/错误）", states == 1, f"states={states}")
    check("音乐库页头工具行（搜索/标签/排序/视图/上传）",
          mp.locator(".content-head .search-wrap").count() == 1
          and mp.locator(".music-tools .music-menu-wrap > .btn").count() == 1
          and mp.locator(".view-btn").count() == 2
          and mp.locator(".content-head .music-upload-btn").count() == 1)
    check("音乐库侧栏标题/说明", pg.locator(".side-head h1").inner_text().strip() == "音乐管理"
          and "首" in mp.locator(".music-count").inner_text())
    check("音乐库侧栏 全部音乐/我的收藏/标签行",
          "全部音乐" in pg.locator(".side-scroll").inner_text()
          and "我的收藏" in pg.locator(".side-scroll").inner_text()
          and "管理音乐标签" in pg.locator(".side-scroll").inner_text())
    check("音乐库黑统计卡（曲目/总长/收藏）",
          pg.locator(".stats-box .t").inner_text().strip() == "音乐统计"
          and pg.locator(".stats-box .cell").count() == 3
          and [x.strip() for x in pg.locator(".stats-box .cell span").all_inner_texts()] == ["曲目", "总长", "收藏"])
    shot(pg, "1366-light-music.png")

    # 回任务第一步
    pg.locator(".rail [aria-label='任务后台']").click()
    pg.wait_for_timeout(900)
    check("任务页可见", pg.locator(".page[data-page='task']").is_visible())
    check("旧「开始出片」不在第一步页头",
          pg.locator(".page[data-page='task'] .content-head .task-start").count() == 0)

    check("包装摘要条已移除（v4.67）", pg.locator(".packbar").count() == 0)
    check("底栏包装入口「下一步：输出与包装」",
          pg.locator(".task-next").count() == 1
          and "下一步：输出与包装" in pg.locator(".task-next").inner_text())

    # 第一步瘦身
    panels = pg.locator(".page[data-page='task'] .config-col > .panel")
    titles = [t.strip() for t in pg.locator(".page[data-page='task'] .config-col > .panel .panel-title").all_inner_texts()]
    check("第一步配置列 3 块面板（选择框架/选片设置/成片尺寸）", panels.count() == 3, "/".join(titles))
    check("效果面板已从第一步移除", "效果" not in "".join(titles)
          and pg.locator(".page[data-page='task'] .config-col .fx-list").count() == 0)
    check("旧「输出与包装」折叠面板已删除",
          pg.locator(".page[data-page='task'] .pack-panel").count() == 0
          and pg.locator(".page[data-page='task'] .pack-head").count() == 0)
    check("底栏主按钮「下一步：输出与包装」",
          "下一步：输出与包装" in pg.locator(".task-next").inner_text()
          and pg.locator(".task-footer .btn-ghost", has_text="清空").count() == 1)

    # 选中 6 条后确认摘要条/页头联动（只改前端状态）
    select_task(pg, 6)
    check("预计产出联动（6 条）", "6" in pg.locator(".check-plan").inner_text())
    check("摘要条已移除（选中后也不出现）", pg.locator(".packbar").count() == 0)

    # 换片紧凑卡
    swap_panel = pg.locator(".page[data-page='task'] .config-col > .panel").nth(1)
    ph = swap_panel.bounding_box()["height"]
    cards = swap_panel.locator(".swap-card")
    groups = swap_panel.locator(".swap-head-group button")
    check("选片面板两排独立操作", 110 <= ph <= 200
          and groups.first.bounding_box()["y"] < cards.first.bounding_box()["y"], f"h={ph:.1f}")
    ys = cards.evaluate_all("els=>els.map(el=>Math.round(el.getBoundingClientRect().top))")
    check("组合方式四项一行", cards.count() == 4 and len(set(ys)) == 1, f"y={ys}")
    check("紧凑方式按钮至少 13px 并保留使用说明",
          cards.evaluate_all("els=>els.every(e=>parseFloat(getComputedStyle(e).fontSize)>=13 && !!e.title)"))
    check("创建任务右侧有实时出片检查", pg.locator(".task-check").is_visible())
    check("默认 A 组 + 组合去重", groups.count() == 4
          and groups.first.get_attribute("aria-pressed") == "true"
          and cards.first.get_attribute("aria-pressed") == "true"
          and "组合去重" in cards.first.inner_text())
    shot(pg, "1366-light-task.png")
    shot(pg, "1366-light-swap-compact.png", el=swap_panel)

    # 队列 / 成片 tab 不受影响
    pg.locator("[data-page=task] .content-head button", has_text="查看队列").click()
    check("队列/成片 tab 仍在", pg.locator(".task-side-panel .tabs .tab").count() == 2)
    pg.locator(".task-side-panel .tab").nth(1).click()
    pg.wait_for_timeout(400)
    check("成片 tab 可切换", "成片" in pg.locator(".task-side-panel .tab.on").inner_text())
    pg.locator(".task-side-panel .tab").nth(0).click()
    pg.wait_for_timeout(300)

    # 清空
    pg.locator("[data-page=task] .content-head button", has_text="创建任务").click()
    pg.get_by_role("button", name="清空").click()
    pg.wait_for_timeout(400)
    check("清空仍可用", "0" in pg.locator(".check-plan").inner_text())
    select_task(pg, 6)

    # 打开抽屉（先抓入场动效，再等动画结束做后续断言）
    pg.locator(".task-next").click()
    pg.wait_for_selector(".pack-drawer", state="attached")
    pg.wait_for_timeout(40)
    enter = pg.locator(".pack-drawer").evaluate(
        "el=>[getComputedStyle(el).animationName, getComputedStyle(el).animationDuration,"
        " getComputedStyle(el).animationTimingFunction]")
    scrim_anim = pg.locator(".pack-scrim").evaluate(
        "el=>[getComputedStyle(el).animationName, getComputedStyle(el).animationDuration]")
    check("抽屉滑入 240ms --ease-brand",
          enter[0] == "packDrawerIn" and enter[1] == "0.24s"
          and enter[2] == "cubic-bezier(0.22, 1, 0.36, 1)", str(enter))
    check("蒙层淡入 240ms", scrim_anim[0] == "packScrimIn" and scrim_anim[1] == "0.24s", str(scrim_anim))
    pg.wait_for_timeout(400)
    d = pg.locator(".pack-drawer")
    check("抽屉打开", d.count() == 1 and d.is_visible())
    check("抽屉头部 标题/预计条数/步进 2/2",
          d.locator(".pd-title").inner_text().strip() == "输出与包装"
          and "计划 6 条" in d.locator(".pd-meta").inner_text()
          and d.locator(".pd-step").inner_text().strip() == "2 / 2")
    check("蒙层存在", pg.locator(".pack-scrim").count() == 1)
    z = pg.evaluate("() => [getComputedStyle(document.querySelector('.pack-scrim')).zIndex,"
                    " getComputedStyle(document.querySelector('.pack-drawer')).zIndex]")
    check("层级 蒙层40 / 抽屉41", z == ["40", "41"], str(z))
    dc = d.evaluate("el=>{const s=getComputedStyle(el);return [s.backgroundColor,s.borderRadius,s.boxShadow]}")
    check("抽屉实底 --bg-1 / --r-5 / 浮动阴影",
          dc[0] == "rgb(255, 255, 255)" and dc[1] == "28px" and dc[2] != "none", str(dc))
    check("左轨保留但 inert + 压暗 .55",
          pg.locator(".rail").evaluate("el=>el.hasAttribute('inert')")
          and pg.locator(".rail").evaluate("el=>getComputedStyle(el).opacity") == "0.55")
    check("筛选栏/内容区 inert 且不滚动",
          pg.locator(".side-panel").evaluate("el=>el.hasAttribute('inert')")
          and pg.locator(".main-col").evaluate("el=>el.hasAttribute('inert')")
          and pg.evaluate("document.body.style.overflow") == "hidden")
    check("打开后焦点在抽屉内",
          pg.evaluate("document.querySelector('.pack-drawer').contains(document.activeElement)"))

    nav = d.locator(".pd-nav")
    check("分区导航 role=tablist 且 5 项（S5 音频 BGM / S8 字幕已接入）",
          nav.get_attribute("role") == "tablist" and nav.locator(".pd-nav-item").count() == 5)
    check("分区名称 输出规格/画面/音频 BGM/字幕/包装",
          [t.split("\n")[0].strip() for t in nav.locator(".pd-nav-item").all_inner_texts()]
          == ["输出规格", "画面", "音频 BGM", "字幕", "包装"])
    check("分区导航 172 宽 / 摘要卡 268 宽",
          abs(pg.locator(".pd-nav").evaluate("el=>el.getBoundingClientRect().width") - 172) < 1
          and abs(pg.locator(".pd-summary").evaluate("el=>el.getBoundingClientRect().width") - 268) < 1)
    cols = pg.locator(".pd-body").evaluate("el=>getComputedStyle(el).gridTemplateColumns")
    check("抽屉三栏 172 / 表单 / 268", cols.startswith("172px") and cols.endswith("268px"), cols)
    check("分区导航 36 行 / 选中淡底 + 状态词",
          abs(nav.locator(".pd-nav-item").first.evaluate("el=>el.getBoundingClientRect().height") - 36) < 1
          and nav.locator(".pd-nav-item.on").count() == 1
          and nav.locator(".pd-nav-item .pd-nav-state").first.inner_text().strip() == "默认")

    # 摘要卡（v4.67 起是唯一摘要出口）
    summary_text, rows = summary_pair(pg)
    check("摘要卡 5 行（命名/BGM/字幕/水印/片尾）", len(rows) == 5, "/".join(rows))
    check("摘要卡默认文案完整",
          summary_text == "命名 默认 · BGM 未选 · 字幕 开 · 水印 无 · 片尾 关", summary_text)
    check("摘要卡预计条数 6 条 · 9:16",
          pg.locator(".pd-sum-big").inner_text().replace("\n", " ").strip() == "6 条 · 9:16")
    check("摘要卡底部「全部恢复默认」",
          pg.get_by_role("button", name="全部恢复默认").count() == 1)
    foot_h = pg.locator(".pd-foot").evaluate("el=>el.getBoundingClientRect().height")
    check("底条 60：说明 + 取消 / 开始出片", 58 <= foot_h <= 61
          and "关闭后草稿保留" in pg.locator(".pd-foot-note").inner_text()
          and pg.locator(".pd-foot-right .btn").count() == 2, f"h={foot_h:.1f}")
    # 下一步和开始出片现在都在右下，移开鼠标后再断言默认色。
    pg.mouse.move(1, 1)
    pg.wait_for_timeout(320)
    cta_bg = pg.locator(".pd-start").evaluate("el=>getComputedStyle(el).backgroundColor")
    check("开始出片为黑主按钮", cta_bg == "rgb(29, 29, 31)", cta_bg)

    # 分区内容：输出规格
    check("输出规格：命名预设/模板/文件名预览/统一响度",
          pg.locator(".pd-select[aria-label=命名预设]").count() == 1
          and pg.locator("select[aria-label=输出预设]").count() == 1
          and pg.locator("select[aria-label=预设范围]").count() == 1
          and pg.locator(".pd-input").count() == 1
          and pg.locator(".pd-file").count() == 1
          and "mp4" in pg.locator(".pd-file").inner_text())
    check("输出规格：模板非自定义时禁用",
          pg.locator(".pd-input").is_disabled() and pg.locator(".pd-file").inner_text().strip().endswith(".mp4"))
    shot(pg, "1366-light-drawer-spec.png")

    # 分区内容：画面（切换 160ms 淡入）
    pg.locator(".pd-nav-item[data-sec='visual']").click()
    pg.wait_for_timeout(40)
    pane_anim = pg.locator(".pd-pane").evaluate(
        "el=>[getComputedStyle(el).animationName, getComputedStyle(el).animationDuration]")
    check("分区内容 160ms 淡入", pane_anim == ["pdSecIn", "0.16s"], str(pane_anim))
    pg.wait_for_timeout(300)
    # v4.76：镜像行改为「开关 + 约半数/全部 两张档位卡」，.fx-level 9 → 11
    check("画面：效果四行（变速/镜像/放大/调色；镜像行 2 档位卡）",
          pg.locator(".pd-sec .fx-row").count() == 4
          and pg.locator(".pd-sec .fx-level").count() == 11)
    check("画面：填充方式/封面帧 seg 各一",
          pg.locator(".pd-sec .seg").count() == 2
          and "模糊背景" in pg.locator(".pd-sec .seg").first.inner_text())
    pg.locator(".pd-sec .seg").nth(1).get_by_role("button", name="第 N 秒").click()
    pg.wait_for_timeout(200)
    check("画面：封面第 N 秒输入框出现", pg.locator(".pd-sec-input").count() == 1)
    pg.locator(".pd-sec .seg").nth(1).get_by_role("button", name="首帧").click()
    pg.wait_for_timeout(150)
    shot(pg, "1366-light-drawer-visual.png")

    # 分区内容：包装
    pg.locator(".pd-nav-item[data-sec='package']").click()
    pg.wait_for_timeout(300)
    check("包装：水印/片尾开关 + 选择图片 + 九宫格",
          pg.locator(".pd-sec .switch").count() == 2
          and pg.get_by_role("button", name="选择图片").count() == 2
          and pg.locator(".wm-cell").count() == 9
          and pg.locator(".wm-cell.on").count() == 1)
    sliders = pg.locator(".pd-slider")
    attrs = sliders.first.evaluate("el=>[el.min,el.max,el.step,el.value]")
    attrs2 = sliders.nth(1).evaluate("el=>[el.min,el.max,el.step,el.value]")
    check("包装：大小滑杆 5–30 默认 20", attrs == ["5", "30", "1", "20"], str(attrs))
    check("包装：透明度滑杆 10–100 默认 50", attrs2 == ["10", "100", "1", "50"], str(attrs2))
    check("包装：滑杆右侧数值 20% / 50%",
          pg.locator(".pd-slider-val").nth(0).inner_text().strip() == "20%"
          and pg.locator(".pd-slider-val").nth(1).inner_text().strip() == "50%")
    check("包装：片尾三档 2s/3s/5s（默认 3s）",
          pg.locator(".pd-levels .fx-level").count() == 3
          and "3s" in pg.locator(".pd-levels .fx-level.on").inner_text())
    shot(pg, "1366-light-drawer-package.png")

    # 键盘：方向键切分区 + Tab 循环 + 滑杆
    pg.locator(".pd-nav-item[data-sec='spec']").focus()
    pg.keyboard.press("ArrowDown")
    pg.wait_for_timeout(250)
    check("分区方向键切换（→ 画面）",
          pg.locator(".pd-nav-item.on").get_attribute("data-sec") == "visual")
    last_focus = pg.evaluate("""() => {
      const d = document.querySelector('.pack-drawer');
      const sel = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';
      const els = [...d.querySelectorAll(sel)].filter(el => !el.disabled && el.offsetParent !== null);
      els[els.length-1].focus();
      return els.length;
    }""")
    pg.keyboard.press("Tab")
    pg.wait_for_timeout(120)
    check("Tab 在抽屉内循环（末→首）",
          pg.evaluate("document.activeElement.classList.contains('pd-close')"),
          f"focusables={last_focus}")
    pg.keyboard.press("Shift+Tab")
    pg.wait_for_timeout(120)
    check("Shift+Tab 循环（首→末）",
          pg.evaluate("document.querySelector('.pack-drawer').contains(document.activeElement)"))
    pg.locator(".pd-nav-item[data-sec='package']").click()
    pg.wait_for_timeout(250)
    pg.locator(".pd-slider").first.focus()
    pg.keyboard.press("ArrowRight")
    pg.wait_for_timeout(150)
    check("滑杆键盘 ←→ 可用（20% → 21%）",
          pg.locator(".pd-slider-val").first.inner_text().strip() == "21%")
    pg.evaluate("(() => {const el=document.querySelectorAll('.pd-slider')[0]; el.value=20;"
                " el.dispatchEvent(new Event('input',{bubbles:true}));})()")
    pg.wait_for_timeout(120)

    # 抽屉内 ? 不应打开快捷键帮助
    pg.keyboard.press("?")
    pg.wait_for_timeout(200)
    check("抽屉内 ? 不触发帮助浮层", pg.locator("#sc-title").count() == 0)

    # 嵌套弹窗（选择图片）：焦点锁优先、Esc 只关弹窗、关闭后焦点回抽屉
    pg.get_by_role("button", name="选择图片").first.click()
    pg.wait_for_timeout(500)
    check("二级弹窗打开且焦点在弹窗内",
          pg.locator(".modal").count() == 1
          and pg.evaluate("document.activeElement.closest('.modal') != null"))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(400)
    check("Esc 先关二级弹窗、抽屉保留",
          pg.locator(".modal").count() == 0 and pg.locator(".pack-drawer").count() == 1)
    check("二级弹窗关闭后焦点回抽屉",
          pg.evaluate("document.querySelector('.pack-drawer').contains(document.activeElement)"))

    # Esc 关抽屉（先抓关闭反向动效）→ 焦点回「下一步」
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(40)
    leave = pg.locator(".pack-drawer").evaluate("el=>getComputedStyle(el).animationName") if pg.locator(".pack-drawer").count() else "none"
    check("关闭反向动效（packDrawerOut）", leave == "packDrawerOut", str(leave))
    pg.wait_for_timeout(500)
    check("Esc 关闭抽屉", pg.locator(".pack-drawer").count() == 0 and pg.locator(".pack-scrim").count() == 0)
    check("关闭后焦点回「下一步」按钮",
          "下一步" in pg.evaluate("document.activeElement && document.activeElement.innerText || ''"))
    check("关闭后底层恢复（inert 解除 / 可滚动）",
          pg.evaluate("![...document.querySelectorAll('.rail,.side-panel,.main-col')].some(el=>el.hasAttribute('inert'))")
          and pg.evaluate("document.body.style.overflow") == "")
    check("关闭后左轨恢复不透明",
          pg.locator(".rail").evaluate("el=>getComputedStyle(el).opacity") == "1")

    # 页头入口重开 + 取消按钮关闭
    pg.locator(".task-next").click()
    pg.wait_for_timeout(400)
    check("页头入口可重开抽屉", pg.locator(".pack-drawer").count() == 1)
    check("草稿保留：重开仍在上次分区",
          pg.locator(".pd-nav-item.on").get_attribute("data-sec") == "package")
    pg.get_by_role("button", name="取消").click()
    pg.wait_for_timeout(450)
    check("取消关闭抽屉并回焦点到「下一步」",
          pg.locator(".pack-drawer").count() == 0
          and pg.evaluate("document.activeElement.classList.contains('task-next')"))

    hs = no_hscroll(pg)
    check("1366 浅色无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
    ctx.close()


# ────────────────────────────────────────────────────────────
# 2) 1366 深色：第一步 + 抽屉三分区截图与主题
# ────────────────────────────────────────────────────────────
def run_1366_dark(browser) -> None:
    ctx = new_ctx(browser, 1366, "dark")
    pg = ctx.new_page()
    watch(pg, "1366-dark")
    goto_task(pg)
    check("深色主题生效", pg.evaluate("document.documentElement.getAttribute('data-theme')") == "dark")
    select_task(pg, 6)
    check("深色第一步无摘要条（已移除）", pg.locator(".packbar").count() == 0)
    shot(pg, "1366-dark-task.png")
    open_drawer(pg)
    check("深色抽屉 --bg-1 实底",
          pg.locator(".pack-drawer").evaluate("el=>getComputedStyle(el).backgroundColor") == "rgb(19, 19, 23)")
    pg.mouse.move(1, 1)
    pg.wait_for_timeout(320)
    check("深色开始出片为反白主按钮",
          pg.locator(".pd-start").evaluate("el=>getComputedStyle(el).backgroundColor") == "rgb(245, 245, 247)")
    for sec in ("spec", "visual", "package"):
        pg.locator(f".pd-nav-item[data-sec='{sec}']").click()
        pg.wait_for_timeout(300)
        shot(pg, f"1366-dark-drawer-{sec}.png")
    hs = no_hscroll(pg)
    check("1366 深色无横向滚动", hs["doc"] <= 0 and hs["drawer"] <= 0, str(hs))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(450)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 3) 1024 浅色：单列折叠 / 顶部胶囊 / 摘要折底条上方 / 无横向滚动
# ────────────────────────────────────────────────────────────
def run_1024(browser, theme: str) -> None:
    ctx = new_ctx(browser, 1024, theme)
    pg = ctx.new_page()
    watch(pg, f"1024-{theme}")
    goto_task(pg)
    select_task(pg, 6)
    hs = no_hscroll(pg)
    check(f"1024{'深' if theme == 'dark' else '浅'}任务页无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
    shot(pg, f"1024-{theme}-task.png")
    open_drawer(pg)
    check(f"1024{'深' if theme == 'dark' else '浅'}抽屉打开", pg.locator(".pack-drawer").count() == 1)
    nav = pg.locator(".pd-nav")
    check("1024 分区导航折为顶部横向胶囊",
          nav.evaluate("el=>getComputedStyle(el).display") == "flex"
          and nav.evaluate("el=>getComputedStyle(el).overflowX") == "auto")
    sel_bg = nav.locator(".pd-nav-item.on").evaluate("el=>getComputedStyle(el).backgroundColor")
    check("1024 选中胶囊黑底反白（--seg 语言）",
          sel_bg == ("rgb(29, 29, 31)" if theme == "light" else "rgb(245, 245, 247)"), sel_bg)
    cols = pg.locator(".pd-body").evaluate("el=>getComputedStyle(el).gridTemplateColumns")
    check("1024 抽屉单列（表单 1 列）", " " not in cols.strip(), cols)
    summary_y = pg.locator(".pd-summary").bounding_box()["y"]
    form_y = pg.locator(".pd-form").bounding_box()["y"]
    check("1024 摘要卡折到底条上方一行", summary_y > form_y)
    check("1024 摘要卡横排（h3 + 条数 + 键值 + 恢复默认）",
          pg.locator(".pd-summary .pd-sumcard h3").count() == 1
          and pg.locator(".pd-summary .pd-sum-row").count() == 5
          and pg.get_by_role("button", name="全部恢复默认").count() == 1)
    hs = no_hscroll(pg)
    check(f"1024{'深' if theme == 'dark' else '浅'}抽屉无横向滚动",
          hs["doc"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))
    if theme == "light":
        pg.locator(".pd-nav-item[data-sec='spec']").click()
        pg.wait_for_timeout(250)
        shot(pg, "1024-light-drawer-spec.png")
        pg.locator(".pd-nav-item[data-sec='package']").click()
        pg.wait_for_timeout(250)
        shot(pg, "1024-light-drawer-package.png")
    else:
        pg.locator(".pd-nav-item[data-sec='package']").click()
        pg.wait_for_timeout(250)
        shot(pg, "1024-dark-drawer-package.png")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(450)
    check(f"1024{'深' if theme == 'dark' else '浅'} Esc 关闭抽屉", pg.locator(".pack-drawer").count() == 0)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 4) 减少动效：抽屉/分区瞬时
# ────────────────────────────────────────────────────────────
def run_reduced_motion(browser) -> None:
    ctx = browser.new_context(viewport={"width": 1366, "height": 768}, reduced_motion="reduce")
    ctx.add_init_script(INIT_JS % "light")
    pg = ctx.new_page()
    watch(pg, "reduced-motion")
    goto_task(pg)
    select_task(pg, 1)
    pg.locator(".task-next").click()
    pg.wait_for_timeout(60)
    anim = pg.locator(".pack-drawer").evaluate("el=>[getComputedStyle(el).animationName, getComputedStyle(el).animationDuration]")
    pane = pg.locator(".pd-pane").evaluate("el=>[getComputedStyle(el).animationName, getComputedStyle(el).animationDuration]")
    check("prefers-reduced-motion：抽屉瞬时", anim[0] == "none" or anim[1] == "0s", str(anim))
    check("prefers-reduced-motion：分区内容瞬时", pane[0] == "none" or pane[1] == "0s", str(pane))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 5) 提交选片计划与原有包装字段（拦截 POST /api/tasks，不落库）
# ────────────────────────────────────────────────────────────
def run_payload(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")

    def assets(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "data": [{"id": 99, "name": "wamx-logo.png", "exists": True}]}))

    def asset_file(route):
        route.fulfill(status=200, content_type="image/png", body=PNG_1PX)

    posted = {"bodies": []}

    def tasks(route):
        req = route.request
        if req.method == "POST":
            posted["bodies"].append(req.post_data_json)
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "data": {"id": 99999}}))
        else:
            route.continue_()

    ctx.route("**/api/assets", assets)
    ctx.route("**/api/assets/99/file", asset_file)
    ctx.route("**/api/tasks", tasks)
    pg = ctx.new_page()
    watch(pg, "payload")
    goto_task(pg)
    select_task(pg, 6)
    open_drawer(pg)

    # 输出规格：统一响度
    pg.locator(".pd-sec .switch").first.click()
    pg.wait_for_timeout(150)
    # 画面：变速标准 / 黑边 / 封面第 2 秒
    pg.locator(".pd-nav-item[data-sec='visual']").click()
    pg.wait_for_timeout(250)
    pg.locator(".pd-sec .fx-row").first.locator(".fx-level").nth(1).click()
    pg.locator(".pd-sec .seg").first.get_by_role("button", name="黑边").click()
    pg.locator(".pd-sec .seg").nth(1).get_by_role("button", name="第 N 秒").click()
    pg.locator(".pd-sec-input").fill("2")
    # 包装：选水印（默认 20/50）→ 调 22/70 → 片尾 5s
    pg.locator(".pd-nav-item[data-sec='package']").click()
    pg.wait_for_timeout(250)
    pg.get_by_role("button", name="选择图片").nth(0).click()
    pg.wait_for_timeout(500)
    check("选图弹窗可用（假素材）", pg.locator(".asset-grid .asset-item").count() == 1)
    pg.locator(".asset-grid .asset-item").first.click()
    pg.wait_for_timeout(300)
    check("水印默认值 20 / 50（滑杆）",
          pg.locator(".pd-slider-val").nth(0).inner_text().strip() == "20%"
          and pg.locator(".pd-slider-val").nth(1).inner_text().strip() == "50%")
    pg.locator(".pd-slider").nth(0).evaluate("el=>{el.value=22;el.dispatchEvent(new Event('input',{bubbles:true}))}")
    pg.locator(".pd-slider").nth(1).evaluate("el=>{el.value=70;el.dispatchEvent(new Event('input',{bubbles:true}))}")
    pg.get_by_role("button", name="选择图片").nth(1).click()
    pg.wait_for_timeout(500)
    pg.locator(".asset-grid .asset-item").first.click()
    pg.wait_for_timeout(300)
    pg.locator(".pd-levels .fx-level").nth(2).click()
    pg.wait_for_timeout(200)
    summary_text, rows = summary_pair(pg)
    check("摘要卡随包装变化（水印 有 / 片尾 5s）",
          "水印 有" in summary_text and "片尾 5s" in summary_text, summary_text)

    # Ctrl/⌘+Enter 开始出片（走拦截，不落库）
    pg.locator(".pd-nav-item[data-sec='spec']").focus()
    pg.wait_for_timeout(100)
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(1200)
    check("Ctrl+Enter 在抽屉内可开始出片且抽屉关闭", pg.locator(".pack-drawer").count() == 0)
    # v4.64 起 Toast 退役：读黑卡回执 / 浮层黑卡
    _t = (pg.locator(".bc-notice").inner_text() if pg.locator(".bc-notice").count()
          else (pg.locator(".kreceipt").inner_text() if pg.locator(".kreceipt").count() else ""))
    check("开始后回执报任务已提交", "已提交" in _t, _t)
    body = (posted["bodies"][-1] if posted["bodies"] else {}) or {}
    items = body.get("items") or []
    it = items[0] if items else {}
    check("payload：仍提交 /api/tasks 且 items 结构不变", len(items) == 1 and it.get("count") == 6, json.dumps(body, ensure_ascii=False)[:120])
    check("payload：A 组去重绑定预检计划", it.get("group_scope") == "a"
          and it.get("swap_mode") == "unique" and it.get("plan_digest") and it.get("selection_seed"))
    check("payload：name_tpl 默认模板", it.get("name_tpl") == "{框架}_{序号}_{比例}", str(it.get("name_tpl")))
    check("payload：audio_norm / fill / cover_mode / cover_sec",
          it.get("audio_norm") is True and it.get("fill") == "black"
          and it.get("cover_mode") == "sec" and it.get("cover_sec") == 2)
    check("payload：vary 档位字段不变",
          it.get("vary") == {"speed": "std", "mirror": False, "zoom": False, "color": False}, str(it.get("vary")))
    check("payload：watermark {asset_id,position,scale,opacity}",
          it.get("watermark") == {"asset_id": 99, "position": 5, "scale": 22, "opacity": 70}, str(it.get("watermark")))
    check("payload：cta {asset_id,seconds}", it.get("cta") == {"asset_id": 99, "seconds": 5}, str(it.get("cta")))
    check("payload：S5 music 为任务级；未启用 BGM 时传 {}", body.get("music") == {}, json.dumps(body.get("music"), ensure_ascii=False))
    hs = no_hscroll(pg)
    check("payload 场景无横向滚动", hs["doc"] <= 0, str(hs))

    # 回归：不打开抽屉时，第一步 Ctrl/⌘+Enter 仍可直接出片
    select_task(pg, 1)
    pg.locator(".config-col").click(position={"x": 5, "y": 5})
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(900)
    check("Ctrl+Enter 在第一步仍可开始出片", len(posted["bodies"]) == 2)
    ctx.close()


def run_dock_drawer(browser) -> None:
    """底部停靠模式的第 5 项为 Vora，抽屉在 dock 模式下贴 left=--shell-pad。"""
    ctx = browser.new_context(viewport={"width": 1366, "height": 768})
    ctx.add_init_script(INIT_JS % "light" + "try { localStorage.setItem('wamx-nav','dock'); } catch (e) {}")
    pg = ctx.new_page()
    watch(pg, "dock")
    goto_root(pg)
    check("dock 模式 5 项", pg.locator(".dock .dock-item").count() == 5)
    pg.locator(".dock .dock-item").nth(3).click()
    pg.wait_for_timeout(900)
    pg.locator(".dock .dock-item").nth(1).hover()
    pg.wait_for_timeout(300)
    cls = [pg.locator(".dock .dock-item").nth(i).get_attribute("class") for i in range(5)]
    check("dock 相邻高亮 n1/n2 按 5 项调整",
          "n1" in cls[0] and "n1" in cls[2] and "n2" in cls[3] and "n2" not in cls[4], " | ".join(cls))
    select_task(pg, 1)
    open_drawer(pg)
    left = pg.locator(".pack-drawer").bounding_box()["x"]
    check("dock 模式抽屉贴左（无空槽）", abs(left - 12) < 1, f"left={left}")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(400)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 6) 素材库 / 框架库 / 快捷键回归
# ────────────────────────────────────────────────────────────
def run_pages(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "pages")
    goto_root(pg)
    lib_cards = pg.locator(".page[data-page='lib'] .card")
    check("素材库页面正常（有素材卡）", lib_cards.count() > 0, f"cards={lib_cards.count()}")
    pg.keyboard.press("/")
    pg.wait_for_timeout(200)
    check("素材库快捷键 / 仍聚焦搜索",
          pg.evaluate("document.activeElement === document.querySelector('.page[data-page=lib] .search-wrap input')"))
    shot(pg, "1366-light-lib.png")

    pg.locator(".rail [aria-label='框架库']").click()
    pg.wait_for_timeout(900)
    check("框架库页面正常", pg.locator(".page[data-page='fw']").is_visible()
          and pg.locator(".side-head h1").inner_text().strip() == "框架管理")
    shot(pg, "1366-light-fw.png")

    pg.locator(".rail [aria-label='任务后台']").click()
    pg.wait_for_timeout(900)
    pg.locator("[data-page=task] .content-head button", has_text="查看队列").click()
    check("任务页队列仍显示任务行", pg.locator(".task-side-panel .task-row").count() > 0)
    pg.locator(".task-side-panel .tab").first.focus()
    pg.keyboard.press("?")
    pg.wait_for_timeout(300)
    check("? 快捷键帮助仍可用", pg.locator("#sc-title").count() == 1)
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    hs = no_hscroll(pg)
    check("回归页无横向滚动", hs["doc"] <= 0, str(hs))
    ctx.close()


def main() -> int:
    global BASE
    if not BASE:
        try:
            BASE = start_temp_server()
        except Exception as exc:
            print(f"S3 验收无法开始：{exc}")
            print("（可用 WAMX_BASE_URL=http://127.0.0.1:<port> 指向一个已运行的实例）")
            return 1
    print("v4.63 S3 布局壳 UI 验收 →", BASE)
    try:
        return _run()
    finally:
        stop_temp_server()


def _run() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        run_1366_light(browser)
        run_1366_dark(browser)
        run_1024(browser, "light")
        run_1024(browser, "dark")
        run_reduced_motion(browser)
        run_payload(browser)
        run_dock_drawer(browser)
        run_pages(browser)
        browser.close()

    check("console 0 error / 0 pageerror", len(ERRORS) == 0, f"errors={len(ERRORS)}")
    for e in ERRORS[:10]:
        print("  ERR", e)

    total = len(CHECKS)
    ok = sum(1 for _, good, _ in CHECKS if good)
    print()
    if ok != total:
        print("FAILED:")
        for name, good, detail in CHECKS:
            if not good:
                print("  -", name, ("[" + detail + "]") if detail else "")
    print(f"S3 UI 验收: {ok}/{total} 通过")
    return 0 if ok == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
