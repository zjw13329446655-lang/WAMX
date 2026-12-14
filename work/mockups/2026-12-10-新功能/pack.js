/* WAMX 样张 · 「输出与包装」容器（B 全宽页 / C 抽屉共用内容）
   5 个分区：输出规格 / 画面 / 音频 BGM / 字幕 / 包装
   复用真实应用 class：.seg .switch .btn .input .badge .panel .tabs 等 */
(function () {
  const I = window.M.ICON;
  const D = window.DATA;

  const SW = (on, label) => '<label class="switch"><input type="checkbox" aria-label="' + (label || '') + '"' +
    (on ? ' checked' : '') + '><span class="track"></span><span class="knob"></span></label>';

  const LV = (items, onIdx, name, dim) => '<div class="mk-levels" role="group" aria-label="' + name + '">' +
    items.map((t, i) => '<button type="button" class="mk-level' + (i === onIdx ? ' on' : '') + (dim ? ' dim' : '') + '"' +
      (i === onIdx ? ' aria-pressed="true"' : ' aria-pressed="false"') + '>' + t +
      '<span class="ck" aria-hidden="true">' + I.check + '</span></button>').join('') + '</div>';

  const SEG = (items, onIdx) => '<span class="seg" role="group">' +
    items.map((t, i) => '<button type="button"' + (i === onIdx ? ' class="on"' : '') + '>' + t + '</button>').join('') +
    '</span>';

  const FIELD = (label, ctl) => '<div class="mk-field"><span class="lbl">' + label + '</span><div class="ctl">' + ctl + '</div></div>';

  /* 通用滑杆：轨道已选段 --text-1、未选段 --accent-bg；数值实时显示在右侧。
     o = { min, max, step, unit, zero, label } —— 淡入淡出 0–5s/0.1s、水印大小 5–30%、透明度 10–100% 共用 */
  function slider(id, val, label, o) {
    o = o || {};
    const min = o.min !== undefined ? o.min : 0;
    const max = o.max !== undefined ? o.max : 5;
    const step = o.step !== undefined ? o.step : 0.1;
    const unit = o.unit !== undefined ? o.unit : 's';
    const zero = o.zero !== undefined ? o.zero : '无';
    const pct = Math.round((val - min) / (max - min) * 1000) / 10;
    return '<span class="mk-slider-row">' +
      '<input type="range" class="mk-slider" id="mk-' + id + '"' +
      ' min="' + min + '" max="' + max + '" step="' + step + '" value="' + val + '"' +
      ' data-unit="' + unit + '" data-zero="' + zero + '" data-dec="' + (step < 1 ? 1 : 0) + '"' +
      ' style="--pct:' + pct + '%" aria-label="' + label + '">' +
      '<output class="mk-slider-val" for="mk-' + id + '">' + fmtVal(val, unit, zero, step < 1 ? 1 : 0) + '</output>' +
      '</span>';
  }
  function fmtVal(v, unit, zero, dec) {
    const n = Number(v);
    if (n === 0) return zero;
    return (dec > 0 ? n.toFixed(dec) : String(n)) + unit;
  }

  /* ───────── ① 输出规格 ───────── */
  function specHTML() {
    return '' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>命名规则</b><span>默认</span></div>' +
      FIELD('预设', '<select class="input" style="max-width:300px" aria-label="命名预设">' +
        D.naming.map((n, i) => '<option' + (i === 0 ? ' selected' : '') + '>' + n.label + '</option>').join('') + '</select>') +
      FIELD('模板', '<input class="input" value="{框架}_{序号}_{比例}" disabled aria-label="命名模板" style="max-width:300px">' +
        '<button type="button" class="btn btn-sm btn-ghost">自定义…</button>') +
      FIELD('文件名预览', '<span class="mk-file" title="实际落盘名">收纳盒口播_01_9x16.mp4</span>') +
      '</div>' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>音量</b><span>默认</span></div>' +
      FIELD('统一响度', SW(false, '统一响度') + '<span class="hint">开启后整批重新编码，出片变慢</span>') +
      '</div>';
  }

  /* ───────── ② 画面 ───────── */
  function fxRow(name, items, onIdx, note) {
    return '<div class="mk-field"><span class="lbl">' + name + '</span><div class="ctl">' +
      (items ? LV(items, onIdx, name + '强度') : '<span class="hint">' + (note || '') + '</span>') +
      (items && note ? '<span class="hint">' + note + '</span>' : '') + '</div></div>';
  }
  function visualHTML() {
    return '' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>效果</b><span>每条成片自动套用</span></div>' +
      '<div class="mk-fx">' +
      '<div class="mk-fx-row">' + SW(true, '变速') + '<span class="n">变速</span>' + LV(['轻', '标准', '强'], 1, '变速强度') + '</div>' +
      '<div class="mk-fx-row">' + SW(false, '镜像') + '<span class="n">镜像</span><span class="hint">约半数成片水平镜像</span></div>' +
      '<div class="mk-fx-row">' + SW(true, '放大') + '<span class="n">放大</span>' + LV(['轻', '标准', '强'], 0, '放大强度') + '</div>' +
      '<div class="mk-fx-row">' + SW(true, '调色') + '<span class="n">调色</span>' + LV(['轻', '标准', '强'], 1, '调色强度') + '</div>' +
      '</div></div>' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>画面填充</b><span>默认</span></div>' +
      FIELD('填充方式', SEG(['黑边', '模糊背景', '裁切'], 1) + '<span class="hint">仅当素材比例与成片尺寸不同时生效</span>') +
      '</div>' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>封面</b><span>默认</span></div>' +
      FIELD('封面帧', SEG(['首帧', '第 N 秒'], 0) +
        '<input class="input" style="width:88px" value="3" aria-label="第几秒" disabled>') +
      '</div>';
  }

  /* ───────── ③ 音频 BGM ───────── */
  function trackLine(t) {
    return '<div class="mk-track-line">' +
      '<span class="ico">' + I.music + '</span>' +
      '<span class="nm"><b>' + t.name + '</b><span>' + t.dur + ' · ' + t.size + '</span></span>' +
      '<span class="tags">' + t.tags.map(x => '<span class="badge">' + x + '</span>').join('') + '</span>' +
      '<button type="button" class="btn btn-sm btn-ghost">更换</button>' +
      '<button type="button" class="btn btn-sm btn-ghost">' + I.play + '试听</button>' +
      '</div>';
  }

  function scopeGlobal() {
    return '' +
      FIELD('选曲方式', SEG(['固定一首', '每批随机一首'], 0)) +
      FIELD('曲目', trackLine(D.music[0]).replace('class="mk-track-line"', 'class="mk-track-line in-ctl"')) +
      '';
  }
  function scopeBatch() {
    const rows = D.frameworks.map(f =>
      '<tr><td><b>' + f.name + '</b><div class="sub">' + f.slots + ' 槽位 · 本批 ' + f.count + ' 条</div></td>' +
      '<td class="mono">夏日轻快</td><td><span class="badge">沿用全局</span></td>' +
      '<td class="right"><button type="button" class="btn btn-sm btn-ghost">单独选曲…</button></td></tr>').join('');
    return '<table class="mk-table mk-table-in"><thead><tr><th>框架</th><th>当前 BGM</th><th>来源</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>' +
      '<p class="mk-note">' + I.info + '<span>按框架批次设置会覆盖全局；未单独设置的框架沿用全局。</span></p>';
  }
  function scopeSingle() {
    const rows = [];
    D.frameworks.forEach(f => {
      for (let i = 1; i <= f.count && rows.length < 6; i++) {
        rows.push('<tr><td class="mono">#' + String(rows.length + 1).padStart(2, '0') + '</td>' +
          '<td>' + f.name + '</td><td class="mono">夏日轻快</td>' +
          '<td><span class="badge">沿用</span></td>' +
          '<td class="right"><button type="button" class="btn btn-sm btn-ghost">单独选曲…</button></td></tr>');
      }
    });
    return '<div class="mk-filter-line"><span class="chip chip-filter on">仅看未覆盖 <em>12</em></span>' +
      '<span class="chip chip-filter">已覆盖 0</span><span class="hint">共 12 条，按产出顺序排列（此处列前 6 条）</span></div>' +
      '<div class="mk-scroll"><table class="mk-table mk-table-in"><thead><tr><th>序号</th><th>来源框架</th><th>当前 BGM</th><th>来源</th><th></th></tr></thead><tbody>' +
      rows.join('') + '</tbody></table></div>';
  }
  function scopeClip() {
    const rows = D.clips.map(c =>
      '<tr><td><b>' + c.name + '</b><div class="sub">' + c.from + '</div></td><td class="mono">' + c.dur + '</td>' +
      '<td><span class="badge">跟随全局</span></td>' +
      '<td class="right"><button type="button" class="btn btn-sm btn-ghost">单独配乐…</button></td></tr>').join('');
    return '<table class="mk-table mk-table-in"><thead><tr><th>片段</th><th>时长</th><th>当前 BGM</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>' +
      '<p class="mk-note">' + I.info + '<span>片段优先：给片段单独配乐后，该片段区间只放片段音乐（混音、不替换原声），全局 BGM 在这一段让位。</span></p>';
  }
  const SCOPE = { global: scopeGlobal, batch: scopeBatch, single: scopeSingle, clip: scopeClip };
  const SCOPE_LABEL = { global: '全局', batch: '按框架批次', single: '单条成片', clip: '片段 BGM' };

  function audioHTML(scope) {
    scope = scope || 'global';
    const panel = SCOPE[scope] ? SCOPE[scope]() : '';
    return '' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>背景音乐</b><span>已设置</span></div>' +
      FIELD('BGM', SW(true, 'BGM') + '<span class="hint">与原声混音，不替换口播</span>') +
      FIELD('应用范围', SEG(['全局', '按框架批次', '单条成片', '片段 BGM'], ['global', 'batch', 'single', 'clip'].indexOf(scope))) +
      '<div class="mk-sub">' + panel + '</div>' +
      '</div>' +
      volSecHTML();
  }

  function volSecHTML() {
    return '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>音量与淡化</b><span>默认中 · 淡入 0.3s · 淡出 1.5s</span></div>' +
      FIELD('音量', LV(['低', '中', '高'], 1, 'BGM 音量')) +
      FIELD('淡入', slider('fadeIn', 0.3, '淡入时长')) +
      FIELD('淡出', slider('fadeOut', 1.5, '淡出时长')) +
      FIELD('循环', SW(true, '循环') + '<span class="hint">音乐比成片短时自动循环</span>') +
      '</div>';
  }

  /* ───────── ④ 字幕 ───────── */
  function subtitleHTML() {
    return '' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>原片字幕遮挡</b><span>已开启</span></div>' +
      '<div class="mk-split">' +
      '<div class="mk-ref-wrap">' +
      '<div class="mk-ref" id="mkRef"><img src="assets/ref-frame.jpg" alt="参考帧" draggable="false">' +
      '<div class="mk-box" id="mkBox" style="left:4%;top:74%;width:92%;height:15%"><span class="tag">遮挡区域</span>' +
      '<i class="h hw"></i><i class="h hn"></i><i class="h he"></i><i class="h hs"></i></div>' +
      '</div>' +
      '<div class="mk-ref-acts"><button type="button" class="btn btn-sm btn-ghost">换一个片段看</button>' +
      '<span class="hint">按百分比作用到本批所有片段</span></div>' +
      '</div>' +
      '<div class="mk-ref-side">' +
      FIELD('参考画面', '<span class="hint">取自本任务候选片段 · 视频节点 1 (14)</span>') +
      FIELD('快速预设', '<div class="mk-chips"><button type="button" class="btn btn-sm btn-ghost">底部 20%</button>' +
        '<button type="button" class="btn btn-sm btn-ghost">顶部 20%</button>' +
        '<button type="button" class="btn btn-sm btn-ghost">中部 20%</button>' +
        '<button type="button" class="btn btn-sm btn-ghost">清除</button></div>') +
      FIELD('遮挡样式', SEG(['模糊', '纯色条', '裁切'], 0)) +
      '<p class="mk-note">' + I.info + '<span>遮挡只是盖住原片字幕，画面本身不会还原；裁切模式下遮挡区域可能随画面一起被裁掉。</span></p>' +
      '</div></div>' +
      '</div>' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>生成字幕</b><span>默认关闭</span></div>' +
      FIELD('自动生成', SW(false, '生成字幕') + '<span class="hint">第一次识别较慢（首次约 5–10 分钟），之后会用缓存</span>') +
      '<div class="mk-split">' +
      '<div class="mk-sub2">' +
      FIELD('字号', SEG(['小', '中', '大'], 1)) +
      FIELD('位置', SEG(['底部', '中下'], 0)) +
      FIELD('描边', SW(true, '描边')) +
      FIELD('背景条', SEG(['无', '半透明'], 1)) +
      '</div>' +
      '<div class="mk-sub-preview"><img src="assets/ref-frame.jpg" alt="字幕样式预览" draggable="false">' +
      '<div class="mk-sub-caption bar">' + D.subtitleSample + '</div></div>' +
      '</div>' +
      '</div>';
  }

  /* ───────── ⑤ 包装 ───────── */
  function packageHTML() {
    const grid = [];
    for (let i = 1; i <= 9; i++) {
      grid.push('<button type="button" class="mk-g9' + (i === 9 ? ' on' : '') + '" aria-label="第 ' + i + ' 格">' +
        (i === 9 ? '<span></span>' : '') + '</button>');
    }
    return '' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>水印</b><span>已设置 · 大小 5–30% · 透明度 10–100%</span></div>' +
      FIELD('水印', SW(true, '水印') + '<button type="button" class="btn btn-sm btn-ghost">' + I.image + '选择图片</button>' +
        '<span class="hint">已选 wamx-logo.png</span>') +
      FIELD('位置', '<div class="mk-g9-grid" role="group" aria-label="水印位置">' + grid.join('') + '</div>') +
      FIELD('大小', slider('wmScale', 20, '水印大小（占画面宽度的百分比）', { min: 5, max: 30, step: 1, unit: '%', zero: '5%' })) +
      FIELD('透明度', slider('wmOpacity', 50, '水印透明度', { min: 10, max: 100, step: 1, unit: '%', zero: '10%' })) +
      '</div>' +
      '<div class="mk-sec">' +
      '<div class="mk-sec-title"><b>片尾 CTA</b><span>已设置</span></div>' +
      FIELD('片尾图', SW(true, '片尾 CTA') + '<button type="button" class="btn btn-sm btn-ghost">' + I.image + '选择图片</button>' +
        '<span class="hint">已选 cta-收纳盒.png</span>') +
      FIELD('时长', LV(['2s', '3s', '5s'], 1, '片尾时长')) +
      '</div>';
  }

  const SECTIONS = {
    spec: { name: '输出规格', icon: 'list', html: specHTML },
    visual: { name: '画面', icon: 'image', html: visualHTML },
    audio: { name: '音频 BGM', icon: 'music', html: audioHTML },
    subtitle: { name: '字幕', icon: 'text', html: subtitleHTML },
    package: { name: '包装', icon: 'tag', html: packageHTML }
  };
  const ORDER = ['spec', 'visual', 'audio', 'subtitle', 'package'];

  function stateOf(key) {
    const s = D.pack.sections.find(x => x.key === key);
    return s ? s.state : '默认';
  }

  function navHTML(active) {
    return ORDER.map(k => {
      const st = stateOf(k);
      return '<button type="button" class="mk-nav-item' + (k === active ? ' on' : '') + (st !== '默认' ? ' is-set' : '') + '"' +
        ' data-sec="' + k + '" role="tab" aria-selected="' + (k === active) + '">' +
        I[SECTIONS[k].icon] + '<span>' + SECTIONS[k].name + '</span><span class="st">' + st + '</span></button>';
    }).join('');
  }

  function summaryHTML() {
    return '<div class="mk-summary-card">' +
      '<h3>本任务摘要</h3>' +
      '<div class="mk-sum-big"><b>12</b><span>条 · 9:16</span></div>' +
      D.pack.summary.map(r => '<div class="mk-sum-row"><span class="k">' + r.k + '</span>' +
        '<span class="v' + (r.mono ? ' mono' : '') + '" title="' + r.v + '">' + r.v + '</span></div>').join('') +
      '<div class="mk-sum-actions"><button type="button" class="btn btn-sm btn-ghost">全部恢复默认</button></div>' +
      '</div>';
  }

  /* 拖框（字幕遮挡）：移动 + 四角缩放，坐标存百分比 */
  function bindBox() {
    const ref = document.getElementById('mkRef');
    const box = document.getElementById('mkBox');
    if (!ref || !box) return;
    let mode = null, start = null, init = null;
    const pct = (v, total) => Math.max(0, Math.min(100, v / total * 100));
    const apply = (l, t, w, h) => {
      box.style.left = l + '%'; box.style.top = t + '%';
      box.style.width = w + '%'; box.style.height = h + '%';
    };
    const read = () => [parseFloat(box.style.left) || 0, parseFloat(box.style.top) || 0,
      parseFloat(box.style.width) || 0, parseFloat(box.style.height) || 0];

    box.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      const r = ref.getBoundingClientRect();
      mode = e.target.classList.contains('h') ? e.target.className.split(' ')[1] : 'move';
      start = { x: e.clientX, y: e.clientY };
      init = { r, box: read() };
      box.setPointerCapture(e.pointerId);
    });
    box.addEventListener('pointermove', function (e) {
      if (!mode) return;
      const dx = pct(e.clientX - start.x, init.r.width);
      const dy = pct(e.clientY - start.y, init.r.height);
      let [l, t, w, h] = init.box;
      if (mode === 'move') {
        l = Math.min(100 - w, Math.max(0, l + dx));
        t = Math.min(100 - h, Math.max(0, t + dy));
      } else {
        if (mode.indexOf('w') >= 0) { const nl = Math.max(0, Math.min(l + w - 6, l + dx)); w -= nl - l; l = nl; }
        if (mode.indexOf('e') >= 0) { w = Math.max(6, Math.min(100 - l, w + dx)); }
        if (mode.indexOf('n') >= 0) { const nt = Math.max(0, Math.min(t + h - 6, t + dy)); h -= nt - t; t = nt; }
        if (mode.indexOf('s') >= 0) { h = Math.max(6, Math.min(100 - t, h + dy)); }
      }
      apply(l, t, w, h);
    });
    const end = function () { mode = null; };
    box.addEventListener('pointerup', end);
    box.addEventListener('pointercancel', end);
  }

  /* 挂载：mode='B'（全宽页）| 'C'（抽屉） */
  function mount(opts) {
    const root = opts.root;
    const mode = opts.mode || 'C';
    let sec = opts.section || 'audio';
    let scope = opts.scope || 'global';

    root.innerHTML =
      '<header class="mk-pack-head">' +
      (mode === 'B'
        ? '<button type="button" class="btn btn-sm btn-ghost">' + I.left + '返回任务</button>'
        : '') +
      '<div class="mk-h1">输出与包装<em>预计 12 条</em></div>' +
      '<span class="mk-step">2 / 2</span>' +
      '<div class="mk-head-right">' +
      (mode === 'C'
        ? '<button type="button" class="btn btn-icon" aria-label="关闭" title="关闭（Esc）">' + I.close + '</button>'
        : '<button type="button" class="btn btn-sm btn-ghost">另存为预设</button>') +
      '</div>' +
      '</header>' +
      '<div class="mk-pack-body">' +
      '<nav class="mk-secnav" role="tablist" aria-label="包装分区">' + navHTML(sec) + '</nav>' +
      '<div class="mk-form" id="mkForm"></div>' +
      '<aside class="mk-summary">' + summaryHTML() + '</aside>' +
      '</div>' +
      '<footer class="mk-pack-foot">' +
      '<span class="mk-foot-note">' + (mode === 'C' ? '关闭后草稿保留，下次打开继续' : '返回任务不会丢失已填内容') + '</span>' +
      '<div class="right">' +
      '<button type="button" class="btn btn-ghost">' + (mode === 'C' ? '取消' : '返回') + '</button>' +
      '<button type="button" class="btn btn-primary">开始出片</button>' +
      '</div>' +
      '</footer>';

    const form = root.querySelector('#mkForm');
    const nav = root.querySelector('.mk-secnav');

    function render() {
      form.innerHTML = SECTIONS[sec].html(sec === 'audio' ? scope : undefined);
      nav.innerHTML = navHTML(sec);
      M.initAll(form); M.initAll(nav);
      bindBox();
      const seg = form.querySelector('.seg');
      if (sec === 'audio' && seg) {
        seg.querySelectorAll('button').forEach(function (b, i) {
          b.addEventListener('click', function () { scope = ['global', 'batch', 'single', 'clip'][i]; setTimeout(render, 0); });
        });
      }
      if (opts.onRender) opts.onRender(sec, scope);
    }
    nav.addEventListener('click', function (e) {
      const b = e.target.closest('.mk-nav-item');
      if (!b) return;
      sec = b.dataset.sec;
      render();
    });
    render();

    window.PACK_API = {
      setSection: function (s) { sec = s; render(); },
      setScope: function (s) { scope = s; sec = 'audio'; render(); },
      current: function () { return { sec: sec, scope: scope }; }
    };
    return window.PACK_API;
  }

  window.PACK = { mount: mount, scopePanel: function (k) { return SCOPE[k] ? SCOPE[k]() : ''; },
    volPanel: function () { return volSecHTML(); },
    scopeLabel: SCOPE_LABEL, SECTIONS: SECTIONS, ORDER: ORDER };
})();
