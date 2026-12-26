/* ============================================================
   WAMX 0.9.13 · 全局交互组件升级逻辑 (ui-interactions.js)
   Vue 3 Options API Mixin —— 独立于 app.js 业务层，零外链、离线运行
   本文件按批次持续扩展：G1 → G6
   ============================================================ */

const uiInteractions = {
  data() {
    return {
      /* G1 · 02·07 倾斜滑块状态（严格限定三处：fadeIn / fadeOut / gridSize） */
      uiTilt: {
        fadeIn:   { drag: false, tilt: 0, pct: 0, left: "50%", prev: null },
        fadeOut:  { drag: false, tilt: 0, pct: 0, left: "50%", prev: null },
        gridSize: { drag: false, tilt: 0, pct: 35.3, left: "35.3%", prev: null },
      },
    };
  },

  computed: {
    /* G1 · 10·15 不落空搜索：素材库当前激活的单项筛选条件 */
    uiLibFilterChips() {
      const chips = [];
      const q = (this.q || "").trim();
      if (q) chips.push({ key: "q", kind: "关键词", label: "「" + q + "」" });
      if (this.folder !== null) {
        const f = (this.folders || []).find(x => x.id === this.folder);
        chips.push({ key: "folder", kind: "文件夹", label: f ? f.name : "#" + this.folder });
      }
      if (this.unfiled) chips.push({ key: "unfiled", kind: "分类", label: "未分组" });
      if (this.tag !== null) {
        const t = (this.tags || []).find(x => x.id === this.tag);
        chips.push({ key: "tag", kind: "标签", label: t ? t.name : "#" + this.tag });
      }
      if (this.favorites) chips.push({ key: "favorites", kind: "收藏", label: "五星收藏" });
      if (this.kind) {
        chips.push({ key: "kind", kind: "类型", label: this.kind === "clip" ? "片段" : "成片" });
      }
      if (this.status) {
        const stMap = { missing: "已失效", unavailable: "不可用", ok: "正常" };
        chips.push({ key: "status", kind: "状态", label: stMap[this.status] || this.status });
      }
      if (this.libOrigin) {
        const orMap = { manual: "手动裁剪", split: "自动拆条", file: "普通导入" };
        chips.push({ key: "libOrigin", kind: "来源", label: orMap[this.libOrigin] || this.libOrigin });
      }
      return chips;
    },

    /* G1 · 10·15 不落空搜索：音乐库当前激活的单项筛选条件 */
    uiMusicFilterChips() {
      const chips = [];
      const q = (this.musicQ || "").trim();
      if (q) chips.push({ key: "q", kind: "关键词", label: "「" + q + "」" });
      if (this.musicTag != null) {
        const tg = (this.musicTagRows || this.musicTags || []).find(x => x.id === this.musicTag);
        chips.push({ key: "tag", kind: "标签", label: tg ? tg.name : "#" + this.musicTag });
      }
      if (this.musicFavoriteOnly) chips.push({ key: "fav", kind: "收藏", label: "我的收藏" });
      return chips;
    },

    /* G1 · 10·15 不落空搜索：框架选材弹窗当前激活的单项筛选条件 */
    uiPickerFilterChips() {
      const p = this.picker || {};
      const chips = [];
      const q = (p.q || "").trim();
      if (q) chips.push({ key: "q", kind: "关键词", label: "「" + q + "」" });
      if (p.ratio) chips.push({ key: "ratio", kind: "比例", label: p.ratio });
      if (p.kind) chips.push({ key: "kind", kind: "类型", label: p.kind === "clip" ? "片段" : "成片 / 素材" });
      if (p.tag !== null && p.tag !== undefined) {
        const t = (this.tags || []).find(x => x.id === p.tag);
        chips.push({ key: "tag", kind: "标签", label: t ? t.name : "#" + p.tag });
      }
      if (p.filter && p.filter !== "all") {
        chips.push({ key: "filter", kind: "状态", label: p.filter === "fresh" ? "未添加" : "已添加" });
      }
      return chips;
    },

    /* G1 · 10·15 不落空搜索：任务选曲弹窗当前激活的单项筛选条件 */
    uiMusicPickFilterChips() {
      const p = this.musicPick || {};
      const chips = [];
      const q = (p.q || "").trim();
      if (q) chips.push({ key: "q", kind: "关键词", label: "「" + q + "」" });
      if (p.tag !== null && p.tag !== undefined) {
        const tg = (this.musicTagRows || this.musicTags || []).find(x => x.id === p.tag);
        chips.push({ key: "tag", kind: "标签", label: tg ? tg.name : "#" + p.tag });
      }
      return chips;
    },
  },

  watch: {
    /* 异步受控开关真实值落库后触发单次拉伸回弹，避免取消/失败误点亮 */
    "fwSlot.auto_rule"() { this.uiSyncSwitches(true); },
    "taskWatermark.asset_id"() { this.uiSyncSwitches(true); },
    "taskCta.asset_id"() { this.uiSyncSwitches(true); },
    "taskMusic.enabled"() { this.uiSyncSwitches(true); },
    "taskMusic.fade_in"(v) { this.uiSyncTiltValue("fadeIn", v, 0, 5); },
    "taskMusic.fade_out"(v) { this.uiSyncTiltValue("fadeOut", v, 0, 5); },
    gridSize(v) { this.uiSyncTiltValue("gridSize", v, 108, 244); },
  },

  mounted() {
    this._uiSwState = new WeakMap();
    this._uiSwTimers = new WeakMap();
    this._uiTiltTimers = {};
    this._uiCleanupFns = [];

    this.uiInitSwitches();
    this.uiSyncTiltValue("fadeIn", this.taskMusic ? this.taskMusic.fade_in : 0, 0, 5);
    this.uiSyncTiltValue("fadeOut", this.taskMusic ? this.taskMusic.fade_out : 0, 0, 5);
    this.uiSyncTiltValue("gridSize", this.gridSize || 156, 108, 244);

    const onWindowBlur = () => {
      for (const k of Object.keys(this.uiTilt)) {
        this.uiTilt[k].drag = false;
        this.uiTilt[k].tilt = 0;
      }
    };
    window.addEventListener("blur", onWindowBlur);
    this._uiCleanupFns.push(() => window.removeEventListener("blur", onWindowBlur));
  },

  updated() {
    this.uiSyncSwitches(false);
  },

  beforeUnmount() {
    if (this._uiTiltTimers) {
      for (const k of Object.keys(this._uiTiltTimers)) {
        clearTimeout(this._uiTiltTimers[k]);
      }
    }
    if (this._uiCleanupFns) {
      for (const fn of this._uiCleanupFns) {
        try { fn(); } catch (e) {}
      }
    }
  },

  methods: {
    uiReducedMotion() {
      if (this.reduceMotion) return true;
      if (document.documentElement.getAttribute("data-motion") === "reduce") return true;
      try {
        return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
      } catch (e) {
        return false;
      }
    },

    /* ----------------------------------------------------------
       G1 · 01 (01·18) 拉伸开关 (stretch-toggle)
       ---------------------------------------------------------- */
    uiInitSwitches() {
      const root = document.getElementById("app") || document.body;
      const seedAll = () => {
        root.querySelectorAll('.switch input[type="checkbox"]').forEach(inp => {
          if (!this._uiSwState.has(inp)) this._uiSwState.set(inp, !!inp.checked);
        });
      };
      seedAll();

      const onChange = (ev) => {
        const inp = ev.target;
        if (!inp || inp.type !== "checkbox" || !inp.closest(".switch")) return;
        const prev = this._uiSwState.has(inp) ? this._uiSwState.get(inp) : !inp.checked;
        this.$nextTick(() => {
          requestAnimationFrame(() => {
            if (!inp.isConnected) return;
            const now = !!inp.checked;
            this._uiSwState.set(inp, now);
            if (now !== prev) this.uiTriggerSwitchStretch(inp, now);
          });
        });
      };
      root.addEventListener("change", onChange, false);
      this._uiCleanupFns.push(() => root.removeEventListener("change", onChange, false));
    },

    uiSyncSwitches(animateChanges) {
      if (!this._uiSwState) return;
      this.$nextTick(() => {
        const root = document.getElementById("app") || document.body;
        root.querySelectorAll('.switch input[type="checkbox"]').forEach(inp => {
          const now = !!inp.checked;
          if (!this._uiSwState.has(inp)) {
            this._uiSwState.set(inp, now);
            return;
          }
          const prev = this._uiSwState.get(inp);
          if (now !== prev) {
            this._uiSwState.set(inp, now);
            if (animateChanges) this.uiTriggerSwitchStretch(inp, now);
          }
        });
      });
    },

    uiTriggerSwitchStretch(inp, checked) {
      if (this.uiReducedMotion()) return;
      const wrap = inp && inp.closest(".switch");
      if (!wrap || inp.disabled) return;
      const prevTimer = this._uiSwTimers.get(wrap);
      if (prevTimer) clearTimeout(prevTimer);
      wrap.classList.remove("ui-sw-on", "ui-sw-off");
      void wrap.offsetWidth;
      wrap.classList.add(checked ? "ui-sw-on" : "ui-sw-off");
      const tid = setTimeout(() => {
        wrap.classList.remove("ui-sw-on", "ui-sw-off");
      }, 310);
      this._uiSwTimers.set(wrap, tid);
    },

    /* 保护「自动拉取」开关：打开规则弹窗或取消时绝不误点亮；关闭请求失败时由真实 auto_rule 驱动 */
    uiFwRuleToggle(ev) {
      const inp = ev && ev.target;
      const desired = !!(inp && inp.checked);
      const actual = !!(this.fwSlot && this.fwSlot.auto_rule);
      if (inp) inp.checked = actual;
      if (desired) {
        this.fwOpenRule();
      } else if (this.fwSlot && typeof this.fwRuleToggle === "function") {
        this.fwRuleToggle({ target: { checked: false } });
      }
    },

    /* ----------------------------------------------------------
       G1 · 02 (01·02) 橡皮搜索框 (rubber-search)
       ---------------------------------------------------------- */
    uiClearSearch(which) {
      if (which === "lib") {
        this.q = "";
        this.resetAndLoad();
        this.$nextTick(() => this.$refs.libSearch && this.$refs.libSearch.focus());
      } else if (which === "music") {
        this.musicQ = "";
        this.musicSearchNow();
        this.$nextTick(() => this.$refs.musicSearch && this.$refs.musicSearch.focus());
      } else if (which === "picker") {
        this.picker.q = "";
        this.pickerLoad();
        this.$nextTick(() => this.$refs.pickerSearch && this.$refs.pickerSearch.focus());
      } else if (which === "musicPick") {
        this.musicPick.q = "";
        this.loadMusicPick();
        this.$nextTick(() => this.$refs.musicPickSearch && this.$refs.musicPickSearch.focus());
      }
    },

    uiSearchEsc(which, ev) {
      const val = which === "lib" ? this.q
        : which === "music" ? this.musicQ
        : which === "picker" ? (this.picker && this.picker.q)
        : (this.musicPick && this.musicPick.q);
      if (val) {
        if (ev) { ev.preventDefault(); ev.stopPropagation(); }
        this.uiClearSearch(which);
      } else if (which === "lib" || which === "music") {
        if (ev) ev.stopPropagation();
        if (ev && ev.target) ev.target.blur();
      }
    },

    /* ----------------------------------------------------------
       G1 · 03 (10·15) 不落空搜索 (no-dead-end-search)
       单项撤销筛选条件并保持焦点去处
       ---------------------------------------------------------- */
    uiFocusAfterChipRemove(containerEl, index, fallbackEl) {
      this.$nextTick(() => {
        if (containerEl && containerEl.isConnected) {
          const btns = containerEl.querySelectorAll("button:not(:disabled)");
          if (btns.length) {
            const target = btns[Math.min(index, btns.length - 1)];
            if (target) { target.focus({ preventScroll: true }); return; }
          }
        }
        if (fallbackEl && fallbackEl.isConnected && !fallbackEl.disabled) {
          fallbackEl.focus({ preventScroll: true });
        }
      });
    },

    uiRemoveLibFilter(key, idx, ev) {
      const box = ev && ev.currentTarget ? ev.currentTarget.closest(".ui-nde-chips") : null;
      if (key === "q") this.q = "";
      else if (key === "folder") this.folder = null;
      else if (key === "unfiled") this.unfiled = false;
      else if (key === "tag") this.tag = null;
      else if (key === "favorites") this.favorites = false;
      else if (key === "kind") this.kind = "";
      else if (key === "status") this.status = "";
      else if (key === "libOrigin") this.libOrigin = "";
      this.resetAndLoad();
      this.uiFocusAfterChipRemove(box, idx, this.$refs.libSearch);
    },

    uiRemoveMusicFilter(key, idx, ev) {
      const box = ev && ev.currentTarget ? ev.currentTarget.closest(".ui-nde-chips") : null;
      if (key === "q") this.musicQ = "";
      else if (key === "tag") this.musicTag = null;
      else if (key === "fav") this.musicFavoriteOnly = false;
      this.loadMusic();
      this.uiFocusAfterChipRemove(box, idx, this.$refs.musicSearch);
    },

    uiRemovePickerFilter(key, idx, ev) {
      const box = ev && ev.currentTarget ? ev.currentTarget.closest(".ui-nde-chips") : null;
      if (key === "q") this.picker.q = "";
      else if (key === "ratio") this.picker.ratio = "";
      else if (key === "kind") this.picker.kind = "";
      else if (key === "tag") this.picker.tag = null;
      else if (key === "filter") this.picker.filter = "all";
      this.pickerLoad();
      this.uiFocusAfterChipRemove(box, idx, this.$refs.pickerSearch);
    },

    uiClearPickerFilters() {
      this.picker.q = "";
      this.picker.ratio = "";
      this.picker.kind = "";
      this.picker.tag = null;
      this.picker.filter = "all";
      this.pickerLoad();
      this.$nextTick(() => this.$refs.pickerSearch && this.$refs.pickerSearch.focus());
    },

    uiRemoveMusicPickFilter(key, idx, ev) {
      const box = ev && ev.currentTarget ? ev.currentTarget.closest(".ui-nde-chips") : null;
      if (key === "q") this.musicPick.q = "";
      else if (key === "tag") this.musicPick.tag = null;
      this.loadMusicPick();
      this.uiFocusAfterChipRemove(box, idx, this.$refs.musicPickSearch);
    },

    uiClearMusicPickFilters() {
      this.musicPick.q = "";
      this.musicPick.tag = null;
      this.loadMusicPick();
      this.$nextTick(() => this.$refs.musicPickSearch && this.$refs.musicPickSearch.focus());
    },

    /* ----------------------------------------------------------
       G1 · 04/05 (02·34 & 07·33) 标签多选 & 标签流 FLIP 补位 + 焦点接续
       ---------------------------------------------------------- */
    uiMusicTagName(id) {
      const list = this.musicTags || this.musicTagRows || [];
      const found = list.find(t => t.id === id);
      return found ? found.name : "#" + id;
    },

    uiFlipFlow(refName, mutateFn, focusAfter) {
      const el = this.$refs && this.$refs[refName];
      const before = new Map();
      if (el && !this.uiReducedMotion()) {
        el.querySelectorAll("[data-chip-key]").forEach(node => {
          before.set(node.getAttribute("data-chip-key"), node.getBoundingClientRect());
        });
      }
      mutateFn();
      this.$nextTick(() => {
        const container = this.$refs && this.$refs[refName];
        if (container && !this.uiReducedMotion()) {
          container.querySelectorAll("[data-chip-key]").forEach(node => {
            const key = node.getAttribute("data-chip-key");
            const to = node.getBoundingClientRect();
            const from = before.get(key);
            if (!from) {
              if (node.animate) {
                node.animate(
                  [{ opacity: 0.45, transform: "translateY(3px) scale(.96)" }, { opacity: 1, transform: "none" }],
                  { duration: 170, easing: "ease-out" }
                );
              }
            } else if (Math.abs(from.left - to.left) > 0.5 || Math.abs(from.top - to.top) > 0.5) {
              if (node.animate) {
                node.animate(
                  [{ transform: "translate(" + (from.left - to.left) + "px," + (from.top - to.top) + "px)" }, { transform: "none" }],
                  { duration: 200, easing: "ease-out" }
                );
              }
            }
          });
        }
        if (typeof focusAfter === "function") focusAfter(container);
      });
    },

    uiToggleBatchTag(name) {
      this.uiFlipFlow("batchTagTray", () => this.toggleBatchTag(name));
    },

    uiBatchTagRemove(name, idx) {
      this.uiFlipFlow("batchTagTray", () => this.toggleBatchTag(name), (tray) => {
        const fallback = this.$refs.batchTagPick && this.$refs.batchTagPick.querySelector('[data-tag-key="' + CSS.escape(String(name)) + '"]');
        this.uiFocusAfterChipRemove(tray, idx, fallback);
      });
    },

    uiBatchTagClear() {
      this.uiFlipFlow("batchTagTray", () => { this.batchTagSel = []; }, () => {
        const first = this.$refs.batchTagPick && this.$refs.batchTagPick.querySelector("button");
        if (first) first.focus({ preventScroll: true });
      });
    },

    uiToggleMusicTag(id) {
      this.uiFlipFlow("musicTagTray", () => this.toggleMusicTag(id));
    },

    uiMusicTagRemove(id, idx) {
      this.uiFlipFlow("musicTagTray", () => this.toggleMusicTag(id), (tray) => {
        const fallback = this.$refs.musicTagPick && this.$refs.musicTagPick.querySelector('[data-tag-key="' + CSS.escape(String(id)) + '"]');
        this.uiFocusAfterChipRemove(tray, idx, fallback);
      });
    },

    uiMusicTagClear() {
      this.uiFlipFlow("musicTagTray", () => { this.musicTagsDlg.selected = []; }, () => {
        const first = this.$refs.musicTagPick && this.$refs.musicTagPick.querySelector("button");
        if (first) first.focus({ preventScroll: true });
      });
    },

    uiToggleMusicBatchTag(id) {
      this.uiFlipFlow("musicBatchTagTray", () => this.toggleMusicBatchTag(id));
    },

    uiMusicBatchTagRemove(id, idx) {
      this.uiFlipFlow("musicBatchTagTray", () => this.toggleMusicBatchTag(id), (tray) => {
        const fallback = this.$refs.musicBatchTagPick && this.$refs.musicBatchTagPick.querySelector('[data-tag-key="' + CSS.escape(String(id)) + '"]');
        this.uiFocusAfterChipRemove(tray, idx, fallback);
      });
    },

    uiMusicBatchTagClear() {
      this.uiFlipFlow("musicBatchTagTray", () => { this.musicBatchTagSel = []; }, () => {
        const first = this.$refs.musicBatchTagPick && this.$refs.musicBatchTagPick.querySelector("button");
        if (first) first.focus({ preventScroll: true });
      });
    },

    uiToggleRuleTag(t) {
      this.uiFlipFlow("ruleTagTray", () => this.ruleTagToggle(t));
    },

    uiRuleTagRemove(name, idx) {
      this.uiFlipFlow("ruleTagTray", () => {
        const i = this.ruleTags.indexOf(name);
        if (i >= 0) this.ruleTags.splice(i, 1);
      }, (tray) => {
        const fallback = this.$refs.ruleTagPick && this.$refs.ruleTagPick.querySelector('[data-tag-key="' + CSS.escape(String(name)) + '"]');
        this.uiFocusAfterChipRemove(tray, idx, fallback);
      });
    },

    uiRuleTagClear() {
      this.uiFlipFlow("ruleTagTray", () => { this.ruleTags = []; }, () => {
        const first = this.$refs.ruleTagPick && this.$refs.ruleTagPick.querySelector("button");
        if (first) first.focus({ preventScroll: true });
      });
    },

    uiPickerTrayRemove(id, idx) {
      this.uiFlipFlow("pickerTray", () => this.pickerRemove(id), (tray) => {
        this.uiFocusAfterChipRemove(tray, idx, this.$refs.pickerSearch);
      });
    },

    /* ----------------------------------------------------------
       G1 · 06 (02·07) 倾斜滑块 (tilt-slider)
       仅用于 BGM 淡入、BGM 淡出、素材库缩略图大小；带边缘避让与松手回正
       ---------------------------------------------------------- */
    uiSyncTiltValue(key, rawVal, min, max, inputEl) {
      const st = this.uiTilt[key];
      if (!st) return;
      const v = Number(rawVal);
      const safe = Number.isFinite(v) ? Math.max(min, Math.min(max, v)) : min;
      const p = max > min ? (safe - min) / (max - min) : 0;
      st.pct = p * 100;
      st.prev = safe;
      st.left = this.uiComputeTiltLeft(p, inputEl);
    },

    uiComputeTiltLeft(p, inputEl) {
      const baseCalc = "calc(" + (p * 100).toFixed(2) + "% + " + (8 - 16 * p).toFixed(2) + "px)";
      if (!inputEl || !inputEl.isConnected) return baseCalc;
      const rail = inputEl.closest(".ui-tilt-rail");
      if (!rail) return baseCalc;
      const rr = rail.getBoundingClientRect();
      if (!rr.width) return baseCalc;
      const bubble = rail.querySelector(".ui-tilt-bubble");
      const bw = (bubble && bubble.offsetWidth) || 48;
      const half = bw / 2;
      const idealCenter = p * rr.width + (8 - 16 * p);
      /* 同时相对视口与最近裁剪容器做边缘避让 */
      const clipBox = rail.closest(".content-sheet, .pd-form, .modal-box");
      const cr = clipBox ? clipBox.getBoundingClientRect() : { left: 0, right: window.innerWidth };
      const minCenter = Math.max(8, cr.left + 8) - rr.left + half;
      const maxCenter = Math.min(window.innerWidth - 8, cr.right - 8) - rr.left - half;
      if (minCenter <= maxCenter) {
        const clamped = Math.max(minCenter, Math.min(maxCenter, idealCenter));
        return clamped.toFixed(1) + "px";
      }
      return baseCalc;
    },

    uiTiltInput(key, min, max, gain, ev) {
      const st = this.uiTilt[key];
      if (!st) return;
      const inp = ev && ev.target;
      const v = Number(inp ? inp.value : min) || 0;
      const prev = st.prev === null ? v : st.prev;
      const delta = v - prev;
      const p = max > min ? Math.max(0, Math.min(1, (v - min) / (max - min))) : 0;
      st.pct = p * 100;
      st.prev = v;
      st.left = this.uiComputeTiltLeft(p, inp);
      if (this.uiReducedMotion()) {
        st.tilt = 0;
      } else {
        st.tilt = Math.max(-12, Math.min(12, delta * gain));
        clearTimeout(this._uiTiltTimers[key]);
        this._uiTiltTimers[key] = setTimeout(() => {
          if (this.uiTilt[key]) this.uiTilt[key].tilt = 0;
        }, 135);
      }
    },

    uiTiltDown(key, min, max, ev) {
      const st = this.uiTilt[key];
      if (!st) return;
      const inp = ev && ev.target;
      st.drag = true;
      const v = Number(inp ? inp.value : min) || 0;
      const p = max > min ? Math.max(0, Math.min(1, (v - min) / (max - min))) : 0;
      st.prev = v;
      st.left = this.uiComputeTiltLeft(p, inp);
    },

    uiTiltUp(key) {
      const st = this.uiTilt[key];
      if (!st) return;
      st.drag = false;
      clearTimeout(this._uiTiltTimers[key]);
      st.tilt = 0;
    },

    uiTiltStyle(key) {
      const st = this.uiTilt[key];
      if (!st) return {};
      return {
        left: st.left,
        "--ui-tilt": (this.uiReducedMotion() ? 0 : st.tilt).toFixed(2) + "deg",
      };
    },

    uiTiltText(key) {
      if (key === "fadeIn") return this.musicFadeText(this.taskMusic ? this.taskMusic.fade_in : 0);
      if (key === "fadeOut") return this.musicFadeText(this.taskMusic ? this.taskMusic.fade_out : 0);
      if (key === "gridSize") return (this.gridSize || 156) + " px";
      return "";
    },
  },
};
