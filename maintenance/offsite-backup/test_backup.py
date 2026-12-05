import io
import json
import os
import unittest
from unittest import mock
from urllib.error import HTTPError

import backup


class Opener:
    def __init__(self, status=200, body=b"{}"):
        self.status, self.body, self.requests = status, body, []

    def open(self, request, timeout=0):
        self.requests.append(request)
        if self.status >= 400:
            raise HTTPError(request.full_url, self.status, "x", {}, io.BytesIO(self.body))
        return io.BytesIO(self.body)


SETTINGS = backup.Settings({"AUTOMATON_API_URL": "https://api.example.test/", "APP_AUTOMATON_API_KEY": "key"})


class BackupTests(unittest.TestCase):
    def test_run_needs_a_viewer_token_and_makes_no_call_without_one(self):
        opener = Opener()
        self.assertEqual(backup.run_backup(SETTINGS, None, opener=opener)[0], "forbidden")
        self.assertEqual(opener.requests, [])

    def test_run_posts_the_fixed_path_with_the_viewer_token(self):
        opener = Opener(200, b'{"requested":true}')
        status, data, _ = backup.run_backup(SETTINGS, "tok", opener=opener)
        request = opener.requests[0]
        self.assertEqual((status, request.get_method(), request.full_url), ("ok", "POST", "https://api.example.test/api/Install/backups/run"))
        self.assertEqual(request.get_header("X-automaton-viewer-token"), "tok")

    def test_server_refusals_become_plain_statuses(self):
        for code, status in ((403, "forbidden"), (409, "conflict"), (503, "unavailable")):
            self.assertEqual(backup.run_backup(SETTINGS, "tok", opener=Opener(code, b'{"error":"x"}'))[0], status)
        self.assertEqual(backup.run_backup(SETTINGS, "tok", opener=Opener(500))[0], "error")

    def test_forbidden_never_echoes_server_text_and_missing_setup_is_named(self):
        self.assertIn("system administrator", backup.run_backup(SETTINGS, "tok", opener=Opener(403, b'{"error":"secret"}'))[2])
        self.assertEqual(backup.run_backup(backup.Settings({}), "tok")[0], "not_configured")
        self.assertEqual(backup.run_backup(backup.Settings({"AUTOMATON_API_URL": "https://a.test"}), "tok")[0], "no_key")

    def test_backups_reduces_to_the_newest_copy(self):
        body = json.dumps({"lastSuccessAt": "2026-11-14T03:00:00Z", "lastError": None, "backups": [
            {"name": "a", "createdAt": "2026-11-13T03:00:00Z", "sizeBytes": 1}, {"name": "b", "createdAt": "2026-11-14T03:00:00Z", "sizeBytes": 2}]}).encode()
        status, data, _ = backup.backups(SETTINGS, opener=Opener(200, body))
        self.assertEqual((status, data["count"], data["newest"]["name"]), ("ok", 2, "b"))

    def test_safety_backups_are_not_counted_as_nightly(self):
        body = json.dumps({"keep": 7, "nightlyTime": "03:00", "backups": [
            {"name": "automaton-20261205T030000Z", "createdAt": "2026-12-05T03:00:00Z", "sizeBytes": 1},
            {"name": "automaton-safety-20261205T165500Z", "createdAt": "2026-12-05T16:55:00Z", "sizeBytes": 1}]}).encode()
        data = backup.backups(SETTINGS, opener=Opener(200, body))[1]
        self.assertEqual((data["count"], data["safetyCount"], data["settings"]["count"], data["newest"]["name"]), (1, 1, 1, "automaton-20261205T030000Z"))

    def test_page_scripts_use_one_date_form(self):
        folder = os.path.dirname(os.path.abspath(__file__))
        for name in ("backup.js", "restore.js"):
            with open(os.path.join(folder, name)) as source:
                self.assertNotIn(".replace('T', ' ')", source.read())

    def test_settings_are_put_with_the_viewer_token(self):
        opener = Opener(202, b'{"requested":true}')
        self.assertEqual(backup.save_settings(SETTINGS, "tok", 14, "01:30", opener=opener)[0], "ok")
        request = opener.requests[0]
        self.assertEqual((request.get_method(), request.full_url), ("PUT", "https://api.example.test/api/Install/backups/settings"))
        self.assertEqual(request.get_header("X-automaton-viewer-token"), "tok")
        self.assertEqual(json.loads(request.data), {"keep": 14, "time": "01:30"})

    def test_bad_settings_or_no_token_never_reach_the_server(self):
        opener = Opener()
        for keep, time in ((2, "03:00"), (366, "03:00"), (True, "03:00"), ("14", "03:00"), (14, "24:00"), (14, None)):
            self.assertEqual(backup.save_settings(SETTINGS, "tok", keep, time, opener=opener)[0], "invalid")
        self.assertEqual(backup.save_settings(SETTINGS, None, 14, "03:00", opener=opener)[0], "forbidden")
        self.assertEqual(opener.requests, [])

    def test_a_server_without_the_settings_request_gets_no_settings(self):
        old = {"keep": 7, "backups": [{"name": "a", "sizeBytes": 1}]}
        self.assertIsNone(backup.backups(SETTINGS, opener=Opener(200, json.dumps(old).encode()))[1]["settings"])
        new = {**old, "nightlyTime": "03:00", "backups": [{"name": "a", "sizeBytes": 1, "archiveSizeBytes": 2}]}
        found = backup.backups(SETTINGS, opener=Opener(200, json.dumps(new).encode()))[1]["settings"]
        self.assertEqual((found["keep"], found["time"], found["count"], found["usedBytes"]), (7, "03:00", 1, 3))

    def test_bad_restore_requests_never_reach_the_server(self):
        opener = Opener()
        for name, app in (("automaton-20261205T030512Z.tar.age", "a"), ("../x", "a"), ("automaton-20261205T030512Z", "../a"), ("automaton-20261205T030512Z", None)):
            self.assertEqual(backup.restore_app(SETTINGS, "tok", name, app, opener=opener)[0], "invalid")
        self.assertEqual(backup.restore_app(SETTINGS, None, "automaton-20261205T030512Z", "a", opener=opener)[0], "forbidden")
        self.assertEqual(opener.requests, [])

    def test_restorable_lists_server_backups_with_app_names_and_nothing_on_older_servers(self):
        data = {"appRestore": None, "backups": [{"name": "automaton-20261205T030512Z", "apps": [{"id": "x1", "sizeBytes": 5}, {"id": "gone"}]}]}
        answers = {"/api/Install/backups": data, "/api/apps/status": [{"id": "x1", "name": "Quick Poll"}]}
        with mock.patch.object(backup, "call", side_effect=lambda s, m, path, *a, **k: ("ok", answers[path], None)):
            found = backup.restorable(SETTINGS)[1]
        self.assertEqual([a["name"] for a in found["backups"][0]["apps"]], ["gone", "Quick Poll"])
        self.assertIsNone(backup.restorable(SETTINGS, opener=Opener(200, b'{"backups": []}'))[1])


if __name__ == "__main__":
    unittest.main()


class WarningsTests(unittest.TestCase):
    def read(self, extra):
        opener = Opener(200, json.dumps({"backups": [{"name": "automaton-20261205T030000Z", "createdAt": "2026-12-05T03:00:00Z"}], **extra}).encode())
        return backup.backups(SETTINGS, opener=opener)[1]

    def test_warnings_name_the_app(self):
        data = self.read({"warnings": [{"app": "Blog", "message": "its data could not be read"}, "plain text", 5]})
        self.assertEqual(data["warnings"], [{"app": "Blog", "message": "its data could not be read"}, {"app": "", "message": "plain text"}])

    def test_no_warnings_when_the_status_has_none(self):
        self.assertEqual(self.read({})["warnings"], [])
        self.assertEqual(self.read({"warnings": None})["warnings"], [])
