#!/usr/bin/env python3
"""Shelf Keeper: a page of the apps people can install from chosen catalogs.

  GET /                 the page
  GET /api/config       title, intro and accent colour (settings)
  GET /api/apps         the merged cards of every configured catalog.json (read live)
  GET /api/readme?key=  the README of one listed app
  GET /health

Inside Automaton the platform decides who may open the page (public or Automaton sign-in), so the app has no login.
It reads only public GitHub files named by the settings and listed catalogs, and installs nothing.
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import store

HERE = Path(__file__).parent
CACHE_SECONDS = 300
README_LIMIT = 200_000


class App:
    def __init__(self, env=None, fetch=None, now=time.time):
        env = os.environ if env is None else env
        self.now = now
        self.title = (env.get("TITLE", "").strip() or store.DEFAULT_TITLE)[:80]
        self.intro = env.get("INTRO", "").strip()[:500]
        self.accent = store.clean_accent(env.get("ACCENT_COLOR", ""))
        self.sources = store.parse_sources(env.get("CATALOGS", ""))
        self.fetch = fetch or self.fetch_http
        self.lock = threading.Lock()
        self.refresh = threading.Lock()
        self.cached: tuple[float, list[dict]] | None = None
        self.readmes: dict[str, tuple[float, str]] = {}

    def config(self) -> dict:
        return {"title": self.title, "intro": self.intro, "accent": self.accent}

    @staticmethod
    def fetch_http(url: str, limit: int = 8_000_000) -> bytes:
        request = Request(url, headers={"User-Agent": "automaton-shelf-keeper"})
        with urlopen(request, timeout=15) as response:
            return response.read(limit)

    def fresh(self):
        if self.cached and self.now() - self.cached[0] < CACHE_SECONDS:
            return self.cached[1]
        return None

    def apps(self) -> list[dict]:
        """Cards from every catalog; a catalog that cannot be read is skipped, the last good list is kept if all fail."""
        with self.lock:
            hit = self.fresh()
        if hit is not None:
            return hit
        with self.refresh:
            with self.lock:
                hit = self.fresh()
            if hit is not None:
                return hit
            lists, failed = [], 0
            for repo, ref in self.sources:
                try:
                    lists.append(store.parse_catalog(repo, json.loads(self.fetch(store.catalog_url(repo, ref)))))
                except (URLError, OSError, ValueError):
                    failed += 1
            with self.lock:
                if failed == len(self.sources):
                    if self.cached:
                        return self.cached[1]
                    raise OSError("no catalog could be read")
                cards = store.merge(lists)
                self.cached = (self.now(), cards)
                return cards

    def readme(self, key: str) -> str:
        card = next((c for c in self.apps() if c["key"] == key), None)
        url = store.readme_url(card) if card else ""
        if not url:
            raise LookupError("no such app")
        with self.lock:
            hit = self.readmes.get(url)
            if hit and self.now() - hit[0] < CACHE_SECONDS:
                return hit[1]
        try:
            text = self.fetch(url, README_LIMIT).decode("utf-8", "replace")
        except (URLError, OSError):
            text = ""
        with self.lock:
            self.readmes[url] = (self.now(), text)
        return text


def make_handler(app: App, page: bytes):
    class Handler(BaseHTTPRequestHandler):
        server_version = "shelf-keeper"

        def reply(self, code, body=b"", kind="application/json", cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            parts = urlsplit(self.path)
            path = parts.path
            if path == "/health":
                self.reply(200, b"ok", "text/plain")
            elif path == "/":
                self.reply(200, page, "text/html; charset=utf-8")
            elif path in ("/ui/app.css", "/ui/app.js", "/shelf-keeper.css", "/shelf-keeper.js"):
                kind = "text/css" if path.endswith(".css") else "text/javascript"
                self.reply(200, (HERE / path.lstrip("/")).read_bytes(), kind, "no-cache")
            elif path == "/api/config":
                self.reply(200, json.dumps(app.config()).encode())
            elif path in ("/api/apps", "/api/readme"):
                try:
                    if path == "/api/apps":
                        self.reply(200, json.dumps(app.apps()).encode())
                    else:
                        key = parse_qs(parts.query).get("key", [""])[0]
                        self.reply(200, json.dumps({"text": app.readme(key)}).encode())
                except LookupError as error:
                    self.reply(404, json.dumps({"error": str(error)}).encode())
                except (URLError, OSError, ValueError):
                    self.reply(502, json.dumps({"error": "The catalogs could not be read"}).encode())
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
