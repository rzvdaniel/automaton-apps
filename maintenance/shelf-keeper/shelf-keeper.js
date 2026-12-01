(function () {
  const esc = AutomatonUI.escapeHtml;
  const main = document.getElementById('main');
  const PAGE = 24, PILLS = 4;
  let apps = [], category = '', query = '', show = PAGE, moreOpen = false;

  const mark = (a) => (a.name || '?').replace(/[^A-Za-z0-9 ]/g, '').trim().split(/\s+/).map((w) => w.charAt(0)).join('').slice(0, 2).toUpperCase() || '?';
  const tone = (a) => 'sk-tone-' + ((a.category || a.name).split('').reduce((n, c) => n + c.charCodeAt(0), 0) % 4);
  const icon = (a, big) => a.icon
    ? `<img class="sk-icon${big ? ' sk-icon--big' : ''}" src="${esc(a.icon)}" alt="" loading="lazy">`
    : `<span class="sk-icon sk-mark${big ? ' sk-icon--big' : ''}" aria-hidden="true">${esc(mark(a))}</span>`;

  function showFromUrl() {
    const n = parseInt(new URLSearchParams(location.search).get('show'), 10);
    return n > 0 ? Math.min(Math.ceil(n / PAGE) * PAGE, 2400) : PAGE;
  }
  function remember() {
    const u = new URL(location.href);
    if (show > PAGE) u.searchParams.set('show', show); else u.searchParams.delete('show');
    history.replaceState(null, '', u);
  }

  function matches(a) {
    const text = (a.name + ' ' + a.summary + ' ' + a.category + ' ' + a.publisher).toLowerCase();
    return (!category || a.category === category) && (!query || text.includes(query.trim().toLowerCase()));
  }

  function categories() {
    const counts = {};
    apps.forEach((a) => { if (a.category) counts[a.category] = (counts[a.category] || 0) + 1; });
    const all = Object.keys(counts).sort((x, y) => counts[y] - counts[x] || x.localeCompare(y));
    const top = all.slice(0, PILLS);
    if (category && !top.includes(category) && all.includes(category)) top.push(category);
    return { top, more: all.filter((c) => !top.includes(c)) };
  }

  function list() {
    const { top, more } = categories();
    const pill = (c, label) => `<button type="button" class="a-btn sk-chip" data-cat="${esc(c)}" aria-pressed="${c === category}">${esc(label)}</button>`;
    const pills = top.length ? pill('', 'All') + top.map((c) => pill(c, c)).join('') : '';
    const menu = more.length
      ? `<span class="sk-more"><button type="button" class="a-btn sk-chip sk-chip--more" id="more" aria-expanded="${moreOpen}">More ▾</button>${moreOpen ? `<span class="sk-menu">${more.map((c) => `<button type="button" class="a-btn" data-cat="${esc(c)}">${esc(c)}</button>`).join('')}</span>` : ''}</span>`
      : '';
    main.innerHTML = `<div class="sk-bar"><input class="a-input sk-search" type="search" id="q" placeholder="Search apps or creators" aria-label="Search apps or creators" value="${esc(query)}"><div class="sk-pills">${pills}${menu}</div></div><div id="cards"></div>`;
    main.querySelectorAll('[data-cat]').forEach((b) => b.addEventListener('click', () => { category = b.dataset.cat; moreOpen = false; show = PAGE; remember(); list(); }));
    const more_ = document.getElementById('more');
    if (more_) more_.addEventListener('click', () => { moreOpen = !moreOpen; list(); });
    document.getElementById('q').addEventListener('input', (e) => { query = e.target.value; show = PAGE; remember(); cards(); });
    cards();
  }

  function card(a) {
    const cover = a.screenshots[0]
      ? `<img class="sk-cover" src="${esc(a.screenshots[0])}" alt="" loading="lazy">`
      : `<span class="sk-cover ${tone(a)}" aria-hidden="true"></span>`;
    return `<a class="sk-card" href="#/app/${encodeURIComponent(a.key)}">${cover}<span class="sk-body"><span class="sk-top">${icon(a)}${a.category ? `<span class="sk-tag">${esc(a.category)}</span>` : ''}</span><strong class="sk-name">${esc(a.name)}</strong><span class="sk-summary">${esc(a.summary)}</span><span class="sk-by">${esc(a.publisher || a.catalog)}</span></span></a>`;
  }

  function cards() {
    const all = apps.filter(matches), shown = all.slice(0, show);
    const box = document.getElementById('cards');
    box.innerHTML = shown.length
      ? `<p class="sk-count">${all.length} app${all.length === 1 ? '' : 's'}</p><div class="sk-grid">${shown.map(card).join('')}</div>${all.length > shown.length ? '<p class="sk-paging"><button type="button" class="a-btn" id="more-apps">Show more</button></p>' : ''}`
      : `<p class="a-empty">${apps.length ? 'No app matches.' : 'No apps are listed yet.'}</p>`;
    const b = document.getElementById('more-apps');
    if (b) b.addEventListener('click', () => { show += PAGE; remember(); cards(); });
  }

  function detail(key) {
    const a = apps.find((x) => x.key === key);
    if (!a) { location.hash = ''; return; }
    const perms = a.permissions.length
      ? `<ul class="sk-perms">${a.permissions.map((p) => `<li><span class="a-pill">${esc(p)}</span></li>`).join('')}</ul>`
      : '<p>Asks for none.</p>';
    const fact = (k, v) => v ? `<div class="sk-fact"><span>${k}</span><span>${v}</span></div>` : '';
    const about = [a.summary, a.description].filter(Boolean).map((t) => `<p class="sk-desc">${esc(t)}</p>`).join('');
    main.innerHTML = `<p><a href="#" class="sk-back">← Catalog</a></p>
      <section class="sk-head">${icon(a, true)}<div><h2 class="sk-h2">${esc(a.name)}</h2>${a.category ? `<span class="sk-tag">${esc(a.category)}</span>` : ''}${a.publisher ? `<p class="a-muted">by ${esc(a.publisher)}</p>` : ''}<p class="sk-lead">${esc(a.summary)}</p></div></section>
      ${a.screenshots.length ? `<div class="sk-shots">${a.screenshots.map((u, i) => `<img src="${esc(u)}" alt="Screenshot ${i + 1} of ${esc(a.name)}" loading="lazy">`).join('')}</div>` : ''}
      <section class="sk-cols"><article><h3>About</h3>${about || '<p class="a-muted">No description yet.</p>'}${a.tags.length ? `<p class="sk-tags">${a.tags.map((t) => `<span class="sk-tag">${esc(t)}</span>`).join('')}</p>` : ''}</article>
      <aside class="a-card" aria-label="App facts">${fact('Made by', esc(a.publisher))}${fact('Version', esc(a.version))}${fact('Needs', a.minServerVersion ? 'Automaton ' + esc(a.minServerVersion) + '+' : '')}${fact('Catalog', esc(a.catalog))}${a.sourceUrl ? fact('Source', `<a href="${esc(a.sourceUrl)}" rel="noopener">GitHub</a>`) : ''}<h3>Permissions</h3>${perms}</aside></section>`;
    window.scrollTo(0, 0);
  }

  function route() {
    const m = location.hash.match(/^#\/app\/(.+)$/);
    if (m) detail(decodeURIComponent(m[1])); else list();
  }

  async function start() {
    AutomatonUI.bindThemeToggle();
    show = showFromUrl();
    let config;
    try { config = await (await fetch('api/config')).json(); } catch (e) { main.innerHTML = '<p class="a-note a-note--warning">The page could not be loaded. Try again in a moment.</p>'; return; }
    document.title = config.title;
    document.getElementById('title').textContent = config.title;
    document.getElementById('intro').textContent = config.intro;
    if (config.logo) { const l = document.getElementById('logo'); l.src = config.logo; l.hidden = false; }
    document.documentElement.style.setProperty('--accent', config.accent);
    try {
      const r = await fetch('api/apps');
      if (!r.ok) throw new Error();
      apps = await r.json();
    } catch (e) {
      main.innerHTML = '<p class="a-note a-note--warning">The list of apps could not be loaded. Try again in a moment.</p>';
      return;
    }
    window.addEventListener('hashchange', route);
    route();
  }
  start();
})();
