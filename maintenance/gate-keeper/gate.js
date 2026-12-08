(function () {
  "use strict";
  var esc = AutomatonUI.escapeHtml;
  var view = document.getElementById("view");
  var subtitle = document.getElementById("subtitle");
  var overall = document.getElementById("overall");
  var tabsNav = document.getElementById("tabs");
  var KEY = "gate-keeper-token";

  var JAIL_META = {
    sshd: { title: "SSH login", desc: "Repeated failed SSH login attempts" },
    "automaton-scanner": { title: "Web scanner", desc: "Automated bots probing for hidden paths or exploits" },
    "automaton-signin": { title: "Automaton sign-in", desc: "Repeated failed Automaton sign-in attempts" }
  };

  var ui = { tab: "overview", range: "day", country: null, expandedIp: null, ipCache: {}, lastState: null };

  AutomatonUI.bindThemeToggle();

  function jailInfo(name) {
    var m = JAIL_META[name];
    return m ? { title: m.title, id: name, desc: m.desc } : { title: name, id: null, desc: "" };
  }

  function headers() {
    var token = sessionStorage.getItem(KEY);
    return token ? { Authorization: "Bearer " + token } : {};
  }

  function when(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  }

  function pill(text, tone) {
    overall.textContent = text;
    overall.className = "a-pill a-pill--large" + (tone ? " a-pill--" + tone : "");
    overall.hidden = false;
  }

  function waiting(title, text, steps) {
    tabsNav.hidden = true;
    pill("Waiting", "warning");
    view.innerHTML = '<section class="a-waiting"><h2>' + esc(title) + "</h2><p>" + esc(text) + "</p>" +
      (steps ? '<ol class="a-steps">' + steps.map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("") + "</ol>" : "") + "</section>";
  }

  function askToken(message) {
    tabsNav.hidden = true;
    overall.hidden = true;
    subtitle.textContent = "Sign in";
    view.innerHTML = '<form class="a-card a-form token-form" id="token-form"><div class="a-field"><label class="a-label" for="token">Admin token</label>' +
      '<input class="a-input" id="token" type="password" autocomplete="current-password" required>' +
      '<p class="a-hint">' + esc(message || "The ADMIN_TOKEN this app was started with.") + "</p></div>" +
      '<button class="a-btn a-btn--primary" type="submit">Open</button></form>';
    document.getElementById("token-form").addEventListener("submit", function (event) {
      event.preventDefault();
      sessionStorage.setItem(KEY, document.getElementById("token").value);
      load();
    });
  }

  function stat(label, value, hint, tone) {
    return '<div class="a-stat' + (tone ? " a-stat--" + tone : "") + '"><div class="a-stat__label">' + esc(label) +
      '</div><div class="a-stat__value">' + esc(String(value)) + '</div><div class="a-stat__hint">' + esc(hint) + "</div></div>";
  }

  function syncTabs() {
    tabsNav.querySelectorAll(".a-tab").forEach(function (btn) {
      btn.setAttribute("aria-selected", btn.dataset.tab === ui.tab ? "true" : "false");
    });
  }

  function originsCard(s) {
    var map = s.origins || {};
    var list = map[ui.range] || map.now || [];
    var max = list.length ? list[0].count : 0;
    var top = list.slice(0, 6);
    var other = list.slice(6).reduce(function (sum, o) { return sum + o.count; }, 0);
    var seg = '<div class="seg" role="group" aria-label="Time window">' +
      [["now", "Now"], ["day", "24 h"], ["week", "7 d"]].map(function (pair) {
        return '<button class="seg__btn" type="button" data-range="' + pair[0] + '" aria-pressed="' + (ui.range === pair[0] ? "true" : "false") + '">' + pair[1] + "</button>";
      }).join("") + "</div>";
    var rows = top.length ? top.map(function (o) {
      var pct = max ? Math.max(6, Math.round((o.count / max) * 100)) : 0;
      return '<button class="off-row" type="button" data-country="' + esc(o.code) + '">' +
        '<div class="off-row__top"><span><span class="off-row__code">' + esc(o.code) + "</span>" + esc(o.name) + '</span><span class="off-row__count">' + esc(String(o.count)) + "</span></div>" +
        '<div class="off-bar"><div class="off-bar__fill" style="width:' + pct + '%"></div></div></button>';
    }).join("") : '<p class="a-empty">No geolocated bans recorded in this window yet.</p>';
    if (other > 0) {
      var pctOther = max ? Math.max(6, Math.round((other / max) * 100)) : 0;
      rows += '<div class="off-row" style="cursor:default"><div class="off-row__top"><span>Other</span><span class="off-row__count">' + esc(String(other)) + "</span></div>" +
        '<div class="off-bar"><div class="off-bar__fill" style="width:' + pctOther + '%;opacity:0.45"></div></div></div>';
    }
    return '<section class="a-card"><div class="a-card__head"><h2 class="a-card__title">Attack origins</h2>' + seg + "</div>" +
      '<div class="origins-grid"><div class="wm-wrap" id="world-map">' + GateWorld.render(list, ui.country) +
      '<div class="wm-tip" id="wm-tip" hidden></div></div><div class="offenders"><p class="offenders__title">Top offenders</p>' + rows + "</div></div></section>";
  }

  function activeJailsStrip(s) {
    var items = s.jails.map(function (j) {
      var info = jailInfo(j.name);
      return '<span class="jails-strip__item"><strong>' + esc(info.title) + "</strong>" +
        '<span class="a-pill ' + (j.banned ? "a-pill--warning" : "a-pill--ok") + '">' + esc(j.banned + " now") + "</span>" +
        '<span class="a-hint" style="margin:0">' + esc(j.last24Hours + " in 24 h") + "</span></span>";
    }).join("");
    return '<section class="a-card"><div class="jails-strip"><div class="jails-strip__items">' + (items || '<span class="a-hint">No jails</span>') +
      '</div><button class="a-btn" type="button" data-goto-tab="bans">View all bans &rarr;</button></div></section>';
  }

  function detailRow(ip) {
    var d = ui.ipCache[ip];
    var meta;
    if (!d) {
      meta = '<span>Loading history&hellip;</span>';
    } else {
      var h = d.history || {};
      var origin = d.country ? (d.country + " " + (d.countryName || "")) : "Unknown";
      var seen = h.count30d ? (h.count30d + " ban" + (h.count30d === 1 ? "" : "s") + " in 30 d") : "First time seen";
      var jails = (h.jails && h.jails.length) ? h.jails.map(function (j) { return jailInfo(j).title; }).join(", ") : "";
      meta = '<span>Origin: <strong>' + esc(origin) + "</strong></span>" +
        '<span>History: <strong>' + esc(seen) + "</strong>" + (jails ? " (" + esc(jails) + ")" : "") + "</span>" +
        (h.firstSeen ? '<span>First seen: <strong>' + esc(when(h.firstSeen)) + "</strong></span>" : "");
    }
    var encoded = encodeURIComponent(ip);
    return '<tr class="ban-detail"><td colspan="4"><div class="detail-grid"><div class="detail-meta">' + meta + '</div>' +
      '<div class="detail-actions"><button class="a-btn" type="button" data-copy-ip="' + esc(ip) + '">Copy IP</button>' +
      '<a class="a-btn" href="https://www.abuseipdb.com/check/' + encoded + '" target="_blank" rel="noopener noreferrer">AbuseIPDB</a>' +
      '<a class="a-btn" href="https://www.shodan.io/host/' + encoded + '" target="_blank" rel="noopener noreferrer">Shodan</a></div></div></td></tr>';
  }

  function jailCard(jail) {
    var info = jailInfo(jail.name);
    var bans = ui.country ? jail.bans.filter(function (b) { return b.country === ui.country; }) : jail.bans;
    var titleHtml = esc(info.title) + (info.id ? '<span class="jail-id">' + esc(info.id) + "</span>" : "");
    var pillHtml = '<span class="a-pill ' + (jail.enabled ? (jail.banned ? "a-pill--warning" : "a-pill--ok") : "") + '">' +
      (jail.enabled ? esc(jail.banned + " banned now") : "Turned off") + "</span>";
    if (!bans.length && !ui.country) {
      return '<section class="a-card"><div class="jail-compact"><div><h2 class="a-card__title">' + titleHtml + "</h2>" +
        '<p class="jail-desc">' + esc((info.desc ? info.desc + " · " : "") + jail.lastHour + " in the last hour, " + jail.last24Hours + " in 24 hours") + "</p></div>" +
        pillHtml + "</div></section>";
    }
    if (!bans.length) return "";
    var head = '<div class="a-card__head"><div><h2 class="a-card__title">' + titleHtml + "</h2>" +
      (info.desc ? '<p class="jail-desc">' + esc(info.desc) + "</p>" : "") + "</div>" + pillHtml + "</div>";
    var rows = bans.map(function (b) {
      var origin = b.country ? '<span class="origin-code">' + esc(b.country) + "</span>" + esc(b.countryName || "") : '<span class="a-hint">&mdash;</span>';
      var expanded = ui.expandedIp === b.ip;
      return '<tr class="ban-row" data-ip="' + esc(b.ip) + '"><td class="ip">' + esc(b.ip) + "</td><td>" + origin + "</td><td>" +
        esc(when(b.bannedAt)) + "</td><td>" + (b.expiresAt ? esc(when(b.expiresAt)) : "Permanent") + "</td></tr>" +
        (expanded ? detailRow(b.ip) : "");
    }).join("");
    var body = '<div class="a-table-wrap"><table class="a-table"><thead><tr><th>Address</th><th>Origin</th><th>Banned</th><th>Until</th></tr></thead><tbody>' + rows + "</tbody></table></div>";
    if (!ui.country && jail.banned > jail.bans.length) body += '<p class="a-hint">Showing the newest ' + jail.bans.length + " of " + jail.banned + ".</p>";
    return '<section class="a-card">' + head + body + '<p class="a-hint">' + esc(jail.lastHour + " in the last hour, " + jail.last24Hours + " in 24 hours") + "</p></section>";
  }

  function bindInteractive() {
    var mapWrap = document.getElementById("world-map");
    var tip = document.getElementById("wm-tip");
    if (mapWrap && tip) {
      mapWrap.addEventListener("mousemove", function (e) {
        var el = e.target.closest(".wm-country");
        if (!el) { tip.hidden = true; return; }
        var count = Number(el.dataset.count || 0);
        var rect = mapWrap.getBoundingClientRect();
        tip.textContent = el.dataset.name + (count ? " · " + count + (count === 1 ? " ban" : " bans") : " · No bans");
        tip.style.left = (e.clientX - rect.left) + "px";
        tip.style.top = (e.clientY - rect.top) + "px";
        tip.hidden = false;
      });
      mapWrap.addEventListener("mouseleave", function () { tip.hidden = true; });
      mapWrap.addEventListener("click", function (e) {
        var el = e.target.closest(".wm-country");
        if (!el || !Number(el.dataset.count || 0)) return;
        ui.country = el.dataset.code;
        ui.tab = "bans";
        if (ui.lastState) render(ui.lastState);
      });
    }
    view.querySelectorAll("[data-range]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        ui.range = btn.dataset.range;
        if (ui.lastState) render(ui.lastState);
      });
    });
    view.querySelectorAll("[data-country]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        ui.country = btn.dataset.country;
        ui.tab = "bans";
        if (ui.lastState) render(ui.lastState);
      });
    });
    view.querySelectorAll("[data-goto-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        ui.tab = btn.dataset.gotoTab;
        if (ui.lastState) render(ui.lastState);
      });
    });
    view.querySelectorAll("[data-clear-country]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        ui.country = null;
        if (ui.lastState) render(ui.lastState);
      });
    });
    view.querySelectorAll(".ban-row").forEach(function (row) {
      row.addEventListener("click", function () {
        var ip = row.dataset.ip;
        ui.expandedIp = ui.expandedIp === ip ? null : ip;
        if (ui.lastState) render(ui.lastState);
        if (ui.expandedIp && !ui.ipCache[ip]) {
          fetch("api/ip?address=" + encodeURIComponent(ip), { headers: headers(), cache: "no-store" })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
              if (data) { ui.ipCache[ip] = data; if (ui.lastState) render(ui.lastState); }
            }).catch(function () {});
        }
      });
    });
    view.querySelectorAll("[data-copy-ip]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        if (navigator.clipboard) navigator.clipboard.writeText(btn.dataset.copyIp);
        btn.textContent = "Copied";
        setTimeout(function () { btn.textContent = "Copy IP"; }, 1200);
      });
    });
  }

  function render(s) {
    ui.lastState = s;
    if (s.status === "no_key" || s.status === "not_approved") {
      subtitle.textContent = "Needs approval";
      return waiting("Waiting for approval", "Gate Keeper reads bans through the security:read permission, and an administrator has not approved it yet.",
        ["Open Studio, then Admin, Apps, Permissions.", "Approve security:read for Gate Keeper.", "Reload this page."]);
    }
    if (s.status !== "ok") {
      tabsNav.hidden = true;
      subtitle.textContent = "No figures";
      pill("No figures", "warning");
      view.innerHTML = '<p class="a-note a-note--warning">' + esc(s.message || "The bans could not be read.") + "</p>";
      return;
    }
    if (!s.reported) {
      tabsNav.hidden = true;
      subtitle.textContent = "No figures yet";
      pill("No figures yet");
      view.innerHTML = '<p class="a-empty">The server has not reported fail2ban yet. This can take a few minutes after a Runner starts.</p>';
      return;
    }
    tabsNav.hidden = false;
    syncTabs();
    var t = s.totals;
    if (s.running === false) pill("Fail2ban is not running", "warning"); else pill(t.banned ? t.banned + " banned" : "No active bans", "ok");
    subtitle.textContent = "Updated " + when(s.fetchedAt);
    var html = '<div class="stack">';
    if (s.running === false) html += '<div class="a-banner a-banner--warning"><span class="a-banner__title">Fail2ban is not running on this server, so nothing is being banned.</span></div>';
    if (ui.tab === "overview") {
      html += '<section class="a-card"><div class="a-stats">' +
        stat("Banned now", t.banned, "addresses", t.banned ? "warning" : "ok") +
        stat("Last hour", t.lastHour, "new bans") +
        stat("Last 24 hours", t.last24Hours, "new bans") +
        stat("Countries", t.countries || 0, "origins") + "</div></section>";
      html += originsCard(s);
      html += activeJailsStrip(s);
    } else {
      if (ui.country) {
        html += '<div class="filter-bar"><span>Filtered by origin: <strong>' + esc(ui.country) + '</strong></span>' +
          '<button class="a-btn" type="button" data-clear-country>Show all</button></div>';
      }
      var cards = s.jails.map(jailCard).join("");
      html += cards || '<p class="a-empty">' + (ui.country ? "No active bans from " + esc(ui.country) + " right now." : "Fail2ban has no jails.") + "</p>";
    }
    view.innerHTML = html + "</div>";
    bindInteractive();
  }

  tabsNav.querySelectorAll(".a-tab").forEach(function (btn) {
    btn.addEventListener("click", function () {
      ui.tab = btn.dataset.tab;
      if (ui.lastState) render(ui.lastState);
    });
  });

  function load() {
    fetch("api/state", { headers: headers(), cache: "no-store" }).then(function (r) {
      if (r.status === 401) {
        return r.json().then(function (body) {
          sessionStorage.removeItem(KEY);
          askToken(headers().Authorization ? "That token was not accepted." : body.error);
        });
      }
      return r.json().then(render);
    }).catch(function () {
      subtitle.textContent = "Offline";
      view.innerHTML = '<p class="a-note a-note--warning">Gate Keeper could not be reached.</p>';
    });
  }

  load();
  setInterval(function () { if (!document.hidden) load(); }, 60000);
})();
