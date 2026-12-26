/* ============================================================
   WAMX 0.9.13 · 全局交互组件升级逻辑 (ui-interactions.js)
   Vue 3 Options API Mixin —— 独立于 app.js 业务层，零外链、离线运行
   本文件按批次持续扩展：G1 → G6
   ============================================================ */

const uiInteractions = {
  data() {
    return {
      /* G1 · 02·07 倾斜滑块状态（仅用于两处：fadeIn / fadeOut） */
      uiTilt: {
        fadeIn:   { drag: false, tilt: 0, pct: 0, left: "50%", prev: null },
        fadeOut:  { drag: false, tilt: 0, pct: 0, left: "50%", prev: null },
      },
      /* 素材库缩略图大小 07·35 计数器编辑与横拖预览态 */
      uiGridSizeEdit: null,
      uiGridSizeDrag: null,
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
        batchId: "", refreshError: false,
        items: [],        /* [{ id, name, file, status: 'pending'|'uploading'|'ok'|'err', reason }] */
        hasDirWarning: false,
      },
      /* G3 · 08·06 磁吸排序共享拖拽态（素材文件夹 / 素材标签 / 音乐标签 / 框架槽位） */
      uiSortDrag: null,   /* { listKey, id, fromIdx } */
      uiSortOver: null,   /* { listKey, id, overIdx, after } */
      uiSortBusy: false,
      /* G3 · 02·13 框架候选分组活动下划线几何 */
      uiFwTabBar: { x: 0, w: 0, ready: false },
      /* G4 · 14/15/16 共用精裁双手柄、游标下拉精调与悬停预览 */
      uiTrimDrag: null,       /* { which, pid, vCs, oldValue, oldToEnd, startX, startY, lastX, dy, scale } */
      uiTrimPeek: { show: false, left: 0, sec: 0, rate: "", img: "", hoverLinePct: 0, dragging: false },
      uiTrimStatus: "",
      uiVpPeek: { show: false, left: 0, sec: 0, img: "" },
      /* G5 · 18 (01·23) 音乐底部波形悬停与拖拽态 */
      uiWaveHover: { show: false, pct: 0, sec: 0 },
      uiWaveDrag: false,
      /* G5 · 19 (07·35) 任务框架计数器横拉加速暂存态（拖动时不触发预检风暴） */
      uiStepEdit: null,
      uiStepDrag: null,  /* { fwId, pid, startX, startCount, startChecked, dx, dragging, previewCount, capHit, scaleX, lastTick } */
      /* G6 · 20 实时任务防连点取消锁 */
      uiTaskCancelLock: {},
      /* G6 · 23 成片章节进度悬停提示 */
      uiChapterHover: null, /* { idx, left, title, source, durText, isTail, estimated } */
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
      if (!this.uiLibNoOtherFilters || this.loading || this.loadError || this.total || this.items.length) return false;
      if (this.folder !== null && this.tag !== null) return false;
      return true;
    },

    canReceiveFiles() {
      return this.nav === "lib" && !this.dialogDepth && !this.settingsOpen && !this.onboard.open &&
        !this.license.gate && !this.license.overlay && !this.upd.open && !this.loading && !this.loadError &&
        !this.importBusy && !this.uiIngest.busy && this.uiIngest.status !== "ambiguous" &&
        this.uiIngest.status !== "unknown";
    },
    uiIngestFailedCount() {
      return (this.uiIngest.items || []).filter(x => x.status === "err" && x.file).length;
    },

    /* G3 · 02·13 下划线标签样式 */
    uiFwTabBarStyle() {
      const b = this.uiFwTabBar;
      return {
        transform: "translateX(" + (b.x || 0) + "px)",
        width: (b.w || 0) + "px",
        opacity: b.ready && b.w > 0 ? 1 : 0,
      };
    },

    /* G4 · 14 (07·29) 共用精裁双手柄百分比与刻度 */
    uiTrimMaxCs() {
      return Math.max(50, this.videoCs(this.trimDur || 0));
    },

    uiTrimInCs() {
      const v = Number(this.trimDlg && this.trimDlg.inVal);
      if (!Number.isFinite(v)) return 0;
      return Math.max(0, Math.min(this.uiTrimMaxCs, this.videoCs(v)));
    },

    uiTrimOutCs() {
      if (this.trimDlg && this.trimDlg.toEnd) return this.uiTrimMaxCs;
      const v = Number(this.trimDlg && this.trimDlg.outVal);
      if (!Number.isFinite(v)) return this.uiTrimMaxCs;
      return Math.max(0, Math.min(this.uiTrimMaxCs, this.videoCs(v)));
    },

    uiTrimLatestInCs() {
      const end = this.trimDlg.toEnd ? Math.floor(this.trimDur * 100 + 1e-8) : this.uiTrimOutCs;
      return Math.max(0, end - 50);
    },
    uiTrimInPct() {
      return (this.uiTrimInCs / this.uiTrimMaxCs) * 100;
    },

    uiTrimOutPct() {
      return (this.uiTrimOutCs / this.uiTrimMaxCs) * 100;
    },

    uiTrimTicks() {
      const dur = Number(this.trimDur || 0);
      if (!(dur > 0)) return ["00:00.00", "00:00.00"];
      const count = 6;
      const out = [];
      for (let i = 0; i <= count; i++) {
        out.push(this.videoClock((dur * i) / count));
      }
      return out;
    },

    uiVernierRateLabel() {
      if (!this.uiTrimDrag) return "";
      const s = this.uiTrimDrag.scale;
      if (s <= 0.11) return "1/10× 精调";
      if (s <= 0.26) return "1/4× 精调";
      if (s <= 0.51) return "1/2× 精调";
      return "1× 原速";
    },

    /* G5 · 17 音乐导入队列状态统计 */
    uiMusicUploadStats() {
      const files = (this.musicUpload && this.musicUpload.files) || [];
      let ready = 0, ok = 0, err = 0;
      for (const f of files) {
        if (f.state === "ok") ok++;
        else if (f.state === "err") err++;
        else ready++;
      }
      return { total: files.length, ready, ok, err };
    },

    /* G5 · 18 音乐底部试听条波形路径（优先消费 musicPreviews.path，次之兼容数组型 waveform，缺失返回空串自然回退滑杆） */
    uiMusicWavePath() {
      const cur = this.musicCurrent;
      if (!cur) return "";
      const pv = this.musicPreviews && this.musicPreviews[cur.id];
      if (pv && typeof pv.path === "string" && pv.path.trim()) return pv.path;
      const arr = Array.isArray(cur.waveform) && cur.waveform.length ? cur.waveform : null;
      if (!arr) return "";
      const n = Math.min(48, arr.length);
      const step = 192 / Math.max(1, n);
      const parts = [];
      for (let i = 0; i < n; i++) {
        const idx = Math.floor((i * arr.length) / n);
        const val = Math.max(4, Math.min(100, Number(arr[idx]) || 0));
        const h = Math.max(3, (val / 100) * 26);
        const x = (i * step + step * 0.5).toFixed(1);
        const y1 = (16 - h / 2).toFixed(1);
        const y2 = (16 + h / 2).toFixed(1);
        parts.push("M" + x + " " + y1 + "V" + y2);
      }
      return parts.join(" ");
    },

    uiHasMusicWave() {
      return !!this.uiMusicWavePath;
    },

    /* G5 · 19 任务计数器拖动中的预计整单条数（不修改真实 f.count，避免预检风暴） */
    uiStepPreviewTotal() {
      const d = this.uiStepDrag;
      if (!d || !d.dragging) return null;
      const sizes = (this.taskRatios || []).length;
      let base = 0;
      for (const fw of (this.taskFws || [])) {
        if (fw.id === d.fwId) {
          if (d.previewCount > 0) base += d.previewCount;
        } else if (fw.checked) {
          base += Math.max(0, Math.floor(Number(fw.count) || 0));
        }
      }
      return { base, sizes, total: base * sizes };
    },

    /* 素材库缩略图大小 07·35 计数器显示与横拖反馈 */
    uiGridSizePulling() {
      return !!(this.uiGridSizeDrag && this.uiGridSizeDrag.dragging);
    },

    uiGridSizeDisplay() {
      if (this.uiGridSizeDrag && this.uiGridSizeDrag.dragging) return String(this.uiGridSizeDrag.previewSize);
      if (this.uiGridSizeEdit) return this.uiGridSizeEdit.value;
      return String(this.gridSize || 156);
    },

    uiGridSizeWrapStyle() {
      const d = this.uiGridSizeDrag;
      if (!d || !d.dragging || this.uiReducedMotion()) return null;
      return { transform: "scaleX(" + d.scaleX.toFixed(3) + ")" };
    },

    /* G6 · 22 (09·23) 片段独立导出失败环节与恢复态 */
    uiClipExportRecovery() {
      const d = this.clipExport;
      if (!d || d.job?.state === "done" || this.clipExportBusy) return null;
      if (d.lost) {
        return {
          stage: "状态同步中断",
          msg: d.error || "暂时无法确认导出状态，请先核对目标目录。",
          canRetryDirect: false,
        };
      }
      if (d.job && (d.job.state === "failed" || d.job.error)) {
        return {
          stage: ({
            source: "来源检查失败", destination: "目标目录检查失败",
            write: "写入失败", encode: "编码导出失败",
            verify: "成片校验失败", publish: "保存文件失败",
          })[d.job.failure_stage] || "导出失败",
          msg: d.job.error || "导出中断，请检查磁盘空间或更换保存目录。",
          canRetryDirect: false,
        };
      }
      if (d.preview && d.preview.enough === false) {
        const res = d.preview.reserve ? ("请另留 " + this.fmtSize(d.preview.reserve) + " 余量或更换目录。") : "建议更换目录后重新检查。";
        return {
          stage: "目标磁盘空间不足",
          msg: "空间不足。" + res,
          canRetryDirect: false,
        };
      }
      if (d.error) {
        return {
          stage: d.preview ? "提交导出失败" : "目录预检失败",
          msg: d.error,
          canRetryDirect: !!(d.preview && d.preview.enough),
        };
      }
      return null;
    },

    // 以成片坐标放置章节。片头、段间空白和片尾都不属于相邻素材。
    uiChapterItems() {
      const segs = this.taskPreviewSegs || [];
      if (!segs.length) return [];
      const duration = Number(this.taskPreviewItem?.duration) ||
        segs.reduce((max, s) => Math.max(max, Number(s.cumEnd) || 0), 0);
      if (!(duration > 0)) return [];
      const out = [];
      let cursor = 0;
      const add = (start, end, fields) => {
        if (end <= start) return;
        out.push({ ...fields, start, end, dur: end - start,
          leftPct: start / duration * 100, widthPct: (end - start) / duration * 100 });
        cursor = end;
      };
      const gap = end => add(cursor, end, {
        key: "gap_" + out.length, index: -1, isTail: true,
        slot: end === duration ? "片尾 / 空白" : "空白",
        name: "无对应槽位来源", sourceRangeTxt: "无对应槽位来源",
      });
      segs.forEach((s, index) => {
        const start = Math.min(duration, Math.max(cursor, Number(s.cumStart) || 0));
        const end = Math.min(duration, Number(s.cumEnd) || 0);
        if (end <= start) return;
        gap(start);
        const source = s.source_id ?? s.media_id;
        const from = s.start ?? s.trim_in, to = s.end ?? s.trim_out;
        const range = from != null && to != null ? this.videoClock(from) + "–" + this.videoClock(to) : "";
        add(start, end, {
          key: "ch_" + index, index, slot: s.slot || "片段 " + (index + 1),
          name: s.name || "片段", letter: s.letter || "", estimated: !!s.estimated,
          sourceRangeTxt: [source != null ? "来源 #" + source : "", range].filter(Boolean).join(" · "),
        });
      });
      gap(duration);
      return out;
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
    canReceiveFiles(v) { if (!v) this.uiClearIngestHover(); },
    nav(v) {
      this.uiSortDragEnd();
      if (v !== "lib") this.uiGridSizeCancelAll();
      if (v === "fw") this.uiScheduleFwTabBar();
    },
    libView(v) {
      if (v !== "grid") this.uiGridSizeCancelAll();
    },
    selectedIds(list) {
      if (list && list.length) this.uiGridSizeCancelAll();
    },
    fwTab() { this.uiScheduleFwTabBar(); },
    fwSlotId() { this.uiScheduleFwTabBar(); },
    fwMatrixOpen() { this.uiScheduleFwTabBar(); },
    fwDetail() { this.uiScheduleFwTabBar(); },
    "trimDlg.open"(open) {
      this.uiTrimStatus = "";
      if (open) this.$nextTick(() => this.uiTrimPlayhead(this.$refs.detailVideo?.position()));
      this.uiHideVpPeek();
      if (!open) {
        this.uiCancelTrimDrag(false);
        this.uiHideTrimPeek();
      }
    },
    reviewMedia(m, old) {
      if ((m && m.id) !== (old && old.id)) {
        this.uiCancelTrimDrag(false);
        this.uiHideTrimPeek();
        this.uiHideVpPeek();
      }
    },
    libTrackId() {
      this.uiWaveHover.show = false;
      this.uiWaveDrag = false;
    },
    taskTab(v) {
      if (v !== "create") { this.uiStepFinish(true); this.uiStepEdit = null; }
    },
    taskPreviewItem() {
      this.uiChapterHover = null;
    },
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

    /* 区分指针与键盘输入模式：点击后不残留粗焦点圈，键盘导航立即恢复柔和焦点提示 */
    const setInputMode = (mode) => {
      if (document.documentElement.getAttribute("data-input-mode") !== mode) {
        document.documentElement.setAttribute("data-input-mode", mode);
      }
    };
    const onPointerInput = () => setInputMode("pointer");
    const onKeyInput = (ev) => {
      const shortcut = (ev.metaKey || ev.ctrlKey) && ["f", "k", ","].includes(ev.key.toLowerCase());
      if (shortcut || ["Tab", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown", "F2", "Enter", " ", "Escape", "/"].includes(ev.key)) {
        setInputMode("kbd");
      }
    };
    window.addEventListener("pointerdown", onPointerInput, true);
    window.addEventListener("mousedown", onPointerInput, true);
    window.addEventListener("keydown", onKeyInput, true);
    this._uiCleanupFns.push(() => {
      window.removeEventListener("pointerdown", onPointerInput, true);
      window.removeEventListener("mousedown", onPointerInput, true);
      window.removeEventListener("keydown", onKeyInput, true);
    });

    const onWindowBlur = () => {
      this.uiSortDragEnd();
      for (const k of Object.keys(this.uiTilt)) {
        this.uiTilt[k].drag = false;
        this.uiTilt[k].tilt = 0;
      }
      this.uiClearIngestHover();
      this.uiCancelTrimDrag(true);
      this.uiHideTrimPeek();
      this.uiHideVpPeek();
      this.uiStepFinish(true);
      this.uiGridSizeFinish(true);
      this.uiWaveDrag = false;
      this.uiWaveHover.show = false;
    };
    const preventNavigation = ev => {
      if (Array.from(ev.dataTransfer?.types || []).includes("Files")) ev.preventDefault();
    };
    window.addEventListener("drop", preventNavigation, true);
    window.addEventListener("dragover", preventNavigation, true);
    this._uiCleanupFns.push(() => {
      window.removeEventListener("drop", preventNavigation, true);
      window.removeEventListener("dragover", preventNavigation, true);
    });
    const onGlobalDragReset = () => this.uiClearIngestHover();
    /* 捕获阶段拦截 Esc：精裁手柄拖动中或计数器横拉中只撤回本次拖动，绝不关闭弹窗 */
    const onCaptureEsc = (ev) => {
      if (ev.key === "Escape" && this.uiTrimDrag) {
        ev.preventDefault();
        ev.stopPropagation();
        ev.stopImmediatePropagation();
        this.uiCancelTrimDrag(true);
        return;
      }
      if (ev.key === "Escape" && this.uiStepDrag) {
        ev.preventDefault();
        ev.stopPropagation();
        ev.stopImmediatePropagation();
        this.uiStepFinish(true);
        return;
      }
      if (ev.key === "Escape" && this.uiGridSizeDrag) {
        ev.preventDefault();
        ev.stopPropagation();
        ev.stopImmediatePropagation();
        this.uiGridSizeFinish(true);
      }
    };
    const onGlobalKeyEsc = (ev) => {
      if (ev.key === "Escape" && this.uiIngest.over) this.uiClearIngestHover();
      if (ev.key === "Escape" && this.uiSortDrag) this.uiSortDragEnd();
    };
    let _lastWinW = window.innerWidth, _lastWinH = window.innerHeight;
    const onWinResize = () => {
      if (this.nav === "fw") this.uiScheduleFwTabBar();
      if (window.innerWidth !== _lastWinW || window.innerHeight !== _lastWinH) {
        _lastWinW = window.innerWidth;
        _lastWinH = window.innerHeight;
        if (!this.uiTrimDrag) this.uiHideTrimPeek();
        this.uiHideVpPeek();
      }
    };
    window.addEventListener("blur", onWindowBlur);
    window.addEventListener("dragend", onGlobalDragReset);
    window.addEventListener("drop", onGlobalDragReset);
    window.addEventListener("keydown", onCaptureEsc, true);
    window.addEventListener("keydown", onGlobalKeyEsc);
    window.addEventListener("resize", onWinResize, { passive: true });
    this._uiCleanupFns.push(() => {
      window.removeEventListener("blur", onWindowBlur);
      window.removeEventListener("dragend", onGlobalDragReset);
      window.removeEventListener("drop", onGlobalDragReset);
      window.removeEventListener("keydown", onCaptureEsc, true);
      window.removeEventListener("keydown", onGlobalKeyEsc);
      window.removeEventListener("resize", onWinResize);
      clearTimeout(this._uiFormTimer);
      clearInterval(this._uiStepTimer);
      cancelAnimationFrame(this._uiFwTabRaf);
    });
    this._uiIngestDepth = 0;
    this._uiFwTabRaf = 0;
    this.$nextTick(() => {
      this.uiCheckCachedThumbs();
      this.uiScheduleFwTabBar();
    });
  },

  updated() {
    this.uiSyncSwitches(false);
  },

  beforeUnmount() {
    this.uiSortDragEnd();
    this.uiGridSizeFinish(true);
    this.uiHideTrimPeek();
    this.uiHideVpPeek();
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
       仅用于 BGM 淡入、BGM 淡出；带边缘避让与松手回正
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
      if (!m || m.id == null || !ev.target.isConnected) return;
      // 占位图的 load 不能冒认成功。同一 ID 在重查或重新关联后仍可恢复。
      if (ev.target.src === PLACEHOLDER) {
        this.uiThumbState[m.id] = "err";
        return;
      }
      this.uiThumbState[m.id] = "ok";
    },

    uiOnThumbError(m, ev) {
      if (!ev.target.isConnected || ev.target.src === PLACEHOLDER) return;
      if (m && m.id != null) this.uiThumbState[m.id] = "err";
      if (typeof this.onImgError === "function") this.onImgError(ev);
    },

    uiCheckCachedThumbs() {
      const grid = this.$refs && this.$refs.mediaGrid;
      if (!grid) return;
      grid.querySelectorAll(".card[data-id] .thumb img").forEach(img => {
        const card = img.closest(".card[data-id]");
        const id = card && Number(card.getAttribute("data-id"));
        if (!id || img.src === PLACEHOLDER) return;
        if (img.complete && img.naturalWidth > 0) this.uiThumbState[id] = "ok";
        else delete this.uiThumbState[id];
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
      return this.uiRenameComposing || this.uiComposing(ev);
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
      if (source === "enter") ev.preventDefault();
      if (this.renamingId !== m.id || this.uiRenameBusy) return;
      // 失焦后可以开始下一条编辑。旧请求只更新自身的媒体，不关掉新的编辑框。
      const current = () => this.renamingId === m.id && ev.target.isConnected;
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
        if (!current()) return;
        this.renamingId = null;
        this.renameValue = "";
        if (this.q || this.libSort === "name") await this.loadMedia(false, true);
        this.showToast("已重命名为「" + m.name + "」（仅软件内）", "ok");
        this.$nextTick(() => {
          if (source === "enter" && !this.renamingId && this.nav === "lib" && !this.dialogDepth) this.focusMedia(m.id);
        });
      } catch (e) {
        /* 失败保留原位可修正状态与用户输入，不丢稿 */
        if (!current()) return this.showToast(this.errText(e), "err");
        this.uiRenameErr = this.errText ? this.errText(e, "重命名失败，请重试") : "重命名失败，请重试";
        this.$nextTick(() => {
          const inp = document.querySelector('.card[data-id="' + m.id + '"] .rename-inline');
          if (inp && current()) inp.focus({ preventScroll: true });
        });
      } finally {
        if (current()) this.uiRenameBusy = false;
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
      if (source === "enter") ev.preventDefault();
      const m = this.detail;
      if (!m || !this.detailRename || this.uiDetailRenameBusy) return;
      const current = () => this.detail === m && this.detailRename && ev.target.isConnected;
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
        if (current()) this.detailRename = false;
        if (this.q || this.libSort === "name") {
          if (this.detail) this.refreshOnClose = true;
          else await this.loadMedia(false, true);
        }
        this.showToast("已重命名为「" + m.name + "」（仅软件内）", "ok");
      } catch (e) {
        if (!current()) return this.showToast(this.errText(e), "err");
        this.uiDetailRenameErr = this.errText ? this.errText(e, "重命名失败，请重试") : "重命名失败，请重试";
        this.$nextTick(() => {
          if (current()) this.$refs.reviewName?.focus({ preventScroll: true });
        });
      } finally {
        if (current()) this.uiDetailRenameBusy = false;
      }
    },

    /* ----------------------------------------------------------
       G2 · 11 (08·24) 素材投递 (ingest)
       外部文件精准识别 + 目标快照冻结 + 歧义目标确认 + 逐项进度与失败重试
       ---------------------------------------------------------- */
    uiIsExternalFileDrag(ev) {
      if (!this.canReceiveFiles || this.uiSortDrag || window.__WAMX_INTERNAL_DRAG) return false;
      const dt = ev.dataTransfer;
      if (!Array.from(dt?.types || []).includes("Files")) return false;
      // 类型不明时只能在落下后检查。悬停期间绝不访问内容或路径。
      const entries = Array.from(dt.items || []).filter(item => item.kind === "file");
      return ev.type === "drop" || !entries.length ||
        entries.some(item => !item.type || /^(video\/|application\/octet-stream)/i.test(item.type));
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
      if (ev.relatedTarget && body?.contains(ev.relatedTarget)) return;
      this.uiClearIngestHover();
    },

    uiOnLibDrop(ev) {
      const valid = this.uiIsExternalFileDrag(ev);
      this.uiClearIngestHover();
      if (!valid) return;
      ev.preventDefault();
      ev.stopPropagation();
      this._importBack = document.activeElement;
      const dt = ev.dataTransfer;
      const entries = Array.from(dt.items || []).filter(item => item.kind === "file");
      const files = entries.length ? entries.map((item, index) => {
        const entry = item.webkitGetAsEntry?.();
        if (entry?.isDirectory) return { directory: true, name: entry.name };
        return item.getAsFile?.() || dt.files[index];
      }).filter(Boolean) : Array.from(dt.files || []);
      if (files.length) this.uiStartIngest(files, this.uiIngestTarget);
    },

    uiResolveAmbiguousIngest(choice) {
      const state = this.uiIngest;
      if (state.status !== "ambiguous" || state.busy) return;
      if (!["folder", "tag"].includes(choice)) return this.uiCloseIngestPanel();
      const snap = state.snapshot;
      state.snapshot = Object.freeze({
        ...snap, mode: choice,
        folderId: choice === "folder" ? snap.folderId : null,
        tagId: choice === "tag" ? snap.tagId : null,
      });
      state.targetLabel = choice === "folder" ? "归入文件夹「" + snap.folderName + "」" : "添加标签「" + snap.tagName + "」";
      this.submitIngest(state.items.filter(item => item.status === "pending"));
    },

    uiIsVideoFile(file) {
      if (!file) return false;
      if (file.type && file.type.startsWith("video/")) return true;
      return /\.(mp4|mov|m4v|mkv|avi|flv|webm|ts)$/i.test(file.name || "");
    },

    uiStartIngest(files, target) {
      if (!this.canReceiveFiles || !files.length) return;
      const state = this.uiIngest;
      state.snapshot = Object.freeze({ ...target });
      state.targetLabel = target.shortLabel;
      state.refreshError = false;
      state.hasDirWarning = files.some(f => f.directory);
      state.items = files.map((file, i) => {
        const reason = file.directory ? "文件夹请使用原位扫描" :
          this.uiIsVideoFile(file) ? "" : "请选择视频文件，音乐请到音乐库导入";
        return { id: i, name: file.name, file: reason ? null : file, status: reason ? "err" : "pending", reason };
      });
      if (target.mode === "ambiguous") {
        state.status = "ambiguous";
        this.$nextTick(() => this.$refs.ingestPanel?.querySelector(".ui-ingest-choice button")?.focus());
        return;
      }
      return this.submitIngest(state.items.filter(item => item.status === "pending"));
    },

    uiRetryIngestFailed() {
      if (!this.canReceiveFiles || !this.uiIngest.snapshot) return;
      const failed = this.uiIngest.items.filter(it => it.status === "err" && it.file);
      if (failed.length) return this.submitIngest(failed);
    },

    uiCloseIngestPanel() {
      if (this.uiIngest.busy) return;
      this.uiIngest.status = "";
      this.uiIngest.items = [];
      this.uiIngest.snapshot = null;
      this.uiIngest.percent = 0;
      this.uiIngest.hasDirWarning = false;
      const back = this._importBack;
      this._importBack = null;
      this.$nextTick(() => {
        const target = back?.isConnected && back !== document.body ? back : this.$refs.libSearch;
        target?.focus({ preventScroll: true });
      });
    },

    /* ----------------------------------------------------------
       G3 · 12 (08·06) 磁吸排序 (spring-order / snap-stack)
       四处列表共用：folder / media-tag / music-tag / fw-slot
       原位不写 · 有效落下只写一次 · 失败回滚且不误报成功 · 保留原键鼠入口
       ---------------------------------------------------------- */
    uiSortListRef(listKey) {
      if (listKey === "folder") return this.folders;
      if (listKey === "media-tag") return this.tags;
      if (listKey === "music-tag") return this.musicTags;
      if (listKey === "fw-slot") return (this.fwDetail && this.fwDetail.slots) || [];
      return [];
    },

    uiSortRowClass(listKey, id, idx) {
      const d = this.uiSortDrag;
      const o = this.uiSortOver;
      if (!d || d.listKey !== listKey) return {};
      const dragging = d.id === id;
      const isOver = o && o.listKey === listKey && o.id === id;
      let shiftDown = false;
      let shiftUp = false;
      if (o && o.listKey === listKey && !dragging) {
        const targetPos = o.overIdx + (o.after ? 1 : 0);
        if (d.fromIdx < targetPos && idx > d.fromIdx && idx < targetPos) shiftUp = true;
        else if (d.fromIdx > targetPos && idx >= targetPos && idx < d.fromIdx) shiftDown = true;
      }
      return {
        "ui-snap-dragging": dragging,
        "ui-snap-before": isOver && !o.after,
        "ui-snap-after": isOver && o.after,
        "ui-snap-shift-down": shiftDown,
        "ui-snap-shift-up": shiftUp,
      };
    },

    uiSortDragStart(ev, listKey, item, idx) {
      if (this.uiSortBusy) { ev.preventDefault(); return; }
      window.__WAMX_INTERNAL_DRAG = true;
      this.uiSortDrag = { listKey, id: item.id, fromIdx: idx };
      this.uiSortOver = null;
      if (ev && ev.dataTransfer) {
        ev.dataTransfer.effectAllowed = "move";
        try { ev.dataTransfer.setData("text/plain", "wamx-sort:" + listKey + ":" + item.id); } catch (e) {}
      }
    },

    uiSortDragOver(ev, listKey, item, idx) {
      const d = this.uiSortDrag;
      if (!d || d.listKey !== listKey) return;
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = "move";
      if (d.id === item.id) { this.uiSortOver = null; return; }
      const rect = ev.currentTarget && ev.currentTarget.getBoundingClientRect();
      const after = rect ? (ev.clientY > rect.top + rect.height / 2) : false;
      if (!this.uiSortOver || this.uiSortOver.id !== item.id || this.uiSortOver.after !== after) {
        this.uiSortOver = { listKey, id: item.id, overIdx: idx, after };
      }
    },

    uiSortDragLeave(ev, listKey, item) {
      if (ev && ev.relatedTarget && ev.currentTarget && ev.currentTarget.contains(ev.relatedTarget)) return;
      if (this.uiSortOver && this.uiSortOver.listKey === listKey && this.uiSortOver.id === item.id) {
        this.uiSortOver = null;
      }
    },

    uiSortDragEnd() {
      window.__WAMX_INTERNAL_DRAG = false;
      this.uiSortDrag = null;
      this.uiSortOver = null;
    },

    uiSnapFlipList(listKey, mutateFn) {
      const selector = '[data-snap-list="' + listKey + '"]';
      const before = new Map();
      if (!this.uiReducedMotion()) {
        document.querySelectorAll(selector).forEach(el => {
          before.set(el.getAttribute("data-snap-id"), el.getBoundingClientRect());
        });
      }
      mutateFn();
      this.$nextTick(() => {
        if (!this.uiReducedMotion()) {
          document.querySelectorAll(selector).forEach(el => {
            const id = el.getAttribute("data-snap-id");
            const from = before.get(id);
            const to = el.getBoundingClientRect();
            if (from && Math.abs(from.top - to.top) > 0.5 && el.animate) {
              el.animate(
                [{ transform: "translateY(" + (from.top - to.top) + "px)" }, { transform: "none" }],
                { duration: 220, easing: "cubic-bezier(.22, 1.18, .36, 1)" }
              );
            }
          });
        }
        if (typeof this.updateSideInd === "function") this.updateSideInd(true);
      });
    },

    async uiSortDrop(ev, listKey, item) {
      const d = this.uiSortDrag;
      const o = this.uiSortOver;
      this.uiSortDragEnd();
      if (!d || d.listKey !== listKey || d.id === item.id || this.uiSortBusy) return;
      const list = this.uiSortListRef(listKey);
      const from = list.findIndex(x => x.id === d.id);
      if (from < 0) return;
      const oldIds = list.map(x => x.id);
      const next = list.slice();
      const [moved] = next.splice(from, 1);
      let to = next.findIndex(x => x.id === item.id);
      if (to < 0) return;
      if (o && o.id === item.id && o.after) to += 1;
      next.splice(to, 0, moved);
      const newIds = next.map(x => x.id);
      /* 原位不写：计算后顺序无变化直接返回，零请求 */
      if (newIds.join(",") === oldIds.join(",")) return;
      await this.uiCommitSnapOrder(listKey, next, moved, false);
    },

    async uiSortKeyRow(ev, listKey, item) {
      if (ev.altKey && (ev.key === "ArrowUp" || ev.key === "ArrowDown")) {
        ev.preventDefault();
        ev.stopPropagation();
        await this.uiSortKeyMove(listKey, item, ev.key === "ArrowUp" ? -1 : 1);
        return;
      }
      if (listKey === "folder") this.onRowKey(ev, "folder", item);
      else if (listKey === "media-tag") this.onRowKey(ev, "tag", item);
      else if (listKey === "music-tag") this.onRowKey(ev, "tag", item, "music");
    },

    async uiSortKeyMove(listKey, item, delta) {
      if (this.uiSortBusy) return;
      const list = this.uiSortListRef(listKey);
      const i = list.findIndex(x => x.id === item.id);
      const j = i + delta;
      if (i < 0 || j < 0 || j >= list.length) return;
      const next = list.slice();
      const [moved] = next.splice(i, 1);
      next.splice(j, 0, moved);
      await this.uiCommitSnapOrder(listKey, next, moved, true);
    },

    async uiCommitSnapOrder(listKey, nextList, movedItem, restoreFocus) {
      const list = this.uiSortListRef(listKey);
      const snapshot = list.slice();
      const frameworkId = this.fwDetail?.id;
      const ids = nextList.map(x => x.id);
      const expected = snapshot.map(x => x.id);
      const focus = document.activeElement;
      this.uiSortBusy = true;
      this.uiSnapFlipList(listKey, () => {
        list.splice(0, list.length, ...nextList);
      });
      try {
        if (listKey === "folder") {
          await this.api("/api/folders/reorder", { method: "POST", body: { ids, expected } });
        } else if (listKey === "media-tag" || listKey === "music-tag") {
          await this.api("/api/tags/reorder", { method: "POST", body: { ids, expected } });
        } else if (listKey === "fw-slot" && this.fwDetail) {
          await this.api("/api/frameworks/" + this.fwDetail.id + "/slots/reorder", { method: "POST", body: { ids, expected } });
        }
        // 同步投递、扫描或详情读取可能先返回旧顺序。保留新计数，拒绝尚在途的旧回包。
        if (listKey !== "fw-slot" || this.fwDetail?.id === frameworkId) {
          const current = this.uiSortListRef(listKey);
          const rank = new Map(ids.map((id, i) => [id, i]));
          if (current !== list && current.length === ids.length && current.every(x => rank.has(x.id))) {
            current.sort((a, b) => rank.get(a.id) - rank.get(b.id));
          }
          if (listKey === "fw-slot") {
            this._fwDetailRequest = (this._fwDetailRequest || 0) + 1;
            current.forEach((slot, i) => { slot.position = i; });
          } else if (listKey === "folder") await this.loadFolders();
          else if (listKey === "media-tag") await this.loadTags();
          else if (listKey === "music-tag") await this.loadMusicTags();
        }
        const labelMap = { folder: "文件夹", "media-tag": "标签", "music-tag": "音乐标签", "fw-slot": "槽位" };
        const pageMap = { folder: "lib", "media-tag": "lib", "music-tag": "music", "fw-slot": "fw" };
        this.bcSetReceipt(labelMap[listKey] + "顺序已更新 · " + movedItem.name, pageMap[listKey], "ok");
      } catch (e) {
        /* 失败回滚原顺序，并报错（绝不误报成功） */
        this.uiSnapFlipList(listKey, () => {
          list.splice(0, list.length, ...snapshot);
        });
        this.showToast(this.errText(e, "排序保存失败，已恢复原顺序"), "err");
        if (e.status === 409) {
          if (listKey === "folder") await this.loadFolders();
          if (listKey === "music-tag") await this.loadMusicTags();
          if (listKey === "media-tag") await this.loadTags();
          if (listKey === "fw-slot" && list === this.fwDetail?.slots) {
            try { await this.fwRefreshDetail(); } catch (err) { this.showToast(this.errText(err), "err"); }
          }
        }
      } finally {
        this.uiSortBusy = false;
        if (restoreFocus && (document.activeElement === focus || document.activeElement === document.body)) {
          this.$nextTick(() => {
            const el = document.querySelector('[data-snap-list="' + listKey + '"][data-snap-id="' + movedItem.id + '"]');
            if (el?.getClientRects().length) el.focus({ preventScroll: true });
          });
        }
      }
    },

    /* ----------------------------------------------------------
       G3 · 13 (02·13) 下划线标签 (underline-tabs)
       单条滑动活动下划线，快速点击/方向键只收敛到最后一项
       ---------------------------------------------------------- */
    uiScheduleFwTabBar() {
      cancelAnimationFrame(this._uiFwTabRaf);
      this.$nextTick(() => {
        this.uiMeasureFwTabBar();
        this._uiFwTabRaf = requestAnimationFrame(() => {
          this.uiMeasureFwTabBar();
        });
      });
    },

    uiMeasureFwTabBar() {
      const host = this.$refs && this.$refs.fwUnderlineTabs;
      if (!host || !host.isConnected) return;
      const active = host.querySelector('button[role="tab"][aria-selected="true"]') || host.querySelector('button[role="tab"].on');
      if (!active || active.offsetWidth <= 0) {
        if (this.uiFwTabBar.ready) this.uiFwTabBar = { x: 0, w: 0, ready: false };
        return;
      }
      const nextX = Math.round(active.offsetLeft * 10) / 10;
      const nextW = Math.round(active.offsetWidth * 10) / 10;
      if (this.uiFwTabBar.x !== nextX || this.uiFwTabBar.w !== nextW || !this.uiFwTabBar.ready) {
        this.uiFwTabBar = { x: nextX, w: nextW, ready: true };
      }
    },

    /* ----------------------------------------------------------
       G4 · 14/15/16 共用精裁：双手柄区间 + 下拉游标精调 + 悬停帧预览
       ---------------------------------------------------------- */
    // 仅移动指针，避免播放时整页逐帧重绘。首次打开时等待播放器和手柄都挂载。
    uiTrimPlayhead(seconds) {
      const head = this.$refs.trimPlayhead;
      if (head && this.trimDur > 0 && Number.isFinite(seconds)) {
        head.style.left = Math.max(0, Math.min(100, seconds * 100 / this.trimDur)) + "%";
      }
    },
    uiVernierScale(dy) {
      if (dy < 24) return 1;
      if (dy < 55) return 0.5;
      if (dy < 86) return 0.25;
      return 0.1;
    },

    uiVernierRateText(scale) {
      if (scale <= 0.11) return "1/10×";
      if (scale <= 0.26) return "1/4×";
      if (scale <= 0.51) return "1/2×";
      return "1×";
    },

    uiClampTrimCs(which, rawCs) {
      const maxCs = this.uiTrimMaxCs;
      if (which === "inVal") {
        const hi = this.uiTrimLatestInCs;
        return Math.max(0, Math.min(hi, rawCs));
      }
      const lo = Math.min(maxCs, this.uiTrimInCs + 50);
      return Math.max(lo, Math.min(maxCs, rawCs));
    },

    uiTrimTrackTimeAt(ev) {
      const track = this.$refs && this.$refs.uiTrimTrack;
      if (!track) return 0;
      const r = track.getBoundingClientRect();
      if (!r.width) return 0;
      const ratio = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      return ratio * (this.trimDur || 0);
    },

    uiTrimTrackDown(ev) {
      if (ev.button !== 0 || this.trimDlg.busy || this.trimDlg.finished || this.uiTrimDrag) return;
      /* 手柄优先：手柄自身有独立 pointerdown 并 stopPropagation */
      if (ev.target && ev.target.closest(".ui-trim-handle")) return;
      const sec = this.uiTrimTrackTimeAt(ev);
      if (this.$refs && this.$refs.detailVideo) {
        this.$refs.detailVideo.seek(sec);
      }
      this.uiTrimStatus = "定位到 " + this.videoClock(sec) + "（入点与出点保持不变）";
      this.uiHideTrimPeek();
    },

    uiTrimHandleDown(which, ev) {
      if (ev.button !== 0 || this.trimDlg.busy || this.trimDlg.finished || this.uiTrimDrag) return;
      ev.preventDefault();
      ev.stopPropagation();
      const handle = ev.currentTarget;
      if (handle && handle.focus) handle.focus({ preventScroll: true });
      const track = this.$refs && this.$refs.uiTrimTrack;
      if (track && track.setPointerCapture) {
        try { track.setPointerCapture(ev.pointerId); } catch (e) {}
      }
      const curCs = which === "inVal" ? this.uiTrimInCs : this.uiTrimOutCs;
      this.uiTrimDrag = {
        which,
        pid: ev.pointerId,
        vCs: curCs,
        oldValue: this.trimDlg[which],
        oldToEnd: !!this.trimDlg.toEnd,
        startX: ev.clientX,
        startY: ev.clientY,
        lastX: ev.clientX,
        dy: 0,
        scale: 1,
      };
      this.uiUpdateTrimPeek(curCs / 100, "1×", true);
      this.uiTrimStatus = (which === "inVal" ? "入点 " : "出点 ") + this.videoClock(curCs / 100) + " · 按住向下拉可减速精调，Esc 撤回";
    },

    uiTrimTrackMove(ev) {
      const track = this.$refs && this.$refs.uiTrimTrack;
      if (!track) return;
      if (!this.uiTrimDrag) {
        if (ev.pointerType === "touch") return;
        const sec = this.uiTrimTrackTimeAt(ev);
        this.uiUpdateTrimPeek(sec, "", false);
        return;
      }
      const d = this.uiTrimDrag;
      if (ev.pointerId !== d.pid) return;
      const r = track.getBoundingClientRect();
      if (!r.width) return;
      const dy = Math.max(0, ev.clientY - d.startY);
      const scale = this.uiVernierScale(dy);
      const dx = ev.clientX - d.lastX;
      d.lastX = ev.clientX;
      d.dy = dy;
      d.scale = scale;

      /* 增量累积（保留小数余量）：纯垂直下拉 dx=0 不改变时间值，切档与松手不跳值 */
      if (dx !== 0) {
        const deltaCs = (dx / r.width) * this.uiTrimMaxCs * scale;
        d.vCs = this.uiClampTrimCs(d.which, d.vCs + deltaCs);
        const rounded = Math.round(d.vCs);
        const curCs = d.which === "inVal" ? this.uiTrimInCs : this.uiTrimOutCs;
        if (rounded !== curCs) {
          this.setTrimCs(d.which, rounded, true);
        }
      }
      const shownCs = Math.round(d.vCs);
      const rateTxt = this.uiVernierRateText(scale);
      const atMin = (this.uiTrimOutCs - this.uiTrimInCs) <= 50;
      this.uiUpdateTrimPeek(shownCs / 100, rateTxt, true);
      this.uiTrimStatus = (d.which === "inVal" ? "入点 " : "出点 ") + this.videoClock(shownCs / 100) +
        " · " + (scale === 1 ? "原速" : rateTxt + " 精调") + (atMin ? " · 已到最短 0.50 秒" : "");
    },

    uiTrimTrackUp(ev) {
      if (!this.uiTrimDrag || ev.pointerId !== this.uiTrimDrag.pid) return;
      this.uiCancelTrimDrag(false);
    },

    uiTrimTrackLost(ev) {
      if (!this.uiTrimDrag) return;
      if (ev && ev.pointerId != null && ev.pointerId !== this.uiTrimDrag.pid) return;
      this.uiCancelTrimDrag(true);
    },

    uiCancelTrimDrag(revert) {
      const d = this.uiTrimDrag;
      if (!d) return;
      this.uiTrimDrag = null;
      const track = this.$refs && this.$refs.uiTrimTrack;
      if (track && track.hasPointerCapture && track.hasPointerCapture(d.pid)) {
        try { track.releasePointerCapture(d.pid); } catch (e) {}
      }
      if (revert) {
        this.setTrim(d.which, d.oldValue, true, d.which === "outVal" && d.oldToEnd);
        this.uiTrimStatus = "本次拖动已撤回";
      } else {
        const finalCs = d.which === "inVal" ? this.uiTrimInCs : this.uiTrimOutCs;
        this.uiTrimStatus = (d.which === "inVal" ? "入点已调到 " : "出点已调到 ") + this.videoClock(finalCs / 100);
      }
      this.uiHideTrimPeek();
    },

    uiTrimHandleKey(which, ev) {
      if (this.uiTrimDrag || this.trimDlg.busy || this.trimDlg.finished) return;
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(ev.key)) return;
      ev.preventDefault();
      ev.stopPropagation();
      const sign = (ev.key === "ArrowRight" || ev.key === "ArrowUp") ? 1 : -1;
      const step = ev.shiftKey ? 10 : 1;
      const cur = which === "inVal" ? this.uiTrimInCs : this.uiTrimOutCs;
      const next = this.uiClampTrimCs(which, ev.key === "Home" ? 0 : ev.key === "End" ? this.uiTrimMaxCs : cur + sign * step);
      this.setTrimCs(which, next, true);
      this.uiTrimStatus = (which === "inVal" ? "入点 " : "出点 ") + this.videoClock(next / 100);
    },

    uiUpdateTrimPeek(sec, rate, dragging) {
      const track = this.$refs && this.$refs.uiTrimTrack;
      if (!track || !(this.trimDur > 0)) return;
      const pct = Math.max(0, Math.min(1, sec / this.trimDur));
      const boxW = 158;
      const left = Math.max(0, Math.min(track.clientWidth - boxW, pct * track.clientWidth - boxW / 2));
      this.uiTrimPeek.show = true;
      this.uiTrimPeek.sec = sec;
      this.uiTrimPeek.rate = rate || "";
      this.uiTrimPeek.dragging = !!dragging;
      this.uiTrimPeek.hoverLinePct = pct * 100;
      this.uiTrimPeek.left = Math.round(left);
      this.uiRequestPreviewFrame("trim", this.reviewMedia && this.reviewMedia.id, sec);
    },

    uiHideTrimPeek() {
      this.uiReleaseScrub("trim");
      this.uiTrimPeek.show = false;
      this.uiTrimPeek.img = "";
      this.uiTrimPeek.rate = "";
    },

    uiRequestPreviewFrame(target, mediaId, sec) {
      const peek = target === "trim" ? this.uiTrimPeek : this.uiVpPeek;
      peek.img = "";
      if (!mediaId || this.reviewFailed || this.reviewMedia.status !== "ok") return;
      if (!this._scrubReader || this._scrubReader.disposed || this._scrubReader.mediaId !== mediaId) {
        this._scrubReader?.dispose();
        this._scrubReader = createScrubReader(mediaId);
      }
      this._scrubTarget = target;
      this._scrubReader.request(sec, url => {
        if (peek.show && this.reviewMedia?.id === mediaId && this._scrubTarget === target) peek.img = url;
      });
    },

    uiReleaseScrub(target) {
      if (target !== this._scrubTarget) return;
      this._scrubReader?.dispose();
      this._scrubReader = null;
      this._scrubTarget = null;
    },

    uiVpScrub(ev, start, length) {
      if (ev.pointerType === "touch" || !(length > 0)) return;
      const r = ev.currentTarget.getBoundingClientRect();
      if (!r.width) return;
      const pct = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      const sec = pct * length;
      this.uiVpPeek.show = true;
      this.uiVpPeek.sec = sec;
      this.uiVpPeek.left = Math.max(0, Math.min(r.width - 158, pct * r.width - 79));
      this.uiRequestPreviewFrame("vp", this.reviewMedia?.id, start + sec);
    },

    uiHideVpPeek() {
      this.uiReleaseScrub("vp");
      this.uiVpPeek.show = false;
      this.uiVpPeek.img = "";
    },

    /* ----------------------------------------------------------
       G5 · 17 (05·20) 音乐拖放上传隔离处理
       ---------------------------------------------------------- */
    uiOnMusicDragOver(ev) {
      if (this.musicUpload && this.musicUpload.busy) return;
      const dt = ev && ev.dataTransfer;
      if (dt && dt.types && !Array.from(dt.types).includes("Files")) return;
      ev.preventDefault();
      ev.stopPropagation();
      if (dt) dt.dropEffect = "copy";
      this.onMusicDragOver(ev);
    },

    uiOnMusicDrop(ev) {
      ev.preventDefault();
      ev.stopPropagation();
      if (typeof this.onMusicDrop === "function") this.onMusicDrop(ev);
    },

    uiClearDoneMusicFiles() {
      if (!this.musicUpload || this.musicUpload.busy) return;
      this.musicUpload.files = (this.musicUpload.files || []).filter(r => r.state !== "ok");
    },

    /* ----------------------------------------------------------
       G5 · 18 (01·23) 音乐底部试听波形悬停与拖动定位
       ---------------------------------------------------------- */
    uiOnWaveMove(ev) {
      if (!this.musicCurrent || !(this.musicCurrent.duration > 0) || ev.pointerType === "touch") return;
      const box = ev.currentTarget;
      const r = box.getBoundingClientRect();
      if (!r.width) return;
      const pct = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      this.uiWaveHover.show = true;
      this.uiWaveHover.pct = Math.max(4, Math.min(96, pct * 100));
      this.uiWaveHover.sec = pct * this.musicCurrent.duration;
    },

    uiOnWaveLeave() {
      if (!this.uiWaveDrag) this.uiWaveHover.show = false;
    },

    /* ----------------------------------------------------------
       G5 · 19 (07·35) 任务框架计数器横拉加速
       区分点击直接编辑 vs 按住未聚焦数字横拉加速；拖动中不发预检，松手单次提交
       ---------------------------------------------------------- */
    uiStepValue(f) {
      const d = this.uiStepDrag;
      if (d && d.fwId === f.id && d.dragging) return d.previewCount;
      return this.uiStepEdit?.id === f.id ? this.uiStepEdit.value : f.count;
    },

    uiStepIsPulling(f) {
      return !!(this.uiStepDrag && this.uiStepDrag.fwId === f.id && this.uiStepDrag.dragging);
    },

    uiStepInputStyle(f) {
      const d = this.uiStepDrag;
      if (!d || d.fwId !== f.id || !d.dragging || this.uiReducedMotion()) return null;
      return { transform: "scaleX(" + d.scaleX.toFixed(3) + ")" };
    },

    uiStepInput(f, ev) {
      this.uiStepEdit = { id: f.id, value: ev.target.value, invalid: ev.target.validity.badInput };
    },

    uiFinishStepEdit(f, undo = false) {
      const draft = this.uiStepEdit;
      if (draft?.id !== f.id) return;
      this.uiStepEdit = null;
      if (undo) return;
      const value = Number(draft.value);
      if (draft.invalid || !Number.isSafeInteger(value) || value < 0) {
        this.showToast("请输入非负整数，已保留原条数", "err");
        return;
      }
      // 保留用户输入的超限数以显示整单阻断，避免把 101 悄悄变成可以创建的 100。
      if (value === f.count && (!value || f.checked)) return;
      f.count = value;
      this.taskClamp(f);
    },

    uiStepDown(f, ev) {
      if (ev.button !== 0 || !ev.isPrimary || this.uiStepDrag) return;
      const inp = ev.currentTarget;
      if (document.activeElement === inp) return; /* 正在编辑时保留原生光标选择 */
      ev.preventDefault();
      if (this.uiStepEdit) document.activeElement?.blur();
      if (inp.setPointerCapture) {
        try { inp.setPointerCapture(ev.pointerId); } catch (e) {}
      }
      this.uiStepDrag = {
        fwId: f.id,
        fwRef: f,
        inputEl: inp,
        pid: ev.pointerId,
        startX: ev.clientX,
        startCount: Math.max(0, Math.floor(Number(f.count) || 0)),
        startChecked: !!f.checked,
        dx: 0,
        dragging: false,
        previewCount: Math.max(0, Math.floor(Number(f.count) || 0)),
        capHit: false,
        scaleX: 1,
        lastTick: 0,
      };
    },

    uiStepTick() {
      const d = this.uiStepDrag;
      if (!d || !d.dx) return;
      const sign = Math.sign(d.dx);
      const next = d.previewCount + sign;
      if (next < 0 || (sign > 0 && next > 100)) {
        d.capHit = next > 100;
        return;
      }
      const sizes = Math.max(1, (this.taskRatios || []).length);
      let other = 0;
      for (const fw of (this.taskFws || [])) {
        if (fw.id !== d.fwId && fw.checked) other += Math.max(0, Math.floor(Number(fw.count) || 0));
      }
      if (sign > 0 && sizes * (other + next) > 100) {
        d.capHit = true;
        return;
      }
      d.capHit = false;
      d.previewCount = next;
    },

    uiStepMove(f, ev) {
      const d = this.uiStepDrag;
      if (!d || d.fwId !== f.id || ev.pointerId !== d.pid) return;
      const dx = ev.clientX - d.startX;
      if (Math.abs(dx) < 10) {
        d.dx = 0;
        d.scaleX = 1;
        return;
      }
      const restart = !d.dragging || Math.sign(dx) !== Math.sign(d.dx);
      d.dragging = true;
      d.dx = dx;
      d.scaleX = this.uiReducedMotion() ? 1 : (1 + Math.min(Math.abs(dx) / 420, 0.14));
      if (restart) {
        clearInterval(this._uiStepTimer);
        this.uiStepTick();
        d.lastTick = Date.now();
        this._uiStepTimer = setInterval(() => {
          const cur = this.uiStepDrag;
          if (!cur || !cur.dx) return;
          const interval = Math.max(78, 410 - 2.9 * Math.abs(cur.dx));
          if (Date.now() - cur.lastTick >= interval) {
            this.uiStepTick();
            cur.lastTick = Date.now();
          }
        }, 30);
      }
    },

    uiStepUp(f, ev) {
      if (!this.uiStepDrag || this.uiStepDrag.fwId !== f.id || ev.pointerId !== this.uiStepDrag.pid) return;
      this.uiStepFinish(false);
    },

    uiStepCancel(f, ev) {
      if (!this.uiStepDrag || this.uiStepDrag.fwId !== f.id) return;
      if (ev && ev.pointerId != null && ev.pointerId !== this.uiStepDrag.pid) return;
      this.uiStepFinish(true);
    },

    uiStepFinish(undo) {
      const d = this.uiStepDrag;
      if (!d) return;
      this.uiStepDrag = null;
      clearInterval(this._uiStepTimer);
      if (d.inputEl && d.inputEl.hasPointerCapture && d.inputEl.hasPointerCapture(d.pid)) {
        try { d.inputEl.releasePointerCapture(d.pid); } catch (e) {}
      }
      if (undo) return; /* 未改 f.count，直接撤回零请求 */
      if (!d.dragging) {
        /* 点击未拖动：进入直接键盘编辑模式 */
        if (d.inputEl) {
          d.inputEl.focus({ preventScroll: true });
          if (d.inputEl.select) d.inputEl.select();
        }
        return;
      }
      /* 拖动结束：单次提交最终值，避免预检风暴 */
      const f = d.fwRef;
      if (f && d.previewCount !== d.startCount) {
        f.count = d.previewCount;
        this.taskClamp(f);
      }
    },

    /* ----------------------------------------------------------
       素材库网格缩略图大小 07·35 计数器
       108–244，步长 4；支持减号/加号、直接编辑、方向键、横拖预览松手保存、Esc 还原
       ---------------------------------------------------------- */
    uiClampGridSize(raw) {
      const n = Number(raw);
      if (!Number.isFinite(n)) return this.gridSize || 156;
      const clamped = Math.min(244, Math.max(108, n));
      return 108 + Math.round((clamped - 108) / 4) * 4;
    },

    uiStepGridSize(delta) {
      if (this.uiGridSizeDrag && this.uiGridSizeDrag.dragging) return;
      if (this.uiGridSizeEdit) this.uiFinishGridSizeEdit(false);
      const next = this.uiClampGridSize((this.gridSize || 156) + delta);
      if (next !== this.gridSize) this.gridSize = next;
    },

    uiGridSizeFocus(ev) {
      if (this.uiGridSizeDrag && this.uiGridSizeDrag.dragging) return;
      const cur = this.gridSize || 156;
      if (!this.uiGridSizeEdit) {
        this.uiGridSizeEdit = { value: String(cur), startSize: cur, previewSize: null };
      }
      const inp = ev && ev.target;
      if (inp && inp.select) {
        requestAnimationFrame(() => {
          if (document.activeElement === inp) inp.select();
        });
      }
    },

    uiGridSizeInput(ev) {
      const cur = this.gridSize || 156;
      const raw = ev && ev.target ? ev.target.value : "";
      if (!this.uiGridSizeEdit) {
        this.uiGridSizeEdit = { value: raw, startSize: cur, previewSize: null };
      } else {
        this.uiGridSizeEdit.value = raw;
        this.uiGridSizeEdit.previewSize = null;
      }
    },

    uiGridSizeKey(ev) {
      if (this.uiComposing(ev)) return;
      const key = ev.key;
      if (key === "Enter") {
        ev.preventDefault();
        this.uiFinishGridSizeEdit(false);
        if (ev.target && ev.target.blur) ev.target.blur();
        return;
      }
      if (key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        this.uiFinishGridSizeEdit(true);
        if (ev.target && ev.target.blur) ev.target.blur();
        return;
      }
      if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(key)) {
        ev.preventDefault();
        const cur = this.uiGridSizeEdit;
        const txt = cur ? String(cur.value).trim() : "";
        const parsed = txt !== "" ? Number(txt) : NaN;
        const base = Number.isFinite(parsed) ? parsed : (cur?.previewSize ?? this.gridSize ?? 156);
        let next;
        if (key === "Home") next = 108;
        else if (key === "End") next = 244;
        else if (key === "PageUp") next = this.uiClampGridSize(base + 16);
        else if (key === "PageDown") next = this.uiClampGridSize(base - 16);
        else next = this.uiClampGridSize(base + (key === "ArrowUp" ? 4 : -4));
        const startSize = cur ? cur.startSize : (this.gridSize || 156);
        this.uiGridSizeEdit = { value: String(next), startSize, previewSize: next };
      }
    },

    uiFinishGridSizeEdit(undo = false) {
      const draft = this.uiGridSizeEdit;
      if (!draft) return;
      this.uiGridSizeEdit = null;
      if (undo) {
        if (this.gridSize !== draft.startSize) this.gridSize = draft.startSize;
        return;
      }
      const txt = String(draft.value ?? "").trim().replace(/px$/i, "").trim();
      if (!txt || !/^-?\d+(?:\.\d+)?$/.test(txt)) {
        if (draft.previewSize != null) this.gridSize = this.uiClampGridSize(draft.previewSize);
        return;
      }
      const next = this.uiClampGridSize(Number(txt));
      if (next !== this.gridSize) this.gridSize = next;
    },

    uiGridSizeDown(ev) {
      if (ev.button !== 0 || !ev.isPrimary || this.uiGridSizeDrag) return;
      const wrap = ev.currentTarget;
      const inp = this.$refs && this.$refs.gridSizeInput;
      if (inp && document.activeElement === inp) return;
      ev.preventDefault();
      if (this.uiGridSizeEdit) this.uiFinishGridSizeEdit(false);
      if (wrap && wrap.setPointerCapture) {
        try { wrap.setPointerCapture(ev.pointerId); } catch (e) {}
      }
      const cur = this.gridSize || 156;
      this.uiGridSizeDrag = {
        pid: ev.pointerId,
        captureEl: wrap,
        inputEl: inp,
        startX: ev.clientX,
        startSize: cur,
        // 贴近窗口右侧时，给最大尺寸留出可到达的拖动距离。
        rightStep: Math.min(8, Math.max(1, window.innerWidth - ev.clientX - 10) / Math.max(1, (244 - cur) / 4)),
        dragging: false,
        previewSize: cur,
        scaleX: 1,
      };
    },

    uiGridSizeMove(ev) {
      const d = this.uiGridSizeDrag;
      if (!d || ev.pointerId !== d.pid) return;
      const dx = ev.clientX - d.startX;
      if (!d.dragging && Math.abs(dx) < 6) return;
      d.dragging = true;
      const steps = dx > 0 ? Math.round(Math.max(0, dx - 5) / d.rightStep) : Math.round(dx / 8);
      d.previewSize = this.uiClampGridSize(d.startSize + steps * 4);
      d.scaleX = this.uiReducedMotion() ? 1 : (1 + Math.min(Math.abs(dx) / 480, 0.08));
    },

    uiGridSizeUp(ev) {
      const d = this.uiGridSizeDrag;
      if (!d || ev.pointerId !== d.pid) return;
      this.uiGridSizeFinish(false);
    },

    uiGridSizeCancel(ev) {
      const d = this.uiGridSizeDrag;
      if (!d) return;
      if (ev && ev.pointerId != null && ev.pointerId !== d.pid) return;
      this.uiGridSizeFinish(true);
    },

    uiGridSizeFinish(undo) {
      const d = this.uiGridSizeDrag;
      if (!d) return;
      this.uiGridSizeDrag = null;
      if (d.captureEl && d.captureEl.hasPointerCapture && d.captureEl.hasPointerCapture(d.pid)) {
        try { d.captureEl.releasePointerCapture(d.pid); } catch (e) {}
      }
      if (undo) return;
      if (!d.dragging) {
        const inp = d.inputEl || (this.$refs && this.$refs.gridSizeInput);
        if (inp) {
          inp.focus({ preventScroll: true });
          if (inp.select) inp.select();
        }
        return;
      }
      const next = this.uiClampGridSize(d.previewSize);
      if (next !== this.gridSize) this.gridSize = next;
    },

    uiGridSizeCancelAll() {
      this.uiGridSizeFinish(true);
      if (this.uiGridSizeEdit) this.uiGridSizeEdit = null;
    },

    /* ----------------------------------------------------------
       G6 · 20 (06·05) 实时任务：防无总量伪造百分比 + 防重复取消
       ---------------------------------------------------------- */
    uiTaskHasKnownTotal(t) {
      if (!t) return false;
      if (t.status === "pending") return false;
      if (!Number.isFinite(t.progress)) return false;
      const planned = typeof this.taskPlanned === "function" ? this.taskPlanned(t) : Number(t.total || t.planned || 0);
      const prog = Number(t.progress || 0);
      return planned > 0 && prog >= 0 && prog <= 1;
    },

    uiTaskStageText(t) {
      if (!t) return "";
      if (t.status === "pending") return "等待排队";
      if (t.status === "cancelling") return "正在停止…";
      if (t.status === "running") return "准备与合成中…";
      if (t.status === "error") return "未完成";
      if (t.status === "cancelled") return "已取消";
      if (t.status === "interrupted") return "已中断";
      return t.status === "partial" ? "部分完成" : "已出片";
    },

    async uiTaskCancelSafe(t) {
      if (!t || t.status === "cancelling" || this.uiTaskCancelLock[t.id]) return;
      this.uiTaskCancelLock[t.id] = true;
      try {
        await this.taskCancel(t);
      } finally {
        delete this.uiTaskCancelLock[t.id];
      }
    },

    /* ----------------------------------------------------------
       G6 · 22 (09·23) 独立导出失败原位恢复：重选目录 / 单次重试
       ---------------------------------------------------------- */
    uiExportRepickDir() {
      if (!this.clipExport || this.clipExportBusy || this.clipExport.picking) return;
      if (this.canPickExportFolder) {
        this.pickExportFolder();
        return;
      }
      const el = document.getElementById("export-path");
      if (el) { el.focus(); el.select && el.select(); }
    },

    uiExportRecoverAction() {
      const rec = this.uiClipExportRecovery;
      if (!rec || this.clipExportBusy || this.clipExport.picking || this.clipExport.checking) return;
      if (rec.canRetryDirect) this.startClipExport();
      else this.previewClipExport(0);
    },

    /* ----------------------------------------------------------
       G6 · 23 (11·28) 成片章节条悬停提示与点击精准定位
       ---------------------------------------------------------- */
    uiChapterEnter(ch, ev) {
      const bar = this.$refs && this.$refs.uiChapterBar;
      const btn = ev && ev.currentTarget;
      if (!bar || !btn) return;
      const br = bar.getBoundingClientRect();
      const sr = btn.getBoundingClientRect();
      const center = (sr.left - br.left) + sr.width / 2;
      const tipW = 300;
      const left = Math.max(0, Math.min(Math.max(0, br.width - tipW), center - tipW / 2));
      this.uiChapterHover = {
        idx: ch.index,
        left: Math.round(left),
        title: ch.isTail ? ch.slot : (ch.slot + (ch.letter ? " · " + ch.letter.toUpperCase() + " 组" : "")),
        source: ch.isTail ? ch.sourceRangeTxt : (ch.sourceRangeTxt && ch.sourceRangeTxt !== ch.name ? (ch.name + " · " + ch.sourceRangeTxt) : (ch.name || ch.sourceRangeTxt)),
        durText: this.videoClock(ch.start) + " – " + this.videoClock(ch.end) + "（时长 " + this.videoClock(ch.dur) + "）" + (ch.estimated ? " · 估算" : ""),
        isTail: ch.isTail,
      };
    },

    uiChapterLeave() {
      this.uiChapterHover = null;
    },

    uiChapterClick(ch, ev) {
      const vp = this.$refs && this.$refs.pvVideo;
      if (ch.isTail) {
        if (vp) vp.seek(ch.start);
        this.taskPreviewSegOn = -1;
        return;
      }
      /* 鼠标点击按段内比例定位，键盘触发定位到章节起点 */
      let target = ch.start;
      if (ev && ev.detail > 0 && ev.currentTarget) {
        const r = ev.currentTarget.getBoundingClientRect();
        if (r.width > 12) {
          const frac = Math.max(0, Math.min(0.98, (ev.clientX - r.left) / r.width));
          target = ch.start + frac * ch.dur;
        }
      }
      if (vp) vp.seek(target);
      this.taskPreviewSegOn = ch.index;
    },
  },
};
