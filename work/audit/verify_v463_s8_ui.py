"""v4.63 S8 字幕 UI 验收（自起临时实例，可独立复跑）。

覆盖：
  抽屉第 4 分区「字幕」（顺序：输出规格 / 画面 / 音频 BGM / 字幕 / 包装）
  原片字幕遮挡：参考帧 240×427（1024 → 180）· 候选取自本任务已勾选框架（取第一条可用候选）+
    「换一个片段看」轮换 · 遮挡框选（2px --media-mark 描边 + --media-mark-fill + 10px 四角手柄 +
    墨底标签）· pointer 拖动移动 / 四角缩放（百分比坐标 → taskSubtitle.block.box 且框 style 同步）·
    四个快捷预设（底部 20% / 顶部 20% / 中部 20% / 清除=关闭开关）· 遮挡样式 seg（模糊 / 纯色条 / 裁切）·
    两条提示 · 键盘替代（方向键移动 1% / Shift+方向键改尺寸 / Home 复位 / :focus-visible 焦点环）·
    无候选空态
  生成字幕：默认关 + 首识别耗时提示 · 字号 / 位置 / 描边 / 背景条 2×2 · 240×427 静态预览
    （字号 / 位置 / 描边阴影 / 底条实时反映）· 摘要同源 · 分区状态词
  payload：POST /api/tasks 顶层 subtitle 与后端契约逐字段比对（默认 / 自定义 / 清除）·
    真实创建 1 条任务并核对落库 subtitle（临时实例）
  1366 / 1024 × 浅/深：5 分区总览截图 · 无横向滚动 · console 0 error

前置：无。脚本会：
  1) 把真实 library 复制到 work/.cache/s8-lib（sqlite backup，不动真实库）；
  2) 建 1 个短框架（1 槽 2 候选，a 组）用于参考帧与出片 payload；
  3) 用 work/audit/launch_c1_ui_server.py 起临时实例（优先 8801，被占用则顺延 8801–8830，
     QCMIX_LIBRARY_DIR / QCMIX_OUTPUT_DIR 都指向 work/.cache 下）；
  4) Playwright 跑完全部断言后关实例。

用法：.venv/bin/python work/audit/verify_v463_s8_ui.py
输出：work/ui-shots/v4.63/s8/*.png + stdout CHECK 行与总结；退出码 0 = 全绿。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache"
LIB = CACHE / "s8-lib"
OUT = CACHE / "s8-out"
SHOTS = ROOT / "work" / "ui-shots" / "v4.63" / "s8"
SHOTS.mkdir(parents=True, exist_ok=True)

CHECKS: list[tuple[str, bool, str]] = []
ERRORS: list[str] = []
BASE = ""
SEED: dict = {}

DEFAULT_BOX = {"x": 0, "y": 74, "w": 100, "h": 15}
DEFAULT_STYLE = "blur"
DEFAULT_GEN = {"en": False, "size": "m", "pos": "bottom", "stroke": True, "bg": "none"}

# Vue 根实例（生产构建没有 devtools，从 #app 的 vnode 拿 proxy 读前端状态）
VM = "document.querySelector('#app')._vnode.component.proxy"


# ────────────────────────────────────────────────────────────
# 基础工具
# ────────────────────────────────────────────────────────────
def check(name: str, ok: bool, detail: str = "") -> bool:
    CHECKS.append((name, bool(ok), detail))
    print(("CHECK ok   " if ok else "CHECK FAIL ") + name + (("  [" + detail + "]") if detail else ""),
          flush=True)
    return bool(ok)


def free_port() -> int:
    for port in range(8801, 8831):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("8801–8830 都被占用，无法起临时实例")


def api(base: str, path: str, method: str = "GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))["data"]


def prepare_library() -> None:
    """复制真实库（sqlite backup + 目录拷贝），全程不写真实 library。"""
    if LIB.exists():
        shutil.rmtree(LIB)
    LIB.mkdir(parents=True)
    src_db = ROOT / "library" / "library.db"
    if src_db.is_file():
        s = sqlite3.connect(src_db)
        d = sqlite3.connect(LIB / "library.db")
        try:
            with d:
                s.backup(d)
        finally:
            s.close()
            d.close()
        for name in ["media", ".thumbs", ".segments", ".covers", "assets", "music"]:
            p = ROOT / "library" / name
            if p.is_dir():
                shutil.copytree(p, LIB / name, dirs_exist_ok=True)
    else:
        # A6a：干净检出（无开发机真实库）→ 现场生成最小夹具库（2 条片段 + 框架/候选）
        from fixtures.seed_library import seed_minimal_library
        seed_minimal_library(LIB)
    (LIB / "music").mkdir(exist_ok=True)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)


def start_server() -> tuple[subprocess.Popen, str]:
    global BASE
    port = free_port()
    env = {**os.environ,
           "QCMIX_LIBRARY_DIR": str(LIB),
           "QCMIX_OUTPUT_DIR": str(OUT),
           "QCMIX_PORT": str(port),
           "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "work" / "audit" / "launch_c1_ui_server.py")],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    BASE = f"http://127.0.0.1:{port}"
    deadline = time.time() + 40
    probe = httpx.Client(trust_env=False, timeout=1.5)
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                if probe.get(BASE + "/api/health").status_code == 200:
                    print("临时实例:", BASE, flush=True)
                    return proc, BASE
            except Exception:
                pass
            time.sleep(0.15)
    finally:
        probe.close()
    out = ""
    try:
        proc.terminate()
        out = proc.communicate(timeout=5)[0] or ""
    except Exception:
        proc.kill()
    raise RuntimeError("临时实例未启动：\n" + out[-1500:])


def stop_server(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()


def seed() -> None:
    """短框架：1 槽 2 候选（a 组），供参考帧轮换与出片 payload 用。"""
    media = api(BASE, "/api/media?kind=clip&limit=200")
    usable = [m for m in media["items"] if m.get("status") == "ok"]
    prefer = [m for m in usable if (m.get("ratio") == "9:16" and m.get("duration"))]
    picked = (prefer or usable)[:2]
    assert len(picked) == 2, "临时库里没有 2 条可用片段"
    fw = api(BASE, "/api/frameworks", "POST", {"name": "S8验收框架"})
    slot = api(BASE, f"/api/frameworks/{fw['id']}/slots", "POST", {"name": "主槽"})
    api(BASE, f"/api/slots/{slot['id']}/candidates", "POST", {"media_ids": [m["id"] for m in picked]})
    detail = api(BASE, f"/api/frameworks/{fw['id']}")
    cands = detail["slots"][0]["candidates"]
    for c in cands:
        api(BASE, f"/api/candidates/{c['id']}", "PATCH", {"letter": "a"})
    detail = api(BASE, f"/api/frameworks/{fw['id']}")
    cands = detail["slots"][0]["candidates"]
    SEED.update({
        "fw": fw["id"],
        "fw_name": "S8验收框架",
        "cand_media": [c["media_id"] for c in cands],
        "cand_names": [c["media_name"] for c in cands],
    })
    print("种子数据:", json.dumps(SEED, ensure_ascii=False), flush=True)


# ────────────────────────────────────────────────────────────
# Playwright 工具
# ────────────────────────────────────────────────────────────
INIT_JS = ("try { localStorage.setItem('wamx-theme','%s'); localStorage.setItem('wamx-nav','rail');"
           " localStorage.setItem('wamx-side','open'); localStorage.setItem('wamx-motion','normal'); } catch (e) {}")


def watch(page, tag: str) -> None:
    page.on("console", lambda m: ERRORS.append(f"[{tag}] console.{m.type}: {m.text}")
            if m.type == "error" else None)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag}] pageerror: {e}"))


def new_ctx(browser, width: int = 1366, theme: str = "light"):
    ctx = browser.new_context(viewport={"width": width, "height": 768}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS % theme)
    return ctx


def shot(page, name: str, el=None) -> None:
    page.wait_for_timeout(260)
    path = SHOTS / name
    if el is not None:
        el.screenshot(path=str(path))
    else:
        page.screenshot(path=str(path))
    print("shot", path.name, flush=True)


def goto_root(page) -> None:
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_timeout(700)


def goto_task(page) -> None:
    goto_root(page)
    page.locator(".rail [aria-label='任务后台']").click()
    try:
        page.wait_for_selector(".config-col .fw-row", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(500)


def select_seed_fw(page, count: int = 1) -> None:
    if page.locator('[data-page=task] .content-head button', has_text="创建任务").is_visible():
        page.locator('[data-page=task] .content-head button', has_text="创建任务").click()
    row = page.locator(".config-col .fw-row", has_text=SEED["fw_name"]).first
    if "on" not in (row.get_attribute("class") or ""):
        row.click()
        page.wait_for_timeout(220)
    steps = row.locator(".stepper button")
    cur = int(row.locator(".stepper input").input_value() or 0)
    for _ in range(max(0, count - cur)):
        steps.nth(1).click()
    page.wait_for_timeout(320)


def open_drawer(page) -> None:
    page.locator(".task-next").click()
    page.wait_for_selector(".pack-drawer")
    page.wait_for_timeout(550)


def open_sub(page) -> None:
    page.locator(".pd-nav-item[data-sec='subtitle']").click()
    page.wait_for_timeout(550)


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
    """v4.67 起第一步摘要条已移除；摘要只有抽屉右侧卡片，按「k v · k v」拼文本。"""
    ks = [x.strip() for x in page.locator(".pd-sum-k").all_inner_texts()]
    vs = [x.strip() for x in page.locator(".pd-sum-v").all_inner_texts()]
    rows = [f"{k} {v}" for k, v in zip(ks, vs)]
    return " · ".join(rows), rows


def vm(page, expr: str):
    """读 Vue 根实例上的前端状态（断言框坐标 / 生成样式 / payload）。"""
    return page.evaluate("() => { const vm = " + VM + "; return " + expr + "; }")


def sub_state(page) -> dict:
    return vm(page, "JSON.parse(JSON.stringify(vm.taskSubtitle))")


def box_state(page) -> dict:
    return vm(page, "JSON.parse(JSON.stringify(vm.taskSubtitle.block.box))")


def box_style(page) -> dict:
    return page.locator(".pd-box").evaluate(
        "el => { const s = el.style; return { left: s.left, top: s.top, width: s.width, height: s.height }; }")


def switch_of(page, label: str):
    return page.locator(f".pd-sec label.switch:has(input[aria-label='{label}'])")


def drag(page, x1: float, y1: float, x2: float, y2: float, steps: int = 8) -> None:
    page.mouse.move(x1, y1)
    page.mouse.down()
    page.mouse.move(x2, y2, steps=steps)
    page.mouse.up()
    page.wait_for_timeout(260)


def focus_box_by_tab(pg, n: int = 40) -> bool:
    """真实键盘 Tab 到达遮挡框（程序化 focus() 不触发 :focus-visible，键盘路径才是 a11y 实况）。"""
    pg.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
    for _ in range(n):
        pg.keyboard.press("Tab")
        pg.wait_for_timeout(45)
        if pg.evaluate("() => !!(document.activeElement && document.activeElement.classList.contains('pd-box'))"):
            return True
    return False


def pct_eq(style_val: str, num: float, tol: float = 0.05) -> bool:
    try:
        return abs(float(str(style_val).replace("%", "")) - float(num)) <= tol
    except Exception:
        return False


def box_style_synced(pg) -> bool:
    b, s = box_state(pg), box_style(pg)
    return (pct_eq(s["left"], b["x"]) and pct_eq(s["top"], b["y"])
            and pct_eq(s["width"], b["w"]) and pct_eq(s["height"], b["h"]))


def summary_value(page) -> tuple[str, dict]:
    """v4.67 起摘要只有抽屉右侧卡片：读「字幕」行的值与 title。"""
    row = page.locator(".pd-sum-row", has_text="字幕").first
    v = row.locator(".pd-sum-v").inner_text().strip()
    return v, {"v": v, "title": row.locator(".pd-sum-v").get_attribute("title") or ""}


# ────────────────────────────────────────────────────────────
# 1) 1366 浅色：分区 / 参考帧 / 框选（拖动 + 四角缩放 + 预设 + 键盘）/ 生成字幕 / 摘要
# ────────────────────────────────────────────────────────────
def run_1366_light(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "1366-light")
    goto_task(pg)

    select_seed_fw(pg, 2)
    open_drawer(pg)
    _sum = summary_pair(pg)[0]
    check("摘要卡默认「字幕 开」（遮挡默认开）",
          _sum == "命名 默认 · BGM 未选 · 字幕 开 · 水印 无 · 片尾 关", _sum)

    # 5 分区导航：顺序 / 第 4 项字幕 / 状态词
    nav = pg.locator(".pd-nav-item")
    names = [t.split("\n")[0].strip() for t in nav.all_inner_texts()]
    check("抽屉分区 5 项且顺序为 输出规格/画面/音频 BGM/字幕/包装",
          nav.count() == 5 and names == ["输出规格", "画面", "音频 BGM", "字幕", "包装"], "/".join(names))
    sub_icon = nav.nth(3).locator("svg").first
    check("字幕分区图标为内联 SVG（1.8 描边 / currentColor）",
          sub_icon.count() == 1
          and sub_icon.get_attribute("stroke-width") == "1.8"
          and sub_icon.get_attribute("stroke") == "currentColor")
    check("字幕分区状态词默认", nav.nth(3).locator(".pd-nav-state").inner_text().strip() == "默认")

    # 5 分区总览截图（1366 浅色）
    for sec in ("spec", "visual", "audio", "subtitle", "package"):
        pg.locator(f".pd-nav-item[data-sec='{sec}']").click()
        pg.wait_for_timeout(320)
        shot(pg, f"1366-light-drawer-{sec}.png")
    open_sub(pg)

    sec = pg.locator(".pd-sec[aria-label='字幕']")
    check("字幕分区渲染（原片字幕遮挡 / 生成字幕）",
          sec.count() == 1 and "原片字幕遮挡" in sec.inner_text() and "生成字幕" in sec.inner_text())
    check("遮挡默认开启 + 生成字幕默认关闭",
          "已开启" in sec.locator(".pd-sec-state").nth(0).inner_text()
          and "默认关闭" in sec.locator(".pd-sec-state").nth(1).inner_text())
    check("两条提示已移除（v4.68 改悬停 title）",
          "遮挡只是盖住原片字幕" not in sec.inner_text()
          and "裁切模式下遮挡区域" not in sec.inner_text()
          and "遮挡只是盖住原片字幕" in (sec.locator(".pd-label", has_text="遮挡样式").first.get_attribute("title") or ""))
    check("底部注已移除（v4.68 改 title）",
          "按百分比作用到本批所有片段" not in sec.inner_text()
          and "按百分比作用到本批所有片段" in (pg.locator(".pd-ref-wrap").get_attribute("title") or ""))

    # 参考帧 240×427（9:16）
    ref = pg.locator(".pd-ref")
    rb = ref.bounding_box()
    check("参考帧 240×427（9:16）",
          abs(rb["width"] - 240) < 1 and abs(rb["height"] / rb["width"] - 16 / 9) < 0.02,
          f"{rb['width']:.1f}×{rb['height']:.1f}")
    img = pg.locator(".pd-ref-img img")
    src = img.get_attribute("src") or ""
    check("参考帧取自本任务候选片段（第一条可用候选缩略图）",
          src == "/api/thumb/" + str(SEED["cand_media"][0]), src)
    img_ok = img.evaluate("el => el.complete && el.naturalWidth > 0")
    check("参考帧缩略图加载成功", bool(img_ok))
    check("参考画面来源文案（候选片段名）",
          SEED["cand_names"][0] in pg.locator(".pd-ref-side").inner_text())
    check("换一个片段看可用 + 候选计数 1 / 2",
          pg.get_by_role("button", name="换一个片段看").is_enabled()
          and "第 1 / 2 个候选" in sec.inner_text())

    # 遮挡框选规格
    box = pg.locator(".pd-box")
    bs = box.evaluate("el => { const s = getComputedStyle(el); return { bw: s.borderTopWidth, bc: s.borderTopColor,"
                      " bg: s.backgroundColor, cursor: s.cursor }; }")
    check("遮挡框 2px --media-mark 描边 + --media-mark-fill 填充",
          bs["bw"] == "2px" and bs["bc"] == "rgb(255, 255, 255)"
          and bs["bg"] == "rgba(255, 255, 255, 0.16)", json.dumps(bs))
    handles = pg.locator(".pd-box-h")
    hb = handles.first.bounding_box()
    check("四角 10px 手柄（--media-mark 底 + 1px --overlay 边）",
          handles.count() == 4 and abs(hb["width"] - 10) < 0.6 and abs(hb["height"] - 10) < 0.6
          and handles.first.evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(255, 255, 255)")
    corners = pg.evaluate("""() => {
      const hs = [...document.querySelectorAll('.pd-box-h')];
      return hs.map(h => { const r = h.getBoundingClientRect(); return [h.dataset.h, Math.round(r.width), Math.round(r.height)]; });
    }""")
    check("手柄为四角（nw/ne/sw/se）", [c[0] for c in corners] == ["nw", "ne", "sw", "se"], str(corners))
    tag = pg.locator(".pd-box-tag")
    check("左上墨底标签「遮挡区域」（18 高 / 11px / --media-mark 底 + ink 字）",
          tag.inner_text().strip() == "遮挡区域"
          and tag.evaluate("el => [Math.round(el.getBoundingClientRect().height), getComputedStyle(el).fontSize,"
                           " getComputedStyle(el).backgroundColor, getComputedStyle(el).color]")
          == [18, "11px", "rgb(255, 255, 255)", "rgb(16, 16, 20)"],
          str(tag.evaluate("el => [Math.round(el.getBoundingClientRect().height), getComputedStyle(el).fontSize,"
                           " getComputedStyle(el).backgroundColor, getComputedStyle(el).color]")))
    check("默认遮挡选区 = 底部 20%（{0,74,100,15}）",
          box_state(pg) == DEFAULT_BOX and box_style_synced(pg), str(box_state(pg)))
    shot(pg, "1366-light-subtitle.png")

    # 拖动移动：先缩窄宽度（拖 ne 手柄），再拖框移动（x / y 同时变化）
    ne = pg.locator('.pd-box-h[data-h="ne"]').bounding_box()
    drag(pg, ne["x"] + 5, ne["y"] + 5, ne["x"] - 55, ne["y"] + 5)
    w1 = box_state(pg)
    check("拖四角手柄缩小宽度（w 100 → 约 77）且 style 同步",
          70 <= w1["w"] <= 82 and w1["x"] == 0 and box_style_synced(pg), str(w1))
    bb = pg.locator(".pd-box").bounding_box()
    drag(pg, bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2,
         bb["x"] + bb["width"] / 2 + 42, bb["y"] + bb["height"] / 2 - 150)
    w2 = box_state(pg)
    check("拖动移动框（x / y 百分比变化）且 style 同步",
          w2["x"] > w1["x"] and w2["y"] < w1["y"] and box_style_synced(pg), f"{w1} → {w2}")
    check("拖动后坐标仍为合法百分比（宽高 ≥1 / 右下角不越界）",
          0 <= w2["x"] <= 100 - w2["w"] + 0.01 and 0 <= w2["y"] <= 100 - w2["h"] + 0.01
          and w2["w"] >= 1 and w2["h"] >= 1, str(w2))
    shot(pg, "1366-light-subtitle-drag.png")

    # 四角缩放（se）
    se = pg.locator('.pd-box-h[data-h="se"]').bounding_box()
    drag(pg, se["x"] + 5, se["y"] + 5, se["x"] + 34, se["y"] + 30)
    w3 = box_state(pg)
    check("拖右下角放大（w / h 同时变大）且 style 同步",
          w3["w"] > w2["w"] and w3["h"] > w2["h"] and box_style_synced(pg), f"{w2} → {w3}")

    # 四个快捷预设
    pg.get_by_role("button", name="顶部 20%").click()
    pg.wait_for_timeout(220)
    top = box_state(pg)
    tag_cls = pg.locator(".pd-box-tag").get_attribute("class") or ""
    check("预设「顶部 20%」= {0,2,100,20} 且 style 同步",
          top == {"x": 0, "y": 2, "w": 100, "h": 20} and box_style_synced(pg), str(top))
    check("顶部预设时标签改放框内左上（不越出参考画面）", "inside" in tag_cls, tag_cls)
    pg.get_by_role("button", name="中部 20%").click()
    pg.wait_for_timeout(220)
    mid = box_state(pg)
    check("预设「中部 20%」= {0,40,100,20} 且 style 同步",
          mid == {"x": 0, "y": 40, "w": 100, "h": 20} and box_style_synced(pg), str(mid))
    pg.get_by_role("button", name="底部 20%").click()
    pg.wait_for_timeout(220)
    check("预设「底部 20%」= {0,74,100,15} 且 style 同步",
          box_state(pg) == DEFAULT_BOX and box_style_synced(pg), str(box_state(pg)))
    pg.get_by_role("button", name="清除").click()
    pg.wait_for_timeout(220)
    check("「清除」= 关闭遮挡开关（框隐藏 / 状态词已关闭）",
          vm(pg, "vm.taskSubtitle.block.en") is False
          and pg.locator(".pd-box").count() == 0
          and "已关闭" in sec.locator(".pd-sec-state").nth(0).inner_text())
    check("关闭遮挡 → 分区状态词变已设置", nav.nth(3).locator(".pd-nav-state").inner_text().strip() == "已设置")
    pg.get_by_role("button", name="底部 20%").click()
    pg.wait_for_timeout(220)
    check("点预设重新开启遮挡并回到底部 20%",
          vm(pg, "vm.taskSubtitle.block.en") is True and pg.locator(".pd-box").count() == 1
          and box_state(pg) == DEFAULT_BOX)

    # 遮挡样式 seg
    style_seg = sec.locator(".seg").first
    check("遮挡样式三选一默认模糊",
          [x.strip() for x in style_seg.locator("button").all_inner_texts()] == ["模糊", "纯色条", "裁切"]
          and "模糊" in style_seg.locator("button.on").inner_text())
    style_seg.get_by_role("button", name="纯色条").click()
    pg.wait_for_timeout(160)
    check("切换纯色条", vm(pg, "vm.taskSubtitle.block.style") == "bar"
          and "纯色条" in style_seg.locator("button.on").inner_text())
    style_seg.get_by_role("button", name="裁切").click()
    pg.wait_for_timeout(160)
    check("切换裁切", vm(pg, "vm.taskSubtitle.block.style") == "crop")
    style_seg.get_by_role("button", name="模糊").click()
    pg.wait_for_timeout(160)
    check("切回模糊", vm(pg, "vm.taskSubtitle.block.style") == "blur")

    # 换一个片段看：轮换候选（不丢选区）
    before_style = box_style(pg)
    pg.get_by_role("button", name="换一个片段看").click()
    pg.wait_for_timeout(500)
    src2 = pg.locator(".pd-ref-img img").get_attribute("src") or ""
    check("「换一个片段看」轮换到第 2 个候选",
          src2 == "/api/thumb/" + str(SEED["cand_media"][1])
          and "第 2 / 2 个候选" in sec.inner_text(), src2)
    check("换参考片段不丢选区", box_style(pg) == before_style and box_state(pg) == DEFAULT_BOX)
    pg.get_by_role("button", name="换一个片段看").click()
    pg.wait_for_timeout(400)
    check("再点回到第 1 个候选", "第 1 / 2 个候选" in sec.inner_text())

    # 键盘替代：Tab 可达 / 方向键移动 / Shift+方向键改尺寸 / Home 复位 / 焦点环
    tab_ok = focus_box_by_tab(pg)
    focus_ring = pg.evaluate("() => { const el = document.querySelector('.pd-box');"
                             " const s = getComputedStyle(el);"
                             " return [el.matches(':focus-visible'), s.outlineWidth, s.outlineColor]; }")
    check("遮挡框在 Tab 顺序内且 :focus-visible 焦点环 2px",
          tab_ok and focus_ring[0] is True and focus_ring[1] == "2px"
          and focus_ring[2] == "rgb(255, 255, 255)", f"tab={tab_ok} {focus_ring}")
    pg.get_by_role("button", name="中部 20%").click()
    pg.wait_for_timeout(200)
    pg.locator(".pd-box").focus()
    pg.keyboard.press("Shift+ArrowLeft")
    pg.wait_for_timeout(160)
    check("Shift+← 缩小宽度 1%（100 → 99）", box_state(pg)["w"] == 99, str(box_state(pg)))
    pg.keyboard.press("ArrowRight")
    pg.wait_for_timeout(160)
    moved = box_state(pg)
    check("方向键移动 1%（→ x = 1）", moved["x"] == 1 and moved["w"] == 99, str(moved))
    pg.keyboard.press("ArrowDown")
    pg.wait_for_timeout(160)
    check("方向键移动 y +1（40 → 41）", box_state(pg)["y"] == 41, str(box_state(pg)))
    pg.keyboard.press("Shift+ArrowDown")
    pg.wait_for_timeout(160)
    check("Shift+↓ 增高 1%（20 → 21）", box_state(pg)["h"] == 21, str(box_state(pg)))
    pg.keyboard.press("Home")
    pg.wait_for_timeout(160)
    check("Home 复位到底部 20%（{0,74,100,15}）",
          box_state(pg) == DEFAULT_BOX and box_style_synced(pg), str(box_state(pg)))

    # 生成字幕：默认关 + 提示
    gen_sw = switch_of(pg, "生成字幕")
    check("生成字幕默认关", gen_sw.count() == 1
          and pg.locator(".pd-sec input[aria-label='生成字幕']").is_checked() is False)
    check("首识别耗时提示已移除（v4.68 改 title）",
          "第一次识别较慢" not in sec.inner_text()
          and "第一次识别较慢（首次约 5–10 分钟），之后会用缓存"
          in (sec.locator(".pd-label", has_text="自动生成").first.get_attribute("title") or ""))
    check("生成字幕样式 2×2 四组控件",
          sec.locator(".pd-sub-style .pd-field").count() == 4
          and [x.strip() for x in sec.locator(".pd-sub-style .pd-field .pd-label").all_inner_texts()]
          == ["字号", "位置", "描边", "背景条"])
    gen_grid = pg.evaluate("() => getComputedStyle(document.querySelector('.pd-sub-style')).gridTemplateColumns")
    check("生成样式为 2×2（两列网格）", len(gen_grid.split()) == 2, gen_grid)
    check("字号小/中/大默认中 · 位置底部/中下默认底部 · 背景条无/半透明默认无 · 描边默认开",
          [x.strip() for x in sec.locator(".pd-sub-style .seg").nth(0).locator("button").all_inner_texts()] == ["小", "中", "大"]
          and "中" in sec.locator(".pd-sub-style .seg").nth(0).locator("button.on").inner_text()
          and [x.strip() for x in sec.locator(".pd-sub-style .seg").nth(1).locator("button").all_inner_texts()] == ["底部", "中下"]
          and "底部" in sec.locator(".pd-sub-style .seg").nth(1).locator("button.on").inner_text()
          and [x.strip() for x in sec.locator(".pd-sub-style .seg").nth(2).locator("button").all_inner_texts()] == ["无", "半透明"]
          and "无" in sec.locator(".pd-sub-style .seg").nth(2).locator("button.on").inner_text()
          and switch_of(pg, "字幕描边").count() == 1
          and pg.locator(".pd-sec input[aria-label='字幕描边']").is_checked() is True)

    preview = pg.locator(".pd-sub-preview")
    pb = preview.bounding_box()
    check("生成字幕静态预览 240×427（9:16）",
          abs(pb["width"] - 240) < 1 and abs(pb["height"] / pb["width"] - 16 / 9) < 0.02,
          f"{pb['width']:.1f}×{pb['height']:.1f}")
    cap = pg.locator(".pd-sub-caption")
    check("预览示例文案固定",
          cap.inner_text().strip() == "今天给大家推荐一款特别好用的收纳盒，颜值高、容量大。")
    check("预览默认：13px / 底部 12% / 描边阴影 / 无底条",
          cap.evaluate("el => [getComputedStyle(el).fontSize, getComputedStyle(el).textShadow,"
                       " getComputedStyle(el).backgroundColor]")[0] == "13px"
          and "rgb(16, 16, 20)" in cap.evaluate("el => getComputedStyle(el).textShadow")
          and cap.evaluate("el => getComputedStyle(el).backgroundColor") == "rgba(0, 0, 0, 0)")
    default_bottom = cap.evaluate("el => el.getBoundingClientRect().bottom")

    # 字号 / 位置 / 描边 / 背景条实时反映
    sec.locator(".pd-sub-style .seg").nth(0).get_by_role("button", name="大").click()
    pg.wait_for_timeout(200)
    check("预览字号随「大」→ 16px", cap.evaluate("el => getComputedStyle(el).fontSize") == "16px")
    sec.locator(".pd-sub-style .seg").nth(0).get_by_role("button", name="小").click()
    pg.wait_for_timeout(200)
    check("预览字号随「小」→ 11px", cap.evaluate("el => getComputedStyle(el).fontSize") == "11px")
    sec.locator(".pd-sub-style .seg").nth(0).get_by_role("button", name="中").click()
    pg.wait_for_timeout(160)
    sec.locator(".pd-sub-style .seg").nth(1).get_by_role("button", name="中下").click()
    pg.wait_for_timeout(220)
    check("预览位置随「中下」上移（bottom 12% → 30%）",
          cap.evaluate("el => el.getBoundingClientRect().bottom") < default_bottom - 40,
          f"{default_bottom:.0f} → {cap.evaluate('el => el.getBoundingClientRect().bottom'):.0f}")
    switch_of(pg, "字幕描边").click()
    pg.wait_for_timeout(220)
    check("预览描边随开关关闭（text-shadow → none）",
          cap.evaluate("el => getComputedStyle(el).textShadow") == "none")
    switch_of(pg, "字幕描边").click()
    pg.wait_for_timeout(220)
    check("描边重新开启后阴影回来",
          "rgb(16, 16, 20)" in cap.evaluate("el => getComputedStyle(el).textShadow"))
    sec.locator(".pd-sub-style .seg").nth(2).get_by_role("button", name="半透明").click()
    pg.wait_for_timeout(220)
    check("预览底条随「半透明」出现（--overlay 底 + 内边距）",
          cap.evaluate("el => [getComputedStyle(el).backgroundColor, getComputedStyle(el).padding]")
          == ["rgba(0, 0, 0, 0.3)", "4px 6px"])
    shot(pg, "1366-light-subtitle-gen.png")

    # 生成字幕开关 → 状态词 / 摘要同源
    gen_sw = switch_of(pg, "生成字幕")
    gen_sw.click()
    pg.wait_for_timeout(260)
    check("生成字幕开启 → 分区状态词已设置 + 小节状态已开启",
          vm(pg, "vm.taskSubtitle.gen.en") is True
          and nav.nth(3).locator(".pd-nav-state").inner_text().strip() == "已设置"
          and "已开启" in sec.locator(".pd-sec-state").nth(1).inner_text())
    val, card = summary_value(pg)
    check("摘要卡「字幕」=开（title 细分遮挡/生成）",
          val == "开" and card["v"] == "开" and card["title"] == "遮挡 开 · 生成 开", str(card))
    bar_text, rows = summary_pair(pg)
    check("摘要卡 5 行完整", len(rows) == 5, "/".join(rows))

    # 关掉两个子功能 → 字幕 关
    switch_of(pg, "生成字幕").click()
    pg.wait_for_timeout(200)
    pg.get_by_role("button", name="清除").click()
    pg.wait_for_timeout(240)
    val, card = summary_value(pg)
    check("遮挡 + 生成都关 → 摘要「字幕 关」且 title 双关",
          val == "关" and card["v"] == "关" and card["title"] == "遮挡 关 · 生成 关", str(card))

    # 全部恢复默认：字幕回默认（遮挡开 + 默认框）
    pg.get_by_role("button", name="全部恢复默认").click()
    pg.wait_for_timeout(400)
    check("「全部恢复默认」字幕回默认（遮挡开 / 框回底部 20%）",
          sub_state(pg) == {"block": {"en": True, "style": "blur", "box": dict(DEFAULT_BOX)},
                            "gen": dict(DEFAULT_GEN)}
          and nav.nth(3).locator(".pd-nav-state").inner_text().strip() == "默认",
          str(sub_state(pg)))
    check("恢复默认后摘要「字幕 开」", summary_value(pg)[0] == "开")

    hs = no_hscroll(pg)
    check("1366 浅色字幕分区无横向滚动",
          hs["doc"] <= 0 and hs["body"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))
    ctx.close()


# ────────────────────────────────────────────────────────────
# 2) 无候选空态（不勾选框架）
# ────────────────────────────────────────────────────────────
def run_empty_state(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "empty")
    goto_task(pg)
    open_drawer(pg)
    open_sub(pg)
    sec = pg.locator(".pd-sec[aria-label='字幕']")
    empty = pg.locator(".pd-ref-empty")
    check("无候选：参考帧空态占位（灰块 + 文案）",
          empty.count() == 1 and "本任务还没有候选片段" in empty.inner_text()
          and pg.locator(".pd-ref-img img").count() == 0)
    bg = empty.evaluate("el => getComputedStyle(el).backgroundColor")
    check("无候选：灰块用 --bg-3", bg == "rgb(236, 236, 240)", bg)
    check("无候选：换一个片段看禁用 + 提示",
          pg.get_by_role("button", name="换一个片段看").is_disabled()
          and "还没有候选片段" in sec.inner_text())
    shot(pg, "1366-light-subtitle-empty.png")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 2b) 「清空」= taskReset：字幕回默认 + 参考帧索引复位
# ────────────────────────────────────────────────────────────
def run_reset(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "reset")
    goto_task(pg)
    select_seed_fw(pg, 1)
    open_drawer(pg)
    open_sub(pg)
    pg.get_by_role("button", name="顶部 20%").click()
    pg.get_by_role("button", name="换一个片段看").click()
    switch_of(pg, "生成字幕").click()
    pg.wait_for_timeout(320)
    changed = sub_state(pg)
    check("重置前：字幕已改（顶部预设 + 第 2 个参考片段 + 生成开）",
          changed["block"]["box"] == {"x": 0, "y": 2, "w": 100, "h": 20}
          and changed["gen"]["en"] is True and vm(pg, "vm.subRefIdx") == 1, str(changed))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(420)
    pg.get_by_role("button", name="清空").click()
    pg.wait_for_timeout(420)
    check("「清空」重置 taskSubtitle 默认值 + 参考帧索引 0",
          sub_state(pg) == {"block": {"en": True, "style": "blur", "box": dict(DEFAULT_BOX)},
                            "gen": dict(DEFAULT_GEN)}
          and vm(pg, "vm.subRefIdx") == 0, str(sub_state(pg)))
    open_drawer(pg)
    open_sub(pg)
    check("清空后重开：字幕分区状态词默认 + 摘要字幕开 + 空态（框架已取消勾选）",
          pg.locator(".pd-nav-item[data-sec='subtitle'] .pd-nav-state").inner_text().strip() == "默认"
          and summary_value(pg)[0] == "开"
          and "本任务还没有候选片段" in pg.locator(".pd-sec[aria-label='字幕']").inner_text())
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 3) payload：POST /api/tasks 的 subtitle 与契约逐字段比对 + 真实建任务
# ────────────────────────────────────────────────────────────
def run_payload(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    posted = {"bodies": [], "mode": "fake"}

    def on_tasks(route):
        req = route.request
        if req.method == "POST":
            posted["bodies"].append(req.post_data_json)
            if posted["mode"] == "real":
                route.continue_()
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "data": {"id": 88888}}))
        else:
            route.continue_()

    ctx.route("**/api/tasks", on_tasks)
    pg = ctx.new_page()
    watch(pg, "payload")
    goto_task(pg)
    select_seed_fw(pg, 1)

    # 默认 payload：遮挡开 + 默认框 / 生成关 + 默认样式（显式提交，不依赖后端默认）
    open_drawer(pg)
    open_sub(pg)
    pg.locator(".pd-nav-item[data-sec='subtitle']").focus()
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(1200)
    body = posted["bodies"][-1] if posted["bodies"] else {}
    sub = body.get("subtitle") or {}
    check("payload：顶层 subtitle 默认 = block{en:true,blur,{0,74,100,15}} + gen 默认",
          sub == {"block": {"en": True, "style": "blur", "box": dict(DEFAULT_BOX)},
                  "gen": dict(DEFAULT_GEN)}, json.dumps(sub, ensure_ascii=False))
    check("payload：subtitle 只在顶层 / items 内不塞字幕",
          len(body.get("items") or []) == 1
          and all("subtitle" not in it for it in (body.get("items") or [])))
    check("payload：字段集合严格（block en/style/box · gen en/size/pos/stroke/bg）",
          set(sub.get("block") or {}) == {"en", "style", "box"}
          and set(sub.get("box") or (sub.get("block") or {}).get("box") or {}) == {"x", "y", "w", "h"}
          and set(sub.get("gen") or {}) == {"en", "size", "pos", "stroke", "bg"})
    _t = (pg.locator(".bc-notice").inner_text() if pg.locator(".bc-notice").count()
          else (pg.locator(".kreceipt").inner_text() if pg.locator(".kreceipt").count() else ""))
    check("假响应后前端走成功提示并关抽屉", "88888" in _t and pg.locator(".pack-drawer").count() == 0, _t)

    # 自定义 payload：顶部预设 + 裁切 + 生成全开（大 / 中下 / 无描边 / 半透明）
    select_seed_fw(pg, 1)
    open_drawer(pg)
    open_sub(pg)
    sec = pg.locator(".pd-sec[aria-label='字幕']")
    pg.get_by_role("button", name="顶部 20%").click()
    sec.locator(".seg").first.get_by_role("button", name="裁切").click()
    switch_of(pg, "生成字幕").click()
    pg.wait_for_timeout(200)
    sec.locator(".pd-sub-style .seg").nth(0).get_by_role("button", name="大").click()
    sec.locator(".pd-sub-style .seg").nth(1).get_by_role("button", name="中下").click()
    switch_of(pg, "字幕描边").click()
    sec.locator(".pd-sub-style .seg").nth(2).get_by_role("button", name="半透明").click()
    pg.wait_for_timeout(260)
    shot(pg, "1366-light-subtitle-custom.png")
    pg.locator(".pd-nav-item[data-sec='subtitle']").focus()
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(1200)
    sub = (posted["bodies"][-1] if posted["bodies"] else {}).get("subtitle") or {}
    expect = {"block": {"en": True, "style": "crop", "box": {"x": 0, "y": 2, "w": 100, "h": 20}},
              "gen": {"en": True, "size": "l", "pos": "mid", "stroke": False, "bg": "semi"}}
    check("payload：自定义设置逐字段符合契约（block 顶部/裁切 + gen 大/中下/无描边/半透明）",
          sub == expect, json.dumps(sub, ensure_ascii=False))

    # 清除（关闭遮挡）payload
    select_seed_fw(pg, 1)
    open_drawer(pg)
    open_sub(pg)
    pg.get_by_role("button", name="清除").click()
    pg.wait_for_timeout(240)
    pg.locator(".pd-nav-item[data-sec='subtitle']").focus()
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(1200)
    sub = (posted["bodies"][-1] if posted["bodies"] else {}).get("subtitle") or {}
    check("payload：清除遮挡 = block.en false（样式/选区仍显式带全量字段）",
          sub.get("block", {}).get("en") is False
          and set(sub.get("block") or {}) == {"en", "style", "box"}
          and sub.get("gen") == dict(DEFAULT_GEN), json.dumps(sub, ensure_ascii=False))
    ctx.close()

    # 真实创建 1 条任务并核对落库 subtitle（临时实例；生成字幕关，避免真实 ASR）
    ctx2 = new_ctx(browser, 1366, "light")
    pg2 = ctx2.new_page()
    watch(pg2, "payload-real")
    goto_task(pg2)
    select_seed_fw(pg2, 1)
    open_drawer(pg2)
    open_sub(pg2)
    pg2.get_by_role("button", name="中部 20%").click()
    pg2.locator(".pd-sec .seg").first.get_by_role("button", name="纯色条").click()
    pg2.wait_for_timeout(240)
    pg2.locator(".pd-start").click()
    pg2.wait_for_timeout(3000)
    _t2 = (pg2.locator(".bc-notice").inner_text() if pg2.locator(".bc-notice").count()
           else (pg2.locator(".kreceipt").inner_text() if pg2.locator(".kreceipt").count() else ""))
    # 任务可能很快出完：回执可能先后是「任务 X 已提交」或「出片完成」，两者都算成功
    check("真实创建任务成功（回执 任务已提交 / 出片完成）",
          ("已提交" in _t2) or ("出片完成" in _t2), _t2)
    pg2.wait_for_timeout(300)
    # 回执可能已被「出片完成」覆盖，不依赖文案解析 id，直接取最新任务
    tasks = api(BASE, "/api/tasks?limit=1")
    tid = tasks[0]["id"] if tasks else None
    detail = api(BASE, f"/api/tasks/{tid}")
    stored = json.loads(detail.get("subtitle") or "{}")
    check("真实任务落库 subtitle = block{en:true,bar,{0,40,100,20}} + gen 默认",
          stored == {"block": {"en": True, "style": "bar", "box": {"x": 0, "y": 40, "w": 100, "h": 20}},
                     "gen": dict(DEFAULT_GEN)}, json.dumps(stored, ensure_ascii=False))
    check("真实任务 detail 含 subtitle 字段（后端 S6 已接入）", "subtitle" in detail)
    ctx2.close()


# ────────────────────────────────────────────────────────────
# 4) 1366 深色 + 1024 浅/深：截图 / 折叠（参考帧 180 / 单列）/ 无横向滚动
# ────────────────────────────────────────────────────────────
def run_themes_and_1024(browser) -> None:
    # 1366 深色
    ctx = new_ctx(browser, 1366, "dark")
    pg = ctx.new_page()
    watch(pg, "dark-1366")
    goto_task(pg)
    select_seed_fw(pg, 2)
    open_drawer(pg)
    open_sub(pg)
    sec = pg.locator(".pd-sec[aria-label='字幕']")
    check("深色字幕分区渲染 + 参考帧 240",
          sec.count() == 1 and abs(pg.locator(".pd-ref").bounding_box()["width"] - 240) < 1)
    bc = pg.locator(".pd-box").evaluate("el => getComputedStyle(el).borderTopColor")
    check("深色下遮挡框描边仍为 --media-mark 白（主题无关）", bc == "rgb(255, 255, 255)", bc)
    tag_bg = pg.locator(".pd-box-tag").evaluate("el => getComputedStyle(el).backgroundColor")
    check("深色下墨底标签仍为白底墨字", tag_bg == "rgb(255, 255, 255)", tag_bg)
    pg.locator(".pd-form").evaluate("el => el.scrollTop = el.scrollHeight")
    pg.wait_for_timeout(300)
    shot(pg, "1366-dark-subtitle-gen.png")
    pg.locator(".pd-form").evaluate("el => el.scrollTop = 0")
    pg.wait_for_timeout(200)
    shot(pg, "1366-dark-subtitle.png")
    hs = no_hscroll(pg)
    check("1366 深色字幕分区无横向滚动",
          hs["doc"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(350)
    ctx.close()

    # 1024 浅 / 深
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1024, theme)
        pg = ctx.new_page()
        watch(pg, f"1024-{theme}")
        goto_task(pg)
        select_seed_fw(pg, 2)
        open_drawer(pg)
        nav = pg.locator(".pd-nav")
        check(f"1024{'深' if theme == 'dark' else '浅'} 分区导航折顶部胶囊（5 项）",
              nav.evaluate("el => getComputedStyle(el).display") == "flex"
              and nav.evaluate("el => getComputedStyle(el).overflowX") == "auto"
              and nav.locator(".pd-nav-item").count() == 5)
        open_sub(pg)
        rb = pg.locator(".pd-ref").bounding_box()
        pb = pg.locator(".pd-sub-preview").bounding_box()
        check(f"1024{'深' if theme == 'dark' else '浅'} 参考帧 / 预览 240 → 180",
              abs(rb["width"] - 180) < 1 and abs(pb["width"] - 180) < 1,
              f"ref={rb['width']:.1f} preview={pb['width']:.1f}")
        split_dir = pg.locator(".pd-split").first.evaluate("el => getComputedStyle(el).flexDirection")
        check(f"1024{'深' if theme == 'dark' else '浅'} 字幕分栏改纵向单列", split_dir == "column", split_dir)
        hs = no_hscroll(pg)
        check(f"1024{'深' if theme == 'dark' else '浅'} 字幕分区无横向滚动",
              hs["doc"] <= 0 and hs["body"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))
        shot(pg, f"1024-{theme}-subtitle.png")
        pg.locator(".pd-form").evaluate("el => el.scrollTop = el.scrollHeight")
        pg.wait_for_timeout(300)
        shot(pg, f"1024-{theme}-subtitle-gen.png")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(320)
        ctx.close()


# ────────────────────────────────────────────────────────────
# 主流程
# ────────────────────────────────────────────────────────────
def main() -> int:
    proc = None
    try:
        print("v4.63 S8 字幕 UI 验收", flush=True)
        prepare_library()
        proc, base = start_server()
        seed()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            run_1366_light(browser)
            run_empty_state(browser)
            run_reset(browser)
            run_payload(browser)
            run_themes_and_1024(browser)
            browser.close()
    except Exception as e:  # noqa: BLE001
        check("验收脚本未异常中断", False, f"{type(e).__name__}: {e}")
        import traceback  # noqa: PLC0415
        traceback.print_exc()
    finally:
        stop_server(proc)

    check("console 0 error / 0 pageerror", len(ERRORS) == 0, f"errors={len(ERRORS)}")
    for e in ERRORS[:10]:
        print("  ERR", e)
    total = len(CHECKS)
    ok = sum(1 for _, good, _ in CHECKS if good)
    print(flush=True)
    if ok != total:
        print("FAILED:")
        for name, good, detail in CHECKS:
            if not good:
                print("  -", name, ("[" + detail + "]") if detail else "")
    print(f"S8 字幕 UI 验收: {ok}/{total} 通过（实例 {BASE}，截图 {SHOTS.relative_to(ROOT)}）")
    return 0 if ok == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
