// Run the real frame probe with a deliberately delayed first native write.
"use strict";
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../../../web/static/frame.js"), "utf8");
const title = "WAMX-IPC-PROBE";
const tick = () => new Promise(resolve => setImmediate(resolve));

async function observe(mode) {
  let release, started = false;
  const wait = new Promise(resolve => { release = resolve; });
  const writes = [], calls = [], failures = [];
  const win = {
    async setTitle(value) {
      if (value === title) {
        started = true;
        await wait;
        if (mode === "start") throw new Error("start");
      } else if (mode === "end" && value === title + "-ok") {
        throw new Error("end");
      }
      writes.push(value);
    },
    async isMaximized() {
      if (mode === "query") throw new Error("query");
      return mode === "invalid" ? null : mode === "max";
    }
  };
  const html = {
    getAttribute: k => k === "data-frame" ? "frameless" : null,
    dataset: {}, setAttribute() {}, removeAttribute() {}
  };
  const window = {
    addEventListener() {},
    __TAURI__: {
      window: { getCurrentWindow: () => win },
      core: { async invoke(command) {
        calls.push(command);
        if (mode === "theme" && calls.length > 1) throw new Error("theme");
      } }
    }
  };
  const page = {
    window, URLSearchParams, navigator: {platform: "Win32"},
    console: {error: e => failures.push(e)},
    location: {search: mode === "off" ? "?frame=frameless" : "?probe=1"},
    document: {documentElement: html, getElementById: () => ({querySelectorAll: () => [],setAttribute() {}})}
  };
  vm.runInNewContext(source, page, {timeout: 1500});
  await tick();
  const early = writes.slice();
  release();
  await tick();
  assert.equal(started, mode !== "off");
  assert.deepEqual(failures, []);
  console.log(mode, JSON.stringify({early, writes}));
  assert.deepEqual(early, []);
  assert.equal(calls.length, ["start", "off"].includes(mode) ? 1 : 2);
  const suffix = ["max", "ok"].includes(mode) ? mode : "fail";
  const expected = mode === "off" ? [] : mode === "start" ? [title+"-fail"] : [title, title+"-"+suffix];
  assert.deepEqual(writes, expected);
}

(async () => {
  for (const mode of ["off", "ok", "max", "start", "theme", "query", "invalid", "end"]) await observe(mode);
})().catch(e => { console.error(e); process.exitCode = 1; });
