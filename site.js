/* Shared top bar for every page: a way back to the games list and a 🌙/☀️ switch.
   Load it in <head> with:  <script src="site.js" data-home="./"></script>
   (from games/ use src="../site.js" data-home="../"). Leave data-home off on the home page.
   The theme is set before the page draws, so there is no flash. Until someone taps 🌙 or ☀️
   the page follows the phone's own setting; after that the choice sticks on this device. */
(function () {
  var KEY = 'sd-theme', root = document.documentElement;
  var me = document.currentScript, home = me && me.getAttribute('data-home');
  var mq = window.matchMedia ? matchMedia('(prefers-color-scheme: dark)') : null;
  function saved() { try { return localStorage.getItem(KEY) || ''; } catch (e) { return ''; } }
  function current() { return saved() || (mq && mq.matches ? 'dark' : 'light'); }
  function apply() {
    var t = saved();
    if (t) root.dataset.theme = t; else delete root.dataset.theme;
    var now = current();
    var bs = document.querySelectorAll('#sitebar [data-th]');
    for (var i = 0; i < bs.length; i++) bs[i].setAttribute('aria-pressed', String(bs[i].getAttribute('data-th') === now));
  }
  apply();
  if (mq && mq.addEventListener) mq.addEventListener('change', apply);

  var css = '#sitebar{position:sticky;top:0;z-index:70;display:flex;align-items:center;justify-content:space-between;gap:12px;' +
    'background:#060d1c;color:#fff;padding:4px max(4vw,12px);padding-top:max(4px,env(safe-area-inset-top));' +
    'font:600 15px/1 Urbanist,"Mona Sans",system-ui,sans-serif;border-bottom:1px solid rgba(255,255,255,.12)}' +
    '#sitebar a{color:#fff;text-decoration:none;display:inline-flex;align-items:center;gap:6px;min-height:40px;padding:0 10px 0 4px;border-radius:6px}' +
    '#sitebar a:hover{background:rgba(255,255,255,.08)}' +
    '#sitebar .brand{font:900 italic 16px Kanit,"Arial Black",sans-serif;letter-spacing:.01em;opacity:.95}' +
    '#sitebar .th{display:inline-flex;border:1px solid rgba(255,255,255,.35);border-radius:999px;overflow:hidden;margin-left:auto}' +
    '#sitebar .th button{all:unset;cursor:pointer;min-width:42px;min-height:36px;display:grid;place-items:center;font-size:17px;line-height:1;opacity:.55}' +
    '#sitebar .th button[aria-pressed=true]{background:#fff;opacity:1}' +
    '#sitebar a:focus-visible,#sitebar .th button:focus-visible{outline:3px solid #ff3b4e;outline-offset:-3px}';

  function build() {
    if (document.getElementById('sitebar')) return;
    var st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    var bar = document.createElement('nav'); bar.id = 'sitebar'; bar.setAttribute('aria-label', 'Site');
    bar.innerHTML = (home != null
        ? '<a href="' + home + '"><span aria-hidden="true">&#8592;</span> All games</a>'
        : '<span class="brand">Phelan’s Phantasy Phootball</span>') +
      '<span class="th" role="group" aria-label="Dark or light">' +
      '<button type="button" data-th="dark" aria-label="Dark mode">🌙</button>' +
      '<button type="button" data-th="light" aria-label="Light mode">☀️</button></span>';
    document.body.insertBefore(bar, document.body.firstChild);
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('[data-th]'); if (!b) return;
      try { localStorage.setItem(KEY, b.getAttribute('data-th')); } catch (_) {}
      apply();
    });
    apply();
  }
  if (document.body) build(); else document.addEventListener('DOMContentLoaded', build);
})();
