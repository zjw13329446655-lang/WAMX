/* 网格、列表和审片共用同一批素材和选择。只持久化显示偏好。 */
const libraryWorkspace = {
  data() {
    let prefs = {};
    try { prefs = JSON.parse(localStorage.getItem("wamx-library-view")) || {}; } catch {}
    return {
      isMac: /Mac/i.test(navigator.platform || ""),
      libView: prefs.view === "list" ? "list" : "grid",
      gridRatio: ["9/16", "16/9", "1/1"].includes(prefs.ratio) ? prefs.ratio : "9/16",
      gridSize: Math.min(244, Math.max(108, Number(prefs.size) || 156)),
      libSort: "recent", favorites: false, cursorId: null, anchorId: null,
      libMenu: "", libRequest: 0, searchTimer: null,
      inspector: true, reviewFailed: false, refreshOnClose: false,
      destination: null,
    };
  },
  computed: {
    modKey() { return this.isMac ? "⌘" : "Ctrl+"; },
    gridStyle() {
      if (this.gridSize === 156 && this.gridRatio === "9/16") {
        return { "--tile-min":"clamp(108px,calc((50cqh - 52px) * .535),180px)", "--tile-ratio":"9/16" };
      }
      const wide = this.gridRatio === "16/9";
      return { "--tile-min": (wide ? this.gridSize * 1.4 : this.gridSize) + "px", "--tile-ratio": this.gridRatio };
    },
    selection() { return new Set(this.selectedIds); },
    selectedBytes() { return this.selectedItems().reduce((sum, m) => sum + (m.size_bytes || 0), 0); },
    libLabel() {
      return [this.unfiled ? "未分组" : this.folders.find(f => f.id === this.folder)?.name,
        this.tags.find(t => t.id === this.tag)?.name, this.favorites && "五星收藏",
        this.kind && (this.kind === "clip" ? "片段" : "成片"), this.status && "已失效", this.q && "搜索结果",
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
    q() {
      clearTimeout(this.searchTimer);
      this.searchTimer = setTimeout(() => this.search(), 230);
    },
    nav(p) { if (p !== "lib") { this.libMenu = ""; this.exitSelectMode(); } },
    dialogDepth(n) { if (n) this.libMenu = ""; },
  },
  methods: {
    saveLibraryView() {
      try {
        localStorage.setItem("wamx-library-view", JSON.stringify({ view:this.libView, size:this.gridSize, ratio:this.gridRatio }));
      } catch {}
    },
    mediaCategory(m) { return m.tags?.[0]?.name || (m.kind === "clip" ? "片段" : "成片"); },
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
      const mouse = e.type === "contextmenu" && (e.clientX || e.clientY);
      this.libMenu = type;
      this.libReturnFocus = target;
      await this.$nextTick();
      const box = this.$refs.libPopup;
      if (!box) return;
      const x = mouse ? e.clientX : rect.right - box.offsetWidth;
      const y = mouse ? e.clientY : rect.bottom + 6;
      box.style.left = Math.max(8, Math.min(x, innerWidth - box.offsetWidth - 10)) + "px";
      box.style.top = Math.max(8, Math.min(y, innerHeight - box.offsetHeight - 10)) + "px";
      box.querySelector("button:enabled")?.focus({ preventScroll:true });
    },
    libMenuKey(e) {
      if (e.key === "Escape" || e.key === "Tab") {
        e.stopPropagation();
        this.libMenu = "";
        this.libReturnFocus?.focus();
        return;
      }
      if (["ArrowUp","ArrowDown"].includes(e.key)) {
        e.preventDefault();
        const options = [...this.$refs.libPopup.querySelectorAll("button:enabled")];
        options[(options.indexOf(e.target) + (e.key === "ArrowUp" ? -1 : 1) + options.length) % options.length]?.focus();
      }
    },
    libraryKey(e, editable) {
      if (this.libMenu || this.moreOpen || this.settingsOpen || this.rowMenu.open || editable) return false;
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
      if (!m || this.loading || this.detail?.id === m.id) return;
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
        this.playDetailVideo();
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
      const ids = media ? [media.id] : [...this.selectedIds];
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
      dest.slots = []; dest.slot = null;
      try {
        const slots = id ? (await this.api("/api/frameworks/" + id)).slots : [];
        if (dest.frame !== id) return;
        dest.slots = slots;
        dest.slot = slots[0]?.id;
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { if (dest.frame === id) dest.loading = false; }
    },
    async submitDestination() {
      const dest = this.destination;
      if (!dest || dest.busy) return;
      dest.busy = true;
      try {
        if (dest.type === "folder") {
          await Promise.all(dest.ids.map(id => this.patchMedia(id, { folder_id:dest.folder })));
          this.loadMedia(); this.loadFolders(); this.loadStats();
          this.showToast("已移动 " + dest.ids.length + " 项", "ok");
        } else {
          const result = await this.api("/api/slots/" + dest.slot + "/candidates", { method:"POST", body:{media_ids:dest.ids} });
          this.showToast("已加入 " + result.added + " 条候选，请在框架库中分组", "ok");
        }
        this.destination = null;
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { dest.busy = false; }
    },
  },
};
