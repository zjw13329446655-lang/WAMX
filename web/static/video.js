/* 视频的时间轴统一从物理源计时，显示和输入以百分秒计。音乐仍沿用原控件。 */
function videoCs(seconds) {
  return Math.round(Number(seconds) * 100 + 1e-8);
}
function videoClock(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds)) || seconds < 0) return "--:--.--";
  const cs = videoCs(seconds);
  const two = x => String(x).padStart(2, "0");
  return (cs >= 360000 ? two(Math.floor(cs / 360000)) + ":" : "") +
    two(Math.floor(cs / 6000) % 60) + ":" + two(Math.floor(cs / 100) % 60) + "." + two(cs % 100);
}

// 悬停只使用独立、始终暂停的解码器。连续移动只排最后一个位置，慢盘也不堆积 seek。
function createScrubReader(mediaId) {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.preload = "auto";
  const canvas = document.createElement("canvas");
  let pending, active, timer, timeout, disposed = false, nextAt = 0;
  function dispose() {
    disposed = true;
    clearTimeout(timer);
    clearTimeout(timeout);
    pending = active = null;
    video.onerror = video.onseeked = video.onloadedmetadata = video.onloadeddata = null;
    video.removeAttribute("src");
    video.load();
    canvas.width = canvas.height = 0;
  }
  function draw() {
    if (!active || video.seeking || video.readyState < 2) return;
    clearTimeout(timeout);
    if (!pending && video.videoWidth && video.videoHeight) {
      try {
        const scale = Math.min(1, 300 / video.videoWidth, 180 / video.videoHeight);
        canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
        canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
        canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
        active.render(canvas.toDataURL("image/jpeg", .78));
      } catch { /* 解码或画布不可用时保留当前时间。 */ }
    }
    active = null;
    schedule();
  }
  function schedule() {
    if (disposed || !pending || active || timer || video.readyState < 1) return;
    timer = setTimeout(() => {
      timer = null;
      active = pending;
      pending = null;
      nextAt = performance.now() + 90;
      clearTimeout(timeout);
      timeout = setTimeout(dispose, 3000);
      try {
        video.currentTime = Math.max(0, Math.min(active.sec, video.duration - .001));
        draw();
      } catch { dispose(); }
    }, Math.max(0, nextAt - performance.now()));
  }
  video.onerror = dispose;
  video.onloadedmetadata = schedule;
  video.onloadeddata = video.onseeked = draw;
  timeout = setTimeout(dispose, 3000);
  video.src = "/api/media/" + mediaId + "/file";
  return { mediaId, dispose, get disposed() { return disposed; }, request(sec, render) {
    pending = { sec, render };
    schedule();
  }};
}

// 在子组件内更新时间。正文、网格与侧栏只接收换段事件，播放时不逐帧更新。
const VideoPlayer = {
  template: "#video-player-tpl",
  props: {
    url: String, label: String, poster: String, autoplay: Boolean, silent: Boolean,
    start: { type:Number, default:0 }, end: Number, initial: Number, segments: Array, scrub: Object,
  },
  emits: ["failed", "segment", "scrub-move", "scrub-leave", "position"],
  data() {
    return { t:0, duration:null, playing:false, muted:this.silent, volume:1, fullscreen:false, expanded:false,
      stopAt:null, currentSegment:-1, ready:false };
  },
  computed: {
    limit() { return this.end ?? this.duration; },
    length() { return this.limit == null ? null : Math.max(0, this.limit - this.start); },
    elapsed() { return Math.min(this.length ?? Infinity, Math.max(0, this.t - this.start)); },
  },
  watch: { t(value) { if (this.scrub) this.$emit("position", value); } },
  mounted() {
    this._initial = this.initial ?? this.start;
    this.$refs.video.muted = this.silent;
    document.addEventListener("fullscreenchange", this.fullChange);
    document.addEventListener("webkitfullscreenchange", this.fullChange);
    document.addEventListener("visibilitychange", this.visibility);
  },
  beforeUnmount() {
    document.removeEventListener("fullscreenchange", this.fullChange);
    document.removeEventListener("webkitfullscreenchange", this.fullChange);
    document.removeEventListener("visibilitychange", this.visibility);
    this.pause();
    const v = this.$refs.video;
    v.removeAttribute("src");
    v.load();
  },
  methods: {
    videoClock,
    position() { return this.ready ? this.$refs.video.currentTime : this._initial; },
    loaded() {
      const v = this.$refs.video;
      this.duration = Number.isFinite(v.duration) ? v.duration : null;
      this.ready = true;
      const pendingPreview = this.stopAt;
      this.seek(this._initial);
      this.stopAt = pendingPreview;
      if (this.autoplay && !this._paused && !document.hidden) this.play();
    },
    visibility() {
      if (document.hidden) this.pause();
    },
    tick() {
      const v = this.$refs.video;
      if (!v || !this.ready) return;
      this.t = v.currentTime;
      const end = this.stopAt ?? this.limit;
      if (!v.seeking && end != null && this.t >= end && !v.paused) {
        this.pause();
        if (this.t > end) this.seek(end);
      }
      if (this.segments) {
        // 浏览器回读以微秒为单位，避免在 10/1.04 之类的接缝反复高亮前一段。
        const timestamp = this.t + 1e-6;
        const index = this.segments.findIndex(s => timestamp >= s.cumStart && timestamp < s.cumEnd);
        if (index !== this.currentSegment) {
          this.currentSegment = index;
          this.$emit("segment", index);
        }
      }
    },
    animate() {
      this.tick();
      if (this.$refs.video && !this.$refs.video.paused && !document.hidden)
        this._raf = requestAnimationFrame(this.animate);
    },
    playingChanged() {
      cancelAnimationFrame(this._raf);
      this.playing = !this.$refs.video.paused;
      if (this.playing) this.animate();
      else this.tick();
    },
    pause() {
      this._paused = true;
      cancelAnimationFrame(this._raf);
      this.$refs.video.pause();
      this.stopAt = null;
    },
    play() {
      this._paused = false;
      if (this.limit != null && this.position() >= this.limit) this.seek(this.start);
      this.$refs.video.play().catch(() => { /* 未授权自动播放时保留手动播放按钮。 */ });
    },
    toggle() {
      if (this.$refs.video.paused) this.play();
      else this.pause();
    },
    seek(t) {
      this.stopAt = null;
      const target = Math.min(this.limit ?? Infinity, Math.max(this.start, t));
      if (!Number.isFinite(target)) return;
      if (this.ready) this.$refs.video.currentTime = target;
      else this._initial = target;
      this.t = target;
    },
    preview(start, end) {
      this.pause();
      this.seek(start);
      this.stopAt = end;
      this.play();
    },
    sound() {
      this.muted = this.$refs.video.muted;
      this.volume = this.$refs.video.volume;
    },
    changeVolume(value) {
      this.$refs.video.muted = false;
      this.$refs.video.volume = Number(value);
    },
    fullChange() {
      this.fullscreen = (document.fullscreenElement || document.webkitFullscreenElement) === this.$el;
    },
    async toggleFull() {
      if (this.expanded) { this.expanded = false; return; }
      if (this.fullscreen) {
        try { await (document.exitFullscreen || document.webkitExitFullscreen).call(document); }
        catch { this.fullChange(); }
        return;
      }
      // 保持自定义控制条。嵌入式 WebView 未开放全屏时放大到客户区。
      try { await (this.$el.requestFullscreen || this.$el.webkitRequestFullscreen).call(this.$el); }
      catch { this.expanded = true; }
    },
  },
};

function sourceRange(m) {
  const duration = Number(m.source_duration ?? m.duration);
  const start = m.clip_in ?? m.trim_in ?? 0;
  // 只在回读旧候选时允许收至片尾。新草稿在提交前严格校验。
  const end = Math.min(m.clip_out ?? m.trim_out ?? duration, duration);
  return { start, end, duration };
}

const videoWorkspace = {
  components: { VideoPlayer },
  data() { return { trimDlg:{ open:false } }; },
  computed: {
    reviewMedia() { return this.trimDlg.open ? this.trimDlg.media : this.detail; },
    trimDur() { return this.trimDlg.open ? sourceRange(this.trimDlg.media).duration : 0; },
    trimRange() {
      const d = this.trimDlg;
      const isTime = v => /^\d+(?:\.\d{1,2})?$/.test(v) && Number.isFinite(Number(v));
      if (!isTime(d.inVal) || !isTime(d.outVal)) return null;
      const start = Number(d.inVal);
      const end = d.toEnd ? this.trimDur : Number(d.outVal);
      if (!(end <= this.trimDur && end - start >= .5 - 1e-9)) return null;
      return { start, end };
    },
    trimReplacing() { return !!this.trimDlg.cand && !this.trimDlg.saved.length; },
    trimSelection() {
      const selected = (this.trimDlg.saved || []).filter(x => x.checked);
      return [...new Map(selected.map(x => [x.media.id, x.media])).values()];
    },
    trimDirty() {
      const d = this.trimDlg;
      return d.open && !d.finished && (Number(d.inVal) !== d.reset.start || d.inVal === "" ||
        Number(d.outVal) !== d.reset.end || d.toEnd !== d.reset.toEnd || !!d.letter);
    },
  },
  beforeUnmount() { this.stopTrimStep(); },
  methods: {
    videoClock, videoCs,
    async locateSource(m) {
      if (m.status !== "ok") return this.openRelink(m.id);
      try { await this.api("/api/media/" + m.source_id + "/reveal", { method:"POST" }); }
      catch (e) { this.showToast(this.errText(e), "err"); }
    },
    candidateThumb(c) {
      const id = c.candidate_id ?? c.id;
      const segment = c.clip_in == null && c.trim_in != null && id != null;
      return "/api/thumb/" + c.media_id + (segment ? "?candidate_id=" + id : "");
    },
    hasTrim(c) { return c?.clip_out != null || (c?.trim_in != null && c?.trim_out != null); },
    candEffDur(c) {
      const r = sourceRange(c);
      return r.end - r.start;
    },
    candTrimText(c) {
      if (!this.hasTrim(c)) return "整段";
      const r = sourceRange(c);
      return "取 " + videoClock(r.start) + "–" + videoClock(r.end);
    },
    trimReason(m) {
      if (!m) return "未选中素材";
      if (m.status !== "ok" || m.available === false) return (this.pathLabel(m) || "原片不可用") + "，请重新关联文件夹";
      if (m.split_status === "processing") return "正在拆条，请完成后再裁剪";
      if (!(sourceRange(m).duration >= .5)) return "来源不足 0.50 秒或时长未知";
      return "";
    },
    openTrimDlg(c) {
      this.beginTrim({ ...c, name:c.media_name, id:c.media_id, status:c.media_status }, c);
    },
    openAppendTrim(m) { this.beginTrim(m, null, true); },
    beginTrim(m, cand = null, append = false) {
      const reason = this.trimReason(m);
      this.libMenu = "";
      if (reason) {
        this.showToast(reason, "info");
        if (m && (m.status !== "ok" || m.available === false)) this.openRelink(m.id);
        return;
      }
      const player = this.$refs.detailVideo;
      const origin = player?.position();
      player?.pause();
      const { start, end, duration } = sourceRange(m);
      this.reviewFailed = false;
      this.trimDlg = {
        open:true, cand, media:m, slot:(cand || append) ? this.fwSlot : null, letter:"",
        origin, initial:origin ?? start, saved:[], busy:false, err:"", message:"", finished:false,
      };
      this.resetTrim(start, end, end === duration);
      this.$nextTick(() => this.$refs.reviewStage?.focus());
    },
    resetTrim(start, end, toEnd) {
      const d = this.trimDlg;
      d.inVal = (videoCs(start) / 100).toFixed(2);
      d.outVal = (videoCs(end) / 100).toFixed(2);
      d.toEnd = toEnd;
      d.reset = { start:Number(d.inVal), end:Number(d.outVal), toEnd };
    },
    setTrim(which, value, seek = true, toEnd = false) {
      const d = this.trimDlg;
      if (d.busy || d.finished) return;
      d.err = "";
      d.conflict = null;
      d[which] = String(value);
      if (which === "outVal") {
        // 片尾向上显示为 2.05 时仍取真实的 2.047，明确输入较短的 2.04 则保留。
        d.toEnd = toEnd || (Number(value) > this.trimDur && Number(value) === videoCs(this.trimDur) / 100);
      }
      if (seek && value !== "" && Number.isFinite(Number(value))) {
        this.$refs.detailVideo?.pause();
        this.$refs.detailVideo?.seek(toEnd ? this.trimDur : Number(value));
      }
    },
    trimInput(which) {
      const value = this.trimDlg[which];
      if (/^\d+(\.\d{0,2})?$/.test(value)) this.setTrim(which, Number(value).toFixed(2), true,
        which === "outVal" && this.trimDlg.toEnd);
    },
    trimFieldKey(event, which) {
      if (event.isComposing || event.keyCode === 229 || event.altKey || event.metaKey || event.ctrlKey) return;
      if (event.key === "Enter") this.trimInput(which);
      if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
      event.preventDefault();
      this.stepTrim(which, (event.key === "ArrowUp" ? 1 : -1) * (event.shiftKey ? 10 : 1));
    },
    setTrimCs(which, cs, seek = true) {
      const last = videoCs(this.trimDur);
      cs = Math.max(0, Math.min(last, cs));
      this.setTrim(which, (cs / 100).toFixed(2), seek, which === "outVal" && cs === last);
    },
    trimPoint(which) {
      const player = this.$refs.detailVideo;
      if (!player?.ready) return;
      player.pause();
      this.setTrimCs(which, videoCs(player.position()), false);
    },
    stepTrim(which, delta) {
      const cs = videoCs(this.trimDlg[which]);
      this.setTrimCs(which, (Number.isFinite(cs) ? cs : 0) + delta);
    },
    holdTrimStep(event, which, delta) {
      if (event.button !== 0) return;
      this.stopTrimStep();
      event.currentTarget.setPointerCapture(event.pointerId);
      this.stepTrim(which, delta);
      this._stepTimer = setTimeout(() => {
        this._stepTimer = setInterval(() => this.stepTrim(which, delta), 70);
      }, 420);
    },
    stopTrimStep() { clearTimeout(this._stepTimer); },
    trimWhole() {
      this.setTrimCs("inVal", 0);
      this.setTrimCs("outVal", videoCs(this.trimDur), false);
    },
    previewTrim(range) {
      if (range) this.$refs.detailVideo?.preview(range.start, range.end);
    },
    trimKey(e, editable) {
      const player = this.$refs.detailVideo || this.$refs.pvVideo;
      if (e.key === "Escape" && (player?.fullscreen || player?.expanded)) {
        player.toggleFull(); return true;
      }
      if (!this.trimDlg.open || this.trimDlg.busy || this.confirmDlg.open || this.relinkDlg ||
          this.destination || this.clipExport || editable || e.metaKey || e.ctrlKey || e.altKey ||
          e.target.closest("button:not([role=slider]),a,[role=button]") || this.uiTrimDrag) return false;
      const key = e.key.toLowerCase();
      if (![" ", "i", "o"].includes(key)) return false;
      if (!e.repeat) {
        if (key === " ") player?.toggle();
        else this.trimPoint(key === "i" ? "inVal" : "outVal");
      }
      return true;
    },
    groupText(letter) { return letter ? letter.toUpperCase() + " 组" : "未分配"; },
    async saveTrim(more, allowDuplicate = false) {
      const d = this.trimDlg;
      if (d.busy || d.finished || this.uiTrimDrag || !this.trimRange || this.reviewFailed || this.trimReason(d.media)) return;
      this.$refs.detailVideo?.pause();
      const body = { media_id:d.media.id, ...this.trimRange, to_end:d.toEnd, allow_duplicate:allowDuplicate };
      if (d.slot) body.slot_id = d.slot.id;
      if (this.trimReplacing) {
        const { id, media_id, letter, position, trim_in, trim_out } = d.cand;
        body.candidate_id = id;
        body.expected = { media_id, letter, position, trim_in, trim_out };
      } else if (d.slot) body.letter = d.letter;
      // 网络中断重试沿用请求 ID。改变区间、目标或再加意图后生成新 ID。
      const key = JSON.stringify(body);
      if (d.requestKey !== key) {
        d.requestKey = key;
        d.requestId = newSelectionSeed();
      }
      d.busy = true;
      d.err = "";
      d.conflict = null;
      try {
        const result = await this.api("/api/clips", { method:"POST", body:{...body, request_id:d.requestId} });
        if (result.action === "conflict") {
          d.conflict = { groups:result.groups.map(this.groupText).join("、"), more };
          return;
        }
        if (result.action === "unchanged") {
          d.message = "取用范围没有变化，已保留当前候选。";
          return;
        }
        const letter = this.trimReplacing ? d.cand.letter : d.letter;
        const target = d.slot ? " · " + this.groupText(letter) : "";
        const status = (result.reused ? "复用" : "新增") + target;
        d.saved.push({ start:body.start, end:body.end, media:result.media, status, checked:true, reused:result.reused });
        d.requestKey = null;
        const notify = result.warning && result.space_level !== this._clipSpaceLevel;
        this._clipSpaceLevel = result.space_level;
        if (notify && !more && d.slot) this.showToast(result.warning);
        d.message = "第 " + d.saved.length + " 段已" + (result.reused ? "复用" : "保存") + target +
          (notify ? "。" + result.warning : "");
        d.letter = "";
        d.finished = !more;
        if (more) this.continueTrim();
        else if (d.slot) {
          d.busy = false;
          await this.closeTrimDlg();
          return;
        }
        this.$nextTick(() => {
          const list = this.$refs.trimList;
          if (list) list.scrollTop = list.scrollHeight;
        });
      } catch (e) {
        d.err = (d.saved.length ? "前 " + d.saved.length + " 段已保存。" : "") +
          "第 " + (d.saved.length + 1) + " 段未保存。" + this.errText(e) + " 已保留设置，可重试。";
      } finally { d.busy = false; }
    },
    continueTrim() {
      const d = this.trimDlg;
      d.finished = false;
      const end = d.saved[d.saved.length - 1].end;
      this.resetTrim(this.trimDur - end >= .5 ? end : 0, this.trimDur, true);
      this.$refs.detailVideo?.seek(end);
      this.$nextTick(() => this.$refs.reviewStage?.focus());
    },
    async closeTrimDlg() {
      const d = this.trimDlg;
      if (d.busy || this.confirmDlg.open) return;
      this.$refs.detailVideo?.pause();
      if (this.trimDirty && !await this.askConfirm({
        title:"放弃本段修改？", msg:"本段的入点、出点和分组将被放弃。已保存的片段会保留在素材库。",
        okText:"放弃本段",
      })) {
        this.$refs.reviewStage?.focus();
        return;
      }
      this.stopTrimStep();
      this.trimDlg = { open:false };
      await this.$nextTick();
      if (this.detail) {
        this.$refs.detailVideo?.seek(d.origin ?? this.detail.clip_in ?? 0);
        this.$refs.reviewStage?.focus();
      }
      if (!d.saved.length) return;
      this.showToast(d.message, "ok");
      const inserted = d.saved.filter(x => !x.reused).length;
      if (inserted) {
        this.loadStats(); this.loadFolders(); this.loadTags();
        this.refreshAfterTrim(d.media.id, inserted);
      }
      if (d.slot) {
        if (this.picker.open) this.pickerLoad();
        try { await this.fwRefreshDetail(); }
        catch (e) { this.showToast("已保存，请刷新查看最新候选。", "info"); }
      }
    },
    async refreshAfterTrim(id, inserted) {
      // “最近”排序时新卡插到原片前面。锚定可见的原卡，以免连续保存后丢失浏览位置。
      const body = this.$refs.libBody;
      const card = this.$refs.mediaGrid?.querySelector('[data-id="' + id + '"]');
      const before = card?.getBoundingClientRect();
      const bounds = body?.getBoundingClientRect();
      const anchored = this.nav === "lib" && before && bounds && before.bottom > bounds.top && before.top < bounds.bottom;
      await this.loadMedia(false, true, inserted);
      if (this.detail) this.detail = this.items.find(m => m.id === this.detail.id) || this.detail;
      if (anchored && this.nav === "lib" && card.isConnected && this.selection.has(id)) {
        body.scrollTop += card.getBoundingClientRect().top - before.top;
      }
    },
  },
};
