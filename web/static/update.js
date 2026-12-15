/* 更新入口共用同一次版本检查。启动保留缓存和「稍后」，主动刷新跳过二者。
 * 验签、选取平台安装包与 Windows 应用内下载仍由本地服务负责。 */
(function () {
  "use strict";
  const params = new URLSearchParams(location.search);
  const probe = params.get("probe") === "1";
  const force = params.get("update") === "1";
  const skipKey = "wamx-update-skip";
  const platforms = {
    "macos-aarch64": "macOS · Apple 芯片",
    "macos-x86_64": "macOS · Intel",
    "windows-x86_64": "Windows · x64",
  };
  let timer;
  let latestRequest = 0;

  function desktop() {
    return document.documentElement.dataset.shell === "tauri" &&
      typeof window.__TAURI__?.core?.invoke === "function";
  }

  function schedule(check) {
    if (!desktop()) return;
    const start = () => {
      if (!latestRequest) timer = setTimeout(check, probe || force ? 0 : 3000);
    };
    if (document.readyState === "complete") start();
    else window.addEventListener("load", start, { once: true });
  }

  async function check(manual) {
    clearTimeout(timer);
    const request = ++latestRequest;
    if (!desktop()) {
      return { status: "disabled", reason: "请在 WAMX 桌面客户端中检查并安装更新。" };
    }
    let result;
    try {
      const response = await fetch("/api/update/check" + (manual || force ? "?force=1" : ""), {cache: "no-store"});
      const body = await response.json();
      if (response.ok && body.ok && body.data) result = body.data;
    } catch (e) { /* 服务不可达，手动检查时才提示 */ }
    if (request !== latestRequest) return null;
    if (!result) return {status: "error", reason: "无法连接本地更新服务，请稍后重试。"};
    if (result.status !== "update_available") return result;
    if (!result.latest || !result.download_url) {
      return {status: "error", reason: "没有找到适用于此设备的安装包。"};
    }

    let skipped = false;
    try { skipped = localStorage.getItem(skipKey) === result.latest; } catch (e) {}
    result.prompt = result.mandatory === true || manual || force || !skipped;
    // 客户端冒烟检查依赖原生探针日志。正式界面仅在用户确认下载时打开原生对话框。
    if (probe && !manual && result.prompt && !result.can_self_update) {
      window.__TAURI__.core.invoke("show_update_dialog", {
        version: result.latest, current: result.current, notes: result.notes || "",
        url: result.download_url, mandatory: result.mandatory === true,
      }).catch(() => {});
    }
    return result;
  }

  window.WAMX_Update = {
    schedule, check,
    platform: id => platforms[id] || id || "",
    skip(version) {
      try { if (version) localStorage.setItem(skipKey, version); } catch (e) {}
    },
  };
})();
