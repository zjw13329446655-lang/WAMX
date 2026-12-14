#!/usr/bin/env python3
"""样张交互演示内录（1366×768，注入光标/点击涟漪/字幕，录完转 mp4）。
用法（项目根）：
  .venv/bin/python work/mockups/2026-12-10-新功能/_tools/record_demo.py
输出：work/ui-shots/mock-demo/raw/*.webm → 用 ffmpeg 转 h264：
  tools/ffmpeg/<平台>/ffmpeg -y -i raw.webm -c:v libx264 -preset slow -crf 20 \
    -pix_fmt yuv420p -movflags +faststart -an out.mp4
注意：必须 channel="chrome"（内置 Chromium 无 H.264，视频会黑屏）。
"""
import json, time
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent.parent
OUT = Path("work/ui-shots/mock-demo"); RAW = OUT / "raw"; RAW.mkdir(parents=True, exist_ok=True)

OVERLAY = r"""
() => {
  if (window.__demoReady) return; window.__demoReady = true;
  const mk = (id, css, html) => { const el = document.createElement('div'); el.id = id; el.style.cssText = css; if (html) el.innerHTML = html; document.body.appendChild(el); return el; };
  mk('__cur', 'position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;transform:translate3d(-200px,-200px,0);filter:drop-shadow(0 1px 2px rgba(0,0,0,.4));transition:transform 170ms cubic-bezier(.33,1,.68,1);',
    '<svg viewBox="0 0 24 24" width="22" height="22"><path d="M5.6 3.2 L5.6 18.6 L9.4 15 L11.9 21 L14.5 19.9 L12.1 14 L17.6 13.7 Z" fill="#fff" stroke="#101014" stroke-width="1.15" stroke-linejoin="round"/></svg>');
  mk('__cap', 'position:fixed;left:50%;bottom:40px;transform:translate(-50%,10px);z-index:2147483646;pointer-events:none;background:rgba(10,10,14,.86);color:#F5F5F7;font:500 13px/1.4 Inter,"PingFang SC",system-ui;padding:8px 16px;border-radius:999px;opacity:0;white-space:nowrap;transition:opacity 180ms ease,transform 220ms cubic-bezier(.22,1,.36,1);', '');
}
"""
CUR = "([x,y,ms]) => { const c=document.getElementById('__cur'); if(!c) return; c.style.transition='transform '+ms+'ms cubic-bezier(.33,1,.68,1)'; c.style.transform='translate3d('+(x-5)+'px,'+(y-3)+'px,0)'; }"
CAP = "(t) => { const c=document.getElementById('__cap'); if(!c) return; if(!t){c.style.opacity='0';c.style.transform='translate(-50%,10px)';return;} c.textContent=t; c.style.opacity='1'; c.style.transform='translate(-50%,0)'; }"

class D:
    def __init__(self, page): self.p = page; self.last = (683, 384)
    def wait(self, s): time.sleep(s)
    def cur(self, x, y, dur=0.32):
        self.p.evaluate(CUR, [x, y, int(dur*1000)]); px, py = self.last
        for i in range(1, 5):
            self.p.mouse.move(px+(x-px)*i/4, py+(y-py)*i/4); time.sleep(dur/4*0.75)
        self.p.mouse.move(x, y); self.last = (x, y)
    def el(self, sel, idx=0):
        loc = self.p.locator(sel).nth(idx); loc.scroll_into_view_if_needed(); time.sleep(0.1)
        b = loc.bounding_box(); return loc, (b["x"]+b["width"]/2, b["y"]+b["height"]/2)
    def hover(self, sel, idx=0, pause=0.4):
        _, (x, y) = self.el(sel, idx); self.cur(x, y, 0.36); self.wait(pause)
    def click(self, sel, idx=0, after=0.6):
        _, (x, y) = self.el(sel, idx); self.cur(x, y, 0.34); self.wait(0.14)
        self.p.mouse.click(x, y); self.wait(after)
    def cap(self, t): self.p.evaluate(CAP, t)

def goto(pg, name):
    pg.goto(f"file://{BASE}/{name}?bare=0", wait_until="load")
    pg.wait_for_load_state("networkidle"); time.sleep(0.75)

def main():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, channel="chrome")
        ctx = b.new_context(viewport={"width": 1366, "height": 768},
                            record_video_dir=str(RAW), record_video_size={"width": 1366, "height": 768})
        ctx.add_init_script("try{localStorage.setItem('wamx-theme','light')}catch(e){}")
        ctx.add_init_script(OVERLAY)
        page = ctx.new_page(); goto(page, "00-index.html"); page.evaluate(OVERLAY); d = D(page)
        d.cap("新功能样张：音乐库 / 字幕 / 布局改版"); d.cur(683, 300, 0.5); d.wait(1.6)
        d.hover(".mk-link-card", 0, 0.5); d.hover(".mk-link-card", 3, 0.5)
        d.cap("B 全宽页 vs C 全屏抽屉，内容完全一致"); d.wait(1.4)

        page.evaluate("location.href='01-music-library.html'"); page.wait_for_load_state("load"); d.wait(1.2)
        d.cap("音乐库 · 导航第 4 项"); d.hover(".mk-track", 1, 0.5)
        d.click(".mk-track .acts .btn-sm", 1, after=0.8); d.cap("行内试听：播放/暂停 + 进度条"); d.wait(1.6)
        d.click(".mk-tools-wrap button[data-radio]", 2, after=0.9)
        d.click(".mk-tools-wrap button[data-radio]", 3, after=0.9)
        d.cap("空 / 加载 / 错误 三态"); d.wait(1.2)
        d.click(".mk-tools-wrap button[data-radio]", 0, after=0.8)

        page.evaluate("location.href='02-task-step1.html'"); page.wait_for_load_state("load"); d.wait(1.1)
        d.cap("第一步：只留选内容（3 个面板）"); d.hover(".swap-card", 1, 0.6)
        d.cap("换片方式紧凑卡"); d.hover(".mk-packbar", 0, 0.6)
        d.cap("页头摘要条：BGM / 字幕 / 水印 / 命名"); d.wait(1.0)
        d.click("#packEntry", after=1.4)
        d.cap("C 全屏抽屉：压住内容区、左轨保留但不可点"); d.wait(1.6)
        d.hover(".mk-nav-item", 2, 0.4); d.cap("5 个分区 + 默认/已设置状态"); d.click(".mk-nav-item", 2, after=0.7)
        d.click(".mk-secnav .mk-nav-item", 1, after=0.5); d.hover(".mk-levels .mk-level", 2, 0.5)
        d.cap("画面：效果档位卡沿用 v4.59"); d.click(".mk-secnav .mk-nav-item", 2, after=0.6)
        d.cap("音频 BGM：应用范围四选一"); d.click(".mk-form .seg button", 1, after=0.9); d.wait(1.2)
        d.cap("淡入 / 淡出：滑杆 0–5s，0.1s 步进")
        s_out = page.locator("#mk-fadeOut").bounding_box(); s_in = page.locator("#mk-fadeIn").bounding_box()
        x0 = s_out["x"]+s_out["width"]*0.3; y0 = s_out["y"]+s_out["height"]/2
        d.cur(x0, y0, 0.34); d.wait(0.15)
        page.mouse.move(x0, y0); page.mouse.down(); page.mouse.move(s_out["x"]+s_out["width"]*0.7, y0, steps=12); time.sleep(0.2); page.mouse.up(); d.wait(0.6)
        x1 = s_in["x"]+s_in["width"]*0.2; y1 = s_in["y"]+s_in["height"]/2
        d.cur(x1, y1, 0.3); d.wait(0.12); page.mouse.click(x1, y1); d.wait(0.9)
        d.cap("拖到 0 显示「无」；数值实时跟手"); d.wait(1.2)
        d.click(".mk-secnav .mk-nav-item", 4, after=0.7)
        d.cap("水印大小 / 透明度也是滑杆（5–30% · 10–100%）")
        op = page.locator("#mk-wmOpacity").bounding_box()
        ox, oy = op["x"]+op["width"]*0.45, op["y"]+op["height"]/2
        d.cur(ox, oy, 0.34); d.wait(0.12)
        page.mouse.move(ox, oy); page.mouse.down(); page.mouse.move(op["x"]+op["width"]*0.8, oy, steps=12); time.sleep(0.2); page.mouse.up(); d.wait(0.7)
        sc = page.locator("#mk-wmScale").bounding_box()
        page.mouse.click(sc["x"]+sc["width"]*0.55, sc["y"]+sc["height"]/2); d.wait(0.9)
        d.cap("数值实时跟手，键盘也能微调"); d.wait(1.2)

        page.evaluate("location.href='03-pack-B.html'"); page.wait_for_load_state("load"); d.wait(1.2)
        d.cap("同一个容器内容 · B 方案：全宽第二步页"); d.wait(1.6)
        d.click(".mk-secnav .mk-nav-item", 2, after=0.7); d.click(".mk-secnav .mk-nav-item", 3, after=0.8)
        d.cap("B / C 内容 1:1，只有容器不同"); d.wait(1.2)

        page.evaluate("location.href='06-subtitle.html'"); page.wait_for_load_state("load"); d.wait(1.3)
        d.cap("字幕：原片遮挡 · 在参考帧上拖框")
        box = page.locator("#mkBox").bounding_box(); cx, cy = box["x"]+box["width"]/2, box["y"]+box["height"]/2
        d.cur(cx, cy, 0.4); d.wait(0.3); page.mouse.move(cx, cy); page.mouse.down()
        page.mouse.move(cx, cy-26, steps=10); time.sleep(0.12); page.mouse.move(cx+6, cy-34, steps=10); time.sleep(0.12); page.mouse.up(); d.wait(0.5)
        d.cap("遮挡框可移动 / 缩放，按百分比作用到整批"); d.wait(1.2)
        page.evaluate("document.querySelector('.mk-form').scrollTo({top:520,behavior:'smooth'})"); d.wait(1.3)
        d.cap("生成字幕：字号 / 位置 / 描边 / 背景条 + 静态预览"); d.wait(1.6)
        d.click("#mkThemeBtn", after=1.0); d.cap("浅色 / 深色两套都出图"); d.wait(1.6)
        page.evaluate(CAP, None); time.sleep(1.2)
        video = page.video.path(); ctx.close(); b.close()
        print(json.dumps({"video": str(video)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
