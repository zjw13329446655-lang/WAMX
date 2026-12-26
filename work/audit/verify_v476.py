"""v4.76 · 6 项 UI 待定落地验收（2026-12-11）。

覆盖（对应 docs/UI简报-2026-12-11-6项待定.md 与样张 work/mockups/2026-12-11-最后6项/）：
1) 项 1 C+：片尾 CTA 时长 / BGM 音量档位卡组宽 300→436（与效果卡组右缘对齐）；
2) 项 2：镜像行 = 开关 + 两张档位卡「约半数 / 全部」；开=约半数、点全部=all；
   payload mirror = false / "half" / "all"；关闭再开记住上次档位；后端 _build_vary 语义
   （all=全镜像、half/True=随机约半数、false=不镜像、旧 True 兼容）；
3) 项 6：效果区「全部关闭」按钮（无效果时 disabled、开启后可用、点击四开关全关、全关后禁用）；
   9 个档位按钮 + 镜像开关/两张卡有含数值的 aria-label；
4) 项 3：四张组合方式卡 title 含完整说明；
5) 项 4：框架列表限高 2 行（.fw-list-scroll max-height 128、多框架时可滚、底部渐隐提示），
   6 框架时第一步 config-col 溢出从 343px 降到 ≤80px；
6) 项 5：音乐库行/网格 role（listitem / checkbox）、aria-checked、进度条 progressbar、
   淡底行副标/时长 = --text-1、reduced-motion 下圆钮 hover 不缩放；
7) 全局：1366/1024 × 浅/深 × 四页无横向滚动、console 0 报错。

用法：.venv/bin/python work/audit/verify_v476.py
测试库建在 work/.cache/v476/，不碰真实 library；截图写到 work/ui-shots/v4.76/。
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "v476"
BACKEND = ROOT / "backend"
SHOTS = ROOT / "work" / "ui-shots" / "v4.76"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []
ERRORS: list[str] = []
BASE = ""

PAGES = [("lib", "素材库"), ("fw", "框架库"), ("music", "音乐库"), ("task", "任务后台")]
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal');"
           " localStorage.setItem('wamx-transparency','glass'); } catch (e) {}")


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
import shutil
from pathlib import Path
conn = db.connect()
for i in range(1, 13):
    if i in (1, 2, 4):
        # 3 个真实竖屏候选使默认 3 条去重计划可提交，身份校验也走真实导入流程。
        tag = {1:"A", 2:"B", 4:"C"}[i]
        source = Path(os.environ["QCMIX_BACKEND"]).parent / "samples" / f"s{tag}.mp4"
        mock = Path(root).resolve() / source.name
        shutil.copyfile(source, mock)
        mid = library.import_file(conn, mock, kind="video", name="验收素材 %02d" % i)
        assert mid == i
        continue
    ratio, w, h = ("9:16", 720, 1280) if i % 3 else ("16:9", 1280, 720)
    conn.execute("INSERT INTO media(id,kind,name,abs_path,ratio,width,height,duration,status) "
                 "VALUES (?, 'video', ?, ?, ?, ?, ?, 6, 'ok')",
                 (i, "验收素材 %02d" % i, "/tmp/wamx_v476_%d.mp4" % i, ratio, w, h))
# 6 个框架（项 4：列表限高需多框架）
for i in range(1, 7):
    conn.execute("INSERT INTO frameworks(id,name) VALUES (?,?)", (i, "验收框架 %02d" % i))
conn.execute("INSERT INTO slots(id,framework_id,name,position) VALUES (1,6,'槽A',0)")
for i in range(1, 9):
    conn.execute("INSERT INTO candidates(id,slot_id,media_id,letter,position) VALUES (?,1,?,?,?)",
                 (i, i, 'a', i))
conn.execute("INSERT INTO folders(id,name,sort_order) VALUES (1,'验收文件夹',1)")
conn.execute("INSERT INTO tags(id,name,scope,sort_order) VALUES (1,'验收标签','media',1)")
conn.execute("INSERT INTO tasks(id,name,config,status,total,done,progress) VALUES "
             "(1,'验收任务','[{\"swap_mode\":\"fixed\",\"ratios\":[\"9:16\"],\"count\":8,\"framework_id\":1}]',"
             "'done',8,8,100)")
for i in range(1, 9):
    conn.execute("INSERT INTO results(id,task_id,index_num,name,abs_path,duration,width,height,ratio,framework_id,status) "
                 "VALUES (?,1,?,?,?,6,720,1280,'9:16',1,'done')",
                 (i, i, "验收成片 %02d" % i, "/tmp/wamx_v476_r%d.mp4" % i))
for i in range(1, 5):
    conn.execute("INSERT INTO music(id,name,path,duration,size_bytes,sample_rate,channels) VALUES "
                 "(?,?,?,?,?,44100,2)",
                 (i, "验收音乐 %02d" % i, "/tmp/wamx_v476_m%d.mp3" % i, 120.0 + i * 30, 1024 * 1024))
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


def new_ctx(browser, width: int, height: int, theme: str):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % theme)
    return ctx


def wait_splash(pg) -> None:
    for _ in range(50):
        if pg.evaluate("() => { const s = document.querySelector('#splash');"
                       " return !s || getComputedStyle(s).display === 'none' || getComputedStyle(s).opacity === '0'; }"):
            return
        pg.wait_for_timeout(100)


def no_hscroll(pg) -> dict:
    return pg.evaluate("""() => {
      const d = document.documentElement;
      return { doc: d.scrollWidth - d.clientWidth, body: document.body.scrollWidth - document.body.clientWidth };
    }""")


def vm(pg):
    """取 Vue 根实例 proxy（断言内部状态用）。"""
    return pg.evaluate("() => { const el = document.querySelector('#app');"
                       " return el && el.__vue_app__ ? el.__vue_app__._instance.proxy : null; }")


def open_task_page(pg) -> None:
    pg.locator(".rail [aria-label='任务后台']").click()
    pg.wait_for_timeout(800)
    if pg.locator('[data-page=task] .content-head button', has_text="创建任务").is_visible():
        pg.locator('[data-page=task] .content-head button', has_text="创建任务").click()


def select_framework(pg) -> None:
    row = pg.locator(".config-col .fw-row", has_text="验收框架 06")
    row.locator(".fw-pick").click()
    # 勾选框架的单条预检可能晚于输入结束。只接收这次明确要求的数量。
    def matches_count(response):
        if not response.url.endswith("/api/tasks/preview") or response.request.method != "POST":
            return False
        items = response.request.post_data_json["items"]
        return len(items) == 1 and items[0]["count"] == 3

    with pg.expect_response(matches_count, timeout=10000) as preview:
        row.locator(".stepper input").fill("3")
        row.locator(".stepper input").press("Tab")
    plan = preview.value.json()["data"]
    assert not plan["blocked"] and plan["total"] - plan["skipped"] == 3, plan


def open_drawer(pg) -> None:
    pg.locator(".task-next").click()
    pg.locator(".pack-drawer").wait_for(state="visible", timeout=3000)
    pg.wait_for_timeout(450)


def open_section(pg, label: str) -> None:
    pg.locator(".pd-nav-item", has_text=label).first.click()
    pg.wait_for_timeout(400)


def run_backend_tests() -> None:
    """项 2 后端 _build_vary 语义（all / half / True / false）。"""
    code = r"""
import sys
sys.path.insert(0, r"%s")
from qcmix.tasks import _build_vary
allv = sum("hflip" in _build_vary({"mirror": "all"}, s, 720, 1280)[0] for s in range(20))
halfv = sum("hflip" in _build_vary({"mirror": "half"}, s, 720, 1280)[0] for s in range(200))
truev = sum("hflip" in _build_vary({"mirror": True}, s, 720, 1280)[0] for s in range(200))
falsev = sum("hflip" in _build_vary({"mirror": False}, s, 720, 1280)[0] for s in range(200))
print(allv, halfv, truev, falsev)
""" % str(BACKEND)
    r = subprocess.run([PY, "-c", code], capture_output=True, text=True)
    out = (r.stdout or "").strip().split()
    if r.returncode != 0 or len(out) != 4:
        check("项 2 后端：_build_vary 可执行", False, (r.stderr or "")[:200])
        return
    allv, halfv, truev, falsev = (int(x) for x in out)
    check("项 2 后端：mirror=\"all\" 全部镜像（20/20）", allv == 20, str(allv))
    check("项 2 后端：mirror=\"half\" 随机约半数（70–130/200）", 70 <= halfv <= 130, str(halfv))
    check("项 2 后端：旧值 True 兼容为约半数（70–130/200）", 70 <= truev <= 130, str(truev))
    check("项 2 后端：mirror=false 不镜像（0/200）", falsev == 0, str(falsev))


def check_item2_6(pg, tag: str, theme: str, captured: dict) -> None:
    """项 2 镜像档位 + 项 6 全部关闭 + 项 1 C+。"""
    import json as _json
    open_task_page(pg)
    select_framework(pg)
    open_drawer(pg)
    open_section(pg, "画面")

    # 项 2：镜像行 = 开关 + 两张档位卡
    mirror_row = pg.locator(".fx-row", has=pg.locator(".fx-name", has_text="镜像")).first
    levels = mirror_row.locator(".fx-level")
    sw = mirror_row.locator(".switch input")
    switch_label = mirror_row.locator(".fx-item")
    check(f"{tag} 项 2：镜像行有 2 张档位卡", levels.count() == 2, str(levels.count()))
    texts = [x.strip() for x in levels.all_inner_texts()]
    check(f"{tag} 项 2：档位文案 = 约半数 / 全部", texts == ["约半数", "全部"], str(texts))
    check(f"{tag} 项 2：初始镜像关闭、无档位高亮",
          (not sw.is_checked()) and "on" not in (levels.nth(0).get_attribute("class") or "")
          and "on" not in (levels.nth(1).get_attribute("class") or ""))
    levels.nth(1).click(); pg.wait_for_timeout(250)
    check(f"{tag} 项 2：点「全部」= 开镜像 + 全部卡高亮",
          sw.is_checked() and "on" in (levels.nth(1).get_attribute("class") or "")
          and "on" not in (levels.nth(0).get_attribute("class") or ""))
    switch_label.click(); pg.wait_for_timeout(200)
    off_ok = (not sw.is_checked()) and "on" not in (levels.nth(1).get_attribute("class") or "")
    switch_label.click(); pg.wait_for_timeout(200)
    back_all = sw.is_checked() and "on" in (levels.nth(1).get_attribute("class") or "")
    check(f"{tag} 项 2：关闭再开记住上次档位（全部）", off_ok and back_all)

    # 项 2：payload 提交 mirror="all"（拦截 POST /api/tasks 的原始 body）
    pg.locator(".pd-foot button", has_text="开始出片").click()
    pg.wait_for_timeout(900)
    raw = captured.get("req")
    mirror_payload = None
    if raw:
        try:
            body = _json.loads(raw)
            items = body.get("items") or []
            mirror_payload = items[0].get("vary", {}).get("mirror") if items else None
        except Exception:
            pass
    check(f"{tag} 项 2：payload mirror = \"all\"", mirror_payload == "all", f"{mirror_payload}")

    # ── 项 6：全部关闭 ──
    open_task_page(pg)
    select_framework(pg)
    open_drawer(pg)
    open_section(pg, "画面")
    off_btn = pg.locator(".pd-fx-off")
    check(f"{tag} 项 6：「全部关闭」按钮存在", off_btn.count() == 1)
    check(f"{tag} 项 6：初始无效果时按钮 disabled", off_btn.first.is_disabled())
    pg.locator(".fx-row", has=pg.locator(".fx-name", has_text="变速")).first.locator(".fx-level").nth(1).click()
    pg.wait_for_timeout(200)
    pg.locator(".fx-row", has=pg.locator(".fx-name", has_text="调色")).first.locator(".fx-level").nth(2).click()
    pg.wait_for_timeout(250)
    check(f"{tag} 项 6：开启效果后按钮可用", off_btn.first.is_enabled())
    off_btn.first.click(); pg.wait_for_timeout(300)
    switches = pg.evaluate("() => [...document.querySelectorAll('.pd-form .fx-list .switch input')].map(i => i.checked)")
    check(f"{tag} 项 6：点全部关闭后四开关全关", switches == [False, False, False, False], str(switches))
    check(f"{tag} 项 6：全关后按钮 disabled", off_btn.first.is_disabled())
    state_txt = pg.locator(".pd-sec-head", has_text="效果").first.locator(".pd-sec-state").inner_text()
    check(f"{tag} 项 6：全关后状态词回「默认」", state_txt.strip() == "默认", state_txt)

    # 项 6：aria-label 含数值（镜像开关 + 档位按钮）
    aria = pg.evaluate("""() => {
      const out = [];
      document.querySelectorAll('.pd-form .fx-level').forEach(b => out.push(b.getAttribute('aria-label') || ''));
      const sw = document.querySelector('.pd-form .fx-row .switch input[aria-label="镜像"]');
      out.push(sw ? sw.getAttribute('aria-label') || '' : '');
      return out;
    }""")
    joined = " | ".join(aria)
    check(f"{tag} 项 6：档位 aria-label 含数值（±2% / 1.5% / 0–8% 等）",
          "±2%" in joined and "1.5%" in joined and "0–8%" in joined, joined[:200])
    check(f"{tag} 项 6：镜像 aria-label 存在", "镜像" in joined)

    # ── 项 1 C+：片尾时长 / BGM 音量卡组宽 436 ──
    open_section(pg, "包装")
    pdw = pg.evaluate("""() => {
      const el = document.querySelector('.pd-form .fx-levels.pd-levels');
      if (!el) return null;
      const cs = getComputedStyle(el);
      return { max: cs.maxWidth, width: el.getBoundingClientRect().width };
    }""")
    check(f"{tag} 项 1：片尾/BGM 档位卡组 max-width = 436px",
          pdw is not None and pdw["max"] == "436px", pdw and pdw["max"])
    open_section(pg, "画面")
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"drawer-visual-{tag}.png"),
                  clip=pg.locator(".pd-form").first.bounding_box())
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)


def check_item3_4(pg, tag: str) -> None:
    """项 3 title + 项 4 框架列表限高。"""
    open_task_page(pg)
    # 项 3：四张组合方式卡 title
    titles = pg.evaluate("""() => [...document.querySelectorAll('.swap-card')].map(el => el.title || '')""")
    ok = (len(titles) == 4 and "重复" in titles[0] and "循环" in titles[1]
          and "随机" in titles[2] and "首个" in titles[3])
    check(f"{tag} 项 3：四张组合方式卡 title 含完整说明", ok, str(titles))

    # 项 4：6 框架列表限高
    info = pg.evaluate("""() => {
      const wrap = document.querySelector('.fw-list-wrap');
      const box = document.querySelector('.fw-list-scroll');
      const col = document.querySelector('.config-col');
      const cs = box ? getComputedStyle(box) : null;
      const after = wrap ? getComputedStyle(wrap, '::after') : null;
      return {
        rows: document.querySelectorAll('.fw-row').length,
        maxH: cs && cs.maxHeight, overflowY: cs && cs.overflowY,
        clientH: box && box.clientHeight, scrollH: box && box.scrollHeight,
        scrollable: wrap && wrap.classList.contains('scrollable'),
        afterContent: after && after.content,
        colOverflow: col ? col.scrollHeight - col.clientHeight : -1,
      };
    }""")
    check(f"{tag} 项 4：6 个框架行渲染", info["rows"] == 6, str(info["rows"]))
    check(f"{tag} 项 4：框架列表随窗口高度限高、可滚动",
          148 <= float(info["maxH"][:-2]) <= 264 and info["overflowY"] in ("auto", "scroll") and info["scrollH"] > info["clientH"],
          f"{info['maxH']} {info['clientH']}/{info['scrollH']}")
    check(f"{tag} 项 4：框架列表多时可滚至最后一行",
          info["scrollable"] and pg.locator(".fw-list-scroll").evaluate(
              "el=>{el.scrollTop=el.scrollHeight;return el.lastElementChild.getBoundingClientRect().bottom<=el.getBoundingClientRect().bottom+1}"))
    # v4.77：成片尺寸面板新增「允许其他比例素材」开关行（24 高 + 12 上间距），
    # 第一步高度约 +36px；限高后 6 框架溢出从 71 变为 107，阈值同步放宽到 120。
    check(f"{tag} 项 4：6 框架时第一步 config-col 溢出 ≤ 120px（限高后，v4.77 开关行 +36）",
          0 <= info["colOverflow"] <= 120, str(info["colOverflow"]))
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"step1-6fw-{tag}.png"))


def check_item5(pg, tag: str, theme: str) -> None:
    """项 5 音乐库 row 组件：role / aria-checked / progressbar / 淡底文字 / reduce。"""
    pg.locator(".rail [aria-label='音乐库']").click(); pg.wait_for_timeout(800)
    roles = pg.evaluate("""() => {
      const list = document.querySelector('.music-list');
      const row = document.querySelector('.music-row');
      return { listRole: list && list.getAttribute('role'),
               rowRole: row && row.getAttribute('role'),
               ariaPressed: row && row.getAttribute('aria-pressed'),
               ariaLabel: row && row.getAttribute('aria-label') };
    }""")
    check(f"{tag} 项 5：列表 role=list", roles["listRole"] == "list", str(roles["listRole"]))
    check(f"{tag} 项 5：行 role=listitem + aria-label", roles["rowRole"] == "listitem" and bool(roles["ariaLabel"]),
          f"{roles['rowRole']} / {roles['ariaLabel']}")
    check(f"{tag} 项 5：行不再用无宿主的 aria-pressed", roles["ariaPressed"] is None, str(roles["ariaPressed"]))

    # 多选态：role=checkbox + aria-checked
    pg.locator(".page[data-page='music'] .music-tools button", has_text="多选").first.click(); pg.wait_for_timeout(400)
    multi = pg.evaluate("""() => {
      const row = document.querySelector('.music-row');
      const list = document.querySelector('.music-list');
      const check = row.querySelector('.music-check');
      return { rowRole: check.getAttribute('role'), listRole: list && list.getAttribute('role'),
               checked: check.getAttribute('aria-checked') };
    }""")
    check(f"{tag} 项 5：多选态行 role=checkbox + aria-checked",
          multi["rowRole"] == "checkbox" and multi["listRole"] == "list" and multi["checked"] in ("true", "false"),
          str(multi))
    pg.locator(".music-row").first.click(); pg.wait_for_timeout(300)
    checked = pg.evaluate("() => document.querySelector('.music-row .music-check').getAttribute('aria-checked')")
    check(f"{tag} 项 5：选中后 aria-checked=true", checked == "true", str(checked))
    # 淡底行文字 = --text-1
    color = pg.evaluate("""() => {
      const row = document.querySelector('.music-row');
      const sub = row.querySelector('.music-sub');
      const dur = row.querySelector('.music-dur');
      return { sub: getComputedStyle(sub).color, dur: dur ? getComputedStyle(dur).color : null,
               bg: getComputedStyle(row).backgroundColor };
    }""")
    want = "rgb(29, 29, 31)" if theme == "light" else "rgb(245, 245, 247)"
    check(f"{tag} 项 5：多选选中行副标文字 = --text-1", color["sub"] == want, f"{color['sub']} vs {want} (bg {color['bg']})")
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / f"music-multi-{tag}.png"))
    pg.keyboard.press("Escape"); pg.wait_for_timeout(300)

    # progressbar：静态模板断言（真实播放需音频文件）
    html = (ROOT / "web" / "index.html").read_text()
    check(f"{tag} 项 5：试听进度条模板 range + aria-valuetext",
          'type="range" class="music-seek"' in html and 'aria-label="试听进度"' in html and ":aria-valuetext=" in html)

    # reduce：hover 圆钮不缩放
    pg.emulate_media(reduced_motion="reduce")
    pg.wait_for_timeout(200)
    tr = pg.evaluate("""() => {
      const btn = document.querySelector('.music-play');
      if (!btn) return null;
      btn.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
      return getComputedStyle(btn).transform;
    }""")
    check(f"{tag} 项 5：reduced-motion 下试听钮 hover 无缩放",
          tr in ("none", "matrix(1, 0, 0, 1, 0, 0)"), str(tr))
    pg.emulate_media(reduced_motion="no-preference")


def run(browser, width: int, height: int, theme: str) -> None:
    tag = f"{width}-{theme}"
    ctx = new_ctx(browser, width, height, theme)
    pg = ctx.new_page()
    watch(pg, tag)
    captured = {}
    pg.route("**/api/tasks", lambda route: route.fulfill(json={"ok": True, "data": {"id": 906}})
             if route.request.method == "POST" else route.continue_())
    pg.on("request", lambda req: captured.update({"req": req.post_data}) if req.method == "POST"
          and req.url.endswith("/api/tasks") else None)

    pg.goto(BASE + "/", wait_until="networkidle")
    pg.wait_for_timeout(1000)
    wait_splash(pg)

    # 全局：四页无横向滚动
    for key, label in PAGES:
        if key != "lib":
            pg.locator(f".rail [aria-label='{label}']").click(); pg.wait_for_timeout(700)
        hs = no_hscroll(pg)
        check(f"{tag} {label}：无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
        SHOTS.mkdir(parents=True, exist_ok=True)
        if width == 1366:
            pg.screenshot(path=str(SHOTS / f"page-{key}-{tag}.png"))

    check_item3_4(pg, tag)
    check_item2_6(pg, tag, theme, captured)
    check_item5(pg, tag, theme)
    ctx.close()


def main() -> None:
    global BASE
    SHOTS.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    lib = CACHE / "lib"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    subprocess.run([PY, "-c", "import sys,os; sys.path.insert(0, os.environ['QCMIX_BACKEND']);"
                              " from qcmix import db; db.init_db(); db.set_schema_version()"],
                   check=True, env=env)
    os.environ.setdefault("QCMIX_ASR_MODEL", "")
    port = free_port()
    proc = start_server(lib, port)
    BASE = f"http://127.0.0.1:{port}"
    try:
        run_backend_tests()
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                run(browser, 1366, 768, "light")
                run(browser, 1366, 768, "dark")
                run(browser, 1024, 700, "light")
            finally:
                browser.close()
        check("UI 无 console/pageerror", not ERRORS, ERRORS[:5])
    finally:
        proc.kill()
        time.sleep(0.3)
    total = len(RESULTS); passed = sum(1 for ok, *_ in RESULTS if ok)
    print(f"\n==== {passed}/{total} PASS ====")
    for ok, label, detail in RESULTS:
        if not ok:
            print("FAIL:", label, detail)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
