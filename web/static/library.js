/* 网格、列表和审片共用同一批素材和选择。只持久化显示偏好。 */
const libraryWorkspace = {
  data() {
    let prefs = {};
    try { prefs = JSON.parse(localStorage.getItem("wamx-library-view")) || {}; } catch {}
    const rawSize = Number(prefs.size);
    const clampedSize = Number.isFinite(rawSize) && rawSize > 0 ? Math.min(244, Math.max(108, rawSize)) : 156;
    const gridSize = 108 + Math.round((clampedSize - 108) / 4) * 4;
    return {
      isMac: /Mac/i.test(navigator.platform || ""),
      libView: prefs.view === "list" ? "list" : "grid",
      gridRatio: ["9/16", "16/9", "1/1"].includes(prefs.ratio) ? prefs.ratio : "9/16",
      gridSize,
      libOrigin:"", libSort: "recent", favorites: false, cursorId: null, anchorId: null,
      libMenu: "", libRequest: 0, searchTimer: null,
      inspector: true, reviewFailed: false, refreshOnClose: false,
      pathChecking: false, relinkDlg: null, kindBusy: false,
      destination: null,
    };
  },
  computed: {
    pathIssues() {
      return [{ key:"missing", label:"已失效" }, { key:"review", label:"待核对" },
        { key:"offline", label:"暂不可用" }].filter(x => this.stats[x.key] || this.status === x.key);
    },
    relinkCount() {
      const d = this.relinkDlg;
      return d?.preview ? d.preview.ready + (d.confirmLegacy ? d.preview.confirmable : 0) : 0;
    },
    modKey() { return this.isMac ? "⌘" : "Ctrl+"; },
    effectiveGridSize() {
      if (this.uiGridSizeDrag?.dragging) return this.uiGridSizeDrag.previewSize;
      if (this.uiGridSizeEdit?.previewSize != null) return this.uiGridSizeEdit.previewSize;
      return this.gridSize;
    },
    gridStyle() {
      const size = this.effectiveGridSize;
      if (size === 156 && this.gridRatio === "9/16") {
        return { "--tile-min":"clamp(108px,calc((50cqh - 52px) * .535),180px)", "--tile-ratio":"9/16" };
      }
      const wide = this.gridRatio === "16/9";
      return { "--tile-min": (wide ? size * 1.4 : size) + "px", "--tile-ratio": this.gridRatio };
    },
    selection() { return new Set(this.selectedIds); },
    selectedBytes() {
      return this.selectedItems().reduce((sum, m) => sum + (m.clip_in == null ? m.size_bytes || 0 : 0), 0);
    },
    selectedReferences() { return this.selectedItems().filter(m => m.clip_in != null).length; },
    libLabel() {
      return [this.unfiled ? "未分组" : this.folders.find(f => f.id === this.folder)?.name,
        this.tags.find(t => t.id === this.tag)?.name, this.favorites && "五星收藏",
        this.kind && (this.kind === "clip" ? "片段" : "成片"), this.pathIssues.find(x => x.key === this.status)?.label, this.q && "搜索结果",
      ].filter(Boolean).join(" / ") || "全部素材";
    },
    detailIndex() { return this.detail ? this.items.findIndex(m => m.id === this.detail.id) : -1; },
    // 胶片只渲染当前位置附近的缩略图，避免长列表产生第二套数千个节点。
    filmItems() {
      const start = Math.max(0, Math.min(this.items.length - 25, this.detailIndex - 12));
      return this.items.slice(start, start + 25);
    },
  },
  watch: {
    libView: "saveLibraryView", gridRatio: "saveLibraryView", gridSize: "saveLibraryView",
    favorites() { this.$nextTick(() => this.updateSideInd()); },
    q: {
      flush: "sync",
      handler() {
        clearTimeout(this.searchTimer);
        ++this.libRequest;
        this.searchTimer = setTimeout(() => this.search(), 230);
      },
    },
    nav(p) { if (p !== "lib") { this.libMenu = ""; this.resetDockMagnify(); this.exitSelectMode(); } },
    dialogDepth(n) { if (n) { this.libMenu = ""; this.resetDockMagnify(); } },
    libMenu(v) { if (v) this.resetDockMagnify(); },
    "selectedIds.length"(n) {
      if (n <= 1) {
        if (this.libMenu === "dock") this.libMenu = "";
        this.resetDockMagnify();
      }
    },
  },
  mounted() {
    this._onLibResize = () => {
      if (this.libMenu === "dock") this.libMenu = "";
      this.resetDockMagnify();
    };
    window.addEventListener("resize", this._onLibResize);
  },
  beforeUnmount() {
    window.removeEventListener("focus", this.schedulePathCheck);
    document.removeEventListener("visibilitychange", this.schedulePathCheck);
    if (this._onLibResize) window.removeEventListener("resize", this._onLibResize);
    if (this._dockRaf) { cancelAnimationFrame(this._dockRaf); this._dockRaf = 0; }
    clearTimeout(this._pathTimer);
    clearTimeout(this.searchTimer);
  },
  methods: {
    async submitIngest(rows, checkOnly = false) {
      const state = this.uiIngest;
      if (state.busy || !state.snapshot) return;
      if (!rows.length) { state.status = "error"; return; }
      this.importBusy = state.busy = true;
      state.status = checkOnly ? "processing" : "uploading";
      this.importPercent = state.percent = 0;
      this.importTotal = rows.length;
      this.importError = null;
      this.bcClearReceipt();
      if (!checkOnly) {
        state.batchId = crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
        rows.forEach((row, index) => Object.assign(row, { batch: state.batchId, index, status: "uploading" }));
      }
      const id = state.batchId;
      const valid = data => data?.batchId === id && Array.isArray(data.items) &&
        data.items.length === rows.length && data.items.every((x, index) => x.index === index);
      let data, rejected;
      try {
        if (!checkOnly) {
          try { data = await this.uploadFiles(rows.map(row => row.file), state.snapshot, id); }
          catch (e) {
            // 只有明确拒绝整个请求时，才能断言没有写入。
            if ([400, 413, 422].includes(e.status)) rejected = this.errText(e);
          }
        }
        if (!rejected && !valid(data)) {
          state.status = "processing";
          try { data = await this.api("/api/upload/status?batch_id=" + encodeURIComponent(id)); }
          catch { data = null; }
        }
        const results = valid(data) ? data.items : [];
        rows.forEach((row, index) => {
          const result = results[index];
          if (result?.status === "done" && Number.isSafeInteger(result.mediaId) && result.mediaId > 0) {
            Object.assign(row, { status: "ok", mediaId: result.mediaId, reason: "已入库", file: null });
          } else if (rejected || result?.status === "failed") {
            Object.assign(row, { status: "err", reason: rejected || result.reason || "入库失败" });
          } else {
            row.status = "unknown";
            row.reason = data?.status === "processing" ? "服务仍在处理，请稍后核对" : "结果待核对";
          }
        });
        const n = state.items.filter(x => x.status === "ok").length;
        const unknown = state.items.some(x => x.status === "unknown");
        state.status = unknown ? "unknown" : n === state.items.length ? "done" : n ? "partial" : "error";
        state.percent = unknown ? 0 : 100;
        if (n) this.bcSetReceipt("已入库 " + n + " 项 · " + state.targetLabel, "lib", n === state.items.length ? "ok" : "info");
        if (n || unknown) await this.refreshIngest();
      } finally {
        state.busy = this.importBusy = false;
        this.importPercent = 0;
      }
    },
    checkIngestReceipt() {
      const state = this.uiIngest;
      if (state.status === "unknown") return this.submitIngest(state.items.filter(x => x.batch === state.batchId), true);
    },
    async refreshIngest() {
      const state = this.uiIngest;
      const batch = state.batchId;
      const loads = [this.loadStats(), this.loadFolders(), this.loadTags()];
      // 用户正在审片、翻页或切换筛选时，不能用旧页结果覆盖新请求。
      if (this.detail) this.refreshOnClose = true;
      else if (this.loading || this.loadingMore) this.refreshAfterRead = true;
      else loads.push(this.loadMedia(false, true,
        state.items.filter(item => item.status === "ok" || item.status === "unknown").length));
      const result = await Promise.allSettled(loads);
      if (batch === state.batchId) state.refreshError = result.some(x => x.status === "rejected" || x.value === false);
    },
    pathLabel(m) {
      return { missing:"文件失效", review:"待核对", offline:"暂不可用" }[m.status] || "";
    },
    schedulePathCheck() {
      if (!this._booted || document.hidden || this.license.gate || this.relinkDlg) return;
      clearTimeout(this._pathTimer);
      this._pathTimer = setTimeout(() => this.checkLibraryPaths(), 200);
    },
    async checkLibraryPaths(manual = false) {
      if (this.pathChecking) { this.schedulePathCheck(); return; }
      this.pathChecking = true;
      try {
        const d = await this.api("/api/library/check", { method:"POST" });
        if (d.changed || (manual && !d.deferred)) await this.refreshLibraryPaths(d.merged);
        if (d.deferred) {
          if (manual) this.showToast("正在拆条、出片或发送，结束后自动复查", "info");
          clearTimeout(this._pathTimer);
          this._pathTimer = setTimeout(this.schedulePathCheck, 4000);
          return;
        }
        if (manual || d.changed) {
          const msg = [d.moved && "路径已更新 " + d.moved, d.recovered && "已恢复 " + d.recovered,
            Object.keys(d.merged).length && "已合并 " + Object.keys(d.merged).length,
            d.missing && "失效 " + d.missing, d.review && "待核对 " + d.review,
            d.offline && "暂不可用 " + d.offline].filter(Boolean).join(" · ");
          this.bcSetReceipt(msg || "检查完成，路径没有变化", "lib", d.review || d.offline || d.missing ? "info" : "ok");
        }
      } catch (e) {
        this.showToast(this.errText(e, "素材路径检查失败，请稍后重试"), "err");
      } finally { this.pathChecking = false; }
    },
    async refreshLibraryPaths(merged = {}) {
      const idOf = id => merged[id] || id;
      this.selectedIds = [...new Set(this.selectedIds.map(idOf))];
      this.cursorId = idOf(this.cursorId);
      this.anchorId = idOf(this.anchorId);
      const loads = [this.loadMedia(false, true), this.loadStats(), this.loadTags(), this.loadFolders()];
      if (this.scanDlg) loads.push(this.loadScanRoots());
      if (this.fwCurrentId) loads.push(this.fwRefreshDetail());
      if (this.picker.open) loads.push(this.pickerLoad());
      this.refreshPlan();
      await Promise.all(loads);
      if (this.detail) {
        const current = this.items.find(m => m.id === idOf(this.detail.id));
        if (current) {
          this.detail = current;
          this.reviewFailed = false;
        } else this.closeDetail();
      }
      // 编辑期路径变化也保留草稿和候选快照，保存时由服务端检测并发变更。
      if (this.trimDlg.open) {
        const d = this.trimDlg;
        const m = await this.api("/api/media/" + idOf(d.media.id));
        if (this.trimDlg === d) {
          d.media = m;
          this.reviewFailed = false;
        }
      }
    },
    reviewError() {
      this.reviewFailed = true;
      this.checkLibraryPaths();
    },
    async openRelink(mediaId) {
      if (this.relinkDlg) return;
      clearTimeout(this._pathTimer);
      this.relinkDlg = { groups:[], directory:"", destination:"", busy:true, confirmLegacy:false,
        preview:null, error:"", picking:false };
      const d = this.relinkDlg;
      try {
        const groups = await this.api("/api/library/relink/groups");
        if (!groups.length) {
          this.relinkDlg = null;
          this.showToast("没有待关联的文件。若仍不能预览，请检查视频编码。", "info");
          return;
        }
        d.groups = groups;
        const path = this.items.find(m => m.id === mediaId)?.abs_path || "";
        d.directory = (groups.find(g => path.startsWith(g.directory + "/") ||
          path.startsWith(g.directory + "\\")) || groups[0]).directory;
        this.$nextTick(() => this.$refs.relinkInput?.focus());
      } catch (e) { d.error = this.errText(e); }
      finally { d.busy = false; }
    },
    resetRelink() {
      const d = this.relinkDlg;
      d.preview = null; d.confirmLegacy = false; d.error = "";
    },
    async pickRelinkDirectory() {
      const d = this.relinkDlg;
      d.picking = true;
      try {
        const dir = await window.__TAURI__.core.invoke("plugin:dialog|open", {
          options:{ title:"选择素材现在所在的文件夹", directory:true, multiple:false, canCreateDirectories:false },
        });
        if (dir && this.relinkDlg === d) { d.destination = dir; this.resetRelink(); }
      } catch {
        d.error = "未能打开文件夹选择器，请直接粘贴完整路径。";
      } finally { d.picking = false; }
    },
    closeRelink() {
      if (this.relinkDlg?.busy || this.relinkDlg?.picking) return;
      this.relinkDlg = null;
    },
    async previewRelink() {
      const d = this.relinkDlg;
      if (d.busy || !d.directory || !d.destination.trim()) return;
      this.resetRelink();
      d.busy = true;
      try {
        d.preview = await this.api("/api/library/relink/preview", { method:"POST",
          body:{ directory:d.directory, destination:d.destination.trim() } });
      } catch (e) { d.error = this.errText(e); }
      finally { d.busy = false; }
    },
    async confirmRelink() {
      const d = this.relinkDlg;
      if (d.busy || !d.preview || !this.relinkCount) return;
      d.busy = true;
      try {
        const result = await this.api("/api/library/relink/confirm", { method:"POST",
          body:{ directory:d.directory, destination:d.destination.trim(), token:d.preview.token,
            confirm_legacy:d.confirmLegacy } });
        this.relinkDlg = null;
        await this.refreshLibraryPaths(result.merged);
        const n = Object.keys(result.merged).length;
        this.showToast("已关联 " + result.linked + " 条" + (n ? " · 归并 " + n + " 条" : "") +
          (result.kept ? " · 保留待处理 " + result.kept + " 条" : ""), "ok");
      } catch (e) {
        if (this.relinkDlg === d) { this.resetRelink(); d.error = this.errText(e); }
        else this.showToast("已关联，请刷新查看最新状态", "info");
      } finally { d.busy = false; }
    },
    saveLibraryView() {
      try {
        localStorage.setItem("wamx-library-view", JSON.stringify({ view:this.libView, size:this.gridSize, ratio:this.gridRatio }));
      } catch {}
    },
    mediaCategory(m) { return m.clip_in != null ? "引用原片" : m.tags?.[0]?.name || (m.kind === "clip" ? "片段" : "成片"); },
    changeView(view) {
      this.libView = view;
      this.$nextTick(() => {
        if (this.cursorId) this.focusMedia(this.cursorId);
        else if (this.$refs.libBody) this.$refs.libBody.scrollTop = 0;
      });
    },
    focusMedia(id) {
      const el = this.$refs.mediaGrid?.querySelector('[data-id="' + id + '"]');
      if (!el) return;
      el.focus({ preventScroll:true });
      el.scrollIntoView({ block:"nearest" });
    },
    toggleSelectMode() {
      if (this.selectMode) return this.exitSelectMode();
      this.selectMode = true;
      document.body.classList.add("select-mode");
    },
    exitSelectMode() {
      this.selectMode = false;
      this.selectedIds = [];
      this.cursorId = this.anchorId = null;
      document.body.classList.remove("select-mode");
    },
    selectAllVisible(toggle = true) {
      this.selectedIds = toggle && this.selectedIds.length === this.items.length ? [] : this.items.map(m => m.id);
      this.cursorId = this.anchorId = this.selectedIds[0] || null;
    },
    selectedItems() { return this.items.filter(m => this.selection.has(m.id)); },
    async changeMediaKind(kind) {
      if (this.kindBusy || !this.selectedIds.length) return;
      const ids = [...this.selectedIds];
      const label = kind === "video" ? "成片" : "片段";
      this.kindBusy = true;
      try {
        const result = await this.api("/api/media/change-kind", { method:"POST", body:{ ids, kind } });
        await this.refreshLibraryPaths();
        const msg = "已改为" + label + " " + result.changed + " 条" +
          (result.skipped ? " · 同类跳过 " + result.skipped + " 条" : "") + " · 可在「" + label + "」查看";
        this.showToast(msg, "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.kindBusy = false; }
    },
    toggleMedia(m, e) {
      this.onCardClick(m, { ctrlKey:true, shiftKey:e.shiftKey });
    },
    onCardClick(m, e) {
      if (this.renamingId === m.id || e.detail > 1) return;
      const additive = e.metaKey || e.ctrlKey;
      const anchor = this.items.findIndex(x => x.id === this.anchorId);
      this.cursorId = m.id;
      if (e.shiftKey && anchor >= 0) {
        const index = this.items.findIndex(x => x.id === m.id);
        const range = this.items.slice(Math.min(index, anchor), Math.max(index, anchor) + 1).map(x => x.id);
        this.selectedIds = additive ? [...new Set([...this.selectedIds, ...range])] : range;
      } else {
        this.anchorId = m.id;
        this.selectedIds = additive || this.selectMode
          ? (this.selection.has(m.id) ? this.selectedIds.filter(id => id !== m.id) : [...this.selectedIds, m.id])
          : [m.id];
      }
      this.focusMedia(m.id);
    },
    async openLibMenu(type, e, m) {
      const target = e.currentTarget;
      if (this.libMenu === type && !m) { this.libMenu = ""; return; }
      if (m && !this.selection.has(m.id)) {
        this.anchorId = this.cursorId = m.id;
        this.selectedIds = [m.id];
      }
      const rect = target.getBoundingClientRect();
      const dockRect = type === "dock" ? (target.closest(".lib-selection-dock")?.getBoundingClientRect() || rect) : null;
      const mouse = e.type === "contextmenu" && (e.clientX || e.clientY);
      this.libMenu = type;
      this.libReturnFocus = target;
      await this.$nextTick();
      const box = this.$refs.libPopup;
      if (!box) return;
      const x = type === "dock"
        ? dockRect.right - box.offsetWidth
        : (mouse ? e.clientX : rect.right - box.offsetWidth);
      const y = type === "dock"
        ? dockRect.top - box.offsetHeight - 10
        : (mouse ? e.clientY : rect.bottom + 6);
      box.style.left = Math.max(8, Math.min(x, innerWidth - box.offsetWidth - 10)) + "px";
      box.style.top = Math.max(8, Math.min(y, innerHeight - box.offsetHeight - 10)) + "px";
      box.querySelector("button:enabled")?.focus({ preventScroll:true });
    },
    libMenuKey(e) {
      if (e.key === "Escape" || e.key === "Tab") {
        if (e.key === "Escape") e.preventDefault();
        e.stopPropagation();
        this.libMenu = "";
        this.libReturnFocus?.focus({ preventScroll:true });
        return;
      }
      if (["ArrowUp","ArrowDown"].includes(e.key)) {
        e.preventDefault();
        const options = [...this.$refs.libPopup.querySelectorAll("button:enabled")];
        options[(options.indexOf(e.target) + (e.key === "ArrowUp" ? -1 : 1) + options.length) % options.length]?.focus();
      }
    },
    onLibFooterClick(e) {
      if (this.libMenu && !e.target.closest("[data-lib-menu-trigger]")) {
        this.libMenu = "";
      }
    },
    getActiveDock() {
      return this.nav === "task" ? this.$refs.resultSelectionDock : this.$refs.libSelectionDock;
    },
    isDockReducedMotion() {
      return this.reduceMotion
        || document.documentElement.getAttribute("data-motion") === "reduce"
        || (typeof window !== "undefined" && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    },
    applyDockMagnify(pos, active) {
      const dock = this.getActiveDock();
      if (!dock) return;
      if (!active || !dock.contains(active) || this.libMenu || this.dialogDepth) { this.resetDockMagnify(); return; }
      const reduce = this.isDockReducedMotion();
      // 每帧先量完固定点击区，再一起更新图标，避免读写交替触发布局。
      const region = (dock.closest(".task-side-panel, .lib-sheet") || dock).getBoundingClientRect();
      const blip = active.querySelector(".lib-dock-blip");
      const half = (blip ? blip.offsetWidth : 0) / 2 + 8;
      const tools = Array.from(dock.querySelectorAll(".lib-dock-tool"), btn => {
        const { left, width } = btn.getBoundingClientRect();
        return { btn, width, cx: left + width / 2 };
      });
      for (const { btn, width, cx } of tools) {
        const t = reduce || !width ? 0 : Math.exp(-1.45 * ((cx - pos) / width) ** 2);
        btn.style.setProperty("--zoom", String(1 + 0.40 * t));
        btn.style.setProperty("--up", (-15 * t) + "px");
        btn.classList.toggle("is-active", btn === active);
        if (btn === active) {
          const shift = Math.max(region.left + half - cx, Math.min(0, region.right - half - cx));
          btn.style.setProperty("--shift", shift + "px");
        } else btn.style.removeProperty("--shift");
      }
    },
    resetDockMagnify() {
      if (this._dockRaf) {
        cancelAnimationFrame(this._dockRaf);
        this._dockRaf = 0;
      }
      this._dockPending = null;
      for (const dock of [this.$refs.libSelectionDock, this.$refs.resultSelectionDock]) {
        if (!dock) continue;
        for (const btn of dock.querySelectorAll(".lib-dock-tool")) {
          btn.style.removeProperty("--zoom");
          btn.style.removeProperty("--up");
          btn.style.removeProperty("--shift");
          btn.classList.remove("is-active");
        }
      }
    },
    onDockPointerDown() {
      this._dockPointerDown = true;
    },
    onDockPointerUp() {
      this._dockPointerDown = false;
    },
    onDockPointerLeave() {
      this._dockPointerDown = false;
      this.resetDockMagnify();
    },
    onDockPointerMove(e) {
      if (e.pointerType === "touch") return;
      if (this.libMenu || this.dialogDepth) { this.resetDockMagnify(); return; }
      const tool = e.target.closest(".lib-dock-tool");
      this._dockPending = { x: e.clientX, tool };
      if (this._dockRaf) return;
      this._dockRaf = requestAnimationFrame(() => {
        this._dockRaf = 0;
        const p = this._dockPending;
        this._dockPending = null;
        if (!p) return;
        this.applyDockMagnify(p.x, p.tool);
      });
    },
    onDockFocusIn(e) {
      if (this._dockPointerDown) return;
      if (this.libMenu || this.dialogDepth) return;
      const tool = e.target.closest(".lib-dock-tool");
      if (!tool) return;
      const rect = tool.getBoundingClientRect();
      this.applyDockMagnify(rect.x + rect.width / 2, tool);
    },
    onDockFocusOut(e) {
      if (e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) return;
      this.resetDockMagnify();
    },
    onDockKeydown(e) {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
      if (!keys.includes(e.key)) return;
      const dock = this.getActiveDock();
      if (!dock) return;
      const tools = [...dock.querySelectorAll(".lib-dock-tool:not(:disabled)")];
      const idx = tools.indexOf(e.target.closest(".lib-dock-tool"));
      if (idx < 0 || !tools.length) return;
      e.preventDefault();
      e.stopPropagation();
      const next = e.key === "ArrowRight" ? (idx + 1) % tools.length
        : e.key === "ArrowLeft" ? (idx - 1 + tools.length) % tools.length
        : e.key === "Home" ? 0 : tools.length - 1;
      this._dockPointerDown = false;
      tools[next].focus({ preventScroll:true });
    },
    runDockAction(action) {
      this._dockPointerDown = false;
      this.libMenu = "";
      this.resetDockMagnify();
      if (action === "review") this.reviewSelection();
      else if (action === "tag") this.openBatchTag();
      else if (action === "folder") this.openBatchMove();
      else if (action === "frame") this.batchAddToSlot();
      else if (action === "star") this.batchPatch(() => ({ rating: 5 }), "已将 {n} 项设为五星");
      else if (action === "rename") this.openBatchRename();
    },
    openDockMore(e) {
      this._dockPointerDown = false;
      this.resetDockMagnify();
      this.openLibMenu("dock", e);
    },
    libraryKey(e, editable) {
      if (this.trimDlg.open || this.libMenu || this.moreOpen || this.settingsOpen || this.rowMenu.open || editable) return false;
      const cmd = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      if (!this.dialogDepth && cmd && key === ",") { this.openSettings(); return true; }
      if (!this.dialogDepth && cmd && key === "s" && (e.shiftKey || (e.metaKey && e.ctrlKey))) {
        this.toggleSide(); return true;
      }
      if (this.nav !== "lib" || this.destination || this.batchTagOpen) return false;
      if (this.detail) {
        if (this.dialogDepth !== 1 || cmd || e.altKey) return false;
        if (key === " " && !e.target.closest("video, button, a")) { if (!e.repeat) this.closeDetail(); return true; }
        if (["arrowleft", "arrowright"].includes(key) && !e.target.closest("video")) {
          this.moveReview(key === "arrowleft" ? -1 : 1); return true;
        }
        return false;
      }
      if (this.dialogDepth) return false;
      if (cmd && key === "i") { if (!this.importBusy) this.pickImport(); return true; }
      if (cmd && key === "a") { this.selectAllVisible(false); return true; }
      if (cmd || e.altKey || !this.items.length) return false;
      const card = e.target.closest(".media-collection .card");
      if (e.target.closest("button, a, [role=button]") !== card) return false;
      const id = card ? Number(card.dataset.id) : this.cursorId;
      const idx = this.items.findIndex(m => m.id === id);
      if (key === " " && idx >= 0) {
        if (!e.repeat) this.openDetail(this.items[idx]);
        return true;
      }
      if (key === "enter" || key === "f2") {
        if (idx < 0) return false;
        const m = this.items[idx];
        if (key === "f2" || this.isMac) this.startRename(m);
        else this.openDetail(m);
        return true;
      }
      if (key.startsWith("arrow")) {
        const columns = this.libView === "list" ? 1 : getComputedStyle(this.$refs.mediaGrid).gridTemplateColumns.split(" ").length;
        const step = { arrowleft:-1, arrowright:1, arrowup:-columns, arrowdown:columns }[key];
        if (!step) return false;
        const m = this.items[Math.max(0, Math.min(this.items.length - 1, idx < 0 ? 0 : idx + step))];
        if (e.shiftKey) this.onCardClick(m, e);
        else {
          this.cursorId = this.anchorId = m.id;
          if (!this.selectMode) this.selectedIds = [m.id];
          this.focusMedia(m.id);
        }
        return true;
      }
      return false;
    },
    reviewCard(m, e) {
      if (!e.ctrlKey && !e.metaKey && !e.shiftKey && !this.renamingId) this.openDetail(m);
    },
    reviewSelection() {
      const id = this.selection.has(this.cursorId) ? this.cursorId : this.selectedIds[0];
      this.openDetail(this.items.find(m => m.id === id) || this.items[0]);
    },
    openDetail(m) {
      if (!m || this.loading || this.trimDlg.open || this.detail?.id === m.id) return;
      this.stopPoll();
      this.libMenu = "";
      this.cursorId = m.id;
      if (!this.selectMode && this.selectedIds.length <= 1) {
        this.selectedIds = [m.id];
        this.anchorId = m.id;
      }
      // 列表与详情均来自 MEDIA_FIELDS；不再以延迟请求覆盖刚刚切换或编辑的条目。
      this.detail = m;
      this.detailRename = this.reviewFailed = false;
      this.$nextTick(() => {
        this.$refs.film?.querySelector('[aria-current="true"]')?.scrollIntoView({ block:"nearest", inline:"center" });
      });
      if (m.split_status === "processing") this.startPoll(m.id);
      if (this.detailIndex >= this.items.length - 4 && !this.noMore) this.loadMore();
    },
    async moveReview(step) {
      const current = this.detail;
      const index = this.detailIndex + step;
      if (index >= this.items.length && !this.noMore) await this.loadMedia(true);
      if (this.detail === current) this.openDetail(this.items[index]);
    },
    closeDetail() {
      if (this.trimDlg.open) return;
      if (!this.detail) return;
      this.stopPoll();
      const id = this.detail.id;
      this.detail = null;
      if (this.refreshOnClose) {
        this.refreshOnClose = false;
        this.loadMedia();
      } else this.$nextTick(() => this.focusMedia(id));
    },
    async updateReviewed(m, patch) {
      try {
        const updated = await this.patchMedia(m.id, patch);
        // 同时改名、评分或移动时，只写回本次编辑的字段。
        for (const field of Object.keys(patch)) m[field] = updated[field];
        if (this.q || this.tag != null || this.folder != null || this.unfiled ||
            ("name" in patch && this.libSort === "name")) this.loadMedia();
        if (patch.tags) this.loadTags();
        if ("folder_id" in patch) { this.loadFolders(); this.loadStats(); }
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
    openBatchMove() {
      this.destination = { type:"folder", ids:[...this.selectedIds], folder:null, busy:false };
    },
    async batchAddToSlot(media) {
      const ids = Array.isArray(media) ? [...new Set(media.map(m => m.id))] : media ? [media.id] : [...this.selectedIds];
      if (!ids.length) return;
      this.destination = { type:"slot", ids, frames:[], slots:[], busy:false, loading:true };
      const dest = this.destination;
      try {
        const frames = await this.api("/api/frameworks");
        if (this.destination !== dest) return;
        this.destination.frames = frames;
        await this.chooseFrame(frames[0]?.id);
      } catch (e) { if (this.destination !== dest) return; this.destination = null; this.showToast(this.errText(e), "err"); }
    },
    async chooseFrame(id) {
      const dest = this.destination;
      dest.loading = true;
      dest.frame = id;
      dest.slots = []; dest.slot = null; dest.check = null; dest.error = "";
      try {
        const slots = id ? (await this.api("/api/frameworks/" + id)).slots : [];
        if (dest.frame !== id) return;
        dest.slots = slots;
        dest.slot = slots[0]?.id;
        if (dest.slot) await this.checkDestination();
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { if (dest.frame === id) dest.loading = false; }
    },
    async checkDestination() {
      const dest = this.destination, sid = dest.slot;
      dest.check = null; dest.error = "";
      dest.token = newSelectionSeed();
      try {
        const d = await this.api("/api/slots/" + sid + "/candidates",
          {method:"POST",body:{media_ids:dest.ids,preview:true}});
        if (dest.slot === sid) dest.check = d;
      } catch (e) { if (dest.slot === sid) dest.error = this.errText(e); }
    },
    async submitDestination(repeat = false) {
      const dest = this.destination;
      if (!dest || dest.busy) return;
      dest.busy = true;
      try {
        if (dest.type === "folder") {
          await Promise.all(dest.ids.map(id => this.patchMedia(id, { folder_id:dest.folder })));
          this.loadMedia(); this.loadFolders(); this.loadStats();
          this.showToast("已移动 " + dest.ids.length + " 项", "ok");
        } else {
          if (!dest.check || (!dest.check.added && repeat !== true)) return;
          const result = await this.api("/api/slots/" + dest.slot + "/candidates", {
            method:"POST", body:{media_ids:dest.ids, repeat_ids:repeat === true ? dest.ids : [], request_id:dest.token},
          });
          this.showToast("已加入 " + result.added + " 条候选到未分配" + this.additionSummary(result), "ok");
          if (this.fwCurrentId === dest.frame) await this.fwRefreshDetail();
        }
        this.destination = null;
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { dest.busy = false; }
    },
  },
};
