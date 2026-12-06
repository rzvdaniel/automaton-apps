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

  var SHORT_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function when(value) {
    if (!value) return 'never';
    var iso = new Date(value).toISOString();
    return Number(iso.slice(8, 10)) + ' ' + SHORT_MONTHS[Number(iso.slice(5, 7)) - 1] + ' ' + iso.slice(0, 4) + ', ' + iso.slice(11, 16) + ' UTC';
  }

  function esc(text) { return ui.escapeHtml(String(text)); }

  var PRESS = 'Press Back up now and send off-site';

  function tile(label, value, hint, kind) {
    return '<div class="a-stat' + (kind ? ' a-stat--' + kind : '') + '"><div class="a-stat__label">' + esc(label) + '</div><div class="a-stat__value">' + esc(value) + '</div>' +
      (hint ? '<div class="a-stat__hint">' + esc(hint) + '</div>' : '') + '</div>';
  }

  function verifyTile(verification) {
    if (!admin) return '';
    if (!verification) return tile('Off-site check', 'Not checked yet', 'Checked on each 15-minute pass');
    var note = 'This proves the copy is complete, not that it decrypts or restores.';
    if (verification.result === 'verified') return tile('Off-site check', 'Off-site copy verified ' + when(verification.at), note);
    return tile('Off-site check', 'Off-site copy is missing or different', note, 'warning');
  }

  function offsiteTile(state, checkin) {
    var checked = checkin && checkin.at ? 'Checked ' + when(checkin.at) : '';
    if (!admin) return tile('Off-site copy', 'Administrators only', '');
    if (!state) return tile('Off-site copy', 'Unknown', checked);
    if (state.state === 'up_to_date') return tile('Off-site copy', 'Up to date', 'Copied ' + when(state.at) + (checked ? ' · ' + checked : ''));
    if (state.state === 'waiting') return tile('Off-site copy', 'Waiting to upload', 'The new backup is sent within 15 minutes');
    if (state.state === 'behind') return tile('Off-site copy', 'Behind', 'The newest backup is not in the bucket yet' + (checked ? ' · ' + checked : ''), 'warning');
    if (state.state === 'failed') return tile('Off-site copy', 'Check-in failed', when(state.at) + (state.message ? ': ' + state.message : ''), 'warning');
    if (state.state === 'none') return tile('Off-site copy', 'No backup yet', PRESS);
    return tile('Off-site copy', 'Unknown', state.message || checked);
  }

  function tiles(data, state, checkin, verification) {
    var last = data.lastSuccessAt
      ? tile('Last backup', when(data.lastSuccessAt), data.newest ? ui.formatBytes(data.newest.sizeBytes || 0) : '')
      : tile('Last backup', 'Never', PRESS);
    var next = data.settings && data.settings.nextRunAt ? 'Next backup ' + when(data.settings.nextRunAt) : '';
    var safety = data.safetyCount ? data.safetyCount + ' safety backup' + (data.safetyCount === 1 ? '' : 's') + ' besides' : '';
    var hint = [next, safety].filter(Boolean).join(' · ');
    return '<div class="a-stats a-stats--tiles">' + last + offsiteTile(state, checkin) + verifyTile(verification) + tile('Kept on the server', data.count, hint) + '</div>';
  }

  function render(body) {
    var data = body.data;
    admin = !!body.administrator;
    var html = '<div class="a-card__head"><h2 class="a-card__title">Backup health</h2>' +
      (admin ? '<button class="a-btn a-btn--primary" type="button" id="run"' + (busy ? ' disabled' : '') + '>Back up now and send off-site</button>' : '') + '</div>';
    if (body.status !== 'ok' || !data) {
      html += '<div class="a-waiting"><p>' + esc(body.message || 'The backups could not be read.') + '</p>' +
        '<p>An administrator approves backups:read and backups:run on this app\'s page in Studio.</p></div>';
    } else {
      html += tiles(data, body.offsite, body.checkin, body.verification);
      if (data.warnings && data.warnings.length) {
        html += '<div class="a-banner a-banner--warning"><p class="a-banner__title">Backup warnings</p><ul>' + data.warnings.map(function (w) {
          return '<li>' + (w.app ? '<strong>' + esc(w.app) + '</strong>' + (w.message ? ': ' : '') : '') + esc(w.message) + '</li>';
        }).join('') + '</ul></div>';
      }
      if (data.lastError) html += '<p class="a-note a-note--warning">' + esc(data.lastError) + '</p>';
    }
    if (notice) html += '<p class="a-note" role="status">' + esc(notice) + '</p>';
    if (!admin) html += '<p class="a-hint">Only a system administrator can start a backup.</p>';
    card.innerHTML = html;
    if (!admin) copies.innerHTML = '<div class="a-card__head"><h2 class="a-card__title">Backups</h2></div><p class="a-hint">Only a system administrator can see the backups.</p>';
    document.dispatchEvent(new CustomEvent('warden:viewer', { detail: admin }));
    saved = admin && body.status === 'ok' && data ? data.settings : null;
    renderSettings();
    if (admin && !copiesLoaded) { copiesLoaded = true; loadCopies(); }
    var button = document.getElementById('run');
    if (button) button.addEventListener('click', start);
  }

  function renderSettings() {
    settingsCard.hidden = !saved;
    if (!saved) return;
    if (settingsDirty && document.getElementById('keep')) return;
    var html = '<div class="a-card__head"><h2 class="a-card__title">Nightly backup settings</h2></div>';
    if (!saved.time) {
      html += '<p class="a-hint">These can be changed here after the server\'s next backup.</p>';
    } else {
      html += '<form class="a-form" id="settings-form" novalidate><div class="settings-fields">' +
        '<label class="a-field"><span class="a-label">Backups kept</span><input class="a-input" id="keep" type="number" inputmode="numeric" min="3" max="365" step="1" value="' + esc(saved.keep) + '"></label>' +
        '<label class="a-field"><span class="a-label">Nightly time (UTC)</span><input class="a-input" id="time" type="time" value="' + esc(saved.time) + '"></label>' +
        '<button class="a-btn" type="submit" id="save">Save</button></div>' +
        '<div class="a-stats a-stats--tiles">' + tile('Next run', saved.nextRunAt ? when(saved.nextRunAt) : 'Not scheduled') +
        '<div class="a-stat"><div class="a-stat__label">Disk space used</div><div class="a-stat__value" id="disk"></div><div class="a-stat__hint" id="disk-hint"></div></div></div>' +
        '<p class="a-note a-note--warning" id="lowering" hidden></p>' +
        '<p class="a-hint">The backup starts within an hour after this time. Changing the time can fire one off-site freshness alert (STALE_HOURS).</p>' +
        (settingsNotice ? '<p class="a-note" role="status">' + esc(settingsNotice) + '</p>' : '') + '</form>';
    }
    settingsCard.innerHTML = html;
    if (saved.time) previewSettings();
  }

  function previewSettings() {
    var keep = Number(document.getElementById('keep').value);
    var valid = Number.isInteger(keep) && keep >= 3 && keep <= 365;
    var hint = '';
    if (valid && saved.count && keep !== saved.keep) hint = 'About ' + ui.formatBytes(Math.round(saved.usedBytes / saved.count * keep)) + ' with ' + keep + ' kept';
    document.getElementById('disk').textContent = ui.formatBytes(saved.usedBytes);
    document.getElementById('disk-hint').textContent = hint;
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
      form.appendChild(note);
    }
    note.className = 'a-note a-note--critical';
    note.textContent = settingsNotice;
    previewSettings();
  }

  settingsCard.addEventListener('input', function () { settingsDirty = true; settingsNotice = ''; previewSettings(); });
  settingsCard.addEventListener('submit', saveSettings);

  function renderCopies(body) {
    var html = '<div class="a-card__head"><h2 class="a-card__title">Backups</h2></div>';
    if (body.status !== 'ok' || !body.data) {
      html += '<p class="a-note a-note--warning">' + esc(body.message || 'The copies could not be listed.') + '</p>';
    } else if (!body.data.length) {
      html += '<p class="a-empty">No copy in the bucket yet. Press Back up now and send off-site on Overview; the next 15-minute check uploads it.</p>';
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
    if (!copy) { steps.innerHTML = '<div class="a-card"><p class="a-empty">That backup was not found.</p><a class="a-btn" href="#backups">Back</a></div>'; return; }
    steps.innerHTML = '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Full restore steps, ' + esc(when(copy.createdAt)) + '</h2></div>' +
      '<div class="a-banner a-banner--critical"><p class="a-banner__title">This overwrites everything</p><p>The restore replaces the database, keys and all app data with this backup. Services are unavailable meanwhile, and anything saved since is lost.</p></div>' +
      '<h3>The backup is still on this server</h3><p>No download or backup key is needed. The server keeps only the newest backups, so an older one may be gone; then use the steps below.</p>' + cmd('sudo bash /opt/automaton-server/restore.sh ' + copy.name.replace(/\.tar\.age$/, '')) +
      '<h3>The server is lost</h3><p>Install Automaton on the new server, then download the off-site copy and restore it:</p>' + cmd(copy.download) + cmd(copy.restore) +
      '<p>The backup key is not stored in this app. Get it from your password manager and put it in a file on the new server. Check it with <code>age-keygen -y &lt;key file&gt;</code>.</p>' +
      '<p class="a-hint">Save these steps somewhere other than this server, for example with your password manager.</p>' +
      '<div class="a-card__foot"><a class="a-btn" href="#backups">Back to backups</a></div></div>';
  }

  var TABS = { overview: '#overview', backups: '#backups', restore: '#restore-app' };

  function currentTab() {
    var hash = location.hash;
    if (hash.indexOf('#restore-app') === 0) return 'restore';
    if (hash === '#backups' || hash.indexOf('#restore/') === 0) return 'backups';
    return 'overview';
  }

  function route() {
    var tab = currentTab();
    Array.prototype.forEach.call(document.querySelectorAll('[role="tab"]'), function (button) {
      var on = button.getAttribute('data-tab') === tab;
      button.setAttribute('aria-selected', String(on));
      button.tabIndex = on ? 0 : -1;
      document.getElementById('panel-' + button.getAttribute('data-tab')).hidden = !on;
    });
    var match = /^#restore\/(.+)$/.exec(location.hash);
    var show = !!match && admin && copyList.length > 0;
    steps.hidden = !show;
    copies.hidden = show;
    if (show) renderSteps(decodeURIComponent(match[1]));
    window.scrollTo(0, 0);
  }

  document.querySelector('[role="tablist"]').addEventListener('click', function (event) {
    var button = event.target.closest('[role="tab"]');
    if (button) location.hash = TABS[button.getAttribute('data-tab')];
  });
  document.querySelector('[role="tablist"]').addEventListener('keydown', function (event) {
    var names = Object.keys(TABS);
    var step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    var next = names[(names.indexOf(currentTab()) + step + names.length) % names.length];
    location.hash = TABS[next];
    document.getElementById('tab-' + next).focus();
  });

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
      .catch(function () { copies.innerHTML = '<p class="a-note a-note--critical">The backups could not be listed.</p>'; });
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
  route();
  load();
  setInterval(function () { if (!location.hash.startsWith('#restore/')) load(); }, 60000);
})();
