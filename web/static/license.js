/* WAMX v0.9.2 · Margin 激活码 / 试用期：壳桥 + 纯函数（不依赖 UI，方便单测）
 *
 * 数据流：
 *   页面 → WAMX_License.bridge().status() / activate(code) / meta()
 *        → 桌面壳：Tauri IPC（Rust 侧 licensing.rs 用 Margin SDK 校验，联网调用在壳的后台线程）
 *        → 浏览器开发版（8765，无 IPC）：直接视为已授权（dev 模式，不门禁，保现有验收/开发流程）
 *        → 测试：window.__WAMX_LICENSE_FAKE__ 注入假实现（不联网，覆盖 references/testing.md §1）
 *
 * 这里只放纯逻辑与桥；启动门禁、激活页、试用提示在 index.html / app.js。
 * 行为与文案依据 vendor/margin-license/references/flow-and-ui.md。
 */
(function () {
  "use strict";

  var APP_CODE = "wamx";
  var SHOP_URL = "https://margin.rightkey.studio/shop/" + APP_CODE;
  var CODE_LEN = 20;

  /* ── 激活码格式化（Crockford Base32：大小写/空格/连字符不影响，I/L→1，O→0）── */
  function normalizeCode(input) {
    var s = String(input == null ? "" : input).toUpperCase();
    s = s.replace(/[\s\-]/g, "");
    s = s.replace(/[^0-9A-Z]/g, "");
    s = s.replace(/[IL]/g, "1").replace(/O/g, "0");
    return s.slice(0, CODE_LEN);
  }

  function formatCode(input) {
    var s = normalizeCode(input);
    var out = "";
    for (var i = 0; i < s.length; i += 5) {
      if (out) out += "-";
      out += s.slice(i, i + 5);
    }
    return out;
  }

  function codeComplete(input) {
    return normalizeCode(input).length === CODE_LEN;
  }

  /* 输入框改写并保住光标：返回 {value, caret}（caret 以「有效字符数」换算回格式化串位置）。 */
  function formatCodeWithCaret(rawValue, caretPos) {
    var raw = String(rawValue == null ? "" : rawValue);
    var pos = Number(caretPos);
    if (!isFinite(pos) || pos < 0) pos = 0;
    if (pos > raw.length) pos = raw.length;
    var normalizedBefore = normalizeCode(raw.slice(0, pos)).length;
    var formatted = formatCode(raw);
    var idx = 0;
    var seen = 0;
    while (idx < formatted.length && seen < normalizedBefore) {
      if (/[0-9A-Z]/.test(formatted.charAt(idx))) seen++;
      idx++;
    }
    return { value: formatted, caret: idx };
  }

  /* ── 剩余时间：剩 N 天（向上取整）/ 剩 N 小时（最后 24 小时，警示）/ 不到 1 小时 / 已结束 ── */
  function trialLeft(nowSec, endsAtSec, trialDays) {
    var now = Number(nowSec) || 0;
    var endsAt = Number(endsAtSec) || 0;
    var left = Math.max(0, endsAt - now);
    var days = Math.max(1, Number(trialDays) || 1);
    var total = days * 86400;
    var ratio = total > 0 ? left / total : 0;
    ratio = Math.max(0, Math.min(1, ratio));
    var kind, text, warn;
    if (left <= 0) {
      kind = "ended";
      text = "试用已结束";
      warn = true;
    } else if (left < 3600) {
      kind = "under-hour";
      text = "剩不到 1 小时";
      warn = true;
    } else if (left <= 86400) {
      kind = "hours";
      text = "剩 " + Math.ceil(left / 3600) + " 小时";
      warn = true;
    } else {
      kind = "days";
      text = "剩 " + Math.ceil(left / 86400) + " 天";
      warn = false;
    }
    return { kind: kind, text: text, warn: warn, ratio: ratio, left: left };
  }

  /* 试用到期时间（本地时区，给浮层「<日期 时间> 到期」用）。 */
  function formatEndTime(endsAtSec) {
    var d = new Date((Number(endsAtSec) || 0) * 1000);
    if (isNaN(d.getTime())) return "";
    var p = function (n) { return n < 10 ? "0" + n : "" + n; };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) +
      " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  /* ── 文案（flow-and-ui.md §4；意思不变，语气可按软件微调）── */
  var REASON_TEXT = {
    no_code: "",
    invalid_code: "激活码无效，请检查后重新输入。",
    revoked: "这个激活码已失效。",
    removed: "这台电脑已被移出设备列表，请重新激活。",
    needs_online: "已超过一年没有联网校验，请联网后重试。",
    trial_ended: "试用期已结束，请输入激活码。",
    unavailable: "无法校验授权，请联系软件开发方。",
  };
  var REASON_WARN = { trial_ended: true };

  function reasonText(reason) {
    return REASON_TEXT[String(reason || "")] || "";
  }
  function reasonWarn(reason) {
    return !!REASON_WARN[String(reason || "")];
  }

  var FAIL_TEXT = {
    invalid_code: "激活码无效，请检查后重新输入。",
    revoked: "这个激活码已失效。",
    seats_full: "这个激活码的席位已用完。",
    rate_limited: "尝试太频繁，请稍后再试。",
    unreachable: "连不上授权服务，请检查网络后重试。",
  };
  function activateFailureText(failure) {
    return FAIL_TEXT[String(failure || "")] || FAIL_TEXT.unreachable;
  }

  /* ── 壳桥（三种实现）────────────────────────────────────────────── */
  function tauriInvoke() {
    try {
      var t = window.__TAURI__;
      if (t && t.core && typeof t.core.invoke === "function") return t.core.invoke;
    } catch (e) { }
    return null;
  }

  function fakeImpl() {
    try {
      var f = window.__WAMX_LICENSE_FAKE__;
      return f && typeof f === "object" ? f : null;
    } catch (e) { return null; }
  }

  function fakeBridge(fake) {
    function pick(name, arg) {
      var v = fake[name];
      if (typeof v === "function") {
        try { v = v(arg); } catch (e) { return Promise.reject(e); }
      }
      return Promise.resolve(v === undefined ? null : v);
    }
    return {
      mode: "fake",
      status: function () { return pick("status"); },
      activate: function (code) { return pick("activate", code); },
      meta: function () { return pick("meta"); },
    };
  }

  function tauriBridge(invoke) {
    return {
      mode: "tauri",
      status: function () { return invoke("license_status"); },
      activate: function (code) { return invoke("license_activate", { code: String(code || "") }); },
      meta: function () { return invoke("license_meta"); },
    };
  }

  function devBridge() {
    return {
      mode: "dev",
      status: function () {
        return Promise.resolve({ status: "licensed", ends_at: null, reason: null, detail: null });
      },
      activate: function () {
        return Promise.resolve({ ok: false, seats: null, failure: "unreachable", manage_url: null });
      },
      meta: function () {
        return Promise.resolve({
          device_name: "开发预览", trial_days: 1, last_code: null, checks_online: false,
        });
      },
    };
  }

  var cachedBridge = null;
  function bridge() {
    if (cachedBridge) return cachedBridge;
    var fake = fakeImpl();
    if (fake) cachedBridge = fakeBridge(fake);
    else {
      var invoke = tauriInvoke();
      cachedBridge = invoke ? tauriBridge(invoke) : devBridge();
    }
    return cachedBridge;
  }

  /* 打开外链：壳里走 open_license_url（只放行 Margin 域名），浏览器里 window.open。 */
  function openExternal(url) {
    var target = String(url || "");
    if (!/^https:\/\/margin\.rightkey\.studio\//.test(target)) return Promise.resolve();
    var invoke = tauriInvoke();
    if (invoke) return invoke("open_license_url", { url: target });
    try { window.open(target, "_blank", "noopener"); } catch (e) { }
    return Promise.resolve();
  }

  window.WAMX_License = {
    version: "0.9.2",
    APP_CODE: APP_CODE,
    SHOP_URL: SHOP_URL,
    normalizeCode: normalizeCode,
    formatCode: formatCode,
    formatCodeWithCaret: formatCodeWithCaret,
    codeComplete: codeComplete,
    trialLeft: trialLeft,
    formatEndTime: formatEndTime,
    reasonText: reasonText,
    reasonWarn: reasonWarn,
    activateFailureText: activateFailureText,
    bridge: bridge,
    openExternal: openExternal,
  };
})();
