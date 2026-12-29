const agentWorkspace = (function () {
  const AGENT_POLL_MS = 4000;
  const AGENT_DRAFT_PAGE_SIZE = 20;

  const STANDARD_PERMS = [
    {
      key: 'read',
      label: '基础读取',
      desc: '查看素材、框架、草稿与成片的基础信息',
      locked: true
    },
    {
      key: 'import',
      label: '导入指定目录',
      desc: '从你授权的本地文件夹导入素材',
      locked: false
    },
    {
      key: 'organize',
      label: '素材整理',
      desc: '编辑素材信息、分组与剪裁片段',
      locked: false
    },
    {
      key: 'edit',
      label: '编辑框架与草稿',
      desc: '创建或修改框架、预设与出片草稿',
      locked: false
    },
    {
      key: 'results',
      label: '整理成片',
      desc: '归档与整理已生成的成片记录',
      locked: false
    },
    {
      key: 'analyze',
      label: '写入分析',
      desc: '把素材分析结果写入本地记录',
      locked: false
    }
  ];

  const RENDER_PERM = {
    key: 'render',
    label: '直接出片',
    desc: '允许 Vora 直接提交、取消或重试出片任务，不用回 WAMX 确认。关闭时伙伴只能建草稿，需你在此核对后出片。'
  };

  const HIGH_RISK_PERMS = [
    {
      key: 'frames',
      label: '发送抽帧图片',
      desc: '按需提取视频抽帧供伙伴查看，不会自动上传，图片可能发给云模型并产生模型费用'
    },
    {
      key: 'files',
      label: '提供源文件路径',
      desc: '提供已入库源文件的本机路径，伙伴可据此读取或外发原件'
    },
    {
      key: 'destructive',
      label: '移除未引用记录',
      desc: '可移除未引用的素材记录与成片记录，保留本机原片和成片文件'
    }
  ];

  const ALL_PERM_KEYS = STANDARD_PERMS
    .concat([RENDER_PERM])
    .concat(HIGH_RISK_PERMS)
    .map(function (p) {
      return p.key;
    });

  const STATE_LABELS = {
    unpaired: '未配对',
    waiting: '等待连接',
    offline: '离线',
    connected: '已连接',
    paused: '已暂停',
    error: '异常'
  };

  function hasTauriCoreInvoke() {
    return Boolean(
      typeof window !== 'undefined' &&
      window.__TAURI__ &&
      window.__TAURI__.core &&
      typeof window.__TAURI__.core.invoke === 'function'
    );
  }

  function normalizePerms(list) {
    const out = ['read'];
    if (Array.isArray(list)) {
      for (let i = 0; i < list.length; i += 1) {
        const key = String(list[i] || '').trim();
        if (key && key !== 'read' && ALL_PERM_KEYS.indexOf(key) !== -1 && out.indexOf(key) === -1) {
          out.push(key);
        }
      }
    }
    return out;
  }

  function normalizeRoots(list) {
    const out = [];
    if (Array.isArray(list)) {
      for (let i = 0; i < list.length; i += 1) {
        const dir = String(list[i] || '').trim();
        if (dir && out.indexOf(dir) === -1) {
          out.push(dir);
        }
      }
    }
    return out;
  }

  function normalizeLogs(list) {
    if (!Array.isArray(list)) return [];
    const out = [];
    for (let i = 0; i < list.length; i += 1) {
      const item = list[i];
      if (!item || typeof item !== 'object') continue;
      out.push({
        time: item.time != null ? String(item.time) : '',
        tool: item.tool != null ? String(item.tool) : '',
        status: item.status != null ? String(item.status) : ''
      });
    }
    return out;
  }

  function normalizeStringList(list) {
    if (!Array.isArray(list)) return [];
    const out = [];
    for (let i = 0; i < list.length; i += 1) {
      const text = String(list[i] == null ? '' : list[i]).trim();
      if (text) out.push(text);
    }
    return out;
  }

  function normalizePlanRows(rows) {
    if (!Array.isArray(rows)) return [];
    const out = [];
    for (let i = 0; i < rows.length; i += 1) {
      const row = rows[i];
      if (!row || typeof row !== 'object') continue;
      const ratioText = row.ratio != null && String(row.ratio).trim()
        ? String(row.ratio).trim()
        : (Array.isArray(row.ratios) ? row.ratios.join(' / ') : '');
      const shortfallNum = Number(row.shortfall);
      out.push({
        framework_name: row.framework_name != null && String(row.framework_name).trim()
          ? String(row.framework_name).trim()
          : (row.name != null && String(row.name).trim()
            ? String(row.name).trim()
            : (row.framework_id != null && String(row.framework_id).trim()
              ? String(row.framework_id).trim()
              : ('条目 ' + (i + 1)))),
        ratio: ratioText,
        count: row.count != null ? row.count : '-',
        capacity: row.capacity != null ? row.capacity : '-',
        shortfall: Number.isFinite(shortfallNum) ? shortfallNum : (row.shortfall != null ? row.shortfall : 0),
        suggestions: normalizeStringList(row.suggestions)
      });
    }
    return out;
  }

  function normalizeStatus(raw) {
    const data = raw && typeof raw === 'object' ? raw : {};
    const rawState = String(data.state || (data.paired ? 'offline' : 'unpaired'));
    const state = STATE_LABELS[rawState] ? rawState : 'error';
    return {
      state: state,
      paired: Boolean(data.paired),
      permissions: normalizePerms(data.permissions),
      roots: normalizeRoots(data.roots),
      logs: normalizeLogs(data.logs),
      error: data.error != null ? String(data.error) : ''
    };
  }

  function extractErrorMessage(err, fallback) {
    if (typeof err === 'string' && err.trim()) return err.trim();
    if (err && typeof err.message === 'string' && err.message.trim()) return err.message.trim();
    return fallback || '操作失败，请稍后重试';
  }

  function formatRetryHint(msg) {
    const text = String(msg || '').trim();
    if (!text) return '连接状态异常，请点击「检测」重试。';
    if (text.indexOf('重试') !== -1) return text;
    return text + '，请点击「检测」重试。';
  }

  function parseStrictPositiveInt(val) {
    if (typeof val === 'number') {
      return Number.isSafeInteger(val) && val >= 1 ? val : null;
    }
    const str = String(val == null ? '' : val).trim();
    if (!/^[1-9]\d*$/.test(str)) return null;
    const num = Number(str);
    return Number.isSafeInteger(num) && num >= 1 ? num : null;
  }

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function sameStringList(a, b) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    const sa = a.slice().sort();
    const sb = b.slice().sort();
    for (let i = 0; i < sa.length; i += 1) {
      if (sa[i] !== sb[i]) return false;
    }
    return true;
  }

  function prefersReducedMotion() {
    return Boolean(
      typeof window !== 'undefined' &&
      window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );
  }

  function getFocusableElements(container) {
    if (!container) return [];
    const selector = [
      'a[href]',
      'button:not([disabled])',
      'input:not([disabled])',
      'select:not([disabled])',
      'textarea:not([disabled])',
      '[tabindex]:not([tabindex="-1"])'
    ].join(',');
    const nodes = container.querySelectorAll(selector);
    const list = [];
    for (let i = 0; i < nodes.length; i += 1) {
      const el = nodes[i];
      if (el.offsetParent !== null || el === document.activeElement) {
        list.push(el);
      }
    }
    return list;
  }

  return {
    data: function () {
      return {
        agentOpen: false,
        agentDesktopAvailable: hasTauriCoreInvoke(),
        agentStatusLoaded: false,
        agentChecking: false,
        agentBusy: false,
        agentActionError: '',
        agentNotice: '',
        agentStatus: {
          state: 'unpaired',
          paired: false,
          permissions: ['read'],
          roots: [],
          logs: [],
          error: ''
        },
        agentDraftPermissions: ['read'],
        agentDraftRoots: [],
        agentPermDirty: false,
        agentPermsOpen: true,
        agentHighRiskOpen: false,
        agentRevokeConfirm: false,
        agentConfigText: '',
        agentConfigCopied: false,

        agentDraftsOpen: false,
        agentDraftsLoading: false,
        agentDraftsLoaded: false,
        agentDraftBusy: false,
        agentDraftError: '',
        agentDraftNotice: '',
        agentDrafts: [],
        agentDraftTotal: 0,
        agentDraftOffset: 0,
        agentDraftLimit: AGENT_DRAFT_PAGE_SIZE,
        agentSelectedDraftId: '',
        agentDraftEdit: null,
        agentDraftDirty: false,
        agentPendingDraftAction: null,
        agentPlanPreview: null,
        agentSubmitTaskId: '',

        agentLogsOpen: false
      };
    },

    computed: {
      agentStandardPermDefs: function () {
        return STANDARD_PERMS;
      },

      agentRenderPermDef: function () {
        return RENDER_PERM;
      },

      agentHighRiskPermDefs: function () {
        return HIGH_RISK_PERMS;
      },

      agentEffectiveState: function () {
        if (!this.agentDesktopAvailable) return 'unavailable';
        return this.agentStatus.state || 'unpaired';
      },

      agentStateClass: function () {
        return 'is-' + this.agentEffectiveState;
      },

      agentStateLabel: function () {
        if (!this.agentDesktopAvailable) return '需要桌面端';
        return STATE_LABELS[this.agentStatus.state] || '异常';
      },

      agentRowStatusText: function () {
        if (!this.agentDesktopAvailable) return '需要桌面端';
        if (this.agentChecking && !this.agentStatusLoaded) return '检测中…';
        if (this.agentStatus.state === 'error') {
          return this.agentStatus.error ? ('异常 · ' + this.agentStatus.error) : '异常 · 请点开重试';
        }
        return STATE_LABELS[this.agentStatus.state] || '未配对';
      },

      agentRowStatusTitle: function () {
        if (!this.agentDesktopAvailable) return 'Vora Agent 仅在 WAMX 桌面端可用';
        if (this.agentStatus.state === 'error') {
          return formatRetryHint(this.agentStatus.error || '连接状态异常');
        }
        return this.agentRowStatusText;
      },

      agentStateHint: function () {
        if (!this.agentDesktopAvailable) return '请在 WAMX 桌面应用中连接和管理 Vora Agent。';
        const state = this.agentStatus.state;
        if (state === 'connected') return 'Vora 已连接，保持 WAMX 开启以维持当前会话。';
        if (state === 'waiting') return '配置已就绪，请在 Vora 的 MCP 连接器中粘贴配置并保持 WAMX 开启。';
        if (state === 'offline') return '当前未检测到活跃会话，可在 Vora 中重新连接。';
        if (state === 'paused') return '已暂停且原会话已失效，点击「恢复」后可在 Vora 重新连接。';
        if (state === 'error') return formatRetryHint(this.agentStatus.error || '连接状态异常');
        return '尚未配对，选好权限后点击「授权并生成配置」。';
      },

      agentServerPermCount: function () {
        return Array.isArray(this.agentStatus.permissions) ? this.agentStatus.permissions.length : 1;
      },

      agentSelectedPermCount: function () {
        return this.agentDraftPermissions.length;
      },

      agentSelectedHighRiskCount: function () {
        let count = 0;
        for (let i = 0; i < HIGH_RISK_PERMS.length; i += 1) {
          if (this.agentDraftPermissions.indexOf(HIGH_RISK_PERMS[i].key) !== -1) {
            count += 1;
          }
        }
        return count;
      },

      agentImportMissingRoots: function () {
        return this.agentHasPerm('import') && this.agentDraftRoots.length === 0;
      },

      agentCanSubmitPerms: function () {
        return this.agentDesktopAvailable && !this.agentBusy && !this.agentImportMissingRoots;
      },

      agentShowDraftsSection: function () {
        return Boolean(this.agentStatus.paired && this.agentStatus.state !== 'paused');
      },

      agentDraftPage: function () {
        return Math.floor(this.agentDraftOffset / this.agentDraftLimit) + 1;
      },

      agentDraftPageCount: function () {
        return Math.max(1, Math.ceil(this.agentDraftTotal / this.agentDraftLimit));
      },

      agentDraftHasPrev: function () {
        return this.agentDraftOffset > 0;
      },

      agentDraftHasNext: function () {
        return this.agentDraftOffset + this.agentDrafts.length < this.agentDraftTotal;
      },

      agentDraftInvalidCount: function () {
        if (!this.agentDraftEdit || !Array.isArray(this.agentDraftEdit.items)) return false;
        for (let i = 0; i < this.agentDraftEdit.items.length; i += 1) {
          if (parseStrictPositiveInt(this.agentDraftEdit.items[i].count) === null) {
            return true;
          }
        }
        return false;
      },

      agentCanSubmitPlan: function () {
        if (!this.agentDesktopAvailable || this.agentBusy || this.agentDraftBusy || this.agentDraftDirty) {
          return false;
        }
        const plan = this.agentPlanPreview;
        const edit = this.agentDraftEdit;
        if (!plan || !edit || !plan.plan_id || plan.blocked) {
          return false;
        }
        return plan.draft_id === edit.draft_id && plan.revision === edit.revision;
      }
    },

    watch: {
      settingsOpen: function (isOpen) {
        if (isOpen) {
          this.agentDesktopAvailable = hasTauriCoreInvoke();
          if (this.agentDesktopAvailable) {
            this.agentRefreshStatus({ silent: true, syncForm: false });
          }
        }
      }
    },

    mounted: function () {
      this._agentOpenSeq = 0;
      this._agentPollTimer = null;
      this._agentPollInFlight = false;
      this._agentPrevFocus = null;
      this._agentCopyTimer = null;
      this._agentWindowKeyHandler = null;
      this._agentBeforeUnloadHandler = null;
      this._agentPermUserEdited = false;
      this._agentInitialSynced = false;
      this._agentStatusErrorShown = false;
      this.agentDesktopAvailable = hasTauriCoreInvoke();
      if (this.settingsOpen && this.agentDesktopAvailable) {
        this.agentRefreshStatus({ silent: true, syncForm: false });
      }
    },

    beforeUnmount: function () {
      this.agentCleanupRuntime();
    },

    methods: {
      agentInvoke: async function (action, payload) {
        this.agentDesktopAvailable = hasTauriCoreInvoke();
        if (!this.agentDesktopAvailable) {
          throw '需要桌面端';
        }
        return window.__TAURI__.core.invoke('agent_manage', {
          action: action,
          payload: payload || {}
        });
      },

      agentOpenModal: function (event) {
        this.agentDesktopAvailable = hasTauriCoreInvoke();
        const trigger = event && event.currentTarget ? event.currentTarget : document.activeElement;
        this._agentPrevFocus = trigger && typeof trigger.focus === 'function' ? trigger : null;

        if (typeof this.closeSettings === 'function') {
          this.closeSettings();
        } else if ('settingsOpen' in this) {
          this.settingsOpen = false;
        }

        this._agentOpenSeq = (this._agentOpenSeq || 0) + 1;
        this._agentPermUserEdited = false;
        this._agentInitialSynced = false;
        this._agentStatusErrorShown = false;
        this.agentActionError = '';
        this.agentNotice = '';
        this.agentRevokeConfirm = false;
        this.agentPendingDraftAction = null;
        this.agentConfigText = '';
        this.agentConfigCopied = false;
        this.agentPermDirty = false;
        this.agentPermsOpen = true;
        this.agentResetDraftState();

        this.agentSyncDraftPermsFromStatus();
        this.agentOpen = true;
        this.agentBindWindowGuards();

        this.$nextTick(function () {
          const closeBtn = this.$refs.agentCloseBtn;
          const box = this.$refs.agentModalBox;
          if (closeBtn && typeof closeBtn.focus === 'function') {
            closeBtn.focus();
          } else if (box && typeof box.focus === 'function') {
            box.focus();
          }
        });

        if (this.agentDesktopAvailable) {
          this.agentRefreshStatus({ silent: false, syncForm: true });
          this.agentSchedulePoll();
        }
      },

      agentResetDraftState: function () {
        this.agentDraftsOpen = false;
        this.agentDraftsLoading = false;
        this.agentDraftsLoaded = false;
        this.agentDraftBusy = false;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentDrafts = [];
        this.agentDraftTotal = 0;
        this.agentDraftOffset = 0;
        this.agentSelectedDraftId = '';
        this.agentDraftEdit = null;
        this.agentDraftDirty = false;
        this.agentPendingDraftAction = null;
        this.agentPlanPreview = null;
        this.agentSubmitTaskId = '';
      },

      agentCloseModal: function () {
        if (!this.agentOpen) return;
        if (this.agentDraftDirty && this.agentShowDraftsSection) {
          this.agentOpenPendingDraftConfirm({
            type: 'close',
            title: '当前草稿有未保存的修改',
            desc: '现在关闭窗口会丢失这些未保存的改动，建议先保存草稿。',
            confirmLabel: '放弃修改并关闭'
          });
          return;
        }
        this.agentForceCloseModal();
      },

      agentForceCloseModal: function () {
        if (!this.agentOpen) return;
        this._agentOpenSeq = (this._agentOpenSeq || 0) + 1;
        this.agentOpen = false;
        this.agentResetDraftState();
        this.agentCleanupRuntime();
        this.agentRestoreFocus();
      },

      agentCleanupRuntime: function () {
        if (this._agentPollTimer) {
          clearTimeout(this._agentPollTimer);
          this._agentPollTimer = null;
        }
        this._agentPollInFlight = false;
        if (this._agentCopyTimer) {
          clearTimeout(this._agentCopyTimer);
          this._agentCopyTimer = null;
        }
        this.agentUnbindWindowGuards();
        this.agentConfigText = '';
        this.agentConfigCopied = false;
        this.agentRevokeConfirm = false;
        this.agentPendingDraftAction = null;
      },

      agentRestoreFocus: function () {
        const prev = this._agentPrevFocus;
        this._agentPrevFocus = null;
        this.$nextTick(function () {
          if (prev && prev.isConnected && typeof prev.focus === 'function') {
            prev.focus();
            return;
          }
          const fallback = document.querySelector(
            '[aria-controls="settingsPop"], button[aria-label*="设置"], button[title*="设置"]'
          );
          if (fallback && typeof fallback.focus === 'function') {
            fallback.focus();
          }
        });
      },

      agentOnBackdropClick: function () {
        if (this.agentBusy || this.agentDraftBusy) return;
        if (this.agentPendingDraftAction) {
          this.agentPendingDraftAction = null;
          return;
        }
        if (this.agentRevokeConfirm) {
          this.agentRevokeConfirm = false;
          return;
        }
        this.agentCloseModal();
      },

      agentBindWindowGuards: function () {
        this.agentUnbindWindowGuards();
        const self = this;
        this._agentWindowKeyHandler = function (e) {
          if (!self.agentOpen) return;
          const modalEl = self.$refs.agentModalEl;
          if (modalEl && modalEl.contains(e.target)) {
            return;
          }
          if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            self.agentHandleEscape();
            return;
          }
          if (e.key === 'Tab') {
            e.preventDefault();
            e.stopPropagation();
            const list = getFocusableElements(self.$refs.agentModalBox);
            if (list.length) {
              list[0].focus();
            } else if (self.$refs.agentModalBox) {
              self.$refs.agentModalBox.focus();
            }
            return;
          }
          e.stopPropagation();
        };
        window.addEventListener('keydown', this._agentWindowKeyHandler, true);

        this._agentBeforeUnloadHandler = function (e) {
          if (self.agentOpen && self.agentDraftDirty && self.agentShowDraftsSection) {
            e.preventDefault();
            e.returnValue = '';
          }
        };
        window.addEventListener('beforeunload', this._agentBeforeUnloadHandler);
      },

      agentUnbindWindowGuards: function () {
        if (this._agentWindowKeyHandler) {
          window.removeEventListener('keydown', this._agentWindowKeyHandler, true);
          this._agentWindowKeyHandler = null;
        }
        if (this._agentBeforeUnloadHandler) {
          window.removeEventListener('beforeunload', this._agentBeforeUnloadHandler);
          this._agentBeforeUnloadHandler = null;
        }
      },

      agentHandleEscape: function () {
        if (this.agentPendingDraftAction) {
          this.agentPendingDraftAction = null;
          return;
        }
        if (this.agentRevokeConfirm) {
          this.agentRevokeConfirm = false;
          return;
        }
        this.agentCloseModal();
      },

      agentOnModalKeydown: function (e) {
        if (e.key === 'Escape') {
          e.preventDefault();
          this.agentHandleEscape();
          return;
        }
        if (e.key === 'Tab') {
          const box = this.$refs.agentModalBox;
          const list = getFocusableElements(box);
          if (!list.length) {
            e.preventDefault();
            if (box) box.focus();
            return;
          }
          const first = list[0];
          const last = list[list.length - 1];
          if (e.shiftKey) {
            if (document.activeElement === first || !box.contains(document.activeElement)) {
              e.preventDefault();
              last.focus();
            }
          } else if (document.activeElement === last || !box.contains(document.activeElement)) {
            e.preventDefault();
            first.focus();
          }
        }
      },

      agentScrollBodyToEl: function (el) {
        if (!el) return;
        const body = this.$refs.agentBodyEl;
        const behavior = prefersReducedMotion() ? 'auto' : 'smooth';
        if (body) {
          const top = Math.max(0, el.offsetTop - 12);
          if (typeof body.scrollTo === 'function') {
            body.scrollTo({ top: top, behavior: behavior });
            return;
          }
          body.scrollTop = top;
          return;
        }
        if (typeof el.scrollIntoView === 'function') {
          el.scrollIntoView({ behavior: behavior, block: 'start' });
        }
      },

      agentScrollToConfig: function () {
        const self = this;
        this.$nextTick(function () {
          self.agentScrollBodyToEl(self.$refs.agentConfigCard);
          const copyBtn = self.$refs.agentCopyConfigBtn;
          if (copyBtn && typeof copyBtn.focus === 'function') {
            try {
              copyBtn.focus({ preventScroll: true });
            } catch (_err) {
              copyBtn.focus();
            }
          }
        });
      },

      agentSchedulePoll: function () {
        if (this._agentPollTimer) {
          clearTimeout(this._agentPollTimer);
          this._agentPollTimer = null;
        }
        if (!this.agentOpen || !this.agentDesktopAvailable) return;
        const seq = this._agentOpenSeq;
        const self = this;
        this._agentPollTimer = setTimeout(async function () {
          self._agentPollTimer = null;
          if (!self.agentOpen || seq !== self._agentOpenSeq || !self.agentDesktopAvailable) {
            return;
          }
          if (!self._agentPollInFlight && !self.agentBusy) {
            self._agentPollInFlight = true;
            try {
              const res = await self.agentInvoke('status', {});
              if (self.agentOpen && seq === self._agentOpenSeq) {
                self.agentApplyStatus(res, { syncForm: false });
                if (self._agentStatusErrorShown) {
                  self.agentActionError = '';
                  self._agentStatusErrorShown = false;
                }
              }
            } catch (err) {
              if (self.agentOpen && seq === self._agentOpenSeq) {
                self.agentApplyStatusError(extractErrorMessage(err, '本地服务已失联'));
              }
            } finally {
              self._agentPollInFlight = false;
            }
          }
          if (self.agentOpen && seq === self._agentOpenSeq) {
            self.agentSchedulePoll();
          }
        }, AGENT_POLL_MS);
      },

      agentApplyStatus: function (raw, options) {
        const opts = options || {};
        const next = normalizeStatus(raw);
        this.agentStatus = next;
        this.agentStatusLoaded = true;
        if (opts.forceSyncForm) {
          this._agentPermUserEdited = false;
          this._agentInitialSynced = true;
          this.agentSyncDraftPermsFromStatus();
        } else if (opts.syncForm && !this._agentPermUserEdited && !this.agentPermDirty) {
          this._agentInitialSynced = true;
          this.agentSyncDraftPermsFromStatus();
        }
      },

      agentApplyStatusError: function (message) {
        this.agentStatus = Object.assign({}, this.agentStatus, {
          state: 'error',
          error: String(message || '无法获取本地服务状态').trim()
        });
        this.agentStatusLoaded = true;
      },

      agentSyncDraftPermsFromStatus: function () {
        if (this.agentStatus.paired) {
          this.agentDraftPermissions = normalizePerms(this.agentStatus.permissions);
          this.agentDraftRoots = normalizeRoots(this.agentStatus.roots);
        } else {
          this.agentDraftPermissions = ['read'];
          this.agentDraftRoots = [];
        }
        this.agentPermDirty = false;
        this.agentHighRiskOpen = this.agentSelectedHighRiskCount > 0;
      },

      agentCheckPermDirty: function () {
        if (!this.agentStatus.paired) {
          this.agentPermDirty = false;
          return;
        }
        const serverPerms = normalizePerms(this.agentStatus.permissions);
        const serverRoots = normalizeRoots(this.agentStatus.roots);
        const effectiveRoots = this.agentHasPerm('import') ? normalizeRoots(this.agentDraftRoots) : [];
        const compareServerRoots = serverPerms.indexOf('import') !== -1 ? serverRoots : [];
        this.agentPermDirty =
          !sameStringList(this.agentDraftPermissions, serverPerms) ||
          !sameStringList(effectiveRoots, compareServerRoots);
      },

      agentRefreshStatus: async function (options) {
        const opts = options || {};
        if (!hasTauriCoreInvoke()) {
          this.agentDesktopAvailable = false;
          return;
        }
        const seq = this._agentOpenSeq;
        this.agentChecking = true;
        if (!opts.silent) {
          this.agentActionError = '';
          this._agentStatusErrorShown = false;
        }
        try {
          const res = await this.agentInvoke('status', {});
          if (this.agentOpen && seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { syncForm: Boolean(opts.syncForm) });
          if (this._agentStatusErrorShown) {
            this.agentActionError = '';
            this._agentStatusErrorShown = false;
          }
        } catch (err) {
          if (this.agentOpen && seq !== this._agentOpenSeq) return;
          const msg = extractErrorMessage(err, '无法连接本地服务');
          this.agentApplyStatusError(msg);
          if (!opts.silent) {
            this.agentActionError = formatRetryHint(msg);
            this._agentStatusErrorShown = true;
          }
        } finally {
          this.agentChecking = false;
        }
      },

      agentCheckStatus: function () {
        this.agentNotice = '';
        return this.agentRefreshStatus({ silent: false, syncForm: !this._agentInitialSynced });
      },

      agentHasPerm: function (key) {
        return this.agentDraftPermissions.indexOf(key) !== -1;
      },

      agentTogglePerm: function (key) {
        if (key === 'read' || this.agentBusy) return;
        const list = this.agentDraftPermissions.slice();
        const idx = list.indexOf(key);
        if (idx === -1) {
          list.push(key);
        } else {
          list.splice(idx, 1);
        }
        this._agentPermUserEdited = true;
        this.agentDraftPermissions = normalizePerms(list);
        this.agentActionError = '';
        this.agentNotice = '';
        this.agentCheckPermDirty();
      },

      agentPickRootDir: async function () {
        this.agentActionError = '';
        if (!hasTauriCoreInvoke()) {
          this.agentDesktopAvailable = false;
          this.agentActionError = '需要桌面端才能选择目录';
          return;
        }
        try {
          const picked = await window.__TAURI__.core.invoke('plugin:dialog|open', {
            options: {
              directory: true,
              multiple: true,
              title: '选择允许导入的目录',
              canCreateDirectories: false
            }
          });
          if (!picked) return;
          const rawList = Array.isArray(picked) ? picked : [picked];
          const additions = [];
          for (let i = 0; i < rawList.length; i += 1) {
            const entry = rawList[i];
            if (typeof entry === 'string') {
              additions.push(entry);
            } else if (entry && typeof entry.path === 'string') {
              additions.push(entry.path);
            }
          }
          if (!additions.length) return;
          this._agentPermUserEdited = true;
          this.agentDraftRoots = normalizeRoots(this.agentDraftRoots.concat(additions));
          this.agentCheckPermDirty();
        } catch (err) {
          this.agentActionError = extractErrorMessage(err, '选择目录失败，请重试');
        }
      },

      agentRemoveRootDir: function (idx) {
        if (idx < 0 || idx >= this.agentDraftRoots.length) return;
        const next = this.agentDraftRoots.slice();
        next.splice(idx, 1);
        this._agentPermUserEdited = true;
        this.agentDraftRoots = next;
        this.agentActionError = '';
        this.agentCheckPermDirty();
      },

      agentResetPermEdits: function () {
        this.agentActionError = '';
        this.agentNotice = '';
        this._agentPermUserEdited = false;
        this.agentSyncDraftPermsFromStatus();
      },

      agentBuildPermPayload: function () {
        const permissions = normalizePerms(this.agentDraftPermissions);
        const roots = permissions.indexOf('import') !== -1 ? normalizeRoots(this.agentDraftRoots) : [];
        return { permissions: permissions, roots: roots };
      },

      agentPair: async function () {
        this.agentActionError = '';
        this.agentNotice = '';
        if (this.agentImportMissingRoots) {
          this.agentActionError = '已开启「导入指定目录」，请至少添加一个本地目录';
          return;
        }
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('pair', this.agentBuildPermPayload());
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { forceSyncForm: true });
          this.agentConfigText = res && typeof res.config === 'string' ? res.config : '';
          this.agentConfigCopied = false;
          this.agentNotice = '配对成功，配置长期有效直到撤销，请复制到 Vora 连接';
          if (this.agentConfigText) {
            this.agentScrollToConfig();
          }
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '授权失败，请重试');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      agentFetchConfig: async function () {
        this.agentActionError = '';
        this.agentNotice = '';
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('config', {});
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { syncForm: false });
          this.agentConfigText = res && typeof res.config === 'string' ? res.config : '';
          this.agentConfigCopied = false;
          if (!this.agentConfigText) {
            this.agentActionError = '未获取到配置内容';
          } else {
            this.agentScrollToConfig();
          }
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '获取配置失败');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      agentCopyConfig: async function () {
        if (!this.agentConfigText) return;
        let copied = false;
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          try {
            await navigator.clipboard.writeText(this.agentConfigText);
            copied = true;
          } catch (_err) {
            copied = false;
          }
        }
        if (!copied && this.$refs.agentConfigArea) {
          try {
            const area = this.$refs.agentConfigArea;
            area.focus();
            area.select();
            copied = document.execCommand('copy');
          } catch (_err2) {
            copied = false;
          }
        }
        if (copied) {
          this.agentConfigCopied = true;
          if (this._agentCopyTimer) clearTimeout(this._agentCopyTimer);
          const self = this;
          this._agentCopyTimer = setTimeout(function () {
            self.agentConfigCopied = false;
          }, 2200);
        } else {
          this.agentActionError = '自动复制失败，请手动全选下方配置复制';
        }
      },

      agentHideConfig: function () {
        this.agentConfigText = '';
        this.agentConfigCopied = false;
      },

      agentSavePerms: async function () {
        this.agentActionError = '';
        this.agentNotice = '';
        if (this.agentImportMissingRoots) {
          this.agentActionError = '已开启「导入指定目录」，请至少添加一个本地目录';
          return;
        }
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('save', this.agentBuildPermPayload());
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { forceSyncForm: true });
          this.agentNotice = '权限已保存，请在 Vora 中重新连接以应用新权限';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '保存权限失败');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      agentPause: async function () {
        this.agentActionError = '';
        this.agentNotice = '';
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('pause', {});
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { syncForm: false });
          this.agentNotice = '已暂停，当前会话已失效';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '暂停失败');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      agentResume: async function () {
        this.agentActionError = '';
        this.agentNotice = '';
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('resume', {});
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { syncForm: false });
          this.agentNotice = '已恢复，请在 Vora 中重新连接';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '恢复失败');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      agentOpenRevokeConfirm: function () {
        this.agentActionError = '';
        this.agentNotice = '';
        this.agentPendingDraftAction = null;
        this.agentRevokeConfirm = true;
        const self = this;
        this.$nextTick(function () {
          self.agentScrollBodyToEl(self.$refs.agentRevokeCard);
          if (self.$refs.agentRevokeCancelBtn) {
            self.$refs.agentRevokeCancelBtn.focus();
          }
        });
      },

      agentCancelRevoke: function () {
        this.agentRevokeConfirm = false;
      },

      agentConfirmRevoke: async function () {
        this.agentActionError = '';
        this.agentNotice = '';
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('revoke', {});
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentRevokeConfirm = false;
          this.agentConfigText = '';
          this.agentConfigCopied = false;
          this.agentResetDraftState();
          this.agentApplyStatus(res, { forceSyncForm: true });
          this.agentNotice = '已撤销配对，旧配置已作废，已排队出片会继续完成';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '撤销配对失败');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      /* ── 草稿人工检查与出片 ─────────────────────────────── */
      agentFindDraftById: function (draftId) {
        if (!draftId) return null;
        for (let i = 0; i < this.agentDrafts.length; i += 1) {
          if (this.agentDrafts[i].draft_id === draftId) {
            return this.agentDrafts[i];
          }
        }
        return null;
      },

      agentComputeDraftDirty: function () {
        if (!this.agentDraftEdit) return false;
        const orig = this.agentFindDraftById(this.agentDraftEdit.draft_id);
        if (!orig) return true;
        if (String(this.agentDraftEdit.name || '') !== String(orig.name || '')) return true;
        const curItems = Array.isArray(this.agentDraftEdit.items) ? this.agentDraftEdit.items : [];
        const origItems = Array.isArray(orig.items) ? orig.items : [];
        if (curItems.length !== origItems.length) return true;
        for (let i = 0; i < curItems.length; i += 1) {
          const curVal = curItems[i].count == null ? '' : String(curItems[i].count).trim();
          const origVal = origItems[i].count == null ? '' : String(origItems[i].count).trim();
          if (curVal !== origVal) return true;
        }
        return false;
      },

      agentOpenPendingDraftConfirm: function (action) {
        this.agentRevokeConfirm = false;
        this.agentPendingDraftAction = action;
        const self = this;
        this.$nextTick(function () {
          self.agentScrollBodyToEl(self.$refs.agentDraftConfirmCard);
          if (self.$refs.agentDraftConfirmCancelBtn) {
            self.$refs.agentDraftConfirmCancelBtn.focus();
          }
        });
      },

      agentCancelPendingDraftAction: function () {
        this.agentPendingDraftAction = null;
      },

      agentConfirmPendingDraftAction: function () {
        const pending = this.agentPendingDraftAction;
        this.agentPendingDraftAction = null;
        if (!pending) return;
        if (pending.type === 'close') {
          this.agentForceCloseModal();
          return;
        }
        if (pending.type === 'select') {
          this.agentSelectDraft(pending.draft);
          return;
        }
        if (pending.type === 'refresh' || pending.type === 'page') {
          this.agentLoadDrafts(pending.offset);
        }
      },

      agentToggleDraftsSection: function () {
        this.agentDraftsOpen = !this.agentDraftsOpen;
        if (this.agentDraftsOpen && !this.agentDraftsLoaded && !this.agentDraftsLoading) {
          this.agentLoadDrafts(0);
        }
      },

      agentRequestRefreshDrafts: function () {
        if (this.agentDraftsLoading || this.agentDraftBusy) return;
        if (this.agentDraftDirty) {
          this.agentOpenPendingDraftConfirm({
            type: 'refresh',
            offset: this.agentDraftOffset,
            title: '当前草稿有未保存的修改',
            desc: '刷新列表会覆盖未保存的改动，建议先保存草稿。',
            confirmLabel: '放弃修改并刷新'
          });
          return;
        }
        this.agentLoadDrafts(this.agentDraftOffset);
      },

      agentRequestDraftPage: function (delta) {
        if (this.agentDraftsLoading || this.agentDraftBusy) return;
        const nextOffset = Math.max(0, this.agentDraftOffset + delta * this.agentDraftLimit);
        if (nextOffset === this.agentDraftOffset) return;
        if (delta > 0 && !this.agentDraftHasNext) return;
        if (this.agentDraftDirty) {
          this.agentOpenPendingDraftConfirm({
            type: 'page',
            offset: nextOffset,
            title: '当前草稿有未保存的修改',
            desc: '翻页会丢失当前未保存的改动，建议先保存草稿。',
            confirmLabel: '放弃修改并翻页'
          });
          return;
        }
        this.agentLoadDrafts(nextOffset);
      },

      agentRequestSelectDraft: function (draft) {
        if (!draft || draft.draft_id === this.agentSelectedDraftId || this.agentDraftBusy) return;
        if (this.agentDraftDirty) {
          this.agentOpenPendingDraftConfirm({
            type: 'select',
            draft: draft,
            title: '当前草稿有未保存的修改',
            desc: '切换草稿会丢失当前未保存的改动，建议先保存草稿。',
            confirmLabel: '放弃修改并切换'
          });
          return;
        }
        this.agentSelectDraft(draft);
      },

      agentLoadDrafts: async function (offset, isFallback) {
        if (!this.agentShowDraftsSection) return;
        const targetOffset = typeof offset === 'number' && offset >= 0 ? offset : 0;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentPendingDraftAction = null;
        const seq = this._agentOpenSeq;
        this.agentDraftsLoading = true;
        try {
          const res = await this.agentInvoke('drafts', {
            offset: targetOffset,
            limit: this.agentDraftLimit
          });
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          const items = res && Array.isArray(res.items) ? deepClone(res.items) : [];
          const rawTotal = res && res.total != null ? Number(res.total) : NaN;
          const total = Number.isFinite(rawTotal) && rawTotal >= 0 ? rawTotal : (targetOffset + items.length);

          if (!isFallback && targetOffset > 0 && items.length === 0 && total > 0) {
            const lastOffset = Math.floor((total - 1) / this.agentDraftLimit) * this.agentDraftLimit;
            this.agentDraftsLoading = false;
            return this.agentLoadDrafts(lastOffset, true);
          }

          this.agentDraftOffset = targetOffset;
          this.agentDraftTotal = total;
          this.agentDrafts = items;
          this.agentDraftsLoaded = true;
          this.agentPlanPreview = null;
          this.agentSubmitTaskId = '';

          if (!items.length) {
            this.agentSelectedDraftId = '';
            this.agentDraftEdit = null;
            this.agentDraftDirty = false;
          } else {
            const match = this.agentFindDraftById(this.agentSelectedDraftId);
            this.agentSelectDraft(match || items[0]);
          }
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentDraftError = extractErrorMessage(err, '加载草稿列表失败');
          }
        } finally {
          this.agentDraftsLoading = false;
        }
      },

      agentSelectDraft: function (draft) {
        if (!draft) return;
        this.agentSelectedDraftId = draft.draft_id;
        this.agentDraftEdit = deepClone(draft);
        if (!Array.isArray(this.agentDraftEdit.items)) {
          this.agentDraftEdit.items = [];
        }
        this.agentDraftDirty = false;
        this.agentPendingDraftAction = null;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentPlanPreview = null;
        this.agentSubmitTaskId = '';
      },

      agentRevertDraftEdits: function () {
        if (!this.agentDraftEdit) return;
        const orig = this.agentFindDraftById(this.agentDraftEdit.draft_id);
        if (orig) {
          this.agentSelectDraft(orig);
        }
      },

      agentOnDraftFieldChange: function () {
        this.agentDraftDirty = this.agentComputeDraftDirty();
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentPlanPreview = null;
        this.agentSubmitTaskId = '';
      },

      agentOnCountKeydown: function (idx, event) {
        const key = event.key;
        if (key === 'ArrowUp') {
          event.preventDefault();
          this.agentStepDraftItemCount(idx, 1);
          return;
        }
        if (key === 'ArrowDown') {
          event.preventDefault();
          this.agentStepDraftItemCount(idx, -1);
          return;
        }
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        const allowed = ['Backspace', 'Delete', 'Tab', 'ArrowLeft', 'ArrowRight', 'Home', 'End', 'Enter'];
        if (allowed.indexOf(key) !== -1) return;
        if (!/^\d$/.test(key)) {
          event.preventDefault();
        }
      },

      agentOnCountInput: function (idx, event) {
        if (!this.agentDraftEdit || !Array.isArray(this.agentDraftEdit.items)) return;
        const entry = this.agentDraftEdit.items[idx];
        if (!entry) return;
        const raw = String(event && event.target ? event.target.value : '');
        const parsed = parseStrictPositiveInt(raw);
        entry.count = parsed !== null ? parsed : raw;
        this.agentOnDraftFieldChange();
      },

      agentStepDraftItemCount: function (idx, delta) {
        if (!this.agentDraftEdit || !Array.isArray(this.agentDraftEdit.items)) return;
        const entry = this.agentDraftEdit.items[idx];
        if (!entry) return;
        const parsed = parseStrictPositiveInt(entry.count);
        const fallback = Math.floor(Number(entry.count));
        const base = parsed !== null ? parsed : (Number.isFinite(fallback) && fallback >= 1 ? fallback : 1);
        const next = Math.max(1, base + delta);
        if (next !== entry.count) {
          entry.count = next;
          this.agentOnDraftFieldChange();
        }
      },

      agentIsCountInvalid: function (val) {
        return parseStrictPositiveInt(val) === null;
      },

      agentSaveDraft: async function () {
        if (!this.agentDraftEdit) return;
        this.agentDraftError = '';
        this.agentDraftNotice = '';

        const name = String(this.agentDraftEdit.name || '').trim();
        if (!name) {
          this.agentDraftError = '草稿名称不能为空';
          return;
        }

        const origItems = Array.isArray(this.agentDraftEdit.items) ? this.agentDraftEdit.items : [];
        const items = [];
        for (let i = 0; i < origItems.length; i += 1) {
          const rawItem = origItems[i];
          const count = parseStrictPositiveInt(rawItem.count);
          if (count === null) {
            this.agentDraftError = '出片数量只支持大于 0 的整数，不能填写小数';
            return;
          }
          items.push(Object.assign({}, deepClone(rawItem), { count: count }));
        }

        const payload = Object.assign({}, deepClone(this.agentDraftEdit), {
          draft_id: this.agentDraftEdit.draft_id,
          revision: this.agentDraftEdit.revision,
          name: name,
          items: items
        });

        const seq = this._agentOpenSeq;
        this.agentDraftBusy = true;
        try {
          const updated = await this.agentInvoke('draft_save', payload);
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;

          const merged = Object.assign(
            {},
            payload,
            updated && typeof updated === 'object' ? deepClone(updated) : {}
          );
          if (!Array.isArray(merged.items)) {
            merged.items = items;
          }

          const nextList = this.agentDrafts.slice();
          let replaced = false;
          for (let j = 0; j < nextList.length; j += 1) {
            if (nextList[j].draft_id === merged.draft_id) {
              nextList[j] = deepClone(merged);
              replaced = true;
              break;
            }
          }
          if (!replaced) {
            nextList.push(deepClone(merged));
          }
          this.agentDrafts = nextList;
          this.agentDraftEdit = deepClone(merged);
          this.agentDraftDirty = false;
          this.agentPendingDraftAction = null;
          this.agentPlanPreview = null;
          this.agentSubmitTaskId = '';
          this.agentDraftNotice = '草稿已保存，可点击「预检计划」核对容量';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentDraftError = extractErrorMessage(err, '保存草稿失败');
          }
        } finally {
          this.agentDraftBusy = false;
        }
      },

      agentPreviewPlan: async function () {
        if (!this.agentDraftEdit || this.agentDraftDirty) return;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentSubmitTaskId = '';
        const seq = this._agentOpenSeq;
        const targetId = this.agentDraftEdit.draft_id;
        const targetRev = this.agentDraftEdit.revision;
        this.agentDraftBusy = true;
        try {
          const res = await this.agentInvoke('plan_preview', {
            draft_id: targetId,
            revision: targetRev
          });
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          if (!this.agentDraftEdit || this.agentDraftEdit.draft_id !== targetId || this.agentDraftDirty) {
            return;
          }
          this.agentPlanPreview = {
            draft_id: targetId,
            revision: targetRev,
            plan_id: res && res.plan_id != null ? String(res.plan_id) : '',
            blocked: Boolean(res && res.blocked),
            rows: normalizePlanRows(res && res.rows),
            suggestions: normalizeStringList(res && res.suggestions)
          };
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentPlanPreview = null;
            this.agentDraftError = extractErrorMessage(err, '预检失败');
          }
        } finally {
          this.agentDraftBusy = false;
        }
      },

      agentSubmitPlan: async function () {
        if (!this.agentCanSubmitPlan) return;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        const seq = this._agentOpenSeq;
        const planId = this.agentPlanPreview.plan_id;
        this.agentDraftBusy = true;
        try {
          const res = await this.agentInvoke('task_submit', { plan_id: planId });
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentSubmitTaskId = res && res.task_id != null ? String(res.task_id) : '';
          this.agentPlanPreview = null;
          this.agentDraftNotice = this.agentSubmitTaskId
            ? ('出片任务已提交（' + this.agentSubmitTaskId + '）')
            : '出片任务已提交';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentDraftError = extractErrorMessage(err, '提交出片任务失败');
          }
        } finally {
          this.agentDraftBusy = false;
        }
      }
    }
  };
})();
