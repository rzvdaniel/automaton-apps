(function () {
  'use strict';
  var esc = AutomatonUI.escapeHtml;
  var main = document.getElementById('main');
  var publish = document.getElementById('publish');
  var PAGE = 24;
  var MAX_PILLS = 4;
  var TONES = [24, 36, 12, 45, 0, 30];
  var DEFAULT_INTRO = 'Open any of them in your browser.';
  var FALLBACK_SUMMARY = 'An app on this server.';
  var NO_DESCRIPTION = 'The creator has not written a description yet. Open the app to see what it does.';

  var apps = [], config = { title: 'Apps', intro: '', logo: '', accent: '#0f766e', accentText: '#ffffff' };
  var query = '', category = '';

  function fnv1a(text) {
    var hash = 0x811c9dc5;
    for (var i = 0; i < text.length; i++) {
      hash ^= text.charCodeAt(i);
      hash = Math.imul(hash, 0x01000193) >>> 0;
    }
    return hash;
  }

  /* Two-letter mark for apps without an icon, on a soft tone of their category. */
  function mark(name) {
    var letters = Array.from((name || '').trim()).slice(0, 2).join('').toUpperCase() || '?';
    return esc(letters);
  }
  function hue(cat) {
    return TONES[fnv1a(cat.toLowerCase()) % TONES.length];
  }

  function summaryOf(a) { return a.summary || a.description || FALLBACK_SUMMARY; }

  function matches(a) {
    var text = [a.name, a.summary, a.description, a.category, a.creator].filter(Boolean).join(' ').toLowerCase();
    return (!category || a.category === category) && (!query || text.indexOf(query.toLowerCase()) !== -1);
  }

  function shownLimit() {
    var n = parseInt(new URLSearchParams(location.search).get('show') || '', 10);
    return n > 0 ? Math.max(PAGE, Math.ceil(n / PAGE) * PAGE) : PAGE;
  }
  function setShown(n) {
    var url = n <= PAGE ? location.pathname + location.hash : location.pathname + '?show=' + n + location.hash;
    history.pushState({ show: n }, '', url);
    grid();
  }

  function pillCounts() {
    var counts = {};
    apps.forEach(function (a) { if (a.category) counts[a.category] = (counts[a.category] || 0) + 1; });
    return Object.keys(counts).sort(function (x, y) { return counts[y] - counts[x] || (x < y ? -1 : 1); });
  }

  function list() {
    publish.hidden = false;
    document.body.classList.remove('fk-paper');
    var ranked = pillCounts();
    var pills = ranked.slice(0, MAX_PILLS);
    var rest = ranked.slice(MAX_PILLS);
    var extra = category && pills.indexOf(category) === -1 && ranked.indexOf(category) !== -1 ? [category] : [];
    var buttons = [{ name: '', label: 'All' }]
      .concat(pills.concat(extra).map(function (c) { return { name: c, label: c }; }))
      .map(function (p) {
        return '<button type="button" class="fk-pill" data-cat="' + esc(p.name) +
          '" aria-pressed="' + (p.name === category) + '">' + esc(p.label) + '</button>';
      }).join('');
    var more = rest.length ? '<div class="fk-more"><button type="button" class="fk-more__btn" id="morebtn" aria-haspopup="true" aria-expanded="false">More' +
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"></path></svg></button>' +
      '<ul class="fk-more__list" id="morelist" hidden>' + rest.map(function (c) {
        return '<li><button type="button" data-cat="' + esc(c) + '"' +
          (c === category ? ' aria-current="true"' : '') + '>' + esc(c) + '</button></li>';
      }).join('') + '</ul></div>' : '';
    main.innerHTML =
      '<section class="fk-hero"><div class="fk-hero__title">' +
      (config.logo ? '<img class="fk-logo" src="' + esc(config.logo) + '" alt="">' : '') +
      '<h1>' + esc(config.title) + '</h1></div>' +
      '<p class="fk-lede">' + esc(config.intro || DEFAULT_INTRO) + '</p></section>' +
      '<div class="fk-toolbar"><label class="fk-search">' +
      '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle><path d="m20 20-3.5-3.5"></path></svg>' +
      '<span class="a-sr">Search</span>' +
      '<input type="search" id="q" placeholder="Search apps or creators" aria-label="Search apps" autocomplete="off" value="' + esc(query) + '"></label>' +
      '<div class="fk-cats"><div class="fk-pills" role="group" aria-label="Category">' + buttons + '</div>' + more + '</div></div>' +
      '<h2 class="fk-count" id="count" aria-live="polite"></h2><div id="cards"></div>';
    main.querySelectorAll('[data-cat]').forEach(function (b) {
      b.addEventListener('click', function () { category = b.getAttribute('data-cat'); list(); });
    });
    document.getElementById('q').addEventListener('input', function (e) { query = e.target.value; grid(); });
    wireMore();
    grid();
  }

  function wireMore() {
    var btn = document.getElementById('morebtn');
    var listEl = document.getElementById('morelist');
    if (!btn || !listEl) return;
    function close(refocus) {
      listEl.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
      document.removeEventListener('click', outside);
      if (refocus) btn.focus();
    }
    function outside(e) { if (!btn.contains(e.target) && !listEl.contains(e.target)) close(false); }
    btn.addEventListener('click', function () {
      if (listEl.hidden) {
        listEl.hidden = false;
        btn.setAttribute('aria-expanded', 'true');
        document.addEventListener('click', outside);
      } else close(false);
    });
    btn.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(true); });
    listEl.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(true); });
  }

  function cover(a) {
    if (a.icon) return '<img class="fk-cover" src="' + esc(a.icon) + '" alt="" loading="lazy">';
    if (a.category) return '<div class="fk-cover fk-cover--fallback" style="--fk-h: ' + hue(a.category) + '"><span>' + mark(a.name) + '</span></div>';
    return '<div class="fk-cover fk-cover--fallback fk-cover--plain"><span>' + mark(a.name) + '</span></div>';
  }

  function grid() {
    var shown = apps.filter(matches);
    var limit = shownLimit();
    var visible = shown.slice(0, limit);
    var count = visible.length + ' ' + (visible.length === 1 ? 'app' : 'apps');
    if (shown.length > visible.length) count += ' of ' + shown.length;
    document.getElementById('count').textContent = count;
    var el = document.getElementById('cards');
    if (!apps.length) {
      el.innerHTML = '<p class="a-empty">No apps are listed yet. When an app is listed in the marketplace, it appears here.</p>';
      return;
    }
    if (!shown.length) {
      el.innerHTML = '<div class="a-empty"><p class="a-empty__title">No apps match ' +
        (query.trim() ? '\u201c' + esc(query.trim()) + '\u201d' : 'this category') + '.</p>' +
        '<p><button type="button" class="fk-btn fk-btn--secondary" id="clearq">Clear search</button> ' +
        '<button type="button" class="fk-btn fk-btn--secondary" id="showall">Show all apps</button></p></div>';
      var clear = document.getElementById('clearq'), all = document.getElementById('showall');
      if (clear) clear.addEventListener('click', function () { query = ''; list(); });
      if (all) all.addEventListener('click', function () { query = ''; category = ''; list(); });
      return;
    }
    el.innerHTML = '<ul class="fk-grid">' + visible.map(function (a) {
      var meta = [a.creator, a.category].filter(Boolean).join(' \u00b7 ');
      return '<li><div class="fk-card">' + cover(a) +
        '<div class="fk-card__body"><div class="fk-card__row">' +
        '<a class="fk-card__name" href="#/app/' + encodeURIComponent(a.id) + '">' + esc(a.name) + '</a>' +
        (a.openUrl ? '<span class="fk-badge">Open to use</span>' : '') + '</div>' +
        '<p class="fk-card__summary">' + esc(summaryOf(a)) + '</p>' +
        (meta ? '<p class="fk-card__meta">' + esc(meta) + '</p>' : '') + '</div></div></li>';
    }).join('') + '</ul>' +
      (shown.length > visible.length
        ? '<div class="fk-more-wrap"><button type="button" class="fk-btn fk-btn--secondary" id="showmore">Show more</button>' +
          '<span class="fk-showing">Showing ' + visible.length + ' of ' + shown.length + '</span></div>'
        : '');
    var moreBtn = document.getElementById('showmore');
    if (moreBtn) moreBtn.addEventListener('click', function () { setShown(limit + PAGE); });
  }

  function fmtDate(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    return isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  }
  function hostOf(url) {
    try { return new URL(url).hostname; } catch (e) { return ''; }
  }
  function paragraphs(text) {
    return text.split(/\n\s*\n/).map(function (p) { return p.trim(); }).filter(Boolean);
  }

  function iconFor(a) {
    if (a.icon) return '<img class="fk-icon" src="' + esc(a.icon) + '" alt="">';
    if (a.category) return '<div class="fk-icon" style="--fk-h: ' + hue(a.category) + '" aria-hidden="true">' + mark(a.name) + '</div>';
    return '<div class="fk-icon fk-icon--plain" aria-hidden="true">' + mark(a.name) + '</div>';
  }

  function detail(id) {
    var a = null;
    apps.forEach(function (x) { if (x.id === id) a = x; });
    if (!a) { location.hash = ''; return; }
    publish.hidden = true;
    document.body.classList.add('fk-paper');
    var seen = {}, gallery = [];
    a.screenshots
      .map(function (s) { return { url: s.url, caption: s.caption || a.name + ' screenshot' }; })
      .forEach(function (img, i) {
        if (img.url && !seen[img.url]) { seen[img.url] = true; gallery.push({ url: img.url, caption: img.caption, n: gallery.length }); }
      });
    var facts = [];
    if (a.creator) facts.push(['Made by', a.creator]);
    if (fmtDate(a.publishedAt)) facts.push(['Published', fmtDate(a.publishedAt)]);
    if (fmtDate(a.updatedAt)) facts.push(['Updated', fmtDate(a.updatedAt)]);
    if (a.category) facts.push(['Category', a.category]);
    facts.push(['Help', 'Inside the app']);
    var about = paragraphs(a.description);
    main.innerHTML =
      '<div class="fk-detail"><p><a class="fk-back" href="#">\u2190 ' + esc(config.title) + '</a></p>' +
      '<span class="fk-eyebrow">Public apps \u00b7 this server</span>' +
      '<div class="fk-head">' + iconFor(a) +
      '<div class="fk-head__main">' +
      (a.category ? '<span class="fk-eyebrow">' + esc(a.category) + '</span>' : '') +
      '<h1>' + esc(a.name) + '</h1>' +
      (a.creator ? '<p class="fk-by">by ' + esc(a.creator) + '</p>' : '') +
      '<p class="fk-head__summary">' + esc(summaryOf(a)) + '</p></div>' +
      '<div class="fk-actions">' +
      (a.openUrl ? '<a class="fk-btn fk-btn--primary" href="' + esc(a.openUrl) + '" rel="noopener">Open app \u2197</a>' +
        (hostOf(a.openUrl) ? '<span class="fk-host">' + esc(hostOf(a.openUrl)) + '</span>' : '')
        : '<p class="fk-nolaunch">This app cannot be opened in a browser. Its screenshots show what it does.</p>') +
      '</div></div>' +
      (gallery.length ? '<section class="fk-gallery" aria-label="Screenshots"><div class="fk-stage" id="stage">' +
        '<img src="' + esc(gallery[0].url) + '" alt="' + esc(gallery[0].caption) + '"></div>' +
        (gallery.length > 1 ? '<ul class="fk-thumbs">' + gallery.map(function (g) {
          return '<li><button type="button" class="fk-thumb" data-shot="' + g.n + '" aria-label="Show ' + esc(g.caption) + '"' +
            (g.n === 0 ? ' aria-current="true"' : '') + '><img src="' + esc(g.url) + '" alt="" loading="lazy"></button></li>';
        }).join('') + '</ul>' : '') +
        '<p class="fk-cap" id="cap">' + esc(gallery[0].caption) + '</p></section>' : '') +
      '<div class="fk-cols"><article class="fk-about"><h2>About</h2>' +
      (about.length ? about.map(function (p) { return '<p>' + esc(p) + '</p>'; }).join('') : '<p>' + esc(NO_DESCRIPTION) + '</p>') +
      (a.tags.length ? '<ul class="fk-tags">' + a.tags.map(function (t) { return '<li class="fk-tag">' + esc(t) + '</li>'; }).join('') + '</ul>' : '') +
      '</article><dl class="fk-facts">' + facts.map(function (f) {
        return '<div><dt>' + esc(f[0]) + '</dt><dd>' + esc(f[1]) + '</dd></div>';
      }).join('') + '</dl></div></div>';
    main.querySelectorAll('[data-shot]').forEach(function (b) {
      b.addEventListener('click', function () {
        var g = gallery[parseInt(b.getAttribute('data-shot'), 10)];
        document.getElementById('stage').innerHTML = '<img src="' + esc(g.url) + '" alt="' + esc(g.caption) + '">';
        document.getElementById('cap').textContent = g.caption;
        main.querySelectorAll('[data-shot]').forEach(function (o) { o.removeAttribute('aria-current'); });
        b.setAttribute('aria-current', 'true');
      });
    });
  }

  function route() {
    var m = location.hash.match(/^#\/app\/(.+)$/);
    if (m) detail(decodeURIComponent(m[1])); else list();
  }

  async function start() {
    AutomatonUI.bindThemeToggle();
    try {
      var r = await fetch('api/config');
      if (!r.ok) throw new Error();
      var loaded = await r.json();
      Object.keys(config).forEach(function (k) { if (typeof loaded[k] === 'string') config[k] = loaded[k]; });
    } catch (e) {
      main.innerHTML = '<p class="a-note a-note--warning">The page could not be loaded. Try again in a moment.</p>';
      return;
    }
    document.title = config.title;
    document.documentElement.style.setProperty('--accent', config.accent);
    document.documentElement.style.setProperty('--accent-text', config.accentText);
    try {
      r = await fetch('api/apps');
      if (!r.ok) throw new Error();
      apps = await r.json();
    } catch (e) {
      main.innerHTML = '<p class="a-note a-note--warning">The list of apps could not be loaded. Try again in a moment.</p>';
      return;
    }
    window.addEventListener('hashchange', route);
    window.addEventListener('popstate', function () {
      if (!location.hash.match(/^#\/app\//) && document.getElementById('cards')) grid();
    });
    route();
  }
  start();
})();
