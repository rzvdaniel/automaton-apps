import json
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import backup
import main


class NonAdministratorTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), main.make_handler(backup.Settings()))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, role):
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", headers={"X-Automaton-Viewer-Role": role})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_restore_list_is_403_for_everyone_but_administrators(self):
        for role in ("member", "viewer", ""):
            self.assertEqual(self.get("/api/copies", role)[0], 403)

    def test_page_has_the_restore_steps_view_with_copy_buttons(self):
        with open("backup.js") as handle:
            script = handle.read()
        self.assertIn("Full restore steps", script)
        self.assertIn("data-copy-text", script)
        self.assertIn("execCommand('copy')", script)
        self.assertIn("Copied to clipboard", script)
        self.assertIn(r"sudo bash /opt/automaton-server/restore.sh ' + copy.name.replace(/\.tar\.age$/, '')", script)

    def post(self, path, role, body, token="tok", header="1"):
        headers = {"X-Automaton-Viewer-Role": role, "X-Offsite-Backup": header, "Content-Type": "application/json"}
        if token:
            headers["X-Automaton-Viewer-Token"] = token
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", data=json.dumps(body).encode(), headers=headers)
        try:
            with urllib.request.urlopen(request) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def test_settings_change_is_refused_for_everyone_but_administrators(self):
        with mock.patch.object(backup, "call") as call:
            for role in ("member", "viewer", ""):
                self.assertEqual(self.post("/api/settings", role, {"keep": 14, "time": "03:00"}), 403)
            self.assertEqual(self.post("/api/settings", "administrator", {"keep": 14, "time": "03:00"}, token=None), 403)
            self.assertEqual(self.post("/api/settings", "administrator", {"keep": 14, "time": "03:00"}, header=""), 404)
            call.assert_not_called()

    def test_settings_change_carries_the_viewers_sign_in(self):
        with mock.patch.object(backup, "call", return_value=("ok", {}, None)) as call:
            self.assertEqual(self.post("/api/settings", "administrator", {"keep": 14, "time": "03:00"}), 200)
            self.assertEqual(call.call_args.args[1:4], ("PUT", "/api/Install/backups/settings", "tok"))

    def test_settings_are_only_in_the_state_for_administrators(self):
        data = {"settings": {"keep": 7}, "count": 1}
        with mock.patch.object(backup, "backups", return_value=("ok", data, None)):
            self.assertIsNone(self.get("/api/state", "member")[1]["data"]["settings"])
            self.assertEqual(self.get("/api/state", "administrator")[1]["data"]["settings"], {"keep": 7})

    def test_warnings_and_the_offsite_state_are_only_for_administrators(self):
        data = {"settings": None, "count": 1, "newest": {"name": "automaton-20261205T030000Z", "createdAt": "2026-12-05T03:00:00+00:00"},
                "warnings": [{"app": "Blog", "message": "skipped"}]}
        with mock.patch.object(backup, "backups", return_value=("ok", data, None)):
            member = self.get("/api/state", "member")[1]
            admin = self.get("/api/state", "administrator")[1]
        self.assertEqual((member["data"]["warnings"], member["offsite"]), ([], None))
        self.assertEqual(admin["data"]["warnings"], [{"app": "Blog", "message": "skipped"}])
        self.assertIn(admin["offsite"]["state"], ("unknown", "behind", "waiting"))

    def test_page_has_three_tabs_and_the_footer(self):
        with open("index.html") as handle:
            page = handle.read()
        for tab in ("Overview", "Backups", "Restore one app"):
            self.assertIn(">" + tab + "</button>", page)
        self.assertIn("Built with Automaton", page)
        self.assertIn("tree/main/maintenance/offsite-backup", page)

    def test_app_restore_is_refused_for_everyone_but_system_administrators(self):
        body = {"backup": "automaton-20261205T030512Z", "app": "11111111-1111-4111-8111-111111111111"}
        with mock.patch.object(backup, "call") as call:
            for role in ("member", "viewer", ""):
                self.assertEqual(self.get("/api/restore", role)[0], 403)
                self.assertEqual(self.post("/api/restore", role, body), 403)
            self.assertEqual(self.post("/api/restore", "administrator", body, token=None), 403)
            self.assertEqual(self.post("/api/restore", "administrator", body, header=""), 404)
            call.assert_not_called()

    def test_app_restore_carries_the_viewers_sign_in(self):
        body = {"backup": "automaton-20261205T030512Z", "app": "pdf-summarizer"}
        with mock.patch.object(backup, "call", return_value=("ok", {}, None)) as call:
            self.assertEqual(self.post("/api/restore", "administrator", body), 200)
            self.assertEqual(call.call_args.args[1:4], ("POST", "/api/Install/backups/restore-app", "tok"))
            self.assertEqual(call.call_args.kwargs["body"], body)

    def test_a_server_refusal_stays_a_403(self):
        body = {"backup": "automaton-20261205T030512Z", "app": "pdf-summarizer"}
        with mock.patch.object(backup, "call", return_value=("forbidden", None, "no")):
            self.assertEqual(self.post("/api/restore", "administrator", body), 403)
