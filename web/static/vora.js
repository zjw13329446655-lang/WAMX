/* 官网代码仅在无同源权限、禁止弹窗和下载的 srcdoc 中运行。
   整个函数注入子文档，不捕获 Vue、宿主 IPC 或 WAMX 的数据。 */
function voraFrame(hostOrigin) {
  "use strict";
  const site = "https://vora.rightkey.studio";
  const label = "获取 Vora Agent ↗";
  const releasesBase = "https://github.com/rightkey-studio/vora-agent/releases/download/";
  const marker = "#wamx-get/";
  const mask = text => text.replaceAll(releasesBase, marker);
  const packagePath = /^[\w.+-]+\/[\w.+-]+\.(?:dmg|pkg|apk|exe|msi|msix|appimage|deb|rpm|zip)$/i;
  const installerLike = /\.(?:dmg|pkg|apk|exe|msi|msix|appimage|deb|rpm|zip)(?:[?#]|$)/i;
  const installerText = /(?:下载|获取|download|install).{0,18}(?:vora|agent|mac|windows|安卓版|安装包)|(?:vora|agent|mac|windows|安卓).{0,18}(?:下载|download|install)/i;
  const disabled = '[disabled],[aria-disabled="true"]';
  const installers = new WeakSet();
  const isInstaller = installers.has.bind(installers);
  const closest = Function.prototype.call.bind(Element.prototype.closest);
  const eventTarget = Function.prototype.call.bind(Object.getOwnPropertyDescriptor(Event.prototype, "target").get);
  let visible = false, ready = false, send, missingTimer;

  function syncLinks() {
    // 以实际目标判断，不依赖压缩变量、CSS 类名、按钮数量或所在区域。
    let usable = false;
    for (const a of document.querySelectorAll("a,area")) {
      const raw = a.getAttribute("href");
      const href = raw === null ? "" : mask(raw);
      const known = href.startsWith(marker) && packagePath.test(href.slice(marker.length));
      if (raw !== null) installers.delete(a);
      if (a.matches(disabled)) {
        a.removeAttribute("href");
        a.removeAttribute("download");
        continue;
      }
      if (known) installers.add(a);
      if (isInstaller(a)) {
        usable = true;
        for (const key of ["href", "target", "download", "ping", "title"]) a.removeAttribute(key);
        if (a.getAttribute("role") !== "button") a.setAttribute("role", "button");
        // 没有 href 的链接即使 tabIndex 属性值默认为 0，也要显式写入才可键盘聚焦。
        if (a.getAttribute("tabindex") !== "0") a.tabIndex = 0;
        if (a.getAttribute("aria-label") !== label) a.setAttribute("aria-label", label);
        if (a.textContent !== label) a.textContent = label;
      } else if (href.startsWith(marker) || installerLike.test(href) ||
                 installerText.test(a.textContent + " " + (a.getAttribute("aria-label") || ""))) {
        return send({ type: "incompatible" });
      } else if (raw !== null && href !== "#top") {
        a.title = "请在浏览器中访问 Vora 官网使用此功能";
        a.setAttribute("aria-disabled", "true");
        a.removeAttribute("href");
        a.removeAttribute("download");
      }
    }
    // 官网在手机上会显示复制链接和二维码。演示内的“下载”也不能转为安装入口。
    let copyOnly = false;
    for (const button of document.querySelectorAll("button,[role=button]:not(a,area)")) {
      if (button.matches(disabled)) continue;
      const text = button.textContent.trim();
      if (installerText.test(text + " " + (button.getAttribute("aria-label") || ""))) {
        return send({ type: "incompatible" });
      }
      if (/^(复制链接|copy link)$/i.test(text)) copyOnly = true;
    }
    if (!usable && !copyOnly) {
      // 容许异步首屏及组件重建，期间不可触发交接。
      if (!missingTimer) missingTimer = setTimeout(() => send({ type: "incompatible" }), 3000);
      return;
    }
    clearTimeout(missingTimer);
    missingTimer = null;
    if (!ready) {
      ready = true;
      send({ type: "ready" });
    }
  }

  function intercept(e) {
    const node = eventTarget(e);
    if (!(node instanceof Element)) return;
    if (closest(node, 'input[type="file"]')) {
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    const a = closest(node, "a,area");
    if (!a) return;
    const key = e.type === "keydown" || e.type === "keyup";
    if (key && e.key !== "Enter" && e.key !== " ") return;
    e.stopImmediatePropagation();
    if (e.type !== "click" && e.type !== "auxclick" && !key) return;
    e.preventDefault();
    if (!ready || !visible || missingTimer || !e.isTrusted || e.repeat ||
        (e.type !== "click" && e.type !== "keydown") ||
        (!key && (e.button !== 0 || e.detail > 1)) || closest(a, "[inert]")) return;
    if (isInstaller(a) && !a.hasAttribute("href") && !a.matches(disabled) && a.getClientRects().length) {
      send({ type: "open" });
    } else if (a.getAttribute("href") === "#top") {
      scrollTo({ top: 0, behavior: "instant" });
    }
  }
  for (const name of ["click", "auxclick", "keydown", "keyup", "pointerdown", "pointerup",
                      "mousedown", "mouseup", "touchstart", "touchend"]) {
    addEventListener(name, intercept, true);
  }
  for (const name of ["contextmenu", "dragstart", "drop", "dragover", "submit"]) {
    addEventListener(name, e => { e.preventDefault(); e.stopImmediatePropagation(); }, true);
  }
  window.open = () => null;

  function setVisible(value) {
    visible = value;
    if (visible) {
      document.querySelectorAll("dialog[open]").forEach(dialog => dialog.close());
      document.activeElement?.blur();
      scrollTo({ top: 0, left: 0, behavior: "instant" });
    } else {
      document.querySelectorAll("video,audio").forEach(el => el.pause());
    }
  }
  addEventListener("play", e => { if (!visible) e.target.pause(); }, true);

  async function mount({ assets, root, releases }, port) {
    send = port.postMessage.bind(port);
    const releaseJSON = mask(releases);
    document.getElementById("root").id = root;
    let next = 0;
    const pending = new Map();
    port.onmessage = ({ data }) => {
      if (data.type === "visible") setVisible(data.value);
      if (data.type === "poll" && visible && scrollY === 0 && !document.querySelector("dialog[open]") &&
          ![...document.querySelectorAll("video,audio")].some(el => !el.paused)) send({ type: "check" });
      if (data.type === "response") {
        pending.get(data.id)?.(new Response(data.body, {
          status: data.body ? 200 : 502, headers: { "Content-Type": data.mime },
        }));
        pending.delete(data.id);
      }
    };
    // connect-src 'none'。版本数据与入口来自同一份快照，其他请求只能读取动画部件。
    window.fetch = (input, options) => new Promise((resolve, reject) => {
      const url = new URL(input, site);
      if (url.origin !== site || url.search || url.hash || options?.method) return reject(new Error());
      const signal = options?.signal;
      if (signal?.aborted) return reject(signal.reason);
      if (url.pathname === "/agent/releases.json") {
        return resolve(new Response(releaseJSON, { headers: { "Content-Type": "application/json" } }));
      }
      const id = ++next;
      const abort = () => { pending.delete(id); reject(signal.reason); };
      signal?.addEventListener("abort", abort, { once: true });
      pending.set(id, response => {
        signal?.removeEventListener("abort", abort);
        resolve(response);
      });
      send({ type: "data", path: url.pathname, id });
    });

    const modules = new Map();
    let entry;
    for (let [name, code] of assets) {
      if (name.endsWith(".css")) {
        const style = document.createElement("style");
        style.textContent = code.replace(/url\((["']?)\/assets\//g, "url($1" + site + "/assets/");
        document.head.append(style);
        continue;
      }
      // 只解析后端已取回的同目录依赖。安装包的前缀在模块及版本数据中一并替换，
      // 保留官网对平台和版本的判断，原始链接无需进入 DOM。
      code = mask(code).replace(/(["'])(?:\.\/|(?:https:\/\/vora\.rightkey\.studio)?\/assets\/)([\w.-]+\.js)\1/g,
        (source, quote, file) => modules.has(file) ? quote + modules.get(file) + quote : source);
      code = code.replace(/(["'`])\/assets\//g, "$1" + site + "/assets/")
                 .replace(/\b(?:window\.)?location\.origin\b/g, JSON.stringify(site));
      if (/\blocalStorage\./.test(code)) {
        code = "const localStorage={getItem:()=>null,setItem:()=>{}};\n" + code;
      }
      entry = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
      modules.set(name, entry);
    }
    const style = document.createElement("style");
    style.textContent = `.as-get-row { flex-wrap:wrap; row-gap:0; }
      a[role="button"] { cursor:pointer; white-space:nowrap; }
      a[aria-disabled="true"] { cursor:default; }`;
    document.head.append(style);
    new MutationObserver(syncLinks).observe(document.body, {
      subtree: true, childList: true, characterData: true, attributes: true,
      attributeFilter: ["href", "target", "download", "aria-label", "disabled", "aria-disabled"],
    });
    await import(entry);
    syncLinks();
  }
  function start(e) {
    if (e.source !== parent || e.origin !== hostOrigin || !e.ports[0]) return;
    removeEventListener("message", start);
    mount(e.data, e.ports[0]).catch(() => send({ type: "incompatible" }));
  }
  addEventListener("message", start);
}

const voraWorkspace = (() => {
  const incompatible = "官网已更新或限制了内嵌浏览。请在浏览器中查看。";
  const unavailable = "未能连接到官网。请检查网络后重试。";
  const website = "https://vora.rightkey.studio/agent";
  const dataPath = /^\/agent-media\/vora-cup\/(?:manifest\.json|parts\/(?:head_keyforms\.json|[a-z_]{1,40}\.webp))$/;
  const headers = { "X-WAMX-Vora": "1" };
  let session = null, pending = null, lastOpen = -Infinity, opening = false;
  let active = 0;

  function close(current) {
    if (!current) return;
    clearTimeout(current.timer);
    clearInterval(current.poll);
    current.abort.abort();
    current.port?.close();
    current.frame?.remove();
  }

  function dispose() {
    close(pending);
    close(session);
    pending = session = null;
  }

  function fail(vm, message) {
    dispose();
    vm.voraError = message;
    vm.voraState = "error";
  }

  async function openSite(vm) {
    if (opening || performance.now() - lastOpen < 1200 || vm.nav !== "vora" ||
        vm.dialogDepth || vm.settingsOpen || vm.license.overlay || vm.upd.open ||
        vm.onboard.open || vm.reviewMedia || !vm.$refs.voraHost?.isConnected) return;
    opening = true;
    lastOpen = performance.now();
    try {
      if (vm.isDesktopShell() || window.__TAURI__) {
        await window.__TAURI__.core.invoke("open_vora_url");
      } else if (window === top && location.pathname === "/" &&
                 /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(location.origin)) {
        // 开发入口由 qcmix.serve 在浏览器中启动。桌面版 IPC 失败不能走此分支。
        window.open(website, "_blank", "noopener,noreferrer");
      } else {
        throw new Error();
      }
    } catch {
      lastOpen = -Infinity;
      fail(vm, "未能打开系统默认浏览器。请重试或复制官网地址 " + website);
    } finally {
      opening = false;
    }
  }

  async function readData(current, { id, path }) {
    try {
      const result = await fetch("/api/vora/data" + path, {
        method: "POST", headers, redirect: "error", signal: current.abort.signal,
      });
      if (!result.ok) throw new Error();
      const body = await result.arrayBuffer();
      current.port.postMessage({ type: "response", id, body, mime: result.headers.get("Content-Type") }, [body]);
    } catch {
      if (!current.abort.signal.aborted) current.port.postMessage({ type: "response", id });
    }
  }

  // 新旧页面合计最多四条在途动画请求，给任务和素材库留下本地连接。
  function drain() {
    while (active < 4) {
      const current = pending?.queue.length ? pending : session;
      if (!current?.queue.length) break;
      active++;
      readData(current, current.queue.shift()).finally(() => { active--; drain(); });
    }
  }

  function setVisible(vm, current, value) {
    current.port.postMessage({ type: "visible", value });
    clearInterval(current.poll);
    current.canCheck = false;
    if (value) {
      current.poll = setInterval(() => {
        if (document.hidden || vm.dialogDepth || vm.settingsOpen || pending) return;
        current.canCheck = true;
        current.port.postMessage({ type: "poll" });
      }, 5 * 60 * 1000);
    }
  }

  // CSP 只允许本次官网资源中列出的图片和影音，不能把整个域名当下载通道。
  function mediaSources(assets) {
    const sources = new Set();
    for (const [, code] of assets) {
      for (const [path] of code.matchAll(/\/assets\/[\w.-]+\.(?:webp|avif|png|jpe?g|gif|svg|mp4|webm|ogg|mp3|m4a)(?=["'`\s)])/gi)) {
        if (path.length > 200 || sources.size >= 512) throw new Error();
        sources.add("https://vora.rightkey.studio" + path);
      }
    }
    return [...sources].join(" ");
  }

  function mount(vm, current, snapshot) {
    const frame = current.frame = document.createElement("iframe");
    const { port1: port, port2 } = new MessageChannel();
    current.port = port;
    current.revision = snapshot.revision;
    port.onmessage = ({ data }) => {
      if (current.abort.signal.aborted) return;
      switch (data.type) {
        case "ready":
          if (current !== pending) break;
          clearTimeout(current.timer);
          close(session);
          pending = null;
          session = current;
          frame.inert = false;
          frame.style.visibility = "";
          vm.voraState = "ready";
          setVisible(vm, current, vm.nav === "vora");
          break;
        case "check":
          if (current === session && current.canCheck && vm.nav === "vora") {
            current.canCheck = false;
            load(vm);
          }
          break;
        case "open":
          if (current === session && vm.voraState === "ready" && !document.hidden &&
              (!navigator.userActivation || navigator.userActivation.isActive)) openSite(vm);
          break;
        case "incompatible": fail(vm, incompatible); break;
        case "data":
          if (!Number.isSafeInteger(data.id) || typeof data.path !== "string" ||
              !dataPath.test(data.path) || current.queue.length >= 128) {
            port.postMessage({ type: "response", id: data.id });
            return;
          }
          current.queue.push(data);
          drain();
          break;
      }
    };
    frame.title = "Vora Agent 官网";
    frame.inert = true;
    frame.style.visibility = "hidden";
    frame.referrerPolicy = "no-referrer";
    frame.setAttribute("sandbox", "allow-scripts");
    frame.setAttribute("allow", "camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'");
    const nonce = crypto.randomUUID().replaceAll("-", "");
    const media = mediaSources(snapshot.assets);
    const csp = `default-src 'none'; base-uri 'none'; form-action 'none'; connect-src 'none'; worker-src 'none';
      script-src 'nonce-${nonce}' blob:; style-src 'unsafe-inline'; img-src data: ${media}; media-src ${media || "'none'"}`;
    let initialized = false;
    frame.onload = () => {
      if (current.abort.signal.aborted) return;
      if (initialized) return fail(vm, incompatible);
      initialized = true;
      // 只在官网模块启动前转交一次私有端口。宿主不响应普通 postMessage 指令。
      frame.contentWindow.postMessage(snapshot, "*", [port2]);
      snapshot = null;
    };
    frame.srcdoc = `<!doctype html><html lang="zh-CN" data-theme="dark"><head>
      <meta http-equiv="Content-Security-Policy" content="${csp}">
      <meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width, initial-scale=1">
      </head><body><div id="root"></div><script nonce="${nonce}">(${voraFrame})(${JSON.stringify(location.origin)})</script></body></html>`;
    vm.$refs.voraHost.append(frame);
  }

  async function load(vm) {
    if (pending) return;
    if (!session) vm.voraState = "loading";
    vm.voraError = "";
    const current = pending = { abort: new AbortController(), queue: [] };
    current.timer = setTimeout(() => {
      if (current === pending) fail(vm, "官网加载超时。请稍后重试。");
    }, 20000);
    try {
      const snapshot = await vm.api("/api/vora/page", {
        method: "POST", signal: current.abort.signal, redirect: "error",
        headers: session ? { ...headers, "X-WAMX-Vora-Revision": session.revision } : headers,
      });
      if (pending !== current) return;
      if (session && session.revision === snapshot.revision) {
        close(current);
        pending = null;
        return;
      }
      mount(vm, current, snapshot);
    } catch (err) {
      if (pending === current) fail(vm, err.status === 409 ? incompatible : unavailable);
    }
  }

  return {
    data: () => ({ voraState: "idle", voraError: "" }),
    computed: {
      sideVisible() { return this.sideOpen && this.nav !== "vora"; },
    },
    watch: {
      nav(page, previous) {
        if (page === "vora") {
          if (session) setVisible(this, session, true);
          load(this);
        } else if (previous === "vora" && session) {
          setVisible(this, session, false);
        }
      },
      "license.status"(status) { if (status === "unlicensed") dispose(); },
    },
    mounted() { document.addEventListener("securitypolicyviolation", this.voraBlocked); },
    beforeUnmount() {
      document.removeEventListener("securitypolicyviolation", this.voraBlocked);
      dispose();
    },
    methods: {
      voraBlocked(event) {
        if ((session || pending) && event.effectiveDirective === "frame-src") fail(this, incompatible);
      },
      voraRetry() { if (this.nav === "vora") load(this); },
      voraOpen(event) { if (event.isTrusted && event.detail <= 1) openSite(this); },
    },
  };
})();
