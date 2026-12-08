import json
import shutil
import subprocess
import unittest

DRIVER = r"""
const fs = require('fs'), vm = require('vm');
const body = JSON.parse(process.argv[1]);
const els = {};
const el = id => els[id] || (els[id] = { id, innerHTML: '', style: {}, setAttribute() {}, addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; } });
const noop = () => {};
const ctx = {
  console, setTimeout: noop, setInterval: noop, Date, Number, String, JSON,
  CustomEvent: function () {},
  location: { hash: '' },
  navigator: {},
  fetch: url => Promise.resolve({ json: () => Promise.resolve(url.indexOf('api/state') === 0 ? body : { status: 'ok', data: [] }) }),
  document: { getElementById: el, addEventListener: noop, querySelector: () => el('q'), querySelectorAll: () => [], dispatchEvent: noop, documentElement: { setAttribute: noop } },
};
ctx.window = ctx;
ctx.addEventListener = noop;
ctx.scrollTo = noop;
ctx.AutomatonUI = { escapeHtml: t => t, bindThemeToggle: noop, formatBytes: n => n + ' B', relativeTime: () => '' };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('backup.js', 'utf8'), ctx);
setTimeout(() => { process.stdout.write(els.card.innerHTML); process.exit(0); }, 50);
"""


def render(verification):
    body = {"status": "ok", "administrator": True, "checkin": None, "offsite": {"state": "up_to_date", "at": "2026-12-05T03:00:00+00:00", "message": ""},
            "verification": verification,
            "data": {"count": 1, "lastSuccessAt": "2026-12-05T03:00:00+00:00", "newest": {"sizeBytes": 10}, "settings": None, "warnings": [], "safetyCount": 0}}
    done = subprocess.run(["node", "-e", DRIVER, json.dumps(body)], capture_output=True, text=True, timeout=30)
    return done.stdout


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class VerificationPageTests(unittest.TestCase):
    def test_verified_copy_says_so_and_what_it_does_not_prove(self):
        html = render({"at": "2026-12-05T03:10:00+00:00", "backup": "x", "result": "verified", "message": ""})
        self.assertIn("Off-site copy verified", html)
        self.assertIn("not that it decrypts or restores", html)
        self.assertNotIn("missing or different", html)

    def test_failed_check_says_missing_or_different(self):
        for result in ("missing", "different"):
            html = render({"at": "2026-12-05T03:10:00+00:00", "backup": "x", "result": result, "message": "m"})
            self.assertIn("Off-site copy is missing or different", html)
            self.assertIn("a-stat--warning", html)

    def test_no_result_yet(self):
        self.assertIn("Not checked yet", render(None))
