"""Vora 入口验收。默认全离线，--live 使用官网实时页面，系统浏览器始终由记录器替代。"""
import argparse
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as tasks
from fixtures.seed_library import seed_minimal_library


LABEL = "获取 Vora Agent ↗"
SITE = "https://vora.rightkey.studio"
RAIL = ".rail .vora-nav-btn"
DOCK = ".dock .vora-nav-btn"

# 使用自己的小型页面触发与官网相同的渲染和点击路径。原点击处理若被调用会留下证据。
FIXTURE = """
const a={url:"https://github.com/rightkey-studio/vora-agent/releases/download/v1.0/vora.dmg"};
document.getElementById("root").innerHTML = `
  <section class="as-hero"><div class="as-hero-copy"><a class="as-get-main">原按钮</a></div></section>
  <div class="as-bar"><a class="as-bar-get">原按钮</a></div>
  <button id="demo">下载</button><a download href="/wall.webp">下载壁纸</a>
  <span class="as-soon">Windows 版 敬请期待</span><video muted></video>
  <div style="height:1500px"></div><div class="as-install-get"><a class="as-get-main">原按钮</a></div>`;
document.querySelectorAll('.as-get-main,.as-bar-get').forEach((el,i)=>{
  el.href=a.url;
  el.addEventListener('click',()=>{ document.title="已开始下载";window.open(a.url); });
});
document.getElementById('demo').addEventListener('click',e=>{e.target.textContent="已下载"});
"""
REDESIGN = """
import { headline } from 'https://vora.rightkey.studio/assets/text-567.js';
const { message } = await import("./features-890.js");
const [release] = await (await fetch("/agent/releases.json")).json();
const site = document.getElementById("product");
site.innerHTML = `<h1>${headline}</h1><p>${message}</p><span>${release.tag_name}</span>
  <a class="primary" download target="_blank" href="${release.url}"><strong>下载新版</strong></a>
  <a aria-disabled="true" href="${release.url}">尚未开放</a>
  <a href="/assets/cover.webp" download>下载壁纸</a>
  <button id="preview">下载</button><div style="height:1200px"></div>`;
site.addEventListener("pointerdown", () => { document.title = "原操作已触发"; });
site.addEventListener("click", () => { document.title = "原操作已触发"; });
"""
INIT = """
if (window === top) {
  localStorage.setItem('wamx-side','open');
  localStorage.setItem('wamx-theme','light');
  localStorage.setItem('wamx-onboarded-v1','1');
  window.__WAMX_LICENSE_FAKE__={status:{status:'licensed'},meta:{}};
  window.opens=0;
  // 手动触发本次验收的五分钟检查。其他定时器保持正常。
  const interval=window.setInterval;
  window.setInterval=(fn,ms,...rest)=>{
    if(ms===300000) window.pollVora=fn;
    return interval(fn,ms,...rest);
  };
  window.__TAURI__={core:{invoke:async (cmd,...args)=>{
    if(cmd==='open_vora_url'){
      if(args.length) throw Error('unexpected URL');
      opens++;
      if(window.rejectOpen)throw Error('unavailable');
    }
  }}};
}
"""


def check_mark(p, button, brand):
    p.wait_for_timeout(220)
    colors = button.locator("path").evaluate_all("nodes => nodes.map(n => getComputedStyle(n).fill)")
    assert len(colors) == 2 and (colors == ["rgb(238, 238, 238)", "rgb(68, 104, 232)"]
                                 if brand else colors[0] == colors[1]), colors
    assert button.locator("svg").evaluate("el=>getComputedStyle(el).stroke") == "none"


def exercise(browser, base, live, port, framework, shots):
    context = browser.new_context(viewport={"width": 1366, "height": 800}, accept_downloads=False)
    page = context.new_page()
    page.add_init_script(INIT)
    page.set_default_timeout(6000)
    unexpected, pages, parts = [], [], []
    mode = "ok"

    def intercept(route):
        url = route.request.url
        if not live and url.startswith(base + "/api/vora/data/"):
            parts.append(route)
            if len(parts) > 4:
                route.fulfill(body=b"part")
            return
        if url == base + "/api/vora/page":
            revision = route.request.headers.get("x-wamx-vora-revision")
            pages.append(revision)
            if not live:
                if mode == "offline":
                    return route.abort("internetdisconnected")
                if mode == "changed":
                    return route.fulfill(status=409, json={})
                if mode == "timeout":
                    return  # 由宿主的超时计时器终止
                if revision == mode:
                    return route.fulfill(json={"data": {"revision": revision}})
                source = FIXTURE
                if mode == "unknown":
                    source = source.replace("github.com/", "example.invalid/")
                if mode == "button":
                    source += 'document.body.insertAdjacentHTML("beforeend","<button>下载 Vora Agent</button>");'
                if mode == "redirect":
                    source += f'window.location="{base}/trap";'
                snapshot = dict(revision=mode, root="root", releases="[]", assets=[["agent-test.js", source]])
                if mode in ("redesign", "newversion"):
                    snapshot.update(root="product", releases=json.dumps([{
                        "tag_name": "v2" if mode == "redesign" else "v3",
                        "url": "https://github.com/rightkey-studio/vora-agent/releases/download/v2/vora.msi",
                    }]), assets=[
                        ["fresh-123.css", "h1 { color: rgb(44, 88, 196) }"],
                        ["text-567.js", "export const headline='新的官网首页'"],
                        ["features-890.js", "export const message='新功能演示'"],
                        ["landing-234.js", REDESIGN],
                    ])
                return route.fulfill(json={"data": snapshot})
        if url.startswith(base + "/") and "/trap" not in url and ".dmg" not in url:
            return route.continue_()
        if live and re.fullmatch(re.escape(SITE) + r"/assets/[\w.-]+\.(webp|svg|mp4)", url):
            return route.continue_()
        unexpected.append(url)
        route.abort()

    context.route("**/*", intercept)
    page.on("download", lambda item: unexpected.append(item.url))
    page.on("popup", lambda item: unexpected.append("popup"))
    page.on("filechooser", lambda item: unexpected.append("filechooser"))
    page.on("pageerror", lambda error: unexpected.append(str(error)))
    tasks.open_fixture_url(page, base + "/?frame=frameless&glass=brand&shell=tauri")
    page.locator("#splash").wait_for(state="hidden")
    rail = page.locator(RAIL)
    expect(rail).to_have_attribute("aria-label", "Vora Agent")
    check_mark(page, rail, False)
    rail.hover()
    check_mark(page, rail, True)
    page.locator('[aria-label="任务后台"].rail-btn').click()
    assert not pages
    if not live:
        tid = tasks.create_task(port, framework, "Vora 切页验证", 3, ["9:16"])
        tasks.wait_task(port, tid, ready=lambda t: t["status"] == "running", timeout=10)
    rail.press("Enter")
    page.mouse.move(2, 2)
    expect(page.locator(".vora-host")).not_to_have_attribute("inert", "", timeout=25000)
    expect(rail).to_have_attribute("aria-current", "page")
    check_mark(page, rail, True)
    assert not page.locator(".content-head:visible,.panel-toggle:visible").count()
    assert page.locator("#sidePanel").evaluate("el=>el.inert")
    page.keyboard.press("Control+Shift+s")
    assert page.evaluate("localStorage.getItem('wamx-side')") == "open"
    print("PASS 首次进入才加载、品牌色、键盘进入与筛选偏好")
    iframe = page.locator(".vora-host iframe")
    expect(iframe).to_have_attribute("sandbox", "allow-scripts")
    frame = iframe.element_handle().content_frame()
    hero = frame.locator(".as-hero-copy a.as-get-main")
    bar = frame.locator(".as-bar-get")
    end = frame.locator(".as-install-get a.as-get-main")
    for el in (hero, bar, end):
        expect(el).to_have_text(LABEL)
        assert not el.get_attribute("href")
    expect(frame.locator(".as-soon").first).to_contain_text("敬请期待")
    assert frame.evaluate("""async base=>{
      let blocked=0;
      try{void parent.document;}catch{blocked++}
      try{void localStorage.length;}catch{blocked++}
      try{await fetch(base+"/trap");}catch{blocked++}
      try{const x=new XMLHttpRequest();x.open("GET",base+"/trap",false);x.send();}catch{blocked++}
      parent.postMessage({type:'open'},'*');
      return [blocked,origin,typeof __TAURI__,window.open("about:blank")];
    }""", base) == [4, "null", "undefined", None]
    hero.evaluate("a=>a.click()")
    if not live:
        frame.evaluate("""() => {
            const picker = document.createElement("input");
            picker.type = "file";
            document.body.append(picker);
            for (const path of ["unlisted.png", "hidden.dmg"]) {
                const image = new Image();
                image.src = "https://vora.rightkey.studio/assets/" + path;
            }
        }""")
        frame.locator('input[type="file"]').click()
        assert not unexpected, unexpected
        frame.locator("#demo").click()
        expect(frame.locator("#demo")).to_have_text("已下载")
        expect(frame.get_by_text("下载壁纸")).to_have_attribute("aria-disabled", "true")
        # 保持首批请求在途，检查动画没有占满本地服务连接。
        frame.evaluate("""() => {
            window.loadingParts = Promise.all(Array.from({length:12}, () =>
                fetch('/agent-media/vora-cup/parts/coffee.webp').then(r=>r.ok)));
        }""")
        page.wait_for_timeout(300)
        assert len(parts) == 4, len(parts)
        assert page.evaluate("fetch('/api/health',{signal:AbortSignal.timeout(2000)}).then(r=>r.ok)")
        for request in parts[:4]:
            request.fulfill(body=b"part")
        assert frame.evaluate("loadingParts") == [True] * 12
        print("PASS 动画并发上限为 4，首批等待期间本地接口可用")
    page.wait_for_timeout(300)
    assert page.evaluate("opens") == 0
    print("PASS 父窗口、存储、回环、IPC、弹窗、伪造消息及脚本点击隔离")
    hero.dblclick()
    page.wait_for_timeout(1300)
    assert page.evaluate("opens") == 1
    frame.evaluate("scrollTo({top:1100,behavior:'instant'})")
    if live:
        expect(frame.locator(".as-bar")).to_have_attribute("data-on", "true")
    bar.press("Enter")
    page.wait_for_timeout(1300)
    assert page.evaluate("opens") == 2
    end.press("Space")
    page.wait_for_timeout(1300)
    assert page.evaluate("opens") == 3
    assert "已开始下载" not in frame.locator("body").inner_text() + frame.title()
    assert not unexpected, unexpected
    print("PASS 首屏双击、滚动顶栏 Enter、页尾空格均只调用一次，无安装包、下载、弹窗或成功提示")
    if not live:
        frame.evaluate("""()=>{
            const a=document.querySelector('.as-install-get a');
            a.target='_blank'; a.download='install.dmg'; a.textContent='重新下载';
            a.href='https://github.com/rightkey-studio/vora-agent/releases/download/v1.0/test.dmg';
        }""")
        expect(end).to_have_text(LABEL)
        assert end.evaluate("a=>!a.hasAttribute('target')&&!a.hasAttribute('download')&&!a.hasAttribute('href')")
        end.click()
        page.wait_for_function("opens===4")
        assert page.evaluate("opens") == 4, page.evaluate("opens")
        done = tasks.wait_task(port, tid, timeout=55)
        assert done["status"] == "done" and len(tasks.get_results(port, tid)) == 3, done.get("log", done["status"])
        print("PASS 动态下载链接，后台真实任务在 Vora 页完成 3/3")
    frame.evaluate("window.retained=true;scrollTo({top:900,behavior:'instant'})")
    assert frame.evaluate("scrollY") > 0
    page.locator(".rail-btn[aria-label=素材库]").click()
    assert not page.locator("#sidePanel").evaluate("el=>el.inert")
    page.locator('[data-page=lib] .panel-toggle').click()
    page.locator('.rail-btn[aria-label=更多]').click()
    page.locator("#sideMore").get_by_text("停靠到底部").click()
    page.set_viewport_size({"width": 1024, "height": 700})
    page.evaluate("document.documentElement.dataset.theme='dark'")
    dock = page.locator(DOCK)
    dock.hover()
    check_mark(page, dock, True)
    expect(page.locator(".dock-tip")).to_have_text("Vora Agent")
    assert page.locator(".dock-item.n1").get_attribute("aria-label") == "任务后台"
    with page.expect_response(base + "/api/vora/page", timeout=23000) as refreshed:
        dock.click()
    assert refreshed.value.ok
    assert refreshed.value.json()["data"] == {"revision": pages[1]}
    page.mouse.move(1, 1)
    check_mark(page, dock, True)
    assert not page.locator(".dock [aria-controls=sidePanel]").count()
    assert frame.evaluate("retained && scrollY===0") and len(pages) == 2 and not pages[0] and pages[1]
    assert frame.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
    expect(hero).to_have_text(LABEL)
    page.locator(".access-update").click()
    expect(page.locator(".update-card")).to_be_visible()
    assert page.locator(".app-shell").evaluate("el=>el.inert")
    page.keyboard.press("Escape")
    page.locator(".dock-item[aria-label=素材库]").click()
    assert page.locator("#sidePanel").evaluate("el=>el.inert")
    assert page.evaluate("localStorage.getItem('wamx-side')") == "collapsed"
    check_mark(page, dock, False)
    print("PASS 浮坞与浅深主题、最小窗口、弹窗层级、回顶复用、两种筛选状态恢复")
    if not live:
        dock.click()
        page.evaluate("window.rejectOpen=true")
        hero.click()
        expect(page.locator(".vora-status")).to_contain_text("默认浏览器")
        page.evaluate("window.rejectOpen=false")
        browser_button = page.get_by_role("button", name="用浏览器打开官网 ↗")
        browser_button.evaluate("el=>el.click()")
        assert page.evaluate("opens") == 5
        browser_button.dblclick()
        assert page.evaluate("opens") == 6
        retry = page.get_by_role("button", name="重试", exact=True)
        for mode, message in (("offline", "检查网络"), ("changed", "官网已更新"), ("unknown", "官网已更新"),
                              ("button", "官网已更新"), ("redirect", "官网已更新"),
                              ("timeout", "加载超时")):
            retry.click()
            expect(page.locator(".vora-status")).to_contain_text(message, timeout=24000)
            expect(browser_button).to_be_visible()
            assert not iframe.count()
            if shots and mode == "offline":
                page.screenshot(path=str(shots / "offline.png"))
        mode = "ok"
        retry.click()
        expect(page.locator(".vora-host")).not_to_have_attribute("inert", "")
        assert page.evaluate("opens") == 6
        print("PASS 默认浏览器失败、离线、禁嵌、下载地址或控件不兼容、自导航拦截、真实超时、重试及恢复")
        page.locator(".dock-item[aria-label=素材库]").click()
        mode = "redesign"
        dock.click()
        updated = page.frame_locator(".vora-host iframe:visible")
        page.wait_for_function("document.querySelectorAll('.vora-host iframe').length===1 && !document.querySelector('.vora-host iframe').inert")
        expect(updated.locator("h1")).to_have_text("新的官网首页")
        expect(updated.locator("h1")).to_have_css("color", "rgb(44, 88, 196)")
        expect(updated.locator("p")).to_have_text("新功能演示")
        expect(updated.locator("#product span")).to_have_text("v2")
        expect(updated.locator("a.primary")).to_have_text(LABEL)
        expect(updated.get_by_text("尚未开放")).to_have_attribute("aria-disabled", "true")
        expect(updated.locator("#preview")).to_have_text("下载")
        assert pages[-1] == "ok" and not updated.locator("a[href],a[download],a[target]").count()
        updated.locator("a.primary").click()
        page.wait_for_function("opens===7")
        assert page.frames[1].title() != "原操作已触发"
        if shots:
            page.screenshot(path=str(shots / "redesign.png"))
        print("PASS 重新进入时自动同步新入口、新类名、文案、样式、挂载点、静态及动态模块和单个 MSI 按钮")
        mode = "newversion"
        count = len(pages)
        page.frames[1].evaluate("scrollTo(0,500)")
        page.evaluate("pollVora()")
        page.wait_for_timeout(300)
        assert len(pages) == count
        page.frames[1].evaluate("scrollTo(0,0)")
        page.evaluate("pollVora()")
        expect(updated.locator("#product span")).to_have_text("v3")
        assert pages[-1] == "redesign" and len(pages) == count + 1
        print("PASS 模拟定时检查，滚动阅读时不打断，回顶后仅版本信息变动也能更新")
        page.wait_for_timeout(1300)
        page.evaluate("""() => {
          delete window.__TAURI__;
          delete document.documentElement.dataset.shell;
          window.tabs = [];
          window.open=(...args)=>tabs.push(args);
        }""")
        updated.locator("a.primary").dblclick()
        page.wait_for_function("tabs.length")
        assert page.evaluate("tabs") == [[SITE + "/agent", "_blank", "noopener,noreferrer"]]
        print("PASS 无桌面桥的本地浏览器预览仅发出一次无来源信息的普通官网请求")
        mode = "changed"
        page.evaluate("pollVora()")
        expect(page.locator(".vora-status")).to_contain_text("官网已更新")
        assert not iframe.count() and len(page.evaluate("tabs")) == 1
        print("PASS 新增禁嵌限制时撤下已加载的旧页面，不自行跳转")
    assert not unexpected, unexpected
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        tasks.CACHE = root = Path(tmp).resolve()
        lib = root / "library"
        lib.mkdir()
        os.environ.update(WAMX_UPDATE_DISABLE="1", WAMX_JY_SESSION="", QCMIX_DATA_ROOT=str(root / "data"))
        port = tasks.free_port()
        # 在临时服务启动前准备样本，让真实迁移过程登记素材的文件身份。
        if not args.live:
            seed_minimal_library(lib)
        with tasks.clip_server(lib, port), sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                exercise(browser, f"http://127.0.0.1:{port}", args.live, port, 1, args.shots)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
