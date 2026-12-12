(function () {
  "use strict";
  var esc = AutomatonUI.escapeHtml;
  var view = document.getElementById("view");
  var subtitle = document.getElementById("subtitle");
  var TABS = ["machine", "setup"];
  var state = null, agents = null, picker = null, waitingCards = [], nightly = null, latest = {}, tokenProblem = null, message = "", poll = null, tab = "machine", refreshTimer = null;
  var LABELS = { setup: "Set up", status: "Refresh status", remove: "Remove", "update-tools": "Update tools" };
  var REFRESH_MS = 5 * 60 * 1000;

  AutomatonUI.bindThemeToggle();

  function when(seconds, long) {
    if (!seconds) return "";
    var d = new Date(seconds * 1000);
    return long ? d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function request(path, options) {
    options = options || {};
    options.cache = "no-store";
    return fetch(path, options).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) { return { ok: response.ok, code: response.status, body: body }; });
    });
  }

  function post(path, payload) {
    return request(path, { method: "POST", headers: { "X-Agent-Keeper": "1", "Content-Type": "application/json" }, body: JSON.stringify(payload || {}) });
  }

  function parsed() { return state.status && state.status.parsed; }
  function needsSetup() { var p = parsed(); return !!(p && !p.registered); }
  function setupAt() { var l = state.last && state.last.setup; return l && l.status === "ok" && l.exitCode === 0 ? l.endedAt || l.at : null; }
  function setupNote() {
    return '<div class="a-waiting"><h2 class="a-waiting__title">Set up this machine</h2><p>This machine is not a GitHub agent machine yet, so nothing is picked up. ' +
      '<a href="#setup">Go to Setup</a>.</p></div>';
  }

  function tokenNote() {
    return tokenProblem ? '<div class="a-banner a-banner--critical" role="alert"><div class="a-banner__title">Pick up cannot work</div><div>' + esc(tokenProblem) + "</div></div>" : "";
  }

  function stat(label, value, hint, tone) {
    return '<div class="a-stat' + (tone ? " a-stat--" + tone : "") + '"><div class="a-stat__label">' + esc(label) + '</div><div class="a-stat__value">' + esc(value) + '</div><div class="a-stat__hint">' + esc(hint) + "</div></div>";
  }

  var TOOLS = { agy: "Gemini", claude: "Claude", muse: "Muse" };
  function toolName(t) { return TOOLS[t] || t; }
  function chip(t, text) { return '<span class="chip chip--' + esc(t === "agy" ? "gemini" : t === "claude" ? "claude" : t === "muse" ? "muse" : "other") + '">' + esc(text || toolName(t)) + "</span>"; }
  function mins(m) {
    m = Math.round(m || 0);
    return m < 60 ? m + " min" : Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) + " min";
  }
  function pct(part, whole) { return Math.max(0, Math.min(100, Math.round(100 * part / whole))); }
  function tile(label, pillHtml, value, foot, extra, cls) {
    return '<div class="a-card tile"><div class="tile__head"><span>' + label + "</span>" + pillHtml + '</div><div class="tile__value' + (cls || "") + '">' + esc(value) + "</div>" + (extra || "") + '<div class="tile__foot a-muted">' + foot + "</div></div>";
  }

  function diskTile(name, where, used, total) {
    var p = pct(used, total), free = 100 - p, low = free < 15;
    return tile("<b>" + esc(name) + "</b> <code>" + esc(where) + "</code>", '<span class="a-muted">' + esc(AutomatonUI.formatBytes(used)) + " of " + esc(AutomatonUI.formatBytes(total)) + "</span>", p + "%",
      esc(AutomatonUI.formatBytes(total - used)) + " free" + (low ? " · low" : ""), '<div class="bar"><i style="width:' + p + '%' + (low ? ";background:var(--orange)" : "") + '"></i><b></b></div>');
  }

  function toolRow(name, key, installed, used, note) {
    var have = (installed || "").match(/[0-9]+(\.[0-9]+)+/), cur = have ? have[0] : installed || "";
    var newest = latest[key], text, warn = false;
    if (!cur) text = "not installed";
    else if (note) text = note;
    else if (!newest) text = "unknown";
    else if (cur !== newest) { text = newest + " available"; warn = true; }
    else text = "up to date";
    return "<tr><td>" + esc(name) + '</td><td class="tn">' + esc(cur || "–") + '</td><td class="a-muted">' + esc(used) + '</td><td><span class="dot' + (warn ? " dot--warn" : "") + '"></span> ' + esc(text) + "</td></tr>";
  }

  function renderMachine() {
    if (state.missing) return notConfigured();
    var p = parsed();
    var html = tokenNote() + (needsSetup() ? setupNote() : "") + pickerLine() + waitingList() + nightlyLine();
    if (!p) {
      html += state.status && state.status.status !== "ok" ? '<div class="a-note a-note--warning">' + esc(state.status.message || "The status could not be read.") + "</div>" : '<p class="a-empty">No status yet.</p>';
      return html + agentCards(null);
    }
    var runnerPill = '<span class="a-pill ' + (p.state === "busy" ? "a-pill--running" : p.state.indexOf("online") === 0 ? "a-pill--ok" : "a-pill--warning") + '">' + esc(p.state) + "</span>";
    var since = p.since ? " · service up since " + new Date(p.since * 1000).toLocaleDateString([], { day: "numeric", month: "short" }) : "";
    html += '<div class="tiles4">' + tile("GitHub runner", runnerPill, p.job ? "working" : "idle", esc(p.runnerName || state.config.name) + esc(since), "", " tile__value--text");
    html += p.diskTotal ? diskTile("Main disk", "/", p.diskUsed, p.diskTotal) : tile("Main disk", "", "?", "The disk could not be read.");
    if (p.dockerTotal) html += diskTile("Docker data", p.dockerPath || "", p.dockerUsed, p.dockerTotal);
    var ready = poolRows().filter(function (r) { return !r.limitedUntil; }).length;
    html += tile("Agents", '<span class="a-pill ' + (ready ? "a-pill--ok" : "a-pill--warning") + '">' + ready + " ready</span>", poolRows().length + (poolRows().length === 1 ? " agent" : " agents"), "in the pool") + "</div>";
    html += agentCards(p);
    var t = p.tools || {};
    var updates = ["claude", "gh"].filter(function (k) { var m = (t[k] || "").match(/[0-9]+(\.[0-9]+)+/); return latest[k] && m && m[0] !== latest[k]; }).length;
    var pool = poolRows();
    var used = function (k, base) { return poolRole(pool, k) || base; };
    html += '<div class="two"><div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Agent tools</h2>' + (updates ? '<span class="a-pill a-pill--warning">' + updates + (updates === 1 ? " update" : " updates") + "</span>" : "") + "</div>" +
      '<div class="a-table-wrap"><table class="a-table"><thead><tr><th>Tool</th><th>Installed</th><th>Used for</th><th>Status</th></tr></thead><tbody>' +
      (t.agy ? toolRow("Antigravity (agy)", "agy", t.agy, used("agy", "not chosen"), "updates itself") : "") + toolRow("Claude Code", "claude", t.claude, used("claude", "not chosen")) +
      (t.muse ? toolRow("Muse Code (muse)", "muse", t.muse, used("muse", "not chosen"), "updates itself") : "") +
      toolRow("gh", "gh", t.gh, "GitHub") + toolRow("Docker", "docker", t.docker, "builds, tests", "updated by apt") + toolRow("git", "git", t.git, "worktrees", "updated by apt") + toolRow("Actions runner", "runner", t.runner, "runs the jobs", "updates itself") +
      '</tbody></table></div><div class="card-end"><span class="a-muted small">Read ' + esc(when(state.status.at)) + ", refreshed every 5 minutes while this page is open." + '</span><span></span></div></div>';
    var repo = (p.url || state.config.repo || "").replace(/^https?:\/\/github\.com\//, "");
    html += '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">GitHub runner</h2>' + runnerPill + '</div><dl class="a-kv"><dt>Name</dt><dd>' + esc(p.runnerName || state.config.name) + "</dd><dt>Repository</dt><dd>" + esc(repo) + "</dd><dt>Labels</dt><dd class=\"a-mono\">self-hosted, " + esc(state.config.labels) + "</dd>" +
      "<dt>Current job</dt><dd>" + esc(p.job || "none") + "</dd><dt>Service</dt><dd>" + esc(p.service === "active" ? "running" + (p.since ? " since " + new Date(p.since * 1000).toLocaleDateString([], { day: "numeric", month: "short" }) : "") : p.service) + "</dd>" +
      "<dt>Runners</dt><dd>" + esc(p.runners == null ? "1" : p.runners) + " (runs at once: " + esc(state.parallel) + ")</dd>" + (p.worktrees != null ? '<dt>Work folder</dt><dd class="a-mono">~/agent-work · ' + p.worktrees + (p.worktrees === 1 ? " worktree" : " worktrees") + "</dd>" : "") + "</dl>" +
      (state.config.docker ? '<div class="card-end"><div class="a-note a-note--warning">Jobs on this machine can become root. Only the agent workflows may use it.</div></div>' : "") + "</div></div>";
    return html;
  }

  function tokenField(id, label, hint, optional) {
    return '<div class="a-field"><label class="a-label" for="' + id + '">' + label + (optional ? " (optional)" : "") + '</label><input class="a-input" id="' + id + '" type="password" autocomplete="off" spellcheck="false"' + (state.running || !state.admin ? " disabled" : "") + '><span class="a-hint">' + esc(hint) + "</span></div>";
  }

  function choice(label, value, fallback) { return '<div class="mrow"><div><b>' + esc(label) + '</b></div><span class="small">' + esc(value || fallback) + "</span></div>"; }

  function poolRows() { return agents && agents.ok ? agents.pool : (state.pool || []); }
  function poolRole(pool, k) {
    var r = pool.filter(function (x) { return x.cli === k; })[0];
    return r ? "pool #" + (pool.indexOf(r) + 1) + ": " + r.model + ", reviews on " + r.strong : "";
  }
  function notConfigured() { return '<section class="a-waiting"><h2 class="a-waiting__title">Not configured</h2><p>' + esc(state.missing) + "</p></section>"; }

  function nightlyLine() {
    var text, bad = false;
    if (!nightly) text = "checking";
    else if (!nightly.ok) { text = nightly.message || "could not read"; bad = true; }
    else if (!nightly.last) text = "none yet";
    else {
      var l = nightly.last;
      text = l.version + ": " + l.state;
      bad = l.state === "failed";
    }
    var link = nightly && nightly.last && nightly.last.url ? ' <a href="' + esc(nightly.last.url) + '" target="_blank" rel="noopener">run</a>' : "";
    return '<div class="hrow picker"><span class="dot' + (bad ? " dot--warn" : "") + '"></span>Nightly full check ' + esc(text) + link + "</div>";
  }

  function pickerLine() {
    var text, bad = false;
    if (!picker) text = "checking";
    else if (picker.token === "ok") text = "last pass " + (picker.lastPass ? when(picker.lastPass) : "none yet") + ", token ok" + (picker.unread ? ", " + picker.unread : "");
    else { text = picker.message || "GitHub token rejected"; bad = true; }
    return '<div class="hrow picker"><span class="dot' + (bad ? " dot--warn" : "") + '"></span>Pick up: ' + esc(text) + "</div>" + waitingLine();
  }

  function waitingLine() {
    if (!picker || picker.token !== "ok") return "";
    var rel = picker.release, w = picker.lastWait, html = "";
    if (rel && rel.active) html += '<div class="hrow picker"><span class="dot dot--warn"></span>Waiting for the release check of ' + esc(rel.active.title || "a release") + (rel.active.started ? ", started " + esc(when(rel.active.started)) : "") + "</div>";
    else if (w) html += '<div class="hrow picker"><span class="dot dot--warn"></span>Not picking up (' + esc(when(w.at)) + "): " + esc(w.message) + "</div>";
    if (rel && rel.finished && rel.finished.length) html += '<div class="hrow picker"><span class="dot"></span>Release checks took ' + rel.finished.map(function (f) { return esc((f.title ? f.title + " " : "") + f.minutes + " min"); }).join(", ") + "</div>";
    return html;
  }

  function waitingList() {
    if (!waitingCards.length) return "";
    return '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Waiting for you</h2></div>' + waitingCards.map(function (c) {
      return '<div class="mrow"><div><a href="' + esc(c.url) + '" target="_blank" rel="noopener">#' + c.number + " " + esc(c.title) + '</a><div class="a-muted small">' + esc(c.repo) +
        "</div><div>Waiting for: " + esc(c.waitingFor) + "</div><div>To continue: " + esc(c.toContinue) + "</div></div></div>";
    }).join("") + "</div>";
  }

  function agentCards(p) {
    var pool = poolRows();
    if (!pool.length) return "";
    var busy = !!(p && p.state === "busy" && pool.length === 1);
    var html = '<div class="agents" style="--cols:' + Math.min(pool.length, 3) + '">';
    pool.forEach(function (r) {
      var lim = r.limitedUntil;
      html += '<div class="a-card agent"><div class="a-card__head"><h2 class="a-card__title">' + esc(toolName(r.cli)) + '</h2><span class="a-pill ' + (lim ? "a-pill--warning" : busy ? "a-pill--running" : "a-pill--ok") + '">' +
        (lim ? "limited until " + untilText(lim) : busy ? "working" : "available") + "</span></div>" +
        '<div class="card-end"><span class="a-muted small">' + esc(poolRole(pool, r.cli)) + "</span></div></div>";
    });
    return html + "</div>";
  }

  function untilText(t) {
    var d = new Date(t * 1000), same = d.toDateString() === new Date().toDateString();
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + (same ? "" : " " + d.toLocaleDateString([], { day: "numeric", month: "short" }));
  }

  function agentsCard() {
    var pool = poolRows();
    var rows = pool.map(function (r, i) {
      var text = r.limitedUntil ? toolName(r.cli) + ": limited until " + untilText(r.limitedUntil) : toolName(r.cli) + ": available";
      return '<div class="mrow"><div><b>' + (i + 1) + ". " + esc(toolName(r.cli)) + '</b><div class="a-muted small">' + esc(r.model) + " implements \u00b7 " + esc(r.strong) + ' reviews (fresh session)</div></div><span class="small"><span class="dot' + (r.limitedUntil ? " dot--warn" : "") + '"></span> ' + esc(text.replace(toolName(r.cli) + ": ", "")) + "</span></div>";
    }).join("");
    var notice = state.poolNotice ? '<div class="a-note a-note--warning">' + esc(state.poolNotice) + "</div>" : "";
    return '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Agent pool</h2></div><p class="small a-muted">A card starts on the first agent that has quota left. Applies to the next run.</p>' +
      rows + notice +
      '<div class="card-end"><span class="a-hint">Change it in Studio, this app\'s Settings (AGENT_POOL, for example claude:sonnet:opus).</span></div></div>';
  }

  function boardCard() {
    var bad = !!tokenProblem || !state.hasToken;
    return '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Board and pick-up</h2><span class="a-pill ' + (bad ? "a-pill--warning" : "a-pill--ok") + '">' + (bad ? "needs a token" : "ok") + "</span></div>" +
      '<div class="mrow"><div><b>Board</b><div class="a-muted small">' + esc(state.board) + '</div></div><span class="small"><span class="dot' + (picker && picker.token === "rejected" ? " dot--warn" : "") + '"></span> ' + (picker ? (picker.token === "rejected" ? "not readable" : "readable") : "checking") + "</span></div>" +
      '<div class="mrow"><div><b>Repositories</b><div class="a-muted small">' + esc((state.repos || []).join(", ")) + '</div></div><span class="small">' + (state.repos || []).length + "</span></div>" +
      '<div class="mrow"><div><b>GitHub token</b><div class="a-muted small">' + esc(tokenProblem || (state.hasToken ? "AGENT_GH_TOKEN · project, repo, workflow" : "no AGENT_GH_TOKEN secret saved")) + '</div></div><span class="small"><span class="dot' + (bad ? " dot--warn" : "") + '"></span> ' + (bad ? "scopes missing" : "scopes ok") + "</span></div>" +
      '<div class="mrow"><div><b>Pick up</b><div class="a-muted small">every 10 min · ' + esc(state.parallel) + ' run' + (state.parallel === 1 ? "" : "s") + ' at a time</div></div><span class="small"><span class="dot"></span> scheduled in Studio</span></div>' +
      '<div class="card-end"><span class="a-hint">Board, repositories and parallel runs: Studio, this app\'s Settings. Pick up on or off: Studio, Actions.</span></div></div>';
  }

  function renderSetup() {
    if (state.missing) return notConfigured();
    var p = parsed(), off = state.running || !state.admin ? " disabled" : "", at = setupAt();
    var html = tokenNote();
    if (!state.admin) html += '<div class="a-note">Only a system administrator can run these. You can read the last results.</div>';
    html += '<div class="two">' + agentsCard() + boardCard() + pickNowCard();
    if (!p) return html + '</div><p class="a-empty">Reading the machine. ' + (state.status ? esc(state.status.message || "") : "") + '</p><button class="a-btn" type="button" id="refresh"' + off + ">Refresh status</button>";
    if (!p.registered) {
      return html + '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">This machine</h2><span class="a-pill a-pill--warning">not set up</span></div>' +
        '<p class="small">This machine has an Automaton Runner but is not a GitHub agent machine yet. Set up installs Claude Code, gh, git, Docker and the build tools, registers the machine as a self-hosted runner with the <b>agent</b> label and starts it as a service. It takes about 5 minutes.</p>' +
        '<ol class="a-steps"><li class="ok">Host access is on for this server and an administrator approved <code>runner:host-exec</code> for this machine <span class="a-pill a-pill--ok">done</span></li>' +
        "<li>In GitHub open <b>" + esc(state.config.repo) + "</b>, Settings, Actions, Runners, <b>New self-hosted runner</b>, and copy the registration token. It is valid for one hour.</li><li>Paste it below and press <b>Set up</b>.</li></ol>" +
        '<form class="a-form" data-action="setup">' + tokenField("t-setup", "Registration token", "Used once and never saved.") + '<div class="card-end"><span></span><button class="a-btn a-btn--primary" type="submit"' + off + ">Set up</button></div></form></div></div>";
    }
    var last = lastRun();
    html += '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">This machine</h2><span class="a-pill a-pill--ok">set up</span></div>' +
      '<p class="small">' + (at ? "Set up on " + esc(when(at, true)) + ": tools installed, " : "Set up: tools installed, ") + "runner registered as <b>" + esc(p.runnerName || state.config.name) + "</b> and " + (p.service === "active" ? "running" : "not running") + " as a service.</p>" +
      '<form class="a-form" data-action="setup">' + tokenField("t-again", "Registration token (only to register again)", "Used once and never saved. Running set up again only adds what is missing.", false) +
      '<div class="card-end"><span class="a-muted small">' + (last ? "Last run: " + esc(last.label) + ", " + esc(last.result) + " · " + esc(when(last.run.at, true)) + (last.run.output ? ' · <a href="#setup" id="show-log">show log</a>' : "") : "") + '</span><button class="a-btn" type="submit"' + off + ">Run set up again</button></div></form>" +
      (last && last.run.output ? '<pre class="log" id="log" hidden>' + esc(last.run.output) + "</pre>" : "") + "</div>";
    html += '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Agent tools</h2></div><p class="small">Upgrades Claude Code, gh and the other tools on this machine.</p><div class="card-end"><span class="a-muted small">Read ' + esc(when(state.status.at)) + '</span><button class="a-btn" type="button" id="update"' + off + ">Update tools</button></div></div>";
    html += '<div class="a-card a-card--danger"><div class="a-card__head"><h2 class="a-card__title">Remove from GitHub</h2></div><p class="small">Stops the service and unregisters the runner. Tools and the work folder stay; Set up brings it back.</p><form class="a-form" data-action="remove">' +
      tokenField("t-remove", "Removal token", "From the runner's page on GitHub. Used once and never saved.") + '<div class="card-end"><span></span><button class="a-btn a-btn--danger" type="submit"' + off + ">Remove runner</button></div></form></div></div>";
    return html;
  }

  function pickNowCard() {
    var off = state.admin || !state.inAutomaton ? "" : " disabled";
    return '<div class="a-card"><div class="a-card__head"><h2 class="a-card__title">Pick now</h2><span class="a-pill ' + (state.pickToken ? "a-pill--ok" : "a-pill--warning") + '">' + (state.pickToken ? "token set" : "no token") + "</span></div>" +
      '<p class="small">Lets the end of an agent run start the next card at once: <code>POST /api/pick-now</code> with <code>Authorization: Bearer &lt;token&gt;</code> runs the same pass as Pick up. The 10-minute schedule stays as the safety net. The token is shown once and a new one replaces the old.</p>' +
      '<div id="pick-token"></div><div class="card-end"><span></span><button class="a-btn" type="button" id="make-pick-token"' + off + ">" + (state.pickToken ? "Create a new token" : "Create token") + "</button></div></div>";
  }

  function lastRun() {
    var runs = ["setup", "update-tools", "remove"].map(function (a) { return { action: a, run: state.last && state.last[a] }; }).filter(function (x) { return x.run; }).sort(function (p, q) { return q.run.at - p.run.at; });
    if (!runs.length) return null;
    var run = runs[0].run;
    return { run: run, label: LABELS[runs[0].action].toLowerCase(), result: run.status !== "ok" ? run.message || run.status : run.timedOut ? "timed out" : run.exitCode === 0 ? "succeeded" : "failed (exit " + run.exitCode + ")" };
  }

  function render() {
    var p = parsed(), open = view.querySelector("#log") && !view.querySelector("#log").hidden;
    subtitle.textContent = state.config.repo ? (p && p.runnerName ? p.runnerName : state.config.name) + " · board " + state.board.split("/").pop() : "Not configured";
    TABS.forEach(function (t) { var b = document.getElementById("tab-" + t); b.classList.toggle("is-on", t === tab); b.setAttribute("aria-selected", t === tab); });
    var html = message ? '<div class="a-note a-note--warning err" role="alert">' + esc(message) + "</div>" : "";
    if (state.running) html += '<div class="a-note err" role="status">' + esc(LABELS[state.running.action]) + " is running.</div>";
    html += tab === "setup" ? renderSetup() : renderMachine();
    view.innerHTML = '<section class="view" role="tabpanel" aria-labelledby="tab-' + esc(tab) + '">' + html + "</section>";
    var log = document.getElementById("log");
    if (log && open) log.hidden = false;
    bind();
  }

  function bind() {
    var refresh = document.getElementById("refresh");
    if (refresh) refresh.addEventListener("click", function () { start("status"); });
    var make = document.getElementById("make-pick-token");
    if (make) make.addEventListener("click", function () {
      make.disabled = true;
      post("api/pick-token", {}).then(function (r) {
        var box = document.getElementById("pick-token");
        if (r.ok && r.body && r.body.token) box.innerHTML = '<p class="small">Copy it now; it is not shown again:</p><pre class="log">' + esc(r.body.token) + "</pre>";
        else { box.innerHTML = '<p class="small">' + esc((r.body && r.body.message) || "That did not work.") + "</p>"; make.disabled = false; }
      });
    });
    var update = document.getElementById("update");
    if (update) update.addEventListener("click", function () { start("update-tools"); });
    var log = document.getElementById("show-log");
    if (log) log.addEventListener("click", function (e) { e.preventDefault(); var l = document.getElementById("log"); l.hidden = !l.hidden; });
    Array.prototype.forEach.call(view.querySelectorAll("form[data-action]"), function (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        var input = form.querySelector("input"), action = form.getAttribute("data-action");
        if (action === "remove" && !window.confirm("Unregister the runner on GitHub and remove its service?")) return;
        var token = input.value;
        input.value = "";
        start(action, token);
      });
    });
  }

  function start(action, token) {
    message = "";
    post("api/run/" + action, token ? { token: token } : {}).then(function (r) {
      if (r.body && r.body.message && !r.ok) message = r.body.message;
      else if (!r.ok) message = r.code === 403 ? "Only a system administrator can do this." : "That did not start.";
      if (r.ok && r.body && r.body.config) state = r.body;
      load();
    });
  }

  function loadMachine() {
    request("api/agents").then(function (r) { if (r.ok) { agents = r.body; if (state) render(); } });
    request("api/waiting").then(function (r) { if (r.ok) { waitingCards = r.body.cards || []; if (state) render(); } });
    request("api/nightly").then(function (r) { if (r.ok) { nightly = r.body; if (state) render(); } });
    return request("api/picker").then(function (r) { if (r.ok) { picker = r.body; if (state) render(); } });
  }

  function load() {
    return request("api/state").then(function (r) {
      if (!r.ok) { subtitle.textContent = "Could not load"; return; }
      state = r.body;
      render();
      clearTimeout(poll);
      if (state.running) poll = setTimeout(load, 4000);
    });
  }

  function show() {
    var name = location.hash.slice(1);
    tab = TABS.indexOf(name) >= 0 ? name : "machine";
    if (state) render();
  }

  // Machine status is read again every 5 minutes while the page is open; only an administrator's page can (the platform needs their token).
  function autoRefresh() {
    if (state && state.admin && !state.running && !state.missing && tab === "machine") start("status");
  }

  Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (b) {
    b.addEventListener("click", function () { location.hash = b.getAttribute("data-tab"); });
  });
  window.addEventListener("hashchange", show);
  tab = TABS.indexOf(location.hash.slice(1)) >= 0 ? location.hash.slice(1) : "machine";
  load().then(function () {
    loadMachine();
    request("api/token").then(function (r) { if (r.ok) { tokenProblem = r.body.problem || null; render(); } });
    request("api/latest").then(function (r) { if (r.ok) { latest = r.body || {}; render(); } });
    if (state && state.admin && !state.status && !state.missing) start("status");
  });
  setInterval(loadMachine, 60000);
  refreshTimer = setInterval(autoRefresh, REFRESH_MS);
})();
