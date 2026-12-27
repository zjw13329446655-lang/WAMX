// Observe the two original setTitle promises without delaying, issuing,
// retrying or replacing a single call. Only used on a temporary legacy page.
((endpoint) => {
  "use strict";
  const proto = Object.getPrototypeOf(window.__TAURI__.window.getCurrentWindow());
  const original = proto.setTitle;
  const writes = [];
  proto.setTitle = function (title) {
    const promise = original.apply(this, arguments);
    if (String(title).startsWith("WAMX-IPC-PROBE")) {
      const row = {title, status: "pending"};
      writes.push(row);
      promise.then(() => { row.status = "resolved"; }, () => { row.status = "rejected"; });
    }
    return promise;
  };
  const report = () => {
    if (writes.length < 2 || writes.some(w => w.status === "pending")) {
      setTimeout(report, 20);
      return;
    }
    fetch(endpoint, {method: "POST", body: JSON.stringify({url: location.href, writes})});
  };
  setTimeout(report, 50);
})(window.wamxProbeReceipt);
