"""异机可选的剪映交付 UI 验收。用仓库内 Vue 和真实模板，模拟队列与系统回执。

只测试预览、选择快照与前端派发策略，不访问现有服务、素材库或剪映。
"""
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

WEB = Path(__file__).resolve().parents[2] / "web"
STATIC = WEB / "static"
SELECTED = [1003, 1017, 1035, 1068, 1092]

MOCK = r"""
window.calls = [];
window.deliveries = [];
window.jobs = {};
window.__TAURI__ = {core: {async invoke(command, args) {
  deliveries.push([command, args]);
  if (vm.failOpen) throw "协议未注册";
  jobs[args.jobId].items.find(row => row.id === args.rid).state = "sent";
}}};
window.vm = Vue.createApp({
  mixins: [jianyingWorkspace],
  data() {
    return {
      nav: "task", taskTab: "r", resSelMode: true, taskSel: { id: 7 },
      taskPreviewItem: { task_id: 8, id: 724 }, taskResults: Array(100), resSelected: [],
      failOpen: false, desktop: true, isMac: true, missing: 0, free: 99999999, hold: false,
    };
  },
  methods: {
    isDesktopShell() { return this.desktop; },
    focusFirstInModal() {}, showToast() {},
    askConfirm() {
      if (window.deferConfirm) return new Promise(resolve => { window.answerConfirm = resolve; });
      return true;
    },
    fmtSize(n) { return n + " bytes"; }, errText(e) { return e.message; },
    async api(path, {body} = {}) {
      calls.push([path, JSON.parse(JSON.stringify(body || {}))]);
      const [, , area, key, rid, op] = path.split("/");
      if (area === "tasks") {
        const items = body.ids.map(id => ({id, name: "样片" + id, bytes: 8192,
          warnings: ["核对字幕"], error: id === this.missing ? "缺少主轨" : ""}));
        if (op === "preview") {
          const repeat = Object.values(jobs).some(job => job.task_id === Number(key)
            && job.items.some(item => item.path && body.ids.includes(item.id)));
          return {items, total_bytes: items.length * 8192, free_bytes: this.free, token: "p", repeat};
        }
        if (op !== "start" || body.token !== "p") throw Error("错误的启动参数");
        const job_id = String(Object.keys(jobs).length + 1).padStart(32, "0");
        for (const i of items) {
          i.state = i.error ? "failed" : this.hold ? "packing" : "ready";
          if (i.state === "ready") i.path = "C:\\样片 #" + i.id + ".otioz";
        }
        jobs[job_id] = {job_id, task_id: Number(key), items};
        return structuredClone(jobs[job_id]);
      }
      if (area !== "jianying") throw Error("意外请求");
      if (op === "cancel") jobs[key].items.find(i => i.id === Number(rid)).state = "cancelled";
      else if (window.failStatus) throw Error("模拟状态查询失败");
      return structuredClone(jobs[key]);
    },
  },
}).mount("#app");
"""


def prepare(browser):
    html = (WEB / "index.html").read_text(encoding="utf-8")
    one = re.search(r'<button\b[^>]*ref="jyPreviewButton".*?</button>', html, re.S).group()
    batch = re.search(r'<footer class="lib-footer res-selection-footer".*?</footer>', html, re.S).group()
    panel = html.split('<!-- 单条和多选共用预检。', 1)[1].split("-->", 1)[1].split("<!--", 1)[0]
    page = browser.new_page(viewport={"width": 1024, "height": 700})
    page.route("**/*", lambda route: route.abort())
    # 使用真实的页脚父容器，让浮坞在成片网格上方展开。
    page.set_content(f'<div id="app"><div class="task-side-panel">'
                     f'{one}<div class="pane-pad"></div>{batch}</div>{panel}</div>')
    for style in ["tokens.css", "style.css", "library.css", "results.css"]:
        page.add_style_tag(path=STATIC / style)
    for script in ["vendor/vue.global.prod.js", "jianying.js"]:
        page.add_script_tag(path=STATIC / script)
    page.add_script_tag(content=MOCK)
    return page


def check_delayed_status(browser):
    """在下一次轮询失败时核对操作按钮，再检查确认期间有状态变更的情况。"""
    p = prepare(browser)
    # 预置四份已生成、暂停自动发送的包，以便独立检查每种状态。
    p.evaluate("""async () => {
      vm.desktop = false;
      await vm.jyPreview(7, [51, 52, 53, 54]);
      vm.jyCheck.acknowledged = true;
      await vm.jyStart();
      vm.desktop = true;
      window.job = vm.jyJobs[0];
    }""")
    p.wait_for_function("!job.refresh && !vm.jyPolling")
    rows = p.locator(".jy-row")
    sent, cancelled, changed, unknown = [rows.nth(i) for i in range(4)]
    p.evaluate("""async () => {
      window.failStatus = true;
      job.paused = false;
      await vm.jyDispatch(job, job.items[0]);
      await vm.jyTick();
    }""")
    expect(sent.get_by_text("已发起导入", exact=True)).to_be_visible()
    expect(sent.get_by_text("继续发送", exact=True)).to_have_count(0)
    expect(sent.get_by_text("取消", exact=True)).to_have_count(0)
    cancelled.get_by_text("取消", exact=True).click()
    expect(cancelled.get_by_text("正在取消…", exact=True)).to_be_visible()
    expect(cancelled.locator("button").filter(has_text="发送")).to_have_count(0)
    expect(cancelled.get_by_text("取消", exact=True)).to_have_count(0)

    p.evaluate("vm.failOpen = true")
    unknown.get_by_text("继续发送", exact=True).click()
    expect(unknown.get_by_text("状态待核对", exact=True)).to_be_visible()
    expect(unknown.locator("button").filter(has_text="发送")).to_have_count(0)
    expect(unknown.get_by_text("取消", exact=True)).to_have_count(0)
    p.evaluate("vm.failOpen = false; window.failStatus = false; vm.jyTick()")
    expect(cancelled.get_by_text("已取消", exact=True)).to_be_visible()
    expect(unknown.get_by_text("继续发送", exact=True)).to_be_visible()

    p.evaluate("window.deferConfirm = true")
    changed.get_by_text("继续发送", exact=True).click()
    p.evaluate("""async () => {
      jobs[job.job_id].items[2].state = "sent";
      job.refresh = true;
      await vm.jyTick();
      window.answerConfirm(true);
      window.deferConfirm = false;
    }""")
    expect(changed.get_by_text("重新发送", exact=True)).to_be_enabled()
    assert p.evaluate("deliveries.length") == 2
    sent.get_by_text("重新发送", exact=True).click()
    assert [(a["rid"], a["retry"]) for _, a in p.evaluate("deliveries")] == [
        (51, False), (54, True), (51, True),
    ]
    p.close()


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        p = prepare(browser)
        queue = p.locator(".jy-box")
        batch = p.get_by_role("toolbar", name="成片批量操作").get_by_role("button", name="发送到剪映")
        expect(p.locator(".res-footer-count")).to_contain_text("已选 0 / 100")
        expect(batch).to_have_count(0)
        assert p.evaluate("calls.length") == 0
        p.evaluate("ids => vm.resSelected = ids", SELECTED)
        expect(batch).to_have_accessible_name("发送到剪映（5）")
        p.evaluate("vm.taskSel = null")
        expect(batch).to_be_disabled()
        p.evaluate("vm.taskSel = { id: 7 }")
        expect(batch).to_be_enabled()
        p.get_by_text("在剪映中编辑").click()
        expect(queue.get_by_text("停在编辑页时可能不会导入")).to_be_visible()
        assert p.evaluate("calls[0]") == ["/api/tasks/8/jianying/preview", {"ids": [724]}]
        queue.get_by_text("取消", exact=True).click()
        batch.click()
        expect(queue.locator(".jy-row")).to_have_count(5)
        expect(queue.locator(".btn-primary")).to_be_disabled()
        p.evaluate("vm.jyStart()")
        assert not any(row[0].endswith("/start") for row in p.evaluate("calls"))
        queue.get_by_role("checkbox").check()
        p.evaluate("vm.resSelected = [999]; vm.taskSel.id = 42; vm.jyStart(); vm.jyStart()")
        p.evaluate("vm.jyClose(); vm.taskTab = 'q'")
        p.wait_for_function("deliveries.length === 5 && vm.jyPending === 0", timeout=20000)
        p.evaluate("vm.jyQueue()")
        expect(queue.get_by_text("只表示系统已接收请求")).to_be_visible()
        expect(queue.get_by_text("可能指向同一份草稿")).to_be_visible()
        expect(queue.get_by_text("位置相同时请勿删除任一张")).to_be_visible()
        p.evaluate("vm.isMac = false")
        expect(queue.get_by_text("可能指向同一份草稿")).to_have_count(0)
        starts = [row for row in p.evaluate("calls") if row[0].endswith("/start")]
        assert starts == [["/api/tasks/7/jianying/start", {"ids": SELECTED, "token": "p"}]]
        sent = p.evaluate("deliveries")
        assert [args["rid"] for _, args in sent] == SELECTED
        assert all(cmd == "dispatch_jianying" and not args["retry"]
                   and set(args) == {"jobId", "rid", "retry"} for cmd, args in sent)
        # 模拟刷新后网页丢失批次，但本次后端仍有工程。
        p.evaluate("vm.jyJobs = []; vm.jyPreview(7, [1003])")
        expect(queue.get_by_text("再次发送可能生成重复草稿")).to_be_visible()
        assert p.evaluate("deliveries.length") == 5
        p.close()

        p = prepare(browser)
        queue = p.locator(".jy-box")
        p.evaluate("vm.missing = 25; vm.failOpen = true; vm.free = 0; vm.jyPreview(7,[15,25,35])")
        expect(queue.locator(".btn-primary")).to_be_disabled()
        p.evaluate("vm.free = 99999999")
        queue.get_by_text("重新检查", exact=True).click()
        queue.get_by_role("checkbox").check()
        queue.get_by_text("仅继续可用项（2）").click()
        expect(queue.get_by_text("协议未注册", exact=True)).to_be_visible()
        p.evaluate("vm.failOpen = false; vm.jyTick()")
        queue.get_by_text("继续发送", exact=True).first.click()
        expect(queue.locator(".jy-row").first.get_by_text("已发起导入", exact=True)).to_be_visible()
        queue.get_by_text("取消未发送项").click()
        expect(queue.get_by_text("已取消", exact=True)).to_be_visible()
        assert [(a["rid"], a["retry"]) for _, a in p.evaluate("deliveries")] == [(15, False), (15, True)]
        p.evaluate("vm.jyClose(); vm.desktop = false; vm.jyPreview(7,[88])")
        expect(queue.get_by_text("停在编辑页时")).to_have_count(0)
        queue.get_by_role("checkbox").check()
        queue.get_by_text("生成工程包", exact=True).click()
        expect(queue.locator(".jy-batch").first.get_by_text("工程已生成", exact=True)).to_be_visible()
        p.evaluate("vm.jyClose(); vm.jyJobs = []; vm.jyPreview(7, [88])")
        expect(queue.get_by_text("继续会生成新副本")).to_be_visible()
        expect(queue.get_by_text("再次发送可能生成重复草稿")).to_have_count(0)
        assert p.evaluate("deliveries.length") == 2
        check_delayed_status(browser)
        browser.close()


if __name__ == "__main__":
    main()
    print("PASS 剪映队列页面、延迟状态、重试与取消（浏览器夹具）", flush=True)
