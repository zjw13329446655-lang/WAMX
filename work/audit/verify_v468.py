"""v4.68 · 输出与包装抽屉去说明小字 · 验收脚本。

覆盖（产品 5 张截图红框共 16 处，见 work/audit/v4.68-drawer-copy-report.md）：
1) 输出规格：删「变量：…」行、删统一响度后的「开启后整批重新编码，出片变慢」；信息改 title；
2) 画面：删「每条成片自动套用」「约半数成片水平镜像」「仅当素材比例与成片尺寸不同时生效」；信息改 title；
3) 音频 BGM：删「默认 / 与原声混音，不替换口播」「先选择一首音乐，再开启」「与原声混音，不替换口播」
   「淡入 0.3 秒 · 淡出 1.5 秒」「音乐比成片短时自动循环”；状态词「默认」随框选移除，「默认中」保留；
4) 字幕：无候选时「参考画面」行含空态小字 → 整行隐藏；删两条 i 提示、底部注、首识别耗时提示；信息改 title；
5) 包装：删「未选择 · 不加水印 / 不加片尾」（空态文案由摘要卡与开关承担）；
6) 失效样式 .pd-sec-note / .fx-note / .pd-note 已从 style.css 删除；1024 / 深色 / 1366 无横向滚动、console 0 报错。

用法：.venv/bin/python work/audit/verify_v468.py
测试库建在 work/.cache/v468/，不碰真实 library；截图写到 work/ui-shots/v4.68/after/。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v468"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.68" / "after"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []

INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")


def check(label: str, ok, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


SERVER_BOOT = r"""
import os, sys, sqlite3, uvicorn
root = os.environ["QCMIX_LIBRARY_DIR"]
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
# 用实际可读文件走路径校验和任务预检。空文件和虚构路径不能代表可出片候选。
import shutil
from pathlib import Path
conn = db.connect()
for tag in "AB":
    sample = Path(os.environ["QCMIX_BACKEND"]).parent / "samples" / f"s{tag}.mp4"
    target = Path(root) / sample.name
    shutil.copyfile(sample, target)
    library.import_file(conn, target, kind="clip", name="素材" + tag)
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,1,'槽A',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (1,1,1,'a',0)")
conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (2,1,2,'b',1)")
conn.commit()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def start_server(lib: Path, port: int) -> subprocess.Popen:
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND), QCMIX_PORT=str(port))
    proc = subprocess.Popen([PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("测试服务启动失败")


def watch(page, tag: str) -> None:
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" and "Failed to load resource" not in m.text else None)


def new_ctx(browser, width: int, theme: str):
    ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % theme)
    return ctx


def goto_task(pg) -> None:
    pg.goto(BASE, wait_until="networkidle")
    pg.wait_for_timeout(800)
    pg.locator(".rail [aria-label='任务后台']").click()
    pg.wait_for_timeout(900)


def pick_fw(pg) -> None:
    row = pg.locator(".config-col .fw-row").first
    row.locator(".fw-pick").click()
    pg.wait_for_timeout(300)
    if row.locator(".stepper button").count() >= 2:
        row.locator(".stepper button").nth(1).click()
        pg.wait_for_timeout(350)


def open_drawer(pg) -> None:
    pg.locator(".task-next").click()
    pg.wait_for_timeout(700)


def open_sec(pg, key: str) -> None:
    pg.locator(f".pd-nav-item[data-sec='{key}']").click()
    pg.wait_for_timeout(350)


def shot(pg, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / name))


def attr(el) -> str:
    return el.get_attribute("title") or ""


def run_ui(browser) -> None:
    # ── 1) 1366 浅色：有候选片段（字幕参考画面行可见）──
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "1366-light")
    goto_task(pg)
    pick_fw(pg)
    open_drawer(pg)
    check("抽屉打开", pg.locator(".pack-drawer").count() == 1)
    check("抽屉内已无 .pd-sec-note / .fx-note / .pd-note 元素",
          pg.locator(".pack-drawer .pd-sec-note, .pack-drawer .fx-note, .pack-drawer .pd-note").count() == 0)

    # ① 输出规格
    sec = pg.locator(".pd-sec[aria-label='输出规格']")
    body = sec.inner_text()
    check("输出规格：变量说明行已删除", "变量：" not in body)
    check("输出规格：变量信息仍在模板输入 title",
          "变量：{框架} {序号} {比例} {日期} {时间}" in attr(sec.locator(".pd-input").first))
    preset = sec.get_by_label("命名预设")
    preset.select_option("custom")
    sec.get_by_role("button", name="更多变量").click()
    check("自定义命名可插入框架、比例、条目、日期、时间和序号",
          all(v in sec.inner_text() for v in ["{框架}", "{比例}", "{条目}", "{日期}", "{时间}", "＋ 序号"]))
    preset.select_option("default")
    check("输出规格：整批重编码提示已删除", "开启后整批重新编码" not in body)
    check("输出规格：出片变慢信息改统一响度 title",
          "开启后整批重新编码，出片变慢" in attr(sec.locator(".switch").first))
    shot(pg, "1366-light-spec.png")

    # ② 画面
    open_sec(pg, "visual")
    sec = pg.locator(".pd-sec[aria-label='画面']")
    body = sec.inner_text()
    check("画面：自动套用说明已删除", "每条成片自动套用" not in body)
    check("画面：自动套用信息改「效果」title",
          "每条成片自动套用" in attr(sec.locator(".pd-sec-head b").first))
    check("画面：镜像说明已删除", "约半数成片水平镜像" not in body)
    # v4.76：镜像行改为「开关 + 约半数/全部 两张档位卡」，说明 title 跟着档位卡走
    check("画面：镜像说明改镜像档位卡 title（约半数 / 全部）",
          "随机约一半成片水平镜像" in attr(sec.locator(".fx-row").nth(1).locator(".fx-level").nth(0))
          and "每条成片都水平镜像" in attr(sec.locator(".fx-row").nth(1).locator(".fx-level").nth(1)))
    check("画面：填充条件说明已删除", "仅当素材比例与成片尺寸不同时生效" not in body)
    check("画面：填充条件改「填充方式」title",
          "仅当素材比例与成片尺寸不同时生效" in attr(sec.locator(".pd-label", has_text="填充方式").first))
    shot(pg, "1366-light-visual.png")

    # ③ 音频 BGM
    open_sec(pg, "audio")
    sec = pg.locator(".pd-sec[aria-label='音频 BGM']")
    body = sec.inner_text()
    check("音频：分区头「默认」状态词随框选删除",
          sec.locator(".pd-sec-head").first.locator(".pd-sec-state").count() == 0
          and sec.locator(".pd-sec-head").first.inner_text().strip() == "背景音乐",
          sec.locator(".pd-sec-head").first.inner_text())
    check("音频：混音说明已删除", "与原声混音，不替换口播" not in body)
    check("音频：混音信息改「背景音乐」title",
          "默认与原声混音，不替换口播" in attr(sec.locator(".pd-sec-head b").first))
    check("音频：先选曲提示已删除", "先选择一首音乐" not in body)
    check("音频：先选曲提示改 BGM 开关 title",
          "先选择一首音乐，再开启" in attr(sec.locator(".switch").first))
    check("音频：音量行混音说明已删除（改「音量」title）",
          "与原声混音，不替换口播" in attr(sec.locator(".pd-label", has_text="音量").first))
    check("音频：淡入淡出默认值小字已删除", "淡入 0.3 秒" not in body and "淡出 1.5 秒" not in body)
    check("音频：音量与淡化只保留状态词「默认中」",
          sec.locator(".pd-sec-state").first.inner_text().strip() == "默认中")
    check("音频：循环说明已删除", "音乐比成片短时自动循环" not in body)
    check("音频：循环说明改循环开关 title",
          "音乐比成片短时自动循环" in attr(sec.locator(".switch").last))
    check("音频：淡入/淡出滑杆默认值仍为 0.3s / 1.5s",
          [x.strip() for x in sec.locator(".pd-slider-val").all_inner_texts()] == ["0.3s", "1.5s"])
    shot(pg, "1366-light-audio.png")

    # ④ 字幕（有候选：参考画面行可见，显示候选名；框选/预设/样式仍在）
    open_sec(pg, "subtitle")
    sec = pg.locator(".pd-sec[aria-label='字幕']")
    body = sec.inner_text()
    side = pg.locator(".pd-ref-side")
    check("字幕：参考画面行在有候选时可见且显示候选名",
          side.locator(".pd-field").count() == 3 and "素材A" in side.inner_text(), side.inner_text()[:80])
    check("字幕：两条 i 提示已删除", "遮挡只是盖住原片字幕" not in body and "裁切模式下遮挡区域" not in body)
    check("字幕：遮挡说明改「遮挡样式」title",
          "遮挡只是盖住原片字幕" in attr(sec.locator(".pd-label", has_text="遮挡样式").first)
          and "裁切模式下遮挡区域" in attr(sec.locator(".pd-label", has_text="遮挡样式").first))
    check("字幕：按百分比说明已删除", "按百分比作用到本批所有片段" not in body)
    check("字幕：按百分比信息改参考帧区 title",
          "按百分比作用到本批所有片段" in attr(pg.locator(".pd-ref-wrap")))
    check("字幕：首识别耗时提示已删除", "第一次识别较慢" not in body)
    check("字幕：首识别提示改「自动生成」title",
          "第一次识别较慢（首次约 5–10 分钟）" in attr(sec.locator(".pd-label", has_text="自动生成").first))
    shot(pg, "1366-light-subtitle.png")

    # ⑤ 包装
    open_sec(pg, "package")
    sec = pg.locator(".pd-sec[aria-label='包装']")
    body = sec.inner_text()
    check("包装：水印空态小字已删除", "未选择 · 不加水印" not in body)
    check("包装：片尾空态小字已删除", "未选择 · 不加片尾" not in body)
    check("包装：水印/片尾「选择图片」按钮仍在", sec.get_by_role("button", name="选择图片").count() == 2)
    shot(pg, "1366-light-package.png")
    ctx.close()

    # ── 2) 1366 深色：抽屉各分区仍正常（截图 + 0 报错）──
    ctx = new_ctx(browser, 1366, "dark")
    pg = ctx.new_page()
    watch(pg, "1366-dark")
    goto_task(pg)
    pick_fw(pg)
    open_drawer(pg)
    check("深色主题生效", pg.evaluate("document.documentElement.getAttribute('data-theme')") == "dark")
    for key in ("spec", "visual", "audio", "subtitle", "package"):
        open_sec(pg, key)
        shot(pg, f"1366-dark-{key}.png")
    check("深色：抽屉内无说明小字元素",
          pg.locator(".pack-drawer .pd-sec-note, .pack-drawer .fx-note, .pack-drawer .pd-note").count() == 0)
    ctx.close()

    # ── 3) 1024：无横向滚动 ──
    ctx = new_ctx(browser, 1024, "light")
    pg = ctx.new_page()
    watch(pg, "1024-light")
    goto_task(pg)
    pick_fw(pg)
    open_drawer(pg)
    open_sec(pg, "audio")
    hs = pg.evaluate("() => { const d=document.querySelector('.pack-drawer');"
                     " return {doc: document.documentElement.scrollWidth - 1024,"
                     " body: document.body.scrollWidth - document.body.clientWidth,"
                     " drawer: d ? d.scrollWidth - d.clientWidth : 0}; }")
    check("1024：抽屉无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0 and hs["drawer"] <= 0, str(hs))
    check("1024：音频分区仍渲染（无小字）",
          "背景音乐" in pg.locator(".pd-sec[aria-label='音频 BGM']").inner_text()
          and "先选择一首音乐" not in pg.locator(".pd-sec[aria-label='音频 BGM']").inner_text())
    shot(pg, "1024-light-audio.png")
    ctx.close()

    # ── 4) 空态（不勾选框架）：字幕「参考画面」行整行隐藏，预览空态文案仍在 ──
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "empty")
    goto_task(pg)
    open_drawer(pg)
    open_sec(pg, "subtitle")
    side = pg.locator(".pd-ref-side")
    check("空态：参考画面行隐藏（右列只剩快速预设/遮挡样式两行）",
          side.locator(".pd-field").count() == 2 and "参考画面" not in side.inner_text())
    check("空态：预览空态文案仍在（未被误删）",
          "本任务还没有候选片段" in pg.locator(".pd-ref-empty").inner_text())
    shot(pg, "1366-light-subtitle-empty.png")
    ctx.close()


def main() -> None:
    global BASE
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']); from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env)
    port = free_port()
    proc = start_server(lib, port)
    BASE = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                run_ui(browser)
            finally:
                browser.close()
        check("UI 无 console/pageerror", not ERRORS, ERRORS[:5])
    finally:
        proc.kill()
        time.sleep(0.3)

    # 失效样式已从 style.css 删除（应用层清理）
    css = (ROOT / "web" / "static" / "style.css").read_text(encoding="utf-8")
    check("style.css 已删除 .pd-sec-note / .fx-note / .pd-note 规则",
          ".pd-sec-note" not in css and ".fx-note" not in css and ".pd-note" not in css)

    total = len(RESULTS)
    passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
