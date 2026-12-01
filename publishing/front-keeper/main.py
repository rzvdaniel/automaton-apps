#!/usr/bin/env python3
"""Front Keeper: a branded page of the apps a server publishes.

  GET /                 the page
  GET /api/config       title, logo, intro, accent colour and the text readable on it (settings)
  GET /api/apps         the cards, read from the server's GET /api/public/marketplace/apps
  GET /health

Inside Automaton the platform decides who may open the page (public or Automaton sign-in), so the app has no login.
Outside Automaton it serves what it lists, which is already public, to anyone.
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import store

HERE = Path(__file__).parent
CACHE_SECONDS = 60
TAKE = 200


class App:
    def __init__(self, env=None, fetch=None, now=time.time):
        env = os.environ if env is None else env
        self.now = now
        self.title = (env.get("TITLE", "").strip() or store.DEFAULT_TITLE)[:80]
        self.intro = env.get("INTRO", "").strip()[:500]
        self.logo = store.safe_url(env.get("LOGO_URL", ""))
        self.accent = store.clean_accent(env.get("ACCENT_COLOR", ""))
        self.categories = store.parse_categories(env.get("CATEGORIES", ""))
        # Inside Automaton the server's own API address is provided; outside, API_BASE_URL says where to read.
        base = env.get("API_BASE_URL", "").strip() or env.get("AUTOMATON_API_URL", "").strip()
        self.base = store.safe_url(base).rstrip("/")
        self.fetch = fetch or self.fetch_http
        self.lock = threading.Lock()
        self.refresh = threading.Lock()  # one reader of the server at a time
        self.cached: tuple[float, list[dict]] | None = None

    def config(self) -> dict:
        return {"title": self.title, "intro": self.intro, "logo": self.logo, "accent": self.accent,
                "accentText": store.accent_text(self.accent)}

    @staticmethod
    def fetch_http(url: str):
        request = Request(url, headers={"User-Agent": "automaton-front-keeper", "Accept": "application/json"})
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read(8_000_000))

    def apps(self) -> list[dict]:
        """The cards; a fresh read at most once a minute, the last good list if the server cannot be reached."""
        with self.lock:
            if self.cached and self.now() - self.cached[0] < CACHE_SECONDS:
                return self.cached[1]
        if not self.base:
            raise LookupError("API_BASE_URL is not set")
        with self.refresh:
            with self.lock:
                if self.cached and self.now() - self.cached[0] < CACHE_SECONDS:
                    return self.cached[1]
            return self.reload()

    def reload(self) -> list[dict]:
        try:
            rows = self.fetch(f"{self.base}/api/public/marketplace/apps?take={TAKE}")
        except (URLError, OSError, ValueError):
            with self.lock:
                if self.cached:
                    return self.cached[1]
            raise
        cards = store.build_listing(self.base, rows, self.categories)
        with self.lock:
            self.cached = (self.now(), cards)
        return cards


SECURITY_HEADERS = (
    ("Content-Security-Policy", "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
     "frame-ancestors 'none'; object-src 'none'; base-uri 'self'"),
    ("X-Frame-Options", "DENY"),
    ("Strict-Transport-Security", "max-age=31536000; includeSubDomains"),
)


def make_handler(app: App, page: bytes):
    class Handler(BaseHTTPRequestHandler):
        server_version = "front-keeper"

        def reply(self, code, body=b"", kind="application/json", cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in SECURITY_HEADERS:
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/health":
                self.reply(200, b"ok", "text/plain")
            elif path == "/":
                self.reply(200, page, "text/html; charset=utf-8")
            elif path in ("/ui/app.css", "/ui/app.js", "/front-keeper.css", "/front-keeper.js"):
                kind = "text/css" if path.endswith(".css") else "text/javascript"
                self.reply(200, (HERE / path.lstrip("/")).read_bytes(), kind, "no-cache")
            elif path == "/api/config":
                self.reply(200, json.dumps(app.config()).encode())
            elif path == "/api/apps":
                try:
                    self.reply(200, json.dumps(app.apps()).encode())
                except LookupError as error:
                    self.reply(503, json.dumps({"error": str(error)}).encode())
                except (URLError, OSError, ValueError):
                    self.reply(502, json.dumps({"error": "The server's listing could not be read"}).encode())
            else:
                self.reply(404, b"not found", "text/plain")

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    return Handler


def main():
    app = App()
    page = (HERE / "index.html").read_bytes()
    port = int(os.environ.get("AUTOMATON_PORT") or os.environ.get("PORT") or 8080)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(app, page)).serve_forever()


if __name__ == "__main__":
    main()
