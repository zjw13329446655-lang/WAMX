/* 输出与包装。预设是可复用的设置快照，素材加字、批次/单条/片段覆盖属于本次任务。 */
const packFields = [
  "taskVary", "taskVaryLevels", "taskNamePreset", "taskNameTpl", "taskAudioNorm",
  "taskFill", "taskCoverMode", "taskCoverSec", "taskWatermark", "taskWmScale",
  "taskWmOpacity", "taskCta", "taskMusic", "taskSubtitle",
];
const packCopy = value => JSON.parse(JSON.stringify(value));
function packSnapshot(form) {
  const fields = Object.fromEntries(packFields.map(key => [key, form[key]]));
  const { batch, singles, clips, ...music } = form.taskMusic;
  return packCopy({ ...fields, taskMusic: music });
}
function packTemplate(settings) {
  if (settings.taskNamePreset === "custom") return settings.taskNameTpl.trim();
  return ({ date: "{日期}_{框架}_{序号}_{比例}", short: "{框架}_{比例}_{序号}" })[settings.taskNamePreset]
    || "{框架}_{序号}_{比例}";
}
const packPresets = {
  data() {
    return {
      packStore: { revision: 0, profiles: [], bindings: {} }, packLoaded: false,
      packBusy: false, packLoadError: "", packScope: "", packDrafts: {}, packDefaults: null,
    };
  },
  created() { this.packDefaults = packSnapshot(this); },
  computed: {
    packProfiles() { return this.packStore.profiles; },
    packBoundId() { return this.packStore.bindings[this.packScope || "global"] || ""; },
    packBound() { return this.packProfiles.find(p => p.id === this.packBoundId); },
    packEditing() { return packSnapshot(this); },
    packDirty() {
      const saved = this.packBound?.settings || (this.packScope ? this.packSettingsFor("") : this.packDefaults);
      return JSON.stringify(this.packEditing) !== JSON.stringify(saved);
    },
    packHasOverrides() { return this.musicSingleItems.some(f => this.hasPackOverride(f.id)); },
    packScopeSummary() {
      const count = this.musicSingleItems.filter(f => this.hasPackOverride(f.id)).length;
      const current = this.taskFws.find(f => String(f.id) === this.packScope);
      return [count && count + " 个框架单独设置", current && "当前框架 " + current.name].filter(Boolean).join(" · ");
    },
    packEditingFrameworks() {
      return this.musicSingleItems.filter(f => !this.packScope || String(f.id) === this.packScope);
    },
    packUsesMusic() {
      return this.musicSingleItems.some(f => this.packSettingsFor(f.id).taskMusic.enabled);
    },
  },
  methods: {
    // 只读取表单。组装请求时切换界面会丢失输入焦点，并使 Vue watcher 错认作用户编辑。
    packSettingsFor(scope, includeEditor = true) {
      scope = String(scope);
      if (includeEditor && scope === this.packScope) return this.packEditing;
      const key = scope || "global";
      return this.packDrafts[key]
        || this.packProfiles.find(p => p.id === this.packStore.bindings[key])?.settings
        || (scope ? this.packSettingsFor("") : this.packDefaults);
    },
    hasPackOverride(fid) {
      const key = String(fid);
      return !!this.packStore.bindings[key] || (this.packScope === key ? this.packDirty : !!this.packDrafts[key]);
    },
    packScopeLabel(fid) {
      const key = String(fid);
      if (this.packScope === key ? this.packDirty : this.packDrafts[key]) return "单独草稿";
      return this.packProfiles.find(p => p.id === this.packStore.bindings[key])?.name || "";
    },
    restorePackForm() {
      const settings = packCopy(this.packSettingsFor(this.packScope, false));
      const { batch, singles, clips } = this.taskMusic;
      Object.assign(settings.taskMusic, { batch, singles, clips });
      this.stopAudition();
      for (const key of packFields) this[key] = settings[key];
      this.namePicker = null;
      this.subRefIdx = 0;
      this.taskMusicScope = "global";
      this.refreshNamePreview();
    },
    switchPackScope(scope) {
      if (scope === this.packScope) return;
      const key = this.packScope || "global";
      if (this.packDirty) this.packDrafts[key] = this.packEditing;
      else delete this.packDrafts[key];
      this.packScope = scope;
      this.restorePackForm();
    },
    async loadPackPresets() {
      if (this.packBusy) return;
      this.packBusy = true;
      try {
        const saved = await this.api("/api/settings/pack-presets");
        // 其他窗口先保存时，重读不能覆盖当前未保存的包装草稿。
        if (this.packDirty) this.packDrafts[this.packScope || "global"] = this.packEditing;
        this.packStore = saved;
        this.packLoadError = "";
        this.packLoaded = true;
        this.restorePackForm();
      } catch (e) {
        this.packLoadError = this.errText(e, "无法读取预设，请重试");
      } finally { this.packBusy = false; }
    },
    async writePackStore(next, message, restore = true) {
      if (this.packBusy || this.packLoadError) return;
      this.packBusy = true;
      const key = this.packScope || "global";
      const previous = this.packEditing;
      try {
        const saved = await this.api("/api/settings/pack-presets", { method: "PUT", body: next });
        this.packStore = saved;
        if (restore) {
          delete this.packDrafts[key];
          if (previous === this.packEditing && key === (this.packScope || "global")) this.restorePackForm();
        }
        this.showToast(message, "ok");
      } catch (e) {
        if (e.status === 409) this.packLoadError = "预设已在其他窗口更新，请重新读取";
        this.showToast(this.errText(e, "无法写入预设"), "err");
      } finally { this.packBusy = false; }
    },
    async applyPackPreset(id) {
      if (this.packDirty && !await this.askConfirm({ type: "info", title: "替换当前设置",
          msg: "当前范围未保存的包装改动将被替换。", okText: "替换" })) {
        this.$forceUpdate();
        return;
      }
      const next = packCopy(this.packStore);
      const key = this.packScope || "global";
      if (id) next.bindings[key] = id;
      else delete next.bindings[key];
      await this.writePackStore(next, id ? "已应用预设" : this.packScope ? "已跟随统一设置" : "已恢复系统默认");
    },
    async savePackPreset() {
      const name = await this.askName({ title: "保存为预设", label: "预设名称（最多 40 字）", okText: "保存并应用" });
      if (!name) return;
      const next = packCopy(this.packStore);
      const id = newSelectionSeed();
      next.profiles.push({ id, name, settings: this.packEditing });
      next.bindings[this.packScope || "global"] = id;
      await this.writePackStore(next, "已保存并应用预设");
    },
    async updatePackPreset() {
      if (!this.packBound || !await this.askConfirm({ type: "info", title: "更新预设",
          msg: "所有使用「" + this.esc(this.packBound.name) + "」的框架都将使用新设置。", okText: "更新" })) return;
      const next = packCopy(this.packStore);
      next.profiles.find(p => p.id === this.packBoundId).settings = this.packEditing;
      await this.writePackStore(next, "预设已更新");
    },
    async renamePackPreset() {
      if (!this.packBound) return;
      const name = await this.askName({ title: "重命名预设", label: "预设名称（最多 40 字）",
        value: this.packBound.name, okText: "保存" });
      if (!name || name === this.packBound.name) return;
      const next = packCopy(this.packStore);
      next.profiles.find(p => p.id === this.packBoundId).name = name;
      await this.writePackStore(next, "预设已重命名", false);
    },
    async deletePackPreset() {
      if (!this.packBound || !await this.askConfirm({ title: "删除预设", okText: "删除",
          msg: "删除「" + this.esc(this.packBound.name) + "」并解除所有绑定。相关框架将跟随统一设置，统一设置若使用此预设将恢复默认。" })) return;
      const next = packCopy(this.packStore);
      next.profiles = next.profiles.filter(p => p.id !== this.packBoundId);
      for (const key of Object.keys(next.bindings)) {
        if (next.bindings[key] === this.packBoundId) delete next.bindings[key];
      }
      await this.writePackStore(next, "预设已删除");
    },
  },
};
