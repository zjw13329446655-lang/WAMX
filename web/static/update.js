/* WAMX v0.9.1 · 热更新一期：启动后静默检查更新，有新版时让壳弹原生提示
 *
 * 链路：页面 fetch /api/update/check（sidecar 里检查 + 验 minisign 签名）
 *      → status=update_available 时调 Tauri app 命令 show_update_dialog
 *      → 壳弹原生窗（「去下载」用系统浏览器打开 manifest 里的下载页）。
 *
 * 原则（2026-12-13 产品拍板：更新改为强制）：
 *   · 只在桌面壳里跑（浏览器开发态没有 IPC，直接跳过，不发请求）；
 *   · 断网 / 服务器异常 / 签名失败 → 后端返回 offline/error，这里静默；
 *   · manifest 带 mandatory=true（发布侧默认）→ **不提供「稍后」**、每次启动都提示，不写 skip 记忆；
 *     一期没有自动替换，所以只能持续提示、无法真正阻止使用（二期自动替换后再硬性阻塞）；
 *   · 非强制版本（mandatory=false）仍保留「稍后」记忆（localStorage），后续启动不再弹；
 *   · 启动后延迟 3s 再查（不抢开屏与首屏渲染）；壳冒烟 `?probe=1` 时立即查，供自动化验收；
 *   · `?update=1` 可强制立即检查一次并忽略「已跳过」记录（真机验收用）。
 */
(function () {
  "use strict";

  var html = document.documentElement;
  var SKIP_KEY = "wamx-update-skip";
  var q = {};
  try {
    var sp = new URLSearchParams(location.search);
    q.probe = sp.get("probe") === "1";
    q.force = sp.get("update") === "1";
  } catch (e) { q.probe = false; q.force = false; }

  function ipcInvoke() {
    try {
      var t = window.__TAURI__;
      if (t && t.core && typeof t.core.invoke === "function") return t.core.invoke;
    } catch (e) {}
    return null;
  }

  function skipped() {
    try { return localStorage.getItem(SKIP_KEY) || ""; } catch (e) { return ""; }
  }
  function rememberSkip(version) {
    try { if (version) localStorage.setItem(SKIP_KEY, version); } catch (e) {}
  }

  /* v0.9.4 强制更新：检测到 mandatory 更新时先锁住界面（全屏阻塞层），再让壳弹原生提示。
     阻塞层不提供关闭入口；断网 / 服务端异常 / 无更新都不阻塞。 */
  function showGate(payload) {
    try {
      if (typeof window.WAMX_ShowUpdateGate === "function") window.WAMX_ShowUpdateGate(payload);
    } catch (e) { }
  }

  function checkAndPrompt() {
    // 只在桌面壳（Tauri）里跑：浏览器形态/无 IPC 时静默跳过，避免无意义的网络请求
    var invoke = ipcInvoke();
    if (!invoke) return;
    if (html.getAttribute("data-shell") !== "tauri") return;

    var url = "/api/update/check" + (q.force ? "?force=1" : "");
    fetch(url, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (!res || !res.ok) return;
        var d = res.data || {};
        if (d.status !== "update_available" || !d.latest || !d.download_url) return;
        var mandatory = d.mandatory === true;
        // 强制更新不给「稍后」：忽略 skip 记忆，每次启动都提示
        if (!mandatory && !q.force && skipped() === d.latest) return;
        // v0.9.4：强制更新 = 全屏阻塞（主界面不可用），只能去下载；非强制仍只是弹窗提示
        if (mandatory) showGate({
          version: String(d.latest),
          current: String(d.current || ""),
          notes: String(d.notes || ""),
          url: String(d.download_url),
        });
        return invoke("show_update_dialog", {
          version: String(d.latest),
          current: String(d.current || ""),
          notes: String(d.notes || ""),
          url: String(d.download_url),
          mandatory: mandatory,
        }).then(function (action) {
          if (!mandatory && action === "skip") rememberSkip(d.latest);
        });
      })
      .catch(function () { /* 静默：更新检查失败不影响使用 */ });
  }

  function schedule() {
    var delay = q.probe || q.force ? 0 : 3000;
    setTimeout(checkAndPrompt, delay);
  }

  if (document.readyState === "complete") schedule();
  else window.addEventListener("load", schedule, { once: true });
})();
