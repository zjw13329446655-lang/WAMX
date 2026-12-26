// Only the runner's disposable web copy loads this fixture. Use the installed shell, IPC and server.
window.__WAMX_LICENSE_FAKE__ = {status: {status: "licensed"}};
window.addEventListener("load", async () => {
  const {report, videos} = window.wamxUiTest;
  const one = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const until = async (description, ready) => {
    const deadline = Date.now() + 40000;
    while (!ready()) {
      if (Date.now() > deadline) throw Error("Waiting for " + description);
      await new Promise(resolve => setTimeout(resolve, 70));
    }
  };
  const result = {page: location.href, runtime: navigator.userAgent, posts: 0};
  try {
    if (!window.__TAURI__?.core) throw Error("Missing Tauri IPC");
    await until("onboarding", () => !one("#splash")?.offsetWidth && one(".onboard-start")?.offsetWidth);
    one(".onboard-start").click();
    await until("drop zone", () => !one(".onboard-start")?.offsetWidth &&
      one(".ui-dropzone .btn-primary:enabled")?.offsetWidth);
    const open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function(method, url, ...args) {
      if (method === "POST" && url.includes("/api/upload?")) result.posts++;
      return open.call(this, method, url, ...args);
    };
    const dataTransfer = new DataTransfer();
    videos.forEach((s, i) => dataTransfer.items.add(new File(
      [Uint8Array.from(atob(s), c => c.charCodeAt(0))], "输入" + i + ".mp4", {type: "video/mp4"})));
    const zone = one(".ui-dropzone");
    for (const type of ["dragenter", "dragover", "drop", "drop"]) {
      zone.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer}));
    }
    const close = () => all(".ui-ingest-head button").find(b => b.textContent.trim() === "关闭");
    await until("2 accepted, 1 rejected", () => all(".ui-ingest-panel .is-ok").length === 2 &&
      all(".ui-ingest-panel .is-err").length === 1 && close());
    close().click();
    const cards = () => all(".media-collection .card");
    await until("2 cards", () => !one(".ui-ingest-panel") && cards().length === 2);
    cards()[0].click();
    cards()[1].dispatchEvent(new MouseEvent("click", {ctrlKey: true, bubbles: true, detail: 1}));
    const tools = () => all(".lib-selection-dock button");
    await until("7 tools", () => tools().length === 7 && tools().every(b => b.offsetWidth));
    result.tools = tools().map(b => b.getAttribute("aria-label"));
    const more = one('.lib-dock-tool[aria-label="更多操作"]');
    more.click();
    await until("menu focus", () => one(".lib-popup")?.contains(document.activeElement));
    document.activeElement.dispatchEvent(new KeyboardEvent("keydown", {
      key: "Escape", code: "Escape", bubbles: true, cancelable: true
    }));
    await until("Esc focus return", () => !one(".lib-popup") && document.activeElement === more);
    one('.lib-dock-tool[aria-label="设为五星"]').click();
    await until("selection cleared", () => !one(".lib-selection-dock") && cards().length === 2);
    result.ok = true;
  } catch (error) {
    result.error = String(error);
  }
  try {
    await fetch(report, {method: "POST", body: JSON.stringify(result)});
  } finally {
    await window.__TAURI__.core.invoke("quit_app");
  }
}, {once: true});
