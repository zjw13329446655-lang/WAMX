"""6 项待定样张 · 项 1（抽屉控件统一档位卡）+ 项 6（效果面板全部关闭 + 数值无障碍）。

做法：临时实例（种子数据）+ 真实页面 + 只注入 CSS / 保守 DOM（不碰生产代码）。
产出截图：work/mockups/2026-12-11-最后6项/shots/1-*.png、6-*.png
用法：.venv/bin/python work/mockups/2026-12-11-最后6项/make_1_6.py
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _common import (  # noqa: E402
    start_server, new_ctx, goto, select_framework, open_drawer,
    open_pack_section, shot, inject,
)

from playwright.sync_api import sync_playwright  # noqa: E402

VISUAL = '.pd-sec[aria-label="画面"]'
PACKAGE = '.pd-sec[aria-label="包装"]'

# ============================================================================
# 项 1 · A 方案 CSS：填充 / 封面 → 档位卡（对齐 .fx-level 语言）
#   - 组：flex、6px 间距、最大宽 436（右缘对齐「效果」档位卡组）
#   - 卡：36 高、白底 + 1px line-1 + r-2；选中墨边 + accent 淡底 + inset 墨边 + 14px 勾选圈
#   - 隐藏 .seg 的滑动黑胶囊（.seg-pill 由 app.js initSegs 注入）
# ============================================================================
A_SEG_CSS = r"""
.pd-sec[aria-label="画面"] .seg {
  display: flex; flex: 1 1 auto; max-width: 436px;
  gap: 6px; padding: 0; background: transparent; border: none; border-radius: 0;
}
.pd-sec[aria-label="画面"] .seg .seg-pill { display: none; }
.pd-sec[aria-label="画面"] .seg button {
  position: relative; flex: 1 1 0; min-width: 0; height: 36px; padding: 0 var(--s-3);
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--bg-1); border: 1px solid var(--line-1); border-radius: var(--r-2);
  color: var(--text-1); font: var(--fs-13)/1 var(--font-ui);
  transition: border-color var(--t-fast), background var(--t-fast),
              box-shadow var(--t-fast), transform var(--t-fast);
}
.pd-sec[aria-label="画面"] .seg button:hover:not(.on) {
  border-color: var(--line-3); background: var(--bg-3);
  transform: translateY(-1px); box-shadow: var(--sh-1); color: var(--text-1);
}
.pd-sec[aria-label="画面"] .seg button:active { transform: scale(.97); }
.pd-sec[aria-label="画面"] .seg button.on {
  border-color: var(--text-1); background: var(--accent-bg);
  box-shadow: inset 0 0 0 1px var(--text-1); color: var(--text-1);
}
/* 勾选圈：14px 墨底 + 反色勾（状态双编码，不只靠颜色） */
.pd-sec[aria-label="画面"] .seg button.on::after {
  content: "✓"; position: absolute; right: var(--s-2); top: 50%; margin-top: -7px;
  width: 14px; height: 14px; border-radius: 50%;
  background: var(--text-1); color: var(--bg-1);
  font: 700 9px/14px var(--font-ui); text-align: center;
}
"""

# A 方案（包装 / 音频）：片尾时长与 BGM 音量已是档位卡，只需把卡组宽度统一到 436
A_LEVELS_CSS = r"""
.pd-sec[aria-label="包装"] .fx-levels,
.pd-sec[aria-label="音频 BGM"] .fx-levels { flex: 1 1 auto; max-width: 436px; }
"""

# ============================================================================
# 项 1 · B 方案 CSS：效果档位卡 / 片尾时长 / BGM 音量 全部退回 .seg
#   seg 语言 = 淡底胶囊轨道 + 3px 内边距 + 26 高药丸按钮（选中墨底反白）
# ============================================================================
B_SEG_CSS = r"""
.pack-drawer .fx-levels {
  display: inline-flex; flex: 0 0 auto; gap: 3px;
  padding: 3px; background: var(--accent-bg); border: 1px solid var(--line-1);
  border-radius: var(--r-pill); max-width: none;
}
.pack-drawer .fx-levels.pd-levels { flex: 0 0 auto; max-width: none; }
.pack-drawer .fx-level {
  flex: 0 0 auto; height: 26px; padding: 0 15px;
  border: none; border-radius: var(--r-pill); background: transparent;
  color: var(--text-1); font: 400 var(--fs-12)/1 var(--font-ui);
  box-shadow: none; transform: none;
}
.pack-drawer .fx-level:hover:not(.on) {
  border: none; background: transparent; color: var(--text-1);
  transform: none; box-shadow: none;
}
.pack-drawer .fx-level:active { transform: none; }
.pack-drawer .fx-level.on {
  background: var(--btn-black); color: var(--on-black);
  border: none; box-shadow: none; font-weight: 500;
}
.pack-drawer .fx-level .lv-check { display: none; }
.pack-drawer .fx-levels.off .fx-level { color: var(--text-2); }
"""

# ============================================================================
# 项 6 · A 方案：效果面板标题右侧「全部关闭」文字链（.btn-sm.btn-ghost）
#   点击 = 四个开关全关；全关后按钮禁用（灰态），title 说明当前无效果。
#   注意：只在页面注入 DOM，Vue 状态仍由真实开关点击驱动。
# ============================================================================
ALLOFF_JS = """
() => {
  const sec = document.querySelector('.pd-sec[aria-label="画面"]');
  if (!sec) return 'no-sec';
  if (sec.querySelector('.fx-alloff')) return 'already';
  const head = sec.querySelector('.pd-sec-head');
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'btn btn-sm btn-ghost fx-alloff';
  btn.textContent = '全部关闭';
  btn.style.marginLeft = 'auto';
  btn.style.alignSelf = 'center';
  const TON = '关闭全部效果（变速 / 镜像 / 放大 / 调色）';
  const TOFF = '当前没有开启的效果';
  const sync = () => {
    const anyOn = [...sec.querySelectorAll('.fx-list .fx-item input[type=checkbox]')].some(i => i.checked);
    btn.disabled = !anyOn;
    btn.title = anyOn ? TON : TOFF;
  };
  btn.addEventListener('click', () => {
    sec.querySelectorAll('.fx-list .fx-item input[type=checkbox]').forEach(i => { if (i.checked) i.click(); });
    setTimeout(sync, 80);
  });
  head.appendChild(btn);
  sync();
  return 'ok';
}
"""

# 项 6 · A 的备选形态：「文字链」版本（.link-btn 下划线文字，不用描边胶囊）
ALLCLOSE_LINK_JS = """
() => {
  const sec = document.querySelector('.pd-sec[aria-label="画面"]');
  if (!sec) return 'no-sec';
  const head = sec.querySelector('.pd-sec-head');
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'link-btn fx-alloff-link';
  b.textContent = '全部关闭';
  b.title = '关闭全部效果（变速 / 镜像 / 放大 / 调色）';
  b.style.marginLeft = 'auto';
  b.style.alignSelf = 'center';
  b.style.fontSize = 'var(--fs-12)';
  b.addEventListener('click', () => {
    sec.querySelectorAll('.fx-list .fx-item input[type=checkbox]').forEach(i => { if (i.checked) i.click(); });
  });
  head.appendChild(b);
  return 'ok';
}
"""

TURN_ON_EFFECTS_JS = """
() => {
  const own = [...document.querySelectorAll('.pd-sec[aria-label="画面"] .fx-list .fx-item input[type=checkbox]')]
    .filter(i => i.getAttribute('aria-label') !== '背景音乐');
  own.forEach(i => { if (!i.checked) i.click(); });
  return own.length;
}
"""

CHECK_STATE_JS = """
() => {
  const sec = document.querySelector('.pd-sec[aria-label="画面"]');
  const btn = sec && sec.querySelector('.fx-alloff');
  return {
    btn: !!btn,
    disabled: btn ? btn.disabled : null,
    title: btn ? btn.title : null,
    on: [...(sec ? sec.querySelectorAll('.fx-list .fx-item input[type=checkbox]') : [])].map(i => i.checked),
    state: sec ? sec.querySelector('.pd-sec-state').textContent.trim() : null,
  };
}
"""

# 项 6 · B 示意：把 v4.68 删掉的数值小字重新显形（说明 B 的代价）
B_SMALL_CSS = r"""
.pd-sec[aria-label="画面"] .fx-row::after {
  font: var(--fs-11)/1.4 var(--font-ui); color: var(--text-2);
  white-space: nowrap; margin-left: var(--s-2);
}
.pd-sec[aria-label="画面"] .fx-list .fx-row:nth-child(1)::after { content: "±2 / ±4 / ±6%（音画同步）"; }
.pd-sec[aria-label="画面"] .fx-list .fx-row:nth-child(2)::after { content: "约半数成片水平镜像"; }
.pd-sec[aria-label="画面"] .fx-list .fx-row:nth-child(3)::after { content: "中心裁 1 / 1.5 / 3%"; }
.pd-sec[aria-label="画面"] .fx-list .fx-row:nth-child(4)::after { content: "饱和 0–4 / 0–8 / 0–15% · 色相 ±1 / ±2 / ±4°"; }
"""

INVENTORY_JS = """
() => {
  const secs = [...document.querySelectorAll('.pack-drawer .pd-sec')];
  return secs.map(s => ({
    sec: s.getAttribute('aria-label'),
    segs: [...s.querySelectorAll('.seg')].map(x => ({
      aria: x.getAttribute('aria-label'),
      labels: [...x.querySelectorAll('button')].map(b => b.textContent.trim()),
    })),
    levels: [...s.querySelectorAll('.fx-levels')].map(x => ({
      aria: x.getAttribute('aria-label'),
      labels: [...x.querySelectorAll('.fx-level')].map(b => b.textContent.trim()),
    })),
  }));
}
"""


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def union_clip(pg, selectors, pad: int = 10):
    boxes = []
    for s in selectors:
        b = pg.locator(s).first.bounding_box()
        if b:
            boxes.append(b)
    x0 = min(b["x"] for b in boxes) - pad
    y0 = min(b["y"] for b in boxes) - pad
    x1 = max(b["x"] + b["width"] for b in boxes) + pad
    y1 = max(b["y"] + b["height"] for b in boxes) + pad
    return {"x": max(0, x0), "y": max(0, y0), "width": x1 - x0, "height": y1 - y0}


def clip_of_section(pg, sel, pad: int = 12):
    b = pg.locator(sel).first.bounding_box()
    return {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad),
            "width": b["width"] + pad * 2, "height": b["height"] + pad * 2}


def open_visual(pg, base):
    goto(pg, base, "task")
    select_framework(pg, 4)
    open_drawer(pg)
    open_pack_section(pg, "visual")


def open_package(pg, base):
    goto(pg, base, "task")
    select_framework(pg, 4)
    open_drawer(pg)
    open_pack_section(pg, "package")


def fx_clip(pg):
    return union_clip(pg, [VISUAL + " .pd-sec-head", VISUAL + " .fx-list"], pad=12)


def inventory(browser, base):
    """把抽屉 5 分区的控件清单打印出来（写 notes 用）。"""
    data = {}
    ctx = new_ctx(browser, 1366, 768, "light")
    pg = ctx.new_page()
    goto(pg, base, "task")
    select_framework(pg, 4)
    open_drawer(pg)
    for key in ["spec", "visual", "audio", "subtitle", "package"]:
        open_pack_section(pg, key)
        data[key] = pg.evaluate(INVENTORY_JS)
    ctx.close()
    import json
    print(json.dumps(data, ensure_ascii=False, indent=1))


def layout(pg, label):
    """量档位卡/seg 宽度 + 是否横向滚动（做 notes 数据）。"""
    d = pg.evaluate("""() => {
      const sec = document.querySelector('.pd-sec[aria-label="画面"]');
      const pkg = document.querySelector('.pd-sec[aria-label="包装"]');
      const w = els => [...els].map(b => Math.round(b.getBoundingClientRect().width));
      const right = els => { const a = [...els]; return a.length ? Math.round(a[0].getBoundingClientRect().right) : null; };
      return {
        hscroll: document.documentElement.scrollWidth > document.documentElement.clientWidth,
        fx: sec ? w(sec.querySelectorAll('.fx-row .fx-level')) : null,
        fxRight: sec ? right(sec.querySelectorAll('.fx-row .fx-level')) : null,
        segCards: sec ? w(sec.querySelectorAll('.seg button')) : null,
        segRight: sec ? right(sec.querySelectorAll('.seg button')) : null,
        lvCards: pkg ? w(pkg.querySelectorAll('.pd-levels .fx-level')) : null,
        lvRight: pkg ? right(pkg.querySelectorAll('.pd-levels .fx-level')) : null,
      };
    }""")
    print(f"[layout] {label}: {d}")


# ---------------------------------------------------------------------------
# 项 1 截图
# ---------------------------------------------------------------------------
def shots_item1(light_ctx, dark_ctx, ctx1024, base):
    # ---- 1366 浅色：现状 ----
    pg = light_ctx.new_page()
    open_visual(pg, base)
    shot(pg, "1a-now-visual-1366-light.png", clip_of_section(pg, VISUAL))
    # 项 6 现状同时截（同一个默认状态）
    shot(pg, "6a-now-fx-1366-light.png", fx_clip(pg))
    # ---- A 方案：画面区 ----
    inject(pg, A_SEG_CSS)
    layout(pg, "A 画面 1366 light")
    shot(pg, "1c-A-visual-1366-light.png", clip_of_section(pg, VISUAL))
    shot(pg, "1i-A-drawer-full-1366-light.png")
    pg.close()

    pg = light_ctx.new_page()
    open_package(pg, base)
    shot(pg, "1b-now-package-1366-light.png", clip_of_section(pg, PACKAGE))
    inject(pg, A_LEVELS_CSS)
    layout(pg, "A 包装 1366 light")
    shot(pg, "1d-A-package-1366-light.png", clip_of_section(pg, PACKAGE))
    pg.close()

    # ---- B 方案：效果四行退回 seg ----
    pg = light_ctx.new_page()
    open_visual(pg, base)
    inject(pg, B_SEG_CSS)
    shot(pg, "1e-B-visual-1366-light.png", clip_of_section(pg, VISUAL))
    pg.close()

    pg = light_ctx.new_page()
    open_package(pg, base)
    inject(pg, B_SEG_CSS)
    shot(pg, "1f-B-package-1366-light.png", clip_of_section(pg, PACKAGE))
    pg.close()

    # ---- 1024 浅色：A ----
    pg = ctx1024.new_page()
    open_visual(pg, base)
    inject(pg, A_SEG_CSS)
    shot(pg, "1g-A-visual-1024-light.png", clip_of_section(pg, VISUAL))
    pg.close()
    pg = ctx1024.new_page()
    open_package(pg, base)
    inject(pg, A_LEVELS_CSS)
    shot(pg, "1j-A-package-1024-light.png", clip_of_section(pg, PACKAGE))
    pg.close()

    # ---- 1366 深色：A ----
    pg = dark_ctx.new_page()
    open_visual(pg, base)
    inject(pg, A_SEG_CSS)
    shot(pg, "1h-A-visual-1366-dark.png", clip_of_section(pg, VISUAL))
    pg.close()


# ---------------------------------------------------------------------------
# 项 6 截图
# ---------------------------------------------------------------------------
def shots_item6(light_ctx, dark_ctx, ctx1024, base):
    # ---- 1366 浅色：A 按钮 → 全部关闭 ----
    pg = light_ctx.new_page()
    open_visual(pg, base)
    n = pg.evaluate(TURN_ON_EFFECTS_JS)
    print("effects on:", n, pg.evaluate(CHECK_STATE_JS))
    pg.evaluate(ALLOFF_JS)
    print("after inject:", pg.evaluate(CHECK_STATE_JS))
    shot(pg, "6b-A-btn-1366-light.png", fx_clip(pg))
    pg.evaluate("() => document.querySelector('.fx-alloff').click()")
    pg.wait_for_timeout(500)
    print("after all-off:", pg.evaluate(CHECK_STATE_JS))
    shot(pg, "6c-A-allclosed-1366-light.png", fx_clip(pg))
    pg.close()

    # ---- B 示意：数值小字回潮 ----
    pg = light_ctx.new_page()
    open_visual(pg, base)
    pg.evaluate(TURN_ON_EFFECTS_JS)
    inject(pg, B_SMALL_CSS)
    shot(pg, "6f-B-smalltext-1366-light.png", fx_clip(pg))
    pg.close()

    # ---- A 备选形态：文字链（.link-btn） ----
    pg = light_ctx.new_page()
    open_visual(pg, base)
    pg.evaluate(TURN_ON_EFFECTS_JS)
    pg.evaluate(ALLCLOSE_LINK_JS)
    shot(pg, "6g-A-linkbtn-1366-light.png", fx_clip(pg))
    pg.close()

    # ---- 1024：A 按钮态 ----
    pg = ctx1024.new_page()
    open_visual(pg, base)
    pg.evaluate(TURN_ON_EFFECTS_JS)
    pg.evaluate(ALLOFF_JS)
    print("1024:", pg.evaluate(CHECK_STATE_JS))
    shot(pg, "6e-A-btn-1024-light.png", fx_clip(pg))
    pg.close()

    # ---- 深色：A 全部关闭后 ----
    pg = dark_ctx.new_page()
    open_visual(pg, base)
    pg.evaluate(TURN_ON_EFFECTS_JS)
    pg.evaluate(ALLOFF_JS)
    pg.evaluate("() => document.querySelector('.fx-alloff').click()")
    pg.wait_for_timeout(500)
    print("dark all-off:", pg.evaluate(CHECK_STATE_JS))
    shot(pg, "6d-A-allclosed-1366-dark.png", fx_clip(pg))
    pg.close()


def main() -> None:
    proc, base = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            light_ctx = new_ctx(browser, 1366, 768, "light")
            dark_ctx = new_ctx(browser, 1366, 768, "dark")
            ctx1024 = new_ctx(browser, 1024, 768, "light")
            shots_item1(light_ctx, dark_ctx, ctx1024, base)
            shots_item6(light_ctx, dark_ctx, ctx1024, base)
            inventory(browser, base)
            for c in (light_ctx, dark_ctx, ctx1024):
                c.close()
            browser.close()
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
