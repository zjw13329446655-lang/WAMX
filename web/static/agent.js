const agentWorkspace = (function () {
  const AGENT_POLL_MS = 4000;

  const STANDARD_PERMS = [
    {
      key: 'read',
      label: '基础读取',
      desc: '读取素材与工程基础元数据（必选）',
      locked: true
    },
    {
      key: 'import',
      label: '导入指定目录',
      desc: '允许从已授权的本地目录导入素材',
      locked: false
    },
    {
      key: 'organize',
      label: '素材整理',
      desc: '编辑素材信息与剪裁片段',
      locked: false
    },
    {
      key: 'edit',
      label: '编辑框架与草稿',
      desc: '修改框架、预设与出片草稿',
      locked: false
    },
    {
      key: 'results',
      label: '整理成片',
      desc: '归档和整理已生成的成片结果',
      locked: false
    },
    {
      key: 'analyze',
      label: '写入分析',
      desc: '将素材分析结果写入本地记录',
      locked: false
    }
  ];

  const HIGH_RISK_PERMS = [
    {
      key: 'render',
      label: '直接出片控制',
      desc: '可直接批量出片、取消或重试任务，无需回 WAMX 确认'
    },
    {
      key: 'frames',
      label: '发送抽帧图片',
      desc: '发送视频抽帧给云模型，可能计费；未启用图像时可用已有文字分析'
    },
    {
      key: 'files',
      label: '提供源文件与内容',
      desc: '提供源文件路径和原始内容给云模型，可能计费；未启用图像时可用已有文字分析'
    },
    {
      key: 'destructive',
      label: '破坏性操作',
      desc: '允许移除记录和删除成片等不可逆操作'
    }
  ];

  const ALL_PERM_KEYS = STANDARD_PERMS.concat(HIGH_RISK_PERMS).map(function (p) {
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
        agentUserTouchedPerms: false,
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
        agentSelectedDraftId: '',
        agentDraftEdit: null,
        agentDraftDirty: false,
        agentPlanPreview: null,
        agentSubmitTaskId: '',

        agentLogsOpen: false
      };
    },

    computed: {
      agentStandardPermDefs: function () {
        return STANDARD_PERMS;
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
        return STATE_LABELS[this.agentStatus.state] || '未知状态';
      },

      agentRowStatusText: function () {
        if (!this.agentDesktopAvailable) return '需要桌面端';
        if (this.agentChecking && !this.agentStatusLoaded) return '检测中…';
        if (this.agentStatus.state === 'error' && this.agentStatus.error) {
          return '异常 · ' + this.agentStatus.error;
        }
        return STATE_LABELS[this.agentStatus.state] || '未配对';
      },

      agentRowStatusTitle: function () {
        if (!this.agentDesktopAvailable) return 'Vora Agent 仅在 WAMX 桌面端可用';
        if (this.agentStatus.state === 'error' && this.agentStatus.error) {
          return '异常：' + this.agentStatus.error;
        }
        return this.agentRowStatusText;
      },

      agentStateHint: function () {
        if (!this.agentDesktopAvailable) return '请在 WAMX 桌面应用中连接和管理 Vora Agent。';
        const state = this.agentStatus.state;
        if (state === 'connected') return 'Vora 已连接，保持 WAMX 开启以维持当前会话。';
        if (state === 'waiting') return '配置已就绪，请在 Vora 的 MCP 连接器中粘贴配置并保持 WAMX 开启。';
        if (state === 'offline') return '当前未检测到活跃会话，可在 Vora 中重新连接。';
        if (state === 'paused') return '已暂停且原会话已失效；点击「恢复」后可在 Vora 重新连接。';
        if (state === 'error') return this.agentStatus.error || '连接状态异常，请点击「检测」重试。';
        return '尚未配对，选择所需权限后点击「授权并生成配置」。';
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
            this.agentRefreshStatus({ silent: true, syncForm: !this.agentOpen });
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
      this.agentDesktopAvailable = hasTauriCoreInvoke();
      if (this.settingsOpen && this.agentDesktopAvailable) {
        this.agentRefreshStatus({ silent: true, syncForm: true });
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
        this.agentActionError = '';
        this.agentNotice = '';
        this.agentRevokeConfirm = false;
        this.agentConfigText = '';
        this.agentConfigCopied = false;
        this.agentPermDirty = false;
        this.agentUserTouchedPerms = false;
        this.agentPermsOpen = true;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentPlanPreview = null;
        this.agentSubmitTaskId = '';

        this.agentSyncDraftPermsFromStatus();
        this.agentOpen = true;
        this.agentBindWindowKeyGuard();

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

      agentCloseModal: function () {
        if (!this.agentOpen) return;
        this._agentOpenSeq = (this._agentOpenSeq || 0) + 1;
        this.agentOpen = false;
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
        this.agentUnbindWindowKeyGuard();
        this.agentConfigText = '';
        this.agentConfigCopied = false;
        this.agentRevokeConfirm = false;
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
        if (this.agentRevokeConfirm) {
          this.agentRevokeConfirm = false;
          return;
        }
        this.agentCloseModal();
      },

      agentBindWindowKeyGuard: function () {
        this.agentUnbindWindowKeyGuard();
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
      },

      agentUnbindWindowKeyGuard: function () {
        if (this._agentWindowKeyHandler) {
          window.removeEventListener('keydown', this._agentWindowKeyHandler, true);
          this._agentWindowKeyHandler = null;
        }
      },

      agentHandleEscape: function () {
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
              }
            } catch (_err) {
              // 轮询失败保持静默，避免打断当前编辑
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
        if (opts.syncForm) {
          this.agentSyncDraftPermsFromStatus();
        }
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
        this.agentUserTouchedPerms = false;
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
        }
        try {
          const res = await this.agentInvoke('status', {});
          if (this.agentOpen && seq !== this._agentOpenSeq) return;
          const shouldSync = Boolean(opts.syncForm) && !this.agentPermDirty && !this.agentUserTouchedPerms;
          this.agentApplyStatus(res, { syncForm: shouldSync });
        } catch (err) {
          if (!opts.silent) {
            this.agentActionError = extractErrorMessage(err, '检测状态失败');
          }
        } finally {
          this.agentChecking = false;
        }
      },

      agentCheckStatus: function () {
        this.agentNotice = '';
        return this.agentRefreshStatus({ silent: false, syncForm: false });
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
        this.agentDraftPermissions = normalizePerms(list);
        this.agentUserTouchedPerms = true;
        this.agentActionError = '';
        this.agentNotice = '';
        this.agentCheckPermDirty();
      },

      agentPickRootDir: async function () {
        this.agentActionError = '';
        const dialog = window.__TAURI__ && window.__TAURI__.dialog;
        if (!dialog || typeof dialog.open !== 'function') {
          this.agentActionError = '当前环境未提供系统目录选择框';
          return;
        }
        try {
          const picked = await dialog.open({
            directory: true,
            multiple: true,
            title: '选择允许导入的目录'
          });
          if (!picked) return;
          const additions = Array.isArray(picked) ? picked : [picked];
          this.agentDraftRoots = normalizeRoots(this.agentDraftRoots.concat(additions));
          this.agentUserTouchedPerms = true;
          this.agentCheckPermDirty();
        } catch (err) {
          this.agentActionError = extractErrorMessage(err, '选择目录失败');
        }
      },

      agentRemoveRootDir: function (idx) {
        if (idx < 0 || idx >= this.agentDraftRoots.length) return;
        const next = this.agentDraftRoots.slice();
        next.splice(idx, 1);
        this.agentDraftRoots = next;
        this.agentUserTouchedPerms = true;
        this.agentActionError = '';
        this.agentCheckPermDirty();
      },

      agentResetPermEdits: function () {
        this.agentActionError = '';
        this.agentNotice = '';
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
          this.agentActionError = '已启用「导入指定目录」，请至少添加一个本地目录';
          return;
        }
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('pair', this.agentBuildPermPayload());
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { syncForm: true });
          this.agentConfigText = res && typeof res.config === 'string' ? res.config : '';
          this.agentConfigCopied = false;
          this.agentNotice = '已授权并生成一次性配置，请复制到 Vora 的 MCP 连接器';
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
          this.agentActionError = '已启用「导入指定目录」，请至少添加一个本地目录';
          return;
        }
        const seq = this._agentOpenSeq;
        this.agentBusy = true;
        try {
          const res = await this.agentInvoke('save', this.agentBuildPermPayload());
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          this.agentApplyStatus(res, { syncForm: true });
          this.agentNotice = '权限已保存';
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
        this.agentRevokeConfirm = true;
        this.$nextTick(function () {
          if (this.$refs.agentRevokeCancelBtn) {
            this.$refs.agentRevokeCancelBtn.focus();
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
          this.agentApplyStatus(res, { syncForm: true });
          this.agentNotice = '已撤销配对，旧配置已作废，已排队出片将继续完成';
        } catch (err) {
          if (this.agentOpen && seq === this._agentOpenSeq) {
            this.agentActionError = extractErrorMessage(err, '撤销配对失败');
          }
        } finally {
          this.agentBusy = false;
        }
      },

      /* ── 草稿人工检查与出片 ─────────────────────────────── */
      agentToggleDraftsSection: function () {
        this.agentDraftsOpen = !this.agentDraftsOpen;
        if (this.agentDraftsOpen && !this.agentDraftsLoaded && !this.agentDraftsLoading) {
          this.agentLoadDrafts();
        }
      },

      agentLoadDrafts: async function () {
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        const seq = this._agentOpenSeq;
        this.agentDraftsLoading = true;
        try {
          const res = await this.agentInvoke('drafts', {});
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;
          const items = res && Array.isArray(res.items) ? deepClone(res.items) : [];
          this.agentDrafts = items;
          this.agentDraftsLoaded = true;
          this.agentPlanPreview = null;
          this.agentSubmitTaskId = '';

          if (!items.length) {
            this.agentSelectedDraftId = '';
            this.agentDraftEdit = null;
            this.agentDraftDirty = false;
          } else {
            let match = null;
            for (let i = 0; i < items.length; i += 1) {
              if (items[i].draft_id === this.agentSelectedDraftId) {
                match = items[i];
                break;
              }
            }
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
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentPlanPreview = null;
        this.agentSubmitTaskId = '';
      },

      agentOnDraftFieldChange: function () {
        this.agentDraftDirty = true;
        this.agentDraftError = '';
        this.agentDraftNotice = '';
        this.agentPlanPreview = null;
        this.agentSubmitTaskId = '';
      },

      agentStepDraftItemCount: function (idx, delta) {
        if (!this.agentDraftEdit || !Array.isArray(this.agentDraftEdit.items)) return;
        const entry = this.agentDraftEdit.items[idx];
        if (!entry) return;
        const current = parseInt(entry.count, 10);
        const base = Number.isFinite(current) ? current : 1;
        const next = Math.max(1, base + delta);
        if (next !== entry.count) {
          entry.count = next;
          this.agentOnDraftFieldChange();
        }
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
          const numVal = Number(rawItem.count);
          const count = parseInt(rawItem.count, 10);
          if (!Number.isFinite(numVal) || !Number.isInteger(numVal) || count < 1) {
            this.agentDraftError = '所有条目数量必须为不小于 1 的整数';
            return;
          }
          items.push(Object.assign({}, deepClone(rawItem), { count: count }));
        }

        const seq = this._agentOpenSeq;
        this.agentDraftBusy = true;
        try {
          const updated = await this.agentInvoke('draft_save', {
            draft_id: this.agentDraftEdit.draft_id,
            revision: this.agentDraftEdit.revision,
            name: name,
            items: items
          });
          if (!this.agentOpen || seq !== this._agentOpenSeq) return;

          const merged = Object.assign(
            {},
            deepClone(this.agentDraftEdit),
            updated && typeof updated === 'object' ? deepClone(updated) : { name: name, items: items }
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
          this.agentPlanPreview = null;
          this.agentSubmitTaskId = '';
          this.agentDraftNotice = '草稿已保存，可进行预检';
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
            rows: res && Array.isArray(res.rows) ? deepClone(res.rows) : []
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
            ? '出片任务已提交（' + this.agentSubmitTaskId + '）'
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
