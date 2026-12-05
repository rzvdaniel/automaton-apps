(function () {
  var ui = window.AutomatonUI;
  var card = document.getElementById('card');
  var copies = document.getElementById('copies');
  var steps = document.getElementById('steps');
  var settingsCard = document.getElementById('settings');
  var saved = null;
  var settingsDirty = false;
  var settingsNotice = '';
  var busy = false;
  var notice = '';
  var copiesLoaded = false;
  var copyList = [];
  var admin = false;

  function when(value) {
    return value ? new Date(value).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : 'never';
  }

  function esc(text) { return ui.escapeHtml(String(text)); }

  function render(body) {
    var data = body.data;
    admin = !!body.administrator;
    var html = '<div class="a-card__head"><h2 class="a-card__title">Backup health</h2></div>';
    if (body.status !== 'ok' || !data) {
      html += '<div class="a-waiting"><p>' + esc(body.message || 'The backups could not be read.') + '</p>' +
        '<p>An administrator approves backups:read and backups:run on this app\'s page in Studio.</p></div>';
    } else {
      var checkin = body.checkin;
      var offsite = checkin ? (checkin.ok ? 'Up to date, last check-in ' + when(checkin.at) : 'Check-in failed ' + when(checkin.at) + ': ' + checkin.message) : (admin ? 'No check-in yet' : 'Visible to administrators');
      html += '<dl class="a-kv"><dt>Last backup</dt><dd>' + esc(when(data.lastSuccessAt)) + (data.newest ? ', ' + esc(ui.formatBytes(data.newest.sizeBytes || 0)) : '') + '</dd>' +
        '<dt>Off-site copy</dt><dd>' + esc(offsite) + '</dd>' +
        '<dt>Kept on the server</dt><dd>' + esc(data.count) + '</dd></dl>';
      if (data.lastError) html += '<p class="a-note a-note--warning">' + esc(data.lastError) + '</p>';
    }
    if (notice) html += '<p class="a-note" role="status">' + esc(notice) + '</p>';
    if (admin) {
      html += '<div class="a-card__foot"><button class="a-btn a-btn--primary" type="button" id="run"' + (busy ? ' disabled' : '') + '>Back up now and send off-site</button></div>';
    } else {
      html += '<p class="a-hint">Only a system administrator can start a backup.</p>';
    }
    card.innerHTML = html;
    document.dispatchEvent(new CustomEvent('warden:viewer', { detail: admin }));
    saved = admin && body.status === 'ok' && data ? data.settings : null;
    renderSettings();
    if (admin && !copiesLoaded) { copiesLoaded = true; loadCopies(); }
    var button = document.getElementById('run');
    if (button) button.addEventListener('click', start);
  }

  function renderSettings() {
    if (!saved) { settingsCard.hidden = true; return; }
    if (location.hash.indexOf('#restore') !== 0) settingsCard.hidden = false;
    if (settingsDirty && document.getElementById('keep')) return;
    var html = '<div class="a-card__head"><h2 class="a-card__title">Nightly backup settings</h2></div>';
    if (!saved.time) {
      html += '<p class="a-hint">These can be changed here after the server\'s next backup.</p>';
    } else {
      html += '<form class="a-form" id="settings-form" novalidate><div class="settings-fields">' +
        '<label class="a-field"><span class="a-label">Backups kept</span><input class="a-input" id="keep" type="number" inputmode="numeric" min="3" max="365" step="1" value="' + esc(saved.keep) + '"></label>' +
        '<label class="a-field"><span class="a-label">Nightly time (UTC)</span><input class="a-input" id="time" type="time" value="' + esc(saved.time) + '"></label></div>' +
        '<dl class="a-kv"><dt>Next run</dt><dd>' + esc(saved.nextRunAt ? when(saved.nextRunAt) : 'not scheduled') + '</dd>' +
        '<dt>Disk space used</dt><dd id="disk"></dd></dl>' +
        '<p class="a-note a-note--warning" id="lowering" hidden></p>' +
        '<p class="a-hint">The backup starts within an hour after this time. Changing the time can fire one off-site freshness alert (STALE_HOURS).</p>' +
        (settingsNotice ? '<p class="a-note" role="status">' + esc(settingsNotice) + '</p>' : '') +
        '<div><button class="a-btn a-btn--primary" type="submit" id="save">Save settings</button></div></form>';
    }
    settingsCard.innerHTML = html;
    if (saved.time) previewSettings();
  }

  function previewSettings() {
    var keep = Number(document.getElementById('keep').value);
    var valid = Number.isInteger(keep) && keep >= 3 && keep <= 365;
    var disk = 'about ' + ui.formatBytes(saved.usedBytes);
    if (valid && saved.count && keep !== saved.keep) disk += ', about ' + ui.formatBytes(Math.round(saved.usedBytes / saved.count * keep)) + ' with ' + keep + ' kept';
    document.getElementById('disk').textContent = disk;
    var removed = valid && keep < saved.keep ? Math.max(0, saved.count + 1 - keep) : 0;
    var warning = document.getElementById('lowering');
    warning.hidden = !removed;
    warning.textContent = removed ? 'The next backup removes ' + removed + ' older backup' + (removed === 1 ? '' : 's') + ' from this server.' : '';
    document.getElementById('save').disabled = !valid || !document.getElementById('time').value;
  }

  function saveSettings(event) {
    event.preventDefault();
    var wanted = { keep: Number(document.getElementById('keep').value), time: document.getElementById('time').value.slice(0, 5) };
    document.getElementById('save').disabled = true;
    fetch('api/settings', { method: 'POST', headers: { 'X-Offsite-Backup': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(wanted) })
      .then(function (r) { return r.json(); })
      .then(function (body) {
        var ok = body.status === 'ok';
        settingsNotice = ok ? 'Saved. The server applies it within a minute.' : (body.message || 'The settings could not be saved.');
        settingsDirty = !ok;
        if (!ok) { showSettingsError(); return; }
        saved.keep = wanted.keep;
        saved.time = wanted.time;
        renderSettings();
        setTimeout(load, 5000);
      })
      .catch(function () { settingsNotice = 'The settings could not be saved.'; showSettingsError(); });
  }

  function showSettingsError() {
    var form = document.getElementById('settings-form');
    var note = form.querySelector('[role="status"]');
    if (!note) {
      note = document.createElement('p');
      note.setAttribute('role', 'status');
      form.insertBefore(note, form.lastChild);
    }
    note.className = 'a-note a-note--critical';
    note.textContent = settingsNotice;
    previewSettings();
  }

  settingsCard.addEventListener('input', function () { settingsDirty = true; settingsNotice = ''; previewSettings(); });
  settingsCard.addEventListener('submit', saveSettings);

  function renderCopies(body) {
    copies.hidden = false;
    var html = '<div class="a-card__head"><h2 class="a-card__title">Backups</h2></div>';
    if (body.status !== 'ok' || !body.data) {
      html += '<p class="a-note a-note--warning">' + esc(body.message || 'The copies could not be listed.') + '</p>';
    } else if (!body.data.length) {
      html += '<p class="a-empty">No copy in the bucket yet. The next 15-minute check uploads one.</p>';
    } else {
      copyList = body.data;
      html += '<p class="a-note a-note--warning">Restoring replaces current data. Anything saved since the backup is lost.</p>' +
        '<p class="a-hint">Backup key: it is not stored here. To check that a saved key matches, run <code>age-keygen -y &lt;key file&gt;</code> and compare the public key.</p>';
      body.data.forEach(function (copy, index) {
        html += '<div class="copy-row" data-copy="' + esc(copy.name) + '"><div class="copy-row__info"><strong>' + esc(when(copy.createdAt)) + '</strong>' +
          '<div class="a-muted">Off-site bucket, ' + esc(ui.formatBytes(copy.sizeBytes || 0)) + '</div></div>' +
          '<div class="row-actions"><a class="a-btn" href="#restore/' + encodeURIComponent(copy.name) + '">Full restore steps</a>' +
          '<button class="a-btn" type="button" data-copy-download="' + index + '">Copy download command</button></div></div>';
      });
    }
    copies.innerHTML = html;
  }

  function cmd(text) {
    return '<div class="cmd"><pre class="restore-cmd">' + esc(text) + '</pre><button class="a-btn" type="button" data-copy-text="' + esc(text) + '">Copy</button></div>';
  }

  function renderSteps(name) {
    var copy = copyList.filter(function (c) { return c.name === name; })[0];
    if (!copy) { steps.innerHTML = '<div class="a-card"><p class="a-empty">That backup was not found.</p><a class="a-btn" href="#">Back</a></div>'; return; }
    steps.innerHTML = '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Full restore steps, ' + esc(when(copy.createdAt)) + '</h2></div>' +
      '<div class="a-banner a-banner--critical"><p class="a-banner__title">This overwrites everything</p><p>The restore replaces the database, keys and all app data with this backup. Services are unavailable meanwhile, and anything saved since is lost.</p></div>' +
      '<h3>The backup is still on this server</h3><p>No download or backup key is needed. The server keeps only the newest backups, so an older one may be gone; then use the steps below.</p>' + cmd('sudo bash /opt/automaton-server/restore.sh ' + copy.name.replace(/\.tar\.age$/, '')) +
      '<h3>The server is lost</h3><p>Install Automaton on the new server, then download the off-site copy and restore it:</p>' + cmd(copy.download) + cmd(copy.restore) +
      '<p>The backup key is not stored in this app. Get it from your password manager and put it in a file on the new server. Check it with <code>age-keygen -y &lt;key file&gt;</code>.</p>' +
      '<p class="a-hint">Save these steps somewhere other than this server, for example with your password manager.</p>' +
      '<div class="a-card__foot"><a class="a-btn" href="#">Back to backups</a></div></div>';
  }

  function route() {
    var match = /^#restore\/(.+)$/.exec(location.hash);
    var show = !!match && admin && copyList.length > 0;
    steps.hidden = !show;
    var restoring = location.hash.indexOf('#restore-app/') === 0 && admin;
    card.hidden = copies.hidden = show || restoring;
    settingsCard.hidden = show || restoring || !saved;
    if (show) renderSteps(decodeURIComponent(match[1]));
    else if (!restoring && admin && copyList.length) copies.hidden = false;
    window.scrollTo(0, 0);
  }

  // Studio shows the app in a frame without clipboard permission, where only the selection copy works.
  function selectionCopy(text) {
    var area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    area.setSelectionRange(0, text.length);
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    area.remove();
    return ok;
  }

  function copyText(text, button) {
    var label = button.getAttribute('data-label') || button.textContent;
    button.setAttribute('data-label', label);
    var done = function () { button.textContent = 'Copied to clipboard'; setTimeout(function () { button.textContent = label; }, 2000); };
    var failed = function () { window.prompt('Copying is blocked here. Select the command and copy it:', text); };
    var fallback = function () { if (selectionCopy(text)) done(); else failed(); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, fallback);
    else fallback();
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('button');
    if (!button) return;
    if (button.hasAttribute('data-copy-text')) copyText(button.getAttribute('data-copy-text'), button);
    if (button.hasAttribute('data-copy-download')) copyText(copyList[Number(button.getAttribute('data-copy-download'))].download, button);
  });

  function loadCopies() {
    return fetch('api/copies', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(renderCopies).then(route)
      .catch(function () { copies.hidden = true; });
  }

  function load() {
    return fetch('api/state', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(render)
      .catch(function () { card.innerHTML = '<p class="a-note a-note--critical">The page could not reach the app.</p>'; });
  }

  function start() {
    busy = true;
    notice = '';
    fetch('api/backup', { method: 'POST', headers: { 'X-Offsite-Backup': '1' } })
      .then(function (r) { return r.json(); })
      .then(function (body) {
        notice = body.status === 'ok'
          ? 'Backup requested. The new copy appears here in a few minutes and is uploaded within 15 minutes.'
          : (body.message || 'The backup could not be started.');
      })
      .catch(function () { notice = 'The backup could not be started.'; })
      .then(function () { busy = false; return load(); })
      .then(loadCopies);
  }

  window.addEventListener('hashchange', route);
  ui.bindThemeToggle();
  load();
  setInterval(function () { if (!location.hash.startsWith('#restore/')) load(); }, 60000);
})();
