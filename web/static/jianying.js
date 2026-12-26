/* 剪映工程只在用户确认后入队。保留本次会话的批次，切页不变更队列，
   不往浏览器存储写素材路径，不在重载后恢复自动派发。 */
const jianyingWorkspace = {
  data() {
    return {
      jyPanel: "", jyCheck: null, jyJobs: [],
      jyTimer: null, jyPolling: false, jySending: "", jyConfirming: false, jyNextAt: 0, jyStopped: false,
    };
  },
  computed: {
    /* G6 · 21 (09·21) 剪映后台队列摘要与预检阻断/警告统计 */
    uiJySummary() {
      let pending = 0, sent = 0, failed = 0, cancelled = 0, ready = 0;
      for (const job of (this.jyJobs || [])) {
        for (const it of (job.items || [])) {
          if (job.lost || it.state === "unknown" || it.state === "failed" || it.error) failed++;
          else if (this.jyActive(job, it)) pending++;
          else if (it.state === "sent") sent++;
          else if (it.state === "cancelled") cancelled++;
          else ready++;
        }
      }
      const text = pending ? "待处理 " + pending + " 条"
        : failed ? failed + " 条待核对"
        : ready ? "待手动导入 " + ready + " 条"
        : sent ? "已发起 " + sent + " 条" : "已取消 " + cancelled + " 条";
      return { text, pending, sent, failed };
    },
    uiJyCheckCounts() {
      const items = (this.jyCheck && this.jyCheck.items) || [];
      let blocked = 0, warned = 0, clean = 0;
      for (const it of items) {
        if (it.error) blocked++;
        else if (it.warnings && it.warnings.length) warned++;
        else clean++;
      }
      return { blocked, warned, clean };
    },

    jyDesktop() {
      return this.isDesktopShell() && typeof window.__TAURI__?.core?.invoke === "function";
    },
    jyUsable() { return this.jyCheck?.items.filter(item => !item.error).length || 0; },
    jyNeedsAck() {
      return !!this.jyCheck?.items.some(item => !item.error && item.warnings?.length);
    },
    jyCanStart() {
      const c = this.jyCheck;
      return !!c?.token && !c.loading && !c.starting && !c.error && !!this.jyUsable &&
        !this.jyNoSpace && (!this.jyNeedsAck || c.acknowledged);
    },
    jyReport() {
      // 有问题的条目放到报告前面，提交与发送仍按最初的选择顺序。
      const priority = item => item.error ? 2 : item.warnings?.length ? 1 : 0;
      return [...(this.jyCheck?.items || [])].sort((a, b) => priority(b) - priority(a));
    },
    jyNoSpace() { return this.jyCheck?.total_bytes > this.jyCheck?.free_bytes; },
    jyPending() {
      return this.jyJobs.reduce((sum, job) => sum + job.items.filter(item => this.jyActive(job, item)).length, 0);
    },
  },
  beforeUnmount() {
    this.jyStopped = true;
    clearTimeout(this.jyTimer);
  },
  methods: {
    jyAuto(job, item) {
      return this.jyDesktop && !job.paused && item.state === "ready" && !item.error
        && !job.attempted[item.id] && !job.cancelling[item.id];
    },
    jyActive(job, item) {
      return !job.lost && (["queued", "packing", "dispatching", "unknown"].includes(item.state)
        || !!job.cancelling[item.id]
        || this.jyAuto(job, item) || this.jySending === job.job_id + "/" + item.id);
    },
    jyManual(job, item) {
      return this.jyDesktop && !job.lost && ["ready", "sent"].includes(item.state)
        && !job.cancelling[item.id] && !job.cancellingRest && !this.jyAuto(job, item);
    },
    jyCanCancel(job, item) {
      return !job.lost && ["queued", "packing", "ready"].includes(item.state)
        && !job.cancelling[item.id] && this.jySending !== job.job_id + "/" + item.id;
    },
    jyStatus(job, item) {
      if (job.lost) return "队列不可用，状态待核对";
      if (job.cancelling[item.id]) return "正在取消…";
      if (this.jySending === job.job_id + "/" + item.id) return "正在发起导入…";
      if (item.state === "sent" && item.error) return "导入请求待核对";
      return {
        queued: "排队中", packing: "正在打包", ready: "工程已生成",
        dispatching: "等待系统回执", sent: "已发起导入", failed: "失败", cancelled: "已取消",
      }[item.state] || "状态待核对";
    },
    jyQueue() {
      this.jyPanel = "queue";
      this.jyCheck = null;
      this.$nextTick(() => this.focusFirstInModal());
    },
    jyClose() {
      if (this.jyCheck?.starting) return;
      if (this.jyCheck?.fromQueue) return this.jyQueue();
      this.jyPanel = "";
      this.jyCheck = null;
      if (this.taskPreviewItem) this.$nextTick(() => this.$refs.jyPreviewButton?.focus());
    },
    async jyPreview(tid, selected) {
      if (!tid || !selected?.length || this.jyCheck?.starting || this.jyCheck?.loading) return;
      const ids = [...new Set(selected)];
      this.$refs.pvVideo?.pause();
      const related = this.jyJobs.filter(job => job.task_id === tid);
      if (related.some(job => job.items.some(item => ids.includes(item.id) && this.jyActive(job, item)))) {
        this.jyQueue();
        this.showToast("所选成片中有项目正在处理，请先查看剪映队列。");
        return;
      }
      const repeat = related.some(job => job.items.some(item => ids.includes(item.id) && !!item.path));
      const fromQueue = this.jyPanel === "queue" || !!this.jyCheck?.fromQueue;
      this.jyCheck = { tid, ids, repeat, fromQueue, items: [], acknowledged: false, loading: true, starting: false, error: "" };
      const check = this.jyCheck;
      this.jyPanel = "preview";
      this.$nextTick(() => this.focusFirstInModal());
      try {
        const data = await this.api("/api/tasks/" + tid + "/jianying/preview", {
          method: "POST", body: { ids },
        });
        Object.assign(check, data);
      } catch (e) { check.error = this.errText(e); }
      finally { check.loading = false; }
    },
    async jyStart() {
      const check = this.jyCheck;
      if (!this.jyCanStart) return;
      check.starting = true;
      try {
        const data = await this.api("/api/tasks/" + check.tid + "/jianying/start", {
          method: "POST", body: { ids: check.ids, token: check.token },
        });
        if (!this.jyJobs.some(j => j.job_id === data.job_id)) {
          this.jyJobs.unshift({
            ...data, paused: !this.jyDesktop, attempted: {}, cancelling: {}, issues: {},
            cancellingRest: false, lost: false,
            refresh: true, error: "", revision: 0,
          });
        }
        this.jyQueue();
        this.jyWake();
      } catch (e) { check.error = this.errText(e); }
      finally { check.starting = false; }
    },
    jyWake(delay = 0) {
      if (this.jyStopped || this.jyPolling) return;
      clearTimeout(this.jyTimer);
      this.jyTimer = setTimeout(() => this.jyTick(), delay);
    },
    async jyTick() {
      if (this.jyPolling || this.jyStopped) return;
      this.jyPolling = true;
      try {
        for (const job of [...this.jyJobs].reverse()) {
          if (!job.refresh) continue;
          const revision = job.revision;
          try {
            const data = await this.api("/api/jianying/" + job.job_id);
            if (job.revision !== revision) continue;
            job.items = data.items;
            job.error = "";
            // 打包中取消只代表收到请求。工作线程退出前保留「正在取消」。
            for (const item of job.items) {
              if (job.cancelling[item.id] === "accepted" && !["queued", "packing"].includes(item.state)) {
                delete job.cancelling[item.id];
              }
            }
            job.refresh = job.items.some(item => this.jyActive(job, item)) || Object.keys(job.cancelling).length > 0;
          } catch (e) {
            if (job.revision !== revision) continue;
            job.error = this.errText(e);
            job.paused = true;
            if (e.status === 404) {
              job.lost = true;
              job.refresh = false;
              job.error = "队列不可用，请按原路径检查工程包，并在剪映查看导入状态。";
            }
          }
        }
        // 一次只交给系统一个工程。轮询仅用于读队列状态，不据此推断导入结果。
        if (!this.jySending && !this.jyConfirming && !this.jyStopped && Date.now() >= this.jyNextAt) {
          for (const job of [...this.jyJobs].reverse()) {
            const next = job.items.find(item => this.jyAuto(job, item));
            if (!next) continue;
            this.jyDispatch(job, next);
            break;
          }
        }
      } finally {
        this.jyPolling = false;
        const active = this.jyJobs.filter(job => job.refresh);
        if (active.length) this.jyWake(active.every(job => job.error) ? 4000 : 800);
      }
    },
    async jyDispatch(job, item, manual = false) {
      if (!this.jyDesktop || this.jyStopped || this.jySending || this.jyConfirming || job.lost || job.cancelling[item.id]) return;
      if (manual) {
        if (!this.jyManual(job, item)) return;
        const { state, error, path } = item;
        this.jyConfirming = true;
        const ok = await this.askConfirm({
          type: "warn", title: "使用现有工程包发送",
          msg: "请先返回剪映首页，并核对任务列表。已导入或正在导入的工程再次发送可能生成重复草稿。",
          okText: "继续发送",
        });
        this.jyConfirming = false;
        this.$nextTick(() => this.focusFirstInModal());
        if (!ok || this.jySending || this.jyStopped || job.lost) return;
        const current = job.items.find(row => row.id === item.id);
        if (!current || !this.jyManual(job, current) || current.state !== state
            || current.error !== error || current.path !== path) {
          this.showToast("工程状态已变化，请核对最新状态后再操作。");
          return;
        }
      } else if (!this.jyAuto(job, item)) return;
      this.jySending = job.job_id + "/" + item.id;
      job.attempted[item.id] = true;
      delete job.issues[item.id];
      try {
        await window.__TAURI__.core.invoke("dispatch_jianying", {
          jobId: job.job_id, rid: item.id, retry: manual,
        });
        // invoke 成功表示系统已接收且后端已确认，不代表剪映完成导入。
        // 轮询可能已替换整行，不能继续显示旧的「继续发送」和「取消」。
        const current = job.items.find(row => row.id === item.id);
        if (current) Object.assign(current, { state: "sent", error: "" });
      } catch (e) {
        // 无法判定系统是否收到时，保留工程、停止本批自动派发。用户仍可逐条继续。
        const current = job.items.find(row => row.id === item.id);
        if (current) current.state = "unknown"; // 本地待核对，下一份有效队列状态到达前不允许重试。
        job.paused = true;
        job.issues[item.id] = typeof e === "string" && /[\u4e00-\u9fff]/.test(e)
          ? e : "无法确认系统派发结果，请先核对剪映任务列表，或改为手动导入。";
      } finally {
        this.jySending = "";
        // 限速仅防止系统短时间堆积多个协议请求，不表示上一个工程已导入。
        this.jyNextAt = Date.now() + 1000;
        job.revision++;
        job.refresh = true;
        this.jyWake();
      }
    },
    async jyCancel(job, item) {
      if (!this.jyCanCancel(job, item)) return;
      job.cancelling[item.id] = true;
      job.attempted[item.id] = true;
      try {
        await this.api("/api/jianying/" + job.job_id + "/" + item.id + "/cancel", { method: "POST" });
        job.cancelling[item.id] = "accepted";
        delete job.issues[item.id];
      } catch (e) {
        delete job.cancelling[item.id];
        const current = job.items.find(row => row.id === item.id);
        if (current) current.state = "unknown";
        this.showToast(this.errText(e), "err");
      } finally {
        job.revision++;
        job.refresh = true;
        if (!job.cancellingRest) this.jyWake();
      }
    },
    async jyCancelRest(job) {
      if (job.cancellingRest) return;
      job.cancellingRest = true;
      job.paused = true;
      try {
        for (const item of job.items) {
          if (this.jyCanCancel(job, item)) await this.jyCancel(job, item);
        }
      } finally {
        job.cancellingRest = false;
        this.jyWake();
      }
    },
    async jyOpen(job, item) {
      try {
        await this.api("/api/jianying/" + job.job_id + "/" + item.id + "/open", { method: "POST" });
      } catch (e) { this.showToast(this.errText(e), "err"); }
    },
  },
};
