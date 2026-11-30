(function () {
  const esc = AutomatonUI.escapeHtml;
  const main = document.getElementById('main');
  let apps = [], category = '', query = '';

  const icon = (a) => `<span class="sk-icon" aria-hidden="true">${esc((a.name || '?').trim().charAt(0).toUpperCase())}</span>`;

  function matches(a) {
    const text = (a.name + ' ' + a.summary + ' ' + a.category).toLowerCase();
    return (!category || a.category === category) && (!query || text.includes(query.trim().toLowerCase()));
  }

  function list() {
    const cats = [...new Set(apps.map((a) => a.category).filter(Boolean))].sort();
    const chips = cats.length ? ['', ...cats].map((c) =>
      `<button type="button" class="a-btn sk-chip" data-cat="${esc(c)}" aria-pressed="${c === category}">${c ? esc(c) : 'All'}</button>`).join('') : '';
    main.innerHTML = `<div class="sk-bar"><input class="a-input" type="search" id="q" placeholder="Search apps" aria-label="Search apps" value="${esc(query)}">${chips}</div><div id="cards"></div>`;
    main.querySelectorAll('.sk-chip').forEach((b) => b.addEventListener('click', () => { category = b.dataset.cat; list(); }));
    document.getElementById('q').addEventListener('input', (e) => { query = e.target.value; cards(); });
    cards();
  }

  function cards() {
    const shown = apps.filter(matches);
    document.getElementById('cards').innerHTML = shown.length
      ? `<div class="sk-grid">${shown.map((a) => `<a class="a-card sk-card" href="#/app/${encodeURIComponent(a.key)}">${icon(a)}<strong>${esc(a.name)}</strong><span>${esc(a.summary)}</span>${a.category ? `<span class="a-pill">${esc(a.category)}</span>` : ''}</a>`).join('')}</div>`
      : `<p class="a-empty">${apps.length ? 'No app matches.' : 'No apps are listed yet.'}</p>`;
  }

  async function detail(key) {
    const a = apps.find((x) => x.key === key);
    if (!a) { location.hash = ''; return; }
    const perms = a.permissions.length
      ? `<ul class="sk-perms">${a.permissions.map((p) => `<li><span class="a-pill">${esc(p)}</span></li>`).join('')}</ul>`
      : '<p>No permissions.</p>';
    main.innerHTML = `<div class="a-stack"><p><a href="#">← All apps</a></p><div class="a-card">${icon(a)}<h2>${esc(a.name)}</h2>${a.category ? `<span class="a-pill">${esc(a.category)}</span>` : ''}<p>${esc(a.summary)}</p>
      <p class="a-muted">${a.publisher ? esc(a.publisher) + ' · ' : ''}Catalog ${esc(a.catalog)}${a.minServerVersion ? ' · Automaton ' + esc(a.minServerVersion) + ' or newer' : ''}</p>
      ${a.sourceUrl ? `<p><a href="${esc(a.sourceUrl)}" rel="noopener">Source</a></p>` : ''}
      <h3>Permissions it asks for</h3>${perms}
      <h3>Docs</h3><pre class="sk-readme" id="readme">Loading…</pre></div></div>`;
    let text = '';
    try {
      const r = await fetch('api/readme?key=' + encodeURIComponent(key));
      if (r.ok) text = (await r.json()).text;
    } catch (e) { /* shown below */ }
    const box = document.getElementById('readme');
    if (box && location.hash === '#/app/' + encodeURIComponent(key)) box.textContent = text || 'No README could be loaded.';
  }

  function route() {
    const m = location.hash.match(/^#\/app\/(.+)$/);
    if (m) detail(decodeURIComponent(m[1])); else list();
  }

  async function start() {
    AutomatonUI.bindThemeToggle();
    let config;
    try { config = await (await fetch('api/config')).json(); } catch (e) { main.innerHTML = '<p class="a-note a-note--warning">The page could not be loaded. Try again in a moment.</p>'; return; }
    document.title = config.title;
    document.getElementById('title').textContent = config.title;
    document.getElementById('intro').textContent = config.intro;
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
