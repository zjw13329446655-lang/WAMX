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
      /* G2 · 02·12 封面加载态（按 media id 记录 ok / err；缓存命中立即 ready 不闪烁） */
      uiThumbState: {},
      /* G2 · 03·28 队形切换单次图标重排标记 */
      uiFormPop: "",
      /* G2 · 04·18 就地编辑 IME / 防重复提交 / 失败留场态 */
      uiRenameComposing: false,
      uiRenameBusy: false,
      uiRenameErr: "",
      uiDetailRenameBusy: false,
      uiDetailRenameErr: "",
      /* G2 · 08·24 素材投递浮层、目标快照、歧义目标确认与逐项进度 */
      uiIngest: {
        over: false,
        busy: false,
        status: "",       /* "" | "ambiguous" | "uploading" | "processing" | "done" | "partial" | "error" */
        percent: 0,
        targetLabel: "",
        snapshot: null,   /* { kind, mode, folderId, tagId, targetLabel } */
        pendingFiles: [], /* 歧义目标等待确认的 File[] */
        items: [],        /* [{ id, name, file, status: 'pending'|'uploading'|'ok'|'err', reason }] */
        hasDirWarning: false,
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
        chips.push({ key: "status", kind: "状态", label: this.pathIssues.find(x => x.key === this.status)?.label || stMap[this.status] || this.status });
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

    /* G2 · 08·24 素材投递：判定当前是否处于单一有效目标（空库 / 单一空文件夹 / 单一空标签） */
    uiLibNoOtherFilters() {
      return !(this.q || "").trim() && !this.favorites && !this.unfiled && !this.kind && !this.status && !this.libOrigin;
    },

    uiIngestTarget() {
      const kind = this.importKind === "clip" ? "clip" : "video";
      const kindText = kind === "clip" ? "片段" : "成片";
      const hasFolder = this.folder !== null;
      const hasTag = this.tag !== null;
      const folderObj = hasFolder ? (this.folders || []).find(f => f.id === this.folder) : null;
      const tagObj = hasTag ? (this.tags || []).find(t => t.id === this.tag) : null;
      const folderName = folderObj ? folderObj.name : (hasFolder ? "#" + this.folder : "");
      const tagName = tagObj ? tagObj.name : (hasTag ? "#" + this.tag : "");

      if (hasFolder && hasTag) {
        return {
          mode: "ambiguous",
          kind,
          kindText,
          folderId: this.folder,
          folderName,
          tagId: this.tag,
          tagName,
          label: "已同时选中文件夹「" + folderName + "」与标签「" + tagName + "」，松手后选择归类目标",
          shortLabel: "需选择归类目标",
        };
      }
      if (hasFolder) {
        return {
          mode: "folder",
          kind,
          kindText,
          folderId: this.folder,
          folderName,
          tagId: null,
          tagName: "",
          label: "导入" + kindText + "到文件夹「" + folderName + "」",
          shortLabel: "归入文件夹「" + folderName + "」",
        };
      }
      if (hasTag) {
        return {
          mode: "tag",
          kind,
          kindText,
          folderId: null,
          folderName: "",
          tagId: this.tag,
          tagName,
          label: "导入" + kindText + "并添加标签「" + tagName + "」",
          shortLabel: "添加标签「" + tagName + "」",
        };
      }
      return {
        mode: "library",
        kind,
        kindText,
        folderId: null,
        folderName: "",
        tagId: null,
        tagName: "",
        label: "复制到资源库（导入" + kindText + "）",
        shortLabel: "复制到资源库",
      };
    },

    /* 是否展示常驻投递区（仅全库空 / 单一空文件夹 / 单一空标签；搜索或组合条件查空展示 10·15） */
    uiLibPermanentDrop() {
      if (!this.uiLibNoOtherFilters) return false;
      if (this.folder !== null && this.tag !== null) return false;
      return true;
    },

    uiIngestFailedCount() {
      return (this.uiIngest.items || []).filter(x => x.status === "err" && x.file).length;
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
    nav(v) { if (v !== "lib") this.uiClearIngestHover(); },
    dialogDepth(n) { if (n > 0) this.uiClearIngestHover(); },
    renamingId() { this.uiRenameErr = ""; this.uiRenameComposing = false; this.uiRenameBusy = false; },
    detailRename() { this.uiDetailRenameErr = ""; this.uiRenameComposing = false; this.uiDetailRenameBusy = false; },
    items() { this.$nextTick(() => this.uiCheckCachedThumbs()); },
  },

  mounted() {
    this._uiSwState = new WeakMap();
    this._uiSwTimers = new Map();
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
      this.uiClearIngestHover();
    };
    const onGlobalDragReset = () => this.uiClearIngestHover();
    const onGlobalKeyEsc = (ev) => {
      if (ev.key === "Escape" && this.uiIngest.over) this.uiClearIngestHover();
    };
    window.addEventListener("blur", onWindowBlur);
    window.addEventListener("dragend", onGlobalDragReset);
    window.addEventListener("drop", onGlobalDragReset);
    window.addEventListener("keydown", onGlobalKeyEsc);
    this._uiCleanupFns.push(() => {
      window.removeEventListener("blur", onWindowBlur);
      window.removeEventListener("dragend", onGlobalDragReset);
      window.removeEventListener("drop", onGlobalDragReset);
      window.removeEventListener("keydown", onGlobalKeyEsc);
      clearTimeout(this._uiFormTimer);
    });
    this._uiIngestDepth = 0;
    this.$nextTick(() => this.uiCheckCachedThumbs());
  },

  updated() {
    this.uiSyncSwitches(false);
  },

  beforeUnmount() {
    for (const timer of this._uiSwTimers.values()) clearTimeout(timer);
    this._uiSwTimers.clear();
    clearTimeout(this._musicQT);
    clearTimeout(this._musicPickT);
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
        this._uiSwTimers.delete(wrap);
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

    uiComposing(ev) {
      return !!(ev?.isComposing || ev?.target?.composing || ev?.keyCode === 229);
    },
    uiSearchEsc(which, ev) {
      if (this.uiComposing(ev)) return;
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
      if (!st || (st.prev === Number(rawVal) && st.drag)) return;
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

    /* ----------------------------------------------------------
       G2 · 07 (02·12) 骨架加载与封面状态 (skeleton-load)
       ---------------------------------------------------------- */
    uiThumbClass(m) {
      if (!m) return {};
      const st = this.uiThumbState[m.id];
      if (st === "ok") return { "ui-thumb-ready": true };
      if (st === "err") return { "ui-thumb-err": true };
      return { "ui-thumb-loading": true };
    },

    uiOnThumbLoad(m, ev) {
      if (!m || m.id == null) return;
      if (this.uiThumbState[m.id] === "err") return;
      if (ev && ev.target && typeof PLACEHOLDER !== "undefined" && ev.target.src === PLACEHOLDER) {
        this.uiThumbState[m.id] = "err";
        return;
      }
      this.uiThumbState[m.id] = "ok";
    },

    uiOnThumbError(m, ev) {
      if (m && m.id != null) this.uiThumbState[m.id] = "err";
      if (typeof this.onImgError === "function") this.onImgError(ev);
    },

    uiCheckCachedThumbs() {
      const grid = this.$refs && this.$refs.mediaGrid;
      if (!grid) return;
      grid.querySelectorAll(".card[data-id] .thumb img").forEach(img => {
        const card = img.closest(".card[data-id]");
        const id = card && Number(card.getAttribute("data-id"));
        if (!id || this.uiThumbState[id]) return;
        if (img.complete && img.naturalWidth > 0) {
          this.uiThumbState[id] = "ok";
        }
      });
    },

    /* ----------------------------------------------------------
       G2 · 08 (03·28) 队形切换 (formation-switch)
       仅按钮内小图形重排，复用 changeView 保持选中、焦点与滚动
       ---------------------------------------------------------- */
    uiChangeView(view) {
      if (!this.uiReducedMotion()) {
        this.uiFormPop = "";
        this.$nextTick(() => {
          this.uiFormPop = view;
          clearTimeout(this._uiFormTimer);
          this._uiFormTimer = setTimeout(() => { this.uiFormPop = ""; }, 280);
        });
      }
      this.changeView(view);
    },

    /* ----------------------------------------------------------
       G2 · 10 (04·18) 就地编辑 (inline-edit)
       IME 组合态保护 + Enter/blur 单次提交 + Esc 还原 + 失败留场修正
       ---------------------------------------------------------- */
    uiIsImeEvent(ev) {
      return !!(this.uiRenameComposing || (ev && (ev.isComposing || ev.keyCode === 229)));
    },

    uiCancelCardRename() {
      this.uiRenameErr = "";
      this.uiRenameBusy = false;
      this.uiRenameComposing = false;
      const targetId = this.renamingId;
      this.cancelRename();
      this.$nextTick(() => {
        if (targetId && typeof this.focusMedia === "function") this.focusMedia(targetId);
      });
    },

    async uiCommitCardRename(m, source, ev) {
      if (source === "enter" && this.uiIsImeEvent(ev)) return;
      if (this.renamingId !== m.id || this.uiRenameBusy) return;
      const v = (this.renameValue || "").trim();
      if (!v) {
        if (source === "blur") {
          this.uiCancelCardRename();
          return;
        }
        this.uiRenameErr = "名称不能为空（按 Esc 取消）";
        return;
      }
      if (v === m.name) {
        this.uiCancelCardRename();
        return;
      }
      this.uiRenameBusy = true;
      this.uiRenameErr = "";
      try {
        const d = await this.patchMedia(m.id, { name: v });
        m.name = (d && d.name) || v;
        this.renamingId = null;
        this.renameValue = "";
        if (this.q || this.libSort === "name") this.loadMedia();
        this.showToast("已重命名为「" + m.name + "」（仅软件内）", "ok");
        this.$nextTick(() => {
          if (typeof this.focusMedia === "function") this.focusMedia(m.id);
        });
      } catch (e) {
        /* 失败保留原位可修正状态与用户输入，不丢稿 */
        this.uiRenameErr = this.errText ? this.errText(e, "重命名失败，请重试") : "重命名失败，请重试";
        this.$nextTick(() => {
          const inp = document.querySelector('.card[data-id="' + m.id + '"] .rename-inline');
          if (inp) inp.focus({ preventScroll: true });
        });
      } finally {
        this.uiRenameBusy = false;
      }
    },

    uiCancelDetailRename() {
      this.uiDetailRenameErr = "";
      this.uiDetailRenameBusy = false;
      this.uiRenameComposing = false;
      this.detailRename = false;
    },

    async uiCommitDetailRename(source, ev) {
      if (source === "enter" && this.uiIsImeEvent(ev)) return;
      const m = this.detail;
      if (!m || !this.detailRename || this.uiDetailRenameBusy) return;
      const v = (this.detailRenameValue || "").trim();
      if (!v) {
        if (source === "blur") { this.uiCancelDetailRename(); return; }
        this.uiDetailRenameErr = "名称不能为空";
        return;
      }
      if (v === m.name) {
        this.uiCancelDetailRename();
        return;
      }
      this.uiDetailRenameBusy = true;
      this.uiDetailRenameErr = "";
      try {
        const d = await this.patchMedia(m.id, { name: v });
        m.name = (d && d.name) || v;
        this.detailRename = false;
        this.refreshOnClose = true;
        this.showToast("已重命名为「" + m.name + "」（仅软件内）", "ok");
      } catch (e) {
        this.uiDetailRenameErr = this.errText ? this.errText(e, "重命名失败，请重试") : "重命名失败，请重试";
        this.$nextTick(() => {
          if (this.$refs && this.$refs.reviewName) this.$refs.reviewName.focus({ preventScroll: true });
        });
      } finally {
        this.uiDetailRenameBusy = false;
      }
    },

    /* ----------------------------------------------------------
       G2 · 11 (08·24) 素材投递 (ingest)
       外部文件精准识别 + 目标快照冻结 + 歧义目标确认 + 逐项进度与失败重试
       ---------------------------------------------------------- */
    uiIsExternalFileDrag(ev) {
      if (window.__WAMX_INTERNAL_DRAG) return false;
      if (this.nav !== "lib") return false;
      if (this.dialogDepth > 0 || this.settingsOpen || this.detail || (this.trimDlg && this.trimDlg.open)) return false;
      if (this.loading || this.loadError || this.importBusy || this.uiIngest.busy) return false;
      const dt = ev && ev.dataTransfer;
      if (!dt || !dt.types) return false;
      const types = Array.from(dt.types);
      return types.includes("Files");
    },

    uiClearIngestHover() {
      this._uiIngestDepth = 0;
      if (this.uiIngest) this.uiIngest.over = false;
    },

    uiOnLibDragEnter(ev) {
      if (!this.uiIsExternalFileDrag(ev)) return;
      ev.preventDefault();
      this._uiIngestDepth = (this._uiIngestDepth || 0) + 1;
      this.uiIngest.over = true;
    },

    uiOnLibDragOver(ev) {
      if (!this.uiIsExternalFileDrag(ev)) return;
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
      this.uiIngest.over = true;
    },

    uiOnLibDragLeave(ev) {
      if (!this.uiIngest.over) return;
      const body = this.$refs && this.$refs.libBody;
      this._uiIngestDepth = Math.max(0, (this._uiIngestDepth || 1) - 1);
      if (this._uiIngestDepth === 0 || (body && !body.contains(ev.relatedTarget))) {
        this.uiClearIngestHover();
      }
    },

    uiOnLibDrop(ev) {
      const valid = this.uiIsExternalFileDrag(ev);
      this.uiClearIngestHover();
      if (!valid) return;
      ev.preventDefault();
      ev.stopPropagation();

      const dt = ev.dataTransfer;
      const entries = dt && dt.items ? Array.from(dt.items) : [];
      let hasDir = false;
      for (const it of entries) {
        if (it.webkitGetAsEntry) {
          const entry = it.webkitGetAsEntry();
          if (entry && entry.isDirectory) hasDir = true;
        }
      }
      const files = dt && dt.files ? Array.from(dt.files) : [];
      if (!files.length && !hasDir) return;

      const target = this.uiIngestTarget;
      this.uiIngest.hasDirWarning = hasDir;
      if (hasDir && !files.some(f => this.uiIsVideoFile(f))) {
        this.uiIngest.status = "error";
        this.uiIngest.targetLabel = target.shortLabel;
        this.uiIngest.items = [{ id: "dir", name: "检测到系统文件夹", file: null, status: "err", reason: "请使用「扫描文件夹」保留原件，不默认递归复制" }];
        return;
      }

      /* 文件夹与标签同时激活时，防静默双写：先由用户明确选择一个目标或取消 */
      if (target.mode === "ambiguous") {
        this.uiIngest.status = "ambiguous";
        this.uiIngest.targetLabel = target.label;
        this.uiIngest.snapshot = { ...target };
        this.uiIngest.pendingFiles = files;
        this.uiIngest.items = files.map((f, i) => ({ id: "p" + i, name: f.name, file: f, status: "pending", reason: "" }));
        return;
      }

      this.uiStartIngest(files, {
        mode: target.mode,
        kind: target.kind,
        kindText: target.kindText,
        folderId: target.folderId,
        tagId: target.tagId,
        targetLabel: target.shortLabel,
      });
    },

    uiResolveAmbiguousIngest(choice) {
      const snap = this.uiIngest.snapshot;
      const files = this.uiIngest.pendingFiles || [];
      if (!snap || !files.length || choice === "cancel") {
        this.uiCloseIngestPanel();
        return;
      }
      const frozen = {
        mode: choice,
        kind: snap.kind,
        kindText: snap.kindText,
        folderId: choice === "folder" ? snap.folderId : null,
        tagId: choice === "tag" ? snap.tagId : null,
        targetLabel: choice === "folder"
          ? "归入文件夹「" + snap.folderName + "」"
          : choice === "tag"
            ? "添加标签「" + snap.tagName + "」"
            : "复制到资源库",
      };
      this.uiIngest.pendingFiles = [];
      this.uiStartIngest(files, frozen);
    },

    uiIsVideoFile(file) {
      if (!file) return false;
      if (file.type && file.type.startsWith("video/")) return true;
      return /\.(mp4|mov|m4v|mkv|avi|flv|webm|ts)$/i.test(file.name || "");
    },

    async uiStartIngest(files, frozenSnapshot) {
      const items = files.map((f, idx) => {
        const okType = this.uiIsVideoFile(f);
        return {
          id: "ing_" + Date.now() + "_" + idx,
          name: f.name || ("未命名_" + (idx + 1)),
          file: f,
          status: okType ? "pending" : "err",
          reason: okType ? "" : "不支持的视频格式",
        };
      });
      this.uiIngest.snapshot = frozenSnapshot;
      this.uiIngest.targetLabel = frozenSnapshot.targetLabel;
      this.uiIngest.items = items;
      this.uiIngest.percent = 0;

      const validItems = items.filter(x => x.status === "pending");
      if (!validItems.length) {
        this.uiIngest.status = "error";
        return;
      }

      this.uiIngest.busy = true;
      this.uiIngest.status = "uploading";
      validItems.forEach(x => { x.status = "uploading"; });

      /* 抛出意图事件供 Codex / Tauri 原生桥去重或接管 */
      try {
        window.dispatchEvent(new CustomEvent("wamx:ingest-intent", {
          detail: { snapshot: frozenSnapshot, count: validItems.length },
        }));
      } catch (e) {}

      try {
        let data;
        if (typeof window.WAMX_INGEST_HANDLER === "function") {
          data = await window.WAMX_INGEST_HANDLER(frozenSnapshot, validItems.map(x => x.file), (pct) => {
            this.uiIngest.percent = Math.min(99, Math.max(0, Math.round(pct)));
          });
        } else {
          data = await this.uiUploadIngestBatch(validItems.map(x => x.file), frozenSnapshot);
        }
        const errs = (data && data.errors) || [];
        const errMap = new Map(errs.map(e => [e.name, e.reason || "入库失败"]));
        for (const it of validItems) {
          if (errMap.has(it.name)) {
            it.status = "err";
            it.reason = errMap.get(it.name);
          } else {
            it.status = "ok";
            it.reason = "已入库";
          }
        }
        const okCount = items.filter(x => x.status === "ok").length;
        const errCount = items.filter(x => x.status === "err").length;
        this.uiIngest.percent = 100;
        this.uiIngest.status = errCount === 0 ? "done" : (okCount > 0 ? "partial" : "error");
        if (okCount > 0) {
          this.bcSetReceipt("已投递 " + okCount + " 项 · " + frozenSnapshot.targetLabel, "lib", errCount ? "info" : "ok");
          this.loadMedia();
          this.loadStats();
          this.loadFolders();
          this.loadTags();
        }
      } catch (e) {
        const msg = this.errText ? this.errText(e, "投递失败") : "投递失败";
        for (const it of validItems) {
          if (it.status === "uploading") { it.status = "err"; it.reason = msg; }
        }
        this.uiIngest.status = items.some(x => x.status === "ok") ? "partial" : "error";
      } finally {
        this.uiIngest.busy = false;
      }
    },

    uiUploadIngestBatch(files, snap) {
      return new Promise((resolve, reject) => {
        const params = new URLSearchParams({ kind: snap.kind || "video" });
        if (snap.mode === "folder" && snap.folderId != null) params.set("folder", String(snap.folderId));
        if (snap.mode === "tag" && snap.tagId != null) params.set("tag_id", String(snap.tagId));
        const fd = new FormData();
        files.forEach(f => fd.append("files", f));
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/upload?" + params.toString());
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable) {
            const p = Math.round((e.loaded / e.total) * 100);
            this.uiIngest.percent = Math.min(99, p);
            if (p >= 100) this.uiIngest.status = "processing";
          }
        };
        xhr.onload = () => {
          let body = {};
          try { body = JSON.parse(xhr.responseText || "{}"); } catch (e) {}
          if (xhr.status >= 200 && xhr.status < 300) resolve(body.data || {});
          else reject(new Error(body.detail || xhr.statusText || "上传失败"));
        };
        xhr.onerror = () => reject(new Error("无法连接本地服务"));
        xhr.send(fd);
      });
    },

    uiRetryIngestFailed() {
      if (this.uiIngest.busy || !this.uiIngest.snapshot) return;
      const retryFiles = (this.uiIngest.items || [])
        .filter(x => x.status === "err" && x.file && this.uiIsVideoFile(x.file))
        .map(x => x.file);
      if (!retryFiles.length) return;
      this.uiStartIngest(retryFiles, this.uiIngest.snapshot);
    },

    uiCloseIngestPanel() {
      if (this.uiIngest.busy) return;
      this.uiIngest.status = "";
      this.uiIngest.items = [];
      this.uiIngest.pendingFiles = [];
      this.uiIngest.snapshot = null;
      this.uiIngest.percent = 0;
      this.uiIngest.hasDirWarning = false;
    },
  },
};
