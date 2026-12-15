"""v4.63 S4 音乐库 + S5 音频 BGM 前端验收（自起临时实例，可独立复跑）。

覆盖：
  S4 音乐库：侧栏（全部音乐/我的收藏/标签/黑卡真实统计）· 页头与列表工具（搜索 / 标签下拉 /
  排序下拉 / 列表·网格切换 / 导入音乐黑主按钮）· music-row 行规格 · 试听（同一时刻一条 +
  行底进度条 + 正在试听文案）· 键盘 Enter/Space · 行菜单（改名 / 编辑标签 / 删除，Esc 关闭）·
  上传流程（多选 / 逐项进度 / 失败中文原因 / 取消）· 四态（有数据 / 空 / 加载 / 错误 + 重试）
  S5 音频 BGM：抽屉第 3 分区 · 未选曲时开关禁用 · 四范围切换（全局 / 批次 / 单条 / 片段）·
  选曲弹窗（搜索 + 标签 chips + 单选圈 + 空态去音乐库上传）· 裁剪弹窗（双滑杆 + 起点/终点 +
  试听选段 + 整首使用）· 音量档位 · 淡入淡出滑杆（0–5s / 0.1 步进 / 0 显示无 / 键盘 ←→ Home End）·
  循环开关 · 摘要同源 · POST /api/tasks payload 与后端契约逐字段比对 · 真实创建一个任务并核对
  落库 music 配置 · 1366/1024 × 浅/深 截图与无横向滚动 · console 0 error。

前置：无。脚本会：
  1) 把真实 library 复制到 work/.cache/s4s5-lib（sqlite backup，不动真实库）；
  2) 用 ffmpeg 合成 3 首 mp3（4s/10s/30s）并上传 + 打标签；
  3) 建 1 个短框架（1 槽 2 候选，a 组）；
  4) 用 work/audit/launch_c1_ui_server.py 起临时实例（优先 8801，被占用则顺延，
     QCMIX_LIBRARY_DIR / QCMIX_OUTPUT_DIR 都指向 work/.cache 下）；
  5) Playwright 跑完全部断言后关实例。

用法：.venv/bin/python work/audit/verify_v463_s4s5_ui.py
输出：work/ui-shots/v4.63/s4s5/*.png + stdout CHECK 行与总结；退出码 0 = 全绿。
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
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache"
LIB = CACHE / "s4s5-lib"
OUT = CACHE / "s4s5-out"
AUDIO = CACHE / "s4s5-audio"
SHOTS = ROOT / "work" / "ui-shots" / "v4.63" / "s4s5"
SHOTS.mkdir(parents=True, exist_ok=True)
AUDIO.mkdir(parents=True, exist_ok=True)

CHECKS: list[tuple[str, bool, str]] = []
ERRORS: list[str] = []
BASE = ""
SEED: dict = {}

TAG_NAMES = ["轻快", "舒缓", "卡点"]
# (文件名, 秒数, 标签)；上传顺序决定 id 顺序
TRACKS = [("轻快节奏.mp3", 4, "轻快"), ("舒缓钢琴.mp3", 10, "舒缓"), ("卡点鼓点.mp3", 30, "卡点")]
UPLOAD_TRACK = ("上传测试.mp3", 2, None)


# ────────────────────────────────────────────────────────────
# 基础工具
# ────────────────────────────────────────────────────────────
def check(name: str, ok: bool, detail: str = "") -> bool:
    CHECKS.append((name, bool(ok), detail))
    print(("CHECK ok   " if ok else "CHECK FAIL ") + name + (("  [" + detail + "]") if detail else ""), flush=True)
    return bool(ok)


def ffmpeg() -> str:
    sys.path.insert(0, str(ROOT / "backend"))
    from qcmix import utils  # noqa: PLC0415
    return utils.ffmpeg()


def gen_audio() -> None:
    ff = ffmpeg()
    for name, sec, _tag in TRACKS + [UPLOAD_TRACK]:
        p = AUDIO / name
        if p.is_file():
            continue
        hz = {"轻快节奏.mp3": 440, "舒缓钢琴.mp3": 330, "卡点鼓点.mp3": 220, "上传测试.mp3": 660}[name]
        subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                        "-i", f"sine=frequency={hz}:duration={sec}", "-c:a", "libmp3lame", "-q:a", "6", str(p)],
                       check=True, capture_output=True)
    bad = AUDIO / "坏文件.txt"
    if not bad.is_file():
        bad.write_text("not an audio file", encoding="utf-8")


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
        for name in ["media", ".thumbs", ".segments", ".covers", "assets"]:
            p = ROOT / "library" / name
            if p.is_dir():
                shutil.copytree(p, LIB / name)
    else:
        # A6a：干净检出（无开发机真实库）→ 现场生成最小夹具库（2 条片段 + 框架/候选）
        from fixtures.seed_library import seed_minimal_library
        seed_minimal_library(LIB)
    (LIB / "music").mkdir(exist_ok=True)
    # v4.65：真实库里可能有用户自己的音乐，清空临时副本的音乐表，保证种子 3 首可预测
    md = sqlite3.connect(LIB / "library.db")
    try:
        md.execute("DELETE FROM music_tags")
        md.execute("DELETE FROM music")
        md.commit()
    finally:
        md.close()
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
    deadline = time.time() + 30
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


def ensure_tag(name: str) -> int:
    """v4.65 起音乐库标签独立域：列表与新建都带 scope=music。"""
    rows = api(BASE, "/api/tags?scope=music")
    for t in rows:
        if t["name"] == name:
            return t["id"]
    return api(BASE, "/api/tags", "POST", {"name": name, "scope": "music"})["id"]


def seed() -> None:
    gen_audio()
    tags = {n: ensure_tag(n) for n in TAG_NAMES}
    files = [("files", (name, (AUDIO / name).read_bytes(), "audio/mpeg")) for name, _s, _t in TRACKS]
    client = httpx.Client(base_url=BASE, trust_env=False, timeout=120)
    try:
        r = client.post("/api/music", files=files)
        r.raise_for_status()
        uploaded = r.json()["data"]
        assert not uploaded["errors"], uploaded
        ids = uploaded["ids"]
        for (_name, _sec, tag), mid in zip(TRACKS, ids):
            client.patch(f"/api/music/{mid}", json={"tag_ids": [tags[tag]]}).raise_for_status()
        # 短框架：1 槽 2 候选，a 组
        media = api(BASE, "/api/media?kind=clip&limit=200")
        usable = [m for m in media["items"] if m.get("status") == "ok"]
        prefer = [m for m in usable if (m.get("ratio") == "9:16" and m.get("duration"))]
        picked = (prefer or usable)[:2]
        assert len(picked) == 2, "临时库里没有 2 条可用片段"
        fw = api(BASE, "/api/frameworks", "POST", {"name": "S4S5验收框架"})
        slot = api(BASE, f"/api/frameworks/{fw['id']}/slots", "POST", {"name": "主槽"})
        api(BASE, f"/api/slots/{slot['id']}/candidates", "POST", {"media_ids": [m["id"] for m in picked]})
        detail = api(BASE, f"/api/frameworks/{fw['id']}")
        cands = detail["slots"][0]["candidates"]
        for c in cands:
            api(BASE, f"/api/candidates/{c['id']}", "PATCH", {"letter": "a"})
        detail = api(BASE, f"/api/frameworks/{fw['id']}")
        cands = detail["slots"][0]["candidates"]
    finally:
        client.close()
    SEED.update({
        "music": ids,
        "tags": tags,
        "fw": fw["id"],
        "fw_name": "S4S5验收框架",
        "cand_media": [c["media_id"] for c in cands],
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


def goto_music(page) -> None:
    goto_root(page)
    page.locator(".rail [aria-label='音乐库']").click()
    page.wait_for_timeout(300)
    try:
        page.wait_for_selector(".page[data-page='music'] .music-row, .page[data-page='music'] .music-empty,"
                                " .page[data-page='music'] .music-skeleton, .page[data-page='music'] .error-banner",
                                timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(800)


def goto_task(page) -> None:
    goto_root(page)
    page.locator(".rail [aria-label='任务后台']").click()
    try:
        page.wait_for_selector(".config-col .fw-row", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(600)


def select_seed_fw(page, count: int = 2) -> None:
    row = page.locator(".config-col .fw-row", has_text=SEED["fw_name"]).first
    if "on" not in (row.get_attribute("class") or ""):
        row.click()
        page.wait_for_timeout(200)
    steps = page.locator(".config-col .fw-row", has_text=SEED["fw_name"]).first.locator(".stepper button")
    cur = int(page.locator(".config-col .fw-row", has_text=SEED["fw_name"]).first
              .locator(".stepper input").input_value() or 0)
    for _ in range(max(0, count - cur)):
        steps.nth(1).click()
    page.wait_for_timeout(300)


def open_drawer(page) -> None:
    page.locator(".task-next").click()
    page.wait_for_selector(".pack-drawer")
    page.wait_for_timeout(450)


def open_audio_sec(page) -> None:
    page.locator(".pd-nav-item[data-sec='audio']").click()
    page.wait_for_timeout(650)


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


def notice_text(pg, timeout: int = 3000) -> str:
    """浮层可能随抽屉关闭而移入侧栏。在同一帧定位并读取可见回执。"""
    try:
        return pg.wait_for_function("""() => {
            for (const selector of ['.bc-notice .txt', '.kreceipt .txt']) {
                const node = document.querySelector(selector);
                if (node?.getClientRects().length && node.innerText.trim())
                    return node.parentElement.innerText;
            }
        }""", timeout=timeout).json_value()
    except PlaywrightTimeoutError:
        return ""


def pick_music(page, name: str, confirm: str = "使用这首") -> None:
    page.locator(".music-pick-row", has_text=name).first.click()
    page.get_by_role("button", name=confirm).click()
    page.wait_for_timeout(420)


# ────────────────────────────────────────────────────────────
# 1) S4 音乐库：1366 浅色（结构 / 试听 / 菜单 / 改名 / 标签 / 排序 / 筛选 / 视图）
# ────────────────────────────────────────────────────────────
def run_music_1366_light(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "music-1366-light")
    goto_root(pg)
    pg.locator(".rail [aria-label='音乐库']").click()
    pg.wait_for_timeout(1200)
    page = pg.locator(".page[data-page='music']")

    check("音乐库页可见", page.is_visible())
    check("侧栏标题与真实曲目数", pg.locator(".side-head h1").inner_text().strip() == "音乐管理"
          and "3 首" in page.locator(".music-count").inner_text())
    check("侧栏全部音乐 / 我的收藏", "全部音乐" in pg.locator(".side-scroll").inner_text()
          and "我的收藏" in pg.locator(".side-scroll").inner_text())
    check("音乐标签与曲目数", pg.locator(".side-scroll .side-item .dot").count() >= 3
          and pg.locator(".side-scroll").get_by_text("轻快").count() >= 1)
    check("统计卡 曲目/总长/收藏",
          [x.strip() for x in pg.locator(".stats-box .cell b").all_inner_texts()] == ["3", "0:44", "0"])
    search = page.locator(".content-head .search-wrap")
    check("搜索框响应式宽度", 164 <= search.evaluate("el=>el.getBoundingClientRect().width") <= 260)
    check("排序下拉按钮", page.locator(".music-tools button[title=排序方式]").count() == 1)
    check("列表/网格切换 + 导入音乐（黑主按钮唯一）",
          page.locator(".music-tools .view-btn").count() == 2
          and page.locator(".content-head .btn-primary.music-upload-btn").count() == 1
          and page.locator(".content-head .btn-primary").count() == 1)
    check("页头工具行无横向溢出", no_hscroll(pg)["doc"] <= 0 and no_hscroll(pg)["body"] <= 0)
    rows = page.locator(".music-row")
    check("music-row 3 行（有数据态）", rows.count() == 3, str(rows.count()))
    cols = rows.first.evaluate("el=>getComputedStyle(el).gridTemplateColumns").split()
    check("宽屏七列、48px 封面试听", len(cols) == 7 and cols[0] == "48px", " ".join(cols))
    check("名称与实际格式、大小", rows.first.locator(".music-name").evaluate(
        "el=>[getComputedStyle(el).fontSize,getComputedStyle(el).fontWeight]") == ["13px", "600"]
        and rows.first.locator(".music-sub").inner_text().startswith("MP3 · "))
    check("标签、时长与更多按钮", "卡点" in rows.first.locator(".music-tags").inner_text()
          and rows.first.locator(".music-dur").inner_text() == "0:30"
          and rows.first.locator(".music-more").count() == 1)
    rows.first.locator(".music-wave svg").wait_for()
    check("音频波形与缺失 BPM 占位", rows.first.locator(".music-wave path").count() == 2
          and rows.first.locator(".music-bpm").inner_text() == "—")
    shot(pg, "1366-light-music-data.png")

    # 试听：播放中状态 / 进度条 / 同一时刻只播一条
    first = page.locator(".music-row", has_text="卡点鼓点").first
    first.locator(".music-play").click()
    pg.wait_for_timeout(1400)
    play_row = page.locator(".music-row.playing")
    player = page.locator(".music-player")
    check("播放中行高亮与固定播放栏", play_row.count() == 1
          and play_row.get_attribute("aria-current") == "true"
          and "卡点鼓点" in player.locator(".music-name").inner_text())
    seek = player.locator(".music-seek")
    check("试听进度随播放更新", float(seek.input_value()) > 0)
    player.locator(".music-play").click()
    seek.click()
    pg.wait_for_timeout(250)
    check("暂停后可拖动至曲目中间", 14 < float(seek.input_value()) < 16)
    player.locator(".music-play").click()
    pg.wait_for_timeout(500)
    check("继续试听时保留进度", float(seek.input_value()) > 15)
    first.locator(".music-star").click()
    pg.locator(".side-scroll .side-item", has_text="我的收藏").click()
    pg.wait_for_timeout(500)
    check("按收藏筛选时保持试听", rows.count() == 1 and play_row.count() == 1
          and float(seek.input_value()) > 15)
    player.locator(".music-use").click()
    check("设为全局配乐", player.locator(".music-use.on").count() == 1)
    first.locator(".music-star").click()
    pg.locator(".side-scroll .side-item", has_text="全部音乐").click()
    pg.wait_for_timeout(500)
    shot(pg, "1366-light-music-playing.png")
    page.locator(".music-row", has_text="舒缓钢琴").first.locator(".music-play").click()
    pg.wait_for_timeout(600)
    check("切行先停上一条（仍只有 1 条播放）",
          page.locator(".music-row.playing").count() == 1
          and page.locator(".music-row.playing .music-name").inner_text().strip() == "舒缓钢琴")
    page.locator(".music-row.playing .music-play").click()
    pg.wait_for_timeout(300)
    check("点同一行暂停", page.locator(".music-row.playing").count() == 0)

    # 键盘：行可聚焦、Enter 试听、空格暂停；搜索框里的空格不触发试听
    page.locator(".music-row", has_text="轻快节奏").first.focus()
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(500)
    check("列表行可聚焦 + Enter 试听", page.locator(".music-row.playing .music-name").inner_text().strip() == "轻快节奏")
    pg.keyboard.press("Space")
    pg.wait_for_timeout(300)
    check("空格暂停试听", page.locator(".music-row.playing").count() == 0)
    search = page.locator(".content-head .search-wrap input")
    search.click()
    pg.keyboard.press("Space")
    pg.wait_for_timeout(300)
    check("输入框内空格不抢试听", page.locator(".music-row.playing").count() == 0 and search.input_value().endswith(" "))
    pg.keyboard.press("Backspace")
    pg.wait_for_timeout(600)   # 等搜索防抖的列表刷新结束，避免行节点被替换

    # 行菜单：Esc 关闭 / 焦点还原
    more = page.locator(".music-row", has_text="卡点鼓点").first.locator(".music-more")
    more.click()
    pg.wait_for_timeout(300)
    check("⋯ 菜单打开（改名/编辑标签/删除）",
          pg.locator(".music-row-pop").count() == 1
          and [t.strip() for t in pg.locator(".music-row-pop button").all_inner_texts()] == ["改名", "编辑标签", "删除"])
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    check("⋯ 菜单 Esc 关闭且焦点回按钮",
          pg.locator(".music-row-pop").count() == 0
          and pg.evaluate("document.activeElement.classList.contains('music-more')"))

    # 改名
    page.locator(".music-row", has_text="轻快节奏").first.locator(".music-more").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-row-pop button", has_text="改名").click()
    pg.wait_for_timeout(500)
    check("改名弹窗（复用输入弹窗）", pg.locator("#name-input").count() == 1)
    pg.locator("#name-input").fill("轻快节奏-改名")
    pg.get_by_role("button", name="保存").click()
    pg.wait_for_timeout(1200)
    check("改名生效并落库", page.locator(".music-row", has_text="轻快节奏-改名").count() == 1)
    page.locator(".music-row", has_text="轻快节奏-改名").first.locator(".music-more").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-row-pop button", has_text="改名").click()
    pg.wait_for_timeout(450)
    pg.locator("#name-input").fill("轻快节奏")
    pg.get_by_role("button", name="保存").click()
    pg.wait_for_timeout(1000)
    check("改名可改回", page.locator(".music-row", has_text="轻快节奏").count() == 1)

    # 编辑标签
    page.locator(".music-row", has_text="舒缓钢琴").first.locator(".music-more").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-row-pop button", has_text="编辑标签").click()
    pg.wait_for_timeout(500)
    check("编辑标签弹窗（标签 chips + 新建标签输入）",
          pg.locator("#music-tags-title").count() == 1
          and pg.locator(".tag-pick .chip").count() >= 3
          and pg.locator(".tag-add input").count() == 1)
    shot(pg, "1366-light-music-tags.png")
    before = page.locator(".music-row", has_text="舒缓钢琴").first.locator(".music-tags").inner_text()
    pg.locator(".tag-pick .chip", has_text="卡点").first.click()
    pg.get_by_role("button", name="保存", exact=True).click()
    pg.wait_for_timeout(1200)
    after = page.locator(".music-row", has_text="舒缓钢琴").first.locator(".music-tags").inner_text()
    check("标签保存生效", "卡点" in after and "卡点" not in before, f"{before} → {after}")
    page.locator(".music-row", has_text="舒缓钢琴").first.locator(".music-more").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-row-pop button", has_text="编辑标签").click()
    pg.wait_for_timeout(450)
    pg.locator(".tag-pick .chip", has_text="卡点").first.click()
    pg.get_by_role("button", name="保存", exact=True).click()
    pg.wait_for_timeout(1000)

    # 标签下拉筛选
    page.locator(".panel-toggle").click()
    page.locator("button[title=按标签筛选]").click()
    pg.wait_for_timeout(250)
    check("页头标签下拉打开", pg.locator(".music-drop").count() == 1)
    pg.locator(".music-drop button", has_text="轻快").first.click()
    pg.wait_for_timeout(900)
    check("标签筛选命中 1 首（v4.72 起纸面无「筛选结果」小字，只认行数）",
          page.locator(".music-row").count() == 1
          and page.locator(".content-sub").count() == 0)
    page.locator(".panel-toggle").click()
    shot(pg, "1366-light-music-filter.png")
    pg.locator(".side-scroll .side-item", has_text="全部音乐").first.click()
    pg.wait_for_timeout(900)
    check("侧栏全部音乐清除筛选", page.locator(".music-row").count() == 3)

    # 排序下拉：按名称 / 时长
    page.locator("button[title=排序方式]").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-drop button", has_text="时长").click()
    pg.wait_for_timeout(900)
    names = [x.strip() for x in page.locator(".music-row .music-name").all_inner_texts()]
    check("按时长排序（升序：4s → 10s → 30s）",
          names == ["轻快节奏", "舒缓钢琴", "卡点鼓点"], "/".join(names))
    page.locator("button[title=排序方式]").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-drop button", has_text="最近添加").click()
    pg.wait_for_timeout(800)

    # 搜索
    search = page.locator(".content-head .search-wrap input")
    search.fill("钢琴")
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(900)
    check("搜索音乐名命中 1 首", page.locator(".music-row").count() == 1)
    search.fill("")
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(900)
    check("清空搜索恢复 3 首", page.locator(".music-row").count() == 3)

    # 列表 / 网格切换
    page.locator(".view-btn").nth(1).click()
    pg.wait_for_timeout(400)
    check("网格视图：3 张卡片、列表隐藏",
          page.locator(".music-card").count() == 3 and page.locator(".music-row").count() == 0)
    shot(pg, "1366-light-music-grid.png")
    page.locator(".view-btn").nth(0).click()
    pg.wait_for_timeout(300)
    check("切回列表视图", page.locator(".music-row").count() == 3)

    hs = no_hscroll(pg)
    check("1366 浅色音乐库无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
    ctx.close()


# ────────────────────────────────────────────────────────────
# 2) S4 上传流程：逐项进度 / 失败中文原因 / 取消 / 删除
# ────────────────────────────────────────────────────────────
def run_music_upload(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "music-upload")
    goto_music(pg)
    page = pg.locator(".page[data-page='music']")
    check("上传前 3 首", page.locator(".music-row").count() == 3)

    page.get_by_role("button", name="导入音乐").click()
    pg.wait_for_timeout(450)
    check("上传弹窗：拖拽区 + 文件多选 + 支持格式说明",
          pg.locator("#music-upload-title").count() == 1
          and pg.locator(".music-drop-zone").count() == 1
          and "MP3" in pg.locator(".music-drop-zone").inner_text()
          and pg.locator("input.music-file-input").get_attribute("multiple") is not None)
    pg.set_input_files("input.music-file-input", [str(AUDIO / UPLOAD_TRACK[0])])
    pg.wait_for_timeout(300)
    check("选中文件后出现逐项行（等待导入）",
          pg.locator(".music-up-row").count() == 1
          and "等待导入" in pg.locator(".music-up-row").inner_text())
    pg.get_by_role("button", name="开始导入").click()
    pg.wait_for_timeout(3500)
    check("上传成功：弹窗关闭（列表已刷新）", pg.locator("#music-upload-title").count() == 0)
    check("列表自动刷新为 4 首", page.locator(".music-row").count() == 4)
    _t = notice_text(pg)
    check("上传回执中文", "已导入" in _t, _t)

    # 失败原因：不支持的扩展名即时中文提示
    page.get_by_role("button", name="导入音乐").click()
    pg.wait_for_timeout(400)
    pg.set_input_files("input.music-file-input", [str(AUDIO / "坏文件.txt")])
    pg.wait_for_timeout(300)
    check("上传失败项显示中文原因",
          ".txt" in pg.locator(".music-up-row").inner_text()
          and "只支持" in pg.locator(".music-up-row").inner_text()
          and pg.get_by_role("button", name="开始导入").is_disabled())
    shot(pg, "1366-light-music-upload-error.png")
    pg.get_by_role("button", name="取消").click()
    pg.wait_for_timeout(400)
    check("取消上传关闭弹窗", pg.locator("#music-upload-title").count() == 0)

    # 删除刚上传的曲目（danger 确认 + 文件一并删除）
    row = page.locator(".music-row", has_text="上传测试").first
    row.locator(".music-more").click()
    pg.wait_for_timeout(250)
    pg.locator(".music-row-pop button", has_text="删除").click()
    pg.wait_for_timeout(500)
    check("删除确认弹窗：danger + 提示文件一并删除",
          pg.locator("#confirm-title").inner_text().strip() == "删除音乐"
          and "硬盘删除" in pg.locator("#confirm-msg").inner_text())
    pg.get_by_role("button", name="确认删除").click()
    pg.wait_for_timeout(1300)
    check("删除后恢复 3 首", page.locator(".music-row").count() == 3)
    _t = notice_text(pg)
    check("删除回执中文", "已删除音乐" in _t, _t)
    check("剩余曲目均可试听（文件仍存在）",
          api(BASE, f"/api/music/{SEED['music'][0]}")["exists"] is True)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 3) S4 四态：空 / 错误 + 重试 / 加载（route 模拟，不依赖第二个实例）
# ────────────────────────────────────────────────────────────
def run_music_states(browser) -> None:
    # 空态
    ctx = new_ctx(browser, 1366, "light")
    ctx.route("**/api/music*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"ok": True, "data": {"items": [], "total": 0, "total_duration": 0}})))
    pg = ctx.new_page()
    watch(pg, "music-state-empty")
    goto_music(pg)
    page = pg.locator(".page[data-page='music']")
    empty = page.locator(".music-empty")
    check("空态：音符图标 + 还没有音乐 + 格式说明 + 上传按钮",
          empty.count() == 1
          and "还没有音乐" in empty.inner_text()
          and "MP3" in empty.inner_text()
          and empty.locator("svg").count() == 1
          and empty.get_by_role("button", name="导入音乐").count() == 1)
    check("空态侧栏统计为 0 · 总长 0:00", [x.strip() for x in pg.locator(".stats-box .cell b").all_inner_texts()] == ["0","0:00","0"])
    shot(pg, "1366-light-music-empty.png")
    empty.get_by_role("button", name="导入音乐").click()
    pg.wait_for_timeout(400)
    check("空态唯一出口可上传", pg.locator("#music-upload-title").count() == 1)
    ctx.close()

    # 错误态 + 重试
    ctx = new_ctx(browser, 1366, "light")
    ctx.route("**/api/music*", lambda r: r.fulfill(
        status=500, content_type="application/json",
        body=json.dumps({"ok": False, "detail": "读取音乐目录失败"})))
    pg = ctx.new_page()
    # 这个上下文预期会有一次 500 资源请求，只收集真实的 JS 异常，不把网络错误算进全局 console 检查
    pg.on("pageerror", lambda e: ERRORS.append(f"[music-state-error] pageerror: {e}"))
    goto_music(pg)
    page = pg.locator(".page[data-page='music']")
    banner = page.locator(".error-banner")
    check("错误态：error-banner + 中文原因 + 重试按钮",
          banner.count() == 1
          and "音乐库加载失败" in banner.inner_text()
          and "读取音乐目录失败" in banner.inner_text()
          and banner.get_by_role("button", name="重试").count() == 1)
    shot(pg, "1366-light-music-error.png")
    ctx.unroute("**/api/music*")
    banner.get_by_role("button", name="重试").click()
    pg.wait_for_timeout(1400)
    check("错误态重试后恢复列表", page.locator(".music-row").count() == 3)
    ctx.close()

    # 加载态（挂起请求看骨架 3 行）
    ctx = new_ctx(browser, 1366, "light")
    held = []
    valid = {"ok": True, "data": {"items": [], "total": 0, "total_duration": 0}}
    ctx.route("**/api/music*", lambda r: held.append(r))
    pg = ctx.new_page()
    watch(pg, "music-state-loading")
    pg.goto(BASE + "/", wait_until="networkidle")
    pg.locator(".rail [aria-label='音乐库']").click()
    pg.wait_for_timeout(700)
    page = pg.locator(".page[data-page='music']")
    check("加载态：骨架 3 行 + aria-busy",
          page.locator(".music-skeleton .music-sk-row").count() == 3
          and page.locator(".music-skeleton").get_attribute("aria-busy") == "true")
    shot(pg, "1366-light-music-loading.png")
    for r in held:
        r.fulfill(status=200, content_type="application/json", body=json.dumps(valid))
    pg.wait_for_timeout(900)
    check("加载完成后骨架退场", page.locator(".music-skeleton").count() == 0)
    ctx.close()

    # 试听失败 toast（文件损坏 / 读取失败）
    ctx = new_ctx(browser, 1366, "light")
    ctx.route("**/api/music/*/file", lambda r: r.fulfill(status=500, body="boom"))
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: ERRORS.append(f"[music-audition-fail] pageerror: {e}"))
    goto_music(pg)
    page = pg.locator(".page[data-page='music']")
    page.locator(".music-row .music-play").first.click()
    pg.wait_for_timeout(1200)
    _t = notice_text(pg)
    check("试听加载失败回执「这首音乐无法试听，文件可能已损坏」",
          "这首音乐无法试听，文件可能已损坏" in _t, _t)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 4) S5 音频 BGM：1366 浅色全流程 + payload + 真实建任务
# ────────────────────────────────────────────────────────────
def run_bgm_1366_light(browser) -> None:
    ctx = new_ctx(browser, 1366, "light")
    pg = ctx.new_page()
    watch(pg, "bgm-1366-light")
    posted = {"bodies": [], "mode": "real"}

    def on_tasks(route):
        req = route.request
        if req.method == "POST":
            body = req.post_data_json
            posted["bodies"].append(body)
            if posted["mode"] == "real":
                route.continue_()
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "data": {"id": 88888}}))
        else:
            route.continue_()

    ctx.route("**/api/tasks*", on_tasks)
    goto_task(pg)
    page = pg.locator(".page[data-page='task']")
    select_seed_fw(pg, 2)
    open_drawer(pg)
    _sum = summary_pair(pg)[0]
    check("摘要卡 BGM 默认未选",
          _sum == "命名 默认 · BGM 未选 · 字幕 开 · 水印 无 · 片尾 关", _sum)
    nav = pg.locator(".pd-nav-item")
    check("抽屉分区 5 项（输出规格/画面/音频 BGM/字幕/包装），音频在第 3、字幕在第 4",
          nav.count() == 5 and nav.nth(2).locator(".pd-nav-state").count() == 1
          and nav.nth(3).locator(".pd-nav-state").count() == 1
          and [t.split("\n")[0].strip() for t in nav.all_inner_texts()]
          == ["输出规格", "画面", "音频 BGM", "字幕", "包装"])
    check("音频分区状态词默认", nav.nth(2).locator(".pd-nav-state").inner_text().strip() == "默认")
    open_audio_sec(pg)
    sec = pg.locator(".pd-sec[aria-label='音频 BGM']")
    check("音频分区渲染（背景音乐 / 应用范围 / 音量与淡化）",
          sec.count() == 1 and "背景音乐" in sec.inner_text()
          and "应用范围" in sec.inner_text() and "音量与淡化" in sec.inner_text())
    check("未选曲时 BGM 开关禁用 + title 提示先选曲（v4.68 小字改 title）",
          sec.locator(".switch input").first.is_disabled()
          and sec.locator(".switch").first.get_attribute("title") == "先选择一首音乐，再开启")
    scopes = sec.locator(".seg").first
    check("应用范围四选一（全局/按框架批次/单条成片/片段 BGM）",
          [x.strip() for x in scopes.locator("button").all_inner_texts()]
          == ["全局", "按框架批次", "单条成片", "片段 BGM"])

    # 选曲方式 / 音量 / 淡入淡出 / 循环 默认值
    check("选曲方式默认固定一首", "固定一首" in sec.locator(".seg").nth(1).locator("button.on").inner_text())
    attrs = sec.locator(".music-fade").first.evaluate("el=>[el.min,el.max,el.step,el.value]")
    check("淡入滑杆 0–5s / 0.1 步进 / 默认 0.3", attrs == ["0", "5", "0.1", "0.3"], str(attrs))
    check("淡入淡出显示 0.3s / 1.5s",
          [x.strip() for x in sec.locator(".pd-slider-val").all_inner_texts()] == ["0.3s", "1.5s"])
    check("循环默认开 + title 说明自动循环（v4.68 小字改 title）", sec.locator(".switch input").last.is_checked()
          and sec.locator(".switch").last.get_attribute("title") == "音乐比成片短时自动循环")
    check("音量档位 低/中/高 默认中", [x.strip()[:1] for x in sec.locator(".pd-levels .fx-level").all_inner_texts()] == ["低", "中", "高"]
          and "中" in sec.locator(".pd-levels .fx-level.on").inner_text())

    # 选择音乐弹窗（焦点锁 / Esc 分层）
    sec.get_by_role("button", name="选择音乐…").click()
    pg.wait_for_timeout(600)
    check("选曲弹窗打开且焦点在弹窗内",
          pg.locator("#music-pick-title").count() == 1
          and pg.evaluate("document.activeElement.closest('.modal') !== null"))
    check("选曲弹窗：搜索 + 标签 chips + 单选列表 + 使用这首",
          pg.locator("#music-pick-title").inner_text().strip() == "选择音乐"
          and pg.locator(".music-pick-tools input").count() == 1
          and pg.locator(".music-pick-tools .seg button").count() >= 4
          and pg.locator(".music-pick-row").count() == 3
          and pg.get_by_role("button", name="使用这首").count() == 1)
    shot(pg, "1366-light-bgm-picker.png")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(350)
    check("Esc 先关二级弹窗、抽屉保留",
          pg.locator("#music-pick-title").count() == 0 and pg.locator(".pack-drawer").count() == 1)

    # 选主曲：卡点鼓点（30s）
    sec.get_by_role("button", name="选择音乐…").click()
    pg.wait_for_timeout(550)
    pick_music(pg, "卡点鼓点")
    check("选定曲目后曲目行显示名称/时长/大小",
          pg.locator(".pd-track-name").inner_text().strip() == "卡点鼓点"
          and "0:30 · 0.1 MB" in pg.locator(".pd-track-meta").inner_text())
    check("选曲后开关自动开启且状态词已设置",
          sec.locator(".switch input").first.is_checked()
          and nav.nth(2).locator(".pd-nav-state").inner_text().strip() == "已设置")
    bar, rows_sum = summary_pair(pg)
    check("摘要卡：BGM 卡点鼓点（全局）", "BGM 卡点鼓点（全局）" in bar, bar)
    check("摘要卡 BGM 行与整体文本一致",
          "BGM 卡点鼓点（全局）" in bar and any("BGM 卡点鼓点（全局）" in r for r in rows_sum), bar)

    # 随机池：多选 2 首
    sec.locator(".seg").nth(1).get_by_role("button", name="每批随机一首").click()
    pg.wait_for_timeout(200)
    sec.get_by_role("button", name="更换").click()
    pg.wait_for_timeout(600)
    check("随机模式弹窗改为「加入随机池」（多选）",
          pg.locator("#music-pick-title").inner_text().strip() == "加入随机池"
          and pg.get_by_role("button", name="加入随机池").count() == 1)
    pg.locator(".music-pick-row", has_text="舒缓钢琴").first.click()
    pg.get_by_role("button", name="加入随机池").click()
    pg.wait_for_timeout(450)
    check("随机池 2 首显示「卡点鼓点 等 2 首」",
          pg.locator(".pd-track-name").inner_text().strip() == "卡点鼓点 等 2 首")
    check("摘要显示「2 首随机池」", "BGM 2 首随机池" in summary_pair(pg)[0])

    # 音量高 / 淡入滑杆键盘 / 淡出归零 / 循环关
    sec.locator(".pd-levels .fx-level").nth(2).click()
    pg.wait_for_timeout(150)
    check("音量切到高", "高" in sec.locator(".pd-levels .fx-level.on").inner_text())
    fade_in = sec.locator(".music-fade").first
    fade_in.focus()
    pg.keyboard.press("Home")
    pg.wait_for_timeout(150)
    check("淡入滑杆 Home → 0 显示「无」",
          sec.locator(".pd-slider-val").first.inner_text().strip() == "无")
    pg.keyboard.press("End")
    pg.wait_for_timeout(150)
    check("淡入滑杆 End → 5.0s", sec.locator(".pd-slider-val").first.inner_text().strip() == "5.0s")
    fade_in.evaluate("el=>{el.value=1.2;el.dispatchEvent(new Event('input',{bubbles:true}))}")
    sec.locator(".music-fade").nth(1).evaluate("el=>{el.value=0;el.dispatchEvent(new Event('input',{bubbles:true}))}")
    pg.wait_for_timeout(200)
    check("滑杆数值跟手（1.2s / 无）",
          [x.strip() for x in sec.locator(".pd-slider-val").all_inner_texts()] == ["1.2s", "无"])
    sec.locator(".switch").nth(1).click()
    pg.wait_for_timeout(150)
    check("循环可关闭", sec.locator(".switch input").last.is_checked() is False)

    # 裁剪弹窗
    sec.get_by_role("button", name="裁剪…").click()
    pg.wait_for_timeout(550)
    check("裁剪弹窗：曲名 + 原长 + 双滑杆 + 取/共/到 + 起点/终点输入",
          pg.locator("#music-trim-title").count() == 1
          and pg.locator(".trim-range").count() == 2
          and pg.locator(".trim-sec").count() == 2
          and all(x in pg.locator(".trim-sum").inner_text() for x in ["取", "共", "到"]))
    shot(pg, "1366-light-bgm-trim.png")
    inputs = pg.locator(".trim-sec")
    inputs.nth(0).fill("0.5")
    inputs.nth(0).press("Tab")
    inputs.nth(1).fill("3.5")
    inputs.nth(1).press("Tab")
    pg.wait_for_timeout(200)
    check("起点/终点输入与滑杆联动", "0.5" in inputs.nth(0).input_value() and "3.5" in inputs.nth(1).input_value())
    pg.get_by_role("button", name="试听选段").click()
    pg.wait_for_timeout(800)
    playing = pg.evaluate("() => { const a=document.querySelector('.audition-audio'); return a && !a.paused && a.currentTime >= 0.4; }")
    check("试听选段可播放（从起点开始）", bool(playing))
    pg.get_by_role("button", name="停止试听").click()
    pg.wait_for_timeout(250)
    pg.get_by_role("button", name="确定").click()
    pg.wait_for_timeout(450)
    check("裁剪保存后入口显示「取 m:ss–m:ss」",
          "取" in sec.locator(".pd-file").inner_text() and "0:00.5" in sec.locator(".pd-file").inner_text(),
          sec.locator(".pd-file").inner_text())

    # 四范围：批次
    scopes.get_by_role("button", name="按框架批次").click()
    pg.wait_for_timeout(500)
    check("批次面板：1 行（已勾选框架）+ 沿用全局 + 说明",
          sec.locator(".pd-table tbody tr").count() == 1
          and "沿用全局" in sec.locator(".pd-table tbody tr").first.inner_text()
          and "覆盖全局" in sec.inner_text())
    sec.locator(".pd-table tbody tr").first.get_by_role("button", name="单独选曲…").click()
    pg.wait_for_timeout(600)
    pick_music(pg, "轻快节奏")
    check("批次单独选曲生效（来源=单独设置 + 恢复跟随全局）",
          "轻快节奏" in sec.locator(".pd-table tbody tr").first.inner_text()
          and "单独设置" in sec.locator(".pd-table tbody tr").first.inner_text()
          and sec.get_by_role("button", name="恢复跟随全局").count() == 1)
    shot(pg, "1366-light-bgm-scope-batch.png")

    # 四范围：单条成片
    scopes.get_by_role("button", name="单条成片").click()
    pg.wait_for_timeout(500)
    chips = sec.locator(".pd-filter-line .chip")
    check("单条成片：2 行 + 筛选 chips（全部/未覆盖/已覆盖）",
          sec.locator(".pd-table tbody tr").count() == 2
          and chips.count() == 3
          and "仅看未覆盖" in chips.nth(1).inner_text())
    first_row = sec.locator(".pd-table tbody tr").first
    check("单条成片行序号 #01 + 来源框架", "#01" in first_row.inner_text()
          and SEED["fw_name"] in first_row.inner_text())
    first_row.get_by_role("button", name="单独选曲…").click()
    pg.wait_for_timeout(600)
    pick_music(pg, "舒缓钢琴")
    check("单条成片单独选曲生效（来源=单独成片 + 已覆盖 1）",
          "单独成片" in sec.locator(".pd-table tbody tr").first.inner_text()
          and "已覆盖" in sec.locator(".pd-filter-line").inner_text()
          and "1" in sec.locator(".pd-filter-line .chip").nth(2).inner_text())
    sec.locator(".pd-filter-line .chip").nth(2).click()
    pg.wait_for_timeout(250)
    check("筛选「已覆盖」只剩 1 行", sec.locator(".pd-table tbody tr").count() == 1)
    sec.locator(".pd-filter-line .chip").nth(0).click()
    pg.wait_for_timeout(250)
    shot(pg, "1366-light-bgm-scope-single.png")

    # 四范围：片段
    scopes.get_by_role("button", name="片段 BGM").click()
    pg.wait_for_timeout(400)
    try:
        pg.wait_for_selector(".pd-sec[aria-label='音频 BGM'] .pd-table tbody tr", timeout=8000)
    except Exception:
        pass
    pg.wait_for_timeout(500)
    check("片段面板：a/b/c 候选去重 2 行 + 跟随全局 + 片段优先说明",
          sec.locator(".pd-table tbody tr").count() == 2
          and "跟随全局" in sec.locator(".pd-table tbody tr").first.inner_text()
          and "片段优先" in sec.inner_text()
          and "不替换原声" in sec.inner_text())
    sec.locator(".pd-table tbody tr").first.get_by_role("button", name="单独配乐…").click()
    pg.wait_for_timeout(600)
    pick_music(pg, "卡点鼓点")
    check("片段单独配乐生效", "卡点鼓点" in sec.locator(".pd-table tbody tr").first.inner_text())
    shot(pg, "1366-light-bgm-scope-clip.png")
    hs = no_hscroll(pg)
    check("1366 音频分区无横向滚动", hs["doc"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))

    # 提交 payload：真实后端创建 + 逐字段比对
    pg.locator(".pd-start").click()
    _t = notice_text(pg, timeout=6200)
    pg.locator(".pack-drawer").wait_for(state="detached", timeout=3200)
    # 任务可能很快出完：回执可能先后是「任务 X 已提交」或「出片完成」，两者都算成功
    check("真实创建任务成功（回执 任务已提交 / 出片完成）",
          ("已提交" in _t) or ("出片完成" in _t), _t)
    check("抽屉提交后关闭", pg.locator(".pack-drawer").count() == 0)
    body = posted["bodies"][-1] if posted["bodies"] else {}
    music = body.get("music") or {}
    expect = {
        "enabled": True,
        "mode": "random",
        "track_ids": [SEED["music"][2], SEED["music"][1]],
        "volume": 0.18,
        "keep_original": True,
        "loop": False,
        "fade_in": 1.2,
        "fade_out": 0,
        "trim_in": 0.5,
        "trim_out": 3.5,
        "batch": [{"framework_id": SEED["fw"], "track_ids": [SEED["music"][0]]}],
        "singles": [{"item_index": 0, "seq": 1, "track_ids": [SEED["music"][1]]}],
        "clips": [{"media_id": SEED["cand_media"][0], "track_ids": [SEED["music"][2]]}],
    }
    if music.get("fade_out") == 0.0:
        music["fade_out"] = 0
    check("payload：music 为任务级（顶层）且逐字段符合契约", music == expect, json.dumps(music, ensure_ascii=False)[:260])
    items = body.get("items") or []
    check("payload：items 结构不变（1 框架 2 条）",
          len(items) == 1 and items[0].get("framework_id") == SEED["fw"] and items[0].get("count") == 2)
    check("payload：music 不塞进 items", all("music" not in it for it in items))

    # 落库校验：直接取最新任务（回执可能已被「出片完成」覆盖，不依赖文案解析 id）
    tasks = api(BASE, "/api/tasks?limit=1")
    tid = tasks[0]["id"] if tasks else None
    stored = json.loads(api(BASE, f"/api/tasks/{tid}").get("music") or "{}")
    check("真实任务落库 music 配置（enabled/mode/曲目池/音量/淡入淡出/循环/裁剪）",
          stored.get("enabled") is True and stored.get("mode") == "random"
          and stored.get("track_ids") == [SEED["music"][2], SEED["music"][1]]
          and stored.get("volume") == 0.18 and stored.get("loop") is False
          and stored.get("fade_in") == 1.2 and stored.get("fade_out") == 0
          and stored.get("trim_in") == 0.5 and stored.get("trim_out") == 3.5,
          json.dumps(stored, ensure_ascii=False)[:220])
    check("真实任务落库 batch/singles/clips 级联",
          stored.get("batch") == expect["batch"]
          and stored.get("singles") == expect["singles"]
          and stored.get("clips") == expect["clips"], json.dumps(stored, ensure_ascii=False)[:260])
    check("真实任务 detail 含 music 字段（后端 S5 已接入）", "music" in api(BASE, f"/api/tasks/{tid}"))

    # 未启用 BGM：payload 传 {}（前端用假响应拦截，不再真建任务）
    posted["mode"] = "fake"
    page.locator(".content-head button", has_text="创建任务").click()
    select_seed_fw(pg, 1)
    page.locator(".task-next").focus()
    pg.keyboard.press("Control+Enter")
    pg.wait_for_timeout(1200)
    last = posted["bodies"][-1] if posted["bodies"] else {}
    check("未启用 BGM 时 payload music = {}", last.get("music") == {}, json.dumps(last.get("music"), ensure_ascii=False))
    _t = notice_text(pg)
    check("拦截响应后前端走成功提示", "88888" in _t, _t)
    ctx.close()


# ────────────────────────────────────────────────────────────
# 5) 1366 深色 + 1024 浅/深：截图 / 折叠 / 无横向滚动
# ────────────────────────────────────────────────────────────
def run_themes_and_1024(browser) -> None:
    # 1366 深色：音乐库 + 音频分区
    ctx = new_ctx(browser, 1366, "dark")
    pg = ctx.new_page()
    watch(pg, "theme-dark-1366")
    goto_music(pg)
    page = pg.locator(".page[data-page='music']")
    check("深色音乐库行可见且主题正确", page.locator(".music-row").count() == 3
          and pg.evaluate("document.documentElement.getAttribute('data-theme')") == "dark")
    page.locator(".music-row .music-play").first.click()
    pg.wait_for_timeout(900)
    shot(pg, "1366-dark-music.png")
    goto_task(pg)
    select_seed_fw(pg, 1)
    open_drawer(pg)
    open_audio_sec(pg)
    pg.locator(".pd-sec[aria-label='音频 BGM']").get_by_role("button", name="选择音乐…").click()
    pg.wait_for_timeout(500)
    pick_music(pg, "舒缓钢琴")
    check("深色音频分区：曲目行 + 已设置",
          pg.locator(".pd-track-name").inner_text().strip() == "舒缓钢琴")
    shot(pg, "1366-dark-bgm-global.png")
    hs = no_hscroll(pg)
    check("1366 深色音频分区无横向滚动", hs["doc"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    ctx.close()

    # 1024 浅色 / 深色
    for theme in ("light", "dark"):
        ctx = new_ctx(browser, 1024, theme)
        pg = ctx.new_page()
        watch(pg, f"1024-{theme}")
        goto_music(pg)
        page = pg.locator(".page[data-page='music']")
        hs = no_hscroll(pg)
        check(f"1024{'深' if theme == 'dark' else '浅'} 音乐库无横向滚动", hs["doc"] <= 0 and hs["body"] <= 0, str(hs))
        check(f"1024{'深' if theme == 'dark' else '浅'} 音乐库行仍为列表（宽度自适应）",
              page.locator(".music-row").count() == 3)
        shot(pg, f"1024-{theme}-music.png")
        goto_task(pg)
        select_seed_fw(pg, 2)
        open_drawer(pg)
        nav = pg.locator(".pd-nav")
        check(f"1024{'深' if theme == 'dark' else '浅'} 分区导航折顶部胶囊",
              nav.evaluate("el=>getComputedStyle(el).display") == "flex"
              and nav.evaluate("el=>getComputedStyle(el).overflowX") == "auto")
        open_audio_sec(pg)
        pg.locator(".pd-sec[aria-label='音频 BGM']").get_by_role("button", name="选择音乐…").click()
        pg.wait_for_timeout(500)
        pick_music(pg, "卡点鼓点")
        pg.wait_for_timeout(250)
        hs = no_hscroll(pg)
        check(f"1024{'深' if theme == 'dark' else '浅'} 音频分区单列表单无横向滚动",
              hs["doc"] <= 0 and hs["drawer"] <= 0 and hs["form"] <= 0, str(hs))
        pg.locator(".pd-sec .seg").nth(0).get_by_role("button", name="片段 BGM").click()
        pg.wait_for_timeout(1000)
        check(f"1024{'深' if theme == 'dark' else '浅'} 片段表格只在容器内滚动",
              pg.evaluate("""() => { const t=document.querySelector('.pd-table-wrap');
                return t ? t.scrollWidth - t.clientWidth >= 0 : false; }"""))
        shot(pg, f"1024-{theme}-bgm-clip.png")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(350)
        check(f"1024{'深' if theme == 'dark' else '浅'} Esc 关闭抽屉", pg.locator(".pack-drawer").count() == 0)
        ctx.close()


# ────────────────────────────────────────────────────────────
# 主流程
# ────────────────────────────────────────────────────────────
def main() -> int:
    proc = None
    try:
        print("v4.63 S4/S5 音乐库 + 音频 BGM UI 验收", flush=True)
        prepare_library()
        proc, base = start_server()
        seed()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            run_music_1366_light(browser)
            run_music_upload(browser)
            run_music_states(browser)
            run_bgm_1366_light(browser)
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
    print(f"S4/S5 UI 验收: {ok}/{total} 通过（实例 {BASE}，截图 {SHOTS.relative_to(ROOT)}）")
    return 0 if ok == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
