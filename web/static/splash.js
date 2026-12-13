/* WAMX · 启动动画控制器（P1：开屏接入真实启动）
   ------------------------------------------------------------
   图样：design/06-启动动画.html（0.88s 故障 W + 字标揭示 + 进度线）
   时序/配色：tokens 里的 --splash-*（唯一手写源 design/design-tokens.css）
   就绪门控：/api/health（后端 + SQLite 探活）＋ 首屏数据（app.js 调 appReady）
   规则：最短展示 --splash-total；4s 兜底；任意键/点击跳过；
        每次启动只播一次（sessionStorage）；音效可静音并记忆；
        prefers-reduced-motion → 静态首帧，只停留 --splash-static；
        ?splash=1 强制重播、?splash=0 关闭（验收/走查用）。
   任何异常都直接放行到主界面，绝不把用户留在黑屏里。
   ------------------------------------------------------------ */
(function () {
  "use strict";

  var el = document.getElementById("splash");
  if (!el) return;

  var rootEl = document.documentElement;
  var muteBtn = el.querySelector(".splash-mute");
  var sfx = document.getElementById("splash-sfx");   // 音效层在开屏层之外

  var CSSVAR = function (name, fallback) {
    var raw = (getComputedStyle(rootEl).getPropertyValue(name) || "").trim();
    var n = parseFloat(raw);
    return isFinite(n) ? n : fallback;
  };
  var reduce = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  var HOLD = reduce ? CSSVAR("--splash-static", 320) : CSSVAR("--splash-total", 880);
  var OUT = reduce ? 0 : CSSVAR("--splash-out", 200);
  var CAP = 4000;                                  // 兜底：无论如何 4s 后进主界面
  var SFX_VOLUME = 0.8;                            // 开屏音效音量上限

  var SPLASH_QUERY = new URLSearchParams(location.search).get("splash");
  var PLAYED_KEY = "wamx-splash-played";
  var MUTED_KEY = "wamx-splash-muted";

  var startedAt = 0, healthOk = false, appOk = false, done = false;
  var healthTimer = null, capTimer = null, minTimer = null, waitTimer = null;
  var muted = false;
  try { muted = localStorage.getItem(MUTED_KEY) === "1"; } catch (e) { }

  function removeNow() {
    if (el && el.parentNode) el.parentNode.removeChild(el);
  }

  /* ---------- 不播放：本次启动已播过，或显式关闭 ---------- */
  var played = false;
  try { played = sessionStorage.getItem(PLAYED_KEY) === "1"; } catch (e) { }
  if (SPLASH_QUERY === "0" || (played && SPLASH_QUERY !== "1")) {
    removeNow();
    return;
  }

  /* ---------- 音效（受浏览器/WebView2 自动播放策略限制，被拦截就静默降级）---------- */
  function playSfx() {
    if (muted || reduce || !sfx) return;
    try {
      sfx.volume = SFX_VOLUME;   /* 素材峰值 0 dB，按 80% 播放，避免开屏太炸 */
      sfx.currentTime = 0;
      var p = sfx.play();
      if (p && p.catch) p.catch(function () { });
    } catch (e) { }
  }

  var ICON_ON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg>';
  var ICON_OFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H3v6h3l5 4z"/><path d="M22 9l-6 6M16 9l6 6"/></svg>';

  function syncMute() {
    if (!muteBtn) return;
    muteBtn.innerHTML = muted ? ICON_OFF : ICON_ON;
    var label = muted ? "开启开屏音效" : "开屏音效静音";
    muteBtn.setAttribute("aria-label", label);
    muteBtn.title = label;
  }

  /* ---------- 就绪门控 ---------- */
  function pollHealth() {
    if (done) return;                  // 已退场（跳过/兜底）后不再轮询
    var ctrl = window.AbortController ? new AbortController() : null;
    var guard = setTimeout(function () { if (ctrl) ctrl.abort(); }, 1500);
    var opts = { cache: "no-store" };
    if (ctrl) opts.signal = ctrl.signal;
    fetch("/api/health", opts)
      .then(function (r) {
        clearTimeout(guard);
        if (r.ok || r.status === 404) {
          /* 404 = 没有该端点的旧版后端；页面既然已经出来，就算就绪 */
          healthOk = true;
          maybeFinish();
        } else {
          healthTimer = setTimeout(pollHealth, 200);
        }
      })
      .catch(function () {
        clearTimeout(guard);
        healthTimer = setTimeout(pollHealth, 200);
      });
  }

  function maybeFinish() {
    if (done) return;
    if (!healthOk || !appOk) return;
    var left = HOLD - (performance.now() - startedAt);
    if (left <= 0) finish();
    else if (!minTimer) minTimer = setTimeout(maybeFinish, left);
  }

  /* stopSound：正常退场让音效自然收尾（1.06s > 最短展示 0.88s），
     只有用户主动跳过时才立刻掐掉 */
  function finish(stopSound) {
    if (done) return;
    done = true;
    clearTimeout(capTimer); clearTimeout(healthTimer);
    clearTimeout(minTimer); clearTimeout(waitTimer);
    document.removeEventListener("keydown", onKey, true);
    el.classList.add("out");
    if (stopSound && sfx) { try { sfx.pause(); } catch (e) { } }
    rootEl.classList.remove("splash-on");
    setTimeout(removeNow, OUT + 40);
  }

  function skip() { finish(true); }

  function onKey(e) {
    if (e.key === "Tab") return;      // 保留键盘聚焦能力，其余任意键跳过
    skip();
  }

  /* ---------- 启动 ---------- */
  function start() {
    startedAt = performance.now();
    rootEl.classList.add("splash-on");
    el.classList.add("on");           // 触发 CSS 时间轴
    try { sessionStorage.setItem(PLAYED_KEY, "1"); } catch (e) { }
    playSfx();
    capTimer = setTimeout(finish, CAP);
    waitTimer = setTimeout(function () {
      if (!done && (!healthOk || !appOk)) el.classList.add("waiting");
    }, HOLD);
    document.addEventListener("keydown", onKey, true);
    el.addEventListener("click", skip);
    if (muteBtn) {
      muteBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        muted = !muted;
        try { localStorage.setItem(MUTED_KEY, muted ? "1" : "0"); } catch (err) { }
        if (muted && sfx) { try { sfx.pause(); } catch (err) { } }
        syncMute();
      });
    }
    syncMute();
    pollHealth();
    maybeFinish();
  }

  /* 暴露给 app.js：首屏数据就位 */
  window.WAMX_Splash = {
    appReady: function () { appOk = true; maybeFinish(); },
    skip: skip,
    showing: function () { return !done; }
  };

  start();
})();
