/* WAMX v4.80 · 无边框圆角窗口（frameless）的窗口按钮 + 最大化态同步
 *
 * 只在壳传入 ?frame=frameless 时生效（html[data-frame="frameless"]）；
 * 浏览器形态与 Mac 客户端（pywebview，仍用系统标题栏）不加载这套行为。
 *
 * 通信：Tauri 全局 API（tauri.conf.json app.withGlobalTauri=true）→
 *       capabilities/default.json 的 remote（允许 127.0.0.1 本地服务页面）+ core:window 权限
 *       （minimize / toggle-maximize / is-maximized / close / start-dragging / internal-toggle-maximize）。
 *       IPC 不可用时按钮置灰，不影响其他功能（用户仍可用系统快捷键关窗）。
 */
(function () {
  "use strict";

  var html = document.documentElement;

  // v4.81 材质跟随应用主题：壳的 Mica 默认跟「系统」深/浅，应用主题跟自己的设置；
  // 两者不一致时窗口留缝会变成「深灰框套浅色卡片」。这里在主题确定/切换时把
  // 应用主题告诉壳（命令 set_material_theme），壳重设 Mica 明暗；IPC 不通静默跳过。
  (function syncMaterialTheme() {
    var tauri = window.__TAURI__;
    if (!tauri || !tauri.core || typeof tauri.core.invoke !== "function") return;
    var surface = html.dataset.frame === "frameless" && html.dataset.glass === "native" &&
      /Mac/i.test(navigator.platform || "") && document.getElementById("app");
    var previous;
    function push() {
      var dark = html.getAttribute("data-theme") === "dark";
      // WebKit 的 CSS 像素对应 AppKit 的逻辑点，Retina 下也不乘设备倍率。
      var args = { dark:dark };
      if (surface) {
        var radius = parseFloat(getComputedStyle(surface).borderTopLeftRadius);
        if (Number.isFinite(radius)) args.radius = radius;
      }
      var key = dark + "/" + args.radius;
      if (key === previous) return;
      previous = key;
      try {
        tauri.core.invoke("set_material_theme", args).catch(function () { previous = null; });
      } catch (e) { previous = null; }
    }
    push();
    try {
      var attrs = ["data-theme"];
      if (surface) {
        attrs.push("data-maximized", "data-transparency", "style");
        window.matchMedia("(prefers-reduced-transparency: reduce)").addEventListener("change", push);
      }
      new MutationObserver(push).observe(html, { attributes: true, attributeFilter: attrs });
    } catch (e) {}
  })();

  if (html.getAttribute("data-frame") !== "frameless") return;

  var chrome = document.getElementById("frameChrome");
  if (!chrome) return;
  var btns = Array.prototype.slice.call(chrome.querySelectorAll(".frame-btn"));

  // macOS 习惯：窗口按钮在左上；Windows 在右上（CSS 用该属性切换）
  try {
    if (/Mac/i.test(navigator.platform || "")) html.setAttribute("data-frame-os", "mac");
  } catch (e) {}

  var win = null;
  try {
    var tauri = window.__TAURI__;
    if (tauri && tauri.window && tauri.window.getCurrentWindow) {
      win = tauri.window.getCurrentWindow();
    }
  } catch (e) {
    win = null;
  }

  if (!win) {
    chrome.setAttribute("data-frame-ipc", "fail");
    btns.forEach(function (b) {
      b.disabled = true;
      b.title = "窗口命令不可用（请用系统快捷键）";
    });
    return;
  }
  chrome.setAttribute("data-frame-ipc", "ok");

  // 冒烟探针（仅壳以 ?probe=1 启动时）：用窗口标题回报「IPC 是否真的通」，
  // 标题写入也是异步 IPC。先确认初始写入完成，防止迟到的初始值覆盖成功或失败。
  if (new URLSearchParams(location.search).get("probe") === "1" && win.setTitle) {
    (async function probeWindow() {
      try {
        await win.setTitle("WAMX-IPC-PROBE");
        var dark = html.getAttribute("data-theme") === "dark";
        await window.__TAURI__.core.invoke("set_material_theme", { dark: dark });
        var maximized = await win.isMaximized();
        if (typeof maximized !== "boolean") throw new TypeError("Invalid window state");
        await win.setTitle("WAMX-IPC-PROBE-" + (maximized ? "max" : "ok"));
      } catch (error) {
        await win.setTitle("WAMX-IPC-PROBE-fail");
      }
    })().catch(function () { console.error("WAMX IPC probe could not report window status"); });
  }

  function act(name) {
    try {
      if (name === "min") win.minimize();
      else if (name === "max") win.toggleMaximize();
      else if (name === "close") win.close();
    } catch (e) {}
  }
  btns.forEach(function (b) {
    b.addEventListener("click", function () {
      act(b.getAttribute("data-frame-act"));
    });
  });

  // 最大化态：驱动 CSS（圆角 / 留缝 / 图标）与按钮文案
  var maxBtn = null;
  btns.forEach(function (b) {
    if (b.getAttribute("data-frame-act") === "max") maxBtn = b;
  });
  function syncMax() {
    var p;
    try {
      p = win.isMaximized();
    } catch (e) {
      return;
    }
    Promise.resolve(p)
      .then(function (m) {
        if (m) html.setAttribute("data-maximized", "");
        else html.removeAttribute("data-maximized");
        if (maxBtn) {
          maxBtn.setAttribute("aria-label", m ? "还原" : "最大化");
          maxBtn.title = m ? "还原" : "最大化";
        }
      })
      .catch(function () {});
  }
  syncMax();
  window.addEventListener("resize", syncMax);
})();
