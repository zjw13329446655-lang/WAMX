/* WAMX · 前端逻辑（Vue3 全局版，无构建、零外链） */
const PLACEHOLDER = "data:image/svg+xml;utf8," + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180">' +
  '<rect width="100%" height="100%" fill="#ececf0"/>' +
  '<text x="50%" y="50%" fill="#a1a1a6" font-size="20" text-anchor="middle" dominant-baseline="middle">无缩略图</text></svg>'
);

const { createApp } = Vue;

// 种子只控制选片，包装和音乐的修改不改变已经预览过的搭配。
function newSelectionSeed() {
  return Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("");
}

const selectionModes = {
  unique: { label: "组合去重", tip: "每轮内不重复搭配，尽量均衡使用各槽候选" },
  cycle: { label: "顺序轮换", tip: "每个槽位按候选顺序循环取用" },
  random: { label: "随机抽取", tip: "每条成片在各槽位独立随机抽取候选，可能重复" },
  fixed: { label: "固定首条", tip: "每个槽位始终使用所选范围内首个可用候选" },
};
const selectionScopes = { a: "A 组", b: "B 组", c: "C 组", all: "全部已分组" };

function historyValue(value, fallback) {
  return (typeof value === "string" && value ? JSON.parse(value) : value) || fallback;
}

function historyScope(item) {
  return item.group_scope || ((item.swap_mode || "fixed") === "fixed" ? item.fixed_group || "a" : "all");
}

const app = createApp({
  mixins: [videoWorkspace, libraryWorkspace, jianyingWorkspace, clipExportWorkspace, uiInteractions, voraWorkspace, agentWorkspace, packPresets, dawnControls],
  data() {
    return {
      nav: "lib",
      sideOpen: (() => { try { return localStorage.getItem("wamx-side") !== "collapsed"; } catch (e) { return true; } })(),
      dockMode: (() => { try { return localStorage.getItem("wamx-nav") === "dock"; } catch (e) { return false; } })(),
      moreOpen: false, dockHoverIdx: -1, dockTip: "", dockTipX: 0,
      sideLitTimer: null, sideIndTimer: null,
      taskStarting: false, lightIds: [], cardObs: null, _shared: null, _segObs: null,
      scanJob: { running: false, id: "", total: 0, done: 0, written: 0, added: 0, updated: 0,
                 skipped: 0, current: "", errors: [], canceled: false, ok: true, error: "" },
      scanPollT: null,
      scanBusy: false, tagBusy: false, pickerBusy: false, ruleBusy: false, fwRunBusy: false, _sharedSrc: null,
      taskDoneNow: null, _taskStatusMap: null, _doneT: null, _tabIndT: null, _tabLitT: null,
      // v4.30 侧栏黑卡状态机（紧凑 / 展开 / 回执）
      bcReceipt: null, _bcReceiptT: null, _bcAnim: null, _bcLastNav: "", _bcRunSince: {}, _bcSkipAnimUntil: 0,
      selectMode: false, selectedIds: [], renamingId: null, renameValue: '', batchTagOpen: false, batchTagSel: [], batchTagNew: '', detailRename: false, detailRenameValue: '',
      runningCount: 0,
      folders: [], tags: [], items: [], total: 0,
      page: 0, pageSize: 60,
      folder: null, tag: null, kind: "", status: "", q: "", unfiled: false,
      stats: { media: 0, clips: 0, missing: 0, unfiled: 0 },
      statsView: { media: 0, clips: 0, missing: 0, unfiled: 0 },
      loading: true, loadError: "",
      loadingMore: false, noMore: false,
      enterIds: [], enterDelays: {}, enterTimer: null,
      settingsOpen: false, themeMode: "system",
      reduceTransparency: false, reduceMotion: false,
      /* v0.9.2 Margin 授权：启动门禁 / 试用提示 / 激活浮层（数据在 initLicense 里填） */
      license: {
        ready: false, status: "", endsAt: 0, reason: "", detail: "", meta: null,
        gate: false, overlay: false, trial: null, activatedSeats: 0, activating: false,
        preview: false, offlineEndText: "",
      },
      /* 主动检查、可选与强制更新使用同一个面板。 */
      upd: {
        open: false, available: false, mandatory: false, platform: "", linkError: "",
        state: "idle", title: "", percent: 0, downloaded: 0, total: 0, speed: 0,
        error: "", version: "", current: "", buildId: "", notes: "", url: "", path: "",
        canSelf: false, ctaText: "", metaText: "", pollTimer: null, applying: false,
      },
      /* v0.9.5 W1：首次启动引导（仅桌面客户端首次显示，localStorage 记忆） */
      onboard: { open: false },
      detail: null,
      scanDlg: false, scanDir: "", scanKind: "video", scanRoots: [], scanErr: "", shortcutsDlg: false,
      importKind: "video",
      pollTimer: null,
      confirmDlg: { open: false, type: "danger", title: "", msg: "", okText: "", option: null, checked: false },
      confirmResolve: null,
      // 框架库（M2b）
      fwList: [], fwCurrentId: null, fwDetail: null, fwSlotId: null, fwRenaming: false,
      fwMatrixOpen: true, fwSuggestionIndex: 0, fwCheckTarget: null, fwAssigning: false,
      fwCandSel: [], fwTab: "", fwTabQuiet: false, fwGroupSelections: {},
      picker: { open: false, items: [], selected: [], q: "", ratio: "", kind: "clip", tag: null },
      taskVary: { speed: false, mirror: false, zoom: false, color: false },
      taskVaryLevels: { speed: "std", mirror: "half", zoom: "std", color: "std" },
      ruleDlg: false, ruleTags: [], ruleRatio: "",
      // 任务后台（M2c）
      taskFws: [], taskSwap: "unique", taskGroup: "a", taskRatios: ["9:16"],
      selectionModes, selectionScopes, taskSeed: newSelectionSeed(),
      taskPlan: null, planRequest: 0, planTimer: null, planExpanded: {}, planApprovals: {}, planPages: {},
      taskReplay: null,
      // v4.63 输出与包装：C 全屏抽屉 + 分区（S5/S8 再加 audio / subtitle）
      packDrawerOpen: false, packSec: "spec", _packFocusBack: null,
      taskNamePreset: "default", taskNameTpl: "",
      taskNamePreview: "", taskNameUnknown: [], _namePreviewT: null,
      nameSamples: [], namePreviewError: "", namePreviewRequest: 0,
      nameRulesOpen: false, nameVariablesOpen: false, taskNameRules: [], namePicker: null,
      namePositions: { before_seq: "序号前", after_seq: "序号后", start: "最前", end: "末尾" },
      taskAudioNorm: false, taskFill: "blur",
      // v4.77 比例过滤放宽：同比例优先，缺候选时回退其他比例 + 自动填充（默认开）
      taskAllowMixed: true,
      taskCoverMode: "first", taskCoverSec: 1,
      // v4.63 S8 字幕（任务级一份：原片遮挡 + 生成字幕；UI 默认遮挡开，提交时显式带全量字段）
      taskSubtitle: {
        block: { en: true, style: "blur", box: { x: 0, y: 74, w: 100, h: 15 } },
        gen: { en: false, size: "m", pos: "bottom", stroke: true, bg: "none" },
      },
      subtitleSample: "今天给大家推荐一款特别好用的收纳盒，颜值高、容量大。",
      subRefIdx: 0, _subDrag: null,
      // v4.63 S4 音乐库（列表 / 标签筛选 / 试听 / 上传 / 改名 / 删除）
      musicList: [], musicAll: [], musicCache: {}, musicLoading: false, musicError: "",
      musicQ: "", musicTag: null, musicSort: "recent", musicView: "list",
      musicFavoriteOnly: false, musicFavoriteBusy: false, musicPreviews: {}, libTrackId: null,
      audioPaused: true, audioSeekTo: null, musicLoadSequence: 0, musicBatchRemove: false,
      musicTotal: 0, musicAllDuration: 0,
      musicTagMenuOpen: false, musicSortMenuOpen: false,
      musicRowMenu: { open: false, id: null, name: "", x: 0, y: 0 },
      musicTagsDlg: { open: false, id: null, name: "", selected: [], newName: "", busy: false },
      musicUpload: { open: false, files: [], busy: false, dragOver: false },
      /* v4.65：音乐标签独立域 + 音乐库多选 */
      musicTags: [], tagMgr: { open: false, scope: "media", newName: "", renamingId: null, renameValue: "" },
      musicSelMode: false, musicSelected: [],
      musicBatchTagOpen: false, musicBatchTagSel: [], musicBatchTagNew: "", musicBatchTagBusy: false,
      audioId: null, audioCtx: "", audioPos: 0, audioTrimOut: null,
      // v4.63 S5 音频 BGM（任务级，四范围级联：全局 < 批次 < 单条 < 片段）
      taskMusic: {
        enabled: false, mode: "fixed", track_ids: [], volume: 0.12, keep_original: true,
        loop: true, fade_in: 0.3, fade_out: 1.5, trim_in: null, trim_out: null,
        batch: [], singles: [], clips: [],
      },
      taskMusicScope: "global", taskMusicSingleFilter: "all",
      musicPick: { open: false, purpose: "global", target: null, multi: false, selected: [], q: "", tag: null, busy: false },
      musicPickList: [],
      musicTrim: { open: false, target: null, trackId: null, name: "", dur: 0, inVal: 0, outVal: 0, err: "", auditioning: false },
      _fwDetails: {},
      // v4.60 包装（水印 / 片尾 CTA）：素材库全局复用，任务级选择
      assets: [], assetsDlg: { open: false, mode: "pick", target: "" }, assetBusy: false,
      taskWatermark: { asset_id: null, position: 5 },
      taskWmScale: 20, taskWmOpacity: 50,
      taskCta: { asset_id: null, seconds: 3 },
      // v4.62 B 成片管理闭环（多选 / 批量重命名 / 删除 / 导出清单 / 回传素材库）
      resSelMode: false, resSelected: [], resBusy: false,
      resRenameDlg: { open: false, prefix: "", find: "", replace: "", preview: "", busy: false, err: "" },
      _resRenameT: null,
      taskListRequest: 0, taskCancelling: {}, taskList: [], taskSel: null, taskTab: "create", taskResults: [],
      taskRequestedFw: null, taskResultsRequest: 0, taskResultsBusy: false,
      taskLogItem: null,
      taskStatusFilter: "all",
      taskPreviewItem: null, taskPreviewSegOn: -1,
      taskPollTimer: null,
      // 应用内输入弹窗（替代原生 prompt）
      nameDlg: { open: false, title: "", label: "", value: "", placeholder: "", okText: "确定", error: "" },
      nameResolve: null,
      focusBack: null,
      // v4.34 文件夹 / 标签行右键菜单
      rowMenu: { open: false, type: "", id: null, name: "", count: 0, x: 0, y: 0 },
      // v4.35 导入进度进黑卡 + 文件夹/标签拖拽排序
      importBusy: false, importTotal: 0, importPercent: 0, importError: null,
      // v4.36 输出目录（全局默认 + 每任务覆盖）
      outSettings: { path: "", defaultPath: "", resolved: "" },
      // 框架 / 任务页的加载与错误态
      fwLoading: false, fwError: "",
      taskLoading: false, taskError: "",
    };
  },
  computed: {
    /* v0.9.2 Margin 授权：试用到期时间（本地时区）与胶囊可读文案 */
    licenseLabel() {
      if (this.license.preview) return "开发预览";
      return this.license.status === "licensed" ? "已激活" : "激活";
    },
    updateLocked() {
      return this.upd.mandatory || ["preparing", "downloading", "verifying", "installing"].includes(this.upd.state);
    },
    updateAvailableTitle() {
      return this.upd.mandatory ? "WAMX 需要更新" : "WAMX " + this.upd.version + " 可用";
    },
    updateSubtitle() {
      const u = this.upd;
      return [u.current && "当前版本 " + u.current, u.mandatory && "最新版本 " + u.version, u.platform].filter(Boolean).join(" · ");
    },
    updateMethod() {
      if (this.upd.canSelf && this.upd.state !== "manual") return "下载完成后会自动安装并重启，素材库与成片不受影响。";
      return this.upd.platform.startsWith("macOS")
        ? "请下载 Mac 安装包，退出 WAMX 后打开 DMG 安装。"
        : "请下载安装包，退出 WAMX 后完成安装，再重新启动应用。";
    },
    licenseEndText() {
      return this.license.endsAt && window.WAMX_License
        ? window.WAMX_License.formatEndTime(this.license.endsAt) : "";
    },
    trialPillLabel() {
      const t = this.license.trial;
      if (!t) return "试用版；点击输入激活码";
      if (t.kind === "ended") return "试用已结束；点击输入激活码";
      return "试用版，" + t.text + "；点击输入激活码";
    },
    fwSlot() {
      if (!this.fwDetail) return null;
      return this.fwDetail.slots.find(s => s.id === this.fwSlotId) || null;
    },
    fwCandCount() {
      if (!this.fwDetail) return 0;
      return this.fwDetail.slots.reduce((n, s) => n + s.candidates.length, 0);
    },
    /* v4.47 候选分组 Tab：未分配 / a / b / c */
    fwGroups() {
      return [{ key: "", label: "未分配" }, { key: "a", label: "a 组" }, { key: "b", label: "b 组" }, { key: "c", label: "c 组" }];
    },
    fwGroupCands() {
      const slot = this.fwSlot;
      if (!slot) return [];
      return slot.candidates.filter(c => (c.letter || "") === this.fwTab);
    },
    // 分组矩阵：未分配仅作补选来源，空组不代表整个框架不可用。
    fwMatrix() {
      const slots = this.fwDetail ? this.fwDetail.slots : [];
      const groups = [...this.fwGroups.slice(1), this.fwGroups[0]];
      return slots.map(slot => ({
        slot, cells: groups.map(g => {
          const items = slot.candidates.filter(c => (c.letter || "") === g.key);
          const valid = items.filter(c => c.available);
          return { ...g, count: items.length, usable: valid.length, thumbs: valid.slice(0, 2) };
        })
      }));
    },
    fwHoles() {
      const groups = new Set();
      const holes = [];
      for (const row of this.fwMatrix) {
        for (const cell of row.cells) if (cell.key && cell.usable) groups.add(cell.key);
      }
      if (!groups.size) groups.add("a");
      for (const row of this.fwMatrix) {
        for (const c of row.cells) {
          if (!c.usable && groups.has(c.key)) holes.push({ slot: row.slot, key: c.key });
        }
      }
      return holes;
    },
    fwTarget() {
      const t = this.fwCheckTarget;
      return t && t.fid === this.fwCurrentId && t.sid === this.fwSlotId ? t : null;
    },
    fwNeedsGroup() {
      if (!this.fwSlot || !this.fwTab) return false;
      const t = this.fwTarget;
      return !this.fwGroupCands.some(c => c.available && (!t || !t.strict || t.ratio === c.ratio));
    },
    fwSuggestions() {
      const t = this.fwTarget;
      if (!this.fwNeedsGroup) return [];
      const items = this.fwSlot.candidates.filter(c => !c.letter && c.available);
      if (!t) return items;
      const same = items.filter(c => c.ratio === t.ratio);
      return t.strict || same.length ? same : items;
    },
    fwSuggestion() {
      const items = this.fwSuggestions;
      return items.length ? items[this.fwSuggestionIndex % items.length] : null;
    },
    fwRuleDesc() {
      const s = this.fwSlot;
      if (!s || !s.auto_rule) return "";
      try {
        const r = JSON.parse(s.auto_rule);
        const tags = (r.tags || []).length ? "标签「" + r.tags.join("」+「") + "」" : "全部标签";
        const ratio = r.ratio ? "比例 " + r.ratio : "比例不限";
        return tags + " · " + ratio;
      } catch (e) { return ""; }
    },
    taskSum() {
      return this.musicSingleItems.reduce((n, f) => n + f.count, 0);
    },
    taskSelectionKey() {
      return this.musicSingleItems.map(f => f.id).join(",");
    },
    // 预检和提交只在这里组装选片参数。历史任务单独保留各条目的范围、比例和顺序。
    taskPlanInputs() {
      if (this.taskReplay) return this.taskReplay.items;
      return this.musicSingleItems.map(f => ({
        framework_id: f.id, count: f.count, group_scope: this.taskGroup,
        swap_mode: this.taskSwap, ratios: this.taskRatios,
        allow_mixed_ratio: this.taskAllowMixed, selection_seed: this.taskSeed,
      }));
    },
    taskPlanBaseKey() {
      // 只换一批不会改变超量条数。候选快照在每次预检返回后另行核对。
      return JSON.stringify([this.taskReplay?.name, this.taskPlanInputs],
        (key, value) => ["selection_seed", "name_tpl", "name_rules"].includes(key) ? undefined : value);
    },
    taskPlanItems() {
      return this.taskPlanInputs.map((item, i) => {
        const it = { ...item };
        if (it.group_scope === "all") delete it.fixed_group;
        else if (it.group_scope) it.fixed_group = it.group_scope;
        it.overflow_policy = this.planApprovals[i]?.key === this.taskPlanBaseKey
          ? "repeat_after_exhaustion" : "stop";
        return it;
      });
    },
    taskPlanKey() { return JSON.stringify(this.taskPlanItems); },
    taskPlanValid() {
      return this.packCount >= 1 && this.packCount <= 100
        && this.taskPlanItems.every(it => Number.isInteger(it.count) && it.count > 0 && it.ratios.length);
    },
    // 只认与当前参数一致的后端结果。即使 watch 尚未执行，快捷键也不能提交旧计划。
    taskCheck() {
      const plan = this.taskPlan?.key === this.taskPlanKey ? this.taskPlan : null;
      const data = plan?.data;
      const check = { issues: [], rows: [], mixed: 0, ready: 0, missing: 0, blocked: !!data?.blocked,
        busy: this.taskPlanValid && !plan, error: plan?.error || "", changed: false };
      if (!data) return check;
      check.missing = data.skipped;
      check.ready = data.total - data.skipped;
      check.changed = !!this.taskReplay && data.items.some((it,i) => this.taskReplay.snapshots[i]
        && this.taskReplay.snapshots[i] !== it.snapshot_digest);
      for (const row of data.rows) {
        const key = row.item_index + "/" + row.ratio;
        const missing = row.slots.filter(s => !s.count);
        const issues = row.capacity ? [] : (missing.length ? missing : [null]).map(slot => this.planIssue(row, slot));
        check.issues.push(...issues);
        if (row.capacity && row.slots.some(s => s.cross_ratio)) check.mixed += row.count;
        const singleton = row.slots.filter(s => s.count === 1);
        const cross = row.slots.filter(s => s.cross_ratio);
        const affected = data.rows.filter(r => r.item_index === row.item_index && r.overflow > 0);
        check.rows.push({ ...row, key, issues, singleton, cross,
          sample: row.preview[this.planPages[key] || 0] || row.preview[0],
          adjust: affected[0] === row ? Math.min(...affected.map(r => r.capacity)) : 0,
          affected: affected.map(r => r.ratio + " 超出 " + r.overflow + " 条").join("、"),
        });
      }
      return check;
    },
    taskCanStart() {
      return (this.taskReplay || (this.packLoaded && !this.packBusy && !this.packLoadError))
        && !this.uiStepDrag && !this.uiStepEdit && !this.taskStarting && !this.taskLoading && !this.taskError && this.taskPlanValid
        && !this.taskCheck.busy && !this.taskCheck.error && !this.taskCheck.blocked
        && this.taskCheck.ready > 0 && !this.invalidMusic.length && !this.clipMusicIssue && !this.nameRuleIssue;
    },
    taskStartNote() {
      if (!this.taskReplay && this.packLoadError) return this.packLoadError;
      if (!this.packCount) return "请先选择框架、条数和成片尺寸";
      if (this.packCount > 100) return "计划超过单任务 100 条上限";
      if (this.taskCheck.error) return "请返回创建任务，重新检查候选";
      if (this.taskCheck.busy) return "正在检查候选…";
      if (this.nameRuleIssue) return this.nameRuleIssue;
      if (this.invalidMusic.length) return "请返回创建任务，处理超出条数的单条配乐";
      if (this.clipMusicIssue) return this.clipMusicIssue;
      if (this.taskCheck.blocked && this.taskCheck.ready) return "请返回出片前检查，调整条数或确认允许重复";
      if (this.taskCheck.missing) return "预计跳过 " + this.taskCheck.missing + " 条，符合选材条件 " + this.taskCheck.ready + " 条";
      return "关闭后草稿保留，下次打开继续";
    },
    taskCanShuffle() {
      return this.taskCheck.rows.some(r => ["random", "unique"].includes(r.swap_mode) && r.capacity > 1);
    },
    taskFolderLabel() {
      const path = this.outSettings.resolved;
      return path ? path.split(/[\\/]/).filter(Boolean).pop() || path : "默认文件夹";
    },
    invalidMusic() {
      const music = this.taskReplay?.music || this.taskMusic;
      if (this.taskReplay) {
        const entries = [music, ...this.taskReplay.items.map(it => it.music)];
        return entries.flatMap(m => m?.enabled ? m.singles || [] : []).filter(s =>
          !this.taskPlanItems[s.item_index] || this.taskPlanItems[s.item_index].count < s.seq);
      }
      if (!this.packUsesMusic && !this.packSettingsFor("").taskMusic.enabled) return [];
      return (music.singles || []).filter(s => {
        const i = this.singleMusicIndex(s);
        return i < 0 || !this.taskPlanItems[i] || this.taskPlanItems[i].count < s.seq;
      });
    },
    activeClipMusic() {
      if (!this.taskReplay) return this.packUsesMusic || this.packSettingsFor("").taskMusic.enabled ? this.taskMusic.clips : [];
      const { music, items } = this.taskReplay;
      return [music, ...items.map(it => it.music)].flatMap(m => m?.enabled ? m.clips || [] : []);
    },
    clipMusicTargets() {
      const targets = new Map();
      if (!this.activeClipMusic.length) return targets;
      for (const { framework_id } of this.taskPlanItems) {
        const fw = this._fwDetails[framework_id];
        if (!fw?.slots) return null;
        for (const slot of fw.slots) {
          for (const c of slot.candidates) {
            if (c.available && ["a", "b", "c"].includes(c.letter)) targets.set(c.media_id, c);
          }
        }
      }
      return targets;
    },
    invalidClipMusic() {
      if (!this.clipMusicTargets) return [];
      return this.activeClipMusic.filter(c => {
        const owner = this.taskReplay?.items.find(it => it.music?.clips?.includes(c));
        return owner ? !this.hasPackClip(owner.framework_id, c.media_id) : !this.clipMusicTargets.has(c.media_id);
      });
    },
    clipMusicChoices() {
      if (!this.invalidClipMusic.length) return [];
      const used = new Set(this.activeClipMusic.map(x => x.media_id));
      const owners = this.taskReplay?.items.filter(it => it.music?.clips?.some(c => this.invalidClipMusic.includes(c))) || [];
      return [...this.clipMusicTargets.values()].filter(c => !used.has(c.media_id)
        && owners.every(it => this.hasPackClip(it.framework_id, c.media_id)));
    },
    clipMusicIssue() {
      if (!this.clipMusicTargets) {
        return this.taskPlanItems.some(it => this._fwDetails[it.framework_id]?.error)
          ? "片段配乐目标读取失败，请返回出片前检查并重试" : "正在检查片段配乐…";
      }
      return this.invalidClipMusic.length ? "片段配乐目标已失效，请返回出片前检查，重新选择或移除" : "";
    },
    taskTitle() {
      return { create: this.taskReplay ? "重跑前确认" : "创建任务", q: "任务队列", r: "已生成片" }[this.taskTab];
    },
    /* v4.58：命名模板（预设 → 模板字符串；自定义用输入框） */
    taskNameTplResolved() { return packTemplate(this); },
    // 同一个素材可在不同槽位用不同的裁剪，绑定按候选 ID 保留。
    nameGroups() {
      const groups = [];
      for (const f of this.musicSingleItems) {
        const slots = this._fwDetails[f.id]?.slots || [];
        slots.forEach((slot, i) => {
          for (const letter of ["a", "b", "c"]) {
            const source = "槽位 " + (i + 1) + " · " + letter + " 组";
            const candidates = slot.candidates.filter(c => c.letter === letter)
              .map(c => ({ ...c, fid: f.id, source }));
            if (candidates.length) groups.push({ key: slot.id + letter, candidates,
              label: [f.name, source, slot.name].filter(Boolean).join(" · ") });
          }
        });
      }
      return groups;
    },
    nameCandidateMap() {
      return new Map(this.nameGroups.flatMap(group => group.candidates.map(c => [c.id, c])));
    },
    nameRuleRows() {
      if (this.taskNamePreset !== "custom") return [];
      const selected = new Set(this.musicSingleItems.map(f => f.id));
      const rows = [];
      this.taskNameRules.forEach((rule, index) => {
        const targets = rule.targets.filter(t => selected.has(t.fid));
        if (!targets.length) return;
        const choices = targets.map(t => this.nameCandidateMap.get(t.id));
        const invalid = targets.some((t, i) => this._fwDetails[t.fid]?.slots && !choices[i]?.available);
        const first = choices[0];
        const label = invalid ? "候选已失效，重新选择" : !first ? "读取候选中…"
          : first.source + "　" + first.media_name + (targets.length > 1 ? " 等 " + targets.length + " 个" : "");
        rows.push({ index, rule, targets, invalid, label,
          title: choices.map(c => c ? c.source + " · " + c.media_name + " · " + this.candTrimText(c) : "候选不可用").join("\n") });
      });
      return rows;
    },
    nameRuleIssue() {
      if (this.taskReplay) return "";
      if (this.namePicker?.ids.length) return "请在输出规格中保存或取消候选选择";
      for (const rule of this.taskNameRules) {
        for (const t of rule.targets) {
          if (!this.musicSingleItems.some(f => f.id === t.fid) || this.packSettingsFor(t.fid).taskNamePreset !== "custom") continue;
          if (this._fwDetails[t.fid]?.slots && !this.nameCandidateMap.get(t.id)?.available) return "按素材加字有失效候选，请重新选择或移除规则";
          if (!rule.text.trim()) return "请填写按素材添加的文字或移除规则";
        }
      }
      return "";
    },
    nameUsedIds() {
      return new Set(this.nameRuleRows.filter(r => r.index !== this.namePicker?.index)
        .flatMap(r => r.targets.map(t => t.id)));
    },
    namePickerTags() {
      return [...new Set((this.namePicker?.ids || []).flatMap(id => this.nameCandidateMap.get(id)?.tags || []))];
    },
    nameCanApply() {
      const p = this.namePicker;
      return p && p.text.trim() && [...p.text].length <= 60 && p.ids.length > 0
        && p.ids.every(id => this.nameCandidateMap.get(id)?.available && !this.nameUsedIds.has(id));
    },
    nameLoadError() {
      return this.musicSingleItems.some(f => this._fwDetails[f.id]?.error);
    },
    /* v4.63：包装摘要（第一步摘要条 + 抽屉摘要卡同源；BGM/字幕 S5/S8 接入后改这里一处） */
    packCount() { return this.taskPlanInputs.reduce((n,it) => n + it.count * it.ratios.length, 0); },
    packSummaryItems() {
      const name = { default: "默认", date: "带日期", short: "简洁", custom: "自定义" }[this.taskNamePreset] || "默认";
      return [
        { k: "命名", v: name },
        { k: "BGM", v: this.musicSummaryValue },
        { k: "字幕", v: this.subtitleSummaryValue, title: this.subtitleSummaryTitle },
        { k: "水印", v: this.taskWatermark.asset_id ? "有" : "无" },
        { k: "片尾", v: this.taskCta.asset_id ? this.taskCta.seconds + "s" : "关" },
      ];
    },
    /* 分区导航按「已实现的分区」渲染，S8 往这里加 subtitle 即可 */
    packSections() {
      return [
        { key: "spec", label: "输出规格", state: this.packSpecState },
        { key: "visual", label: "画面", state: this.packVisualState },
        { key: "audio", label: "音频 BGM", state: this.packAudioState },
        { key: "subtitle", label: "字幕", state: this.packSubtitleState },
        { key: "package", label: "包装", state: this.packPackageState },
      ];
    },
    packSpecState() {
      return (this.taskNamePreset !== "default" || this.taskAudioNorm) ? "已设置" : "默认";
    },
    /* v4.76：效果面板「全部关闭」可见性（任一效果开启时按钮可用） */
    fxAnyOn() {
      const v = this.taskVary;
      return !!(v.speed || v.mirror || v.zoom || v.color);
    },
    packVisualState() {
      const v = this.taskVary;
      return (v.speed || v.mirror || v.zoom || v.color || this.taskFill !== "blur" || this.taskCoverMode !== "first") ? "已设置" : "默认";
    },
    packAudioState() {
      const m = this.taskMusic;
      return (m.enabled && m.track_ids.length) ? "已设置" : "默认";
    },
    packPackageState() {
      return (this.taskWatermark.asset_id || this.taskCta.asset_id) ? "已设置" : "默认";
    },
    /* ── v4.63 S8 字幕：分区状态 / 摘要同源 / 参考帧 / 框选 / 生成样式 ── */
    packSubtitleState() {
      const s = this.taskSubtitle, b = s.block, g = s.gen;
      const boxDefault = b.box.x === 0 && b.box.y === 74 && b.box.w === 100 && b.box.h === 15;
      const changed = !b.en || b.style !== "blur" || !boxDefault
        || g.en || g.size !== "m" || g.pos !== "bottom" || g.stroke !== true || g.bg !== "none";
      return changed ? "已设置" : "默认";
    },
    subtitleSummaryValue() {
      return (this.taskSubtitle.block.en || this.taskSubtitle.gen.en) ? "开" : "关";
    },
    subtitleSummaryTitle() {
      const b = this.taskSubtitle.block.en ? "开" : "关";
      const g = this.taskSubtitle.gen.en ? "开" : "关";
      return "遮挡 " + b + " · 生成 " + g;
    },
    /* 参考帧候选：本任务已勾选框架 → slots.candidates（可用、按素材与旧裁点去重） */
    subRefCands() {
      const out = [], seen = new Set();
      for (const f of this.packEditingFrameworks) {
        const d = this._fwDetails[f.id];
        if (!d || !d.slots) continue;
        for (const slot of d.slots) {
          for (const c of (slot.candidates || [])) {
            const key = [c.media_id, c.trim_in, c.trim_out].join("/");
            if (!c.media_id || seen.has(key) || c.available === false) continue;
            if (c.media_status && c.media_status !== "ok") continue;
            seen.add(key);
            out.push({ media_id: c.media_id, thumb:this.candidateThumb(c), name: c.media_name || "片段 " + c.media_id,
                       slot: slot.name || "", duration: Number(c.duration) || 0 });
          }
        }
      }
      return out;
    },
    subRef() {
      const list = this.subRefCands;
      return list.length ? list[this.subRefIdx % list.length] : null;
    },
    subRefNo() {
      const n = this.subRefCands.length;
      return n ? (this.subRefIdx % n) + 1 : 0;
    },
    subRefLoading() {
      return this.taskFws.some(f => f.checked && (this._fwDetails[f.id] || {}).loading);
    },
    subRefLabel() {
      const r = this.subRef;
      return r ? "取自本任务候选片段 · " + r.name : "";
    },
    subtitleBoxStyle() {
      const b = this.taskSubtitle.block.box;
      return { left: b.x + "%", top: b.y + "%", width: b.w + "%", height: b.h + "%" };
    },
    /* 顶部预设时标签框内会越出参考画面，改放框内左上角 */
    subBoxTagInside() { return this.taskSubtitle.block.box.y < 8; },
    /* 生成字幕静态预览：字号 / 位置 / 描边 / 背景条实时反映 */
    subCaptionClass() {
      const g = this.taskSubtitle.gen;
      return { small: g.size === "s", large: g.size === "l", mid: g.pos === "mid",
               bar: g.bg === "semi", nostroke: !g.stroke };
    },
    /* ── v4.63 S4 音乐库 ── */
    musicPageMeta() {
      return this.musicAll.length + " 首曲目 · 总长 " + this.musicTotalText;
    },
    musicFilterTitle() {
      if (this.musicFavoriteOnly) return "我的收藏";
      const tag = this.musicTags.find(t => t.id === this.musicTag);
      return tag ? tag.name : "全部音乐";
    },
    musicFavoriteCount() { return this.musicAll.filter(t => t.favorite).length; },
    musicCurrent() {
      return this.musicById(this.libTrackId) || this.musicList.find(t => t.exists) || null;
    },
    musicPlayerPos() {
      return this.audioCtx === "lib" ? this.audioSeekTo ?? this.audioPos : 0;
    },
    musicBatchOptions() {
      if (!this.musicBatchRemove) return this.musicTags;
      const used = new Set(this.selectedMusicItems().flatMap(t => (t.tags || []).map(tag => tag.id)));
      return this.musicTags.filter(t => used.has(t.id));
    },
    musicTotalText() { return this.fmtDur(this.musicAllDuration); },
    /* v4.65：音乐标签改为独立域，直接取 /api/tags?scope=music（带计数） */
    musicTagRows() {
      return this.musicTags || [];
    },
    tagMgrRows() {
      return this.tagMgr.scope === "music" ? this.musicTags : this.tags;
    },
    musicSortLabel() {
      return { recent: "最近添加", name: "名称", duration: "时长" }[this.musicSort] || "最近添加";
    },
    musicGlobalTrack() {
      return this.musicById(this.taskMusic.track_ids[0]);
    },
    musicPoolText() {
      const ids = this.taskMusic.track_ids || [];
      if (!ids.length) return "";
      if (this.taskMusic.mode === "random" && ids.length > 1) {
        const first = this.musicById(ids[0]);
        return (first ? first.name : "已选音乐") + " 等 " + ids.length + " 首";
      }
      const t = this.musicById(ids[0]);
      return t ? t.name : "已选音乐";
    },
    musicSummaryValue() {
      const m = this.taskMusic;
      if (!m.enabled || !m.track_ids.length) return "未选";
      if (m.mode === "random" && m.track_ids.length > 1) return m.track_ids.length + " 首随机池";
      const t = this.musicById(m.track_ids[0]);
      return (t ? t.name : "音乐") + "（全局）";
    },
    hasMusicTrim() {
      return this.taskMusic.trim_in != null && this.taskMusic.trim_out != null;
    },
    musicTrimText() {
      if (!this.taskMusic.track_ids.length) return "—";
      if (!this.hasMusicTrim) return "整首";
      return "取 " + this.fmtTrimT(this.taskMusic.trim_in) + "–" + this.fmtTrimT(this.taskMusic.trim_out);
    },
    musicFadeInPct() { return this.musicFadePct(this.taskMusic.fade_in); },
    musicFadeOutPct() { return this.musicFadePct(this.taskMusic.fade_out); },
    /* 音频分区「单条成片」行：item_index 与提交 items 下标一致（只算已勾选且条数>0） */
    musicSingleItems() {
      return this.taskFws.filter(f => f.checked && f.count > 0);
    },
    musicSingleRows() {
      const rows = [];
      if (this.taskSum > 100) return rows;
      this.musicSingleItems.forEach((f, idx) => {
        if (this.packScope && this.packScope !== String(f.id)) return;
        for (let seq = 1; seq <= (f.count || 0); seq++) {
          const ov = this.taskMusic.singles.find(s => this.singleMusicIndex(s) === idx && s.seq === seq);
          const batchOv = this.taskMusic.batch.find(b => b.framework_id === f.id);
          let source = "全局";
          if (batchOv && batchOv.track_ids.length) source = "批次";
          if (ov && ov.track_ids.length) source = "单独成片";
          rows.push({ no: rows.length + 1, item_index: idx, seq, fw: f,
                      ov: ov && ov.track_ids.length ? ov : null,
                      current: ov && ov.track_ids.length ? this.musicNameText(ov.track_ids) : (batchOv && batchOv.track_ids.length ? this.musicNameText(batchOv.track_ids) + "（批次）" : "沿用全局"),
                      source });
        }
      });
      return rows;
    },
    musicSingleUncovered() { return this.musicSingleRows.filter(r => !r.ov).length; },
    musicSingleCovered() { return this.musicSingleRows.filter(r => !!r.ov).length; },
    musicSingleView() {
      if (this.taskMusicSingleFilter === "uncovered") return this.musicSingleRows.filter(r => !r.ov);
      if (this.taskMusicSingleFilter === "covered") return this.musicSingleRows.filter(r => !!r.ov);
      return this.musicSingleRows;
    },
    musicBatchRows() {
      return this.packEditingFrameworks.map(f => {
        const ov = this.taskMusic.batch.find(b => b.framework_id === f.id);
        const has = !!(ov && ov.track_ids.length);
        return { fw: f, ov: has ? ov : null, count: (f.count || 0) * (this.taskRatios.length || 1),
                 current: has ? this.musicNameText(ov.track_ids) : "跟随全局", source: has ? "单独设置" : "沿用全局" };
      });
    },
    musicClipRows() {
      const out = [];
      const seen = new Set();
      for (const f of this.packEditingFrameworks) {
        const d = this._fwDetails[f.id];
        if (!d) continue;
        for (const slot of d.slots || []) {
          for (const c of slot.candidates || []) {
            if (!c.media_id || seen.has(c.media_id)) continue;
            if (!c.available || !["a", "b", "c"].includes(c.letter || "")) continue;
            seen.add(c.media_id);
            const ov = this.taskMusic.clips.find(x => x.media_id === c.media_id);
            const has = !!(ov && ov.track_ids.length);
            out.push({ media_id: c.media_id, name: c.media_name, duration: this.candEffDur(c),
                       sub: f.name + " · " + slot.name + " · " + (c.letter || "") + " 组",
                       ov: has ? ov : null, current: has ? this.musicNameText(ov.track_ids) : "跟随全局" });
          }
        }
      }
      return out;
    },
    musicPickRows() { return this.musicPickList; },
    /* 裁剪弹窗：随机池按最短一首限制出点，避免后端校验失败 */
    musicTrimDur() {
      const ids = this.taskMusic.track_ids || [];
      if (!ids.length) return 0;
      let dur = 0;
      for (const id of ids) {
        const t = this.musicById(id);
        const d = Number((t && t.duration) || 0);
        if (d > 0 && (!dur || d < dur)) dur = d;
      }
      return Math.round(dur * 10) / 10;
    },
    wmScaleFill() { return ((Math.max(5, Math.min(30, Number(this.taskWmScale) || 20)) - 5) / 25 * 100).toFixed(1); },
    wmOpacityFill() { return ((Math.max(10, Math.min(100, Number(this.taskWmOpacity) || 50)) - 10) / 90 * 100).toFixed(1); },
    resRenameValid() {
      const d = this.resRenameDlg;
      return !!((d.prefix || "").trim() || (d.find || "").trim()) && !d.busy;
    },
    taskRunning() {
      return this.taskList.filter(t => t.status === "pending" || t.status === "running" || t.status === "cancelling").length;
    },
    taskLogLines() {
      const raw = (this.taskLogItem && this.taskLogItem.log) || "";
      if (!raw) return [];
      return raw.split(/\r?\n/).filter(l => l.trim()).map(text => {
        let cls = "";
        if (/\[(失败|错误)\]/.test(text)) cls = "err";
        else if (/\[跳过\]/.test(text)) cls = "warn";
        else if (/\[完成\]/.test(text)) cls = "ok";
        else if (/\[(开始|结束)\]/.test(text)) cls = "t";
        return { text, cls };
      });
    },
    taskResultSets() {
      const groups = new Map();
      for (const result of this.taskResults) {
        const segments = result.segments || [];
        if (!segments.length || segments.some(s => !s.segment_key)) continue;
        const key = "条目 " + (segments[0].item_index + 1) + " · " + result.ratio;
        if (!groups.has(key)) groups.set(key, new Set());
        groups.get(key).add(JSON.stringify(segments.map(s => s.segment_key)));
      }
      return Array.from(groups, ([label, sets]) => label + " · 实际 " + sets.size + " 套不同组合");
    },
    taskPreviewSegs() {
      if (!this.taskPreviewItem) return [];
      let acc = 0;
      return (this.taskPreviewItem.segments || []).map(s => {
        const estimated = s.timeline_start == null || s.timeline_end == null;
        const cumStart = estimated ? acc : s.timeline_start;
        acc = estimated ? cumStart + Number(s.duration || 0) : s.timeline_end;
        return { ...s, cumStart, cumEnd:acc, estimated };
      });
    },
    scanPct() {
      const j = this.scanJob;
      if (!j || !j.total) return j && j.done ? 100 : 0;
      return Math.min(100, Math.round((j.done / j.total) * 100));
    },
    dialogDepth() {
      return (this.agentOpen ? 1 : 0) + (this.relinkDlg ? 1 : 0) + (this.destination ? 1 : 0) + (this.batchTagOpen ? 1 : 0) + (this.detail ? 1 : 0) + (this.scanDlg ? 1 : 0) + (this.tagMgr.open ? 1 : 0) + (this.musicBatchTagOpen ? 1 : 0) +
        (this.picker.open ? 1 : 0) + (this.ruleDlg ? 1 : 0) + (this.taskLogItem ? 1 : 0) + (this.taskPreviewItem ? 1 : 0) +
        (this.confirmDlg.open ? 1 : 0) + (this.nameDlg.open ? 1 : 0) + (this.shortcutsDlg ? 1 : 0) +
        (this.assetsDlg.open ? 1 : 0) + (this.trimDlg.open ? 1 : 0) +
        (this.resRenameDlg.open ? 1 : 0) + (this.jyPanel ? 1 : 0) + (this.packDrawerOpen ? 1 : 0) +
        (this.musicUpload.open ? 1 : 0) + (this.musicTagsDlg.open ? 1 : 0) +
        (this.musicTrim.open ? 1 : 0) + (this.musicPick.open ? 1 : 0) + (this.clipExport ? 1 : 0);
    },
    /* v4.54：快捷键帮助的分组文案（帮助浮层与文档共用一份口径） */
    shortcutGroups() {
      return [
        { title: "全局", rows: [
          { label: "设置", keys: [this.modKey + ","] },
          { label: "收起或展开筛选栏", keys: [this.isMac ? "⌃⌘S" : "Ctrl+Shift+S"] },
          { label: "移动焦点", keys: ["Tab", "Shift+Tab"] },
          { label: "快捷键说明", keys: ["?"] },
          { label: "关闭 / 取消 / 退出多选", keys: ["Esc"] },
          { label: "确认 / 提交", keys: ["Enter"] },
        ] },
        { title: "素材库", rows: [
          { label: "搜索素材或音乐", keys: [this.modKey + "F", "/"] },
          { label: "导入素材", keys: [this.modKey + "I"] },
          { label: "快速查看 / 返回", keys: ["空格"] },
          { label: "上一条 / 下一条", keys: ["←", "→"] },
          { label: "连续选择", keys: ["Shift", "单击"] },
          { label: "增减选择", keys: [this.isMac ? "⌘" : "Ctrl", "单击"] },
          { label: "全选已加载素材", keys: [this.modKey + "A"] },
          { label: "重命名当前素材", keys: this.isMac ? ["Return", "F2"] : ["F2"] },
          { label: "删除选中", keys: ["Delete"] },
        ] },
        { title: "框架库", rows: [
          { label: "重命名聚焦的框架或槽位", keys: ["F2"] },
          { label: "槽位排序", keys: ["Alt", "↑/↓"] },
          { label: "文件夹 / 标签菜单", keys: ["Shift+F10"] },
        ] },
        { title: "任务后台", rows: [
          { label: "开始出片", keys: [this.modKey + "Enter"] },
        ] },
      ];
    },
    /* v4.44：确认弹窗主按钮文案——带选项行时，勾选后切换为更具体的动作名（删除记录 ↔ 连文件一起删） */
    confirmOkLabel() {
      const d = this.confirmDlg;
      return d.option && d.checked && d.option.okTextOn ? d.option.okTextOn : (d.okText || "确认");
    },
    /* ---- v3.0 外壳：侧栏筛选与统计（素材库 / 框架 / 任务）---- */
    libAllActive() {
      return !this.libOrigin && !this.favorites && this.folder === null && this.tag === null && !this.kind && !this.status && !this.unfiled;
    },
    pageTitle() {
      return { lib: "素材库", fw: "框架库", music: "音乐库", task: "任务后台", vora: "Vora Agent" }[this.nav] || "";
    },
    pageMeta() {
      if (this.nav === "lib") {
        return (this.stats.media + this.stats.clips) + " 个素材 · " + this.stats.media + " 成片 · " + this.stats.clips + " 片段";
      }
      if (this.nav === "fw") {
        return this.fwDetail
          ? this.fwDetail.slots.length + " 槽位 · " + this.fwCandCount + " 候选"
          : this.fwList.length + " 个框架";
      }
      if (this.nav === "music") return this.musicPageMeta;
      return "";
    },
    fwStats() {
      if (!this.fwDetail) return { slots: 0, cands: 0, rules: 0 };
      const slots = this.fwDetail.slots;
      return {
        slots: slots.length,
        cands: this.fwCandCount,
        rules: slots.filter(s => !!s.auto_rule).length,
      };
    },
    taskStats() {
      const s = { pending: 0, running: 0, error: 0, partial: 0, done: 0 };
      for (const t of this.taskList) {
        if (t.status === "pending") s.pending++;
        else if (t.status === "running" || t.status === "cancelling") s.running++;
        else if (t.status === "error" || t.status === "cancelled" || t.status === "interrupted") s.error++;
        else if (t.status === "done") s.done++;
        else if (t.status === "partial") s.partial++;
      }
      return s;
    },
    taskFilteredList() {
      if (this.taskStatusFilter === "all") return this.taskList;
      if (this.taskStatusFilter === "error") return this.taskList.filter(t => t.status === "error" || t.status === "cancelled" || t.status === "interrupted");
      if (this.taskStatusFilter === "running") return this.taskList.filter(t => t.status === "running" || t.status === "cancelling");
      return this.taskList.filter(t => t.status === this.taskStatusFilter);
    },
    /* v4.30：黑卡当前内容 —— 紧凑（数字）/ 展开（状态 + 进度 + 入口）/ 回执（一行结果） */
    bcView() {
      const nav = this.nav;
      const title = nav === "lib" ? "库统计" : nav === "fw" ? "当前框架" : nav === "music" ? "音乐统计" : "任务统计";
      let nums;
      if (nav === "music") {
        nums = [
          { v: this.musicAll.length, label: "曲目" },
          { v: this.musicTotalText, label: "总长" },
          { v: this.musicFavoriteCount, label: "收藏" },
        ];
      } else if (nav === "lib") {
        nums = [
          { v: this.statsView.media, label: "成片" },
          { v: this.statsView.clips, label: "片段" },
          { v: this.statsView.missing, label: "失效" },
        ];
      } else if (nav === "fw") {
        nums = [
          { v: this.fwStats.slots, label: "槽位" },
          { v: this.fwStats.cands, label: "候选" },
          { v: this.fwStats.rules, label: "规则" },
        ];
      } else {
        nums = [
          { v: this.taskStats.running, label: "出片中" },
          { v: this.taskStats.pending, label: "排队" },
          { v: this.taskStats.done, label: "已出片" },
        ];
      }
      if (nav === "lib" && this.importBusy) {
        return {
          title, nums: [], mode: "expand", key: "importing",
          stateText: "正在导入 " + this.importTotal + " 个" + (this.importKind === "clip" ? "片段" : "文件") + "…",
          progress: this.importPercent,
        };
      }
      /* v4.65：出片进度态优先于回执——「出片中的卡不动」，通知改走浮层黑卡（见 bcFloat）。
         导入中进度条同理；两者之外的常驻展开态允许被回执临时覆盖 4s。 */
      if (nav === "task") {
        const run = this.taskList.find(t => t.status === "running");
        if (run) {
          const p = Math.max(0, Math.min(1, Number(run.progress) || 0));
          const total = Math.max(0, Number(run.total) || 0);
          const done = Math.min(total, Math.max(0, Number(run.done ?? run.result_count) || 0));
          const eta = this.bcEta(run, p);
          return {
            title, nums: [], mode: "expand", key: "run:" + run.id,
            stateText: "正在出片" + (total ? " " + done + "/" + total : ""),
            progress: total && Number.isFinite(run.progress) ? Math.round(p * 100) : null,
            subText: "「" + run.name + "」" + (eta ? " · 预计 " + eta : ""),
            linkLabel: "查看队列",
          };
        }
      }
      /* v4.64：临时通知统一进黑卡回执——成功 / 信息 / 失败都在这里，4s 回落。
         v4.65 起优先级：导入中进度条 / 出片进度 > 回执 > 其它常驻展开态。 */
      if (this.bcReceipt && this.bcReceipt.nav === nav) {
        return {
          title, nums, mode: "receipt", key: "receipt:" + this.bcReceipt.kind + ":" + this.bcReceipt.text,
          receiptText: this.bcReceipt.text, kind: this.bcReceipt.kind || "info",
        };
      }
      if (nav === "lib" && this.importError) {
        return {
          title, nums: [], mode: "expand", key: "importErr:" + this.importError.reason,
          stateText: this.importError.title,
          subText: this.importError.reason,
          linkLabel: "关闭",
        };
      }
      const issue = this.pathIssues.find(x => this.stats[x.key]);
      if (nav === "lib" && issue) {
        return {
          title, nums, mode: "expand", key: issue.key,
          stateText: this.stats[issue.key] + " 条素材" + issue.label,
          linkLabel: "查看" + issue.label,
        };
      }
      if (nav === "fw") {
        const slots = this.fwDetail ? this.fwDetail.slots : [];
        const empties = slots.filter(s => !s.candidates.length);
        if (empties.length) {
          const cur = this.fwSlot;
          const ruleText = cur && cur.auto_rule && this.fwRuleDesc ? this.fwRuleDesc : "";
          return {
            title, nums, mode: "expand", key: "gap:" + empties.map(s => s.id).join("-"),
            stateText: empties.length + " 个槽位还没有候选",
            ruleText,
            linkLabel: "去补候选",
          };
        }
      }
      if (nav === "task") {
        const fails = this.taskList.filter(t => t.status === "error" || t.status === "cancelled");
        if (fails.length) {
          const f = fails[fails.length - 1];
          const errs = fails.filter(t => t.status === "error").length;
          return {
            title, nums, mode: "expand", key: "fail",
            stateText: errs ? errs + " 个任务失败" : fails.length + " 个任务已取消",
            subText: "「" + f.name + "」· 原因见任务行",
            linkLabel: "查看失败",
          };
        }
      }
      return { title, nums, mode: "idle", key: "" };
    },
    bcSig() {
      const v = this.bcView;
      return this.nav + "|" + v.mode + "|" + (v.key || "");
    },
    /* v4.64：黑卡被遮挡（弹窗 / 全屏抽屉 / 设置浮层）或筛选栏收起时，同一条通知改浮层黑卡出现。
       v4.65：黑卡正在显示「导入中 / 出片中」进度时也不打断，通知同样走浮层黑卡。 */
    bcCardBusy() {
      return (this.nav === "lib" && this.importBusy) || (this.nav === "task" && this.taskStats.running > 0);
    },
    bcFloat() {
      return !!(this.bcReceipt && (this.dialogDepth > 0 || this.settingsOpen || !this.sideVisible || this.bcCardBusy));
    },
    /* 出片中 / 导入中：黑卡本身要留着显示进度与入口，浮层通知叠在卡上方；其余遮挡场景贴卡原位 */
    bcFloatStack() {
      return !!(this.bcFloat && this.sideVisible && !this.dialogDepth && !this.settingsOpen && this.bcCardBusy);
    },
    bcFloatKind() {
      return (this.bcReceipt && this.bcReceipt.kind) || "info";
    },
  },
  watch: {
    dialogDepth(n, o) {
      if (n > 0) document.body.style.overflow = "hidden";
      if (n > (o || 0)) {
        if (!o) this.focusBack = document.activeElement;
        this.$nextTick(() => this.focusFirstInModal());
      } else if (n === 0) {
        document.body.style.overflow = "";
        const back = this.focusBack;
        this.focusBack = null;
        if (back && back.focus) back.focus();
      }
      if (this.bcFloat) this.$nextTick(() => this.syncBcNoticePos());
    },
    /* v4.2：侧栏选中项变化 → 单条黑条滑过去、到位后再强调 */
    nav() { this.bcClearReceipt(); this.$nextTick(() => { this.updateSideInd(true); this.updateTabInd(true); setTimeout(() => this.updateTabInd(true), 80); }); },
    /* v4.65：浮层黑卡按卡片位置定位（出片中叠在卡上方） */
    bcFloat(nv) { if (nv) this.$nextTick(() => this.syncBcNoticePos()); },
    bcCardBusy(nv) { if (this.bcFloat) this.$nextTick(() => this.syncBcNoticePos()); },
    /* v4.30：黑卡内容状态变化 → 量旧高、渲染后量新高、弹簧过渡；切页/首屏直接落位 */
    bcSig(nv, ov) {
      if (!ov || nv === ov) return;
      const el = this.$refs.bc;
      const oldH = el ? el.getBoundingClientRect().height : 0;
      const navChanged = this._bcLastNav !== this.nav;
      this._bcLastNav = this.nav;
      if (navChanged) this._bcSkipAnimUntil = Date.now() + 900;
      const reduce = this.reduceMotion
        || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)
        || document.documentElement.getAttribute("data-motion") === "reduce";
      this.$nextTick(() => this.bcMorph(oldH, reduce || navChanged || Date.now() < this._bcSkipAnimUntil));
    },
    folder() { this.$nextTick(() => this.updateSideInd()); },
    tag() { this.$nextTick(() => this.updateSideInd()); },
    unfiled() { this.$nextTick(() => this.updateSideInd()); },
    kind() { this.$nextTick(() => this.updateSideInd()); },
    status() { this.$nextTick(() => this.updateSideInd()); },
    fwCurrentId() { this.$nextTick(() => this.updateSideInd()); },
    fwSlotId(id) { if (this.picker.open && id !== this.picker.sid) this.closePicker(); this.$nextTick(() => this.updateSideInd()); },
    taskStatusFilter() { this.$nextTick(() => this.updateSideInd()); },
    musicTag() { this.$nextTick(() => this.updateSideInd()); },
    musicFavoriteOnly() { this.$nextTick(() => this.updateSideInd()); },

    taskSelectionKey() { this.namePicker = null; this.ensureFwDetails(); },
    taskNameRules: { deep: true, handler() { this.refreshNamePreview(); } },
    taskPlan() { if (this.nameRuleRows.length || this.packScope) this.refreshNamePreview(); },
    taskPlanBaseKey() { this.planApprovals = {}; },
    taskPlanKey() { this.requestPlan(); },
    taskTab() {
      if (this.taskTab !== "create") this.taskReplay = null;
      this.$nextTick(() => {
        this.updateSideInd();
        this.updateTabInd(true);
        if (this.$refs.taskBody) this.$refs.taskBody.scrollTop = 0;
      });
      if (this.taskTab !== "create") this.taskLoadResults();
      if (this.taskTab !== "r" && this.resSelMode) this.exitResSelectMode();
    },
  },
  mounted() {
    this.initSettings();
    this.initNavPill();
    /* v4.30：首屏黑卡直接落位不播形变；之后按内容状态过渡 */
    this._bcLastNav = this.nav;
    this._bcSkipAnimUntil = Date.now() + 1500;
    this.initSegs();
    document.addEventListener("click", this.onDocClick);
    document.addEventListener("keydown", this.onDocKeydown);
    /* v0.9.2 Margin 授权：先过门禁（已授权 / 试用才加载主界面数据；未授权停在激活页） */
    this.initLicense();
    /* v0.9.5 W1：首次启动引导（只在桌面壳首次显示） */
    this.initOnboarding();
    this.api("/api/version").then(info => {
      if (info?.version) this.upd.current = info.version;
      if (info?.build_id) this.upd.buildId = info.build_id;
      if (!this.upd.platform) this.upd.platform = window.WAMX_Update.platform(info?.platform);
    }).catch(() => {});
    window.WAMX_Update.schedule(() => this.checkUpdate(false));
    /* v4.34：滚动 / 缩放时行菜单不能悬空 */
    const closeFloating = () => {
      this.closeRowMenu(false);
      this.closeMusicRowMenu(false);
      this.musicTagMenuOpen = false;
      this.musicSortMenuOpen = false;
    };
    window.addEventListener("scroll", closeFloating, true);
    window.addEventListener("resize", closeFloating);
  },
  methods: {
    async api(path, opts = {}) {
      const resp = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...opts,
        body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body,
      });
      if (!resp.ok) {
        let msg = resp.statusText;
        try { msg = (await resp.json()).detail || msg; } catch (e) {}
        throw Object.assign(new Error(msg), { status: resp.status });
      }
      return (await resp.json()).data;
    },
    /* ── v0.9.5 W1：首次启动引导 ── */
    isDesktopShell() {
      try { return document.documentElement.getAttribute("data-shell") === "tauri"; } catch (e) { return false; }
    },
    initOnboarding() {
      /* 只在真桌面客户端首次启动显示（data-shell=tauri 且 Tauri IPC 存在）；
         浏览器/开发态、以及 ?shell=tauri 的页面验收模拟都不弹（避免干扰开发与 UI 验收）。 */
      if (!this.isDesktopShell()) return;
      if (!window.__TAURI__ || !window.__TAURI__.core) return;
      let seen = "";
      try { seen = localStorage.getItem("wamx-onboarded-v1") || ""; } catch (e) {}
      if (!seen) this.onboard.open = true;
    },
    closeOnboarding() {
      this.onboard.open = false;
      try { localStorage.setItem("wamx-onboarded-v1", "1"); } catch (e) {}
    },
    /* ── v0.9.5 更新：强制/可选入口 + 应用内自更新流程 ── */
    updInvoke() {
      const t = window.__TAURI__;
      if (t && t.core && typeof t.core.invoke === "function") return t.core.invoke.bind(t.core);
      return null;
    },
    updSizeText(bytes) {
      const n = Number(bytes || 0);
      if (!n) return "";
      const mb = n / 1024 / 1024;
      return (mb >= 100 ? Math.round(mb) : Math.round(mb * 10) / 10) + " MB";
    },
    updMetaText() {
      const u = this.upd;
      const total = u.total > 0 ? u.total : u.downloaded;
      const parts = [];
      if (total > 0) parts.push((this.updSizeText(u.downloaded) || "0 MB") + " / " + this.updSizeText(total));
      if (u.speed > 0) parts.push((Math.round(u.speed / 1024 / 100) / 10) + " MB/s");
      return parts.join(" · ");
    },
    openUpdate() {
      if (this.updateLocked || this.license.activating) return;
      this.$refs.detailVideo?.pause();
      this.moreOpen = false;
      this.settingsOpen = false;
      this.upd.open = true;
      this.upd.title = "正在检查更新";
      this.upd.state = "checking";
      this.upd.error = "";
      this.upd.linkError = "";
      this.$nextTick(() => this.$refs.updateCard?.focus());
      this.checkUpdate(true);
    },
    async checkUpdate(manual) {
      const d = await window.WAMX_Update.check(manual);
      if (!d) return; // 此前的请求已被主动刷新取代
      const u = this.upd;
      if (d.current) u.current = d.current;
      if (d.platform) u.platform = window.WAMX_Update.platform(d.platform);
      if (d.status !== "update_available") {
        if (d.status === "up_to_date") u.available = false;
        if (!manual || !u.open) return;
        const titles = {
          up_to_date: "已是最新版本", offline: "无法连接更新服务",
          disabled: "更新检查未启用", error: "无法检查更新",
        };
        u.state = d.status === "up_to_date" ? "current" : d.status;
        u.title = titles[d.status] || titles.error;
        u.error = d.status === "offline" ? "请检查网络连接，然后重新检查更新。" : d.reason || "";
        return;
      }
      Object.assign(u, {
        available: true, state: "available", version: d.latest, notes: d.notes || "",
        url: d.download_url, mandatory: d.mandatory === true, canSelf: d.can_self_update === true,
        total: Number(d.program_size || 0), path: "", error: "", linkError: "",
      });
      u.title = this.updateAvailableTitle;
      u.ctaText = u.canSelf
        ? "立即更新" + (u.total ? "（约 " + this.updSizeText(u.total) + "）" : "")
        : (u.mandatory ? "去下载" : "打开下载页 ↗");
      // 仅强制更新可打断当前操作。可选更新在用户忙时保留入口标记。
      if (u.mandatory || (!manual && d.prompt && this.license.ready && !this.license.gate && !this.license.overlay &&
          !this.dialogDepth && !this.settingsOpen && !this.onboard.open)) {
        this.$refs.detailVideo?.pause();
        u.open = true;
        this.$nextTick(() => this.$refs.updateCard?.focus());
      }
    },
    closeUpdate() {
      if (this.updateLocked) return;
      this.upd.open = false;
      this.$nextTick(() => this.$refs.updateEntry?.focus());
    },
    skipOptionalUpdate() {
      window.WAMX_Update.skip(this.upd.version);
      this.closeUpdate();
    },
    // 重启会停止本地服务。下载前和交给安装程序前都查询整个队列，含排队和正在取消的任务。
    async canRestartForUpdate() {
      let message;
      try {
        const summary = await this.api("/api/tasks/summary");
        if (!Number.isInteger(summary?.running)) throw new Error();
        if (summary.running > 0 || this.taskStarting) {
          message = "仍有出片任务未结束。请等队列处理完毕后再更新，以免重启中断出片。";
        } else if (this.importBusy || this.scanBusy || this.scanJob.running || this.musicUpload.busy) {
          message = "正在导入或扫描文件，请完成后再更新。";
        } else return true;
      } catch {
        message = "暂时无法确认出片队列状态，请稍后再试。";
      }
      Object.assign(this.upd, {
        state: "available", applying: false, title: this.updateAvailableTitle, error: message,
      });
      return false;
    },
    /* 强制更新阻塞层/可选浮层：点「立即更新」；不支持自更新的平台回退「打开下载页」 */
    async startUpdate() {
      if (this.upd.state !== "available" && this.upd.state !== "failed") return;
      this.upd.linkError = "";
      if (!this.upd.canSelf) { this.openUpdateDownload(); return; }
      this.stopUpdatePoll();
      this.upd.state = "preparing";
      this.upd.error = "";
      if (!await this.canRestartForUpdate()) return;
      this.upd.state = "downloading";
      this.upd.title = "正在下载更新 v" + String(this.upd.version || "");
      this.upd.percent = 0;
      this.upd.downloaded = 0;
      this.upd.speed = 0;
      this.upd.error = "";
      this.upd.applying = false;
      this.upd.metaText = this.updMetaText();
      this.refreshUpdateStatus(true);
    },
    async refreshUpdateStatus(start = false) {
      // 串行轮询，避免网络较慢时多个 ready 结果触发重复安装。
      try {
        const d = start ? await this.api("/api/update/download", {method: "POST"})
          : await this.api("/api/update/download/status");
        this.applyDownloadState(d || {});
        if (!this.upd.applying && ["downloading", "verifying"].includes(this.upd.state)) {
          this.upd.pollTimer = setTimeout(() => this.refreshUpdateStatus(), 700);
        }
      } catch (e) {
        this.updateFailed((start ? "下载启动失败：" : "读取下载进度失败：") + (e.message || e));
      }
    },
    stopUpdatePoll() {
      clearTimeout(this.upd.pollTimer);
      this.upd.pollTimer = null;
    },
    applyDownloadState(d) {
      const status = String(d.status || "idle");
      this.upd.downloaded = Number(d.downloaded || 0);
      this.upd.total = Number(d.total || 0) || this.upd.total;
      this.upd.percent = Math.max(0, Math.min(100, Number(d.percent || 0)));
      this.upd.speed = Number(d.speed || 0);
      this.upd.path = String(d.path || this.upd.path || "");
      this.upd.metaText = this.updMetaText();
      if (status === "downloading" || status === "verifying") {
        this.upd.state = status;
        this.upd.title = status === "verifying"
          ? "正在校验更新包"
          : ("正在下载更新 v" + String(this.upd.version || ""));
        return;
      }
      if (status === "ready") {
        if (this.upd.applying) {
          this.upd.state = "installing";
          this.upd.title = "正在安装 v" + String(this.upd.version || "");
          return;
        }
        this.upd.percent = 100;
        this.upd.state = "verifying";
        this.stopUpdatePoll();
        this.applyReadyUpdate(d);
        return;
      }
      if (status === "error") {
        this.updateFailed(String(d.error || "下载失败"));
        return;
      }
      this.updateFailed(status === "cancelled" ? "下载已取消。" : "没有获取到下载进度，请重试。");
    },
    async applyReadyUpdate(d) {
      const invoke = this.updInvoke();
      if (!invoke) { this.updateFailed("当前环境不支持应用内更新，请使用下载页"); return; }
      this.upd.applying = true;
      if (!await this.canRestartForUpdate()) return;
      invoke("apply_update", {
        zipPath: String((d && d.path) || this.upd.path || ""),
        version: String((d && d.version) || this.upd.version || ""),
      })
        .then(() => {
          this.upd.state = "installing";
          this.upd.title = "正在安装 v" + String(this.upd.version || "");
          setTimeout(() => {
            const again = this.updInvoke();
            if (again) { try { again("quit_app"); } catch (e) {} }
          }, 900);
        })
        .catch((e) => this.updateFailed("安装启动失败：" + (e && e.message ? e.message : e)));
    },
    updateFailed(msg) {
      this.stopUpdatePoll();
      this.upd.applying = false;
      this.upd.state = "failed";
      this.upd.title = "更新没有完成";
      this.upd.error = String(msg || "更新失败，请重试");
    },
    async openUpdateDownload() {
      const u = this.upd;
      const invoke = this.updInvoke();
      if (!invoke || !u.url) return;
      u.linkError = "";
      try {
        const action = await invoke("show_update_dialog", {
          version: u.version, current: u.current, notes: u.notes, url: u.url,
          mandatory: u.mandatory,
        });
        if (action === "download" && u.state === "available") {
          u.state = "manual";
          u.title = "已打开下载页";
        }
      } catch (e) {
        u.linkError = "无法打开下载页，请检查默认浏览器后重试。";
      }
    },
    /* ── v0.9.2 Margin 授权：启动门禁 / 激活 ── */
    async initLicense() {
      const L = window.WAMX_License;
      if (!L) { this.license.ready = true; this.beginApp(); return; }
      const bridge = L.bridge();
      this.license.preview = bridge.mode === "dev";
      let meta = null;
      try { meta = await bridge.meta(); } catch (e) {}
      this.license.meta = meta || { device_name: "", trial_days: 1, last_code: null, checks_online: false };
      let status = null;
      /* 超过 0.4 秒还没结果 → 开屏文案改成「正在校验授权…」（壳侧单次联网最多 10 秒超时） */
      const slow = setTimeout(() => {
        const el = document.querySelector(".splash-status");
        if (el) el.textContent = "正在校验授权…";
      }, 400);
      try {
        status = await bridge.status();
      } catch (e) {
        status = { status: "unlicensed", reason: "unavailable", detail: String(e || "授权校验失败") };
      } finally {
        clearTimeout(slow);
      }
      this.license.ready = true;
      if (status && status.status === "trial") {
        this.license.status = "trial";
        this.license.endsAt = Number(status.ends_at) || 0;
        this.startTrialTimer();
        this.beginApp();
      } else if (status && status.status === "licensed") {
        this.setEntitlement(status);
        this.license.status = "licensed";
        this.beginApp();
      } else {
        this.license.status = "unlicensed";
        this.license.reason = (status && status.reason) || "unavailable";
        this.license.detail = (status && status.detail) || "";
        this.license.gate = true;
        /* 门禁已出，让开屏退场（主界面不加载） */
        if (window.WAMX_Splash) window.WAMX_Splash.appReady();
      }
    },
    beginApp() {
      if (this._booted) return;
      this._booted = true;
      window.addEventListener("focus", this.schedulePathCheck);
      document.addEventListener("visibilitychange", this.schedulePathCheck);
      this.checkLibraryPaths();
      this.api("/api/scan/status").then(st => {
        if (st && st.running) { this.scanJob = Object.assign({}, this.scanJob, st); this.startScanPoll(); }
      }).catch(() => {});
      /* 首屏数据就位 → 通知启动动画可以退场（splash.js 还要等最短展示 + /api/health） */
      Promise.allSettled([this.loadStats(), this.loadFolders(), this.loadTags(), this.loadMusicTags(), this.loadMedia(), this.loadOutputSettings(), this.loadAssets()])
        .finally(() => this.$nextTick(() => { if (window.WAMX_Splash) window.WAMX_Splash.appReady(); this.updateSideInd(true); this.observeNewCards(); this.updateTabInd(true); setTimeout(() => this.updateTabInd(true), 60); }));
    },
    setEntitlement(payload) {
      this.license.activatedSeats = Number(payload.seats) || 0;
      this.license.offlineEndText = payload.offline_until
        ? window.WAMX_License.formatEndTime(payload.offline_until) : "";
    },
    onLicenseActivated(payload) {
      this.setEntitlement(payload);
      this.stopTrialTimer();
      /* 激活成功页展示约 1 秒后进主界面 / 收起试用浮层（正在编辑的内容不受影响） */
      setTimeout(() => {
        this.license.status = "licensed";
        this.license.gate = false;
        this.license.overlay = false;
        this.license.trial = null;
        this.license.reason = "";
        this.license.detail = "";
        if (!this._booted) this.beginApp();
      }, 1000);
    },
    /* ── v0.9.2 Margin 授权：试用提示（每 30 秒刷新；运行中到期只改提示，不打断）── */
    startTrialTimer() {
      this.updateTrialLeft();
      this.stopTrialTimer();
      this._trialTimer = setInterval(() => this.updateTrialLeft(), 30000);
    },
    stopTrialTimer() {
      if (this._trialTimer) { clearInterval(this._trialTimer); this._trialTimer = null; }
    },
    updateTrialLeft() {
      if (this.license.status !== "trial" || !this.license.endsAt) return;
      const L = window.WAMX_License;
      if (!L) return;
      const days = Number((this.license.meta && this.license.meta.trial_days) || 1);
      this.license.trial = L.trialLeft(Math.floor(Date.now() / 1000), this.license.endsAt, days);
    },
    openLicenseOverlay() {
      if (this.license.gate || this.license.overlay || this.upd.open) return;
      this.$refs.detailVideo?.pause();
      /* 打开浮层：收起其它浮层，把试用状态带进同一张激活页（不另画一套） */
      this.moreOpen = false;
      this.closeRowMenu(false);
      this.closeMusicRowMenu(false);
      this.musicTagMenuOpen = false;
      this.musicSortMenuOpen = false;
      if (this.settingsOpen) this.closeSettings();
      this.license.overlay = true;
      this.license.activating = false;
    },
    closeLicenseOverlay() {
      if (this.license.activating) return;   /* 激活进行中不能关 */
      this.license.overlay = false;
      this.$nextTick(() => this.$refs.licenseEntry?.focus());
    },
    onLicenseBusy(busy) {
      this.license.activating = !!busy;
    },
    toggleSide() {
      if (this.nav === "vora") return;
      this.sideOpen = !this.sideOpen;
      this.moreOpen = false;
      try { localStorage.setItem("wamx-side", this.sideOpen ? "open" : "collapsed"); } catch (e) {}
      const m = this.$refs.mainCol;
      if (m) {
        m.classList.remove("swap"); void m.offsetWidth; m.classList.add("swap");
        setTimeout(() => m.classList.remove("swap"), 360);
      }
      if (!this.sideOpen) {
        const t = this.$refs.mainCol?.querySelector('.page[data-page="' + this.nav + '"] .panel-toggle');
        if (t) t.focus();
      } else {
        this.updateSideInd(true);
      }
    },
    setPage(p) {
      if (p === this.nav) return;
      if (this.nav === "music") { this.stopAudition(); this.exitMusicSelMode(); }
      this.nav = p;
      this.moreOpen = false;
      this.closeRowMenu(false);
      this.closeMusicRowMenu(false);
      this.musicTagMenuOpen = false;
      this.musicSortMenuOpen = false;
      this.$nextTick(() => this.moveNavPill());
      if (p === "lib") this.loadStats();
      if (p === "fw") this.fwLoad();
      if (p === "music") this.loadMusic();
      if (p === "task") this.taskOpen();
      else this.taskStopPoll();
    },

    /* ── v4.1 导航：滑动胶囊 / 底部停靠 / dock 悬停 ── */
    initNavPill() {
      this.$nextTick(() => {
        const pill = this.$refs.navPill;
        if (!pill) return;
        const i = ["lib", "fw", "music", "task", "vora"].indexOf(this.nav);
        pill.style.transform = "translateY(" + (Math.max(0, i) * 44) + "px)";
      });
    },
    moveNavPill() {
      const pill = this.$refs.navPill;
      if (!pill) return;
      const i = ["lib", "fw", "music", "task", "vora"].indexOf(this.nav);
      const toY = Math.max(0, i) * 44;
      let fromY = toY;
      try { fromY = new DOMMatrixReadOnly(getComputedStyle(pill).transform).m42; } catch (e) {}
      if (Math.abs(toY - fromY) < 0.5) { pill.style.transform = "translateY(" + toY + "px)"; return; }
      const reduce = this.reduceMotion || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
      if (reduce) { pill.style.transform = "translateY(" + toY + "px)"; return; }
      const d = toY - fromY;
      const stretch = 1 + Math.min(.32, Math.abs(d) / 180);
      const anim = pill.animate([
        { transform: "translateY(" + fromY + "px) scale(1,1)" },
        { transform: "translateY(" + (fromY + d * .42) + "px) scale(" + (1 - (stretch - 1) * .35) + "," + stretch + ")", offset: .42 },
        { transform: "translateY(" + toY + "px) scale(1,1.07)", offset: .76 },
        { transform: "translateY(" + toY + "px) scale(1,.965)", offset: .9 },
        { transform: "translateY(" + toY + "px) scale(1,1)" }
      ], { duration: 380, easing: "linear", fill: "both" });
      anim.onfinish = () => { pill.style.transform = "translateY(" + toY + "px)"; try { anim.cancel(); } catch (e) {} };
    },
    setDock(on) {
      this.dockMode = !!on;
      this.moreOpen = false;
      this.dockHoverIdx = -1; this.dockTip = "";
      try { localStorage.setItem("wamx-nav", on ? "dock" : "rail"); } catch (e) {}
      const m = this.$refs.mainCol;
      if (m) {
        m.classList.remove("swap"); void m.offsetWidth; m.classList.add("swap");
        setTimeout(() => m.classList.remove("swap"), 360);
      }
      this.$nextTick(() => {
        const target = on ? document.querySelector(".dock-item.active") : document.querySelector(".rail-nav .rail-btn.active");
        if (target) target.focus();
        this.updateSideInd(true);
      });
    },
    dockEnter(i, name, e) {
      const el = e && e.currentTarget;
      this.dockHoverIdx = i;
      this.dockTip = name;
      this.$nextTick(() => {
        const dock = document.querySelector(".dock");
        if (!dock || !el) return;
        const dr = dock.getBoundingClientRect(), er = el.getBoundingClientRect();
        this.dockTipX = (er.left + er.width / 2) - dr.left;
      });
    },
    dockLeave() { this.dockHoverIdx = -1; this.dockTip = ""; },
    /* v4.2：单条滑动黑条 + 到位后强调 */
    updateSideInd(instant) {
      this.$nextTick(() => {
        const scroll = this.$refs.sideScroll;
        const ind = this.$refs.sideInd;
        if (!scroll || !ind) return;
        const els = scroll.querySelectorAll(".side-item.active, .side-item.selected");
        const el = els.length ? els[els.length - 1] : null;
        if (!el) { ind.style.opacity = "0"; return; }
        ind.style.opacity = "1";
        const stretch = 26, base = 22;
        if (instant) ind.style.transition = "none";
        ind.style.top = (el.offsetTop + (el.offsetHeight - stretch) / 2) + "px";
        ind.style.height = stretch + "px";
        if (instant) { void ind.offsetWidth; ind.style.transition = ""; }
        clearTimeout(this.sideIndTimer);
        this.sideIndTimer = setTimeout(() => {
          ind.style.top = (el.offsetTop + (el.offsetHeight - base) / 2) + "px";
          ind.style.height = base + "px";
        }, instant ? 0 : 240);
        scroll.querySelectorAll(".side-item.lit").forEach(x => x.classList.remove("lit"));
        clearTimeout(this.sideLitTimer);
        const reduce = this.reduceMotion || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
        if (instant) el.classList.add("lit");
        else {
          this.sideLitTimer = setTimeout(() => { el.classList.add("lit"); }, reduce ? 0 : 300);
        }
      });
    },
    openSharedFrom(srcEl, panelSel, mediaSel) {
      if (!srcEl) return;
      const reduce = this.reduceMotion || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
      const src = srcEl.getBoundingClientRect();
      const thumbEl = srcEl.querySelector(".thumb, .cv, .r-thumb") || srcEl;
      const thumb = thumbEl.getBoundingClientRect();
      const img = srcEl.querySelector("img");
      this._sharedSrc = srcEl;
      this.$nextTick(() => {
        const panel = document.querySelector(panelSel);
        if (!panel) return;
        const pr = panel.getBoundingClientRect();
        const media = mediaSel ? document.querySelector(mediaSel) : null;
        const mr = media ? media.getBoundingClientRect() : pr;
        const dur = reduce ? 0 : 420, ease = "cubic-bezier(.22,1,.36,1)";
        const gCard = document.createElement("div"); gCard.className = "shared shared-card";
        gCard.style.left = src.left + "px"; gCard.style.top = src.top + "px"; gCard.style.width = src.width + "px"; gCard.style.height = src.height + "px";
        const gThumb = document.createElement("div"); gThumb.className = "shared shared-thumb";
        gThumb.style.left = thumb.left + "px"; gThumb.style.top = thumb.top + "px"; gThumb.style.width = thumb.width + "px"; gThumb.style.height = thumb.height + "px";
        if (img) { const im = document.createElement("img"); im.src = img.currentSrc; gThumb.appendChild(im); }
        document.body.appendChild(gCard); document.body.appendChild(gThumb);
        this._shared = [gCard, gThumb];
        gCard.animate([
          { left: src.left + "px", top: src.top + "px", width: src.width + "px", height: src.height + "px", borderRadius: "16px", opacity: 1 },
          { left: pr.left + "px", top: pr.top + "px", width: pr.width + "px", height: pr.height + "px", borderRadius: "24px", opacity: 0 }
        ], { duration: dur, easing: ease, fill: "both" });
        gThumb.animate([
          { left: thumb.left + "px", top: thumb.top + "px", width: thumb.width + "px", height: thumb.height + "px", borderRadius: "16px", opacity: 1 },
          { left: mr.left + "px", top: mr.top + "px", width: mr.width + "px", height: mr.height + "px", borderRadius: media ? "0" : "24px", opacity: 1 }
        ], { duration: dur, easing: ease, fill: "both" });
        setTimeout(() => this.removeShared(), dur + 40);
      });
    },
    closeSharedTo() {
      const srcEl = this._sharedSrc;
      this._sharedSrc = null;
      if (!srcEl) return;
      const panel = document.querySelector(".modal .modal-box");
      if (!panel) return;
      const media = document.querySelector(".modal .video-area") || document.querySelector(".modal .video-box");
      const reduce = this.reduceMotion || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
      const src = srcEl.getBoundingClientRect();
      const thumbEl = srcEl.querySelector(".thumb, .cv, .r-thumb") || srcEl;
      const thumb = thumbEl.getBoundingClientRect();
      const img = srcEl.querySelector("img");
      const pr = panel.getBoundingClientRect();
      const mr = media ? media.getBoundingClientRect() : pr;
      const dur = reduce ? 0 : 420, ease = "cubic-bezier(.22,1,.36,1)";
      const gCard = document.createElement("div"); gCard.className = "shared shared-card";
      gCard.style.left = pr.left + "px"; gCard.style.top = pr.top + "px"; gCard.style.width = pr.width + "px"; gCard.style.height = pr.height + "px";
      const gThumb = document.createElement("div"); gThumb.className = "shared shared-thumb";
      gThumb.style.left = mr.left + "px"; gThumb.style.top = mr.top + "px"; gThumb.style.width = mr.width + "px"; gThumb.style.height = mr.height + "px";
      if (img) { const im = document.createElement("img"); im.src = img.currentSrc; gThumb.appendChild(im); }
      document.body.appendChild(gCard); document.body.appendChild(gThumb);
      this._shared = [gCard, gThumb];
      gCard.animate([
        { left: pr.left + "px", top: pr.top + "px", width: pr.width + "px", height: pr.height + "px", borderRadius: "24px", opacity: 0 },
        { left: src.left + "px", top: src.top + "px", width: src.width + "px", height: src.height + "px", borderRadius: "16px", opacity: 1 }
      ], { duration: dur, easing: ease, fill: "both" });
      gThumb.animate([
        { left: mr.left + "px", top: mr.top + "px", width: mr.width + "px", height: mr.height + "px", borderRadius: media ? "0" : "24px", opacity: 1 },
        { left: thumb.left + "px", top: thumb.top + "px", width: thumb.width + "px", height: thumb.height + "px", borderRadius: "16px", opacity: 1 }
      ], { duration: dur, easing: ease, fill: "both" });
      setTimeout(() => this.removeShared(), dur + 40);
    },
    closePicker() {
      if (this.pickerBusy) return;
      this.picker = {open:false, items:[], selected:[]};
    },
    closeTaskPreview() { this.closeSharedTo(); this.taskPreviewItem = null; },
    updateTabInd(instant) {
      this.$nextTick(() => {
        const tabs = this.$refs.tabsEl || document.querySelector(".page[data-page=task] .tabs");
        const ind = this.$refs.tabInd;
        if (!tabs || !ind) return;
        const on = tabs.querySelector(".tab.on");
        if (!on) return;
        const w = on.offsetWidth, x = on.offsetLeft;
        const stretch = 8;   // 与筛选栏黑条一样：移动中沿方向拉长
        const reduce = this.reduceMotion || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
        const instantNow = !!instant || reduce;
        if (instantNow) ind.style.transition = "none";
        ind.style.width = (w + stretch) + "px";
        ind.style.transform = "translateX(" + (x - stretch / 2) + "px)";
        if (instantNow) { void ind.offsetWidth; ind.style.transition = ""; }
        clearTimeout(this._tabIndT);
        this._tabIndT = setTimeout(() => {
          ind.style.width = w + "px";
          ind.style.transform = "translateX(" + x + "px)";
        }, instantNow ? 0 : 240);
        // 到位后再强调：旧 tab 立即退，新 tab 300ms 后才变黑
        tabs.querySelectorAll(".tab.lit").forEach(el => el.classList.remove("lit"));
        clearTimeout(this._tabLitT);
        if (instantNow) on.classList.add("lit");
        else this._tabLitT = setTimeout(() => on.classList.add("lit"), 300);
      });
    },
    /* ---------- v4.15 素材库多选 / 重命名 / 批量 ---------- */
    async patchMedia(id, body) { return this.api('/api/media/' + id, { method: 'PATCH', body }); },
    startRename(m) {
      this.renamingId = m.id;
      this.renameValue = m.name;
      this.$nextTick(() => {
        const el = document.querySelector('.card[data-id="' + m.id + '"] .rename-inline');
        if (el) { el.focus(); el.select(); }
      });
    },
    cancelRename() { this.renamingId = null; this.renameValue = ''; },
    async commitRename(m) {
      if (this.renamingId !== m.id) return;
      const v = (this.renameValue || '').trim();
      this.renamingId = null;
      if (!v || v === m.name) { this.renameValue = ''; return; }   // 空名/未改动：恢复原名，不发请求
      try {
        const d = await this.patchMedia(m.id, { name: v });
        m.name = d.name;
        if (this.q || this.libSort === "name") this.loadMedia();
        this.showToast('已重命名为「' + v + '」（仅软件内）', 'ok');
      } catch (e) { this.showToast(this.errText(e), 'err'); }
      this.renameValue = '';
    },
    beginDetailRename() { this.detailRenameValue = this.detail.name; this.detailRename = true; this.$nextTick(() => this.$refs.reviewName?.select()); },
    async commitDetailRename() {
      const m = this.detail;
      if (!m || !this.detailRename) return;
      const name = this.detailRenameValue.trim();
      this.detailRename = false;
      if (!name || name === m.name) return;
      await this.updateReviewed(m, { name });
    },
    async batchPatch(bodyFn, okText) {
      const items = this.selectedItems();
      if (!items.length) return;
      try {
        await Promise.all(items.map(m => this.patchMedia(m.id, bodyFn(m))));
        this.showToast(okText.replace('{n}', items.length));
        await Promise.all([this.loadMedia(), this.loadStats()]);
      } catch (e) { this.showToast(this.errText(e), 'err'); }
    },
    async openBatchRename() {
      const name = await this.askName({ title: '批量重命名', label: '新名称（自动加 _01、_02…；输入“原名称”则保留原名）', placeholder: '例如：618 素材', okText: '应用' });
      if (!name) return;
      const items = this.selectedItems();
      const pad = Math.max(2, String(items.length).length);
      await Promise.all(items.map((m, i) => this.patchMedia(m.id, { name: name === '原名称' ? (m.name + '_' + String(i + 1).padStart(pad, '0')) : (name + '_' + String(i + 1).padStart(pad, '0')) })));
      this.showToast('已批量重命名 ' + items.length + ' 个（仅软件内）', 'ok');
      await this.loadMedia(); this.selectedIds = [];
    },
    async openBatchRate() {
      const v = await this.askName({ title: '批量评分', label: '输入 0–5 星（0 为取消评分）', placeholder: '0–5', okText: '应用' });
      if (v === null || v === '') return;
      const n = Math.max(0, Math.min(5, parseInt(v, 10) || 0));
      await this.batchPatch(() => ({ rating: n }), '已为 {n} 个素材评分 ' + n + ' 星');
    },
    async openBatchTag() {
      if (!this.selectedIds.length) return;
      if (!this.tags.length) { try { await this.loadTags(); } catch (e) {} }
      this.batchTagSel = [];
      this.batchTagNew = '';
      this.batchTagOpen = true;
    },
    toggleBatchTag(name) {
      this.batchTagSel = this.batchTagSel.includes(name) ? this.batchTagSel.filter(n => n !== name) : [...this.batchTagSel, name];
    },
    async addBatchTag() {
      const name = this.batchTagNew.trim();
      if (!name) return;
      if (!this.tags.some(t => t.name === name)) {
        try { await this.api('/api/tags', { method: 'POST', body: { name } }); await this.loadTags(); }
        catch (e) { if (!this.tags.some(t => t.name === name)) { this.showToast(this.errText(e), 'err'); return; } }
      }
      if (!this.batchTagSel.includes(name)) this.batchTagSel = [...this.batchTagSel, name];
      this.batchTagNew = '';
    },
    async applyBatchTag() {
      const items = this.selectedItems();
      if (!this.batchTagSel.length) { this.showToast('先勾选或添加至少一个标签', 'info'); return; }
      try {
        await Promise.all(items.map(m => {
          const names = (m.tags || []).map(t => t.name);
          return this.patchMedia(m.id, { tags: Array.from(new Set([...names, ...this.batchTagSel])) });
        }));
        this.showToast('已为 ' + items.length + ' 个素材打上标签：' + this.batchTagSel.join('、'), 'ok');
        this.batchTagOpen = false;
        await Promise.all([this.loadMedia(), this.loadStats(), this.loadTags()]);
      } catch (e) { this.showToast(this.errText(e), 'err'); }
    },
    async batchCopyPaths() {
      const items = this.selectedItems();
      try { await navigator.clipboard.writeText(items.map(m => m.abs_path || '').join('\n')); this.showToast('已复制 ' + items.length + ' 条路径', 'ok'); }
      catch (e) { this.showToast('浏览器不允许写剪贴板', 'err'); }
    },
    async batchReveal() {
      const items = this.selectedItems();
      if (items.length !== 1) return;
      try { await this.api('/api/media/' + items[0].id + '/reveal', { method: 'POST' }); }
      catch (e) { this.showToast(this.errText(e), 'err'); }
    },
    batchRemove() { return this.removeSelection(false); },
    batchDelete() { return this.removeSelection(true); },
    async removeSelection(offerDelete, ids = [...this.selectedIds]) {
      if (!ids.length) return;
      try {
        const url = "/api/media/removal";
        const d = await this.api(url, {method:"POST",body:{ids}});
        if (d.dependents) {
          await this.askConfirm({title:"原片仍被引用", msg:"所选原片还有 " + d.dependents +
            " 个引用片段。请在素材来源中筛选「手动裁剪」，逐条导出或移出片段后再操作。", okText:"知道了"});
          return;
        }
        const linked = d.bindings.map(b => this.esc(b.framework+" / "+b.slot+" · "+this.groupText(b.letter)+" #"+b.id));
        const msg = "将移出 " + d.sources + " 个文件记录和 " + d.references + " 个引用片段。"+
          (d.children.length ? "还将移出 "+d.children.length+" 个未使用的自动拆条子片。" : "")+
          (linked.length ? "同时移除 "+linked.length+" 条候选（"+linked.join("、")+"）。" : "");
        let remove_file = false;
        if (offerDelete && !d.references) {
          const r = await this.askConfirmWithOption({
            type:"danger", title:"删除 " + ids.length + " 个素材", msg:msg+"硬盘文件默认保留。",
            okText:"删除记录", option:{label:"同时删除硬盘文件（不可撤销）",default:false,okTextOn:"连文件一起删"},
          });
          if (!r.ok) return;
          remove_file = r.checked;
        } else if (!await this.askConfirm({title:"移出资源库",msg:msg+"保留所有硬盘文件。",okText:"移除"})) return;
        await this.api(url, {method:"POST",body:{ids,token:d.token,remove_file}});
        this.showToast("已移出 "+ids.length+" 项"+(remove_file ? "（含文件）" : "（保留文件）"),"ok");
        await Promise.all([this.loadMedia(),this.loadStats(),this.loadFolders(),this.loadTags()]);
        return true;
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
    openSettings() { this.moreOpen = false; if (!this.settingsOpen) this.toggleSettings(); },
    onDocClick(e) {
      if (this.libMenu && !e.target.closest(".lib-popup, .lib-import, .card-rename, .lib-footer")) this.libMenu = "";
      if (this.rowMenu.open && !(e.target.closest && e.target.closest(".row-menu-pop"))) this.closeRowMenu(false);
      if (this.musicRowMenu.open && !(e.target.closest && (e.target.closest(".music-row-pop") || e.target.closest(".music-more")))) {
        this.closeMusicRowMenu(false);
      }
      const t = e.target;
      if (this.musicTagMenuOpen && !(t.closest && t.closest(".music-menu-wrap"))) this.musicTagMenuOpen = false;
      if (this.musicSortMenuOpen && !(t.closest && t.closest(".music-menu-wrap"))) this.musicSortMenuOpen = false;
      if (!this.moreOpen) return;
      if (!e.target.closest || !e.target.closest(".side-head")) this.moreOpen = false;
    },

    /* ── v4.34 文件夹 / 标签行右键菜单（重命名 / 删除） ── */
    openRowMenu(e, type, item, scope) {
      const row = e && (e.currentTarget || e.target);
      this._rowMenuFocus = row || null;
      const keyboard = e && e.type === "keydown";
      let x = keyboard ? 0 : (e && e.clientX) || 0;
      let y = keyboard ? 0 : (e && e.clientY) || 0;
      if (!x && !y) {
        const r = row ? row.getBoundingClientRect() : { left: 24, bottom: 120 };
        x = r.left + 28; y = r.bottom + 4;
      }
      const sc = type === "tag" ? (scope === "music" ? "music" : "media") : "";
      this.rowMenu = { open: true, type, scope: sc, id: item.id, name: item.name, count: item.count || 0, x, y };
      this.$nextTick(() => {
        const m = this.$refs.rowMenuEl;
        if (!m) return;
        const pad = 8, w = m.offsetWidth, h = m.offsetHeight;
        this.rowMenu.x = Math.max(pad, Math.min(x, window.innerWidth - w - pad));
        this.rowMenu.y = Math.max(pad, Math.min(y, window.innerHeight - h - pad));
        const first = m.querySelector("button");
        if (first) first.focus();
      });
    },
    closeRowMenu(focusBack = true) {
      if (!this.rowMenu.open) return;
      const row = this._rowMenuFocus;
      this._rowMenuFocus = null;
      this.rowMenu.open = false;
      if (focusBack && row && row.isConnected) row.focus();
    },
    onRowKey(e, type, item, scope) {
      if (e.key === "F2") {
        e.preventDefault(); e.stopPropagation();
        this.renameRow({ type, id: item.id, name: item.name, scope });
      } else if ((e.key === "F10" && e.shiftKey) || e.key === "ContextMenu" || e.key === "Apps") {
        e.preventDefault(); e.stopPropagation();
        this.openRowMenu(e, type, item, scope);
      } else if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault(); e.stopPropagation();
        const key = type === "folder" ? type : scope === "music" ? "music-tag" : "media-tag";
        this.uiSortKeyMove(key, item, e.key === "ArrowUp" ? -1 : 1);
      }
    },
    onRowMenuKey(e) {
      const m = this.$refs.rowMenuEl;
      if (!m) return;
      const els = [...m.querySelectorAll("button")];
      const i = els.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); this.closeRowMenu(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); (els[(i + 1) % els.length] || els[0]).focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); (els[(i - 1 + els.length) % els.length] || els[0]).focus(); }
      else if (e.key === "Home") { e.preventDefault(); if (els[0]) els[0].focus(); }
      else if (e.key === "End") { e.preventDefault(); if (els.length) els[els.length - 1].focus(); }
      else if (e.key === "Tab") { this.closeRowMenu(false); }
    },
    async renameRow(payload) {
      const p = payload && payload.type ? payload : this.rowMenu;
      if (!p || !p.type || p.id == null) return;
      const { type, id, name } = p;
      const scope = type === "tag" ? (p.scope === "music" ? "music" : "media") : "";
      const row = this._rowMenuFocus;
      this.closeRowMenu(false);
      const next = await this.askName({
        title: type === "folder" ? "重命名文件夹" : "重命名标签",
        label: "名称", value: name,
        placeholder: type === "folder" ? "文件夹名称" : "标签名称",
        okText: "保存",
      });
      if (row && row.isConnected) row.focus();
      if (next === null) return;
      const val = next.trim();
      if (!val || val === name) return;
      if (type === "folder" && this.folders.some(f => f.id !== id && f.name === val)) {
        this.showToast("已存在同名文件夹", "err"); return;
      }
      if (type === "tag") {
        const list = scope === "music" ? this.musicTags : this.tags;
        if (list.some(t => t.id !== id && t.name === val)) {
          this.showToast("标签已存在", "err"); return;
        }
      }
      try {
        await this.api("/api/" + (type === "folder" ? "folders" : "tags") + "/" + id,
          { method: "PATCH", body: { name: val } });
        if (type === "folder") await this.loadFolders();
        else if (scope === "music") await Promise.all([this.loadMusicTags(), this.refreshMusic()]);
        else await Promise.all([this.loadTags(), this.loadMedia()]);
        this.showToast(type === "folder" ? "文件夹已重命名"
          : (scope === "music" ? "音乐标签已重命名" : "标签已重命名"), "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
    deleteRow(payload) {
      const p = payload && payload.type ? payload : this.rowMenu;
      if (!p || !p.type || p.id == null) return;
      this.closeRowMenu(false);
      if (p.type === "folder") {
        const f = this.folders.find(x => x.id === p.id) || { id: p.id, name: p.name, count: p.count };
        this.removeFolder(f);
      } else {
        const scope = p.scope === "music" ? "music" : "media";
        const list = scope === "music" ? this.musicTags : this.tags;
        const t = list.find(x => x.id === p.id) || { id: p.id, name: p.name, count: p.count, scope };
        this.removeTag(t);
      }
    },

    async openLibrary() {
      try { const d = await this.api("/api/library/open", { method: "POST" }); this.showToast("已在资源管理器打开库文件夹", "ok"); }
      catch (e) { this.showToast(this.errText(e), "err"); }
    },

    // ---------- 素材库 ----------
    async loadStats() {
      const request = this._statsRequest = (this._statsRequest || 0) + 1;
      try {
        const stats = await this.api("/api/stats");
        if (request !== this._statsRequest) return;
        this.stats = stats;
        this.rollStats();
      } catch (e) { return false; }
    },
    rollStats() {
      const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (reduce) { this.statsView = { ...this.stats }; return; }
      const from = { ...this.statsView };
      const to = this.stats;
      const t0 = performance.now(), dur = 600;
      const ease = t => 1 - Math.pow(1 - t, 3);
      const step = now => {
        const p = Math.min(1, (now - t0) / dur);
        const e = ease(p);
        this.statsView = {
          media: Math.round(from.media + (to.media - from.media) * e),
          clips: Math.round(from.clips + (to.clips - from.clips) * e),
          missing: Math.round(from.missing + (to.missing - from.missing) * e),
        };
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    },
    async loadFolders() {
      const request = this._foldersRequest = (this._foldersRequest || 0) + 1;
      try {
        const result = await this.api("/api/folders");
        if (request === this._foldersRequest) this.folders = result;
      } catch (e) { console.warn("加载文件夹失败", e); return false; }
    },
    async loadTags() {
      const request = this._tagsRequest = (this._tagsRequest || 0) + 1;
      try {
        const result = await this.api("/api/tags");
        if (request === this._tagsRequest) this.tags = result;
      } catch (e) { console.warn("加载素材标签失败", e); return false; }
    },
    async loadMusicTags() {
      const request = this._musicTagsRequest = (this._musicTagsRequest || 0) + 1;
      try {
        const result = await this.api("/api/tags?scope=music");
        if (request === this._musicTagsRequest) this.musicTags = result;
      } catch (e) { console.warn("加载音乐标签失败", e); return false; }
    },
    async loadMedia(append = false, keep = false, extra = 0) {
      append = append === true;
      // 后台导入/扫描完成时，保留正在浏览的胶片和当前页，退出审片后再刷新。
      if (!append && this.detail && !keep) { this.refreshOnClose = true; return; }
      if (append) {
        if (this.loading || this.loadingMore || this.noMore) return;
        // 投递后列表头部可能新增记录。等保留选择的刷新完成后，按新长度再翻页。
        if (this._libKeepRequest && this._libKeepRequest === this.libRequest) {
          this._appendAfterKeep = true;
          return;
        }
        this.loadingMore = true;
      } else if (!keep) {
        this.loading = true; this.loadError = "";
        this.libMenu = "";
        this.exitSelectMode();
      }
      const request = ++this.libRequest;
      this._libKeepRequest = keep ? request : null;
      if (!keep) this._appendAfterKeep = false;
      try {
        const params = new URLSearchParams();
        if (this.libOrigin) params.set("origin", this.libOrigin);
        if (this.favorites) params.set("favorites", "true");
        params.set("sort", this.libSort);
        if (this.folder != null) params.set("folder", this.folder);
        if (this.unfiled) params.set("unfiled", "1");
        if (this.tag != null) params.set("tag", this.tag);
        if (this.kind) params.set("kind", this.kind);
        if (this.status) params.set("status", this.status);
        if (this.q) params.set("q", this.q);
        params.set("offset", append ? this.items.length : 0);
        params.set("limit", keep ? Math.max(this.items.length + extra, this.pageSize) : this.pageSize);
        const d = await this.api("/api/media?" + params.toString());
        if (request !== this.libRequest) return;
        this.items = append ? this.items.concat(d.items) : d.items;
        this.total = d.total;
        this.noMore = this.items.length >= d.total;
        if (keep) {
          const visible = new Set(d.items.map(m => m.id));
          this.selectedIds = this.selectedIds.filter(id => visible.has(id));
          if (!visible.has(this.cursorId)) this.cursorId = this.anchorId = null;
          this.loadError = "";
          this.$nextTick(() => this.observeNewCards());
        } else this.markEnter(d.items, append);
      } catch (e) {
        if (request !== this.libRequest) return;
        if (keep && !this.loading) {
          this.loadingMore = false;
          this._libKeepRequest = null;
          this._appendAfterKeep = false;
          return false;
        }
        if (append) {
          this.showToast(this.errText(e, "加载更多素材失败，请重试。"), "err");
        } else {
          this.loadError = this.errText(e, "无法加载素材，请重试。");
          this.items = []; this.total = 0; this.noMore = false;
        }
      }
      this.loading = false; this.loadingMore = false;
      this._libKeepRequest = null;
      if (this.refreshAfterRead) {
        this.refreshAfterRead = false;
        if (!this.loadError) await this.refreshIngest();
      } else if (keep && this._appendAfterKeep) {
        this._appendAfterKeep = false;
        await this.loadMedia(true);
      }
    },
    resetAndLoad() {
      clearTimeout(this.searchTimer);
      this.page = 0; this.noMore = false;
      this.loadMedia();
      if (this.$refs.libBody) this.$refs.libBody.scrollTop = 0;
    },
    search() { this.resetAndLoad(); },
    onLibScroll(e) {
      this.libMenu = "";
      if (this.loading || this.loadingMore || this.noMore) return;
      const el = e.target;
      if (el.scrollTop + el.clientHeight >= el.scrollHeight - 240) this.loadMore();
    },
    loadMore() { this.loadMedia(true); },
    markEnter(items, append) {
      if (!items || !items.length) return;
      if (append) { this.$nextTick(() => this.observeNewCards()); return; }
      const take = items.slice(0, 12);
      this.enterIds = take.map(m => m.id);
      const delays = {};
      take.forEach((m, i) => { delays[m.id] = i * 18; });
      this.enterDelays = delays;
      this.lightIds = [];
      if (this.enterTimer) clearTimeout(this.enterTimer);
      this.enterTimer = setTimeout(() => { this.enterIds = []; this.enterDelays = {}; }, 700);
      this.$nextTick(() => this.observeNewCards());
    },
    observeNewCards() {
      const reduce = this.reduceMotion || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
      if (reduce || !("IntersectionObserver" in window)) return;
      const root = this.$refs.libBody;
      if (!root) return;
      if (!this.cardObs) {
        this.cardObs = new IntersectionObserver(entries => {
          entries.forEach(en => {
            if (!en.isIntersecting) return;
            const el = en.target;
            const id = Number(el.getAttribute("data-id"));
            if (id && !this.lightIds.includes(id)) this.lightIds.push(id);
            this.cardObs.unobserve(el);
          });
        }, { root, rootMargin: "0px 0px 80px 0px", threshold: 0.01 });
      }
      this.$nextTick(() => {
        root.querySelectorAll(".card").forEach(el => {
          if (el.classList.contains("enter")) return;
          if (this.lightIds.includes(Number(el.getAttribute("data-id")))) return;
          this.cardObs.observe(el);
        });
      });
    },
    initSegs() {
      const root = document.getElementById("app");
      const sync = () => {
        root.querySelectorAll(".seg").forEach(seg => {
          let pill = seg.querySelector(":scope > .seg-pill");
          if (!pill) { pill = document.createElement("span"); pill.className = "seg-pill"; seg.insertBefore(pill, seg.firstChild); }
          const on = seg.querySelector("button.on");
          if (!on) return;
          pill.style.transform = "translate(" + on.offsetLeft + "px," + on.offsetTop + "px)";
          pill.style.width = on.offsetWidth + "px";
          pill.style.height = on.offsetHeight + "px";
        });
      };
      sync();
      this._segObs = new MutationObserver(sync);
      this._segObs.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
    },
    pickImport(targeted = false) {
      const el = this.$refs.importInput;
      if (!el || !this.canReceiveFiles) return;
      // 只有明示目标的投递区自动归类，工具栏、菜单和快捷键仍普通复制。
      this._importTarget = Object.freeze(targeted === true
        ? { ...this.uiIngestTarget }
        : { mode: "library", kind: this.importKind, shortLabel: "复制到资源库" });
      this._importBack = document.activeElement;
      el.click();
    },
    enterDelay(id) { return this.enterDelays[id] || 0; },

    /* ── v4 设置：只有主题 / 减少透明 / 减少动效 ── */
    initSettings() {
      try {
        const t = localStorage.getItem("wamx-theme");
        this.themeMode = (t === "light" || t === "dark") ? t : "system";
        this.reduceTransparency = localStorage.getItem("wamx-transparency") === "solid";
        this.reduceMotion = localStorage.getItem("wamx-motion") === "reduce";
      } catch (e) {}
      this.applyTransparencyAttr();
      this.applyMotionAttr();
    },
    applySettings() {
      try {
        if (this.themeMode === "system") {
          localStorage.removeItem("wamx-theme");
          const dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
          document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
        } else {
          localStorage.setItem("wamx-theme", this.themeMode);
          document.documentElement.setAttribute("data-theme", this.themeMode);
        }
      } catch (e) {}
    },
    toggleSettings() {
      if (this.settingsOpen) { this.closeSettings(); return; }
      this.settingsOpen = true;
      this.$nextTick(() => {
        const el = this.$refs.settingsPop;
        const first = el && el.querySelector("button, input");
        if (first) first.focus();
      });
    },
    closeSettings() {
      this.settingsOpen = false;
      this.$nextTick(() => {
        const trigger = this.dockMode ? this.$refs.dockSettings : this.$refs.railSettings;
        trigger?.focus({ preventScroll: true });
      });
    },
    setThemeMode(m) { this.themeMode = m; this.applySettings(); },
    applyTransparency() {
      try { localStorage.setItem("wamx-transparency", this.reduceTransparency ? "solid" : "glass"); } catch (e) {}
      this.applyTransparencyAttr();
    },
    applyTransparencyAttr() {
      document.documentElement.setAttribute("data-transparency", this.reduceTransparency ? "solid" : "glass");
    },
    applyMotion() {
      try { localStorage.setItem("wamx-motion", this.reduceMotion ? "reduce" : "auto"); } catch (e) {}
      this.applyMotionAttr();
    },
    applyMotionAttr() {
      document.documentElement.setAttribute("data-motion", this.reduceMotion ? "reduce" : "auto");
    },
    clearFilters() {
      this.libOrigin = "";
      this.folder = null; this.tag = null; this.kind = ""; this.status = ""; this.q = ""; this.unfiled = false; this.favorites = false;
      this.resetAndLoad();
    },
    setFolder(id) { this.unfiled = false; this.folder = this.folder === id ? null : id; this.resetAndLoad(); },
    setTag(id) { this.unfiled = false; this.tag = this.tag === id ? null : id; this.resetAndLoad(); },
    setUnfiled() { this.unfiled = !this.unfiled; this.folder = null; this.resetAndLoad(); },
    setKind(k) { this.kind = this.kind === k ? "" : k; this.resetAndLoad(); },
    setStatus(s) { this.status = this.status === s ? "" : s; this.resetAndLoad(); },
    setTaskStatus(s) {
      this.taskTab = "q";
      this.taskStatusFilter = s;
      if (!this.taskFilteredList.some(t => t.id === this.taskSel?.id)) this.taskSelect(this.taskFilteredList[0] || null);
    },
    fmtDur(s) {
      if (s == null) return "--:--";
      s = Math.round(s);
      const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
      return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(sec).padStart(2, "0");
    },
    fmtSize(b) {
      if (b == null) return "";
      return b > 1073741824 ? (b / 1073741824).toFixed(2) + " GB" : (b / 1048576).toFixed(1) + " MB";
    },
    onImgError(e) { e.target.onerror = null; e.target.src = PLACEHOLDER; },

    removeShared() { if (this._shared) { this._shared.forEach(el => el.remove()); this._shared = null; } },
    startPoll(id) {
      this.stopPoll();
      this.pollTimer = setTimeout(async () => {
        try {
          const fresh = await this.api("/api/media/" + id);
          if (this.detail?.id !== id) return;
          this.detail.split_status = fresh.split_status;
          this.detail.status = fresh.status;
          if (this.detail.split_status === "processing") this.startPoll(id);
          else { this.refreshOnClose = true; this.loadStats(); this.showToast(fresh.split_status === "done" ? "拆条完成" : "拆条失败", fresh.split_status === "done" ? "ok" : "err"); }
        } catch (e) { this.stopPoll(); }
      }, 1500);
    },
    stopPoll() { if (this.pollTimer) { clearTimeout(this.pollTimer); this.pollTimer = null; } },

    async setRating(m, n, ev) {
      try {
        await this.patchMedia(m.id, { rating:n });
        m.rating = n;
        this.loadStats();
        if (this.favorites || this.libSort === "rating") {
          if (this.detail) this.refreshOnClose = true;
          else this.loadMedia();
        }
      }
      catch (e) { this.showToast(this.errText(e), "err"); }
      if (ev && ev.target) {
        ev.target.classList.remove("star-pop");
        void ev.target.offsetWidth;
        ev.target.classList.add("star-pop");
      }
    },
    hasTag(m, tid) { return (m.tags || []).some(t => t.id === tid); },
    async toggleTag(m, t) {
      const names = (m.tags || []).map(x => x.name);
      const i = names.indexOf(t.name);
      if (i >= 0) names.splice(i, 1); else names.push(t.name);
      await this.updateReviewed(m, { tags:names });
    },
    async addTagAndSet(m, ev) {
      const name = ev.target.value.trim(); if (!name) return;
      ev.target.value = "";
      const names = (m.tags || []).map(x => x.name);
      if (!names.includes(name)) names.push(name);
      await this.updateReviewed(m, { tags:names });
    },
    async remove(m) {
      if (await this.removeSelection(false, [m.id]) && this.detail?.id === m.id) this.closeDetail();
    },
    async split(m) {
      if (m.split_status === "done") {
        const ok = await this.askConfirm({
          type: "danger", title: "重新拆条",
          msg: "按新镜头重新拆分 <b>" + this.esc(m.name) + "</b>？已改类、已打标签或已使用的片段会保留。",
          okText: "重新拆条",
        });
        if (!ok) return;
      }
      try { await this.api("/api/media/" + m.id + "/split", { method: "POST" }); m.split_status = "processing"; if (this.detail?.id === m.id) this.startPoll(m.id); }
      catch (e) { this.showToast(this.errText(e), "err"); }
    },
    openScan() {
      this.scanKind = this.importKind;
      this.scanErr = "";
      // 上一轮已经结束 → 重新打开时回到输入态；只有"正在扫"才继续显示进度
      if (!this.scanJob.running) {
        this.scanJob = { running: false, id: "", total: 0, done: 0, written: 0, added: 0, updated: 0,
                         skipped: 0, current: "", errors: [], canceled: false, ok: true, error: "" };
      }
      this.scanDlg = true;
      this.loadScanRoots();
    },
    /* v4.45：最近扫描目录（scan_roots 记录，按 created_at 倒序；输入框保留到 M4 原生选择器） */
    async loadScanRoots() {
      try {
        const rows = await this.api("/api/scan_roots");
        this.scanRoots = Array.isArray(rows) ? rows : [];
      } catch (e) { this.scanRoots = []; }
    },
    pickScanRoot(r) {
      this.scanDir = r.dir;
      this.scanErr = "";
    },
    async delScanRoot(r) {
      try {
        await this.api("/api/scan_roots/" + r.id, { method: "DELETE" });
        this.scanRoots = this.scanRoots.filter(x => x.id !== r.id);
      } catch (e) { this.showToast("移除失败：" + this.errText(e), "err"); }
    },
    upload(ev) {
      const files = Array.from(ev.target.files || []);
      ev.target.value = "";
      const target = this._importTarget;
      this._importTarget = null;
      if (target && files.length && this.canReceiveFiles) return this.uiStartIngest(files, target);
    },
    uploadFiles(files, snap, batchId) {
      const params = new URLSearchParams({ kind: snap.kind, batch_id: batchId });
      if (snap.mode === "folder") params.set("folder", snap.folderId);
      if (snap.mode === "tag") params.set("tag_id", snap.tagId);
      const fd = new FormData();
      files.forEach(f => fd.append("files", f));
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/upload?" + params);
        xhr.upload.onprogress = e => {
          if (e.lengthComputable && e.total) {
            this.importPercent = this.uiIngest.percent = Math.min(99, Math.round(100 * e.loaded / e.total));
          }
        };
        xhr.upload.onload = () => { this.uiIngest.status = "processing"; };
        xhr.onload = () => {
          let body;
          try { body = JSON.parse(xhr.responseText); } catch { return reject(new Error("未收到回执")); }
          if (xhr.status === 200 && body?.ok === true) resolve(body.data);
          else reject(Object.assign(new Error(body?.detail || "未收到有效回执"), { status: xhr.status }));
        };
        xhr.onabort = xhr.onerror = xhr.ontimeout = () => reject(new Error("未收到回执"));
        xhr.send(fd);
      });
    },
    async doScan() {
      const dir = (this.scanDir || "").trim();
      if (!dir) { this.scanErr = "请填写素材文件夹路径"; return; }
      this.scanErr = "";
      try {
        const d = await this.api("/api/scan", { method: "POST", body: { dir: dir, kind: this.scanKind } });
        this.scanJob = { running: true, id: d.job_id, total: 0, done: 0, written: 0, added: 0,
                         updated: 0, skipped: 0, current: "", errors: [], canceled: false, ok: true, error: "" };
        this.loadScanRoots();
        this.startScanPoll();
      } catch (e) {
        /* v4.45：开始扫描失败（不是文件夹 / 已有扫描等）在弹窗内联提示，不再只弹 Toast */
        this.scanErr = this.errText(e);
      }
    },
    startScanPoll() {
      this.stopScanPoll();
      this.pollScan();
      this.scanPollT = setInterval(() => this.pollScan(), 500);
    },
    stopScanPoll() {
      if (this.scanPollT) { clearInterval(this.scanPollT); this.scanPollT = null; }
    },
    async pollScan() {
      try {
        const st = await this.api("/api/scan/status");
        this.scanJob = Object.assign({}, this.scanJob, st);
        if (st.running) {
          this.bcSetReceipt("扫描中 " + st.done + "/" + st.total, "lib");
          return;
        }
        this.stopScanPoll();
        this.finishScan(st);
      } catch (e) {
        this.stopScanPoll();
        this.showToast("读取扫描进度失败：" + this.errText(e), "err");
      }
    },
    finishScan(st) {
      this.refreshLibraryPaths(st.merged || {});
      const errs = (st && st.errors) || [];
      let msg;
      if (st && st.error) msg = "扫描失败：" + st.error;
      else if (st && st.canceled) msg = "已取消 · 已入库 " + (st.written || 0) + " 个";
      else msg = "扫描完成 · 新增 " + (st.added || 0) + " · 跳过未变更 " + (st.skipped || 0) + (errs.length ? " · 失败 " + errs.length : "");
      this.bcSetReceipt(msg, "lib", errs.length || (st && st.error) ? "err" : "ok");
      if (errs.length) console.warn("[scan] 失败明细", errs);
    },
    async cancelScan() {
      try {
        await this.api("/api/scan/cancel", { method: "POST" });
        this.bcSetReceipt("正在停止…（已处理完的文件会保留）", "lib", "info");
      } catch (e) { this.showToast("取消失败：" + this.errText(e), "err"); }
    },

    async rescan() {
      this.bcSetReceipt("重扫中…", "lib", "info");
      try {
        const d = await this.api("/api/rescan", { method: "POST" });
        await this.refreshLibraryPaths(d.merged);
        const pending = this.pathIssues.filter(x => this.stats[x.key]).map(x => x.label + " " + this.stats[x.key]);
        this.bcSetReceipt(["重扫完成", "新增 " + d.added, "更新路径 " + d.moved,
          d.recovered && "已恢复 " + d.recovered, ...pending].filter(Boolean).join(" · "), "lib", pending.length ? "info" : "ok");
        if (d.deferred) this.schedulePathCheck();
      } catch (e) { this.showToast("重扫失败：" + this.errText(e), "err"); }
    },
    async addFolder() {
      const name = await this.askName({ title: "新建文件夹", label: "文件夹名称", placeholder: "例如：七月拍摄", okText: "创建" });
      if (!name) return;
      try {
        await this.api("/api/folders", { method: "POST", body: { name } });
        this.loadFolders();
        this.showToast("已创建文件夹「" + name + "」", "ok");
      }
      catch (e) { this.showToast("无法创建文件夹：" + this.errText(e), "err"); }
    },
    async removeFolder(f) {
      const n = f.count || 0;
      const ok = await this.askConfirm({
        type: "danger", title: "删除文件夹",
        msg: "删除文件夹「<b>" + this.esc(f.name) + "</b>」？" +
          (n > 0
            ? "<br/>其中 <b>" + n + " 个素材</b>将回到「未分组」，文件、标签与评分都不会删除。"
            : "<br/>这是空文件夹，删除后不影响任何素材。"),
        okText: "确认删除",
      });
      if (!ok) return;
      try {
        await this.api("/api/folders/" + f.id, { method: "DELETE" });
        if (this.folder === f.id) this.folder = null;
        await Promise.all([this.loadFolders(), this.loadMedia(), this.loadStats()]);
        this.showToast("已删除文件夹「" + f.name + "」" + (n > 0 ? "，" + n + " 个素材回到未分组" : ""), "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
    /* ---------- v4.65 标签管理（素材 / 音乐两个域，互不相通） ---------- */
    openTagMgr(scope) {
      const s = scope === "music" ? "music" : "media";
      this.tagMgr = { open: true, scope: s, newName: "", renamingId: null, renameValue: "" };
      if (s === "music" && !this.musicTags.length) this.loadMusicTags();
      if (s === "media" && !this.tags.length) this.loadTags();
    },
    closeTagMgr() { this.tagMgr.open = false; this.tagMgr.renamingId = null; },
    async addTag() {
      const name = (this.tagMgr.newName || "").trim();
      if (!name || this.tagBusy) return;
      const scope = this.tagMgr.scope;
      this.tagBusy = true;
      try {
        await this.api("/api/tags", { method: "POST", body: { name, scope } });
        this.tagMgr.newName = "";
        await (scope === "music" ? this.loadMusicTags() : this.loadTags());
        this.showToast(scope === "music" ? "音乐标签已添加" : "素材标签已添加", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.tagBusy = false; }
    },
    startTagMgrRename(t) {
      this.tagMgr.renamingId = t.id;
      this.tagMgr.renameValue = t.name;
      this.$nextTick(() => {
        const el = document.querySelector(".tag-rename-input");
        if (el) { el.focus(); el.select(); }
      });
    },
    cancelTagMgrRename() { this.tagMgr.renamingId = null; },
    async commitTagMgrRename() {
      const m = this.tagMgr;
      const id = m.renamingId;
      if (!id) return;
      const name = (m.renameValue || "").trim();
      m.renamingId = null;
      if (!name) return;
      const scope = m.scope;
      try {
        await this.api("/api/tags/" + id, { method: "PATCH", body: { name } });
        await (scope === "music" ? this.loadMusicTags() : this.loadTags());
        if (scope === "music") this.refreshMusic();
        this.showToast("标签已重命名", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
    async removeTag(t) {
      const scope = (t && t.scope) || this.tagMgr.scope || "media";
      const n = t.count || 0;
      const unit = scope === "music" ? " 首音乐" : " 个素材";
      const ok = await this.askConfirm({
        type: "danger", title: "删除标签",
        msg: "删除标签「<b>" + this.esc(t.name) + "</b>」？" +
          (n > 0
            ? "<br/>该标签会从 <b>" + n + unit + "</b>上移除，内容本身、评分与其他标签都不受影响。"
            : "<br/>该标签还没有被任何" + (scope === "music" ? "音乐" : "素材") + "使用。"),
        okText: "确认删除",
      });
      if (!ok) return;
      try {
        await this.api("/api/tags/" + t.id, { method: "DELETE" });
        if (scope === "music") {
          if (this.musicTag === t.id) this.musicTag = null;
          await Promise.all([this.loadMusicTags(), this.refreshMusic()]);
        } else {
          if (this.tag === t.id) this.tag = null;
          await Promise.all([this.loadTags(), this.loadMedia(), this.loadStats()]);
        }
        this.showToast("已删除标签「" + t.name + "」", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },

    // ---------- 确认弹窗 ----------
    esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); },
    askConfirm({ type = "danger", title = "确认操作", msg = "", okText = "确认" } = {}) {
      this.confirmDlg = { open: true, type, title, msg, okText, option: null, checked: false };
      this._confirmMode = "bool";
      return new Promise(resolve => { this.confirmResolve = resolve; });
    },
    /* v4.44：带选项行的确认弹窗（批量删除「同时删除硬盘文件」），resolve { ok, checked } */
    askConfirmWithOption({ type = "danger", title = "确认操作", msg = "", okText = "确认", option = null } = {}) {
      this.confirmDlg = { open: true, type, title, msg, okText, option, checked: !!(option && option.default) };
      this._confirmMode = "option";
      return new Promise(resolve => { this.confirmResolve = resolve; });
    },
    confirmClose(ok) {
      const checked = this.confirmDlg.checked;
      this.confirmDlg.open = false;
      if (this.confirmResolve) {
        this.confirmResolve(this._confirmMode === "option" ? { ok, checked } : ok);
        this.confirmResolve = null;
      }
    },

    // ---------- 应用内输入弹窗（替代原生 prompt） ----------
    askName({ title = "输入名称", label = "", value = "", placeholder = "", okText = "确定" } = {}) {
      this.nameDlg = { open: true, title, label, value, placeholder, okText, error: "" };
      return new Promise(resolve => { this.nameResolve = resolve; });
    },
    nameClose(ok) {
      const v = (this.nameDlg.value || "").trim();
      if (ok && !v) { this.nameDlg.error = "名称不能为空"; return; }
      this.nameDlg.open = false;
      if (this.nameResolve) { this.nameResolve(ok ? v : null); this.nameResolve = null; }
    },

    // ---------- 弹窗键盘与焦点管理 ----------
    activeModal() {
      const els = document.querySelectorAll(".modal");
      return els.length ? els[els.length - 1] : null;
    },
    focusFirstInModal() {
      const modal = this.activeModal();
      const box = modal && modal.querySelector(".modal-box");
      if (!box) return;
      const sel = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';
      const els = [...box.querySelectorAll(sel)].filter(el => !el.disabled && el.offsetParent !== null);
      const target = box.querySelector("[data-autofocus]") || els[0];
      if (target) target.focus();
    },
    /* v4.63：trapTab 支持传入容器（输出与包装抽屉不是 .modal） */
    trapTab(e, root) {
      const modal = this.activeModal();
      const box = root || (modal && modal.querySelector(".modal-box"));
      if (!box) return;
      const sel = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';
      const els = [...box.querySelectorAll(sel)].filter(el => !el.disabled && el.offsetParent !== null);
      if (!els.length) return;
      const first = els[0], last = els[els.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!box.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    },
    isEditableTarget(el) {
      if (!el || !el.closest) return false;
      return !!el.closest('input, textarea, select, [contenteditable="true"]');
    },
    focusSearch() {
      /* 选材弹窗内 → 弹窗搜索；素材库 → 页头搜索；抽屉打开时背后页面不可用 */
      if (this.trimDlg.open || ((this.dialogDepth || this.settingsOpen) && !this.picker.open && !this.musicPick.open)) return false;
      const el = this.musicPick.open ? this.$refs.musicPickSearch : this.picker.open ? this.$refs.pickerSearch : (this.nav === "lib" ? this.$refs.libSearch : this.nav === "music" ? this.$refs.musicSearch : null);
      if (!el) return false;
      el.focus();
      if (el.select) el.select();
      return true;
    },
    onDocKeydown(e) {
      if (e.key === "Escape" && this.nav === "lib" && !this.dialogDepth &&
          (this.uiIngest.over || this.uiIngest.status === "ambiguous")) {
        if (this.uiIngest.over) this.uiClearIngestHover();
        else this.uiCloseIngestPanel();
        return;
      }
      if (this.uiComposing(e)) return;             /* 中文输入法组合中不触发快捷键 */
      if (this.upd.open) {
        if (e.key === "Escape") { e.preventDefault(); this.closeUpdate(); }
        if (e.key === "Tab") this.trapTab(e, this.$refs.updateCard);
        return;
      }
      if (this.license.overlay && e.key === "Tab") this.trapTab(e, this.$refs.licenseModal);
      if (this.license.gate || this.license.overlay || this.onboard.open) return;
      if (this.clipExport) {
        if (e.key === "Escape") { e.preventDefault(); this.closeClipExport(); }
        if (e.key === "Tab") this.trapTab(e);
        return;
      }
      const editable = this.isEditableTarget(e.target);
      if (this.trimKey(e, editable) || this.libraryKey(e, editable)) { e.preventDefault(); return; }

      /* ?：快捷键说明（无弹窗、不在输入框） */
      if (e.key === "?" && !this.dialogDepth && !editable) {
        e.preventDefault();
        this.moreOpen = false;
        if (this.settingsOpen) this.closeSettings();
        this.shortcutsDlg = true;
        return;
      }
      /* / 或 Ctrl/⌘+K：聚焦搜索（选材弹窗内也可用） */
      if ((e.key === "/" || ((e.metaKey || e.ctrlKey) && ["f","k"].includes(e.key.toLowerCase()))) && !editable) {
        if (this.focusSearch()) { e.preventDefault(); return; }
      }
      /* 任务后台：Ctrl/⌘+Enter = 开始出片（抽屉打开且没有二级弹窗时也生效） */
      const onlyDrawer = this.packDrawerOpen && this.dialogDepth === 1;
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && (!this.dialogDepth || onlyDrawer) && !editable && this.nav === "task" && (this.taskTab === "create" || onlyDrawer)) {
        e.preventDefault();
        this.taskStart();
        return;
      }

      if (e.key === "Escape") {
        /* v4.54：顶层优先——先关最上层弹窗，再管行菜单/设置/多选；
           危险确认不响应 Esc，也不能在它背后偷偷改状态。 */
        if (this.shortcutsDlg) { this.shortcutsDlg = false; return; }
        if (this.confirmDlg.open) return;
        if (this.relinkDlg) { this.closeRelink(); return; }
        if (this.jyPanel) { this.jyClose(); return; }
        if (this.destination) { if (!this.destination.busy) this.destination = null; return; }
        if (this.batchTagOpen) { this.batchTagOpen = false; return; }
        if (this.libMenu) { this.libMenu = ""; return; }
        if (this.nameDlg.open) { this.nameClose(false); return; }
        if (this.musicRowMenu.open) { this.closeMusicRowMenu(); return; }
        if (this.musicTagMenuOpen || this.musicSortMenuOpen) {
          this.musicTagMenuOpen = this.musicSortMenuOpen = false;
          return;
        }
        if (this.musicUpload.open) { this.closeMusicUpload(); return; }
        if (this.musicBatchTagOpen) { if (!this.musicBatchTagBusy) this.musicBatchTagOpen = false; return; }
        if (this.musicTagsDlg.open) { this.musicTagsDlg.open = false; return; }
        if (this.musicTrim.open) { this.closeMusicTrim(); return; }
        if (this.musicPick.open) { this.closeMusicPick(); return; }
        if (this.taskLogItem) { this.closeTaskLog(); return; }
        if (this.taskPreviewItem) { this.closeTaskPreview(); return; }
        if (this.ruleDlg) { this.ruleDlg = false; return; }
        if (this.resRenameDlg.open) { this.closeResRename(); return; }
        if (this.trimDlg.open) { this.closeTrimDlg(); return; }
        if (this.assetsDlg.open) { this.closeAssets(); return; }
        if (this.picker.open) { this.closePicker(); return; }
        if (this.tagMgr.open) { this.closeTagMgr(); return; }
        if (this.scanDlg) { this.scanDlg = false; return; }
        if (this.detail) { this.closeDetail(); return; }
        if (this.packDrawerOpen) { this.closePack(); return; }
        if (this.rowMenu.open) { this.closeRowMenu(); return; }
        if (this.moreOpen) { this.moreOpen = false; return; }
        if (this.settingsOpen) { this.closeSettings(); return; }
        if (this.resSelMode && this.nav === "task" && this.taskTab === "r") { this.exitResSelectMode(); return; }
        if (this.musicSelMode && this.nav === "music") { this.exitMusicSelMode(); return; }
        if ((this.selectMode || this.selectedIds.length) && this.nav === "lib") { this.exitSelectMode(); return; }
        return;
      }
      if (this.dialogDepth) {
        if (e.key === "Tab") {
          const modal = this.activeModal();
          if (modal) this.trapTab(e);
          else if (this.packDrawerOpen) this.trapTab(e, this.$refs.packDrawer);
        }
        return;
      }
      /* 无弹窗：成片多选快捷键（Ctrl/⌘+A 全选、Delete 删除） */
      if (this.resSelMode && this.nav === "task" && this.taskTab === "r" && !editable) {
        if ((e.metaKey || e.ctrlKey) && (e.key === "a" || e.key === "A")) {
          e.preventDefault(); this.resSelectAllVisible(); return;
        }
        if (e.key === "Delete" && this.resSelected.length) {
          e.preventDefault(); this.resBatchDelete(); return;
        }
      }
      /* 无弹窗：音乐库多选快捷键 */
      if (this.musicSelMode && this.nav === "music" && !editable) {
        if ((e.metaKey || e.ctrlKey) && (e.key === "a" || e.key === "A")) {
          e.preventDefault(); this.musicSelectAllVisible(); return;
        }
        if (e.key === "Delete" && this.musicSelected.length) {
          e.preventDefault(); this.musicBatchDelete(); return;
        }
      }
      if (this.nav === "lib" && !editable && !this.settingsOpen && !this.libMenu && e.key === "Delete" && this.selectedIds.length) {
        e.preventDefault(); this.batchDelete();
      }
    },

    // ---------- 错误文案（发生了什么 + 为什么 + 怎么办） ----------
    errText(e, fallback = "操作失败，请重试。") {
      const raw = (e && e.message) || "";
      if (/Failed to fetch|Load failed|NetworkError|Network request failed/i.test(raw)) {
        return "无法连接本地服务，请确认 WAMX 仍在运行后重试。";
      }
      if (/Not Found|404/i.test(raw)) return "接口不存在，可能与客户端版本不一致，请重启应用后再试。";
      if (/401|403/i.test(raw)) return "没有访问权限，请在本机重新打开应用。";
      if (/[\u4e00-\u9fff]/.test(raw)) return raw;   /* 后端已给中文原因，直接展示 */
      if (raw) console.warn("[api]", raw);              /* 英文原文只进控制台/日志 */
      return fallback;
    },

    // ============================================================
    // v4.63 S4 音乐库
    // ============================================================
    musicFileUrl(id) { return "/api/music/" + id + "/file"; },
    musicById(id) {
      if (id == null) return null;
      return this.musicAll.find(t => t.id === id) || this.musicCache[id] || null;
    },
    musicNameText(ids) {
      if (!ids || !ids.length) return "";
      const first = this.musicById(ids[0]);
      const name = first ? first.name : "已选音乐";
      return ids.length > 1 ? name + " 等 " + ids.length + " 首" : name;
    },
    cacheMusic(list) {
      for (const t of list || []) { if (t && t.id != null) this.musicCache[t.id] = t; }
    },
    /* 列表加载：搜索 / 标签 / 排序走接口；未筛选时才刷新侧栏统计与标签计数 */
    async loadMusic() {
      clearTimeout(this._musicQT);
      const sequence = ++this.musicLoadSequence;
      this.closeMusicRowMenu(false);   /* 列表重渲染后旧行菜单按钮会脱离 DOM，先收起 */
      this.musicLoading = true; this.musicError = "";
      const params = new URLSearchParams();
      const q = (this.musicQ || "").trim();
      if (q) params.set("q", q);
      if (this.musicTag != null) params.set("tag_id", String(this.musicTag));
      params.set("sort", this.musicSort || "recent");
      try {
        const d = await this.api("/api/music?" + params.toString());
        if (sequence !== this.musicLoadSequence) return;
        const items = d.items || [];
        this.musicList = this.musicFavoriteOnly ? items.filter(t => t.favorite) : items;
        this.musicTotal = this.musicList.length;
        this.cacheMusic(items);
        const visible = new Set(this.musicList.map(t => t.id));
        this.musicSelected = this.musicSelected.filter(id => visible.has(id));
        if (!q && this.musicTag == null) {
          this.musicAll = items;
          this.musicAllDuration = Number(d.total_duration) || 0;
        }
      } catch (e) {
        if (sequence !== this.musicLoadSequence) return;
        this.musicError = this.errText(e, "无法读取音乐库，请重试。");
        this.musicList = []; this.musicTotal = 0; this.musicSelected = [];
      }
      this.musicLoading = false;
    },
    /* 上传 / 改名 / 改标签 / 删除后：全量 + 当前筛选都刷新 */
    async refreshMusic() {
      try {
        const d = await this.api("/api/music?sort=recent");
        const items = d.items || [];
        this.cacheMusic(items);
        this.musicAll = items;
        this.musicAllDuration = Number(d.total_duration) || 0;
      } catch (e) { /* 列表加载会给出错误态 */ }
      await Promise.all([this.loadMusic(), this.loadMusicTags()]);
    },
    async ensureMusicAll() {
      if (this.musicAll.length) return;
      try {
        const d = await this.api("/api/music?sort=recent");
        const items = d.items || [];
        this.cacheMusic(items);
        if (items.length) {
          this.musicAll = items;
          this.musicAllDuration = Number(d.total_duration) || 0;
        }
      } catch (e) { /* 选曲弹窗会显示空态兜底 */ }
    },
    onMusicSearchInput(e) {
      if (this.uiComposing(e)) return;
      ++this.musicLoadSequence;
      clearTimeout(this._musicQT);
      this._musicQT = setTimeout(() => this.loadMusic(), 260);
    },
    musicSearchNow() {
      clearTimeout(this._musicQT);
      this.loadMusic();
    },
    musicSetTag(id) {
      this.musicFavoriteOnly = false;
      this.musicTag = this.musicTag === id ? null : id;
      this.musicTagMenuOpen = false;
      this.loadMusic();
    },
    musicShowAll(favorites = false) {
      this.musicFavoriteOnly = favorites === true;
      this.musicTagMenuOpen = false;
      this.musicTag = null;
      this.musicQ = "";
      this.loadMusic();
    },
    async toggleMusicFavorite(t) {
      if (!t || this.musicFavoriteBusy) return;
      this.musicFavoriteBusy = true;
      try {
        const updated = await this.api("/api/music/" + t.id, { method: "PATCH", body: { favorite: !t.favorite } });
        t.favorite = updated.favorite;
        const original = this.musicAll.find(m => m.id === t.id);
        if (original) original.favorite = updated.favorite;
        this.cacheMusic([updated]);
        if (this.musicFavoriteOnly) await this.loadMusic();
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.musicFavoriteBusy = false; }
    },
    musicSetSort(s) {
      this.musicSort = s;
      this.musicSortMenuOpen = false;
      this.loadMusic();
    },
    musicClearFilters() {
      this.musicShowAll();
    },
    musicUpdatedText(t) {
      const raw = (t && t.created_at) || "";
      return raw ? String(raw).replace("T", " ").slice(0, 16) : "";
    },
    /* ── 试听（同一时刻只播一条；库与抽屉共用同一个 <audio>）── */
    isLibPlaying(t) { return this.audioCtx === "lib" && this.audioId === t.id && !this.audioPaused; },
    musicProgressPct() {
      const dur = this.musicCurrent && this.musicCurrent.duration;
      return dur ? Math.min(100, Math.max(0, this.musicPlayerPos * 100 / dur)) : 0;
    },
    stopAudition() {
      this.uiWaveDrag = this.uiWaveHover.show = false;
      const a = this.$refs.auditionAudio;
      if (a) { try { a.pause(); } catch (e) {} }
      this.audioId = null; this.audioCtx = ""; this.audioPos = 0; this.audioTrimOut = null;
      this.audioPaused = true; this.audioSeekTo = null;
      if (this.musicTrim) this.musicTrim.auditioning = false;
    },
    auditionToggle(trackId, ctx) {
      const a = this.$refs.auditionAudio;
      if (!a || trackId == null) return;
      if (this.audioId === trackId && this.audioCtx === ctx && !a.paused) {
        this.stopAudition();
        return;
      }
      this.stopAudition();
      this.audioId = trackId;
      this.audioCtx = ctx || "lib";
      this.audioPos = 0;
      try { a.src = this.musicFileUrl(trackId); a.currentTime = 0; } catch (e) {}
      const p = a.play();
      if (p && p.catch) p.catch(() => { /* @error 统一提示，避免重复 toast */ });
    },
    selectLibTrack(t) {
      const a = this.$refs.auditionAudio;
      if (!a || !t || !t.exists) return null;
      this.libTrackId = t.id;
      if (this.audioCtx !== "lib" || this.audioId !== t.id) {
        this.stopAudition();
        this.audioCtx = "lib";
        this.audioId = t.id;
        a.src = this.musicFileUrl(t.id);
      }
      return a;
    },
    toggleLibAudition(t) {
      const a = this.selectLibTrack(t);
      if (!a) return;
      if (!a.paused) { a.pause(); return; }
      a.play().catch(e => {
        if (e.name !== "AbortError" && this.audioId === t.id && !a.error) this.onAudioError();
      });
    },
    stepLibTrack(step) {
      const tracks = this.musicList.filter(t => t.exists);
      if (!tracks.length) return;
      const i = tracks.findIndex(t => t.id === this.musicCurrent?.id);
      const next = i < 0 ? (step > 0 ? 0 : tracks.length - 1) : (i + step + tracks.length) % tracks.length;
      const t = tracks[next];
      if (!this.isLibPlaying(t)) this.toggleLibAudition(t);
      this.$nextTick(() => document.querySelector('[data-page="music"] [data-music-id="' + t.id + '"]')?.scrollIntoView({block: "nearest"}));
    },
    seekLibTrack(value) {
      const a = this.selectLibTrack(this.musicCurrent);
      if (!a) return;
      this.audioSeekTo = Number(value);
      if (a.readyState >= 1) this.onAudioMetadata();
      else if (a.networkState !== a.NETWORK_LOADING) a.load();
    },
    onAudioMetadata() {
      if (this.audioCtx !== "lib" || this.audioSeekTo == null) return;
      const a = this.$refs.auditionAudio;
      a.currentTime = Math.min(this.audioSeekTo, a.duration || this.audioSeekTo);
      this.audioPos = a.currentTime;
      this.audioSeekTo = null;
    },
    isTaskTrack(t) {
      const m = this.taskMusic;
      return m.enabled && m.mode === "fixed" && m.track_ids[0] === t.id;
    },
    async setTaskTrack(t) {
      if (!t || !t.exists || this.isTaskTrack(t)) return;
      const m = this.taskMusic;
      if (m.track_ids.length && (m.track_ids[0] !== t.id || m.mode !== "fixed")) {
        const ok = await this.askConfirm({
          type: "normal", title: "更换全局配乐", okText: "更换配乐",
          msg: "将全局配乐改为「" + this.esc(t.name) + "」，清除原有裁剪范围。单独设置的配乐不变。",
        });
        if (!ok) return;
        m.trim_in = m.trim_out = null;
      }
      m.enabled = true; m.mode = "fixed"; m.track_ids = [t.id];
      this.taskMusicScope = "global";
      this.showToast("已设为任务全局配乐 · " + t.name, "ok");
    },
    toggleBgMusicAudition() {
      const id = this.taskMusic.track_ids[0];
      if (id == null) return;
      this.auditionToggle(id, "bgm");
    },
    isBgMusicAuditioning() {
      return this.audioCtx === "bgm" && this.audioId === this.taskMusic.track_ids[0];
    },
    onAudioTimeUpdate() {
      const a = this.$refs.auditionAudio;
      if (!a || !this.audioCtx || a.readyState < 1 || a.currentSrc !== a.src) return;
      this.audioPos = a.currentTime || 0;
      if (this.audioTrimOut != null && a.currentTime >= this.audioTrimOut - 0.01) {
        const wasTrim = this.audioCtx === "trim";
        this.stopAudition();
        if (wasTrim) this.musicTrim.auditioning = false;
      }
    },
    onAudioEnded() {
      if (this.$refs.auditionAudio?.ended) this.stopAudition();
    },
    onAudioError() {
      if (!this.audioCtx) return;
      const wasTrim = this.audioCtx === "trim";
      this.stopAudition();
      if (wasTrim && this.musicTrim.open) this.musicTrim.err = "无法试听：音乐文件可能已损坏。";
      else this.showToast("这首音乐无法试听，文件可能已损坏", "err");
    },
    /* ── 行菜单（改名 / 编辑标签 / 删除）── */
    openMusicRowMenu(e, t) {
      const btn = e && e.currentTarget;
      const r = btn ? btn.getBoundingClientRect() : { left: 120, bottom: 160, right: 150 };
      this._musicMenuFocus = btn || null;
      const context = e?.type === "contextmenu";
      this.musicRowMenu = { open: true, id: t.id, name: t.name,
        x: context ? e.clientX : r.right - 150, y: context ? e.clientY : r.bottom + 6 };
      this.$nextTick(() => {
        const m = this.$refs.musicRowMenuEl;
        if (!m) return;
        const pad = 8, w = m.offsetWidth, h = m.offsetHeight;
        this.musicRowMenu.x = Math.max(pad, Math.min(this.musicRowMenu.x, window.innerWidth - w - pad));
        this.musicRowMenu.y = Math.max(pad, Math.min(this.musicRowMenu.y, window.innerHeight - h - pad));
        const first = m.querySelector("button");
        if (first) first.focus();
      });
    },
    closeMusicRowMenu(focusBack = true) {
      if (!this.musicRowMenu.open) return;
      const btn = this._musicMenuFocus;
      this._musicMenuFocus = null;
      this.musicRowMenu.open = false;
      if (focusBack && btn && btn.isConnected) btn.focus();
    },
    onMusicRowMenuKey(e) {
      const m = this.$refs.musicRowMenuEl;
      if (!m) return;
      const els = [...m.querySelectorAll("button")];
      const i = els.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); this.closeMusicRowMenu(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); (els[(i + 1) % els.length] || els[0]).focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); (els[(i - 1 + els.length) % els.length] || els[0]).focus(); }
      else if (e.key === "Home") { e.preventDefault(); if (els[0]) els[0].focus(); }
      else if (e.key === "End") { e.preventDefault(); if (els.length) els[els.length - 1].focus(); }
      else if (e.key === "Tab") { this.closeMusicRowMenu(false); }
    },
    async renameMusic(t) {
      this.closeMusicRowMenu(false);
      if (!t) return;
      const next = await this.askName({
        title: "重命名音乐", label: "音乐名称", value: t.name,
        placeholder: "例如：夏日轻快", okText: "保存",
      });
      if (next === null) return;
      const name = next.trim();
      if (!name || name === t.name) return;
      try {
        await this.api("/api/music/" + t.id, { method: "PATCH", body: { name } });
        await this.refreshMusic();
        this.showToast("已重命名为「" + name + "」", "ok");
      } catch (e) { this.showToast("无法重命名：" + this.errText(e), "err"); }
    },
    openMusicTags(t) {
      this.closeMusicRowMenu(false);
      if (!t) return;
      if (!this.musicTags.length) this.loadMusicTags();
      this.musicTagsDlg = {
        open: true, id: t.id, name: t.name,
        selected: (t.tags || []).map(x => x.id), newName: "", busy: false,
      };
    },
    toggleMusicTag(id) {
      const s = this.musicTagsDlg.selected;
      const i = s.indexOf(id);
      if (i >= 0) s.splice(i, 1); else s.push(id);
    },
    async addMusicTagNew() {
      const name = (this.musicTagsDlg.newName || "").trim();
      if (!name) return;
      try {
        await this.api("/api/tags", { method: "POST", body: { name, scope: "music" } });
        await this.loadMusicTags();
        this.musicTagsDlg.newName = "";
        const t = this.musicTags.find(x => x.name === name);
        if (t && !this.musicTagsDlg.selected.includes(t.id)) this.musicTagsDlg.selected.push(t.id);
      } catch (e) {
        await this.loadMusicTags();
        const t = this.musicTags.find(x => x.name === name);
        if (t && !this.musicTagsDlg.selected.includes(t.id)) this.musicTagsDlg.selected.push(t.id);
        else this.showToast(this.errText(e), "err");
        this.musicTagsDlg.newName = "";
      }
    },
    async saveMusicTags() {
      const d = this.musicTagsDlg;
      if (!d.id || d.busy) return;
      d.busy = true;
      try {
        await this.api("/api/music/" + d.id, { method: "PATCH", body: { tag_ids: [...d.selected] } });
        d.open = false;
        await this.refreshMusic();
        this.showToast("标签已保存", "ok");
      } catch (e) { this.showToast("无法保存标签：" + this.errText(e), "err"); }
      finally { d.busy = false; }
    },
    async deleteMusic(t) {
      this.closeMusicRowMenu(false);
      if (!t) return;
      const ok = await this.askConfirm({
        type: "danger", title: "删除音乐",
        msg: "删除音乐「<b>" + this.esc(t.name) + "</b>」？<br/>音乐文件会一并从硬盘删除，无法恢复；已引用它的任务出片时会自动跳过。",
        okText: "确认删除",
      });
      if (!ok) return;
      try {
        await this.api("/api/music/" + t.id, { method: "DELETE" });
        if (this.audioId === t.id) this.stopAudition();
        this.musicDropRefs(t.id);
        await this.refreshMusic();
        this.showToast("已删除音乐「" + t.name + "」", "ok");
      } catch (e) { this.showToast("删除失败：" + this.errText(e), "err"); }
    },
    /* ---------- v4.65 音乐库多选（批量打标签 / 批量删除） ---------- */
    toggleMusicSelMode() {
      this.musicSelMode = !this.musicSelMode;
      this.musicSelected = [];
      document.body.classList.toggle("select-mode", this.musicSelMode || this.selectMode);
    },
    exitMusicSelMode() {
      this.musicSelMode = false;
      this.musicSelected = [];
      document.body.classList.toggle("select-mode", this.selectMode);
    },
    onMusicRowClick(t) {
      if (this.musicSelMode) this.toggleMusicSel(t.id);
      else if (t.exists) this.selectLibTrack(t);
      else this.showToast("找不到这首音乐的本地文件", "err");
    },
    toggleMusicSel(id) {
      const has = this.musicSelected.includes(id);
      this.musicSelected = has ? this.musicSelected.filter(x => x !== id) : [...this.musicSelected, id];
    },
    musicSelectAllVisible() {
      const ids = this.musicList.map(t => t.id);
      this.musicSelected = this.musicSelected.length === ids.length ? [] : ids;
    },
    selectedMusicItems() {
      return this.musicList.filter(t => this.musicSelected.includes(t.id));
    },
    openMusicBatchTag(remove = false) {
      if (!this.musicSelected.length) return;
      this.musicBatchRemove = remove === true;
      if (!this.musicTags.length) this.loadMusicTags();
      this.musicBatchTagSel = [];
      this.musicBatchTagNew = "";
      this.musicBatchTagOpen = true;
    },
    toggleMusicBatchTag(id) {
      const i = this.musicBatchTagSel.indexOf(id);
      if (i >= 0) this.musicBatchTagSel.splice(i, 1);
      else this.musicBatchTagSel.push(id);
    },
    async addMusicBatchTagNew() {
      const name = (this.musicBatchTagNew || "").trim();
      if (!name) return;
      try {
        const d = await this.api("/api/tags", { method: "POST", body: { name, scope: "music" } });
        await this.loadMusicTags();
        if (d && d.id && !this.musicBatchTagSel.includes(d.id)) this.musicBatchTagSel.push(d.id);
        this.musicBatchTagNew = "";
      } catch (e) {
        await this.loadMusicTags();
        const t = this.musicTags.find(x => x.name === name);
        if (t && !this.musicBatchTagSel.includes(t.id)) this.musicBatchTagSel.push(t.id);
        else this.showToast(this.errText(e), "err");
        this.musicBatchTagNew = "";
      }
    },
    async applyMusicBatchTag() {
      const items = this.selectedMusicItems();
      if (!items.length || !this.musicBatchTagSel.length) { this.showToast("先勾选至少一个标签", "info"); return; }
      if (this.musicBatchTagBusy) return;
      this.musicBatchTagBusy = true;
      try {
        const result = await this.api("/api/music/batch/tags", { method: "POST", body: {
          music_ids: items.map(t => t.id), tag_ids: [...this.musicBatchTagSel], remove: this.musicBatchRemove,
        } });
        this.musicBatchTagOpen = false;
        this.musicSelected = [];
        this.showToast(result.changed ? (this.musicBatchRemove ? "已移除所选标签" : "已添加所选标签") : "标签未变化", "ok");
        await this.refreshMusic();
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.musicBatchTagBusy = false; }
    },
    async musicBatchDelete() {
      const items = this.selectedMusicItems();
      const n = items.length;
      if (!n) return;
      const ok = await this.askConfirm({
        type: "danger", title: "删除 " + n + " 首音乐",
        msg: "音乐文件会一并从硬盘删除，无法恢复；已引用它们的任务出片时会自动跳过。",
        okText: "确认删除",
      });
      if (!ok) return;
      const failed = [];
      for (const t of items) {
        try {
          await this.api("/api/music/" + t.id, { method: "DELETE" });
          if (this.audioId === t.id) this.stopAudition();
          this.musicDropRefs(t.id);
        } catch (e) { failed.push(t.name); }
      }
      this.musicSelected = [];
      await this.refreshMusic();
      if (failed.length) this.showToast("已删除 " + (n - failed.length) + " 首，" + failed.length + " 首失败", "err");
      else this.showToast("已删除 " + n + " 首音乐", "ok");
    },
    /* 删除曲目后清掉任务里对它的引用，避免提交不存在的音乐 */
    musicDropRefs(id) {
      delete this.musicCache[id];
      delete this.musicPreviews[id];
      if (this.libTrackId === id) this.libTrackId = null;
      const m = this.taskMusic;
      m.track_ids = (m.track_ids || []).filter(x => x !== id);
      const strip = list => (list || [])
        .map(x => ({ ...x, track_ids: (x.track_ids || []).filter(y => y !== id) }))
        .filter(x => x.track_ids.length);
      m.batch = strip(m.batch);
      m.singles = strip(m.singles);
      m.clips = strip(m.clips);
      if (!m.track_ids.length) m.enabled = false;
    },
    /* ── 导入音乐弹窗（逐首导入，给每项独立进度与失败原因）── */
    openMusicUpload() {
      this.musicUpload = { open: true, files: [], busy: false, dragOver: false };
      clearTimeout(this._musicQT);
    },
    closeMusicUpload() {
      if (this.musicUpload.busy) { this.cancelMusicUpload(); return; }
      this.musicUpload.open = false;
      this.musicUpload.files = [];
      this.musicUpload.dragOver = false;
    },
    pickMusicFiles() {
      const el = this.$refs.musicFileInput;
      if (el) el.click();
    },
    onMusicFilePick(e) {
      const files = Array.from((e.target && e.target.files) || []);
      if (e.target) e.target.value = "";
      this.addMusicFiles(files);
    },
    onMusicDrop(e) {
      this.musicUpload.dragOver = false;
      const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
      this.addMusicFiles(files);
    },
    onMusicDragOver(e) {
      if (this.musicUpload.busy) return;
      this.musicUpload.dragOver = true;
    },
    onMusicDragLeave(e) {
      if (e.relatedTarget && e.currentTarget && e.currentTarget.contains(e.relatedTarget)) return;
      this.musicUpload.dragOver = false;
    },
    addMusicFiles(files) {
      if (this.musicUpload.busy || !this.musicUpload.open || !files?.length) return;
      let n = 0;
      for (const f of files) {
        const okExt = /\.(mp3|wav|m4a|aac|flac)$/i.test(f.name || "");
        this.musicUpload.files.push({
          key: "mf" + (++n) + "-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6),
          file: f, name: f.name || "音乐", size: f.size || 0,
          state: okExt ? "ready" : "err", pct: 0,
          reason: okExt ? "" : "只支持 MP3 / WAV / M4A / AAC / FLAC 音频",
        });
      }
      this.$nextTick(() => {
        const body = document.querySelector(".music-upload-list");
        if (body) body.scrollTop = body.scrollHeight;
      });
    },
    removeMusicFile(row) {
      if (this.musicUpload.busy) return;
      this.musicUpload.files = this.musicUpload.files.filter(x => x.key !== row.key);
    },
    musicUploadPending() {
      return this.musicUpload.files.filter(f => f.state === "ready");
    },
    uploadOneMusic(row) {
      return new Promise((resolve, reject) => {
        const fd = new FormData();
        fd.append("files", row.file);
        const xhr = new XMLHttpRequest();
        this._musicUpXhr = xhr;
        xhr.open("POST", "/api/music");
        xhr.upload.onprogress = e => {
          if (e.lengthComputable) row.pct = Math.min(99, Math.round((e.loaded / e.total) * 100));
        };
        xhr.onload = () => {
          this._musicUpXhr = null;
          let body = {};
          try { body = JSON.parse(xhr.responseText || "{}"); } catch (e) {}
          const d = body?.data;
          if (xhr.status >= 200 && xhr.status < 300 && body?.ok === true && Array.isArray(d?.ids) &&
              Array.isArray(d.errors) && !d.errors.length && d.ids.length === 1 &&
              Number.isSafeInteger(d.ids[0]) && d.ids[0] > 0) {
            row.pct = 100;
            resolve(d);
          } else {
            reject(new Error(d?.errors?.[0]?.reason || body?.detail || "无法确认导入结果，请先核对音乐库"));
          }
        };
        xhr.onerror = () => { this._musicUpXhr = null; reject(new Error("连接中断，无法确认导入结果，请先核对音乐库")); };
        xhr.onabort = () => { this._musicUpXhr = null; reject(new Error("已取消")); };
        xhr.send(fd);
      });
    },
    async startMusicUpload() {
      const U = this.musicUpload;
      if (U.busy) return;
      const pending = this.musicUploadPending();
      if (!pending.length) return;
      U.busy = true;
      let ok = 0, err = U.files.filter(row => row.state === "err").length;
      for (const row of pending) {
        if (!U.open) break;
        row.state = "uploading"; row.pct = 0; row.reason = "";
        try {
          await this.uploadOneMusic(row);
          row.state = "ok"; ok++;
        } catch (e) {
          row.state = "err"; row.reason = this.errText(e); err++;
        }
      }
      if (!U.open || U !== this.musicUpload) return;
      try {
        await this.refreshMusic();
      } finally {
        U.busy = false;
      }
      if (!U.open || U !== this.musicUpload) return;
      this.showToast("已导入 " + ok + " 首音乐" + (err ? "，" + err + " 项需核对" : ""), err ? "err" : "ok");
      if (!err) this.closeMusicUpload();
    },
    cancelMusicUpload() {
      const xhr = this._musicUpXhr;
      if (xhr) { try { xhr.abort(); } catch (e) {} }
      this._musicUpXhr = null;
      this.musicUpload.busy = false;
      this.musicUpload.open = false;
      this.musicUpload.files = [];
      this.musicUpload.dragOver = false;
      this.loadMusic();
      this.showToast("已取消导入", "info");
    },
    musicSize(bytes) {
      if (bytes == null) return "—";
      return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(bytes / 1024)) + " KB";
    },

    // ============================================================
    // v4.63 S5 音频 BGM（任务级四范围：全局 / 批次 / 单条 / 片段）
    // ============================================================
    musicFadePct(v) { return ((Math.max(0, Math.min(5, Number(v) || 0))) / 5 * 100).toFixed(1); },
    musicFadeText(v) {
      const n = Math.max(0, Math.min(5, Number(v) || 0));
      return n <= 0.0001 ? "无" : n.toFixed(1) + "s";
    },
    onMusicFadeInput(which, ev) {
      const raw = Number(ev && ev.target ? ev.target.value : 0) || 0;
      const v = Math.round(Math.max(0, Math.min(5, raw)) * 10) / 10;
      if (which === "in") this.taskMusic.fade_in = v;
      else this.taskMusic.fade_out = v;
    },
    musicVolumeLabel() { return this.taskMusic.volume === 0.08 ? "低" : this.taskMusic.volume === 0.18 ? "高" : "中"; },
    musicSetVolume(v) { this.taskMusic.volume = v; },
    ensurePackMusic() { this.ensureMusicAll(); },
    ensureFwDetails(refresh = false) {
      // 重新进入任务页时更换缓存，防止修复前尚在途的请求覆盖新结果。
      if (refresh) this._fwDetails = {};
      const details = this._fwDetails;
      const ids = new Set(this.taskFws.filter(x => x.checked).map(f => f.id));
      if (this.taskReplay && this.activeClipMusic.length)
        for (const item of this.taskReplay.items) ids.add(item.framework_id);
      for (const id of ids) {
        if (details[id] && !details[id].error) continue;
        details[id] = { loading: true };
        this.api("/api/frameworks/" + id)
          .then(d => { details[id] = d; })
          .catch(e => { details[id] = { error: this.errText(e, "读取候选失败") }; });
      }
    },
    musicClipLoading() {
      const checked = this.taskFws.filter(f => f.checked);
      return checked.length > 0 && checked.some(f => { const d = this._fwDetails[f.id]; return d && d.loading; });
    },
    selectMusicScope(s) {
      this.taskMusicScope = s;
      if (s === "clip") this.ensureFwDetails();
      else if (s === "batch" || s === "single") this.ensureFwDetails();
    },
    onBgMusicToggle(ev) {
      const on = !!(ev && ev.target && ev.target.checked);
      if (on && !this.taskMusic.track_ids.length) {
        if (ev && ev.target) ev.target.checked = false;
        this.showToast("先选择一首音乐，再开启 BGM", "info");
        return;
      }
      this.taskMusic.enabled = on;
      if (on) this.ensurePackMusic();
    },
    onMusicModeChange(mode) {
      this.taskMusic.mode = mode;
      if (mode === "fixed" && this.taskMusic.track_ids.length > 1) {
        this.taskMusic.track_ids = [this.taskMusic.track_ids[0]];
      }
    },
    // 草稿用框架 ID 定位，增删勾选或框架重新排序时不会把歌曲挪到另一个框架。
    singleMusicIndex(s) {
      return s.framework_id == null ? s.item_index : this.musicSingleItems.findIndex(f => f.id === s.framework_id);
    },
    musicOverrideFor(purpose, target) {
      const m = this.taskMusic;
      if (!target) return null;
      if (purpose === "batch") return m.batch.find(b => b.framework_id === target.framework_id) || null;
      if (purpose === "single") return m.singles.find(s => this.singleMusicIndex(s) === target.item_index && s.seq === target.seq) || null;
      if (purpose === "clip") return m.clips.find(c => c.media_id === target.media_id) || null;
      return null;
    },
    setMusicOverride(purpose, target, ids) {
      const m = this.taskMusic;
      if (!target || !ids || !ids.length) return;
      const entry = { track_ids: ids.slice(0, 1) };
      if (purpose === "batch") {
        const i = m.batch.findIndex(b => b.framework_id === target.framework_id);
        const next = { framework_id: target.framework_id, ...entry };
        if (i >= 0) m.batch.splice(i, 1, next); else m.batch.push(next);
      } else if (purpose === "single") {
        const i = m.singles.findIndex(s => this.singleMusicIndex(s) === target.item_index && s.seq === target.seq);
        const next = { framework_id: this.musicSingleItems[target.item_index].id, seq: target.seq, ...entry };
        if (i >= 0) m.singles.splice(i, 1, next); else m.singles.push(next);
      } else if (purpose === "clip") {
        const i = m.clips.findIndex(c => c.media_id === target.media_id);
        const next = { media_id: target.media_id, ...entry };
        if (i >= 0) m.clips.splice(i, 1, next); else m.clips.push(next);
      }
    },
    clearMusicOverride(purpose, target) {
      const m = this.taskMusic;
      if (!target) return;
      if (purpose === "batch") m.batch = m.batch.filter(b => b.framework_id !== target.framework_id);
      else if (purpose === "single") m.singles = m.singles.filter(s => !(this.singleMusicIndex(s) === target.item_index && s.seq === target.seq));
      else if (purpose === "clip") m.clips = m.clips.filter(c => c.media_id !== target.media_id);
    },
    /* ── 选择音乐弹窗 ── */
    async openMusicPick(purpose, target) {
      const m = this.taskMusic;
      if (purpose !== "global" && (!m.enabled || !m.track_ids.length)) {
        this.showToast("先在上方选择一首全局音乐", "info");
        return;
      }
      this._musicPickBack = document.activeElement;
      const ov = this.musicOverrideFor(purpose, target);
      const selected = purpose === "global" ? [...m.track_ids] : (ov ? [...ov.track_ids] : []);
      const multi = purpose === "global" && m.mode === "random";
      this.musicPick = { open: true, purpose, target: target || null, multi, selected, q: "", tag: null, busy: false, request: 0, error: "" };
      this.musicPickList = [];
      await this.loadMusicPick();
    },
    async loadMusicPick() {
      const p = this.musicPick;
      if (!p.open) return;
      clearTimeout(this._musicPickT);
      const request = ++p.request;
      const current = () => p === this.musicPick && p.open && request === p.request;
      p.busy = true;
      p.error = "";
      const params = new URLSearchParams();
      if ((p.q || "").trim()) params.set("q", p.q.trim());
      if (p.tag != null) params.set("tag_id", String(p.tag));
      params.set("sort", "recent");
      try {
        const d = await this.api("/api/music?" + params.toString());
        if (!current()) return;
        this.musicPickList = d.items || [];
        this.cacheMusic(this.musicPickList);
        if (!params.has("q") && !params.has("tag_id")) {
          this.musicAll = this.musicPickList.slice();
          this.musicAllDuration = Number(d.total_duration) || 0;
        }
      } catch (e) {
        if (!current()) return;
        this.musicPickList = [];
        p.error = this.errText(e, "无法读取音乐库，请重试");
      } finally {
        if (current()) p.busy = false;
      }
    },
    onMusicPickSearch(e) {
      if (this.uiComposing(e)) return;
      ++this.musicPick.request;
      this.musicPick.busy = true;
      clearTimeout(this._musicPickT);
      this._musicPickT = setTimeout(() => this.loadMusicPick(), 260);
    },
    musicPickTag(id) {
      this.musicPick.tag = this.musicPick.tag === id ? null : id;
      this.loadMusicPick();
    },
    musicPickToggle(t) {
      const s = this.musicPick.selected;
      const i = s.indexOf(t.id);
      if (this.musicPick.multi) {
        if (i >= 0) s.splice(i, 1); else s.push(t.id);
      } else {
        this.musicPick.selected = [t.id];
      }
    },
    musicPickSelected(t) { return this.musicPick.selected.includes(t.id); },
    closeMusicPick() {
      clearTimeout(this._musicPickT);
      this.musicPick.open = false;
      const back = this._musicPickBack;
      this._musicPickBack = null;
      this.$nextTick(() => { if (back && back.focus && document.contains(back)) back.focus(); });
    },
    musicPickConfirm() {
      const p = this.musicPick;
      if (!p.selected.length) return;
      const ids = [...p.selected];
      if (p.purpose === "global") {
        this.taskMusic.track_ids = this.taskMusic.mode === "random" ? ids : ids.slice(0, 1);
        this.taskMusic.enabled = true;
      } else {
        this.setMusicOverride(p.purpose, p.target, ids);
      }
      this.closeMusicPick();
    },
    musicPickGoLibrary() {
      clearTimeout(this._musicPickT);
      this.musicPick.open = false;
      if (this.packDrawerOpen) this.closePack();
      this.setPage("music");
      this.$nextTick(() => this.openMusicUpload());
    },
    /* ── 裁剪音乐弹窗 ── */
    openMusicTrim() {
      const m = this.taskMusic;
      if (!m.track_ids.length) { this.showToast("先选择一首音乐", "info"); return; }
      this._musicTrimBack = document.activeElement;
      const dur = this.musicTrimDur;
      const t = this.musicById(m.track_ids[0]);
      this.musicTrim = {
        open: true, target: "global", trackId: t ? t.id : m.track_ids[0],
        name: this.musicPoolText, dur,
        inVal: this.hasMusicTrim ? Number(m.trim_in) : 0,
        outVal: this.hasMusicTrim ? Number(m.trim_out) : dur,
        err: "", auditioning: false,
      };
    },
    closeMusicTrim() {
      if (this.audioCtx === "trim") this.stopAudition();
      this.musicTrim.open = false;
      const back = this._musicTrimBack;
      this._musicTrimBack = null;
      this.$nextTick(() => { if (back && back.focus && document.contains(back)) back.focus(); });
    },
    musicTrimClamp(which) {
      const d = this.musicTrim;
      const dur = d.dur || 0;
      let v = Number(which === "in" ? d.inVal : d.outVal) || 0;
      v = Math.round(Math.max(0, Math.min(dur || v, v)) * 10) / 10;
      if (which === "in") d.inVal = Math.min(v, Math.max(0, d.outVal - 0.1));
      else d.outVal = Math.max(v, d.inVal + 0.1);
      d.err = "";
    },
    musicTrimAudition() {
      const d = this.musicTrim;
      const a = this.$refs.auditionAudio;
      if (!d.trackId || !a) return;
      if (d.auditioning) { this.stopAudition(); return; }
      this.stopAudition();
      this.audioId = d.trackId; this.audioCtx = "trim";
      this.audioTrimOut = Number(d.outVal);
      try { a.src = this.musicFileUrl(d.trackId); a.currentTime = Number(d.inVal) || 0; } catch (e) {}
      const p = a.play();
      if (p && p.catch) p.catch(() => { d.err = "无法试听：音乐文件可能已损坏。"; this.stopAudition(); });
      d.auditioning = true;
    },
    saveMusicTrim() {
      const d = this.musicTrim;
      const ti = Math.round((Number(d.inVal) || 0) * 10) / 10;
      const to = Math.round((Number(d.outVal) || 0) * 10) / 10;
      if (ti < 0) { d.err = "开始位置不能小于 0"; return; }
      if (to <= ti) { d.err = "结束位置需大于开始位置"; return; }
      if (to > d.dur + 0.05) { d.err = "结束位置不能超过音乐时长"; return; }
      this.taskMusic.trim_in = ti;
      this.taskMusic.trim_out = to;
      this.closeMusicTrim();
      this.showToast("已应用裁剪（" + this.musicTrimText + "）", "ok");
    },
    clearMusicTrim() {
      this.taskMusic.trim_in = null;
      this.taskMusic.trim_out = null;
      this.closeMusicTrim();
      this.showToast("已恢复整首", "ok");
    },
    /* 提交 payload：显式字段 + 当前任务范围内的覆盖层；未启用传 {} */
    taskMusicPayload(m = this.taskMusic, onlyIndex = null) {
      if (!m.enabled || !m.track_ids.length) return {};
      const checked = this.musicSingleItems.filter((f, i) => onlyIndex == null ? !this.hasPackOverride(f.id) : i === onlyIndex);
      const batch = this.taskMusic.batch
        .filter(b => b.track_ids && b.track_ids.length && checked.some(f => f.id === b.framework_id))
        .map(b => ({ framework_id: b.framework_id, track_ids: [...b.track_ids] }));
      const singles = this.taskMusic.singles.filter(s => checked.includes(this.musicSingleItems[this.singleMusicIndex(s)])).map(s => ({
        item_index: this.singleMusicIndex(s), seq: s.seq, track_ids: [...s.track_ids],
      }));
      // 失效目标在出片前由用户处理，不能在组装请求时悄悄丢掉。
      const clips = this.taskMusic.clips
        .filter(c => c.track_ids?.length && checked.some(f => this.hasPackClip(f.id, c.media_id)))
        .map(c => ({ media_id: c.media_id, track_ids: [...c.track_ids] }));
      return {
        enabled: true,
        mode: m.mode,
        track_ids: [...m.track_ids],
        volume: Number(m.volume),
        keep_original: true,
        loop: !!m.loop,
        fade_in: Number(m.fade_in),
        fade_out: Number(m.fade_out),
        trim_in: m.trim_in == null ? null : Number(m.trim_in),
        trim_out: m.trim_out == null ? null : Number(m.trim_out),
        batch, singles, clips,
      };
    },
    resetTaskMusic() {
      this.stopAudition();
      this.taskMusic = {
        enabled: false, mode: "fixed", track_ids: [], volume: 0.12, keep_original: true,
        loop: true, fade_in: 0.3, fade_out: 1.5, trim_in: null, trim_out: null,
        batch: [], singles: [], clips: [],
      };
      this.taskMusicScope = "global";
      this.taskMusicSingleFilter = "all";
      clearTimeout(this._musicPickT);
      this.musicPick.open = false;
      this.musicTrim.open = false;
    },
    /* ── v4.63 S8 字幕（原片遮挡框选 + 生成字幕） ── */
    clampSubPct(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); },
    /* 框坐标：源画面百分比；宽高 ≥1、右下角不越界，保留 2 位小数（后端容差 1e-6，避免四舍五入越界） */
    normalizeSubBox(box) {
      const r2 = v => Math.round(v * 100) / 100;
      const x = r2(this.clampSubPct(Number(box.x) || 0, 0, 100));
      const y = r2(this.clampSubPct(Number(box.y) || 0, 0, 100));
      let w = r2(this.clampSubPct(Number(box.w) || 1, 1, 100));
      let h = r2(this.clampSubPct(Number(box.h) || 1, 1, 100));
      if (x + w > 100) w = r2(Math.max(1, 100 - x));
      if (y + h > 100) h = r2(Math.max(1, 100 - y));
      return { x, y, w, h };
    },
    subtitlePreset(kind) {
      if (kind === "clear") { this.taskSubtitle.block.en = false; return; }
      const map = {
        bottom: { x: 0, y: 74, w: 100, h: 15 },
        top: { x: 0, y: 2, w: 100, h: 20 },
        mid: { x: 0, y: 40, w: 100, h: 20 },
      };
      const box = map[kind];
      if (!box) return;
      this.taskSubtitle.block = { ...this.taskSubtitle.block, en: true, box: { ...box } };
    },
    /* 参考帧：在有候选时轮换（换一个片段看） */
    subRefNext() {
      const n = this.subRefCands.length;
      if (n < 2) return;
      this.subRefIdx = (this.subRefIdx + 1) % n;
    },
    /* 框选拖动 / 四角缩放：pointer 事件 + 百分比坐标（照样张 bindBox） */
    onBoxPointerDown(ev, mode) {
      if (ev.button !== 0) return;
      const ref = this.$refs.subRef;
      if (!ref) return;
      ev.preventDefault();
      const b = this.taskSubtitle.block.box;
      this._subDrag = {
        mode: mode || "move",
        startX: ev.clientX, startY: ev.clientY,
        rect: ref.getBoundingClientRect(),
        init: { x: b.x, y: b.y, w: b.w, h: b.h },
      };
      const el = ev.currentTarget;
      if (el && el.setPointerCapture && ev.pointerId != null) {
        try { el.setPointerCapture(ev.pointerId); } catch (e) {}
      }
    },
    onBoxPointerMove(ev) {
      const d = this._subDrag;
      if (!d || !d.rect.width || !d.rect.height) return;
      const dx = (ev.clientX - d.startX) / d.rect.width * 100;
      const dy = (ev.clientY - d.startY) / d.rect.height * 100;
      const i = d.init, MIN = 6;
      let next;
      if (d.mode === "move") {
        next = {
          x: this.clampSubPct(i.x + dx, 0, 100 - i.w),
          y: this.clampSubPct(i.y + dy, 0, 100 - i.h),
          w: i.w, h: i.h,
        };
      } else {
        next = { x: i.x, y: i.y, w: i.w, h: i.h };
        if (d.mode.includes("w")) {
          const nx = this.clampSubPct(i.x + dx, 0, i.x + i.w - MIN);
          next.w = i.x + i.w - nx; next.x = nx;
        }
        if (d.mode.includes("e")) next.w = this.clampSubPct(i.w + dx, MIN, 100 - i.x);
        if (d.mode.includes("n")) {
          const ny = this.clampSubPct(i.y + dy, 0, i.y + i.h - MIN);
          next.h = i.y + i.h - ny; next.y = ny;
        }
        if (d.mode.includes("s")) next.h = this.clampSubPct(i.h + dy, MIN, 100 - i.y);
      }
      this.taskSubtitle.block.box = this.normalizeSubBox(next);
    },
    onBoxPointerUp() { this._subDrag = null; },
    /* 键盘替代路径：方向键移动 1%，Shift+方向键改尺寸（←→ 宽 / ↑↓ 高），Home 复位到底部 20% */
    onBoxKey(ev) {
      const key = ev.key;
      const b = this.taskSubtitle.block.box;
      let next = null;
      if (key === "Home") {
        next = { x: 0, y: 74, w: 100, h: 15 };
      } else if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(key)) {
        const dx = key === "ArrowLeft" ? -1 : key === "ArrowRight" ? 1 : 0;
        const dy = key === "ArrowUp" ? -1 : key === "ArrowDown" ? 1 : 0;
        if (ev.shiftKey) {
          next = {
            x: b.x, y: b.y,
            w: dx ? this.clampSubPct(b.w + dx, 1, 100 - b.x) : b.w,
            h: dy ? this.clampSubPct(b.h + dy, 1, 100 - b.y) : b.h,
          };
        } else {
          next = {
            x: this.clampSubPct(b.x + dx, 0, 100 - b.w),
            y: this.clampSubPct(b.y + dy, 0, 100 - b.h),
            w: b.w, h: b.h,
          };
        }
      }
      if (!next) return;
      ev.preventDefault();
      this.taskSubtitle.block.box = this.normalizeSubBox(next);
    },
    /* 提交 payload：始终显式提交全量字段（不依赖后端默认；遮挡 UI 默认开） */
    taskSubtitlePayload(s = this.taskSubtitle) {
      const b = this.normalizeSubBox(s.block.box);
      return {
        block: { en: !!s.block.en, style: s.block.style,
                 box: { x: b.x, y: b.y, w: b.w, h: b.h } },
        gen: { en: !!s.gen.en, size: s.gen.size, pos: s.gen.pos,
               stroke: !!s.gen.stroke, bg: s.gen.bg },
      };
    },
    resetTaskSubtitle() {
      this.taskSubtitle = {
        block: { en: true, style: "blur", box: { x: 0, y: 74, w: 100, h: 15 } },
        gen: { en: false, size: "m", pos: "bottom", stroke: true, bg: "none" },
      };
      this.subRefIdx = 0;
      this._subDrag = null;
    },

    // ---------- 框架库 ----------
    async fwLoad() {
      this.fwLoading = true; this.fwError = "";
      try {
        this.fwList = await this.api("/api/frameworks");
        if (!this.fwCurrentId && this.fwList.length) this.fwCurrentId = this.fwList[0].id;
        if (this.fwCurrentId) await this.fwRefreshDetail();
        else { this.fwDetail = null; this.fwSlotId = null; }
      } catch (e) {
        this.fwError = this.errText(e, "无法加载框架，请重试。");
        this.fwDetail = null; this.fwSlotId = null;
      }
      this.fwLoading = false;
    },
    async fwRefreshDetail() {
      if (!this.fwCurrentId) return;
      const request = this._fwDetailRequest = (this._fwDetailRequest || 0) + 1;
      const d = await this.api("/api/frameworks/" + this.fwCurrentId);
      if (d.id !== this.fwCurrentId || request !== this._fwDetailRequest) return;
      this.fwDetail = d;
      this.fwSuggestionIndex = 0;
      if (this.fwSlotId && !d.slots.some(s => s.id === this.fwSlotId)) this.fwSlotId = null;
      if (!this.fwSlotId && d.slots.length) {
        // 首次看总览时优先定位有未分配素材、可以直接补齐的缺口。
        const hole = this.fwMatrixOpen && this.fwHoles.find(h =>
          h.slot.candidates.some(c => !c.letter && c.available));
        this.fwSlotId = hole ? hole.slot.id : d.slots[0].id;
        this.fwTab = hole ? hole.key : this.fwSmartTab(d.slots[0]);
      }
      if (!this.fwSlotId) this.fwTab = "";
      this.fwGroupSelections = {};
      this.fwCandSel = [];
      this.$nextTick(() => this.fwScrollSlot());
    },
    async fwSelect(id) {
      // 双击当前框架重命名时保留正在编辑的槽位、分组及候选勾选。
      if (id === this.fwCurrentId && this.fwDetail?.id === id) return;
      if (id != null) this.fwCurrentId = id;
      this.fwSlotId = null;
      this.fwCandSel = [];
      try { await this.fwRefreshDetail(); }
      catch (e) { this.showToast(this.errText(e), "err"); }
    },
    async fwCreate() {
      const name = await this.askName({ title: "新建框架", label: "框架名称", placeholder: "例如：618 大促框架", okText: "创建" });
      if (!name) return;
      try {
        const d = await this.api("/api/frameworks", { method: "POST", body: { name } });
        await this.fwLoad();
        this.fwCurrentId = d.id; this.fwSlotId = null;
        await this.fwRefreshDetail();
        this.showToast("框架已创建", "ok");
      } catch (e) { this.showToast("无法创建框架：" + this.errText(e), "err"); }
    },
    async fwRename(frame) {
      if (!frame || this.fwRenaming || this.nameDlg.open) return;
      const { id, name: original } = frame;
      const name = await this.askName({ title: "重命名框架", label: "框架名称", value: original, okText: "保存" });
      if (!name || name === original) return;
      this.fwRenaming = true;
      try {
        const path = "/api/frameworks/" + id;
        // 快照仅用于提示。服务端会在同一条 UPDATE 中比对原名并保留最新备注。
        const current = await this.api(path);
        let saved = current;
        if (current.name === original) {
          try {
            saved = await this.api(path, { method: "PATCH", body: { name, expected_name: original } });
          } catch (e) {
            if (e.status !== 409) throw e;
            saved = await this.api(path);
            if (saved.name === original) throw e;
          }
        }
        // 只同步这个 ID 的名称；详情整页重载会清空候选选择。
        for (const row of [this.fwDetail, this.fwList.find(f => f.id === id),
                           this.taskFws.find(f => f.id === id), this._fwDetails?.[id]]) {
          if (row?.id === id) row.name = saved.name;
        }
        if (saved.name !== name) this.showToast("框架名称已变更，已显示最新名称，请重新编辑。", "info");
        else this.showToast("框架已重命名", "ok");
      } catch (e) {
        this.showToast("无法重命名框架：" + this.errText(e), "err");
      } finally {
        this.fwRenaming = false;
      }
    },
    async fwDelete() {
      const ok = await this.askConfirm({
        type: "danger", title: "删除框架",
        msg: "删除框架「<b>" + this.esc(this.fwDetail.name) + "</b>」？<br/>其下所有槽位与候选一并删除。",
        okText: "确认删除",
      });
      if (!ok) return;
      await this.api("/api/frameworks/" + this.fwCurrentId, { method: "DELETE" });
      this.fwCurrentId = null; this.fwDetail = null; this.fwSlotId = null;
      await this.fwLoad();
    },
    async fwAddSlot() {
      if (!this.fwDetail) return;
      const d = await this.api("/api/frameworks/" + this.fwDetail.id + "/slots", { method: "POST", body: { name: "新槽位" } });
      await this.fwRefreshDetail();
      this.fwSelectSlot(d.id);
    },
    fwScrollSlot() {
      if (this.nav !== "fw" || !this.fwSlotId) return;
      const table = this.$refs.fwTable;
      const row = table && table.querySelector('[data-slot="' + this.fwSlotId + '"]');
      if (row) {
        const delta = row.getBoundingClientRect().top - table.getBoundingClientRect().top;
        if (delta < 32) table.scrollTop += delta - 32;
        else if (delta + row.offsetHeight > table.clientHeight) table.scrollTop += delta + row.offsetHeight - table.clientHeight;
      }
      const el = document.querySelector('.slot-side[data-slot-id="' + this.fwSlotId + '"]');
      if (el) el.scrollIntoView({ block: "nearest" });
    },
    fwSelectCell(id, key) {
      if (this.fwSlotId !== id) this.fwSelectSlot(id);
      this.fwTabSelect(key);
      this.$nextTick(() => {
        if (this.$refs.fwSuggestion) this.$refs.fwSuggestion.scrollIntoView({block: "nearest"});
      });
    },
    async fwAssignSuggestion() {
      const c = this.fwSuggestion, letter = this.fwTab;
      if (!c || !letter || this.fwAssigning) return;
      this.fwAssigning = true;
      try {
        await this.api("/api/candidates/" + c.id, { method: "PATCH", body: { letter } });
        await this.fwRefreshDetail();
        this.showToast("已移至 " + letter + " 组", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.fwAssigning = false; }
    },
    fwSelectSlot(id) {
      this.fwGroupSelections = {};
      this.fwSuggestionIndex = 0;
      this.fwSlotId = id;
      this.fwCandSel = [];
      const slot = this.fwDetail && this.fwDetail.slots.find(s => s.id === id);
      this.fwTab = this.fwSmartTab(slot);
      this.$nextTick(() => this.fwScrollSlot());
    },
    /* v4.47：默认优先看未分配（新候选落点），否则看第一个有候选的组 */
    fwSmartTab(slot) {
      if (!slot || !slot.candidates.length) return "";
      if (slot.candidates.some(c => !c.letter)) return "";
      for (const l of ["a", "b", "c"]) {
        if (slot.candidates.some(c => c.letter === l)) return l;
      }
      return "";
    },
    fwGroupCount(key) {
      const slot = this.fwSlot;
      if (!slot) return 0;
      return slot.candidates.filter(c => (c.letter || "") === key).length;
    },
    fwTabSelect(key) {
      if (this.fwTab === key) return;
      // 切组再回来恢复勾选。底部批量操作只能作用于当前组的可见候选。
      this.fwGroupSelections[this.fwTab] = this.fwCandSel;
      this.fwTab = key;
      const saved = new Set(this.fwGroupSelections[key]);
      this.fwCandSel = this.fwGroupCands.filter(c => saved.has(c.id)).map(c => c.id);
      this.fwTabQuiet = true;         /* 切 tab 不重播候选卡交错入场 */
      clearTimeout(this._fwTabT);
      this._fwTabT = setTimeout(() => { this.fwTabQuiet = false; }, 320);
    },
    fwTabKeydown(e) {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
      const keys = this.fwGroups.map(g => g.key);
      let i = keys.indexOf(this.fwTab);
      if (i < 0) i = 0;
      if (e.key === "ArrowLeft") i = (i - 1 + keys.length) % keys.length;
      else if (e.key === "ArrowRight") i = (i + 1) % keys.length;
      else if (e.key === "Home") i = 0;
      else i = keys.length - 1;
      e.preventDefault();
      this.fwTabSelect(keys[i]);
      const host = e.currentTarget;
      this.$nextTick(() => {
        const btns = host.querySelectorAll('button[role="tab"]');
        if (btns[i]) btns[i].focus();
      });
    },
    async fwRenameSlot(s) {
      const name = await this.askName({ title: "重命名槽位", label: "槽位名称", value: s.name, okText: "保存" });
      if (!name) return;
      try {
        await this.api("/api/slots/" + s.id, { method: "PATCH", body: { name } });
        await this.fwRefreshDetail();
        this.showToast("槽位已重命名", "ok");
      } catch (e) { this.showToast("无法重命名槽位：" + this.errText(e), "err"); }
    },
    async fwDeleteSlot(s) {
      const ok = await this.askConfirm({
        type: "danger", title: "删除槽位",
        msg: "删除槽位「<b>" + this.esc(s.name) + "</b>」及其全部候选？",
        okText: "确认删除",
      });
      if (!ok) return;
      await this.api("/api/slots/" + s.id, { method: "DELETE" });
      if (this.fwSlotId === s.id) this.fwSlotId = null;
      await this.fwRefreshDetail();
    },
    fwHasLetter(s, l) { return s.candidates.some(c => c.letter === l); },
    fwLetters(s) { return ['a', 'b', 'c'].filter(l => s.candidates.some(c => c.letter === l)); },
    fwCandClick(c) {
      const i = this.fwCandSel.indexOf(c.id);
      if (i >= 0) this.fwCandSel.splice(i, 1);
      else this.fwCandSel.push(c.id);
    },
    async fwCandRemove(c) {
      const ok = await this.askConfirm({
        type: "danger", title: "移除候选",
        msg: "从槽位移除候选「<b>" + this.esc(c.media_name) + "</b>」？<br/>素材本身不受影响。",
        okText: "确认移除",
      });
      if (!ok) return;
      try {
        await this.api("/api/candidates/" + c.id, { method: "DELETE" });
        this.fwCandSel = this.fwCandSel.filter(x => x !== c.id);
        await this.fwRefreshDetail();
      } catch (e) { this.showToast("无法移除候选：" + this.errText(e), "err"); }
    },
    async fwCandRemoveSelected() {
      const ok = await this.askConfirm({
        type: "danger", title: "移除候选",
        msg: "从槽位移除选中的 <b>" + this.fwCandSel.length + "</b> 个候选？<br/>素材本身不受影响。",
        okText: "确认移除",
      });
      if (!ok) return;
      for (const id of this.fwCandSel) {
        await this.api("/api/candidates/" + id, { method: "DELETE" });
      }
      this.fwCandSel = [];
      await this.fwRefreshDetail();
    },
    async fwSetGroup(letter) {
      const n = this.fwCandSel.length;
      await Promise.all(this.fwCandSel.map(id =>
        this.api("/api/candidates/" + id, { method: "PATCH", body: { letter } })
      ));
      this.showToast(letter ? "已设为 " + letter + " 组" : "已移回未分配", "ok");
      this.fwCandSel = [];
      await this.fwRefreshDetail();
    },
    fwOpenPicker() {
      if (!this.fwSlot) return;
      this.picker = {
        open:true, sid:this.fwSlot.id, q:"", ratio:"", kind:"", tag:null, filter:"all",
        counts:{all:0, fresh:0, added:0}, total:0, items:[], selected:[], repeats:[],
        names:{}, focus:null, tray:false, request:0, busy:false, error:"",
      };
      this.pickerLoad();
    },
    async pickerLoad(more = false) {
      const p = this.picker;
      if (!p.open || (more === true && p.busy)) return;
      const request = ++p.request;
      if (more !== true) { p.items = []; p.total = 0; p.focus = null; }
      const params = new URLSearchParams({slot_id:p.sid, added:p.filter, limit:60, offset:p.items.length});
      for (const key of ["q","ratio","kind","tag"]) if (p[key]) params.set(key,p[key]);
      p.busy = true; p.error = "";
      try {
        const data = await this.api("/api/media?" + params);
        if (this.picker !== p || request !== p.request) return;
        p.items.push(...data.items);
        p.total = data.total;
        p.counts = data.counts;
      } catch (e) { if (request === p.request) p.error = this.errText(e); }
      finally { if (request === p.request) p.busy = false; }
    },
    pickerRemove(id) {
      const p = this.picker;
      p.selected = p.selected.filter(i => i !== id);
      p.repeats = p.repeats.filter(i => i !== id);
      if (!p.selected.length) p.tray = false;
    },
    pickerToggle(m, repeat = false) {
      const p = this.picker;
      if (this.pickerBusy) return;
      p.focus = m;
      if (!m.available || (m.added && !repeat)) return;
      if (p.selected.includes(m.id)) return this.pickerRemove(m.id);
      p.selected.push(m.id); p.names[m.id] = m.name;
      if (repeat) p.repeats.push(m.id);
    },
    async pickerConfirm() {
      const p = this.picker;
      if (!this.fwSlot || this.fwSlot.id !== p.sid || !p.selected.length || this.pickerBusy) return;
      const slotName = this.fwSlot.name;
      const body = {media_ids:p.selected, repeat_ids:p.repeats};
      const key = JSON.stringify(body);
      if (key !== p.key) { p.key = key; p.token = newSelectionSeed(); }
      this.pickerBusy = true;
      try {
        const d = await this.api("/api/slots/" + p.sid + "/candidates", {
          method:"POST", body:{...body, request_id:p.token},
        });
        this.picker = {open:false, items:[], selected:[]};
        await this.fwRefreshDetail();
        if (d.added) this.fwTab = "";
        this.bcSetReceipt("新增 " + d.added + " 条候选到「" + slotName + "」· 未分配" +
          this.additionSummary(d), "fw", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.pickerBusy = false; }
    },
    additionSummary(d) {
      return (d.existing ? " · 跳过已有 " + d.existing + " 条" : "") +
        (d.unavailable ? " · 不可用 " + d.unavailable + " 条" : "");
    },
    async fwRuleToggle(ev) {
      if (!this.fwSlot || this.ruleBusy) return;
      if (ev.target.checked) return this.fwOpenRule();
      const id = this.fwSlot.id;
      this.ruleBusy = true;
      try {
        await this.api("/api/slots/" + id, { method: "PATCH", body: { auto_rule: "" } });
        const slot = this.fwDetail?.slots.find(s => s.id === id);
        if (slot) slot.auto_rule = "";
      } catch (e) {
        this.showToast("关闭自动拉取失败：" + this.errText(e), "err");
      } finally { this.ruleBusy = false; }
    },
    fwOpenRule() {
      if (!this.fwSlot) return;
      try {
        const r = JSON.parse(this.fwSlot.auto_rule || "{}");
        this.ruleTags = r.tags || [];
        this.ruleRatio = r.ratio || "";
      } catch (e) { this.ruleTags = []; this.ruleRatio = ""; }
      this.ruleDlg = true;
    },
    ruleTagToggle(t) {
      const i = this.ruleTags.indexOf(t.name);
      if (i >= 0) this.ruleTags.splice(i, 1);
      else this.ruleTags.push(t.name);
    },
    async ruleTagAdd(ev) {
      const name = ev.target.value.trim(); if (!name) return;
      ev.target.value = "";
      if (!this.ruleTags.includes(name)) this.ruleTags.push(name);
      try { await this.api("/api/tags", { method: "POST", body: { name } }); await this.loadTags(); }
      catch (e) {}
    },
    async ruleSave() {
      if (!this.fwSlot || this.ruleBusy) return;
      this.ruleBusy = true;
      try {
        const rule = JSON.stringify({ tags: this.ruleTags, ratio: this.ruleRatio || "" });
        const id = this.fwSlot.id;
        await this.api("/api/slots/" + id, { method: "PATCH", body: { auto_rule: rule } });
        const slot = this.fwDetail?.slots.find(s => s.id === id);
        if (slot) slot.auto_rule = rule;
        this.ruleDlg = false;
        this.showToast("规则已保存", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { this.ruleBusy = false; }
    },
    async fwRunRule() {
      if (!this.fwSlot || !this.fwSlot.auto_rule || this.fwRunBusy) return;
      this.fwRunBusy = true;
      try {
        const r = await this.api("/api/slots/" + this.fwSlot.id + "/candidates",
          {method:"POST", body:{media_ids:[],rule:true}});
        await this.fwRefreshDetail();
        if (r.added) this.fwTab = "";
        this.bcSetReceipt("规则拉取完成 · 新增 " + r.added + " 条候选（未分配）" +
          this.additionSummary(r), "fw", "ok");
      } catch (e) {
        this.showToast(this.errText(e), "err");
      } finally { this.fwRunBusy = false; }
    },

    // ---------- 任务后台 ----------
    requestPlan() {
      const request = ++this.planRequest;
      clearTimeout(this.planTimer);
      this.planPages = {};
      this.taskPlan = null;
      if (!this.taskPlanValid) return;
      const key = this.taskPlanKey;
      this.planTimer = setTimeout(async () => {
        try {
          const data = await this.api("/api/tasks/preview", { method: "POST", body: { items: this.taskPlanItems } });
          if (request !== this.planRequest || key !== this.taskPlanKey) return;
          // 同参数手动复检时，候选的变化也必须让旧的重复授权失效。
          if (data.items.some((it,i) => this.planApprovals[i]
            && this.planApprovals[i].snapshot !== it.snapshot_digest)) {
            this.planApprovals = {};
            this.showToast("候选已变化，请重新确认超量处理", "info");
            return;
          }
          this.taskPlan = { key, data };
        } catch (e) {
          if (request !== this.planRequest || key !== this.taskPlanKey) return;
          this.taskPlan = { key, error: this.errText(e, "选片检查失败，请重试。") };
        }
      }, 150);
    },
    refreshPlan() {
      this.ensureFwDetails(true);
      this.requestPlan();
    },
    planIssue(row, slot) {
      const it = this.taskPlanItems[row.item_index];
      return { fid: row.framework_id, fw: row.framework_name, sid: slot?.slot_id, slot: slot?.slot_name,
        group: row.group_scope === "all" ? "" : row.group_scope, ratio: row.ratio,
        strict: !it.allow_mixed_ratio, ratios: it.ratios };
    },
    planRepeat(i, allow) {
      if (!allow) delete this.planApprovals[i];
      else this.planApprovals[i] = { key: this.taskPlanBaseKey, snapshot: this.taskPlan.data.items[i].snapshot_digest };
    },
    planReduce(row) {
      const f = this.taskReplay ? this.taskReplay.items[row.item_index] : this.musicSingleItems[row.item_index];
      f.count = row.adjust;
    },
    planShuffle() {
      if (!this.taskCanShuffle || this.taskStarting) return;
      if (!this.taskReplay) this.taskSeed = newSelectionSeed();
      else for (const it of this.taskReplay.items) {
        if (["unique","random"].includes(it.swap_mode)) it.selection_seed = newSelectionSeed();
      }
    },
    // 浏览已预检的前五条只改变当前行的显示位置，保持种子和超量选择不变。
    browsePlan(row, step) {
      const n = row.preview.length;
      if (n > 1) this.planPages[row.key] = (row.sample.seq - 1 + step + n) % n;
    },
    togglePlanDetails(row, event) {
      const panel = event.currentTarget.closest(".plan-row");
      const open = this.planExpanded[row.key] = !this.planExpanded[row.key];
      this.$nextTick(() => {
        // 多行时展开才载入胶片。让缩略图和下方明细一起进入视口。
        const target = open ? panel.querySelector(".shot-head") : panel;
        target?.scrollIntoView({ block: open ? "start" : "nearest" });
      });
    },
    selectionKey(event) {
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const buttons = [...event.currentTarget.querySelectorAll("button")];
      const i = buttons.indexOf(event.target);
      if (i < 0) return;
      const n = buttons.length;
      const index = { ArrowLeft: (i+n-1)%n, ArrowRight: (i+1)%n, Home: 0, End: n-1 }[event.key];
      if (!Number.isInteger(index)) return;
      event.preventDefault();
      event.stopPropagation();
      buttons[index].focus();
      buttons[index].click();
    },
    planUnique(row) {
      if (this.taskReplay) this.replaySelection(this.taskReplay.items[row.item_index], row.group_scope, "unique");
      else this.taskSwap = "unique";
    },
    planPeriod(row) {
      if (typeof row.period === "string") return "每 " + row.period + " 条循环一次";
      return "每 " + row.period + " 条循环一次，第 " + (row.period + 1) + " 条将重复第 1 条";
    },
    planRounds(row) {
      const full = Math.floor(row.count / row.capacity), tail = row.count % row.capacity;
      return (full === 1 ? "第 1 轮 " : "前 " + full + " 轮各 ") + row.capacity + " 条"
        + (tail ? "，第 " + (full + 1) + " 轮 " + tail + " 条" : "");
    },
    removeInvalidMusic() {
      const music = this.taskReplay?.music || this.taskMusic;
      const invalid = this.invalidMusic;
      for (const entry of [music, ...(this.taskReplay?.items || []).map(it => it.music)]) {
        if (entry?.singles) entry.singles = entry.singles.filter(s => !invalid.includes(s));
      }
    },
    hasPackClip(fid, mid) {
      return this._fwDetails[fid]?.slots?.some(slot => slot.candidates.some(c =>
        c.available && c.media_id === mid && ["a", "b", "c"].includes(c.letter)));
    },
    repairClipMusic(oldId, newId) {
      const invalid = this.invalidClipMusic.filter(c => c.media_id === oldId);
      if (newId && !this.clipMusicChoices.some(c => c.media_id === newId)) return;
      const entries = this.taskReplay ? [this.taskReplay.music, ...this.taskReplay.items.map(it => it.music)] : [this.taskMusic];
      for (const m of entries) {
        if (!m?.clips) continue;
        m.clips = newId ? m.clips.map(c => invalid.includes(c) ? { ...c, media_id: newId } : c)
          : m.clips.filter(c => !invalid.includes(c));
      }
    },
    invalidMusicLabel(s) {
      if (this.taskReplay) return "条目 " + (s.item_index + 1) + " 第 " + s.seq + " 条";
      const f = this.taskFws.find(f => f.id === s.framework_id);
      return (f?.name || "已取消的框架") + " 第 " + s.seq + " 条";
    },
    taskFixGap(issue) {
      if (!issue) return;
      this.fwCheckTarget = issue;
      this.fwCurrentId = issue.fid;
      this.fwSlotId = issue.sid;
      this.fwTab = issue.group || "a";
      this.fwMatrixOpen = true;
      this.setPage("fw");
    },
    fwToTask() {
      if (!this.fwCheckTarget) {
        this.taskReplay = null;
        if (!this.taskSum) {
          this.taskGroup = this.fwTab || "a";
          this.taskSwap = "unique";
        }
      }
      this.taskRequestedFw = this.fwCheckTarget ? null : this.fwCurrentId;
      this.taskTab = "create";
      this.setPage("task");
    },
    async taskOpen() {
      this.fwCheckTarget = null;
      this.taskLoading = true; this.taskError = "";
      try {
        await Promise.all([this.taskLoadFws(), this.packLoaded ? null : this.loadPackPresets()]);
        this.refreshPlan();
        await this.taskLoadList(true);
        if (this.taskTab !== "create") await this.taskLoadResults();
      } catch (e) {
        this.taskError = this.errText(e, "无法加载任务，请重试。");
      }
      this.taskLoading = false;
      this.taskStartPoll();
    },
    taskStopPoll() {
      if (this.taskPollTimer) { clearTimeout(this.taskPollTimer); this.taskPollTimer = null; }
    },
    taskStartPoll() {
      this.taskStopPoll();
      this.taskPollTimer = setTimeout(async () => {
        try {
          await this.taskLoadList(true);
          const s = await this.api("/api/tasks/summary");
          this.runningCount = s.running;
          if (this.taskSel && this.taskTab !== "create" && this.taskSel.result_count !== this.taskResults.length) {
            await this.taskLoadResults();
          }
          if (this.taskLogItem) await this.refreshTaskLog();
        } catch (e) {}
        if (this.nav === "task") this.taskStartPoll();
      }, 2500);
    },
    async taskLoadFws() {
      const list = await this.api("/api/frameworks");
      const prev = {};
      for (const f of this.taskFws) prev[f.id] = { checked: f.checked, count: f.count };
      this.taskFws = list.map(f => ({ ...f, checked: !!prev[f.id]?.checked, count: prev[f.id]?.count || 0 }));
      const requested = this.taskFws.find(f => f.id === this.taskRequestedFw);
      if (requested && !requested.checked) this.taskToggleFw(requested);
      this.taskRequestedFw = null;
      this.refreshNamePreview();
    },
    taskToggleFw(f) {
      f.checked = !f.checked;
      if (f.checked && !f.count) f.count = 1;
      this.refreshNamePreview();
    },
    taskStep(f, d) { f.count = (Number(f.count) || 0) + d; this.taskClamp(f); },
    taskClamp(f) {
      f.count = Math.max(0, Math.floor(Number(f.count) || 0));
      f.checked = !!f.count;
      this.refreshNamePreview();
    },
    taskToggleRatio(r) {
      const i = this.taskRatios.indexOf(r);
      if (i >= 0) this.taskRatios.splice(i, 1);
      else this.taskRatios.push(r);
      this.refreshNamePreview();
    },
    /* ── v4.36 输出目录（全局默认 / 每任务） ── */
    async loadOutputSettings() {
      try {
        const d = await this.api("/api/settings/output");
        this.outSettings = {
          path: d.path || "",
          defaultPath: d.default_path || "",
          resolved: d.resolved || d.default_path || "",
        };
      } catch (e) { console.warn("读取输出目录设置失败", e); }
    },
    async saveOutputDir(path) {
      try {
        const d = await this.api("/api/settings/output", { method: "PUT", body: { path } });
        this.outSettings = {
          path: d.path || "",
          defaultPath: d.default_path || "",
          resolved: d.resolved || d.default_path || "",
        };
        this.showToast(path ? "默认输出目录已更新" : "已恢复默认输出目录", "ok");
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
    async changeOutputDir() {
      const cur = this.outSettings.path || this.outSettings.resolved || "";
      const next = await this.askName({
        title: "默认输出目录", label: "绝对路径（新任务输出到这里）",
        value: cur, placeholder: "例如 D:\\成片 或 /Users/me/成片", okText: "保存",
      });
      if (next === null) return;
      const val = next.trim();
      if (!val || val === this.outSettings.path) return;
      await this.saveOutputDir(val);
    },
    async resetOutputDir() { await this.saveOutputDir(""); },
    fxPick(key, level) {
      /* v4.59：点档位 = 选中该档并开启该效果（档位卡本身就是开关的一部分，
         避免「开关关着但档位高亮」的歧义；范围数值改到按钮 title 里，不再占版面） */
      this.taskVaryLevels[key] = level;
      this.taskVary[key] = true;
    },
    /* v4.76：一键关闭全部效果（变速 / 镜像 / 放大 / 调色）；档位记忆保留，再开恢复上次档位 */
    fxCloseAll() {
      this.taskVary = { speed: false, mirror: false, zoom: false, color: false };
    },
    /* ── v4.58 输出与包装（字段名不变；v4.63 滑杆默认 20 / 50） ── */
    nameOptions(fid, settings = this) {
      const name_rules = settings.taskNamePreset !== "custom" ? [] : this.taskNameRules.map(rule => ({
        candidate_ids: rule.targets.filter(t => t.fid === fid).map(t => t.id),
        text: rule.text, position: rule.position,
      })).filter(r => r.candidate_ids.length);
      return { name_tpl: name_rules.length ? settings.taskNameTpl : packTemplate(settings), name_rules };
    },
    taskOutputOpts(fid, settings) {
      return {
        ...this.nameOptions(fid, settings),
        vary: Object.fromEntries(Object.keys(settings.taskVary).map(k => [k, settings.taskVary[k] ? settings.taskVaryLevels[k] : false])),
        audio_norm: !!settings.taskAudioNorm,
        fill: settings.taskFill,
        cover_mode: settings.taskCoverMode,
        cover_sec: settings.taskCoverMode === "sec" ? Math.max(0, Number(settings.taskCoverSec) || 0) : 0,
        watermark: settings.taskWatermark.asset_id
          ? { asset_id: settings.taskWatermark.asset_id, position: settings.taskWatermark.position,
              scale: Math.round(Math.max(5, Math.min(30, Number(settings.taskWmScale) || 20))),
              opacity: Math.round(Math.max(10, Math.min(100, Number(settings.taskWmOpacity) || 50))) }
          : {},
        cta: settings.taskCta.asset_id
          ? { asset_id: settings.taskCta.asset_id, seconds: Number(settings.taskCta.seconds) || 3 }
          : {},
      };
    },
    /* 进入需要远端数据的分区时补数据（音频 BGM 选曲列表 / 字幕参考帧候选） */
    ensurePackSection(key) {
      if (key === "audio") { this.ensurePackMusic(); this.ensureFwDetails(); }
      else if (key === "subtitle") this.ensureFwDetails();
    },
    /* ── v4.63 输出与包装 · C 全屏抽屉 ── */
    openPack(ev) {
      if (this.packDrawerOpen) return;
      /* 记住入口：关闭 / Esc 后焦点回到「下一步：输出与包装」按钮 */
      const back = ev && ev.currentTarget;
      this._packFocusBack = (back && back.focus) ? back : document.activeElement;
      if (this.settingsOpen) this.closeSettings();
      if (!this.packLoaded) this.loadPackPresets();
      this.packDrawerOpen = true;
      this.refreshNamePreview();
      this.ensurePackSection(this.packSec);
      this.setPackBackInert(true);
      this.$nextTick(() => {
        const nav = this.$refs.packNav;
        const first = nav && (nav.querySelector(".pd-nav-item.on") || nav.querySelector(".pd-nav-item"));
        if (first) first.focus();
      });
    },
    closePack() {
      if (!this.packDrawerOpen) return;
      this.switchPackScope("");
      this.packDrawerOpen = false;
      this.setPackBackInert(false);
      const back = this._packFocusBack;
      this._packFocusBack = null;
      this.$nextTick(() => { if (back && back.focus && document.contains(back)) back.focus(); });
    },
    /* 底层（左轨 / 筛选栏 / 内容区）不可点、不可 Tab；左轨由 CSS 压暗 */
    setPackBackInert(on) {
      [this.$refs.railEl, this.$refs.sideEl, this.$refs.mainCol].forEach(el => {
        if (!el) return;
        if (on) el.setAttribute("inert", "");
        else el.removeAttribute("inert");
      });
    },
    selectPackSec(key) {
      if (!key || this.packSec === key) return;
      this.packSec = key;
      this.ensurePackSection(key);
      this.$nextTick(() => {
        const nav = this.$refs.packNav;
        const btn = nav && nav.querySelector('[data-sec="' + key + '"]');
        if (btn) btn.focus();
      });
    },
    onPackNavKey(e) {
      const keys = this.packSections.map(s => s.key);
      const n = keys.length;
      /* 以「当前聚焦的分区」为起点（鼠标聚焦但未选中时也符合 ARIA tabs 预期） */
      const focusSec = e && e.currentTarget && e.currentTarget.dataset ? e.currentTarget.dataset.sec : "";
      let i = keys.indexOf(focusSec || this.packSec);
      if (i < 0) return;
      if (e.key === "ArrowDown" || e.key === "ArrowRight") i = (i + 1) % n;
      else if (e.key === "ArrowUp" || e.key === "ArrowLeft") i = (i - 1 + n) % n;
      else if (e.key === "Home") i = 0;
      else if (e.key === "End") i = n - 1;
      else return;
      e.preventDefault();
      this.selectPackSec(keys[i]);
      this.$nextTick(() => {
        const nav = this.$refs.packNav;
        const btn = nav && nav.querySelector('[data-sec="' + keys[i] + '"]');
        if (btn) btn.focus();
      });
    },
    /* 水印 / 片尾开关：有图 = 开；开时直接进「选择图片」，不选则保持关 */
    onWmToggle(e) {
      const on = !!(e && e.target && e.target.checked);
      if (e && e.target) e.target.checked = false;   /* 由 asset_id 驱动，勾选态由渲染决定 */
      if (on) this.openAssets("watermark");
      else this.clearWatermark();
    },
    onCtaToggle(e) {
      const on = !!(e && e.target && e.target.checked);
      if (e && e.target) e.target.checked = false;
      if (on) this.openAssets("cta");
      else this.clearCta();
    },
    /* 摘要卡「全部恢复默认」：只恢复输出规格 / 画面 / 音频 BGM / 字幕 / 包装，不动任务内容 */
    resetPackDefaults() {
      this.resetNameOptions();
      this.taskAudioNorm = false;
      this.taskVary = { speed: false, mirror: false, zoom: false, color: false };
      this.taskVaryLevels = { speed: "std", mirror: "half", zoom: "std", color: "std" };
      this.taskFill = "blur";
      this.taskCoverMode = "first"; this.taskCoverSec = 1;
      this.taskWatermark = { asset_id: null, position: 5 };
      this.taskWmScale = 20; this.taskWmOpacity = 50;
      this.taskCta = { asset_id: null, seconds: 3 };
      this.resetTaskMusic();
      this.resetTaskSubtitle();
      this.refreshNamePreview();
      this.showToast("包装已恢复默认", "ok");
    },
    resetNameOptions() {
      this.taskNamePreset = "default"; this.taskNameTpl = "";
      this.taskNameRules = []; this.namePicker = null;
      this.nameRulesOpen = this.nameVariablesOpen = false;
    },
    onNamePresetChange() {
      if (this.taskNamePreset === "custom" && !(this.taskNameTpl || "").trim()) {
        this.taskNameTpl = "{框架}_{序号}_{比例}";
      }
      this.refreshNamePreview();
    },
    insertNameToken(token) {
      const input = this.$refs.nameTemplate;
      if (!input) return;
      if (token === "today") {
        const now = new Date();
        token = [now.getFullYear(), now.getMonth() + 1, now.getDate()]
          .map(n => String(n).padStart(2, "0")).join(".");
      }
      const start = input.selectionStart;
      const next = input.value.slice(0, start) + token + input.value.slice(input.selectionEnd);
      this.nameVariablesOpen = false;
      if (next.length > input.maxLength) {
        input.focus();
        return this.showToast("命名模板不能超过 120 个字符", "err");
      }
      this.taskNameTpl = next;
      this.refreshNamePreview();
      this.$nextTick(() => {
        input.focus();
        input.setSelectionRange(start + token.length, start + token.length);
      });
    },
    openNamePicker(row = null) {
      this.ensureFwDetails();
      this.namePicker = {
        index: row?.index ?? -1, text: row?.rule.text || "",
        position: row?.rule.position || "before_seq",
        ids: (row?.targets || []).map(t => t.id).filter(id => this.nameCandidateMap.get(id)?.available),
      };
      this.$nextTick(() => this.$refs.nameChoices?.focus());
    },
    applyNamePicker() {
      if (!this.nameCanApply) return;
      const { index, text, position, ids } = this.namePicker;
      const targets = ids.map(id => ({ id, fid: this.nameCandidateMap.get(id).fid }));
      if (index < 0) this.taskNameRules.push({ text, position, targets });
      else {
        // 未勾选的框架不参与本次编辑，也不会提交。
        const old = this.taskNameRules[index];
        const hidden = old.targets.filter(t => !this.musicSingleItems.some(f => f.id === t.fid));
        if (hidden.length) this.taskNameRules.push({ ...old, targets: hidden });
        this.taskNameRules.splice(index, 1, { text, position, targets });
      }
      this.namePicker = null;
      this.$nextTick(() => this.$refs.addNameRule?.focus());
    },
    /* 预览只读已确认的选片参数，不写种子、计划或超量确认。 */
    refreshNamePreview() {
      clearTimeout(this._namePreviewT);
      const request = ++this.namePreviewRequest;
      this.nameSamples = []; this.namePreviewError = "";
      this.taskNamePreview = ""; this.taskNameUnknown = [];
      if (this.taskReplay) return;
      this._namePreviewT = setTimeout(async () => {
        try {
          let d;
          const index = this.musicSingleItems.findIndex(f => String(f.id) === this.packScope);
          const planned = this.taskPlan?.key === this.taskPlanKey && this.taskPlan?.data;
          if ((this.nameRuleRows.length && !this.packScope) || (index >= 0 && planned)) {
            if (this.taskPlan?.key !== this.taskPlanKey || !this.taskPlan?.data) {
              this.namePreviewError = this.taskCheck.busy ? "正在检查候选…" : "请先检查选片计划";
              return;
            }
            const items = this.taskPlanItems.map((it, i) => ({
              ...it, ...this.taskPlan.data.items[i], ...this.nameOptions(it.framework_id, this.packSettingsFor(it.framework_id)),
            }));
            d = await this.api("/api/naming/preview" + (index < 0 ? "" : "?item_index=" + index), { method: "POST", body: { items } });
          } else {
            const fw = this.taskFws.find(f => String(f.id) === this.packScope) || this.taskFws.find(f => f.checked) || this.taskFws[0];
            const q = new URLSearchParams({ tpl: this.taskNameTplResolved, framework: fw?.name || "框架",
              ratio: this.taskRatios[0] || "9:16", seq: "1", item: String(Math.max(1, index + 1)) });
            d = await this.api("/api/naming/preview?" + q.toString());
          }
          if (request !== this.namePreviewRequest) return;
          this.nameSamples = this.nameRuleRows.length ? d.samples || [] : [];
          this.taskNamePreview = d.name || d.samples?.[0]?.name || "";
          this.taskNameUnknown = d.unknown || [];
          if (!this.taskNamePreview) this.namePreviewError = "暂无可出片的搭配";
        } catch (e) {
          if (request !== this.namePreviewRequest) return;
          this.namePreviewError = this.errText(e, "命名预览失败");
        }
      }, 180);
    },
    /* ── v4.60 包装素材（水印 / 片尾 CTA，library/assets 全局复用） ── */
    assetUrl(id) { return "/api/assets/" + id + "/file"; },
    assetName(id) {
      const a = this.assets.find(x => x.id === id);
      return a ? a.name : "";
    },
    wmPosLabel(p) {
      return { 1: "左上", 2: "上中", 3: "右上", 4: "左中", 5: "居中", 6: "右中",
               7: "左下", 8: "下中", 9: "右下" }[p] || "居中";
    },
    /* 裁剪时间显示：整秒不带小数，否则保留 1 位（0:02 / 0:02.5） */
    fmtTrimT(v) {
      if (v == null || isNaN(Number(v))) return "--:--";
      const x = Math.round(Number(v) * 10) / 10;
      const m = Math.floor(x / 60);
      const sec = x - m * 60;
      const whole = Math.abs(sec - Math.round(sec)) < 1e-6;
      const s = whole ? String(Math.round(sec)) : sec.toFixed(1);
      return m + ":" + (sec < 10 ? "0" : "") + s;
    },
    async loadAssets() {
      try { this.assets = await this.api("/api/assets"); } catch (e) {}
    },
    openAssets(target) {
      this._assetsFocusBack = document.activeElement;
      this.assetsDlg = { open: true, mode: target === "manage" ? "manage" : "pick", target };
      this.loadAssets();
    },
    closeAssets() {
      this.assetsDlg.open = false;
      const back = this._assetsFocusBack;
      this._assetsFocusBack = null;
      this.$nextTick(() => { if (back && back.focus && document.contains(back)) back.focus(); });
    },
    assetIsActive(a) {
      if (this.assetsDlg.mode !== "pick") return false;
      return this.assetsDlg.target === "watermark"
        ? this.taskWatermark.asset_id === a.id : this.taskCta.asset_id === a.id;
    },
    pickAsset(a) {
      if (this.assetsDlg.mode !== "pick") return;
      if (!a.exists) return this.showToast("这张图片文件已丢失，可删除后重新上传。", "err");
      if (this.assetsDlg.target === "watermark") {
        this.taskWatermark = { ...this.taskWatermark, asset_id: a.id };
      } else {
        this.taskCta = { ...this.taskCta, asset_id: a.id };
      }
      this.closeAssets();
    },
    clearWatermark() { this.taskWatermark = { ...this.taskWatermark, asset_id: null }; },
    clearCta() { this.taskCta = { ...this.taskCta, asset_id: null }; },
    async uploadAssets(ev) {
      const files = Array.from((ev.target && ev.target.files) || []);
      if (ev.target) ev.target.value = "";
      if (!files.length || this.assetBusy) return;
      this.assetBusy = true;
      const fd = new FormData();
      files.forEach(f => fd.append("files", f));
      try {
        const resp = await fetch("/api/assets", { method: "POST", body: fd });
        const body = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(body.detail || "上传失败");
        const d = body.data || {};
        const errs = d.errors || [];
        await this.loadAssets();
        if (errs.length) {
          this.showToast(errs.length + " 张图片未上传：" + (errs[0].reason || ""), "err");
        } else {
          this.showToast("已上传 " + (d.ids || []).length + " 张图片", "ok");
        }
        if (d.ids && d.ids.length && this.assetsDlg.mode === "pick") {
          const first = this.assets.find(a => a.id === d.ids[0]);
          if (first) this.pickAsset(first);
        }
      } catch (e) {
        this.showToast("上传失败：" + this.errText(e), "err");
      } finally { this.assetBusy = false; }
    },
    async deleteAsset(a) {
      const ok = await this.askConfirm({
        type: "danger", title: "删除图片",
        msg: "删除包装素材「<b>" + this.esc(a.name) + "</b>」？已引用它的任务会跳过这张图。",
        okText: "确认删除",
      });
      if (!ok) return;
      try {
        await this.api("/api/assets/" + a.id, { method: "DELETE" });
        if (this.taskWatermark.asset_id === a.id) this.clearWatermark();
        if (this.taskCta.asset_id === a.id) this.clearCta();
        await this.loadAssets();
        this.showToast("图片已删除", "ok");
      } catch (e) { this.showToast("删除失败：" + this.errText(e), "err"); }
    },
    taskReset() {
      for (const f of this.taskFws) { f.checked = false; f.count = 0; }
      this.taskSwap = "unique"; this.taskGroup = "a"; this.taskRatios = ["9:16"];
      this.taskSeed = newSelectionSeed(); this.planExpanded = {}; this.planApprovals = {};
      this.taskVary = { speed: false, mirror: false, zoom: false, color: false };
      this.taskVaryLevels = { speed: "std", mirror: "half", zoom: "std", color: "std" };
      /* v4.58：输出与包装恢复默认（命名默认 / 音量关 / 填充模糊 / 封面首帧） */
      this.resetNameOptions();
      this.taskAudioNorm = false; this.taskFill = "blur";
      this.taskAllowMixed = true;   /* v4.77 跨比例回退默认开 */
      this.taskCoverMode = "first"; this.taskCoverSec = 1;
      this.taskWatermark = { asset_id: null, position: 5 };
      this.taskWmScale = 20; this.taskWmOpacity = 50;
      this.taskCta = { asset_id: null, seconds: 3 };
      this.resetTaskMusic();
      this.resetTaskSubtitle();
      this.packDrafts = {};
      this.packScope = "";
      this.restorePackForm();
    },
    async taskStart() {
      if (!this.taskCanStart) return;
      this.taskStarting = true;
      try {
        const replay = this.taskReplay;
        const uniform = this.packSettingsFor("");
        let usesUniform = false;
        const items = this.taskPlanItems.map((it, i) => {
          const { selection_seed, selection_version, plan_digest } = this.taskPlan.data.items[i];
          const item = { ...it, selection_seed, selection_version, plan_digest };
          if (replay) return item;
          const settings = this.packSettingsFor(it.framework_id);
          Object.assign(item, this.taskOutputOpts(it.framework_id, settings));
          if (this.hasPackOverride(it.framework_id)) {
            item.music = this.taskMusicPayload(settings.taskMusic, i);
            item.subtitle = this.taskSubtitlePayload(settings.taskSubtitle);
          } else usesUniform = true;
          return item;
        });
        const total = this.packCount;
        const body = replay
          ? { items, name: replay.name, music: replay.music, subtitle: replay.subtitle, output_dir: replay.output_dir }
          : { items, music: usesUniform ? this.taskMusicPayload(uniform.taskMusic) : {},
              subtitle: usesUniform ? this.taskSubtitlePayload(uniform.taskSubtitle) : {} };
        const d = await this.api("/api/tasks", { method: "POST", body });
        if (replay) this.taskReplay = null;
        else this.taskReset();
        if (this.packDrawerOpen) this.closePack();
        await this.taskLoadList();
        this.setTaskStatus("all");
        this.taskSelect(this.taskList.find(t => t.id === d.id) || null);
        this.bcSetReceipt("任务 " + d.id + " 已提交 · 计划 " + total + " 条", "task", "ok");
      } catch (e) {
        if (e.status === 409) {
          if (this.packDrawerOpen) this.closePack();
          this.planApprovals = {};
          this.refreshPlan();
        }
        this.showToast(this.errText(e), "err");
      } finally { this.taskStarting = false; }
    },
    async taskLoadList(silent = false) {
      const request = ++this.taskListRequest;
      try {
        const d = await this.api("/api/tasks?limit=30");
        if (request !== this.taskListRequest) return;
        this.taskError = "";
        const prev = this._taskStatusMap;
        this.taskList = d;
        /* v4.30：记本次出片起点（推算黑卡预计时间）；清理已结束任务 */
        const runningIds = {};
        d.forEach(t => { if (t.status === "running" || t.status === "cancelling") runningIds[t.id] = 1; });
        Object.keys(this._bcRunSince).forEach(id => { if (!runningIds[id]) delete this._bcRunSince[id]; });
        d.forEach(t => { if ((t.status === "running" || t.status === "cancelling") && !this._bcRunSince[t.id]) this._bcRunSince[t.id] = Date.now(); });
        if (prev) {
          const justDone = d.find(t => (t.status === "done" || t.status === "partial")
            && prev[t.id] && prev[t.id] !== "done" && prev[t.id] !== "partial");
          if (justDone) {
            this.taskDoneNow = justDone.id;
            clearTimeout(this._doneT);
            this._doneT = setTimeout(() => { this.taskDoneNow = null; }, 1300);
            const plan = justDone.planned || justDone.total || 0;
            this.bcSetReceipt("「" + justDone.name + "」出片" + (justDone.status === "partial" ? "部分完成" : "完成")
              + " · " + (justDone.result_count || 0) + (plan ? "/" + plan : "") + " 条", "task",
              justDone.status === "partial" ? "info" : "ok");
          }
          const stopped = { error: "失败", interrupted: "已中断", cancelled: "已取消" };
          const justStopped = d.find(t => stopped[t.status] && prev[t.id] && prev[t.id] !== t.status);
          if (justStopped) {
            this.bcSetReceipt("「" + justStopped.name + "」出片" + stopped[justStopped.status], "task",
              justStopped.status === "cancelled" ? "info" : "err");
          }
        }
        this._taskStatusMap = {};
        d.forEach(t => { this._taskStatusMap[t.id] = t.status; });
        if (this.taskSel) {
          const fresh = d.find(t => t.id === this.taskSel.id);
          if (fresh) this.taskSel = fresh;
        }
        if (!this.taskSel || !d.some(t => t.id === this.taskSel.id)
          || (this.taskTab === "q" && !this.taskFilteredList.some(t => t.id === this.taskSel.id))) {
          this.taskSelect((this.taskTab === "q" ? this.taskFilteredList[0] : d[0]) || null);
        }
      } catch (e) {
        if (request !== this.taskListRequest) return;
        /* P2-1：列表加载失败不能再静默成空态——错误横幅 + 重试替代队列空态 */
        this.taskError = this.errText(e, "无法加载任务，请重试。");
        if (!silent) this.showToast(this.taskError, "err");
      }
    },
    taskSelect(t) {
      if (this.taskSel?.id === t?.id) return;
      this.exitResSelectMode();
      this.taskSel = t;
      this.taskResults = [];
      if (this.taskTab !== "create") this.taskLoadResults();
    },
    taskShowResults(t) {
      this.taskSelect(t);
      this.taskTab = "r";
    },
    taskCover(t) {
      if (t.cover_result_id) return "/api/results/" + t.cover_result_id + "/cover";
      try {
        const cfg = typeof t.config === "string" ? JSON.parse(t.config) : t.config;
        const fw = this.taskFws.find(f => f.id === cfg?.[0]?.framework_id);
        return fw?.cover_media_id ? "/api/thumb/" + fw.cover_media_id : "";
      } catch (e) { return ""; }
    },
    /* ── v4.41 任务日志：按任务打开弹窗，替代原「日志」tab ── */
    async openTaskLog(t) {
      if (!t) return;
      this.taskLogItem = { ...t, log: t.log || "" };
      this.$nextTick(() => this.scrollTaskLog());
      try {
        const d = await this.api("/api/tasks/" + t.id);
        if (this.taskLogItem && this.taskLogItem.id === t.id) {
          this.taskLogItem = d;
          this.$nextTick(() => this.scrollTaskLog());
        }
      } catch (e) {}
    },
    closeTaskLog() { this.taskLogItem = null; },
    scrollTaskLog() {
      const el = this.$refs.taskLogPane;
      if (el) el.scrollTop = el.scrollHeight;
    },
    async refreshTaskLog() {
      const cur = this.taskLogItem;
      if (!cur) return;
      try {
        const d = await this.api("/api/tasks/" + cur.id);
        if (this.taskLogItem && this.taskLogItem.id === cur.id) {
          this.taskLogItem = d;
          this.$nextTick(() => this.scrollTaskLog());
        }
      } catch (e) {}
    },
    taskFailReason(t) {
      const lines = ((t && t.log) || "").split(/\r?\n/).filter(Boolean);
      const line = lines.find(l => /\[(失败|错误|中断|取消|部分完成)\]/.test(l));
      if (!line) return "任务未完成，查看日志";
      const m = line.match(/\[(失败|错误|中断|取消|部分完成)\]\s*(.*)$/);
      return (m ? m[2] : line).replace(/\s+/g, " ").slice(0, 90);
    },
    async copyTaskLog() {
      const text = (this.taskLogItem && this.taskLogItem.log) || "";
      try {
        await navigator.clipboard.writeText(text);
        this.showToast("日志已复制", "ok");
      } catch (e) {
        this.showToast("复制失败：浏览器不允许写入剪贴板，可在日志里手动选中复制。", "err");
      }
    },
    async taskLoadResults() {
      const request = ++this.taskResultsRequest;
      const id = this.taskSel?.id;
      this.taskResultsBusy = !!id;
      if (!id) return;
      try {
        const results = await this.api("/api/tasks/" + id + "/results");
        if (request !== this.taskResultsRequest || id !== this.taskSel?.id) return;
        this.taskResults = results;
        if (this.resSelMode) {
          const ids = new Set(results.map(r => r.id));
          this.resSelected = this.resSelected.filter(rid => ids.has(rid));
          if (!results.length) this.exitResSelectMode();
        }
      } catch (e) {
        if (request === this.taskResultsRequest) this.showToast(this.errText(e), "err");
      } finally {
        if (request === this.taskResultsRequest) this.taskResultsBusy = false;
      }
    },
    taskMeta(t) {
      try {
        const cfg = historyValue(t.config, []);
        return cfg.map(it => [selectionScopes[historyScope(it)], selectionModes[it.swap_mode || "fixed"]?.label,
          (it.ratios || []).join("/")].join(" · ")).join("，");
      } catch (e) { return ""; }
    },
    taskStatus(t) {
      return {
        pending: "排队中", running: "出片中", cancelling: "正在取消…",
        done: "已出片", partial: "部分完成", error: "失败",
        cancelled: "已取消", interrupted: "已中断",
      }[t.status] || t.status;
    },
    taskBadgeClass(t) {
      return {
        pending: "amber", running: "blue", cancelling: "blue",
        done: "green", partial: "amber", error: "red",
        cancelled: "amber", interrupted: "amber",
      }[t.status] || "gray";
    },
    /* A2：计划数以 planned 为准（旧任务回退 total），产出看 results 行数 */
    taskPlanned(t) { return (t && (t.planned || t.total)) || 0; },
    taskProduced(t) { return (t && t.result_count) || 0; },
    taskCounts(t) {
      const y = this.taskPlanned(t), s = (t && t.skipped) || 0, f = (t && t.failed) || 0;
      return "已生成 " + this.taskProduced(t) + (y > 0 ? " / 计划 " + y : "")
        + (s || f ? " · 跳过 " + s + " · 失败 " + f : "")
        + (t.status === "cancelled" && y > 0 ? " · 未处理 " + Math.max(0, y - (t.done || 0)) : "");
    },
    taskCanRegroup(t) {
      try {
        return historyValue(t.config, []).some(c => c.group_scope || (c.swap_mode || "fixed") === "fixed");
      } catch (e) { return false; }
    },
    // 历史任务可能含相同框架的多个条目、各自不同的包装和比例。独立保留，不覆盖新建草稿。
    taskRerun(t, letter = "") {
      if (this.taskStarting) return;
      try {
        const cfg = historyValue(t.config, []);
        if (!Array.isArray(cfg) || !cfg.length) return this.showToast("这个任务没有可复用的配置", "err");
        const items = cfg.map(c => {
          const legacy = !c.group_scope;
          const it = {
            framework_id: c.framework_id, count: c.count, ratios: [...(c.ratios || [])],
            swap_mode: letter && legacy ? "fixed" : c.swap_mode || "fixed",
            allow_mixed_ratio: c.allow_mixed_ratio !== false, selection_seed: c.selection_seed || newSelectionSeed(),
            vary: c.vary || {}, name_tpl: c.name_tpl || "", audio_norm: !!c.audio_norm,
            name_rules: c.name_rules || [],
            fill: c.fill || "blur", cover_mode: c.cover_mode || "first", cover_sec: c.cover_sec || 0,
            watermark: c.watermark || {}, cta: c.cta || {},
          };
          if (c.music != null) it.music = c.music;
          if (c.subtitle != null) it.subtitle = c.subtitle;
          if (legacy) it.fixed_group = letter || c.fixed_group || "a";
          else it.group_scope = letter || c.group_scope;
          return it;
        });
        this.taskReplay = {
          items, snapshots: cfg.map(c => c.snapshot_digest), letter,
          name: t.name + (letter ? "（" + selectionScopes[letter] + "）" : " · 重跑"),
          music: { ...historyValue(t.music, {}) }, subtitle: historyValue(t.subtitle, {}),
          output_dir: t.output_dir || null,
        };
        this.planApprovals = {};
        this.planExpanded = {};
        this.taskTab = "create";
        if (this.activeClipMusic.length) this.ensureFwDetails(true);
        this.requestPlan();
      } catch (e) { this.showToast(this.errText(e, "历史配置无法读取，请检查任务日志。"), "err"); }
    },
    replayScope: historyScope,
    replaySelection(it, group, mode) {
      it.group_scope = group;
      it.swap_mode = mode;
    },
    replayCancel() {
      this.taskReplay = null;
      this.taskTab = "q";
    },
    async taskCancel(t) {
      if (this.taskCancelling[t.id] || !["running", "pending"].includes(t.status)) return;
      const ok = await this.askConfirm({
        type: "warn", title: "取消任务",
        msg: "取消任务「<b>" + this.esc(t.name) + "</b>」？已完成的部分会保留。",
        okText: "确认取消",
      });
      if (!ok || this.taskCancelling[t.id]) return;
      this.taskCancelling[t.id] = true;
      try {
        const reply = await this.api("/api/tasks/" + t.id + "/cancel", { method: "POST" });
        const row = this.taskList.find(x => x.id === t.id);
        if (row && reply?.status && ["pending", "running"].includes(row.status)) row.status = reply.status;
        const status = row?.status || reply?.status;
        if (status === "error" || status === "interrupted") {
          this.showToast("「" + t.name + "」出片" + (status === "error" ? "失败" : "已中断"), "err");
        } else {
          this.showToast(status === "cancelling" ? "正在取消…" : status === "cancelled" ? "已取消" : "任务状态已变化，正在刷新");
        }
        await this.taskLoadList(true);
      } catch (e) { this.showToast(this.errText(e), "err"); }
      finally { delete this.taskCancelling[t.id]; }
    },
    async taskOpenFolder(t) {
      try { await this.api("/api/tasks/" + t.id + "/results/open", { method: "POST" }); }
      catch (e) { this.showToast(this.errText(e), "err"); }
    },
    async taskOpenOutput() {
      if (this.taskSel) await this.taskOpenFolder(this.taskSel);
    },
    /* ── v4.62 B 成片管理闭环 ── */
    toggleResSelectMode() {
      if (this.resSelMode) { this.exitResSelectMode(); return; }
      this.resSelMode = true;
      this.resSelected = [];
    },
    exitResSelectMode() {
      this.resSelMode = false;
      this.resSelected = [];
    },
    onResCardClick(r, ev) {
      if (this.resSelMode) {
        const i = this.resSelected.indexOf(r.id);
        if (i >= 0) this.resSelected.splice(i, 1);
        else this.resSelected.push(r.id);
        return;
      }
      this.taskPreview(r, ev);
    },
    resSelectAllVisible() {
      this.resSelected = this.taskResults.map(r => r.id);
    },
    async resExportManifest(fromSelection = false) {
      if (!this.taskSel) return;
      const ids = fromSelection ? [...this.resSelected] : [];
      if (fromSelection && !ids.length) return this.showToast("先选择要导出的成片", "info");
      try {
        const d = await this.api("/api/tasks/" + this.taskSel.id + "/results/export", {
          method: "POST", body: { ids },
        });
        this.bcSetReceipt("成片清单已导出 · " + d.count + " 条 · " + d.name, "task", "ok");
      } catch (e) { this.showToast("导出失败：" + this.errText(e), "err"); }
    },
    async resToLibrary() {
      if (!this.resSelected.length) return;
      const n = this.resSelected.length;
      const ok = await this.askConfirm({
        type: "info", title: "回传素材库",
        msg: "把选中的 <b>" + n + "</b> 条成片登记进素材库（文件保持原位，不复制）？之后可被扫描/拆条/当片头片尾复用。",
        okText: "回传",
      });
      if (!ok) return;
      try {
        const d = await this.api("/api/results/batch-to-library", {
          method: "POST", body: { ids: [...this.resSelected] },
        });
        const errs = d.errors || [];
        this.bcSetReceipt("成片已回传素材库 · " + n + " 条（新增 " + d.added + " / 更新 " + d.updated + "）"
          + (errs.length ? "，" + errs.length + " 条失败" : ""), "task", errs.length ? "err" : "ok");
        this.loadStats();
      } catch (e) { this.showToast("回传失败：" + this.errText(e), "err"); }
    },
    async resBatchDelete() {
      if (!this.resSelected.length) return;
      const n = this.resSelected.length;
      const r = await this.askConfirmWithOption({
        type: "danger",
        title: "删除 " + n + " 条成片",
        msg: "记录会从任务成片列表移除；硬盘文件默认保留，之后可重新扫描/回传。封面缓存会一并清理。",
        okText: "删除记录",
        option: { label: "同时删除硬盘文件（不可撤销）", default: false, okTextOn: "连文件一起删" },
      });
      if (!r.ok) return;
      try {
        const d = await this.api("/api/results/batch-delete", {
          method: "POST", body: { ids: [...this.resSelected], remove_file: !!r.checked },
        });
        const errs = d.errors || [];
        this.showToast("已删除 " + d.deleted + " 条" + (r.checked ? "（含文件）" : "（仅记录）")
          + (errs.length ? "，" + errs.length + " 条失败" : ""), errs.length ? "err" : "ok");
        this.resSelected = [];
        await this.taskLoadResults();
        await this.taskLoadList(true);
      } catch (e) { this.showToast("删除失败：" + this.errText(e), "err"); }
    },
    openResRename() {
      if (!this.resSelected.length) return this.showToast("先选择要重命名的成片", "info");
      this.resRenameDlg = { open: true, prefix: "", find: "", replace: "", preview: "", busy: false, err: "" };
      this.$nextTick(() => this.resRenamePreview());
    },
    closeResRename() { this.resRenameDlg.open = false; },
    resRenamePreview() {
      if (this._resRenameT) clearTimeout(this._resRenameT);
      this._resRenameT = setTimeout(async () => {
        const d = this.resRenameDlg;
        if (!d.open || !this.resSelected.length) return;
        // 规则为空不发请求（避免无意义 400 / 控制台报错）
        if (!(d.prefix || "").trim() && !(d.find || "").trim()) {
          d.preview = "";
          d.err = "";
          return;
        }
        try {
          const r = await this.api("/api/results/rename-preview", {
            method: "POST",
            body: { ids: [...this.resSelected], prefix: d.prefix, find: d.find, replace: d.replace },
          });
          d.preview = r.new || "";
          d.err = "";
        } catch (e) {
          d.preview = "";
          d.err = (this.resRenameDlg.prefix || this.resRenameDlg.find) ? this.errText(e) : "";
        }
      }, 200);
    },
    async saveResRename() {
      const d = this.resRenameDlg;
      if (!this.resRenameValid || !this.resSelected.length) return;
      d.busy = true; d.err = "";
      try {
        const r = await this.api("/api/results/batch-rename", {
          method: "POST",
          body: { ids: [...this.resSelected], prefix: d.prefix, find: d.find, replace: d.replace },
        });
        const errs = r.errors || [];
        this.showToast("已重命名 " + r.renamed + " 条"
          + (r.skipped ? "，跳过 " + r.skipped + " 条" : "")
          + (errs.length ? "，" + errs.length + " 条失败" : ""), errs.length ? "err" : "ok");
        d.open = false;
        await this.taskLoadResults();
        await this.taskLoadList(true);
      } catch (e) {
        d.err = "无法重命名：" + this.errText(e);
      } finally { d.busy = false; }
    },
    taskResultThumb(r) {
      /* v4.58：优先用任务级封面帧（C1-4），缺省回退首段缩略图 */
      if (r && r.cover) return "/api/results/" + r.id + "/cover";
      const seg = (r.segments || []).find(s => s.media_id);
      return seg ? "/api/thumb/" + seg.media_id : PLACEHOLDER;
    },
    taskPreview(r, ev) {
      const src = ev && ev.currentTarget ? ev.currentTarget : null;
      this.taskPreviewItem = r;
      this.taskPreviewSegOn = -1;
      /* v4.40：打开直接出弹窗（不做卡片共享元素）；关闭仍从弹窗回缩到卡片 */
      this._sharedSrc = src || null;
    },
    taskPreviewSeek(i) {
      const segment = this.taskPreviewSegs[i];
      if (segment) this.$refs.pvVideo?.seek(segment.cumStart);
    },
    /* v4.64：底部 Toast 退役——所有临时状态（成功 / 信息 / 失败）统一进侧栏黑卡回执，
       黑卡被弹窗 / 抽屉遮挡或筛选栏收起时由 .bc-notice 浮层形态补位（同一份数据、同一 4s）。 */
    showToast(msg, type = "info") {
      this.bcSetReceipt(msg, this.nav, type);
    },

    /* ---------- v4.30 侧栏黑卡状态机（紧凑 / 展开 / 回执） ---------- */
    bcToken(name, fallback) {
      try {
        const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
        return v || fallback;
      } catch (e) { return fallback; }
    },
    bcTokenMs(name, fallback) {
      const n = parseFloat(this.bcToken(name, ""));
      return isNaN(n) ? fallback : n;
    },
    /* 显示一条回执（4s 后自动回落）；同一时间只有一条。
       kind：ok（对勾）/ info（i）/ err（警示）——图标 + 文字双编码，不用彩色。 */
    /* 浮层黑卡的定位：默认贴黑卡原位；出片中/导入中改为叠在黑卡上方 8px（不盖住进度与入口） */
    syncBcNoticePos() {
      const el = this.$refs.bc;
      const n = this.$refs.bcNotice;
      if (!el || !n) return;
      if (!this.sideVisible) { n.style.left = ""; n.style.width = ""; n.style.bottom = ""; return; }
      const r = el.getBoundingClientRect();
      const vh = window.innerHeight || document.documentElement.clientHeight;
      n.style.left = r.left + "px";
      n.style.width = r.width + "px";
      n.style.bottom = (this.bcFloatStack ? Math.max(8, vh - r.top + 8) : Math.max(8, vh - r.bottom)) + "px";
    },
    bcSetReceipt(text, nav, kind = "ok") {
      if (!text) return;
      const k = kind === "err" ? "err" : kind === "ok" ? "ok" : "info";
      this.bcReceipt = { nav: nav || this.nav, text: String(text), kind: k };
      if (this._bcReceiptT) clearTimeout(this._bcReceiptT);
      this._bcReceiptT = setTimeout(() => {
        this._bcReceiptT = null;
        this.bcReceipt = null;
      }, this.bcTokenMs("--t-bc-receipt", 4000));
    },
    bcClearReceipt() {
      if (this._bcReceiptT) { clearTimeout(this._bcReceiptT); this._bcReceiptT = null; }
      this.bcReceipt = null;
    },
    /* 回执里的文字入口：切到对应筛选 / 打开补候选弹窗 / 看队列 */
    bcAction() {
      const v = this.bcView;
      if (this.nav === "lib") {
        if (this.importError) { this.importError = null; return; }
        if (this.status !== v.key && this.pathIssues.some(x => x.key === v.key)) this.setStatus(v.key);
        return;
      }
      if (this.nav === "fw") {
        const slot = this.fwDetail && this.fwDetail.slots.find(s => !s.candidates.length);
        if (slot) this.fwSelectSlot(slot.id);
        this.fwOpenPicker();
        return;
      }
      if (v.key === "fail") { this.setTaskStatus("error"); this.taskTab = "q"; return; }
      this.taskTab = "q";
    },
    /* 预计剩余时间：按本次出片已用时间与进度推算（前端近似） */
    bcEta(t, p) {
      if (!(t?.total > 0) || !(p > 0) || p >= 1) return "";
      const since = this._bcRunSince[t.id];
      if (!since) return "";
      const remain = Math.max(0, Math.round((Date.now() - since) / 1000 * (1 - p) / p));
      return String(Math.floor(remain / 60)).padStart(2, "0") + ":" + String(remain % 60).padStart(2, "0");
    },
    /* 高度形变：先量旧高 → 渲染后量新高 → WAAPI 弹簧过渡 + 内容淡入 */
    bcMorph(oldH, instant) {
      const el = this.$refs.bc;
      if (!el) return;
      const rows = this.$refs.bcRows;
      if (this._bcAnim) { const a = this._bcAnim; this._bcAnim = null; try { a.cancel(); } catch (e) {} }
      if (!oldH || !el.offsetWidth) { el.style.height = "auto"; return; }
      el.style.willChange = "height";
      el.style.height = oldH + "px";
      el.style.height = "auto";
      const newH = el.offsetHeight;
      el.style.height = oldH + "px";
      if (instant || Math.abs(newH - oldH) < 0.5) {
        el.style.height = "auto";
        el.style.willChange = "";
        return;
      }
      const anim = el.animate(
        [{ height: oldH + "px" }, { height: newH + "px" }],
        { duration: this.bcTokenMs("--t-bc", 380), easing: this.bcToken("--ease-bc", "cubic-bezier(.34,1.4,.64,1)"), fill: "both" }
      );
      this._bcAnim = anim;
      const commit = () => {
        if (this._bcAnim !== anim) return;
        this._bcAnim = null;
        el.style.height = newH + "px";
        try { anim.cancel(); } catch (e) {}
        el.style.height = "auto";
        el.style.willChange = "";
      };
      anim.onfinish = commit;
      anim.oncancel = commit;
      if (rows) {
        rows.animate(
          [{ opacity: 0, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }],
          { duration: this.bcTokenMs("--t-bc-in", 220), delay: this.bcTokenMs("--t-bc-delay", 80), easing: "cubic-bezier(.22,1,.36,1)" }
        );
      }
    },
  },
});

/* v-clickable：给非 <button> 的可点击元素补键盘语义（Enter / Space 触发 click）。
   元素自带 role/tabindex 时以自带为准；子元素内的按键不冒泡触发父级。 */
app.directive("clickable", {
  mounted(el) {
    if (!el.getAttribute("role")) el.setAttribute("role", "button");
    if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "0");
    el.addEventListener("keydown", (e) => {
      if (e.target !== el) return;
      if (e.key === "Enter" || e.key === " " || e.key === "Spacebar") {
        e.preventDefault();
        el.click();
      }
    });
  },
});

/* v0.9.2 Margin 授权：激活页组件（启动门禁与试用浮层共用同一张激活页；SDK 联网调用在壳侧） */
app.component("license-panel", {
  template: "#license-panel-tpl",
  props: {
    mode: { type: String, default: "gate" },
    reason: { type: String, default: "" },
    detail: { type: String, default: "" },
    meta: { type: Object, default: null },
    trialText: { type: String, default: "" },
    trialEndText: { type: String, default: "" },
    trialEnded: { type: Boolean, default: false },
    licensed: Boolean,
    preview: Boolean,
    offlineEndText: String,
    seatCount: Number,
  },
  emits: ["activated", "close", "busy"],
  data() {
    return {
      code: "", busy: false, error: "", errorWarn: false, manageUrl: "",
      success: false, seats: 0, deviceName: "", unavailable: false,
    };
  },
  watch: {
    busy(v) { this.$emit("busy", !!v); },
  },
  computed: {
    panelTitle() {
      if (this.preview) return "开发预览";
      if (this.success) return "激活成功";
      if (this.licensed) return "已激活";
      if (this.reason === "trial_ended" || this.trialEnded) return "试用已结束";
      if (this.mode === "gate") return "WAMX 需要激活";
      return /Mac/i.test(navigator.platform) ? "激活这台 Mac" : "激活这台电脑";
    },
    codeLength() {
      return window.WAMX_License.normalizeCode(this.code).length;
    },
    canSubmit() {
      return !this.licensed && !this.busy && !this.success && !this.unavailable &&
        !!window.WAMX_License && window.WAMX_License.codeComplete(this.code);
    },
  },
  mounted() {
    const L = window.WAMX_License;
    if (this.meta) this.applyMeta(this.meta);
    else L.bridge().meta().then(m => this.applyMeta(m)).catch(() => {});
    /* 启动原因：只有门禁页显示；no_code 不显示错误（只留输入框） */
    if (this.mode === "gate" && this.reason && this.reason !== "no_code") {
      this.error = L.reasonText(this.reason);
      this.errorWarn = L.reasonWarn(this.reason);
      if (this.reason === "unavailable") {
        this.unavailable = true;
        if (this.detail) this.error += "（" + this.detail + "）";
      }
    }
    document.addEventListener("keydown", this.onPanelKeydown, true);
    this.$nextTick(() => (this.$refs.codeInput || this.$refs.closeButton)?.focus());
  },
  beforeUnmount() {
    document.removeEventListener("keydown", this.onPanelKeydown, true);
  },
  methods: {
    applyMeta(meta) {
      if (!meta) return;
      this.deviceName = String(meta.device_name || "");
      if (!this.licensed && meta.last_code) this.code = window.WAMX_License.formatCode(meta.last_code);
    },
    onCodeInput(e) {
      const L = window.WAMX_License;
      const el = e.target;
      const res = L.formatCodeWithCaret(el.value, el.selectionStart);
      this.code = res.value;
      this.error = "";
      this.errorWarn = false;
      this.manageUrl = "";
      this.$nextTick(() => {
        try { el.value = this.code; el.setSelectionRange(res.caret, res.caret); } catch (err) {}
      });
    },
    submit() {
      if (!this.canSubmit) return;
      const L = window.WAMX_License;
      const self = this;
      this.busy = true;
      this.error = "";
      this.errorWarn = false;
      this.manageUrl = "";
      L.bridge().activate(this.code).then(function (res) {
        self.busy = false;
        if (!res || res.ok !== true) {
          self.error = L.activateFailureText(res && res.failure);
          if (res && res.failure === "seats_full" && res.manage_url) self.manageUrl = String(res.manage_url);
          return;
        }
        self.success = true;
        self.seats = Number(res.seats) || 0;
        self.$emit("activated", { seats: self.seats, offline_until: res.offline_until });
      }).catch(function (err) {
        self.busy = false;
        self.error = L.reasonText("unavailable");
        self.unavailable = true;
      });
    },
    openShop() { window.WAMX_License.openExternal(window.WAMX_License.SHOP_URL); },
    openManage() { if (this.manageUrl) window.WAMX_License.openExternal(this.manageUrl); },
    close() { if (!this.busy) this.$emit("close"); },
    onPanelKeydown(e) {
      /* 浮层：Esc 关闭（进行中不可关）；键盘输入不外漏到主界面（主界面另用 inert + 全局守卫） */
      if (this.mode !== "overlay" || !this.$el.getClientRects().length) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (!this.busy) this.$emit("close");
      }
    },
  },
});

// 音乐预览按可见行加载。最多同时解析两首，快速滚过或切换视图时跳过已离屏行。
{
  const queued = new Map();
  const active = new Set();
  const pump = async () => {
    while (active.size < 2 && queued.size) {
      const [el, { track, owner }] = queued.entries().next().value;
      queued.delete(el);
      const id = track.id;
      if (active.has(id) || owner.musicPreviews[id] || !el.isConnected) continue;
      active.add(id);
      try {
        const data = await owner.api("/api/music/" + id + "/preview");
        const path = data.wave.map((v, i) => {
          const h = Math.max(1, Math.round(v * .14));
          return "M" + (i * 4 + 2) + " " + (16 - h) + "v" + (h * 2);
        }).join("");
        owner.musicPreviews[id] = { path, cover: data.cover, bpm: data.bpm };
      } catch (e) { /* 单曲解析失败仍允许试听和编辑 */ }
      finally { active.delete(id); }
    }
  };
  const observer = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(entries => {
    for (const entry of entries) {
      const el = entry.target;
      if (entry.isIntersecting && el.musicPreview) queued.set(el, el.musicPreview);
      else queued.delete(el);
    }
    for (let worker = 0; worker < 2; worker++) pump();
  });
  app.directive("music-preview", {
    mounted(el, binding) {
      if (!observer || !binding.value.exists) return;
      el.musicPreview = { track: binding.value, owner: binding.instance };
      observer.observe(el);
    },
    unmounted(el) {
      observer?.unobserve(el);
      queued.delete(el);
      delete el.musicPreview;
    },
  });
}

app.mount("#app");

/* v4.70：全局滚动条「滚动时出现、停手隐藏」。
   任意滚动容器（内容纸 / 筛选栏 / 抽屉表单 / 弹窗…）滚动时，给 <html> 加
   .is-scrolling；900ms 内无新滚动就移除，让 ::-webkit-scrollbar-thumb 淡出。
   scroll 事件不冒泡，但捕获阶段能覆盖所有后代滚动容器。 */
(function () {
  let timer = 0;
  const show = () => {
    document.documentElement.classList.add("is-scrolling");
    clearTimeout(timer);
    timer = setTimeout(() => document.documentElement.classList.remove("is-scrolling"), 900);
  };
  window.addEventListener("scroll", show, { passive: true, capture: true });
  window.addEventListener("wheel", show, { passive: true, capture: true });
  window.addEventListener("touchmove", show, { passive: true, capture: true });
})();
