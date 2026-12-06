#!/usr/bin/env python3
"""Backup Warden page: shows the newest server backup, lists the off-site copies with their restore commands and lets an administrator start a backup now.
The upload itself is the `upload` Action, which runs every 15 minutes and sends any new copy to your bucket."""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import backup
import offsite

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/backup.js": ("backup.js", "text/javascript; charset=utf-8"),
    "/restore.js": ("restore.js", "text/javascript; charset=utf-8"),
    "/ui/app.css": (os.path.join("ui", "app.css"), "text/css; charset=utf-8"),
    "/ui/app.js": (os.path.join("ui", "app.js"), "text/javascript; charset=utf-8"),
}
CODES = {"ok": 200, "invalid": 400, "forbidden": 403, "not_found": 404, "conflict": 409, "unavailable": 503, "no_key": 403, "not_configured": 404}


def make_handler(settings: backup.Settings):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OffsiteBackup"

        def log_message(self, format, *args):
            pass

        def send_body(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status: int, payload: dict) -> None:
            self.send_body(status, json.dumps(payload).encode(), "application/json")

        def reply(self, result) -> None:
            status, data, message = result
            self.json(CODES.get(status, 502), {"status": status, "message": message, "data": data})

        def administrator(self) -> bool:
            return self.headers.get("X-Automaton-Viewer-Role") == "administrator"

        def read_body(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if 0 < length <= 4096 else None
            except ValueError:
                body = None
            return body if isinstance(body, dict) else {}

        def do_POST(self):  # noqa: N802
            # A page of this app sets this header; a form on another site cannot.
            path = urlsplit(self.path).path
            if path not in ("/api/backup", "/api/settings", "/api/restore") or self.headers.get("X-Offsite-Backup") != "1":
                return self.json(404, {"error": "Not found"})
            token = self.headers.get("X-Automaton-Viewer-Token")
            if path == "/api/backup":
                return self.reply(backup.run_backup(settings, token))
            body = self.read_body()
            if not self.administrator():
                return self.json(403, {"status": "forbidden", "message": "Only a system administrator can do this.", "data": None})
            if path == "/api/restore":
                return self.reply(backup.restore_app(settings, token, body.get("backup"), body.get("app")))
            self.reply(backup.save_settings(settings, token, body.get("keep"), body.get("time")))

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/health":
                return self.send_body(200, b"ok", "text/plain")
            if path == "/api/copies":
                # The names and restore commands are for administrators only.
                if not self.administrator():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can see the restore list.", "data": None})
                return self.reply(offsite.list_copies(offsite.Config()))
            if path == "/api/restore":
                # App names and what each backup holds are for administrators only.
                if not self.administrator():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can restore an app.", "data": None})
                return self.reply(backup.restorable(settings))
            if path == "/api/state":
                status, data, message = backup.backups(settings)
                administrator = self.administrator()
                if data and not administrator:
                    data = {**data, "settings": None, "warnings": []}
                checkin, state, verification = None, None, None
                if administrator:
                    config = offsite.Config()
                    checkin = offsite.last_checkin(config)
                    verification = offsite.last_verification(config)
                    if data:
                        listed_status, copies, _ = offsite.list_copies(config)
                        state = offsite.offsite_state(data.get("newest"), copies if listed_status == "ok" else None, checkin)
                return self.json(CODES.get(status, 502), {"status": status, "message": message, "data": data, "administrator": administrator, "checkin": checkin, "offsite": state, "verification": verification})
            entry = STATIC.get(path)
            if not entry:
                return self.json(404, {"error": "Not found"})
            try:
                with open(os.path.join(HERE, entry[0]), "rb") as handle:
                    return self.send_body(200, handle.read(), entry[1])
            except OSError:
                return self.json(404, {"error": "Not found"})

    return Handler


def main() -> int:
    port = int(os.environ.get("AUTOMATON_PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(backup.Settings())).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
