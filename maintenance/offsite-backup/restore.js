(function () {
  var ui = window.AutomatonUI;
  var card = document.getElementById('apprestore');
  var view = document.getElementById('appsteps');
  var data = null;
  var admin = false;
  var loaded = false;
  var pending = null;
  var failure = '';
  var chosen = null;
  var drawn = '';
  var timer = null;

  function esc(text) { return ui.escapeHtml(String(text)); }
  function when(value) {
    if (!value) return 'unknown';
    var iso = new Date(value).toISOString();
    return Number(iso.slice(8, 10)) + ' ' + ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(iso.slice(5, 7)) - 1] + ' ' + iso.slice(0, 4) + ', ' + iso.slice(11, 16) + ' UTC';
  }
  function byId(id) { return document.getElementById(id); }
  function backupNamed(name) { return data.backups.filter(function (b) { return b.name === name; })[0]; }

  function appName(id) {
    for (var i = 0; i < data.backups.length; i++) {
      var found = data.backups[i].apps.filter(function (a) { return a.id === id; })[0];
      if (found) return found.name;
    }
    return id;
  }

  function label(app, apps) {
    var twins = apps.filter(function (other) { return other.name === app.name; }).length > 1;
    return twins ? app.name + ' (' + app.id.slice(0, 8) + ')' : app.name;
  }

  function running() {
    if (pending) return Date.now() - pending.at <= 120000;
    var last = data && data.last;
    return !!last && last.state === 'running' && Date.now() - new Date(last.startedAt).getTime() < 7200000;
  }

  function progress() {
    var last = data && data.last;
    if (pending) {
      if (Date.now() - pending.at > 120000) return note('warning', 'The server has not started the restore of ' + pending.name + '. On the server run: sudo journalctl -u automaton-backup-restore.service');
      return note('', 'Restore of ' + pending.name + ' requested. Waiting for the server to start it.');
    }
    if (!last || !last.state) return '';
    var name = last.app ? appName(last.app) : 'the app';
    var from = last.backup ? ' from ' + last.backup : '';
    if (last.state === 'running') return note('warning', 'Restoring ' + name + from + '. This can take a few minutes.');
    if (last.state === 'done') return note('', 'Last restore: ' + name + from + ' finished ' + when(last.finishedAt) + '.');
    return note('critical', 'Last restore of ' + name + from + ' failed. ' + (last.error || ''));
  }

  function note(kind, text) { return '<p class="a-note' + (kind ? ' a-note--' + kind : '') + '" role="status">' + esc(text) + '</p>'; }

  function renderList() {
    var html = '<div class="a-card__head"><h2 class="a-card__title">Restore one app</h2></div>' + progress();
    if (!data.backups.length) html += '<p class="a-empty">No backup on this server holds app data yet.</p>';
    data.backups.forEach(function (backup) {
      html += '<div class="copy-row"><div class="copy-row__info"><strong>' + esc(when(backup.createdAt)) + '</strong><div class="a-muted">On this server, ' +
        backup.apps.length + (backup.apps.length === 1 ? ' app' : ' apps') + '</div></div>' +
        (running() ? '<button class="a-btn" type="button" disabled>Restore one app</button>' : '<a class="a-btn" href="#restore-app/' + esc(backup.name) + '">Restore one app</a>') + '</div>';
    });
    card.innerHTML = html;
  }

  function renderView(name) {
    var backup = backupNamed(name);
    if (!backup) { view.innerHTML = '<div class="a-card"><p class="a-empty">That backup is no longer on this server.</p><a class="a-btn" href="#restore-app">Back</a></div>'; return; }
    view.innerHTML = '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Restore one app, ' + esc(when(backup.createdAt)) + '</h2></div>' +
      (data.namesMissing ? '<p class="a-hint">App names could not be read (approve apps:read-status for this app), so IDs are shown.</p>' : '') +
      '<div class="a-field"><span class="a-label" id="app-label">App</span><div class="combo" id="combo">' +
      '<button class="a-btn" type="button" id="pick" aria-haspopup="listbox" aria-expanded="false" aria-describedby="app-label"><span id="picked">Choose an app</span><span aria-hidden="true">&#9662;</span></button>' +
      '<div class="combo__pop" id="pop" hidden><input class="a-input" id="search" type="search" placeholder="Search apps" aria-label="Search apps" aria-controls="options" autocomplete="off">' +
      '<ul class="combo__list" id="options" role="listbox"></ul></div></div></div>' +
      '<div id="confirm"></div><div id="progress"></div>' +
      '<div class="a-card__foot"><a class="a-btn" href="#restore-app">Back to backups</a></div></div>';
    var active = 0;
    var shown = [];

    function list() {
      var wanted = byId('search').value.trim().toLowerCase();
      shown = backup.apps.filter(function (a) { return label(a, backup.apps).toLowerCase().indexOf(wanted) !== -1; });
      active = Math.max(0, Math.min(active, shown.length - 1));
      byId('options').innerHTML = shown.map(function (a, i) {
        return '<li role="option" data-index="' + i + '"' + (i === active ? ' class="is-active" aria-selected="true"' : '') + '><span>' + esc(label(a, backup.apps)) + '</span><span class="a-muted">' + esc(ui.formatBytes(a.sizeBytes)) + '</span></li>';
      }).join('') || '<li class="a-muted">No app matches.</li>';
      var current = byId('options').querySelector('.is-active');
      if (current) current.scrollIntoView({ block: 'nearest' });
    }

    function open(show) {
      byId('pop').hidden = !show;
      byId('pick').setAttribute('aria-expanded', String(show));
      if (show) { byId('search').value = ''; active = 0; list(); byId('search').focus(); }
    }

    function choose(app) {
      if (!app) return;
      chosen = app;
      failure = '';
      var shownName = label(app, backup.apps);
      byId('picked').textContent = shownName;
      open(false);
      byId('confirm').innerHTML = '<div class="a-banner a-banner--critical"><p class="a-banner__title">This replaces the data of ' + esc(shownName) + '</p>' +
        '<p>Everything ' + esc(shownName) + ' saved after ' + esc(when(backup.createdAt)) + ' is lost. The app is stopped meanwhile. The server takes a safety backup first.</p></div>' +
        '<form class="a-form" id="restore-form" autocomplete="off"><label class="a-field"><span class="a-label">Type <strong>' + esc(app.name) + '</strong> to confirm</span>' +
        '<input class="a-input" id="typed" type="text" autocapitalize="off" spellcheck="false"></label>' +
        '<div><button class="a-btn a-btn--danger" type="submit" id="go" disabled>Restore ' + esc(shownName) + '</button></div></form>';
      allow();
    }

    function allow() {
      if (byId('go')) byId('go').disabled = running() || !chosen || byId('typed').value !== chosen.name;
    }

    byId('pick').addEventListener('click', function () { open(byId('pop').hidden); });
    byId('pick').addEventListener('keydown', function (e) { if (e.key === 'ArrowDown') { e.preventDefault(); open(true); } });
    byId('search').addEventListener('input', function () { active = 0; list(); });
    byId('combo').addEventListener('keydown', function (e) {
      if (byId('pop').hidden) return;
      if (e.key === 'Escape') { e.preventDefault(); open(false); byId('pick').focus(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); active += e.key === 'ArrowDown' ? 1 : -1; list(); }
      else if (e.key === 'Enter') { e.preventDefault(); choose(shown[active]); }
      else if (e.key === 'Tab') open(false);
    });
    byId('options').addEventListener('click', function (e) {
      var item = e.target.closest('li[data-index]');
      if (item) choose(shown[Number(item.getAttribute('data-index'))]);
    });
    view.onclick = function (e) { if (byId('combo') && !byId('combo').contains(e.target) && !byId('pop').hidden) open(false); };
    view.oninput = function (e) { if (e.target.id === 'typed') allow(); };
    view.onsubmit = function (e) {
      e.preventDefault();
      allow();
      if (byId('go').disabled) return;
      start(backup.name, chosen);
    };
    view.allow = allow;
    showProgress();
  }

  function showProgress() {
    if (!byId('progress')) return;
    byId('progress').innerHTML = (failure ? note('critical', failure) : '') + progress();
    if (view.allow) view.allow();
  }

  function start(backup, app) {
    pending = { at: Date.now(), backup: backup, app: app.id, name: app.name, before: data.last && data.last.startedAt };
    failure = '';
    byId('typed').value = '';
    showProgress();
    fetch('api/restore', { method: 'POST', headers: { 'X-Offsite-Backup': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ backup: backup, app: app.id }) })
      .then(function (r) { return r.json(); })
      .then(function (body) {
        if (body.status !== 'ok') { pending = null; failure = body.message || 'The restore could not be started.'; }
        showProgress();
        schedule();
      })
      .catch(function () { failure = 'The answer did not arrive. The restore may still start; the status appears here.'; showProgress(); schedule(); });
  }

  function route() {
    var match = /^#restore-app\/(automaton-[0-9TZ]+)$/.exec(location.hash);
    var show = !!match && admin && !!data;
    view.hidden = !show;
    card.hidden = show;
    if (!data) return;
    if (!show) { drawn = ''; view.allow = null; view.innerHTML = ''; renderList(); }
    else if (drawn !== match[1]) { drawn = match[1]; chosen = null; failure = ''; renderView(drawn); }
    else showProgress();
  }

  function load() {
    return fetch('api/restore', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.status !== 'ok' || !body.data) { card.innerHTML = '<div class="a-card__head"><h2 class="a-card__title">Restore one app</h2></div>' + note('warning', body.message || 'The backups on this server could not be read.'); return; }
      data = body.data;
      var last = data.last;
      if (pending && last && last.backup === pending.backup && last.app === pending.app && last.startedAt !== pending.before) pending = null;
      route();
    }).catch(function () {}).then(schedule);
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(load, running() ? 3000 : 60000);
  }

  document.addEventListener('warden:viewer', function (event) {
    admin = event.detail;
    if (!admin) card.innerHTML = '<div class="a-card__head"><h2 class="a-card__title">Restore one app</h2></div><p class="a-hint">Only a system administrator can restore an app.</p>';
    if (admin && !loaded) { loaded = true; load(); }
  });
  window.addEventListener('hashchange', route);
})();
