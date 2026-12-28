// macOS 临时 WKWebView 回归。只加载由同目录 Python 夹具建立的本地服务。
import AppKit
import WebKit

let application = NSApplication.shared
application.setActivationPolicy(.accessory)
let directory = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let port = Int(CommandLine.arguments[1])!
let pageURL = URL(string: "http://127.0.0.1:\(port)/?frame=frameless&glass=brand")!
let content = NSRect(x: 0, y: 0, width: 1024, height: 700)
let configuration = WKWebViewConfiguration()
configuration.websiteDataStore = .nonPersistent()
let view = WKWebView(frame: content, configuration: configuration)
let window = NSWindow(contentRect: content, styleMask: [.titled], backing: .buffered, defer: false)
window.title = "WAMX 临时测试 · WKWebView"
window.contentView = view
window.isReleasedWhenClosed = false
// 只提升短时测试窗，不切换活动应用。保留系统遮挡和页面可见性两套实测。
window.level = .floating
let visibilityObserver = NotificationCenter.default.addObserver(
    forName: NSWindow.didChangeOcclusionStateNotification, object: window, queue: .main
) { _ in
    MainActor.assumeIsolated {
        print("WEBKIT_WINDOW ms=\(Int(Date().timeIntervalSince1970 * 1000)) visible=\(window.occlusionState.contains(.visible)) active=\(application.isActive)")
    }
}

// 仅操作网页的公开 DOM。视频位置来自 AVFoundation 驱动的 HTMLVideoElement。
let common = #"""
const find = s => document.querySelector(s);
const sleep = t => new Promise(resolve => setTimeout(resolve,t));
async function wait(test,label) {
  for (let i=0;i<180;i++) {
    if (test()) return;
    await sleep(50);
  }
  throw Error(label + ' | ' + document.body.innerText.slice(-400));
}
function check(value,label) { if (!value) throw Error(label); }
function click(s) {
  const target = find(s);
  check(target && !target.disabled && target.getClientRects().length,'按钮不可用 '+s);
  target.click();
}
function input(el,value) {
  el.value = value;
  el.dispatchEvent(new Event('input',{bubbles:true}));
  el.dispatchEvent(new Event('change',{bubbles:true}));
}
function range(a,b) {
  const fields = document.querySelectorAll('.clip-step input');
  input(fields[0],a); input(fields[1],b);
}
function button(box,text) {
  const el = [...document.querySelectorAll(box+' button')].find(b=>b.textContent.trim()===text);
  check(el && !el.disabled && el.getClientRects().length,'按钮不可用 '+text);
  el.click();
}
function escapeKey() {
  document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
}
const video = ()=>find('.review video');
const now = ()=>find('.video-now')?.textContent;
const log = message=>window.evidence.push(message);
"""#

@MainActor
func screenshot(_ name: String) async throws {
    let image = try await view.takeSnapshot(configuration:nil)
    let data = NSBitmapImageRep(data:image.tiffRepresentation!)!.representation(using:.png, properties:[:])!
    try data.write(to:directory.appendingPathComponent(name+".png"))
}

@MainActor
func runPage(_ source: String) async throws {
    let wrapped = common + "\ntry {\n" + source + "\n} catch (e) { return 'FAIL ' + String(e); }\nreturn 'PASS';"
    let result = try await view.callAsyncJavaScript(wrapped, arguments:[:], in:nil, contentWorld:.page)
    guard let outcome = result as? String, outcome == "PASS" else {
        throw NSError(domain:"WAMXTest", code:1, userInfo:[NSLocalizedDescriptionKey:String(describing:result)])
    }
}

@MainActor
final class Audit: NSObject, WKNavigationDelegate {
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        Task { @MainActor in
            do {
                try await runPage(#"""
                window.evidence = [];
                log({ua:navigator.userAgent,width:innerWidth,height:innerHeight,fullscreen:!!document.fullscreenEnabled});
                await wait(()=>find('.media-collection .card') && !find('#splash'),'未加载素材库');
                find('.media-collection .card').dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));
                await wait(()=>video()?.readyState>=2,'系统解码未就绪');
                const v=video(); v.pause(); v.currentTime=12.37;
                await wait(()=>!v.seeking && now()==='00:12.37','无法定位 12.37');
                button('.review-head','裁剪');
                await wait(()=>find('#trim-title'),'无法进入裁剪');
                check(v===video() && v.paused && document.querySelectorAll('video').length===1,'播放器被替换');
                check(now()==='00:12.37' && find('.clip-step input').value==='0.00','进度或入点错误');
                log({same_player:v===video(),position:v.currentTime,clock:now(),width:v.videoWidth,height:v.videoHeight});
                const rail=find('.ui-trim-track'), box=rail.getBoundingClientRect();
                rail.dispatchEvent(new PointerEvent('pointermove', {bubbles:true,pointerType:'mouse',
                  clientX:box.x+box.width/2,clientY:box.y+8}));
                await wait(()=>find('.ui-scrub-peek img')?.naturalWidth>0,'未解码悬停帧');
                check(v.paused && now()==='00:12.37','悬停改变播放进度');
                log({scrub:find('.ui-scrub-peek').innerText,frame:find('.ui-scrub-peek img').naturalWidth});
                rail.dispatchEvent(new PointerEvent('pointerleave'));
                range('1.23','4.56');
                await wait(()=>find('.clip-summary strong').textContent.includes('00:03.33') && !v.seeking,'选段长度');
                // 窗口被完全遮挡时播放器会主动暂停。记录现场，禁止自动恢复播放掩盖失败。
                const trace=[];
                await wait(()=>document.visibilityState==='visible','选段开始前测试页被遮挡');
                const sample = e => trace.push({event:e.type,ms:Math.round(performance.now()),wall:Date.now(),
                    hidden:document.hidden,t:v.currentTime,paused:v.paused,seeking:v.seeking,
                    ready:v.readyState,error:v.error?.code,clock:now()});
                const events=['play','playing','pause','waiting','stalled','error','seeked'];
                document.addEventListener('visibilitychange',sample);
                for(const name of events) v.addEventListener(name,sample);
                try {
                    sample({type:'before'});
                    button('.clip-summary','预览选段');
                    await wait(()=>!v.paused && v.currentTime>=1.23 && v.currentTime<4.56,'选段未开始播放');
                    await wait(()=>v.paused && !v.seeking && now()==='00:04.56','选段未按出点停止');
                    sample({type:'after'});
                    check(!trace.some(x=>x.hidden),'预览期间测试页不可见');
                    log({preview_end:v.currentTime,clock:now(),trace});
                } catch (error) {
                    sample({type:'failure'});
                    throw Error(String(error)+' preview='+JSON.stringify(trace));
                } finally {
                    document.removeEventListener('visibilitychange',sample);
                    for(const name of events) v.removeEventListener(name,sample);
                }
                """#)
                try await screenshot("webkit-trim")
                try await runPage(#"""
                click('.video-controls [aria-label="全屏"]');
                await wait(()=>find('.video-controls [aria-label="退出全屏"]'),'系统未响应全屏请求');
                const player=find('.video-player'), rect=player.getBoundingClientRect();
                log({expanded:player.classList.contains('expanded'),width:rect.width,height:rect.height});
                check(rect.width>=innerWidth-2 && rect.height>=innerHeight-2,'未覆盖窗口 '+JSON.stringify(rect));
                """#)
                try await screenshot("webkit-expanded")
                try await runPage(#"""
                if (find('.video-player.expanded')) escapeKey();
                else click('.video-controls [aria-label="退出全屏"]');
                await wait(()=>find('.video-controls [aria-label="全屏"]') && find('#trim-title'),'未正常退出全屏');
                check(now()==='00:04.56','退出全屏丢失进度');
                button('.clip-actions','保存为新片段');
                await wait(()=>find('.clip-entry'),'在素材库保存失败');
                button('.clip-actions','完成');
                await wait(()=>!find('#trim-title') && now()==='00:12.37','未恢复审片进度');
                log({restored:video().currentTime});
                escapeKey();
                await wait(()=>!find('.review') && document.querySelectorAll('.media-collection .card').length===2,'素材库条数');
                find('.media-collection .card').dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));
                await wait(()=>video()?.readyState>=2 && find('.video-total').textContent==='00:03.33','引用片段预览错误');
                log({clip_duration:find('.video-total').textContent});
                escapeKey();
                await wait(()=>!find('.review'),'关闭查看器失败');
                click('.rail [aria-label="框架库"]');
                await wait(()=>find('.cand .ctrim'),'未找到候选卡剪刀');
                click('.cand .ctrim');
                await wait(()=>video()?.readyState>=2 && find('#trim-title'),'候选裁剪播放器');
                range('1.23','4.56'); await sleep(100);
                button('.clip-actions','保存并继续裁剪');
                await wait(()=>find('.clip-group select'),'未能接替候选');
                range('6.20','9.80'); input(find('.clip-group select'),'b'); await sleep(100);
                button('.clip-actions','保存并继续裁剪');
                await wait(()=>document.querySelectorAll('.clip-entry').length===2,'未能追加 B 组');
                check(find('.clip-group select').value==='','追加未重置为未分配');
                log({groups_after_second:[...document.querySelectorAll('.clip-entry small:last-child')].map(el=>el.textContent),next_group:find('.clip-group select').value});
                range('1.24','4.56'); await sleep(150);
                """#)
                try await screenshot("webkit-candidate")
                try await runPage(#"""
                button('.clip-actions','保存为新片段');
                await wait(()=>!find('.review') && find('.ctrim-note')?.textContent.includes('00:01.23'),'候选保存反馈');
                check(!find('video'),'关闭后仍有视频');
                log({remaining_players:document.querySelectorAll('video').length});
                click('.rail [aria-label="素材库"]');
                await wait(()=>document.querySelectorAll('.media-collection .card').length>=2,'未返回素材库');
                button('.lib-strip','多选');
                await wait(()=>[...document.querySelectorAll('.lib-footer button')].some(b=>b.textContent.trim()==='全选'),'未进入多选');
                button('.lib-footer','全选');
                const selector='.lib-selection-dock';
                await wait(()=>find(selector+' button'),'未显示多选操作栏');
                const bar=find(selector), tools=[...bar.querySelectorAll('button')];
                check(tools.length===7,'多选操作数量异常');
                const center=el=>{const r=el.getBoundingClientRect();return r.x+r.width/2};
                await sleep(350);
                const delta=center(bar)-center(find('.lib-sheet'));
                check(Math.abs(delta)<1,'多选操作栏未在素材内容区居中');
                const tag=tools[1], icon=tag.querySelector('svg');
                const before=icon.getBoundingClientRect(), hit=tag.getBoundingClientRect();
                const x=center(tag), y=hit.top+hit.height/2;
                check(document.elementFromPoint(x,y)?.closest('button')===tag,'标签按钮被覆盖');
                tag.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,pointerType:'mouse',clientX:x,clientY:y}));
                await sleep(380);
                const zoom=icon.getBoundingClientRect().width/before.width;
                const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
                check(Math.abs(zoom-(reduced?1:1.4))<.025,'悬停倍率异常 '+zoom);
                log({selectionDock:tools.map(b=>b.getAttribute('aria-label')),delta,zoom});
                """#)
                try await screenshot("webkit-selection-dock")
                try await runPage(#"""
                click('.lib-selection-dock [aria-label="添加标签"]');
                await wait(()=>find('#batch-tag-title'),'未打开批量打标签');
                escapeKey();
                await wait(()=>!find('#batch-tag-title'),'未关闭批量打标签');
                click('.lib-selection-dock [aria-label="更多操作"]');
                await wait(()=>find('.lib-popup button'),'未打开更多操作');
                const menu=find('.lib-popup').getBoundingClientRect();
                check(menu.top>=0 && menu.bottom<=find('.lib-selection-dock').getBoundingClientRect().top+1,'更多浮层覆盖操作栏');
                find('.lib-popup button').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
                await wait(()=>!find('.lib-popup') && document.activeElement===find('.lib-selection-dock [aria-label="更多操作"]'),'未归还焦点');
                button('.lib-strip','完成');
                await wait(()=>!find('.lib-selection-dock'),'未退出多选');
                const body=find('[data-page=lib] .content-body'), bounds=body.getBoundingClientRect();
                const bytes=await (await fetch('/api/media/1/file')).arrayBuffer();
                const dt=new DataTransfer();
                for (const data of [bytes,new Uint8Array([0,1]),bytes]) {
                  dt.items.add(new File([data],'系统 投递.mp4',{type:'video/mp4'}));
                }
                const send=XMLHttpRequest.prototype.open;
                let posts=0;
                XMLHttpRequest.prototype.open=function(method,url,...rest) {
                  if (method==='POST' && url.startsWith('/api/upload')) ++posts;
                  return send.call(this,method,url,...rest);
                };
                for (const name of ['dragenter','dragover','drop','drop']) {
                  body.dispatchEvent(new DragEvent(name,{bubbles:true,cancelable:true,dataTransfer:dt,
                    clientX:bounds.x+40,clientY:bounds.y+40}));
                }
                await wait(()=>document.querySelectorAll('.ui-ingest-item.is-ok').length===2 &&
                    find('.ui-ingest-item.is-err'),'WKWebView 投递结果不符');
                check(posts===1,'重复投递 '+posts);
                log({dom_drop:true,posts,done:2,failed:1,devicePixelRatio});
                XMLHttpRequest.prototype.open=send;
                """#)
                let answer = try await view.evaluateJavaScript("JSON.stringify(window.evidence)")
                print("WEBKIT_JSON " + (answer as! String))
                window.orderOut(nil)
                exit(0)
            } catch {
                print("WEBKIT_ERROR \((error as NSError).userInfo)")
                try? await screenshot("webkit-failure")
                exit(1)
            }
        }
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        print("WEBKIT_ERROR \(error)")
        exit(1)
    }
}

let audit = MainActor.assumeIsolated { Audit() }
view.navigationDelegate = audit
window.center()
// WKWebView 会暂停被完全遮挡窗口的播放。仅显示本次隔离窗口，保留原活动应用。
window.orderFrontRegardless()
view.load(URLRequest(url:pageURL))
DispatchQueue.main.asyncAfter(deadline:.now()+65) { print("WEBKIT_ERROR timeout"); exit(1) }
application.run()
