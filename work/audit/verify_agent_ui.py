"""Offline UI regression. The fake desktop bridge contains no valid pairing material."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright, expect
import verify_p0_task_status as fixture

INIT = """
if(window===top){
  localStorage.setItem('wamx-onboarded-v1','1');
  localStorage.setItem('wamx-motion','reduce');
  localStorage.setItem('wamx-transparency','solid');
  window.__WAMX_LICENSE_FAKE__={status:{status:'licensed'},meta:{}};
  window.events=[];
  window.testState={state:'unpaired',paired:false,permissions:['read'],roots:[],logs:[],error:''};
  window.draft={draft_id:'f'.repeat(32),revision:1,name:'样片一',items:[{framework_id:1,count:1,ratios:['9:16']}]};
  window.__TAURI__={core:{invoke:async(cmd,data)=>{
    if(cmd==='plugin:dialog|open'&&data.options.directory)return ['/isolated/当天 拍摄'];
    if(cmd!=='agent_manage')return null;
    const {action:a,payload:p}=data,s=window.testState;
    window.events.push(a);
    if(a==='pair'||a==='save'){
      if(!p.permissions.includes('read'))throw '缺少基础授权';
      Object.assign(s,p,{paired:true,state:'waiting'});
    }
    if(a==='pair'||a==='config')return {...s,config:'{"placeholder":"TEST_CONFIG_ONLY"}'};
    if(a==='pause')s.state='paused';
    if(a==='resume')s.state='offline';
    if(a==='revoke')Object.assign(s,{state:'unpaired',paired:false,permissions:['read'],roots:[]});
    if(a==='drafts')return {items:[draft],total:1};
    if(a==='draft_save')return window.draft={...p,revision:2};
    if(a==='plan_preview')return {plan_id:'test-plan',blocked:false,rows:[
        {framework_name:'合成',ratio:'9:16',count:1,capacity:4,shortfall:0,suggestions:[]}]};
    if(a==='task_submit'&&p.plan_id==='test-plan')return {task_id:7};
    return s;
  }}};
}
"""


def exercise(browser, base, mode, shots):
    width, height = (1024, 700) if mode == "dark" else (1366, 800)
    with browser.new_context(viewport=dict(width=width, height=height), color_scheme=mode,
                             reduced_motion="reduce", service_workers="block") as context:
        p = context.new_page()
        p.set_default_timeout(5500)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.add_init_script(INIT)
        fixture.open_fixture_page(p, base)
        p.get_by_role("button", name="设置", exact=True).click()
        row = p.locator(".agent-set-row")
        expect(row).to_contain_text("连接")
        assert row.evaluate("""r=>r.previousElementSibling.textContent.includes('在线热更新')
                        &&r.nextElementSibling.textContent.includes('主题')""")
        if shots:
            p.screenshot(path=shots / f"{mode}-settings.png")
        row.get_by_role("button").click()
        panel = p.locator(".agent-modal")

        def click(text):
            panel.get_by_role("button", name=text, exact=True).click()

        def check_fit():
            assert panel.locator(".agent-modal-box").evaluate("""box=>{
                const b=box.getBoundingClientRect(),body=box.querySelector('.agent-body');
                return b.left>=0 && b.top>=0 && b.right<=innerWidth+1 && b.bottom<=innerHeight+1
                    && body.clientHeight>130 && body.scrollWidth <= body.clientWidth+2;
            }""")

        expect(panel).to_be_visible()
        expect(p.locator("#settingsPop")).to_be_hidden()
        expect(panel.locator("input:checked")).to_have_count(1)
        check_fit()
        assert panel.locator(".agent-section").first.evaluate("el=>el.scrollHeight<=el.clientHeight+2")
        if shots:
            p.screenshot(path=shots / f"{mode}-pair.png")
        assert not p.evaluate("events.includes('pair')")
        p.keyboard.press("Tab")
        assert panel.evaluate("el=>el.contains(document.activeElement)")
        click("授权并生成配置")
        expect(panel.locator("textarea")).to_have_value('{"placeholder":"TEST_CONFIG_ONLY"}')
        assert p.evaluate("testState.permissions.join()") == "read"
        p.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        assert not p.evaluate("JSON.stringify(localStorage).includes('TEST_CONFIG_ONLY')")
        p.get_by_role("button", name="设置", exact=True).click()
        expect(row).to_contain_text("管理")
        row.get_by_role("button").click()
        expect(panel.locator("textarea")).to_have_count(0)
        p.evaluate("testState.state='connected'")
        click("检测")
        expect(panel).to_contain_text("已连接")
        if mode == "light":
            panel.get_by_text("导入指定目录", exact=True).click()
            expect(panel.get_by_role("button", name="保存权限")).to_be_disabled()
            click("添加目录")
            expect(panel).to_contain_text("当天 拍摄")
            panel.locator(".agent-perm-featured").click()
            click("保存权限")
            p.wait_for_function("testState.permissions.includes('render') && testState.roots.length===1")
            panel.locator(".agent-section-head", has_text="草稿检查").click()
            panel.get_by_role("option").first.click()
            field = panel.locator("#agent-draft-name-input")
            field.fill("复核")
            p.keyboard.press("Escape")
            click("继续编辑")
            expect(field).to_have_value("复核")
            expect(panel.get_by_role("button", name="预检计划")).to_be_disabled()
            click("保存草稿")
            click("预检计划")
            click("提交出片任务")
            expect(panel).to_contain_text("已提交出片任务")
            assert p.evaluate("events.filter(x=>x==='task_submit').length") == 1
        click("暂停")
        expect(panel).to_contain_text("已暂停")
        click("恢复")
        expect(panel).to_contain_text("离线")
        click("撤销")
        assert not p.evaluate("events.includes('revoke')")
        click("确认撤销")
        expect(panel).to_contain_text("未配对")
        check_fit()
        p.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        assert not errors, errors
        print("PASS", mode, width, height, "position, keyboard, pairing, privacy, status, pause, revoke")


def main():
    shots = os.environ.get("WAMX_AGENT_SHOTS")
    if shots:
        shots = Path(shots)
        shots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        fixture.CACHE = root = Path(tmp).resolve()
        port = fixture.free_port()
        os.environ["WAMX_UPDATE_DISABLE"] = "1"
        with fixture.clip_server(root / "library", port), sync_playwright() as pw, pw.chromium.launch() as browser:
            for mode in ("dark", "light"):
                exercise(browser, f"http://127.0.0.1:{port}", mode, shots)


if __name__ == "__main__":
    main()
