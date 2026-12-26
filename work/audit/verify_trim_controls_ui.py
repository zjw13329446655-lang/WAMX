"""G4 14–16。合成四色原片验证两入口、指针分档、绝对裁点和实际预览像素。

仅在临时库扫描合成样本，访问本测试随机端口。WAMX_TRIM_CONTROLS_SHOTS 可指定证据目录。
"""
import hashlib
import os
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server

TRACK = ".ui-trim-track"
LEFT = TRACK + " .ui-trim-handle.is-in"
RIGHT = TRACK + " .ui-trim-handle.is-out"
PROGRESS = ".review .video-controls .ui-vp-progress"
VIDEO = ".review .video-player>video"


def observe_decoder(page):
    # 记录实际 canvas 的视频来源。允许测试解码失败，缩略图的像素仍由真实 MP4 产生。
    page.add_init_script("""(() => {
      window.framesDrawn = [];
      const proto = CanvasRenderingContext2D.prototype;
      const draw = proto.drawImage;
      proto.drawImage = function(media, ...args) {
        if (media instanceof HTMLVideoElement) {
          framesDrawn.push({media, paused:media.paused, muted:media.muted, failed:!!window.failPreview});
          if (window.failPreview) throw new Error("G4 injected drawImage failure");
        }
        return draw.call(this, media, ...args);
      };
    })()""")


def source_file(folder, round_up):
    """每 6 秒一种颜色，非整百分秒的真实片尾。便于辨认预览误取首帧、旧帧或片段偏移。"""
    folder.mkdir()
    path = folder / "中文 色块与时间坐标.mp4"
    filters = ["color=red:size=320x180:rate=30000/1001:d=" + ("24.04" if round_up else "24")]
    for second, color in [(6, "lime"), (12, "blue"), (18, "yellow")]:
        filters.append(f"drawbox=x=0:y=0:w=iw:h=ih:color={color}:t=fill:enable='gte(t,{second})'")
    subprocess.run([server.ffmpeg_bin(), "-nostdin", "-v", "error", "-f", "lavfi", "-i", ",".join(filters),
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=23.8", "-c:v", "libx264",
                    "-g", "30", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-c:a", "aac",
                    "-movflags", "+faststart", str(path)], check=True)
    return path


def seed(client, lib, path):
    client.post("/api/scan", json={"dir": str(path.parent)}).raise_for_status()
    deadline = time.monotonic() + 30
    while True:
        report = client.get("/api/scan/status").raise_for_status().json()["data"]
        if not report["running"]:
            break
        assert time.monotonic() < deadline, report
        time.sleep(.05)
    assert not report["errors"] and report["added"] == 1, report
    item, = client.get("/api/media").raise_for_status().json()["data"]["items"]
    assert 24 < item["duration"] < 24.07 and item["duration"] != round(item["duration"], 2), item
    # 模拟旧候选已有非零裁点及分组。
    with closing(sqlite3.connect(lib / "library.db")) as db, db:
        db.execute("INSERT INTO frameworks(name) VALUES ('框架双手柄')")
        db.execute("INSERT INTO slots(framework_id, name, position) VALUES (1, '开场', 0)")
        db.execute("""INSERT INTO candidates(slot_id, media_id, letter, position, trim_in, trim_out)
                      VALUES(1, ?, 'a', 0, 4.80, 18.10)""", (item["id"],))
    return item


def shot(page, label):
    if folder := os.environ.get("WAMX_TRIM_CONTROLS_SHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(folder) / f'{page.viewport_size["width"]}-{label}.png')


def enter(field, value):
    field.fill(f"{value:.2f}")
    field.press("Tab")
    expect(field).to_have_value(f"{value:.2f}")


def bounds(page):
    return [page.get_by_label(label, exact=True) for label in ("入点（秒）", "出点（秒）")]


def center(locator):
    rect = locator.bounding_box()
    return round(rect["x"] + rect["width"] / 2), round(rect["y"] + rect["height"] / 2)


def at_fraction(locator, part):
    rect = locator.bounding_box()
    return rect["x"] + rect["width"] * part, rect["y"] + rect["height"] / 2


def point(page, seconds):
    page.wait_for_function("""t=>{
      const v=document.querySelector('.review .video-player>video');
      return v && v.readyState>=2 && v.paused && !v.seeking && Math.abs(v.currentTime-t)<.01
    }""", arg=seconds)


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def check_palette(page, label, *, quick=False, grabbed=None, fine=False):
    """只看控件实际使用的颜色，排除原片、预览帧和其他播放器。"""
    errors = page.locator(".review").evaluate(r"""async (root, {quick,grabbed,fine}) => {
      // 用浏览器归一化 rgb、color-mix 计算后的 color(srgb …) 及渐变色标。
      const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
      const rgba=value=>{
        if (!CSS.supports('color',value)) throw new Error('无法解析颜色 '+value);
        ctx.clearRect(0,0,1,1);
        ctx.fillStyle=value;
        ctx.fillRect(0,0,1,1);
        return [...ctx.getImageData(0,0,1,1).data];
      };
      const errors=[];
      const neutral=(name,value)=>{
        const [r,g,b,a]=rgba(value);
        // 允许中性灰的轻微冷暖偏移与半透明像素取整。
        if (a>0 && Math.max(r,g,b)-Math.min(r,g,b)>16)
          errors.push([name,value]);
      };
      const get=selector=>{
        const el=root.querySelector(selector);
        if (!el) throw new Error('控件缺失 '+selector);
        return el;
      };
      const sliders=['视频进度','视频音量'].map(n=>get('.video-controls input[aria-label="'+n+'"]'));
      const parts=quick ? [] : ['.ui-trim-track','.ui-trim-band','.ui-trim-handle.is-in',
        '.ui-trim-handle.is-out','.ui-trim-shade-l','.ui-trim-shade-r'];
      if (fine) parts.push('.ui-vernier-badge','.ui-vernier-guide','.ui-scrub-peek-rate');
      if (grabbed) get('.ui-trim-handle.is-'+grabbed+'[aria-grabbed="true"]');
      const nodes=parts.map(get);
      await Promise.allSettled([...sliders,...nodes].flatMap(el=>el.getAnimations())
        .filter(a=>a instanceof CSSTransition).map(a=>a.finished));
      const brand=rgba(getComputedStyle(document.documentElement).getPropertyValue('--brand-500').trim());
      for (const el of sliders) {
        const value=getComputedStyle(el).accentColor, name=el.getAttribute('aria-label');
        if (quick) {
          if (rgba(value).some((n,i)=>Math.abs(n-brand[i])>1)) errors.push([name,value,brand]);
        } else neutral(name,value);
      }
      nodes.forEach((el,i)=>{
        const style=getComputedStyle(el), name=parts[i];
        neutral(name+' 底色',style.backgroundColor);
        if (el.matches('.ui-trim-handle,.ui-vernier-badge,.ui-scrub-peek-rate'))
          neutral(name+' 前景',style.color);
        for (const side of ['Top','Bottom','Left','Right'])
          if (parseFloat(style['border'+side+'Width'])>0)
            neutral(name+' 边框 '+side,style['border'+side+'Color']);
        for (const key of ['backgroundImage','boxShadow']) {
          const paint=style[key];
          if (paint==='none') continue;
          const stops=paint.match(/\b(?:rgba?|color|oklab|oklch|lab|lch|hsla?|hwb)\([^()]*\)/gi);
          if (!stops) errors.push([name,key,paint]);
          else stops.forEach(value=>neutral(name+' '+key,value));
        }
      });
      return errors;
    }""", {"quick": quick, "grabbed": grabbed, "fine": fine})
    assert not errors, (label, grabbed, fine, errors)


def preview(page, rail, part, duration, channels, label, *, move=True):
    trim = rail == TRACK
    peek = ".ui-scrub-peek" if trim else PROGRESS + " .ui-vp-peek"
    clock = peek + (" .ui-scrub-peek-row span:first-child" if trim else " .ui-vp-peek-t")
    if move:
        page.mouse.move(*at_fraction(page.locator(rail), part))
    expect(page.locator(clock)).to_be_visible()
    timecode = page.locator(clock).inner_text()
    assert timecode.startswith("00:") and abs(float(timecode[3:]) - part * duration) < .1, timecode
    image = page.locator(peek + " img")
    if channels is None:
        page.wait_for_function("framesDrawn.some(sample=>sample.failed)")
        expect(image).to_be_hidden()
        expect(page.locator(clock)).to_be_visible()
    else:
        expect(image).to_be_visible()
        page.wait_for_function("""([selector,channels])=>{
          const img=document.querySelector(selector);
          if (!img?.complete || !img.naturalWidth) return false;
          const ctx=document.createElement("canvas").getContext("2d");
          ctx.drawImage(img,0,0,16,16);
          const rgb=ctx.getImageData(8,8,1,1).data;
          return channels.every((on,i)=>on ? rgb[i]>150 : rgb[i]<90)
        }""", arg=[peek + " img", channels])
        assert image.evaluate("""el=>{
          const r=el.getBoundingClientRect();
          return r.width>=90 && r.height>=50 && r.top>=0 && r.bottom<=innerHeight
              && r.left>=0 && r.right<=innerWidth
        }""")
    shot(page, label)


def hover_test(page, duration):
    rail = page.locator(TRACK)
    start, end = bounds(page)
    preview(page, TRACK, .4, duration, [0, 1, 0], "精裁绿帧")
    # 保留真实 seek 的结果，仅延迟一次完成通知。等待过程中旧图消失，后来位置胜出。
    page.evaluate("""() => {
      const media = framesDrawn.at(-1).media;
      media.addEventListener('seeked', event=>{
        event.stopImmediatePropagation();
        window.finishSeek=()=>media.dispatchEvent(new Event('seeked'));
      }, {capture:true,once:true});
    }""")
    page.mouse.move(*at_fraction(rail, .9))
    page.wait_for_function("!!window.finishSeek")
    expect(page.locator(".ui-scrub-peek img")).to_be_hidden(timeout=500)
    expect(page.locator(".ui-scrub-peek-row")).to_be_visible()
    page.mouse.move(*at_fraction(rail, .62))
    page.evaluate("window.finishSeek()")
    preview(page, TRACK, .62, duration, [0, 0, 1], "慢帧过期", move=False)
    page.evaluate("window.failPreview=true")
    preview(page, TRACK, .15, duration, None, "取帧失败")
    page.evaluate("window.failPreview=false")
    # 同一事件循环连续移动，验证取帧限频和最后一次位置。首尾颜色不同。
    before = rail.evaluate("""el=>{
      const count=framesDrawn.length, r=el.getBoundingClientRect();
      for (let i=0; i<30; i++) {
        const pct=i===29 ? .65 : i%2 ? .15 : .9;
        el.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,pointerType:'mouse',
          clientX:r.left+r.width*pct,clientY:r.top+r.height/2}));
      }
      return count;
    }""")
    page.wait_for_function("n=>framesDrawn.length>n", arg=before)
    page.wait_for_timeout(240)
    assert 1 <= page.evaluate("framesDrawn.length") - before <= 2
    preview(page, TRACK, .65, duration, [0, 0, 1], "精裁快速来回", move=False)
    page.mouse.move(1, 1)
    expect(page.locator(".ui-scrub-peek")).to_be_hidden()
    expect(start).to_have_value("5.37")
    expect(end).to_have_value("18.10")
    point(page, 5.37)
    assert page.evaluate("""framesDrawn.length>0 && framesDrawn.every(
      f=>f.media!==window.testVideo && f.muted && f.paused)""")
    print("PASS 16 精裁独立静音取帧、慢帧过期、失败降级、快速来回与悬停不改位置及裁点")


def tail(page, duration):
    # 真实片尾可能向上/向下显示，两者的可拖动上限都要留下完整的 0.50 秒。
    start, end = bounds(page)
    enter(start, 22)
    x, y = center(page.locator(LEFT))
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        page.mouse.move(*at_fraction(page.locator(TRACK), 1))
        expect(start).to_have_value(f"{(int(duration * 100) - 50) / 100:.2f}")
        expect(button(page, "保存并继续裁剪")).to_be_enabled()
    finally:
        page.mouse.up()
    enter(start, 4.8)
    if round(duration, 2) < duration:
        # 显式输入 24.02 与取到 24.024 是不同区间。回撤需恢复原有语义。
        enter(end, 23)
        enter(end, round(duration, 2))
        expect(button(page, "取到片尾")).to_be_visible()
        x, y = center(page.locator(RIGHT))
        page.mouse.move(x, y)
        page.mouse.down()
        try:
            page.mouse.move(x - 45, y)
            expect(end).not_to_have_value(f"{duration:.2f}")
            page.keyboard.press("Escape")
        finally:
            page.mouse.up()
        expect(end).to_have_value(f"{duration:.2f}")
        button(page, "取到片尾").click()
    expect(button(page, "✓ 已取到片尾")).to_be_visible()
    print("PASS 14 真实片尾", duration, "最短区间与片尾标志")


def drag(page, duration, label):
    start, end = bounds(page)
    enter(start, 4.8)
    enter(end, 18.1)
    # 保留原始数字录入规则。无效草稿不会自动挤动另一端。
    more = button(page, "保存并继续裁剪")
    enter(end, 5.29)
    expect(more).to_be_disabled()
    expect(start).to_have_value("4.80")
    enter(end, 5.30)
    expect(more).to_be_enabled()
    enter(end, 18.1)
    rail = page.locator(TRACK)
    left = page.locator(LEFT)
    right = page.locator(RIGHT)
    expect(left).to_be_visible()
    expect(right).to_be_visible()
    check_palette(page, label)
    expect(rail.locator(".ui-tilt-bubble")).to_have_count(0)
    assert page.locator(".review-box").evaluate("""e=>[...e.querySelectorAll(
      '.clip-range,.clip-inspector,.review-head,.video-controls'
    )].every(el=>el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().bottom<=innerHeight+1)""")
    width = rail.bounding_box()["width"]
    left.press("ArrowRight")
    expect(start).to_have_value("4.81")
    left.press("Shift+ArrowRight")
    expect(start).to_have_value("4.91")
    start.press("ArrowDown")
    expect(start).to_have_value("4.90")
    start.press("Shift+ArrowDown")
    expect(start).to_have_value("4.80")
    x, y = center(left)
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        shift = 0
        expected = 4.8
        for dy, speed in [(23, 1), (24, .5), (54, .5), (55, .25), (85, .25), (86, .1)]:
            previous = start.input_value()
            page.mouse.move(x + shift, y + dy)
            expect(start).to_have_value(previous)
            shift += 20
            page.mouse.move(x + shift, y + dy)
            expected += 20 * speed * duration / width
            assert abs(float(start.input_value()) - expected) <= .011, (dy, speed, expected, start.input_value())
            expect(end).to_have_value("18.10")
        expect(page.locator(".ui-scrub-peek-rate")).to_have_text("1/10×")
        check_palette(page, label, grabbed="in", fine=True)
        shot(page, label + "分档")
        page.keyboard.press("Escape")
    finally:
        page.mouse.up()
    expect(page.locator(".confirm-title")).to_be_hidden()
    expect(page.locator("#trim-title")).to_be_visible()
    expect(start).to_have_value("4.80")
    expect(end).to_have_value("18.10")
    # 两边相向越界各一次，钳制当前端，另一端不动。
    for handle, delta, a, b in [(left, .64, "17.60", "18.10"), (right, -.64, "4.80", "5.30")]:
        x, y = center(handle)
        page.mouse.move(x, y)
        page.mouse.down()
        try:
            page.mouse.move(x + delta*width, y)
            expect(start).to_have_value(a)
            expect(end).to_have_value(b)
            expect(more).to_be_enabled()
            check_palette(page, label, grabbed="in" if handle is left else "out")
        finally:
            page.mouse.up()
        enter(start, 4.8)
        enter(end, 18.1)
    x, y = center(left)
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        page.mouse.move(x, y + 90)
        distance = round(.57 * width / (duration * .1))
        page.mouse.move(x + distance, y + 90, steps=12)
        # 此时鼠标在原片约 10.5 秒（绿），缩略图应按精调后的 5.37 秒（红）显示。
        expect(page.locator(".ui-scrub-peek-rate")).to_have_text("1/10×")
        preview(page, TRACK, 5.37 / duration, duration, [1, 0, 0], label + "精调红帧", move=False)
    finally:
        page.mouse.up()
    expect(start).to_have_value("5.37")
    expect(end).to_have_value("18.10")
    point(page, 5.37)
    page.wait_for_function("""d=>{
      const head=document.querySelector('.ui-trim-playhead').getBoundingClientRect();
      const rail=document.querySelector('.ui-trim-track').getBoundingClientRect();
      return Math.abs((head.left + head.width/2 - rail.left) / rail.width * d - 5.37)<.05
    }""", arg=duration)
    shot(page, label + "537")
    print("PASS 图 13", label, "精裁进度、音量、选区、双手柄及抓取、下拉精调均为中性色")
    print("PASS 14/15", label, "0.49/0.50、0.01/0.10、24/55/86px、Esc、两端不互推、4.80→5.37")


def exercise(page, base, client, item, saves):
    observe_decoder(page)
    page.goto(base + "/?frame=frameless&glass=brand")
    page.locator("#splash").wait_for(state="hidden")
    duration = item["duration"]
    player = page.locator(VIDEO)
    start, end = bounds(page)
    more = button(page, "保存并继续裁剪")
    entries = page.locator(".clip-entry")

    def open_card(media, at):
        page.locator(f".media-collection .card[data-id='{media['id']}']").dblclick()
        page.wait_for_function("sel=>document.querySelector(sel)?.readyState >= 2", arg=VIDEO)
        player.evaluate("""(v,t)=>{v.pause(); v.currentTime=t; v.volume=.35; v.muted=false; window.testVideo=v}""", at)
        point(page, at)

    open_card(item, 2.37)
    check_palette(page, "进入精裁前快速查看", quick=True)
    preview(page, PROGRESS, .63, duration, [0, 0, 1], "快速查看蓝帧")
    point(page, 2.37)
    page.locator(".review-head button", has_text="裁剪").click()
    expect(page.locator("#trim-title")).to_be_visible()
    expect(page.locator(PROGRESS + " .ui-vp-peek")).to_be_hidden()
    assert player.evaluate("v=>v===window.testVideo && v.paused && v.volume===.35 && !v.muted")
    expect(start).to_have_value("0.00")
    expect(end).to_have_value(f"{duration:.2f}")
    page.keyboard.press("i")
    expect(start).to_have_value("2.37")
    page.mouse.click(*at_fraction(page.locator(TRACK), .62))
    page.wait_for_function("d=>!testVideo.seeking && Math.abs(testVideo.currentTime-d*.62)<.1", arg=duration)
    expect(start).to_have_value("2.37")
    expect(end).to_have_value(f"{duration:.2f}")
    page.locator(".review-stage").press("o")
    assert abs(float(end.input_value()) - .62*duration) < .1
    button(page, "取到片尾").click()
    tail(page, duration)
    drag(page, duration, "素材库")
    hover_test(page, duration)
    assert not saves
    enter(end, 12.47)
    more.click()
    expect(entries).to_have_count(1)
    expect(start).to_have_value("12.47")
    enter(start, 12.50)
    enter(end, 13.00)
    more.click()
    expect(entries).to_have_count(2)
    button(page, "完成裁剪").click()
    point(page, 2.37)
    check_palette(page, "退出精裁后快速查看", quick=True)
    print("PASS 图 13 快速查看在进入精裁前和退出后均保留原品牌色进度及音量")
    page.keyboard.press("Escape")
    expect(page.locator(".review")).to_have_count(0)
    clips = client.get("/api/media").raise_for_status().json()["data"]["items"]
    assert sorted((c["clip_in"], c["clip_out"]) for c in clips if c["clip_in"] is not None) == [
        (5.37, 12.47), (12.5, 13.0)]
    clip = next(c for c in clips if c["clip_in"] == 5.37)
    assert clip["source_id"] == item["id"]
    open_card(clip, 5.5)
    expect(page.locator(".review .video-total")).to_have_text("00:07.10")
    preview(page, PROGRESS, .50, 7.1, [0, 1, 0], "片段偏移绿帧")
    point(page, 5.5)
    page.mouse.click(*at_fraction(page.locator(PROGRESS + " input"), .5))
    page.wait_for_function("!testVideo.seeking && Math.abs(testVideo.currentTime-8.92)<.10")
    page.locator(".review-stage").press("ArrowLeft")
    expect(page.locator(".review .video-total")).to_have_text("00:00.50")
    expect(page.locator(PROGRESS + " .ui-vp-peek")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator(".review")).to_have_count(0)
    # Chromium 在 removeAttribute("src") + load() 后仍保留旧 currentSrc 字符串。
    page.wait_for_function("""framesDrawn.every(({media:v})=>!v.hasAttribute('src') && v.paused
      && v.readyState===v.HAVE_NOTHING && [v.NETWORK_EMPTY, v.NETWORK_NO_SOURCE].includes(v.networkState)
      && !v.onseeked && !v.onloadedmetadata && !v.onloadeddata && !v.onerror)""")
    print("PASS 14/16 原片 I/O、底轨点击、原位连存、片段相对时间与原片偏移、切换及关闭释放")

    page.locator(".rail [aria-label=框架库]").click()
    scissors = page.locator(".cand .ctrim").first
    scissors.click()
    expect(start).to_have_value("4.80")
    expect(end).to_have_value("18.10")
    drag(page, duration, "框架")
    assert len(saves) == 2
    enter(end, 12.47)
    more.click()
    expect(entries).to_have_count(1)
    group = page.locator(".clip-group select")
    expect(group).to_have_value("")
    enter(start, 13.45)
    enter(end, 15.25)
    group.select_option("b")
    more.click()
    expect(entries).to_have_count(2)
    expect(group).to_have_value("")
    enter(start, 22.10)
    button(page, "保存为新片段").click()
    expect(page.locator(".review")).to_have_count(0)
    candidates = client.get("/api/frameworks/1").raise_for_status().json()["data"]["slots"][0]["candidates"]
    assert len(saves) == 5 and [c["letter"] for c in candidates] == ["a", "b", ""], candidates
    assert [(c["clip_in"], c["clip_out"]) for c in candidates] == [
        (5.37, 12.47), (13.45, 15.25), (22.1, duration)], candidates
    assert (candidates[0]["id"], candidates[0]["position"], candidates[0]["media_id"]) == (1, 0, clip["id"])
    expect(page.locator(".ctrim-note").first).to_contain_text("00:05.37")
    scissors.click()
    expect(start).to_have_value("5.37")
    expect(end).to_have_value("12.47")
    page.keyboard.press("Escape")
    expect(page.locator(".review")).to_have_count(0)
    print("PASS 14 框架首段原位复用、后续分组、真实片尾", duration, "重开裁点")

    page.locator("[data-page=fw] .content-head button", has_text="添加候选").click()
    page.locator(".pick-item", has=page.locator(".p-added")).first.click()
    button(page, "再裁一段").click()
    expect(group).to_have_value("")
    enter(start, 19)
    enter(end, 20)
    page.locator(LEFT).press("ArrowRight")
    page.locator(RIGHT).press("Shift+ArrowLeft")
    expect(start).to_have_value("19.01")
    expect(end).to_have_value("19.90")
    preview(page, TRACK, .90, duration, [1, 1, 0], "选材追加黄帧")
    button(page, "保存为新片段").click()
    expect(page.locator("#picker-title")).to_be_visible()
    page.keyboard.press("Escape")
    updated = client.get("/api/frameworks/1").raise_for_status().json()["data"]["slots"][0]["candidates"]
    assert len(saves) == 6 and len(updated) == 4 and updated[:3] == candidates
    assert (updated[3]["clip_in"], updated[3]["clip_out"], updated[3]["letter"]) == (19.01, 19.90, "")
    print("PASS 14/15/16 选材再裁、双手柄键盘调节与原片坐标预览、只追加未分配候选")


def run(browser, width, height, theme, scale):
    with TemporaryDirectory(prefix="wamx-g4-") as tmp:
        root = server.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(QCMIX_LIBRARY_DIR=str(lib), QCMIX_DATA_ROOT=str(root / "data"),
                          WAMX_DATA_ROOT=str(root / "data"), QCMIX_OUTPUT_DIR=str(root / "out"),
                          WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="")
        path = source_file(root / "原片", width == 1366)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        port = server.free_port()
        base = f"http://127.0.0.1:{port}"
        proc = server.start_server(lib, port)
        print(base, width, height, theme, scale, flush=True)
        try:
            with httpx.Client(base_url=base, trust_env=False, timeout=30) as client, browser.new_context(
                    viewport={"width": width, "height": height}, color_scheme=theme, device_scale_factor=scale,
                    reduced_motion="reduce" if theme == "dark" else "no-preference") as ctx:
                item = seed(client, lib, path)
                page = ctx.new_page()
                page.set_default_timeout(10000)
                errors, saves = [], []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("request", lambda r: saves.append(r.post_data_json) if
                        r.method == "POST" and r.url == base + "/api/clips" else None)
                try:
                    exercise(page, base, client, item, saves)
                    assert not errors, errors
                    assert list(root.rglob("*.mp4")) == [path] and hashlib.sha256(path.read_bytes()).hexdigest() == digest
                except Exception:
                    shot(page, time.strftime("异常-%H%M%S"))
                    print("页面异常", errors, "保存请求", saves)
                    raise
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        for case in [(1024, 700, "dark", 2), (1366, 800, "light", 1), (1440, 900, "light", 1.25)]:
            run(browser, *case)
