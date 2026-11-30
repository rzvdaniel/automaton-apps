(function () {
  const esc = AutomatonUI.escapeHtml;
  const main = document.getElementById('main');
  let apps = [], category = '', query = '';

  const initial = (name) => esc((name || '?').trim().charAt(0).toUpperCase());
  const icon = (a) => a.icon ? `<img class="fk-icon" src="${esc(a.icon)}" alt="">` : `<span class="fk-icon" aria-hidden="true">${initial(a.name)}</span>`;

  function matches(a) {
    const text = (a.name + ' ' + a.summary + ' ' + a.category).toLowerCase();
    return (!category || a.category === category) && (!query || text.includes(query.toLowerCase()));
  }

  function list() {
    const cats = [...new Set(apps.map((a) => a.category).filter(Boolean))].sort();
    const chips = cats.length ? ['', ...cats].map((c) =>
      `<button type="button" class="a-btn fk-chip" data-cat="${esc(c)}" aria-pressed="${c === category}">${c ? esc(c) : 'All'}</button>`).join('') : '';
    main.innerHTML = `<div class="fk-bar"><input class="a-input" type="search" id="q" placeholder="Search apps" aria-label="Search apps" value="${esc(query)}">${chips}</div><div id="cards"></div>`;
    main.querySelectorAll('.fk-chip').forEach((b) => b.addEventListener('click', () => { category = b.dataset.cat; list(); }));
    document.getElementById('q').addEventListener('input', (e) => { query = e.target.value; cards(); });
    cards();
  }

  function cards() {
    const shown = apps.filter(matches);
    document.getElementById('cards').innerHTML = shown.length
      ? `<div class="fk-grid">${shown.map((a) => `<a class="a-card fk-card" href="#/app/${encodeURIComponent(a.id)}">${icon(a)}<strong>${esc(a.name)}</strong><span>${esc(a.summary)}</span>${a.category ? `<span class="a-pill">${esc(a.category)}</span>` : ''}</a>`).join('')}</div>`
      : `<p class="a-empty">${apps.length ? 'No app matches.' : 'No apps are published yet.'}</p>`;
  }

  function detail(id) {
    const a = apps.find((x) => x.id === id);
    if (!a) { location.hash = ''; return; }
    main.innerHTML = `<div class="a-stack"><p><a href="#">← All apps</a></p><div class="a-card">${icon(a)}<h2>${esc(a.name)}</h2>${a.category ? `<span class="a-pill">${esc(a.category)}</span>` : ''}<p>${esc(a.summary)}</p>
      ${a.screenshots.length ? `<div class="fk-shots">${a.screenshots.map((s) => `<img src="${esc(s.url)}" alt="${esc(s.caption || a.name)}">`).join('')}</div>` : ''}
      <p class="fk-desc">${esc(a.description)}</p>
      ${a.openUrl ? `<p><a class="a-btn a-btn--primary" href="${esc(a.openUrl)}" rel="noopener">Open</a></p>` : ''}</div></div>`;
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
    if (config.logo) { const l = document.getElementById('logo'); l.src = config.logo; l.hidden = false; }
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
