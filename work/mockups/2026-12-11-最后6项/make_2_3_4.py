#!/usr/bin/env python3
"""6 项待定样张 · 项 2/3/4（只读生产页面 + 样式/DOM 注入，不改 web/ design/ docs/）。

项 2：抽屉「画面」区镜像行 —— 现状 / A 两档位卡（约半数·全部）/ C 三态 seg（关·约半数·全部）
项 3：1300 宽「换片方式」三卡 121 宽 —— 现状 / A 单列横排卡 / B 断点提到 1400（单列全宽带）/ 1024 对照
项 4：1366 第一步 config-col 滚动 —— 现状（1/2/6 框架）/ B 比例卡改一行 seg / C 框架列表限高滚动

用法：.venv/bin/python work/mockups/2026-12-11-最后6项/make_2_3_4.py --items 2,3,4
输出：shots/2-*.png / 3-*.png / 4-*.png + shots/measure.json（本脚本内部数据）
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
MOCK = Path(__file__).resolve().parent
sys.path.insert(0, str(MOCK))

import _common  # noqa: E402

# 临时库路径与其它并行 agent 隔离（_common 默认 work/.cache/last6 会被共用/互删）
_common.CACHE = ROOT / "work" / ".cache" / "last6-234"

from _common import (  # noqa: E402
    start_server, new_ctx, goto, select_framework, open_drawer, open_pack_section,
    shot, inject, clip_of,
)

SHOTS = MOCK / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
FONT_PATH = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
DPR = 2
MEAS: dict = {}

CHECK_SVG = ('<span class="lv-check" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" '
             'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
             '<path d="M20 6L9 17l-5-5"/></svg></span>')

ANN_RED = (216, 54, 54)
ANN_INK = (23, 23, 26)


# ---------------------------------------------------------------- 图像辅助
def _font(size: int):
    return ImageFont.truetype(FONT_PATH, size)


def annotate(path: Path, caption=None, boxes=(), scale=DPR, out: Path | None = None) -> Path:
    """给截图加红框（元素 CSS 坐标，相对截图原点）与底部说明条。"""
    img = Image.open(path).convert("RGB")
    dr = ImageDraw.Draw(img)
    for (x, y, w, h) in boxes:
        dr.rounded_rectangle([x * scale - 4, y * scale - 4, (x + w) * scale + 4, (y + h) * scale + 4],
                             radius=16, outline=ANN_RED, width=4)
    if caption:
        fs = 31
        f = _font(fs)
        line_h = fs + 13
        pad = 20
        strip_h = line_h * len(caption) + pad * 2
        canvas = Image.new("RGB", (img.width, img.height + strip_h), ANN_INK)
        canvas.paste(img, (0, 0))
        d2 = ImageDraw.Draw(canvas)
        for i, line in enumerate(caption):
            d2.text((26, img.height + pad + i * line_h), line, font=f, fill=(245, 245, 247))
        img = canvas
    out = out or path
    img.save(out)
    print("annot", out.name)
    return out


def stack(rows, out: Path, max_width: int | None = None, gap: int = 18) -> Path:
    """rows = [(label, path), ...] 竖向堆叠 + 每行深色标签条。"""
    imgs = []
    for label, p in rows:
        im = Image.open(p).convert("RGB")
        if max_width and im.width > max_width:
            im = im.resize((max_width, round(im.height * max_width / im.width)), Image.LANCZOS)
        imgs.append((label, im))
    label_h = 58
    width = max(im.width for _, im in imgs) + gap * 2
    height = sum(label_h + im.height for _, im in imgs) + gap * (len(imgs) + 1)
    canvas = Image.new("RGB", (width, height), ANN_INK)
    dr = ImageDraw.Draw(canvas)
    f = _font(30)
    y = gap
    for label, im in imgs:
        dr.rectangle([gap, y, width - gap, y + label_h], fill=(38, 38, 44))
        dr.text((gap + 20, y + 12), label, font=f, fill=(245, 245, 247))
        y += label_h + gap
        canvas.paste(im, (gap, y))
        y += im.height + gap
    canvas.save(out)
    print("stack", out.name)
    return out


# ---------------------------------------------------------------- 页面/注入辅助
def open_task(browser, base: str, width: int = 1366, height: int = 768, theme: str = "light"):
    ctx = new_ctx(browser, width, height, theme)
    pg = ctx.new_page()
    goto(pg, base, "task")
    return ctx, pg


def open_visual_drawer(browser, base: str, width: int = 1366, height: int = 768, theme: str = "light") -> dict:
    ctx = new_ctx(browser, width, height, theme)
    pg = ctx.new_page()
    goto(pg, base, "task")
    select_framework(pg, 4)
    open_drawer(pg)
    open_pack_section(pg, "visual")
    return {"ctx": ctx, "pg": pg, "base": base}


MIRROR_ROW_JS = """() => {
  const row = [...document.querySelectorAll('.pd-sec .fx-row')].find(r => {
    const n = r.querySelector('.fx-name'); return n && n.textContent.trim() === '镜像';
  });
  return row || null;
}"""


def set_mirror_switch(pg, checked: bool):
    pg.evaluate("""(checked) => {
      const row = [...document.querySelectorAll('.pd-sec .fx-row')].find(r => {
        const n = r.querySelector('.fx-name'); return n && n.textContent.trim() === '镜像';
      });
      const input = row.querySelector('.switch input');
      if (input.checked !== checked) {
        input.checked = checked;
        input.dispatchEvent(new Event('change', {bubbles: true}));
      }
    }""", checked)
    pg.wait_for_timeout(250)


def inject_mirror_a(pg, state: str, narrow: bool = False):
    pg.evaluate("""({state, narrow, check}) => {
      const row = [...document.querySelectorAll('.pd-sec .fx-row')].find(r => {
        const n = r.querySelector('.fx-name'); return n && n.textContent.trim() === '镜像';
      });
      if (!row) throw new Error('mirror row not found');
      row.querySelectorAll('.fx-levels, .seg').forEach(el => el.remove());
      const mk = (label, on) => `<button type="button" class="fx-level${on ? ' on' : ''}" aria-pressed="${on}">${label}${check}</button>`;
      const levels = document.createElement('span');
      levels.className = 'fx-levels mirror-a' + (state === 'off' ? ' off' : '') + (narrow ? ' narrow' : '');
      levels.setAttribute('role', 'group');
      levels.setAttribute('aria-label', '镜像范围');
      levels.innerHTML = mk('约半数', state === 'half') + mk('全部', state === 'all');
      row.appendChild(levels);
    }""", {"state": state, "narrow": narrow, "check": CHECK_SVG})
    pg.wait_for_timeout(250)


MIRROR_C_CSS = """
/* C：三态 seg（关 / 约半数 / 全部）——去掉开关，左侧名称与其它行名称对齐 */
.pd-sec .fx-row.mirror-c .fx-item { padding-left: 50px; }
.pd-sec .fx-row.mirror-c .fx-item .switch { display: none; }
"""


def inject_mirror_c(pg, state: str):
    pg.evaluate("""({state}) => {
      const row = [...document.querySelectorAll('.pd-sec .fx-row')].find(r => {
        const n = r.querySelector('.fx-name'); return n && n.textContent.trim() === '镜像';
      });
      if (!row) throw new Error('mirror row not found');
      row.classList.add('mirror-c');
      row.querySelectorAll('.fx-levels, .seg').forEach(el => el.remove());
      const seg = document.createElement('span');
      seg.className = 'seg mirror-seg';
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', '镜像');
      const mk = (key, label) => `<button type="button" class="${state === key ? 'on' : ''}" aria-pressed="${state === key}">${label}</button>`;
      seg.innerHTML = mk('off', '关') + mk('half', '约半数') + mk('all', '全部');
      row.appendChild(seg);
    }""", {"state": state})
    pg.wait_for_timeout(250)


def measure_mirror(pg) -> dict:
    return pg.evaluate("""() => {
      const r = (el) => { const b = el.getBoundingClientRect(); return {x:+b.x.toFixed(1), y:+b.y.toFixed(1), w:+b.width.toFixed(1), h:+b.height.toFixed(1)}; };
      const row = [...document.querySelectorAll('.pd-sec .fx-row')].find(r0 => {
        const n = r0.querySelector('.fx-name'); return n && n.textContent.trim() === '镜像';
      });
      const box = row.getBoundingClientRect();
      const levels = row.querySelector('.fx-levels');
      const seg = row.querySelector('.seg');
      return {
        row: r(row),
        rowRel: (() => { const s = document.querySelector('.pd-sec').getBoundingClientRect();
                          return {x: +(box.left - s.left).toFixed(1), y: +(box.top - s.top).toFixed(1),
                                  w: +box.width.toFixed(1), h: +box.height.toFixed(1)}; })(),
        item: r(row.querySelector('.fx-item')),
        switchVisible: (() => { const s = row.querySelector('.switch'); return s ? getComputedStyle(s).display !== 'none' : false; })(),
        levels: levels ? {...r(levels), kids: [...levels.children].map(k => r(k))} : null,
        seg: seg ? {...r(seg), kids: [...seg.children].map(k => r(k))} : null,
        sec: r(document.querySelector('.pd-sec')),
      };
    }""")


# ---------------------------------------------------------------- 项 2
def item2(browser, base: str):
    out = {}

    # ---- 1) 现状（浅色）：打开抽屉 → 画面分区
    s = open_visual_drawer(browser, base, 1366, 768, "light")
    pg = s["pg"]
    m = measure_mirror(pg)
    out["current"] = m
    shot(pg, "2-0-drawer-1366-light.png")  # 整页语境
    sec = m["sec"]
    clip = {"x": sec["x"], "y": sec["y"], "width": sec["w"], "height": sec["h"]}
    shot(pg, "2-0-current-1366-light.png", clip)
    row_rel = m["rowRel"]
    annotate(SHOTS / "2-0-current-1366-light.png",
             caption=["现状（v4.75）：镜像行只有开关，右侧档位区空置；「约半数」只在开关 title 里",
                      "同一分区其它三行 = 3 张档位卡（轻/标准/强）→ 镜像行视觉重量断层"],
             boxes=[(row_rel["x"], row_rel["y"], row_rel["w"], row_rel["h"])])
    s["ctx"].close()

    # ---- 2) A 方案（浅色）：镜像行两档位卡，开 = 约半数高亮
    s = open_visual_drawer(browser, base, 1366, 768, "light")
    pg = s["pg"]
    inject(pg, ".pd-sec .fx-levels.mirror-a.narrow { flex: 0 1 300px; }")
    shots = {}
    # 关
    set_mirror_switch(pg, False)
    inject_mirror_a(pg, "off")
    m_off = measure_mirror(pg)
    shots["off"] = shot(pg, "2-a-off-1366-light.png", clip)
    # 开 = 约半数高亮
    set_mirror_switch(pg, True)
    inject_mirror_a(pg, "half")
    m_half = measure_mirror(pg)
    shots["half"] = shot(pg, "2-a-half-1366-light.png", clip)
    annotate(SHOTS / "2-a-half-1366-light.png",
             caption=["A 方案概念：镜像行加两张档位卡「约半数 / 全部」（与变速/放大/调色同款：白底+墨边+14px 勾选圈）",
                      "开 = 约半数高亮；点「全部」= 全部镜像；关 = 两张卡降为次级文字（仍可点击，点卡即开启）"],
             boxes=[(row_rel["x"], row_rel["y"], row_rel["w"], row_rel["h"])])
    # 全部
    inject_mirror_a(pg, "all")
    m_all = measure_mirror(pg)
    shots["all"] = shot(pg, "2-a-all-1366-light.png", clip)
    # 窄版（两张卡各 ~147，与三张卡等宽）
    inject_mirror_a(pg, "half", narrow=True)
    m_narrow = measure_mirror(pg)
    shots["narrow"] = shot(pg, "2-a-half-narrow-1366-light.png", clip)
    out["A"] = {"off": m_off, "half": m_half, "all": m_all, "narrow": m_narrow}
    s["ctx"].close()

    # ---- 3) C 方案（浅色）：三态 seg（关 / 约半数 / 全部）
    s = open_visual_drawer(browser, base, 1366, 768, "light")
    pg = s["pg"]
    inject(pg, MIRROR_C_CSS)
    out["C"] = {}
    for state, fname, cap in (
        ("off", "2-c-off-1366-light.png", "C 方案概念：镜像行改三态 seg「关 / 约半数 / 全部」（去掉开关，选中胶囊墨底反白）"),
        ("half", "2-c-half-1366-light.png", "C「约半数」= 现有语义（随机约 50% 成片镜像）；关 = 全部不镜像；全部 = 每条都镜像"),
        ("all", "2-c-all-1366-light.png", None),
    ):
        set_mirror_switch(pg, state != "off")
        inject_mirror_c(pg, state)
        m_c = measure_mirror(pg)
        out["C"][state] = m_c
        shot(pg, fname, clip)
        if cap:
            annotate(SHOTS / fname, caption=[cap], boxes=[(row_rel["x"], row_rel["y"], row_rel["w"], row_rel["h"])])
    s["ctx"].close()

    # ---- 4) 深色
    s = open_visual_drawer(browser, base, 1366, 768, "dark")
    pg = s["pg"]
    shot(pg, "2-0-current-1366-dark.png", clip)
    inject(pg, ".pd-sec .fx-levels.mirror-a.narrow { flex: 0 1 300px; }")
    set_mirror_switch(pg, True)
    inject_mirror_a(pg, "half")
    shot(pg, "2-a-half-1366-dark.png", clip)
    s["ctx"].close()

    s = open_visual_drawer(browser, base, 1366, 768, "dark")
    pg = s["pg"]
    inject(pg, MIRROR_C_CSS)
    set_mirror_switch(pg, True)
    inject_mirror_c(pg, "all")
    shot(pg, "2-c-all-1366-dark.png", clip)
    s["ctx"].close()

    # ---- 5) 1024 对照
    s = open_visual_drawer(browser, base, 1024, 768, "light")
    pg = s["pg"]
    m1024 = measure_mirror(pg)
    out["1024"] = m1024
    sec = m1024["sec"]
    clip1024 = {"x": sec["x"], "y": sec["y"], "width": sec["w"], "height": sec["h"]}
    inject(pg, ".pd-sec .fx-levels.mirror-a.narrow { flex: 0 1 300px; }")
    set_mirror_switch(pg, True)
    inject_mirror_a(pg, "half")
    shot(pg, "2-a-half-1024-light.png", clip1024)
    s["ctx"].close()

    s = open_visual_drawer(browser, base, 1024, 768, "light")
    pg = s["pg"]
    inject(pg, MIRROR_C_CSS)
    set_mirror_switch(pg, True)
    inject_mirror_c(pg, "all")
    shot(pg, "2-c-all-1024-light.png", clip1024)
    s["ctx"].close()

    # ---- 6) 对比图
    stack([("现状：镜像行只有开关（右侧档位区空置）", SHOTS / "2-0-current-1366-light.png"),
           ("A：两张档位卡「约半数 / 全部」——开 = 约半数高亮", SHOTS / "2-a-half-1366-light.png"),
           ("C：三态 seg「关 / 约半数 / 全部」", SHOTS / "2-c-half-1366-light.png")],
          SHOTS / "2-compare-1366-light.png")
    MEAS["item2"] = out
    return out


# ---------------------------------------------------------------- 项 3
SWAP_A_CSS = """
/* A：换片方式改单列横排卡——每张一整行：勾选圈 + 图标标题 + 一行说明 + 示意图 */
.swap-compact .swap-cards.swap-h { display: flex; flex-direction: column; gap: var(--s-2); }
.swap-compact .swap-cards.swap-h .swap-card {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) 96px;
  grid-template-areas: "check head dia" "desc desc desc";
  align-items: center; column-gap: 10px; row-gap: 1px;
  padding: 6px 12px; border-radius: var(--r-3);
}
.swap-compact .swap-cards.swap-h .sc-check { position: static; grid-area: check; align-self: center; }
.swap-compact .swap-cards.swap-h .sc-title { grid-area: head; }
.swap-compact .swap-cards.swap-h .sc-desc {
  grid-area: desc; margin: 0; display: block; -webkit-line-clamp: unset;
  font-size: var(--fs-11); line-height: 1.5;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.swap-compact .swap-cards.swap-h .swap-diagram { grid-area: dia; gap: 4px; }
.swap-compact .swap-cards.swap-h .swap-box { height: 20px; font-size: var(--fs-11); }
"""

SWAP_B_CSS = """
/* B（模拟）：两栏断点 1200 → 1400——1201–1400 时任务页单列（配置列改用整行，换片卡可得 ~300 宽） */
@media (min-width: 1201px) and (max-width: 1400px) {
  .workspace { grid-template-columns: minmax(0, 1fr); }
  .config-col { position: static; max-height: none; overflow: visible; }
  .task-side-panel { min-height: 320px; }
  .content-body { padding: 4px 16px 16px; }
}
"""


def measure_swap(pg) -> dict:
    return pg.evaluate("""() => {
      const r = (el) => { const b = el.getBoundingClientRect(); return {x:+b.x.toFixed(1), y:+b.y.toFixed(1), w:+b.width.toFixed(1), h:+b.height.toFixed(1)}; };
      const panel = document.querySelectorAll('.config-col > .panel')[1];
      const cards = [...document.querySelectorAll('.swap-card')];
      const cc = document.querySelector('.config-col');
      return {
        vw: innerWidth, vh: innerHeight,
        wsCols: getComputedStyle(document.querySelector('.workspace')).gridTemplateColumns,
        configCol: {...r(cc), scrollH: cc.scrollHeight, clientH: cc.clientHeight, overflowY: getComputedStyle(cc).overflowY},
        swapPanel: r(panel),
        sidebar: r(document.querySelector('.task-side-panel')),
        cards: cards.map(el => {
          const d = el.querySelector('.sc-desc'); const cs = getComputedStyle(d); const db = d.getBoundingClientRect();
          return {...r(el), descW:+db.width.toFixed(1), descH:+db.height.toFixed(1), descScrollH:d.scrollHeight,
                  descClamp: cs.webkitLineClamp, descLineHeight: cs.lineHeight,
                  title: el.querySelector('.sc-title').textContent.trim()};
        }),
      };
    }""")


def item3(browser, base: str):
    out = {}
    clip_sel = ".config-col > .panel:nth-child(2)"

    def run(width, theme, mode, tag):
        ctx, pg = open_task(browser, base, width, 768, theme)
        select_framework(pg, 4)
        if mode == "current":
            pass
        elif mode == "a":
            inject(pg, SWAP_A_CSS)
            pg.evaluate("() => document.querySelector('.swap-cards').classList.add('swap-h')")
            pg.wait_for_timeout(300)
        elif mode == "b":
            inject(pg, SWAP_B_CSS)
            pg.wait_for_timeout(400)
        elif mode == "b2":
            inject(pg, SWAP_B_CSS + SWAP_A_CSS)
            pg.evaluate("() => document.querySelector('.swap-cards').classList.add('swap-h')")
            pg.wait_for_timeout(400)
        m = measure_swap(pg)
        full = shot(pg, f"3-{tag}-{width}-{theme}.png")
        clip = shot(pg, f"3-{tag}-{width}-{theme}-clip.png", clip_of(pg, clip_sel, 8))
        ctx.close()
        return m, full, clip

    # 1300 light：现状
    m0, f0, c0 = run(1300, "light", "current", "0-current")
    out["current_1300"] = m0
    sec = m0["swapPanel"]
    annotate(SHOTS / "3-0-current-1300-light.png",
             caption=[f"现状（1300×768，1201–1400 区间）：配置列 {m0['configCol']['w']:.0f}，换片方式三卡各 {m0['cards'][0]['w']:.0f} 宽",
                      "11px 说明完整需 4 行（66px），卡内被 -webkit-line-clamp:2 截到 2 行（33px）→ 每张卡丢一半文案"],
             boxes=[(c["x"], c["y"], c["w"], c["h"]) for c in m0["cards"]])

    # 1300 light：A 单列横排卡
    mA, fA, cA = run(1300, "light", "a", "a")
    out["A_1300"] = mA
    annotate(SHOTS / "3-a-1300-light.png",
             caption=["A 方案：换片方式改单列横排卡（每张一整行：勾选圈 + 图标标题 + 一行说明 + 示意图）",
                      f"说明 1 行完整可读（4 行→1 行）；代价 = 换片方式面板 {m0['swapPanel']['h']:.0f}→{mA['swapPanel']['h']:.0f}px（+{mA['swapPanel']['h'] - m0['swapPanel']['h']:.0f}），config-col 溢出 {m0['configCol']['scrollH'] - m0['configCol']['clientH']}→{mA['configCol']['scrollH'] - mA['configCol']['clientH']}px"])

    # 1300 light：B 断点提到 1400（单列）
    mB, fB, cB = run(1300, "light", "b", "b")
    out["B_1300"] = mB
    annotate(SHOTS / "3-b-1300-light.png",
             caption=[f"B（模拟）：两栏断点 1200→1400 后，1300 变单列；配置列 {mB['configCol']['w']:.0f}，三卡各 {mB['cards'][0]['w']:.0f} 宽",
                      f"代价：队列面板从 y≈{out['current_1300']['sidebar']['y']:.0f} 掉到 y≈{mB['sidebar']['y']:.0f}（首屏外），且正文页整体变长"],
             boxes=[(c["x"], c["y"], c["w"], c["h"]) for c in mB["cards"]])

    # 1300 light：B2（单列 + 横排卡，等价 A 放大到整行）
    mB2, fB2, cB2 = run(1300, "light", "b2", "b2")
    out["B2_1300"] = mB2

    # 1300 dark：现状 / A / B
    md, fd, cd = run(1300, "dark", "current", "0-current")
    mad, fad, cad = run(1300, "dark", "a", "a")
    mbd, fbd, cbd = run(1300, "dark", "b", "b")

    # 1024 对照（单列，三卡已很宽）
    m1024, f1024, c1024 = run(1024, "light", "current", "0-current")
    out["current_1024"] = m1024
    annotate(SHOTS / "3-0-current-1024-light.png",
             caption=[f"1024 对照：任务页单列，配置列 {m1024['configCol']['w']:.0f}，三卡各 {m1024['cards'][0]['w']:.0f} 宽；三张卡说明都压进 2 行（第 2 张仍需 3 行 50px → 轻微截断）",
                      "→ 1024 单列已比 1300 宽松：1300 的问题来自 1201–1400 的 430 配置列（三卡 121 宽、说明需 4 行只显 2 行）"],
             boxes=[(c["x"], c["y"], c["w"], c["h"]) for c in m1024["cards"]])

    stack([("现状 1300：三卡各 121 宽，说明被 clamp 到 2 行（丢一半）", SHOTS / "3-0-current-1300-light-clip.png"),
           ("A：单列横排卡（每张一整行）", SHOTS / "3-a-1300-light-clip.png"),
           ("B（模拟）：1300 单列 + 三卡各 ~300 宽", SHOTS / "3-b-1300-light-clip.png"),
           ("B2（模拟）：1300 单列 + 横排卡（≈A 放大到整行）", SHOTS / "3-b2-1300-light-clip.png")],
          SHOTS / "3-compare-1300-light.png")
    MEAS["item3"] = out
    return out


# ---------------------------------------------------------------- 项 4
RATIO_SEG_CSS = """
/* B：成片尺寸比例卡 → 一行 seg（3 个胶囊，保留多选语义的视觉压缩版） */
.ratio-cards { display: none !important; }
.ratio-seg { margin-top: 2px; }
.ratio-seg button { min-width: 78px; justify-content: center; }
"""

FW_CAP_CSS = """
/* C：框架列表内部限高滚动（面板高度不再随框架数增长） */
.config-col .fw-list-cap { max-height: 128px; overflow-y: auto; overscroll-behavior: contain; padding-right: 2px; }
.config-col .fw-list-cap .fw-row + .fw-row { margin-top: var(--s-2); }
"""


def add_frameworks(base: str, names):
    for name in names:
        req = urllib.request.Request(
            base + "/api/frameworks",
            data=json.dumps({"name": name, "note": ""}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req) as r:
            json.loads(r.read())


def measure_first_step(pg) -> dict:
    return pg.evaluate("""() => {
      const r = (el) => { const b = el.getBoundingClientRect(); return {x:+b.x.toFixed(1), y:+b.y.toFixed(1), w:+b.width.toFixed(1), h:+b.height.toFixed(1)}; };
      const cc = document.querySelector('.config-col');
      const ratio = document.querySelector('.ratio-cards');
      const ratioSeg = document.querySelector('.ratio-seg');
      const panels = [...document.querySelectorAll('.config-col > .panel')];
      const side = document.querySelector('.task-side-panel');
      return {
        vw: innerWidth, vh: innerHeight,
        fwCount: document.querySelectorAll('.fw-row').length,
        cc: {...r(cc), clientH: cc.clientHeight, scrollH: cc.scrollHeight,
             overflow: cc.scrollHeight - cc.clientHeight, scrollTop: cc.scrollTop},
        docScrollH: document.scrollingElement.scrollHeight,
        panels: panels.map(el => ({...r(el), title: (el.querySelector('.panel-title') || {}).textContent || ''})),
        ratio: ratio ? {...r(ratio), bottom: +(ratio.getBoundingClientRect().bottom).toFixed(1)} : null,
        ratioSeg: ratioSeg ? r(ratioSeg) : null,
        sidebar: side ? r(side) : null,
      };
    }""")


def inject_ratio_seg(pg):
    pg.evaluate("""() => {
      const cards = document.querySelector('.ratio-cards');
      if (!cards) throw new Error('ratio-cards not found');
      const seg = document.createElement('span');
      seg.className = 'seg ratio-seg';
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', '成片尺寸');
      const mk = (ratio, label, on) => `<button type="button" class="${on ? 'on' : ''}" aria-pressed="${on}" title="${label}">${ratio}</button>`;
      seg.innerHTML = mk('9:16', '竖屏', true) + mk('16:9', '横屏', false) + mk('1:1', '方图', false);
      cards.parentNode.insertBefore(seg, cards.nextSibling);
    }""")
    pg.wait_for_timeout(300)


def inject_fw_cap(pg):
    pg.evaluate("""() => {
      const body = document.querySelector('.config-col > .panel .panel-body');
      const rows = [...body.querySelectorAll(':scope > .fw-row')];
      if (!rows.length) throw new Error('no fw rows');
      const wrap = document.createElement('div');
      wrap.className = 'fw-list-cap';
      rows[0].before(wrap);
      rows.forEach(r => wrap.appendChild(r));
    }""")
    pg.wait_for_timeout(300)


def item4(browser, base: str):
    out = {}
    ctx, pg = open_task(browser, base, 1366, 768, "light")

    def regrab():
        goto(pg, base, "task")
        select_framework(pg, 4)

    # ---- 1) 现状：种子 1 框架
    select_framework(pg, 4)
    m1 = measure_first_step(pg)
    out["current_1fw"] = m1
    shot(pg, "4-0-current-1366-light.png")
    annotate(SHOTS / "4-0-current-1366-light.png",
             caption=[f"现状（1366×768，演示库 1 个框架）：config-col 内容 {m1['cc']['scrollH']} / 可视 {m1['cc']['clientH']} → 仅溢出 {m1['cc']['overflow']}px",
                      "v4.67 删掉第一步页头摘要条后，「约 0.1 屏滚动」在 1366×768 且单框架时基本已消失"])

    # ---- 1b) B on 1 框架（演示种子状态）：溢出 3→0，可零滚动
    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, RATIO_SEG_CSS)
    inject_ratio_seg(pg)
    mB1 = measure_first_step(pg)
    out["B_1fw"] = mB1
    shot(pg, "4-b-1366-light-1fw.png")
    annotate(SHOTS / "4-b-1366-light-1fw.png",
             caption=[f"B 方案（比例卡 → 一行 seg，1 个框架）：成片尺寸面板 {m1['panels'][2]['h']:.0f}→{mB1['panels'][2]['h']:.0f}px，config-col 溢出 {m1['cc']['overflow']}→{mB1['cc']['overflow']}px → 首屏零滚动",
                      "但仅限溢出 ≤18px 的状态；2 个框架及真实库 6 框架仍不够（见 4-b-1366-light-2fw.png）"])

    # ---- 2) +1 框架 = 2 个框架（约 0.1 屏滚动的典型状态）
    add_frameworks(base, ["样张框架 02"])
    regrab()
    m2 = measure_first_step(pg)
    out["current_2fw"] = m2
    shot(pg, "4-0-current-1366-light-2fw.png")
    panels = m2["panels"]
    annotate(SHOTS / "4-0-current-1366-light-2fw.png",
             caption=[f"现状（2 个框架）：config-col 内容 {m2['cc']['scrollH']} / 可视 {m2['cc']['clientH']} → 需滚 {m2['cc']['overflow']}px（≈{m2['cc']['overflow'] / m2['vh'] * 100:.1f}% 屏 ≈「0.1 屏」）",
                      "成片尺寸面板只露标题与比例卡顶边（滚动前看不到完整比例卡）"],
             boxes=[(m2["ratio"]["x"], m2["ratio"]["y"] - 57, m2["ratio"]["w"], m2["ratio"]["h"] + 57)])
    pg.evaluate("() => { const cc = document.querySelector('.config-col'); cc.scrollTop = cc.scrollHeight; }")
    pg.wait_for_timeout(400)
    m2b = measure_first_step(pg)
    out["current_2fw_scrolled"] = m2b
    shot(pg, "4-0-current-1366-light-2fw-scrolled.png")
    annotate(SHOTS / "4-0-current-1366-light-2fw-scrolled.png",
             caption=[f"同一状态向下滚到底（scrollTop {m2b['cc']['scrollTop']}px）：成片尺寸比例卡才完整露出",
                      "滚动条 6px 半隐藏（v4.70/4.71），不滚动时看不见 → 用户容易以为下面没有内容"])

    # ---- 3) B 方案：比例卡改一行 seg（2 框架）
    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, RATIO_SEG_CSS)
    inject_ratio_seg(pg)
    mB = measure_first_step(pg)
    out["B_2fw"] = mB
    shot(pg, "4-b-1366-light-2fw.png")
    saved_b = m2['cc']['overflow'] - mB['cc']['overflow']
    annotate(SHOTS / "4-b-1366-light-2fw.png",
             caption=[f"B 方案（比例卡 → 一行 seg）：成片尺寸面板 {m2['panels'][2]['h']:.0f}→{mB['panels'][2]['h']:.0f}px，config-col 溢出 {m2['cc']['overflow']}→{mB['cc']['overflow']}px（省 {saved_b}px）",
                      f"只在溢出 ≤{saved_b}px 时归零；2 个框架（≈0.1 屏）仍差 {mB['cc']['overflow']}px → B 单独不够"])
    pg.evaluate("() => { const cc = document.querySelector('.config-col'); cc.scrollTop = cc.scrollHeight; }")
    pg.wait_for_timeout(350)
    shot(pg, "4-b-1366-light-2fw-scrolled.png")

    # ---- 4) 再加 4 个框架 = 6 个（真实库当前 6 个框架）
    add_frameworks(base, ["样张框架 03", "样张框架 04", "样张框架 05", "样张框架 06"])
    goto(pg, base, "task")
    select_framework(pg, 4)
    m6 = measure_first_step(pg)
    out["current_6fw"] = m6
    shot(pg, "4-0-current-1366-light-6fw.png")
    annotate(SHOTS / "4-0-current-1366-light-6fw.png",
             caption=[f"现状（6 个框架 = 真实 library.db 当前框架数）：config-col 内容 {m6['cc']['scrollH']} / 可视 {m6['cc']['clientH']} → 需滚 {m6['cc']['overflow']}px（≈{m6['cc']['overflow'] / m6['vh'] * 100:.0f}% 屏，远大于「0.1 屏」）",
                      "框架每多一个 ≈ +68px；成片尺寸被推到首屏外 → 项 4 的根因是框架列表无上限"])

    # ---- 5) C 方案：框架列表限高滚动（6 框架）
    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, FW_CAP_CSS)
    inject_fw_cap(pg)
    mC = measure_first_step(pg)
    out["C_6fw"] = mC
    shot(pg, "4-c-1366-light-6fw.png")
    cap = pg.locator(".fw-list-cap").bounding_box()
    annotate(SHOTS / "4-c-1366-light-6fw.png",
             caption=[f"C 方案（框架列表限高 128px 内部滚动，比例卡保留）：config-col 溢出 {m6['cc']['overflow']}→{mC['cc']['overflow']}px（省 {m6['cc']['overflow'] - mC['cc']['overflow']}px）",
                      f"面板高度从此与框架数无关；比例卡仍差 {mC['cc']['overflow']}px 未进首屏 → C 是「封顶」不是「零滚动」"],
             boxes=[(cap["x"], cap["y"], cap["width"], cap["height"])])
    shot(pg, "4-c-1366-light-6fw-clip.png", clip_of(pg, ".config-col > .panel:first-child", 8))
    # C 证据：把列表内部滚下去 → 看到后面的框架 + 滚动条显形（html.is-scrolling）
    pg.evaluate("() => { const el = document.querySelector('.fw-list-cap'); el.scrollTop = 140; }")
    pg.wait_for_timeout(350)
    shot(pg, "4-c-1366-light-6fw-list-scrolled.png")
    annotate(SHOTS / "4-c-1366-light-6fw-list-scrolled.png",
             caption=["C 证据：列表内部滚动（滚到第 3 行以下；6 个框架都在，只是列表限高 128px）",
                      "滚动条按 v4.70 半隐藏，只在滚动时显形 → 需要一条「还有更多」的可见提示（顶部渐隐 / 计数）"])

    # ---- 5b) C 极简变体：限高 1 行（60px）→ 首屏零滚动（代价：一次只看 1 个框架）
    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, FW_CAP_CSS.replace("128px", "60px"))
    inject_fw_cap(pg)
    mC1 = measure_first_step(pg)
    out["C1_6fw"] = mC1
    shot(pg, "4-c-min-1366-light-6fw.png")
    annotate(SHOTS / "4-c-min-1366-light-6fw.png",
             caption=[f"C 极简变体（框架列表限高 60px = 1 行，内部滚动）：config-col 溢出 {m6['cc']['overflow']}→{mC1['cc']['overflow']}px ≈ 零滚动",
                      "首屏三块全见（比例卡完整）；代价 = 框架列表一次只看 1 个，选框架需滚动"])

    # ---- 6) C + B 组合（6 框架）
    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, FW_CAP_CSS + RATIO_SEG_CSS)
    inject_fw_cap(pg)
    inject_ratio_seg(pg)
    mCB = measure_first_step(pg)
    out["CB_6fw"] = mCB
    shot(pg, "4-cb-1366-light-6fw.png")
    annotate(SHOTS / "4-cb-1366-light-6fw.png",
             caption=[f"C+B 组合（框架限高 128px + 比例卡改 seg）：溢出 {m6['cc']['overflow']}→{mCB['cc']['overflow']}px",
                      "仍非零滚动；要真正零滚动需把框架列表限到 1 行（60px）——见 4-c-min-1366-light-6fw.png"])

    # ---- 7) 深色（6 框架）
    ctx.close()
    ctx, pg = open_task(browser, base, 1366, 768, "dark")
    goto(pg, base, "task")
    select_framework(pg, 4)
    shot(pg, "4-0-current-1366-dark.png")

    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, RATIO_SEG_CSS)
    inject_ratio_seg(pg)
    shot(pg, "4-b-1366-dark.png")

    goto(pg, base, "task")
    select_framework(pg, 4)
    inject(pg, FW_CAP_CSS)
    inject_fw_cap(pg)
    shot(pg, "4-c-1366-dark.png")
    ctx.close()

    # ---- 8) 对比图
    stack([("现状：1 框架 → 溢出 3px（v4.67 后已基本消失）", SHOTS / "4-0-current-1366-light.png"),
           ("现状：2 框架 → 溢出 71px ≈ 0.1 屏（比例卡只露顶边）", SHOTS / "4-0-current-1366-light-2fw.png"),
           ("B：比例卡改一行 seg → 省 21px，仍差 ~50px", SHOTS / "4-b-1366-light-2fw.png"),
           ("现状：6 框架（真实库）→ 溢出 343px ≈ 0.45 屏", SHOTS / "4-0-current-1366-light-6fw.png"),
           ("C：框架列表限高 128px 内部滚动 → 溢出 343→71px", SHOTS / "4-c-1366-light-6fw.png"),
           ("C 极简：列表限高 60px（1 行）→ 溢出 343→3px（首屏零滚动）", SHOTS / "4-c-min-1366-light-6fw.png")],
          SHOTS / "4-compare-1366-light.png", max_width=1500)
    MEAS["item4"] = out
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default="2,3,4")
    args = ap.parse_args()
    items = [s.strip() for s in args.items.split(",") if s.strip()]

    proc, base = start_server()
    print("base", base)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                if "2" in items:
                    print("\n===== item 2 =====")
                    item2(browser, base)
                if "3" in items:
                    print("\n===== item 3 =====")
                    item3(browser, base)
                if "4" in items:
                    print("\n===== item 4 =====")
                    item4(browser, base)
            finally:
                browser.close()
    finally:
        proc.kill()
        print("server killed")
    Path("/tmp/measure_234.json").write_text(json.dumps(MEAS, ensure_ascii=False, indent=1), encoding="utf-8")
    print("measure -> /tmp/measure_234.json")


if __name__ == "__main__":
    main()
