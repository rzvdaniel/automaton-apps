import json
import threading
import unittest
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
