/* WAMX v0.9.5 · 热更新：启动后静默检查更新
 *
 * 链路：页面 fetch /api/update/check（sidecar 里检查 + 验 minisign 签名）
 *      → status=update_available 时：
 *        · 支持应用内自更新（Windows 程序 zip）→ 页面内进度卡：下载 → 校验 → 安装 → 自动重启
 *        · 不支持（macOS / 自测 probe / 没有 program 包）→ 原「去下载」路径：打开系统浏览器下载页
 *
 * 原则（2026-12-13 产品拍板：更新改为强制）：
 *   · 只在桌面壳里跑（浏览器开发态没有 IPC，直接跳过，不发请求）；
 *   · 断网 / 服务器异常 / 签名失败 → 后端返回 offline/error，这里静默；
 *   · manifest 带 mandatory=true（发布侧默认）→ 页面全屏进度卡锁住主界面、每次启动都提示、不写 skip；
 *   · 非强制版本（mandatory=false）→ 可选浮层（「立即更新 / 稍后」），「稍后」按版本记 localStorage；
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

  function showGate(payload) {
    try {
      if (typeof window.WAMX_ShowUpdateGate === "function") window.WAMX_ShowUpdateGate(payload);
    } catch (e) { }
  }
  function showOptional(payload) {
    try {
      if (typeof window.WAMX_ShowUpdateOptional === "function") {
        window.WAMX_ShowUpdateOptional(payload);
        return true;
      }
    } catch (e) { }
    return false;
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
        var canSelf = d.can_self_update === true;
        // 强制更新不记 skip、每次启动都提示；可选更新按版本记忆
        if (!mandatory && !q.force && skipped() === d.latest) return;
        var payload = {
          version: String(d.latest),
          current: String(d.current || ""),
          notes: String(d.notes || ""),
          url: String(d.download_url),
          can_self_update: canSelf,
          program_size: Number(d.program_size || 0),
        };
        if (mandatory) {
          showGate(payload);
          // 不支持应用内自更新时，保留原生提示（一期路径；probe 自测也走这里）
          if (!canSelf) {
            invoke("show_update_dialog", {
              version: payload.version,
              current: payload.current,
              notes: payload.notes,
              url: payload.url,
              mandatory: true,
            }).catch(function () { });
          }
          return;
        }
        // 可选更新：支持自更新时用页面浮层；否则（macOS / probe 自测）走原生提示（保持一期行为）
        if (canSelf && showOptional(payload)) return;
        invoke("show_update_dialog", {
          version: payload.version,
          current: payload.current,
          notes: payload.notes,
          url: payload.url,
          mandatory: false,
        }).then(function (action) {
          if (action === "skip") rememberSkip(d.latest);
        }).catch(function () { });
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
