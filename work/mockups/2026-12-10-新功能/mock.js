/* WAMX 样张 · 壳层与小组件（只读复用 web/static 的 class，不改生产文件）
   提供：图标、左轨、样张角标/工具条、分段控件滑块、tab 指示条、档位卡、主题切换。 */
(function () {
  const p = (d) => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + d + '</svg>';

  const ICON = {
    lib: p('<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 12l9 5 9-5M3 16.5l9 5 9-5"/>'),
    fw: p('<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><path d="M3.5 10.5h17M12 10.5v10"/>'),
    music: p('<path d="M9 17.6V5.4l9-1.9v12.2"/><circle cx="6.4" cy="17.8" r="2.6"/><circle cx="15.4" cy="15.9" r="2.6"/>'),
    task: p('<path d="M4.5 6.5h8M4.5 12h8M4.5 17.5h8"/><path d="M16.2 9l4.3 3-4.3 3z"/>'),
    panel: p('<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M9.5 4.5v15"/><path d="M14.5 9.5L12 12l2.5 2.5"/>'),
    more: p('<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>'),
    search: p('<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6"/>'),
    upload: p('<path d="M12 16V4"/><path d="M7.5 8.5L12 4l4.5 4.5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'),
    play: p('<path d="M8 5.5l11 6.5-11 6.5z"/>'),
    pause: p('<path d="M9 5.5v13M15 5.5v13"/>'),
    close: p('<path d="M6 6l12 12M18 6L6 18"/>'),
    check: p('<path d="M20 6L9 17l-5-5"/>'),
    right: p('<path d="M9.5 5l7 7-7 7"/>'),
    left: p('<path d="M14.5 5l-7 7 7 7"/>'),
    info: p('<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'),
    alert: p('<path d="M12 3.5l9 16H3z"/><path d="M12 9v4.5M12 17h.01"/>'),
    trash: p('<path d="M4 7h16M9 7V4.5h6V7M6.5 7l.8 12a2 2 0 0 0 2 1.9h5.4a2 2 0 0 0 2-1.9L17.5 7"/>'),
    pencil: p('<path d="M4 20l4.5-1L20 7.5 16.5 4 5 15.5z"/>'),
    tag: p('<path d="M20.6 13.4L11 3H4v7l9.6 9.6a2 2 0 0 0 2.8 0l4.2-4.2a2 2 0 0 0 0-2.8z"/><circle cx="7.5" cy="7.5" r=".5"/>'),
    crop: p('<path d="M6.5 3v14.5H21"/><path d="M3 6.5h14.5V21"/>'),
    text: p('<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M7.5 15l2.6-6 2.6 6M8.6 13h3M14.5 9.5h3M14.5 12.5h3"/>'),
    folder: p('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
    image: p('<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="M4 17l5-4 4 3 3-2 4 3"/>'),
    wave: p('<path d="M3 12h2.5l2-5 3 10 2.5-7 2 4 2.5-2H21"/>'),
    grid: p('<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>'),
    list: p('<path d="M4.5 6.5h15M4.5 12h15M4.5 17.5h15"/>'),
    settings: p('<circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2 2 2 0 1 1-4 0 1.7 1.7 0 0 0-2.9-1.2l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3 15a2 2 0 1 1 0-4 1.7 1.7 0 0 0 1.5-2.9l-.1-.1A2 2 0 1 1 7.2 5.2l.1.1A1.7 1.7 0 0 0 10 4.4a2 2 0 1 1 4 0 1.7 1.7 0 0 0 2.9 1.2l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1A1.7 1.7 0 0 0 21 11a2 2 0 1 1 0 4z"/>'),
    chevron: p('<path d="M6.5 9.5L12 15l5.5-5.5"/>'),
    dot3: p('<circle cx="6" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="18" cy="12" r="1"/>')
  };

  const RAIL = [
    { key: 'lib', label: '素材库' },
    { key: 'fw', label: '框架库' },
    { key: 'music', label: '音乐库' },
    { key: 'task', label: '任务后台' }
  ];

  function rail(active) {
    const items = RAIL.map(function (it) {
      const on = it.key === active;
      return '<button type="button" class="rail-btn' + (on ? ' active' : '') + '"' +
        (on ? ' aria-current="page"' : '') +
        ' aria-label="' + it.label + '" title="' + it.label + '">' + ICON[it.key] + '</button>';
    }).join('');
    return '<a class="rail-brand" href="00-index.html" title="WAMX 样张索引">' +
      '<img src="../../../web/static/logo/wamx-mark-white-h250.png" alt="WAMX"/></a>' +
      '<div class="rail-nav">' + items + '</div>' +
      '<div class="rail-spacer"></div><div class="rail-sep"></div>' +
      '<div class="rail-foot">' +
      '<button type="button" class="rail-btn" aria-label="收起筛选栏" title="收起筛选栏">' + ICON.panel + '</button>' +
      '<button type="button" class="rail-btn" aria-label="更多" title="更多">' + ICON.more + '</button>' +
      '</div>';
  }

  /* 样张角标 + 右下工具条（?bare=1 隐藏，用于出干净截图） */
  function chrome(opts) {
    opts = opts || {};
    if (/[?&]bare=1\b/.test(location.search)) document.body.classList.add('mk-bare');
    const badge = document.createElement('div');
    badge.className = 'mk-badge';
    badge.innerHTML = '<i></i>设计样张 · 非产品界面 · ' + (opts.label || '');
    document.body.appendChild(badge);

    const tools = document.createElement('div');
    tools.className = 'mk-tools';
    const wrap = document.createElement('div');
    wrap.className = 'mk-tools-wrap';
    tools.appendChild(wrap);
    document.body.appendChild(tools);

    const mk = function (text, onClick, cls) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'btn btn-ghost ' + (cls || '');
      b.textContent = text;
      b.addEventListener('click', onClick);
      wrap.appendChild(b);
      return b;
    };
    const link = document.createElement('a');
    link.className = 'btn btn-ghost';
    link.href = '00-index.html'; link.textContent = '样张索引';
    link.style.textDecoration = 'none';
    wrap.appendChild(link);

    const themeBtn = mk(document.documentElement.getAttribute('data-theme') === 'dark' ? '浅色' : '深色', function () {
      const now = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', now);
      try { localStorage.setItem('wamx-theme', now); } catch (e) {}
      themeBtn.textContent = now === 'dark' ? '浅色' : '深色';
    });
    themeBtn.id = 'mkThemeBtn';

    (opts.actions || []).forEach(function (a) {
      const b = mk(a.text, function () {
        if (a.fn) a.fn();
        if (a.radio) {
          wrap.querySelectorAll('button[data-radio]').forEach(function (x) { x.classList.remove('on'); });
          b.classList.add('on');
        }
      });
      if (a.radio) { b.dataset.radio = '1'; if (a.on) b.classList.add('on'); }
    });
    return tools;
  }

  /* 分段控件滑块（复刻 initSegs：没有 .seg-pill 时 .on 按钮是透明的） */
  function initSegs(root) {
    (root || document).querySelectorAll('.seg').forEach(function (seg) {
      if (seg.dataset.segReady) return;
      seg.dataset.segReady = '1';
      let pill = seg.querySelector(':scope > .seg-pill');
      if (!pill) { pill = document.createElement('span'); pill.className = 'seg-pill'; seg.insertBefore(pill, seg.firstChild); }
      const place = function () {
        const on = seg.querySelector('button.on');
        if (!on) { pill.style.width = '0px'; return; }
        pill.style.transform = 'translate(' + on.offsetLeft + 'px,' + on.offsetTop + 'px)';
        pill.style.width = on.offsetWidth + 'px';
        pill.style.height = on.offsetHeight + 'px';
      };
      place();
      seg.addEventListener('click', function (e) {
        const btn = e.target.closest('button');
        if (!btn) return;
        seg.querySelectorAll('button').forEach(function (b) { b.classList.remove('on'); });
        btn.classList.add('on');
        requestAnimationFrame(place);
        if (seg.dataset.onchange) window[seg.dataset.onchange](btn.dataset.v || btn.textContent.trim());
      });
      window.addEventListener('resize', place);
    });
  }

  /* tab 指示条（复刻 .tab-ind + .lit 强调） */
  function initTabs(root) {
    (root || document).querySelectorAll('.tabs').forEach(function (tabs) {
      if (tabs.dataset.tabsReady) return;
      tabs.dataset.tabsReady = '1';
      let ind = tabs.querySelector(':scope > .tab-ind');
      const place = function () {
        const on = tabs.querySelector('.tab.on');
        if (!on) return;
        ind.style.transform = 'translateX(' + on.offsetLeft + 'px)';
        ind.style.width = on.offsetWidth + 'px';
      };
      tabs.addEventListener('click', function (e) {
        const tab = e.target.closest('.tab');
        if (!tab) return;
        tabs.querySelectorAll('.tab').forEach(function (t) { t.classList.remove('on', 'lit'); });
        tab.classList.add('on');
        if (!ind) { ind = document.createElement('span'); ind.className = 'tab-ind'; tabs.appendChild(ind); }
        ind.style.transform = 'translateX(' + tab.offsetLeft + 'px)';
        ind.style.width = tab.offsetWidth + 'px';
        setTimeout(function () { tab.classList.add('lit'); }, 260);
      });
      if (!ind) { ind = document.createElement('span'); ind.className = 'tab-ind'; tabs.appendChild(ind); }
      requestAnimationFrame(function () { place(); setTimeout(function () {
        const on = tabs.querySelector('.tab.on'); if (on) on.classList.add('lit');
      }, 40); });
    });
  }

  /* 档位卡（mk-levels）：单选 */
  function initLevels(root) {
    (root || document).querySelectorAll('.mk-levels').forEach(function (box) {
      if (box.dataset.lvReady) return;
      box.dataset.lvReady = '1';
      box.addEventListener('click', function (e) {
        const b = e.target.closest('.mk-level');
        if (!b || b.disabled) return;
        box.querySelectorAll('.mk-level').forEach(function (x) { x.classList.remove('on'); });
        b.classList.add('on');
        if (box.dataset.onchange) window[box.dataset.onchange](b.dataset.v || b.textContent.trim());
      });
    });
  }

  /* 滑块：同步轨道填充比例与右侧数值 */
  function initSliders(root) {
    (root || document).querySelectorAll('.mk-slider').forEach(function (el) {
      if (el.dataset.slReady) return;
      el.dataset.slReady = '1';
      const out = el.parentElement.querySelector('.mk-slider-val');
      const unit = el.dataset.unit !== undefined ? el.dataset.unit : 's';
      const zero = el.dataset.zero !== undefined ? el.dataset.zero : '无';
      const dec = Number(el.dataset.dec || 1);
      const paint = function () {
        const v = Number(el.value), min = Number(el.min), max = Number(el.max);
        const pct = Math.round((v - min) / (max - min) * 1000) / 10;
        el.style.setProperty('--pct', pct + '%');
        if (out) out.textContent = v === 0 ? zero : (dec > 0 ? v.toFixed(dec) : String(v)) + unit;
      };
      el.addEventListener('input', paint);
      paint();
    });
  }

  function initAll(root) {
    initSegs(root); initTabs(root); initLevels(root); initSliders(root);
  }

  window.M = { ICON: ICON, rail: rail, chrome: chrome, initSegs: initSegs, initTabs: initTabs, initLevels: initLevels, initSliders: initSliders, initAll: initAll };
})();
