/*
 * DawnUI Controls Vue 3 Root Mixin (Drop Zone 05.20 & Odometer 01.34)
 * Source: DawnUI official drop-zone.html (05.20) & odometer.html (01.34), version fd3a5a3
 * Required Notice: Copyright 2026 清晨方白晓 (Fang Baixiao in the morning)
 * Commercial use authorized per project license. No external dependencies.
 */

const dawnControls = (() => {
  const DIGITS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];
  const GRID_RATIOS_FALLBACK = ["9/16", "16/9", "1/1"];

  function isReducedMotion() {
    if (typeof document !== "undefined" && document.documentElement.getAttribute("data-motion") === "reduce") {
      return true;
    }
    if (typeof window !== "undefined" && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return true;
    }
    return false;
  }

  // Shared rAF loop for active DawnUI Drop Zone marching-ants borders (zero timers/demo loops).
  const dzInstances = new Set();
  const dzByEl = new WeakMap();
  let dzRafId = 0;
  let dzIo = null;
  let dzMotionMo = null;
  let dzMotionMql = null;
  let dzListenersBound = false;

  function dzHasLayoutBox(el) {
    if (!el || !el.isConnected) return false;
    if (typeof el.getClientRects === "function") {
      return el.getClientRects().length > 0;
    }
    return true;
  }

  function dzShouldRun(st) {
    if (!st || !st.rect || !st.rect.isConnected || !st.el || !st.el.isConnected) return false;
    const visible = dzIo ? st.inView : dzHasLayoutBox(st.el);
    if (!visible) return false;
    if (st.done && st.target === 0 && Math.abs(st.speed) < 0.05) return false;
    return true;
  }

  function dzHasActiveWork() {
    if (isReducedMotion()) return false;
    if (typeof document !== "undefined" && document.hidden) return false;
    for (const st of dzInstances) {
      if (dzShouldRun(st)) return true;
    }
    return false;
  }

  function dzStopLoop() {
    if (dzRafId && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(dzRafId);
      dzRafId = 0;
    }
    for (const st of dzInstances) {
      st.last = 0;
    }
  }

  function dzSyncLoop() {
    if (dzHasActiveWork()) {
      if (!dzRafId && typeof requestAnimationFrame === "function") {
        dzRafId = requestAnimationFrame(dzTick);
      }
    } else {
      dzStopLoop();
    }
  }

  function dzOnEnvChange() {
    if (isReducedMotion()) {
      for (const st of dzInstances) {
        if (typeof st.onReducedMotion === "function") st.onReducedMotion();
      }
    }
    dzSyncLoop();
  }

  function dzBindGlobalObservers() {
    if (dzListenersBound) return;
    dzListenersBound = true;
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", dzSyncLoop);
      if (typeof MutationObserver === "function" && document.documentElement) {
        dzMotionMo = new MutationObserver(dzOnEnvChange);
        dzMotionMo.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ["data-motion"],
        });
      }
    }
    if (typeof window !== "undefined" && window.matchMedia) {
      dzMotionMql = window.matchMedia("(prefers-reduced-motion: reduce)");
      if (typeof dzMotionMql.addEventListener === "function") {
        dzMotionMql.addEventListener("change", dzOnEnvChange);
      } else if (typeof dzMotionMql.addListener === "function") {
        dzMotionMql.addListener(dzOnEnvChange);
      }
    }
    if (typeof IntersectionObserver === "function") {
      dzIo = new IntersectionObserver((entries) => {
        for (const entry of entries) {
          const st = dzByEl.get(entry.target);
          if (!st) continue;
          st.inView = Boolean(entry.isIntersecting);
          if (!st.inView) st.last = 0;
        }
        dzSyncLoop();
      });
    }
  }

  function dzUnbindGlobalObservers() {
    if (!dzListenersBound) return;
    dzListenersBound = false;
    if (typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", dzSyncLoop);
    }
    if (dzMotionMo) {
      dzMotionMo.disconnect();
      dzMotionMo = null;
    }
    if (dzMotionMql) {
      if (typeof dzMotionMql.removeEventListener === "function") {
        dzMotionMql.removeEventListener("change", dzOnEnvChange);
      } else if (typeof dzMotionMql.removeListener === "function") {
        dzMotionMql.removeListener(dzOnEnvChange);
      }
      dzMotionMql = null;
    }
    if (dzIo) {
      dzIo.disconnect();
      dzIo = null;
    }
  }

  function dzTick(now) {
    dzRafId = 0;
    if (!dzInstances.size || isReducedMotion() || (typeof document !== "undefined" && document.hidden)) {
      dzStopLoop();
      return;
    }
    const t = now / 1000;
    let keepRunning = false;
    for (const st of dzInstances) {
      if (!dzShouldRun(st)) {
        st.last = 0;
        continue;
      }
      if (!st.last) st.last = t;
      const dt = Math.min(0.05, Math.max(0, t - st.last));
      st.last = t;
      st.speed += (st.target - st.speed) * Math.min(1, dt * 4);
      if (st.done && st.target === 0 && Math.abs(st.speed) < 0.05) {
        st.speed = 0;
        st.last = 0;
        continue;
      }
      st.off -= st.speed * dt;
      st.rect.style.strokeDashoffset = st.off.toFixed(1);
      keepRunning = true;
    }
    if (keepRunning && typeof requestAnimationFrame === "function") {
      dzRafId = requestAnimationFrame(dzTick);
    }
  }

  function dzRegister(st) {
    dzBindGlobalObservers();
    dzInstances.add(st);
    if (st.el) {
      dzByEl.set(st.el, st);
      if (dzIo) dzIo.observe(st.el);
    }
    dzSyncLoop();
  }

  function dzUnregister(st) {
    dzInstances.delete(st);
    if (st.el) {
      if (dzIo) dzIo.unobserve(st.el);
      dzByEl.delete(st.el);
    }
    if (!dzInstances.size) {
      dzStopLoop();
      dzUnbindGlobalObservers();
    } else {
      dzSyncLoop();
    }
  }

  // DawnUI 05.20 Drop Zone component (real drag-state driven, no fake success / no loop).
  const DZ_SPRING = "cubic-bezier(.34,1.56,.64,1)";
  const DawnDropZone = {
    name: "DawnDropZone",
    props: {
      active: { type: Boolean, default: false },
      done: { type: Boolean, default: false },
      warn: { type: Boolean, default: false },
      busy: { type: Boolean, default: false },
    },
    data() {
      return {
        landed: false,
      };
    },
    computed: {
      isDone() {
        return Boolean(this.done || (this.active && this.landed));
      },
    },
    mounted() {
      const el = this.$el || null;
      this._fileAnim = null;
      this._landAnim = null;
      this._dzState = {
        el,
        rect: this.$refs.rect || null,
        off: 0,
        speed: this.isDone ? 0 : (this.active ? 32 : 12),
        target: this.isDone ? 0 : (this.active ? 70 : 12),
        done: this.isDone,
        inView: dzHasLayoutBox(el),
        last: 0,
        onReducedMotion: () => this.handleReducedMotion(),
      };
      dzRegister(this._dzState);
      if (this.active) this.playFileIn();
    },
    beforeUnmount() {
      this.cancelFileAnim();
      if (this._dzState) {
        dzUnregister(this._dzState);
        this._dzState = null;
      }
    },
    watch: {
      active(val, prev) {
        if (!this._dzState) return;
        if (val && !prev) {
          this.landed = false;
          this.syncDzState();
          this.playFileIn();
        } else if (!val && prev) {
          this.landed = false;
          this.cancelFileAnim();
          this.syncDzState();
        }
      },
      done() {
        if (!this._dzState) return;
        this.syncDzState();
      },
    },
    methods: {
      syncDzState() {
        if (!this._dzState) return;
        const doneNow = this.isDone;
        this._dzState.done = doneNow;
        this._dzState.target = doneNow ? 0 : (this.active ? 70 : 12);
        if (doneNow && isReducedMotion()) {
          this._dzState.speed = 0;
        }
        dzSyncLoop();
      },
      handleReducedMotion() {
        this.cancelFileAnim();
        if (this.active) {
          this.landed = true;
          this.syncDzState();
        }
      },
      cancelFileAnim() {
        if (this._fileAnim) {
          const anim = this._fileAnim;
          this._fileAnim = null;
          anim.cancel();
        }
        if (this._landAnim) {
          const anim = this._landAnim;
          this._landAnim = null;
          anim.cancel();
        }
        const fileEl = this.$refs.file;
        if (fileEl) {
          if (typeof fileEl.getAnimations === "function") {
            fileEl.getAnimations().forEach((a) => a.cancel());
          }
          fileEl.style.opacity = "";
          fileEl.style.transform = "";
        }
      },
      playLandBounce() {
        const el = this.$el;
        if (!el || isReducedMotion() || typeof el.animate !== "function") return;
        if (this._landAnim) {
          const prev = this._landAnim;
          this._landAnim = null;
          prev.cancel();
        }
        const anim = el.animate(
          [{ transform: "scale(1.05)" }, { transform: "none" }],
          { duration: 420, easing: DZ_SPRING }
        );
        this._landAnim = anim;
        anim.onfinish = () => {
          if (this._landAnim === anim) this._landAnim = null;
        };
        anim.oncancel = () => {
          if (this._landAnim === anim) this._landAnim = null;
        };
      },
      playFileIn() {
        const fileEl = this.$refs.file;
        if (!fileEl) return;
        this.cancelFileAnim();
        if (isReducedMotion()) {
          this.landed = true;
          this.syncDzState();
          return;
        }
        if (typeof fileEl.animate !== "function") {
          fileEl.style.opacity = "1";
          this.landed = true;
          this.syncDzState();
          return;
        }
        const anim = fileEl.animate(
          [
            { transform: "translate(36px,-72px) rotate(16deg)", opacity: 0 },
            { transform: "translate(18px,-36px) rotate(8deg)", opacity: 1, offset: 0.4 },
            { transform: "translate(0,-8px) rotate(-3deg)", opacity: 1, offset: 0.8 },
            { transform: "none", opacity: 1 },
          ],
          { duration: 1100, easing: "cubic-bezier(.4,0,.3,1)", fill: "forwards" }
        );
        this._fileAnim = anim;
        anim.onfinish = () => {
          if (this._fileAnim !== anim || !this.active || !this._dzState) return;
          this._fileAnim = null;
          this.landed = true;
          this.syncDzState();
          this.playLandBounce();
        };
        anim.oncancel = () => {
          if (this._fileAnim === anim) this._fileAnim = null;
        };
      },
    },
    template:
      '<div class="e8 e8-dz" :class="{ in: active, done: isDone, \'is-warn\': warn, \'is-busy\': busy }" aria-hidden="true">' +
        '<svg viewBox="0 0 120 84" width="120" height="84" aria-hidden="true">' +
          '<rect ref="rect" x="2" y="2" width="116" height="80" rx="14"></rect>' +
        "</svg>" +
        '<div class="f" ref="file" aria-hidden="true">' +
          '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M6 3h8l4 4v14H6z"></path><path d="M14 3v4h4"></path>' +
          "</svg>" +
        "</div>" +
        '<div class="u" aria-hidden="true">' +
          '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M12 17V8M8 11.5L12 7.5l4 4"></path>' +
          "</svg>" +
        "</div>" +
      "</div>",
  };

  // DawnUI 01.34 Odometer rolling digits component (real state driven, keyed from ones place).
  const DawnOdometer = {
    name: "DawnOdometer",
    props: {
      value: { type: [Number, String], default: 0 },
      pulling: { type: Boolean, default: false },
      minDigits: { type: Number, default: 1 },
    },
    data() {
      const n = Number(this.value);
      return {
        digitsPool: DIGITS,
        lastValid: this.value !== "" && this.value != null && Number.isFinite(n) && n >= 0 ? Math.floor(n) : 0,
      };
    },
    watch: {
      value(val) {
        if (val === "" || val == null) return;
        const n = Number(val);
        if (Number.isFinite(n) && n >= 0) {
          this.lastValid = Math.floor(n);
        }
      },
    },
    computed: {
      digitCols() {
        const raw = this.value;
        const parsed = raw !== "" && raw != null ? Number(raw) : NaN;
        const n = Number.isFinite(parsed) && parsed >= 0 ? Math.floor(parsed) : this.lastValid;
        const str = String(n).padStart(Math.max(1, this.minDigits), "0");
        const len = str.length;
        const cols = [];
        for (let i = 0; i < len; i++) {
          cols.push({
            key: "p" + (len - 1 - i),
            digit: Number(str[i]) || 0,
          });
        }
        return cols;
      },
    },
    template:
      '<span class="od-num" :class="{ \'is-pulling\': pulling }" aria-hidden="true">' +
        '<span class="od-col" v-for="col in digitCols" :key="col.key">' +
          '<span :style="{ transform: \'translateY(\' + (-col.digit * 10) + \'%)\' }">' +
            '<span v-for="d in digitsPool" :key="d">{{ d }}</span>' +
          "</span>" +
        "</span>" +
      "</span>",
  };

  return {
    data() {
      return {
        dawnHit: {},
      };
    },
    beforeUnmount() {
      if (this._dawnHitTimers) {
        Object.keys(this._dawnHitTimers).forEach((k) => clearTimeout(this._dawnHitTimers[k]));
        this._dawnHitTimers = null;
      }
      this._dawnWheelState = null;
    },
    components: {
      "dawn-drop-zone": DawnDropZone,
      "dawn-odometer": DawnOdometer,
    },
    methods: {
      dawnIsHit(key, dir) {
        return !!(this.dawnHit && this.dawnHit[key] === dir);
      },

      dawnPulseHit(key, dir) {
        if (!this.dawnHit) this.dawnHit = {};
        if (!this._dawnHitTimers) this._dawnHitTimers = {};
        if (this._dawnHitTimers[key]) clearTimeout(this._dawnHitTimers[key]);
        this.dawnHit[key] = dir;
        this._dawnHitTimers[key] = setTimeout(() => {
          if (this.dawnHit && this.dawnHit[key] === dir) {
            this.dawnHit[key] = 0;
          }
          if (this._dawnHitTimers) delete this._dawnHitTimers[key];
        }, 260);
      },

      // Discrete mouse wheel gate with trackpad micro-jitter & inertia suppression.
      // Returns -1 (scroll up / negative deltaY), +1 (scroll down / positive deltaY), or 0.
      dawnConsumeWheel(key, ev, threshold = 40, cooldownMs = 110) {
        if (!ev || ev.ctrlKey) return 0;
        let dy = Number(ev.deltaY) || 0;
        if (!dy) return 0;
        const dx = Math.abs(Number(ev.deltaX) || 0);
        if (dx > Math.abs(dy)) return 0;

        ev.preventDefault();

        if (ev.deltaMode === 1) dy *= 48;
        else if (ev.deltaMode === 2) dy *= 120;

        if (!this._dawnWheelState) this._dawnWheelState = {};
        let st = this._dawnWheelState[key];
        if (!st) {
          st = { acc: 0, lastEvent: 0, lastStep: 0, lastSign: 0 };
          this._dawnWheelState[key] = st;
        }

        const now = typeof performance !== "undefined" && performance.now ? performance.now() : Date.now();
        const sign = dy > 0 ? 1 : -1;

        if (now - st.lastEvent > 180 || (st.lastSign && st.lastSign !== sign)) {
          st.acc = 0;
        }
        st.lastEvent = now;
        st.lastSign = sign;

        // Discard trackpad inertia events during the post-step cooldown window.
        if (now - st.lastStep < cooldownMs) {
          st.acc = 0;
          return 0;
        }

        st.acc += dy;
        if (Math.abs(st.acc) < threshold) return 0;

        st.acc = 0;
        st.lastStep = now;
        return sign;
      },

      dawnStepCountBtn(f, delta) {
        if (!f || (typeof this.uiStepIsPulling === "function" && this.uiStepIsPulling(f))) return;
        const dir = delta < 0 ? -1 : 1;
        this.dawnPulseHit("count:" + f.id, dir);
        if (typeof this.taskStep === "function") {
          this.taskStep(f, delta);
        } else {
          const cur = Math.max(0, Math.floor(Number(f.count) || 0));
          f.count = Math.min(100, Math.max(0, cur + delta));
          if (typeof this.taskClamp === "function") this.taskClamp(f);
        }
      },

      dawnOnCountWheel(f, ev) {
        if (!f || (typeof this.uiStepIsPulling === "function" && this.uiStepIsPulling(f))) return;
        const rawDir = this.dawnConsumeWheel("count:" + f.id, ev, 40, 110);
        if (!rawDir) return;
        // Wheel up (negative deltaY) increments +1; wheel down decrements -1.
        const step = -rawDir;
        if (this.uiStepEdit && this.uiStepEdit.id === f.id && typeof this.uiFinishStepEdit === "function") {
          this.uiFinishStepEdit(f, false);
        }
        const cur = Math.max(0, Math.floor(Number(f.count) || 0));
        if ((step < 0 && cur <= 0) || (step > 0 && cur >= 100)) return;
        const before = f.count;
        if (typeof this.taskStep === "function") {
          this.taskStep(f, step);
        } else {
          f.count = Math.min(100, Math.max(0, cur + step));
          if (typeof this.taskClamp === "function") this.taskClamp(f);
        }
        if (f.count !== before) {
          this.dawnPulseHit("count:" + f.id, step);
        }
      },

      dawnStepGridBtn(delta) {
        if (this.uiGridSizePulling) return;
        const dir = delta < 0 ? -1 : 1;
        this.dawnPulseHit("grid", dir);
        if (typeof this.uiStepGridSize === "function") {
          this.uiStepGridSize(delta);
        }
      },

      dawnOnGridSizeWheel(ev) {
        if (this.uiGridSizePulling) return;
        const rawDir = this.dawnConsumeWheel("grid-size", ev, 40, 110);
        if (!rawDir) return;
        // Wheel up increments +4 px; wheel down decrements -4 px (108..244).
        const dir = -rawDir;
        if (this.uiGridSizeEdit && typeof this.uiFinishGridSizeEdit === "function") {
          this.uiFinishGridSizeEdit(false);
        }
        const cur = Number.isFinite(this.effectiveGridSize) ? this.effectiveGridSize : (this.gridSize || 156);
        if ((dir < 0 && cur <= 108) || (dir > 0 && cur >= 244)) return;
        const before = this.gridSize;
        if (typeof this.uiStepGridSize === "function") {
          this.uiStepGridSize(dir * 4);
        } else {
          const next = Math.min(244, Math.max(108, 108 + Math.round((cur + dir * 4 - 108) / 4) * 4));
          this.gridSize = next;
        }
        if (this.gridSize !== before) {
          this.dawnPulseHit("grid", dir);
        }
      },

      dawnOnGridRatioWheel(ev) {
        const sel = ev && ev.currentTarget;
        if (sel && sel.disabled) return;
        const step = this.dawnConsumeWheel("grid-ratio", ev, 48, 220);
        if (!step) return;
        const opts = sel && sel.options && sel.options.length
          ? Array.from(sel.options).map((o) => o.value)
          : GRID_RATIOS_FALLBACK;
        const curIdx = opts.indexOf(this.gridRatio);
        const baseIdx = curIdx >= 0 ? curIdx : 0;
        const nextIdx = Math.min(opts.length - 1, Math.max(0, baseIdx + step));
        if (nextIdx !== baseIdx) {
          this.gridRatio = opts[nextIdx];
        }
      },
    },
  };
})();
