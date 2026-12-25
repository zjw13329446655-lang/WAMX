/* 只为本次片段预检目录。确认与重试均不写入任务默认位置。 */
const clipExportWorkspace = {
  data() { return { clipExport: null }; },
  computed: {
    clipExportBusy() {
      const d = this.clipExport;
      return !!d && (d.starting || ["queued", "running", "cancelling"].includes(d.job?.state));
    },
    clipExportState() {
      const d = this.clipExport;
      if (d?.starting) return "正在提交…";
      if (d?.cancelling) return "正在取消…";
      return {
        queued: "等待导出", running: "正在导出", cancelling: "正在取消…",
        cancelled: "已取消导出", failed: "导出失败", done: "导出完成",
      }[d?.job?.state] || "";
    },
    canPickExportFolder() { return !!window.__TAURI__?.core?.invoke; },
  },
  beforeUnmount() { clearTimeout(this.clipExport?.timer); },
  methods: {
    clipExportSize(bytes) { return bytes < 1048576 ? Math.ceil(bytes / 1024) + " KB" : this.fmtSize(bytes); },
    openClipExport(media) {
      if (!media?.id || this.clipExport) return;
      this.libMenu = "";
      const name = (media.name || "片段").replace(/\.mp4$/i, "")
        .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "-").replace(/^[. ]+|[. ]+$/g, "");
      const chars = Array.from(name).slice(0, 120);
      const encoder = new TextEncoder();
      while (encoder.encode(chars.join("")).length > 240) chars.pop();
      this.clipExport = {
        media, name: chars.join("").replace(/[. ]+$/g, "") || "片段", directory: "",
        preview: null, job: null, timer: null, seq: 0, error: "", picking: false,
        checking: false, starting: false, cancelling: false, lost: false, focus: document.activeElement,
      };
    },
    closeClipExport() {
      const d = this.clipExport;
      if (!d || d.picking || (this.clipExportBusy && !d.lost)) return;
      this.clipExport = null;
      clearTimeout(d.timer);
      this.$nextTick(() => d.focus?.focus?.());
    },
    async pickExportFolder() {
      const d = this.clipExport;
      d.picking = true;
      try {
        const path = await window.__TAURI__.core.invoke("plugin:dialog|open", {
          options: { title: "选择本次 MP4 的保存位置", directory: true, multiple: false, canCreateDirectories: true },
        });
        if (path && d === this.clipExport) {
          d.directory = path;
          this.previewClipExport(0);
        }
      } catch {
        d.error = "未能打开文件夹选择器，请粘贴完整目录路径。";
      } finally { d.picking = false; }
    },
    previewClipExport(delay = 250) {
      const d = this.clipExport;
      if (!d || this.clipExportBusy) return;
      const seq = ++d.seq;
      clearTimeout(d.timer);
      d.error = "";
      d.job = d.preview = null;
      d.checking = !!(d.directory.trim() && d.name.trim());
      if (!d.checking) return;
      d.timer = setTimeout(async () => {
        try {
          const preview = await this.api("/api/clip-exports/preview", {
            method: "POST", body: { media_id: d.media.id, directory: d.directory, name: d.name },
          });
          if (seq === d.seq) d.preview = preview;
        } catch (e) {
          if (seq === d.seq) d.error = this.errText(e);
        } finally {
          if (seq === d.seq) d.checking = false;
        }
      }, delay);
    },
    async startClipExport() {
      const d = this.clipExport;
      if (!d?.preview?.enough || d.picking || d.job || this.clipExportBusy) return;
      d.starting = true;
      d.error = "";
      try {
        d.job = await this.api("/api/clip-exports/start", { method: "POST", body: { token:d.preview.token } });
      } catch (e) {
        // 丢失确认回执时沿用同一令牌，避免再次编码。
        if (e.status) d.preview = null;
        d.error = this.errText(e);
      } finally {
        d.starting = false;
        this.pollClipExport(d);
        this.$nextTick(() => this.focusFirstInModal());
      }
    },
    pollClipExport(d) {
      if (this.clipExport !== d || !this.clipExportBusy) return;
      const seq = ++d.seq;
      clearTimeout(d.timer);
      d.timer = setTimeout(async () => {
        try {
          const job = await this.api("/api/clip-exports/" + d.job.job_id);
          if (seq !== d.seq) return;
          d.job = job;
          d.lost = false;
          d.error = "";
          if (!this.clipExportBusy) this.$nextTick(() => this.focusFirstInModal());
        } catch (e) {
          if (seq !== d.seq) return;
          d.lost = true;
          d.error = this.errText(e) + " 暂时无法确认导出状态，请先核对目标目录。";
          if (e.status === 404) return;
        }
        this.pollClipExport(d);
      }, d.lost ? 1500 : 300);
    },
    async cancelClipExport() {
      const d = this.clipExport;
      if (!d?.job || d.cancelling) return;
      ++d.seq;
      clearTimeout(d.timer);
      d.cancelling = true;
      try {
        d.job = await this.api("/api/clip-exports/" + d.job.job_id + "/cancel", { method: "POST" });
      } catch (e) { d.error = this.errText(e); }
      finally {
        d.cancelling = false;
        this.pollClipExport(d);
        this.$nextTick(() => this.focusFirstInModal());
      }
    },
    async openClipExportFolder() {
      const d = this.clipExport;
      try { await this.api("/api/clip-exports/" + d.job.job_id + "/open", { method:"POST" }); }
      catch (e) { d.error = this.errText(e); }
    },
  },
};
