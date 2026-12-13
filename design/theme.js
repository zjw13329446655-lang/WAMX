/* WAMX 主题切换（离线、无依赖）
   - 默认跟随系统 prefers-color-scheme；用户手动切换后记忆到 localStorage
   - 自动在 .topbar 右侧注入切换按钮（无 .topbar 的样张注入 .app-top .right）
   - 用法：在 <head> 内 <script src="theme.js"></script>，尽早执行避免闪白
*/
(function () {
  var KEY = 'wamx-theme';
  var root = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  var ICON_MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
  var ICON_SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';

  function sys() { return mq && mq.matches ? 'dark' : 'light'; }
  function saved() { try { return localStorage.getItem(KEY); } catch (e) { return null; } }

  function set(theme, persist) {
    root.setAttribute('data-theme', theme);
    if (persist) { try { localStorage.setItem(KEY, theme); } catch (e) {} }
    document.querySelectorAll('.theme-toggle').forEach(function (b) {
      b.setAttribute('aria-label', theme === 'dark' ? '切换到浅色主题' : '切换到深色主题');
      b.title = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
      b.innerHTML = theme === 'dark' ? ICON_SUN : ICON_MOON;
    });
  }

  set(saved() || sys(), false);

  if (mq) {
    var onSys = function () { if (!saved()) set(sys(), false); };
    if (mq.addEventListener) mq.addEventListener('change', onSys);
    else if (mq.addListener) mq.addListener(onSys);
  }

  function mount() {
    var host = document.querySelector('.topbar-actions');
    if (!host) {
      var bar = document.querySelector('.topbar');
      if (bar) { host = document.createElement('div'); host.className = 'topbar-actions'; bar.appendChild(host); }
    }
    if (!host) host = document.querySelector('.app-top .right');
    if (!host || host.querySelector('.theme-toggle')) return;

    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn btn-icon theme-toggle';
    b.addEventListener('click', function () {
      var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      set(next, true);
    });
    host.appendChild(b);
    set(root.getAttribute('data-theme') || 'light', false);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
})();
