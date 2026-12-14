"""项 5「音乐库行内试听是否登记为组件」· 样张截图 + 组件规格证据（只读生产页面）。

只做：起临时实例（私有临时库，不碰真实 library / 不动 8765）→ 打开真实音乐库页 →
用真实音频文件驱动真实试听态（非注入）→ 截图 + 量取计算样式与对比度 → 拼状态矩阵。

不写生产文件：仅输出 work/mockups/2026-12-11-最后6项/shots/5-*.png 与 5-metrics.json。

用法：.venv/bin/python work/mockups/2026-12-11-最后6项/make_5.py
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

MOCK = Path(__file__).resolve().parent
ROOT = MOCK.parents[2]
sys.path.insert(0, str(MOCK))
import _common  # noqa: E402

# 私有临时库：同目录其他任务也用 _common，共用 work/.cache/last6/lib 会互相 rmtree
CACHE = ROOT / "work" / ".cache" / "last6-5"
_common.CACHE = CACHE
SHOTS = _common.SHOTS
STATES = CACHE / "states"

from playwright.sync_api import sync_playwright  # noqa: E402

# 4 首种子音乐的展示参数（id 4 = 列表第一行，默认按新→旧排序）
TRACKS = {
    4: ("轻快节奏", 151.0, 440),
    3: ("卡点鼓点", 192.0, 330),
    2: ("舒缓钢琴", 210.0, 260),
    1: ("氛围铺底", 240.0, 196),
}
TAGS = {4: ["轻快"], 3: ["卡点", "鼓点"], 2: ["舒缓"], 1: ["舒缓", "铺底"]}

METRICS: dict = {}
ERRORS: list[str] = []


# ────────────────────────────────────────────────────────────
# 临时实例 + 真实音频
# ────────────────────────────────────────────────────────────
def ffmpeg() -> str:
    sys.path.insert(0, str(ROOT / "backend"))
    from qcmix import utils  # noqa: PLC0415
    return utils.ffmpeg()


def api(base: str, path: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode() or "{}")["data"]


def seed_audio() -> None:
    """给 4 行种子音乐配真实 mp3（相对路径进临时库 music/），并补音乐标签。"""
    lib = CACHE / "lib"
    music_dir = lib / "music"
    music_dir.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg()
    conn = sqlite3.connect(lib / "library.db")
    for mid, (name, sec, hz) in TRACKS.items():
        p = music_dir / f"track{mid:02d}.mp3"
        if not p.is_file():
            subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                            "-i", f"sine=frequency={hz}:duration={int(sec)}",
                            "-c:a", "libmp3lame", "-q:a", "7", "-ar", "22050", "-ac", "1", str(p)],
                           check=True, capture_output=True)
        conn.execute("UPDATE music SET path=?, name=?, duration=?, size_bytes=? WHERE id=?",
                     (f"music/track{mid:02d}.mp3", name, sec, p.stat().st_size, mid))
    conn.commit()
    conn.close()


def seed_tags(base: str) -> None:
    names = ["轻快", "卡点", "鼓点", "舒缓", "铺底"]
    ids: dict[str, int] = {}
    for n in names:
        got = [t for t in api(base, "/api/tags?scope=music") if t["name"] == n]
        ids[n] = got[0]["id"] if got else api(base, "/api/tags", "POST", {"name": n, "scope": "music"})["id"]
    for mid, tag_names in TAGS.items():
        api(base, f"/api/music/{mid}", "PATCH", {"tag_ids": [ids[t] for t in tag_names]})


# ────────────────────────────────────────────────────────────
# 截图 / 量取工具
# ────────────────────────────────────────────────────────────
def page_clip(pg, pad: int = 8) -> dict:
    clip = _common.clip_of(pg, ".page[data-page='music']", pad)
    vp = pg.viewport_size
    x, y = max(0.0, clip["x"]), max(0.0, clip["y"])
    return {"x": x, "y": y,
            "width": min(clip["width"], vp["width"] - x),
            "height": min(clip["height"], vp["height"] - y)}


def page_shot(pg, name: str, pad: int = 8) -> Path:
    return _common.shot(pg, name, page_clip(pg, pad))


def full_shot(pg, name: str) -> Path:
    return _common.shot(pg, name)


def goto_music(pg, base: str) -> None:
    _common.goto(pg, base, "music")
    pg.wait_for_selector(".page[data-page='music'] .music-row", timeout=15000)
    pg.wait_for_timeout(500)


def play_first(pg, seek: float | None = None) -> None:
    """真实试听第一行（真实 mp3），可选 seek 到某秒。"""
    pg.locator(".music-row .music-play").first.click()
    pg.wait_for_selector(".music-row.playing .music-bar", timeout=5000)
    pg.wait_for_timeout(450)
    if seek is not None:
        pg.evaluate("""(t) => { const a = document.querySelector('.audition-audio');
            if (a && isFinite(a.duration)) a.currentTime = t; }""", seek)
        pg.wait_for_timeout(650)


def stop_audition(pg) -> None:
    if pg.locator(".music-row.playing").count():
        pg.locator(".music-row.playing .music-play").first.click()
        pg.wait_for_timeout(250)


def focus_first_row(pg, limit: int = 60) -> bool:
    for _ in range(limit):
        pg.keyboard.press("Tab")
        if pg.evaluate("() => { const a = document.activeElement;"
                       " return !!a && a.classList && a.classList.contains('music-row'); }"):
            return pg.evaluate("() => document.activeElement === document.querySelector('.music-row')")
    return False


JS_ROW = """() => {
  const q = s => document.querySelector(s);
  const cs = el => getComputedStyle(el);
  const row = q('.music-row'), list = q('.music-list');
  const play = row.querySelector('.music-play'), name = row.querySelector('.music-name');
  const sub = row.querySelector('.music-sub'), dur = row.querySelector('.music-dur');
  const badge = row.querySelector('.music-tags .badge'), main = row.querySelector('.music-main');
  const rect = el => el ? [Math.round(el.getBoundingClientRect().width * 10) / 10,
                           Math.round(el.getBoundingClientRect().height * 10) / 10] : null;
  return {
    listRole: list.getAttribute('role'),
    rowRole: row.getAttribute('role'), rowTabindex: row.getAttribute('tabindex'),
    rowAriaLabel: row.getAttribute('aria-label'), rowAriaPressed: row.getAttribute('aria-pressed'),
    rowHeight: Math.round(row.getBoundingClientRect().height * 10) / 10,
    rowPadding: cs(row).padding, rowGap: cs(row).gap, rowRadius: cs(row).borderRadius,
    rowBg: cs(row).backgroundColor, rowBgImage: cs(row).backgroundImage.slice(0, 20),
    mainBox: rect(main), playBox: rect(play), playRadius: cs(play).borderRadius,
    playBorder: cs(play).borderWidth + ' ' + cs(play).borderColor,
    playBg: cs(play).backgroundColor, playColor: cs(play).color,
    playTabindex: play.getAttribute('tabindex'), playAria: play.getAttribute('aria-label'),
    nameFont: [cs(name).fontSize, cs(name).fontWeight, cs(name).color],
    nameLine: cs(name).lineHeight,
    subFont: [cs(sub).fontSize, cs(sub).lineHeight, cs(sub).color, cs(sub).marginTop,
              cs(sub).fontVariantNumeric],
    durFont: dur ? [cs(dur).fontSize, cs(dur).color, rect(dur)[0]] : null,
    badge: badge ? [cs(badge).fontSize, cs(badge).height, cs(badge).borderRadius,
                    cs(badge).backgroundColor, cs(badge).color] : null,
    moreBox: rect(row.querySelector('.music-more')),
    cols: cs(row).gridTemplateColumns,
    transition: cs(row).transition,
  };
}"""

JS_PLAYING = """() => {
  const cs = el => getComputedStyle(el);
  const row = document.querySelector('.music-row.playing');
  const bar = row.querySelector('.music-bar'), fill = bar.querySelector('i');
  return {
    rowBg: cs(row).backgroundColor, rowRadius: cs(row).borderRadius,
    playBg: cs(row.querySelector('.music-play')).backgroundColor,
    playColor: cs(row.querySelector('.music-play')).color,
    playBorder: cs(row.querySelector('.music-play')).borderColor,
    subText: row.querySelector('.music-sub').innerText,
    subColor: cs(row.querySelector('.music-sub')).color,
    barBox: [bar.getBoundingClientRect().width, bar.getBoundingClientRect().height],
    barCss: {h: cs(bar).height, left: cs(bar).left, right: cs(bar).right, bottom: cs(bar).bottom,
             bg: cs(bar).backgroundColor, radius: cs(bar).borderRadius},
    fillColor: cs(fill).backgroundColor, fillTransition: cs(fill).transition,
    fillPct: Math.round(fill.getBoundingClientRect().width / bar.getBoundingClientRect().width * 1000) / 10,
  };
}"""

JS_SEL = """() => {
  const cs = el => getComputedStyle(el);
  const row = document.querySelector('.music-row.sel');
  const chk = row.querySelector('.music-check');
  const bar = document.querySelector('.batch-bar');
  return {
    rowBg: cs(row).backgroundColor, rowOutline: cs(row).outline,
    rowOutlineOffset: cs(row).outlineOffset,
    ariaPressed: row.getAttribute('aria-pressed'), rowRole: row.getAttribute('role'),
    checkBox: [chk.getBoundingClientRect().width, chk.getBoundingClientRect().height],
    checkBorder: cs(chk).borderWidth + ' ' + cs(chk).borderColor,
    checkBg: cs(chk).backgroundColor,
    checkSvgOpacity: cs(chk.querySelector('svg')).opacity,
    barText: bar ? bar.innerText.replace(/\\n/g, ' | ') : null,
    barRole: bar ? bar.getAttribute('role') : null,
    barBox: bar ? [Math.round(bar.getBoundingClientRect().width),
                   Math.round(bar.getBoundingClientRect().height)] : null,
    barBg: bar ? cs(bar).backgroundColor : null,
    barRadius: bar ? cs(bar).borderRadius : null,
    playingCount: document.querySelectorAll('.music-row.playing').length,
    playBtnCount: document.querySelectorAll('.music-row .music-play').length,
  };
}"""

JS_STATES = """() => {
  const cs = el => getComputedStyle(el);
  const out = {};
  const row = document.querySelector('.music-row');
  out.focus = null;
  const a = document.activeElement;
  if (a && a.classList && a.classList.contains('music-row')) {
    out.focus = {outline: cs(a).outline, offset: cs(a).outlineOffset,
                 matchesFocusVisible: a.matches(':focus-visible'),
                 ariaLabel: a.getAttribute('aria-label'), role: a.getAttribute('role')};
  }
  return out;
}"""

JS_PAGE = """() => {
  const cs = el => getComputedStyle(el);
  const sk = document.querySelector('.music-skeleton'), err = document.querySelector('.error-banner');
  return {
    skeleton: sk ? {rows: sk.querySelectorAll('.music-sk-row').length,
                    ariaBusy: sk.getAttribute('aria-busy'),
                    ariaLabel: sk.getAttribute('aria-label'),
                    rowH: cs(sk.querySelector('.music-sk-row')).height} : null,
    error: err ? {role: err.getAttribute('role'), text: err.innerText.replace(/\\n/g, ' | ')} : null,
    receipt: (() => { const r = document.querySelector('.kreceipt');
      return r ? r.innerText.replace(/\\n/g, ' | ') : null; })(),
  };
}"""


def measure(pg, key: str) -> None:
    METRICS[key] = pg.evaluate(JS_ROW)


# ────────────────────────────────────────────────────────────
# 状态矩阵拼版（PIL）
# ────────────────────────────────────────────────────────────
FONT_CJK = "/System/Library/Fonts/Hiragino Sans GB.ttc"


def stitch(theme: str, label: str, states_dir: Path, notes: dict[str, str], out: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    order = ["default", "hover", "focus", "playing", "sel"]
    labels = {"default": "默认", "hover": "悬停 hover", "focus": "键盘焦点",
              "playing": "播放中", "sel": "多选选中"}
    imgs = [Image.open(states_dir / f"{k}.png").convert("RGB") for k in order]
    bg = (245, 245, 247) if theme == "light" else (10, 10, 14)
    fg = (29, 29, 31) if theme == "light" else (245, 245, 247)
    fg2 = (110, 110, 115) if theme == "light" else (161, 161, 166)
    line = (0, 0, 0, 30) if theme == "light" else (255, 255, 255, 30)
    gap, pad, label_w = 44, 36, 470
    width = label_w + max(i.width for i in imgs) + pad * 2
    height = sum(i.height for i in imgs) + gap * (len(imgs) - 1) + pad * 2 + 54
    canvas = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(canvas, "RGBA")
    f_title = ImageFont.truetype(FONT_CJK, 34)
    f_label = ImageFont.truetype(FONT_CJK, 27)
    f_note = ImageFont.truetype(FONT_CJK, 19)

    def wrap(text: str, max_w: int) -> list[str]:
        lines, cur = [], ""
        for part in text.split(" · "):
            cand = (cur + " · " + part) if cur else part
            if draw.textlength(cand, font=f_note) <= max_w:
                cur = cand
            else:
                if cur:
                    lines.append(cur)
                cur = part
        if cur:
            lines.append(cur)
        return lines
    draw.text((pad, pad), f"music-row 状态矩阵 · {label}（1366 视口 · 行宽 984）",
              font=f_title, fill=fg)
    y = pad + 54
    for idx, k in enumerate(order):
        im = imgs[idx]
        draw.text((pad, y + 6), f"{idx + 1}. {labels[k]}", font=f_label, fill=fg)
        draw.multiline_text((pad, y + 48), "\n".join(wrap(notes[k], label_w - 26)),
                            font=f_note, fill=fg2, spacing=6)
        canvas.paste(im, (pad + label_w, y))
        if idx < len(order) - 1:
            draw.line([(pad, y + im.height + gap // 2), (width - pad, y + im.height + gap // 2)],
                      fill=line, width=1)
        y += max(im.height, 48 + 26 * (1 + notes[k].count("\n"))) + gap
    canvas.save(out)
    print("matrix", out.name, canvas.size)


# ────────────────────────────────────────────────────────────
# 场景
# ────────────────────────────────────────────────────────────
def run_theme(browser, base: str, theme: str, width: int = 1366) -> dict:
    ctx = _common.new_ctx(browser, width, 768, theme)
    pg = ctx.new_page()
    pg.on("console", lambda m: ERRORS.append(f"[{theme}/{width}] {m.type}: {m.text} @ {m.location.get('url','')}")
          if m.type == "error" else None)
    pg.on("pageerror", lambda e: ERRORS.append(f"[{theme}/{width}] pageerror: {e}"))
    goto_music(pg, base)
    tag = f"{theme}-{width}"
    states = STATES / tag
    states.mkdir(parents=True, exist_ok=True)
    names = {("light", 1366): ("5a-music-row-1366-light.png", "5c-playing-1366-light.png",
                               "5e-multiselect-1366-light.png"),
             ("dark", 1366): ("5b-music-row-1366-dark.png", "5d-playing-1366-dark.png",
                              "5f-multiselect-1366-dark.png"),
             ("light", 1024): ("5l-music-row-1024-light.png", "5m-playing-1024-light.png", None)}
    shot_default, shot_playing, shot_multi = names[(theme, width)]

    # 默认态
    page_shot(pg, shot_default)
    measure(pg, f"row-{tag}")
    pg.locator(".music-row").first.screenshot(path=str(states / "default.png"))

    # 悬停
    pg.locator(".music-row").first.hover()
    pg.wait_for_timeout(260)
    pg.locator(".music-row").first.screenshot(path=str(states / "hover.png"))
    METRICS[f"hover-{tag}"] = pg.locator(".music-row").first.evaluate(
        "el => ({bg: getComputedStyle(el).backgroundColor, radius: getComputedStyle(el).borderRadius})")
    pg.mouse.move(2, 380)
    pg.wait_for_timeout(260)

    # 键盘焦点（:focus-visible）
    focused = focus_first_row(pg)
    METRICS[f"focus-{tag}"] = {"reached": focused, **pg.evaluate(JS_STATES)}
    pg.locator(".music-row").first.screenshot(path=str(states / "focus.png"))
    pg.evaluate("() => document.activeElement && document.activeElement.blur()")
    pg.mouse.move(2, 380)
    pg.wait_for_timeout(220)

    # 播放中（真实音频 + seek 到 0:42）
    play_first(pg, seek=42)
    page_shot(pg, shot_playing)
    METRICS[f"playing-{tag}"] = pg.evaluate(JS_PLAYING)
    METRICS[f"playing-audio-{tag}"] = pg.evaluate(
        "() => { const a = document.querySelector('.audition-audio');"
        " return {duration: Math.round(a.duration * 10) / 10, currentTime: Math.round(a.currentTime * 10) / 10,"
        " paused: a.paused, err: a.error && a.error.code}; }")
    pg.locator(".music-row.playing").screenshot(path=str(states / "playing.png"))
    if width == 1366 and theme == "light":
        import shutil
        shutil.copyfile(states / "playing.png", SHOTS / "5n-row-playing-closeup-1366-light.png")
        print("shot 5n-row-playing-closeup-1366-light.png")
    stop_audition(pg)

    if shot_multi is None:
        ctx.close()
        return states

    # 多选态（勾选圈 + 批量条）
    sel_btn = pg.locator(".page[data-page='music'] .content-head button", has_text="多选").first
    sel_btn.click()
    pg.wait_for_timeout(300)
    pg.locator(".music-row").nth(0).click()
    pg.locator(".music-row").nth(2).click()
    pg.wait_for_timeout(350)
    full_shot(pg, shot_multi)
    METRICS[f"sel-{tag}"] = pg.evaluate(JS_SEL)
    pg.locator(".music-row.sel").first.screenshot(path=str(states / "sel.png"))
    pg.locator(".page[data-page='music'] .content-head button", has_text="退出多选").first.click()
    pg.wait_for_timeout(250)

    ctx.close()
    return states


def run_loading_error(browser, base: str) -> None:
    """四态里的「加载 / 错误」：拦截 /api/music 列表请求模拟（不改生产代码）。

    加载态：路由挂起不响应，骨架屏（.music-skeleton，真实 loading 分支）常驻；
    错误态：路由直接返回 500，错误横幅（.error-banner role=alert + 重试）出现。
    两者都是页面既有分支，不是注入出来的假样式。
    """
    is_music_list = lambda url: "/api/music" in url and "/file" not in url  # noqa: E731

    def hold(route):
        return  # 挂起：请求一直在途 → musicLoading 常驻 → 骨架屏

    ctx = _common.new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page()
    pg.route(is_music_list, hold)
    pg.goto(base + "/", wait_until="domcontentloaded")
    pg.wait_for_timeout(500)
    _common.wait_splash(pg)
    pg.locator(".rail [aria-label='音乐库']").click()
    pg.wait_for_selector(".page[data-page='music'] .music-skeleton", timeout=15000)
    pg.wait_for_timeout(260)
    page_shot(pg, "5g-loading-1366-light.png")
    METRICS["loading"] = pg.evaluate(JS_PAGE)
    ctx.close()

    def boom(route):
        route.fulfill(status=500, content_type="application/json",
                      body=json.dumps({"detail": "数据库被占用，音乐库读取超时"}))

    ctx = _common.new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page()
    pg.route(is_music_list, boom)
    pg.goto(base + "/", wait_until="domcontentloaded")
    pg.wait_for_timeout(500)
    _common.wait_splash(pg)
    pg.locator(".rail [aria-label='音乐库']").click()
    pg.wait_for_selector(".page[data-page='music'] .error-banner", timeout=15000)
    pg.wait_for_timeout(450)
    page_shot(pg, "5h-error-1366-light.png")
    METRICS["error"] = pg.evaluate(JS_PAGE)
    ctx.close()


def run_audition_error(browser, base: str) -> None:
    """试听失败：把某首音乐文件换成坏文件 → 真实触发 onAudioError（黑卡回执）。"""
    ctx = _common.new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page()
    goto_music(pg, base)
    bad = CACHE / "lib" / "music" / "track01.mp3"   # 氛围铺底（第 4 行）
    bad.write_bytes(b"this is not a real mp3 file")
    pg.locator(".music-row", has_text="氛围铺底").first.locator(".music-play").click()
    try:
        pg.wait_for_selector(".kreceipt .txt, .bc-notice .txt", timeout=8000)
    except Exception:
        pass
    pg.wait_for_timeout(700)
    full_shot(pg, "5i-audition-error-1366-light.png")
    METRICS["audition-error"] = pg.evaluate(JS_PAGE)
    ctx.close()


def contrast_report() -> dict:
    """从状态截图采样行底色，按 --text-2 / --text-1 计算对比度。"""
    from PIL import Image
    from collections import Counter

    def lin(c: float) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    def lum(rgb) -> float:
        r, g, b = (lin(v) for v in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def ratio(a, b) -> float:
        la, lb = lum(a), lum(b)
        hi, lo = max(la, lb), min(la, lb)
        return round((hi + 0.05) / (lo + 0.05), 2)

    def sample(p: Path, xy_frac):
        im = Image.open(p).convert("RGB")
        w, h = im.size
        x, y = int(w * xy_frac[0]), int(h * xy_frac[1])
        patch = [im.getpixel((min(w - 1, x + dx), min(h - 1, y + dy)))
                 for dx in range(24) for dy in range(6)]
        return Counter(patch).most_common(1)[0][0], im.size

    out = {}
    for state in ["default", "hover", "playing", "sel"]:
        p = STATES / f"light-1366" / f"{state}.png"
        if not p.is_file():
            continue
        bg, size = sample(p, (0.5, 0.045))
        out[state] = {
            "bg": bg, "size": list(size),
            "text-2 #6E6E73": ratio((110, 110, 115), bg),
            "text-1 #1D1D1F": ratio((29, 29, 31), bg),
        }
    return out


# ────────────────────────────────────────────────────────────
def main() -> None:
    proc, base = _common.start_server()
    try:
        seed_audio()
        seed_tags(base)
        print("临时实例", base, "| 库", CACHE / "lib")
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            run_theme(br, base, "light")
            run_theme(br, base, "dark")
            run_theme(br, base, "light", width=1024)
            run_loading_error(br, base)
            run_audition_error(br, base)
            br.close()
        # 拼状态矩阵
        notes = {
            "default": "34 圆钮 · 名称 13/500 · 副标 11",
            "hover": "行底 --accent-bg · 圆角 --r-3",
            "focus": "2px --focus-ring · offset -2",
            "playing": "圆钮反黑 · 行底 2px 进度 · 正在试听 0:43 / 2:31",
            "sel": "22 勾选圈 · 墨边 1.5 · 批量条",
        }
        stitch("light", "浅色", STATES / "light-1366", notes, SHOTS / "5j-row-states-matrix-1366-light.png")
        stitch("dark", "深色", STATES / "dark-1366", notes, SHOTS / "5k-row-states-matrix-1366-dark.png")
        METRICS["contrast"] = contrast_report()
        METRICS["console-errors"] = ERRORS
        (SHOTS / "5-metrics.json").write_text(
            json.dumps(METRICS, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(METRICS, ensure_ascii=False, indent=2))
    finally:
        proc.kill()
        print("临时实例已关闭")


if __name__ == "__main__":
    main()
