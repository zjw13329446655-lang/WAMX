"""设计样张 01–06 修复复截 + 自检（Playwright / 完全离线 file://）
运行：.venv/bin/python work/audit/make_fix_shots.py
产出：work/audit/shots/fix/*.png 与 checks.json
"""
import asyncio, json, os, re

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = 'file://' + os.path.join(ROOT, 'design') + '/'
OUT = os.path.join(ROOT, 'work', 'audit', 'shots', 'fix')
os.makedirs(OUT, exist_ok=True)
VIEW = {'width': 1366, 'height': 768}
PAGES = [
    ('01-全局视觉规范.html', '01-global'),
    ('02-框架编辑器.html', '02-fw'),
    ('03-任务面板.html', '03-task'),
    ('04-素材库.html', '04-lib'),
    ('05-品牌标识.html', '05-brand'),
    ('06-启动动画.html', '06-splash'),
]
checks = {}
errors = {}


async def open_page(browser, name, theme):
    ctx = await browser.new_context(viewport=VIEW)
    pg = await ctx.new_page()
    errs = []
    pg.on('pageerror', lambda e: errs.append('PAGEERROR ' + str(e)))
    pg.on('console', lambda m: errs.append('CONSOLE ' + m.text) if m.type == 'error' else None)
    await pg.goto(BASE + name)
    await pg.evaluate("localStorage.setItem('wamx-theme', %s)" % json.dumps(theme))
    await pg.reload()
    await pg.wait_for_timeout(180)
    got = await pg.evaluate("document.documentElement.dataset.theme")
    assert got == theme, f'{name} theme={got} expected {theme}'
    return ctx, pg, errs


async def shot(pg, filename, locator=None, full_page=False):
    path = os.path.join(OUT, filename)
    if locator is not None:
        await locator.scroll_into_view_if_needed()
        await pg.wait_for_timeout(80)
        await locator.screenshot(path=path)
    else:
        await pg.screenshot(path=path, full_page=full_page)
    return path


TOPBAR_JS = """() => {
  const bar = document.querySelector('.topbar') || document.querySelector('.app-top');
  const brand = bar ? (bar.querySelector('.brand') || bar) : null;
  return {
    hasWordmark: !!(bar && bar.querySelector('.wordmark, .wm')),
    hasSub: !!(bar && bar.querySelector('.brand .sub')),
    brandHtml: brand ? brand.innerHTML.trim().slice(0, 160) : null,
  };
}"""

CONTRAST_JS = """() => {
  const parse = c => (c.match(/[\\d.]+/g) || []).map(Number);
  const lin = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const ratio = (fg, bg) => { const a = lum(fg), b = lum(bg); const hi = Math.max(a, b), lo = Math.min(a, b); return (hi + 0.05) / (lo + 0.05); };
  function bgOf(el) {
    // 收集半透明背景层并按 alpha 从底到顶合成到白底上
    const layers = [];
    let p = el, opaque = false;
    while (p) {
      const m = parse(getComputedStyle(p).backgroundColor);
      if (m.length >= 3) {
        const a = m.length > 3 ? m[3] : 1;
        if (a > 0) layers.push([m[0], m[1], m[2], a]);
        if (a >= 0.999) { opaque = true; break; }
      }
      p = p.parentElement;
    }
    let base = [255, 255, 255];
    for (let i = layers.length - 1; i >= 0; i--) {
      const [r, g, b, a] = layers[i];
      base = [r * a + base[0] * (1 - a), g * a + base[1] * (1 - a), b * a + base[2] * (1 - a)];
    }
    return base;
  }
  const out = [];
  document.querySelectorAll('.stage, .stage *').forEach(el => {
    const own = [...el.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim()).map(n => n.textContent.trim()).join('');
    if (!own) return;
    const cs = getComputedStyle(el);
    const fg = parse(cs.color).slice(0, 3);
    const bg = bgOf(el);
    out.push({
      text: own.slice(0, 20), cls: String(el.className).slice(0, 30),
      fontSize: cs.fontSize, color: cs.color, bg: 'rgb(' + bg.map(v => Math.round(v)).join(',') + ')',
      ratio: Math.round(ratio(fg, bg) * 100) / 100,
    });
  });
  return out;
}"""


async def check_modals(pg):
    """Esc 关闭 + 确认类点遮罩不关 + 焦点锁在弹窗内。"""
    out = {}
    # 01
    await pg.evaluate("demoModal()")
    await pg.wait_for_timeout(120)
    out['01_open_focus_in_modal'] = await pg.evaluate(
        "!!document.activeElement.closest('#demoModalBox')")
    await pg.keyboard.press('Escape')
    out['01_esc_closes'] = not await pg.evaluate(
        "document.getElementById('demoModalBox').style.display !== 'none'")
    await pg.evaluate("openConfirm('danger')")
    await pg.wait_for_timeout(120)
    await pg.locator('#confirmDemo').click(position={'x': 8, 'y': 8})
    out['01_confirm_overlay_no_close'] = await pg.evaluate(
        "document.getElementById('confirmDemo').style.display !== 'none'")
    await pg.keyboard.press('Escape')
    out['01_confirm_esc_closes'] = not await pg.evaluate(
        "document.getElementById('confirmDemo').style.display !== 'none'")
    return out


async def check_04_modals(pg):
    out = {}
    await pg.evaluate("openDetail(1)")
    await pg.wait_for_timeout(150)
    out['04_open_focus_in_modal'] = await pg.evaluate(
        "!!document.activeElement.closest('#detailModal')")
    await pg.keyboard.press('Escape')
    out['04_detail_esc_closes'] = not await pg.evaluate(
        "document.getElementById('detailModal').style.display !== 'none'")
    await pg.evaluate("openDetail(1); splitMedia()")
    await pg.wait_for_timeout(150)
    await pg.locator('#confirmModal').click(position={'x': 8, 'y': 8})
    out['04_confirm_overlay_no_close'] = await pg.evaluate(
        "document.getElementById('confirmModal').style.display !== 'none'")
    await pg.keyboard.press('Escape')
    out['04_confirm_esc_closes'] = not await pg.evaluate(
        "document.getElementById('confirmModal').style.display !== 'none'")
    return out


def save_json(name, data):
    with open(os.path.join(OUT, name), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        # ---- 1) 每页浅/深整页 + 顶栏 ----
        for fname, key in PAGES:
            for theme in ('light', 'dark'):
                ctx, pg, errs = await open_page(browser, fname, theme)
                errors[key + '-' + theme] = errs
                if key == '06-splash':
                    await pg.wait_for_timeout(2600)   # 等开屏播完、控制条出现
                await shot(pg, f'{key}-{theme}.png', full_page=True)
                if theme == 'light':
                    bar = pg.locator('.topbar' if key != '06-splash' else '.app-top').first
                    await shot(pg, f'{key}-topbar-light.png', locator=bar)
                    checks[key + '_topbar'] = await pg.evaluate(TOPBAR_JS)
                if key != '06-splash':
                    await pg.wait_for_timeout(700)    # 让骨架屏/加载态结束
                    await shot(pg, f'{key}-{theme}-settled.png', full_page=True)
                await ctx.close()

        # ---- 2) 01 渲染文本无旧色相文案 ----
        ctx, pg, _ = await open_page(browser, '01-全局视觉规范.html', 'light')
        txt = await pg.evaluate("document.body.innerText")
        checks['01_banned_words'] = re.findall(r'[红蓝绿橙紫]|系统色', txt)
        checks['01_text_1821'] = '18.15:1' in txt
        checks['01_four_signals'] = '四重信号' in txt
        checks['01_v23_v24'] = all(k in txt for k in ('换组再出', '设为组', '重新拆条', '标签胶囊中性化'))
        checks['01_title'] = await pg.title()
        for label, filename in (
                ('v2.3 组件', '01-sect12-v23-light.png'),
                ('v2.4 组件', '01-sect13-v24-light.png'),
                ('状态总览表', '01-states-light.png')):
            sec = pg.locator(f'.sect:has(h2:has-text("{label}"))').first
            await shot(pg, filename, locator=sec)
        await pg.evaluate("openConfirm('resplit')")
        await pg.wait_for_timeout(200)
        await shot(pg, '01-resplit-confirm-light.png', locator=pg.locator('#confirmDemo'))
        await pg.keyboard.press('Escape')
        await ctx.close()

        # ---- 3) 02 原生弹窗替换处 ----
        for theme in ('light', 'dark'):
            ctx, pg, _ = await open_page(browser, '02-框架编辑器.html', theme)
            await pg.evaluate("delSlot(1)")
            await pg.wait_for_timeout(200)
            await shot(pg, f'02-confirm-modal-{theme}.png',
                       locator=pg.locator('#confirmModal'))
            checks[f'02_confirm_visible_{theme}'] = await pg.evaluate(
                "document.getElementById('confirmModal').style.display !== 'none'")
            await pg.keyboard.press('Escape')
            await pg.evaluate("renamePrompt(2)")
            await pg.wait_for_timeout(200)
            await shot(pg, f'02-rename-modal-{theme}.png',
                       locator=pg.locator('#renameModal'))
            checks[f'02_rename_visible_{theme}'] = await pg.evaluate(
                "document.getElementById('renameModal').style.display !== 'none'")
            await pg.keyboard.press('Escape')
            await pg.evaluate("pickCand(101);pickCand(102);pickCand(103)")
            await pg.wait_for_timeout(200)
            checks[f'02_multiselect_count_{theme}'] = await pg.evaluate(
                "document.getElementById('candBarCount').textContent")
            checks[f'02_multiselect_visible_{theme}'] = await pg.evaluate(
                "document.getElementById('candBar').classList.contains('show')")
            await shot(pg, f'02-multiselect-bar-{theme}.png',
                       locator=pg.locator('.slot-detail-body'))
            checks[f'02_rule_btn_hidden_by_default_{theme}'] = await pg.evaluate(
                "getComputedStyle(document.getElementById('ruleBtn')).display === 'none'")
            await pg.evaluate("openPicker()")
            await pg.wait_for_timeout(200)
            await shot(pg, f'02-picker-modal-{theme}.png', locator=pg.locator('#picker'))
            await pg.keyboard.press('Escape')
            checks[f'02_picker_esc_closes_{theme}'] = not await pg.evaluate(
                "document.getElementById('picker').style.display !== 'none'")
            await ctx.close()

        # ---- 4) 03 取消任务确认 ----
        for theme in ('light', 'dark'):
            ctx, pg, _ = await open_page(browser, '03-任务面板.html', theme)
            await pg.evaluate("cancelTask(202)")
            await pg.wait_for_timeout(200)
            await shot(pg, f'03-cancel-confirm-{theme}.png',
                       locator=pg.locator('#confirmModal'))
            checks[f'03_confirm_visible_{theme}'] = await pg.evaluate(
                "document.getElementById('confirmModal').style.display !== 'none'")
            checks[f'03_confirm_danger_{theme}'] = await pg.evaluate(
                "document.getElementById('confirmOk').className.includes('btn-danger-solid')")
            await pg.keyboard.press('Escape')
            checks[f'03_fail_bold_{theme}'] = await pg.evaluate(
                "getComputedStyle(document.querySelector('.task-row.fail .t-name .n')).fontWeight")
            await pg.evaluate("setTab('r')")
            await pg.wait_for_timeout(200)
            await shot(pg, f'03-results-{theme}.png', locator=pg.locator('.panel').last)
            await ctx.close()

        # ---- 5) 04 骨架屏加载态 + 页头 + 详情/重新拆条 ----
        for theme in ('light', 'dark'):
            ctx, pg, _ = await open_page(browser, '04-素材库.html', theme)
            await pg.evaluate("reload()")
            await pg.wait_for_timeout(120)          # 骨架屏 520ms 窗口内
            sk = await pg.evaluate("""() => {
              const cards = [...document.querySelectorAll('.loading-grid .sk-card')];
              const box = cards[0] ? cards[0].getBoundingClientRect() : null;
              return {count: cards.length, w: box ? Math.round(box.width) : 0,
                      h: box ? Math.round(box.height) : 0};
            }""")
            checks[f'04_skeleton_{theme}'] = sk
            await shot(pg, f'04-loading-{theme}.png', full_page=True)
            await pg.wait_for_timeout(900)
            await shot(pg, f'04-library-{theme}.png', full_page=True)
            if theme == 'light':
                await shot(pg, f'04-page-head-{theme}.png', locator=pg.locator('.page-head'))
                checks['04_page_head'] = await pg.evaluate(
                    "document.querySelector('.page-head h1').textContent")
                checks['04_import_seg'] = await pg.evaluate(
                    "document.querySelectorAll('#importSeg button').length")
                checks['04_toolbar_glass'] = await pg.evaluate(
                    "getComputedStyle(document.querySelector('.toolbar-row')).backdropFilter")
                checks['04_title'] = await pg.title()
                checks['04_chip_mini_color'] = await pg.evaluate(
                    "getComputedStyle(document.querySelector('.chip-mini')).color")
                checks['04_toolbar_height'] = await pg.evaluate(
                    "Math.round(document.querySelector('.toolbar-row').getBoundingClientRect().height)")
                checks['04_toolbar_wrapped'] = await pg.evaluate(
                    "document.querySelector('.toolbar-row').getBoundingClientRect().height > 70")
                checks['04_import_label'] = await pg.evaluate(
                    "document.getElementById('importLabel').textContent.trim()")
            # 详情弹窗：视频已有拆条 → 重新拆条
            await pg.evaluate("openDetail(1)")
            await pg.wait_for_timeout(180)
            checks[f'04_split_label_{theme}'] = await pg.evaluate(
                "document.getElementById('dSplitLabel').textContent")
            await shot(pg, f'04-detail-resplit-{theme}.png', locator=pg.locator('#detailModal'))
            await pg.evaluate("splitMedia()")
            await pg.wait_for_timeout(180)
            await shot(pg, f'04-resplit-confirm-{theme}.png', locator=pg.locator('#confirmModal'))
            await ctx.close()

        # ---- 6) 05 深色 §②§③§⑥§⑦ ----
        ctx, pg, _ = await open_page(browser, '05-品牌标识.html', 'dark')
        for label, filename in (
                ('② 拆分使用规则', '05-dark-sect2.png'),
                ('③ 应用内与品牌展示尺寸', '05-dark-sect3.png'),
                ('使用边界', '05-dark-boundary.png'),
                ('⑥ 使用规则', '05-dark-sect6.png'),
                ('⑦ 交付文件', '05-dark-sect7.png')):
            sec = pg.locator(f'.sect:has(h2:has-text("{label}"))').first
            await shot(pg, filename, locator=sec)
        contrast = await pg.evaluate(CONTRAST_JS)
        checks['05_dark_contrast'] = contrast
        checks['05_dark_contrast_bad'] = [c for c in contrast if c['ratio'] < 4.5]
        checks['05_width'] = await pg.evaluate(
            "getComputedStyle(document.querySelector('.wrap')).maxWidth")
        checks['05_doc_meta'] = await pg.evaluate(
            "document.querySelector('.wrap .note').textContent.trim()")
        await shot(pg, '05-brand-dark-full.png', full_page=True)
        await ctx.close()

        # ---- 7) 06 控制条 + 原型弹窗颜色 ----
        for theme in ('light', 'dark'):
            ctx, pg, _ = await open_page(browser, '06-启动动画.html', theme)
            await pg.wait_for_timeout(2800)
            ctrl = pg.locator('#ctrl')
            await shot(pg, f'06-ctrl-{theme}.png', locator=ctrl)
            checks[f'06_ctrl_visible_{theme}'] = await pg.evaluate(
                "document.getElementById('ctrl').classList.contains('show')")
            checks[f'06_warn_color_{theme}'] = await pg.evaluate(
                "getComputedStyle(document.querySelector('#ctrl .tag.warn')).color")
            checks[f'06_status_alpha_{theme}'] = await pg.evaluate(
                "getComputedStyle(document.getElementById('status')).color")
            checks[f'06_skip_alpha_{theme}'] = await pg.evaluate(
                "getComputedStyle(document.getElementById('skipHint')).color")
            checks[f'06_mock_topbar_text_{theme}'] = await pg.evaluate(
                "document.querySelector('.app-top .right').innerText.trim()")
            checks[f'06_mock_topbar_wordmark_{theme}'] = await pg.evaluate(
                "!!document.querySelector('.app-top .brand .wm')")
            await shot(pg, f'06-splash-{theme}-settled.png', full_page=True)
            await ctx.close()

        # ---- 8) 弹窗交互（Esc / 遮罩 / 焦点锁） ----
        ctx, pg, _ = await open_page(browser, '01-全局视觉规范.html', 'light')
        checks['modals_01'] = await check_modals(pg)
        await ctx.close()
        ctx, pg, _ = await open_page(browser, '04-素材库.html', 'light')
        checks['modals_04'] = await check_04_modals(pg)
        await ctx.close()
        ctx, pg, _ = await open_page(browser, '02-框架编辑器.html', 'light')
        await pg.evaluate("delSlot(1)")
        await pg.wait_for_timeout(150)
        checks['modals_02_focus_in_modal'] = await pg.evaluate(
            "!!document.activeElement.closest('#confirmModal')")
        await pg.keyboard.press('Escape')
        checks['modals_02_esc_closes'] = not await pg.evaluate(
            "document.getElementById('confirmModal').style.display !== 'none'")
        await ctx.close()
        ctx, pg, _ = await open_page(browser, '03-任务面板.html', 'light')
        await pg.evaluate("cancelTask(202)")
        await pg.wait_for_timeout(150)
        checks['modals_03_focus_in_modal'] = await pg.evaluate(
            "!!document.activeElement.closest('#confirmModal')")
        await pg.keyboard.press('Escape')
        checks['modals_03_esc_closes'] = not await pg.evaluate(
            "document.getElementById('confirmModal').style.display !== 'none'")
        await ctx.close()

        await browser.close()

    save_json('checks.json', checks)
    save_json('console-errors.json', errors)
    print(json.dumps({
        'screenshots': sorted(os.listdir(OUT)),
        'key_checks': {
            'banned_words': checks['01_banned_words'],
            'skeletons': [checks['04_skeleton_light'], checks['04_skeleton_dark']],
            '05_bad_contrast': checks['05_dark_contrast_bad'],
            'modals_01': checks['modals_01'],
            'modals_04': checks['modals_04'],
            '02_topbar': checks['02-fw_topbar'],
            '06_warn_light': checks['06_warn_color_light'],
        },
        'console_errors': {k: v for k, v in errors.items() if v},
    }, ensure_ascii=False, indent=2))


asyncio.run(main())
