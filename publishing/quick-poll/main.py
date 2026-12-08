import json
import os
import re
import secrets
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from store import PollStore, default_db_path

BASE_DIR = Path(__file__).resolve().parent
STATIC_FILES = {
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
SLUG_RE = re.compile(r"^[a-z0-9]{4,16}$")
VOTER_COOKIE = "qp_voter"
MAX_BODY_BYTES = 16 * 1024

STORE = PollStore(default_db_path())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _voter_id(self) -> tuple[str, bool]:
        raw = self.headers.get("Cookie", "")
        jar = cookies.SimpleCookie()
        try:
            jar.load(raw)
        except cookies.CookieError:
            pass
        morsel = jar.get(VOTER_COOKIE)
        if morsel and 8 <= len(morsel.value) <= 64 and re.match(r"^[A-Za-z0-9_-]+$", morsel.value):
            return morsel.value, False
        return secrets.token_urlsafe(18), True

    def _send_json(self, status: int, payload: dict, set_voter: str | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if set_voter:
            self.send_header(
                "Set-Cookie",
                f"{VOTER_COOKIE}={set_voter}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000",
            )
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, filename: str, content_type: str) -> None:
        path = BASE_DIR / filename
        if not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > MAX_BODY_BYTES:
            raise ValueError("Invalid request body size.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON object expected.")
        return data

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return

        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            self._send_file(filename, content_type)
            return

        if path.startswith("/api/polls/"):
            slug = path[len("/api/polls/") :].strip("/")
            if not SLUG_RE.match(slug):
                self._send_json(404, {"error": "Poll not found."})
                return
            voter_id, is_new = self._voter_id()
            poll = STORE.get_poll(slug, voter_id=voter_id)
            if poll is None:
                self._send_json(404, {"error": "Poll not found."})
                return
            self._send_json(200, poll, set_voter=voter_id if is_new else None)
            return

        if path == "/" or path.startswith("/p/"):
            self._send_file("index.html", "text/html; charset=utf-8")
            return

        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path == "/api/polls":
            try:
                body = self._read_json()
                poll = STORE.create_poll(
                    question=body.get("question", ""),
                    options=body.get("options", []),
                    allow_multiple=bool(body.get("allowMultiple", False)),
                )
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(201, poll)
            return

        if path.startswith("/api/polls/") and path.endswith("/vote"):
            slug = path[len("/api/polls/") : -len("/vote")].strip("/")
            if not SLUG_RE.match(slug):
                self._send_json(404, {"error": "Poll not found."})
                return
            voter_id, is_new = self._voter_id()
            try:
                body = self._read_json()
                raw_ids = body.get("optionIds")
                if not isinstance(raw_ids, list):
                    raise ValueError("optionIds must be a list.")
                poll = STORE.vote(slug, raw_ids, voter_id)
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            except PermissionError as exc:
                self._send_json(409, {"error": str(exc)})
                return
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, poll, set_voter=voter_id if is_new else None)
            return

        self.send_error(404)


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Quick Poll listening on :{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
