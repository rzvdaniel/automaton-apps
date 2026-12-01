import urllib.error, json, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import main, store

ROWS = [
    {"id": "b", "name": "Beta", "summary": "Second app", "category": "Tools", "publicUrl": "https://beta.example.com", "canLaunch": True,
     "thumbnailUrl": "/assets/b.png", "creatorDisplayName": "Bob", "creatorPublicUsername": "bob",
     "tags": "wallpaper, desktop", "publishedAt": "2026-11-14T00:00:00Z", "updatedAt": "2026-11-26T00:00:00Z",
     "readme": "SHOULD NOT APPEAR", "docs": {"url": "https://example.com/docs"},
     "screenshots": [{"id": "1", "imageUrl": "/s/2.png", "sortOrder": 2}, {"id": "2", "imageUrl": "/s/1.png", "sortOrder": 1}]},
    {"id": "a", "name": "Alpha", "summary": "First app", "category": "Games", "publicUrl": "javascript:alert(1)", "canLaunch": True, "screenshots": [],
     "creatorPublicUsername": "alice", "tags": ""},
    {"id": "c", "name": "Gamma <b>", "summary": "", "category": "tools", "canLaunch": False, "screenshots": []},
    {"name": "no id"},
]
ENV = {"API_BASE_URL": "https://api.example.com/", "TITLE": "Acme apps", "ACCENT_COLOR": "#ff0000", "LOGO_URL": "https://x/logo.png"}


class Listing(unittest.TestCase):
    def test_render_sorted_and_safe(self):
        cards = store.build_listing("https://api.example.com", ROWS, [])
        self.assertEqual([c["name"] for c in cards], ["Alpha", "Beta", "Gamma <b>"])
        beta = cards[1]
        self.assertEqual(beta["icon"], "https://api.example.com/assets/b.png")
        self.assertEqual([s["url"] for s in beta["screenshots"]], ["https://api.example.com/s/1.png", "https://api.example.com/s/2.png"])
        self.assertEqual(cards[0]["openUrl"], "")  # javascript: refused
        self.assertEqual(cards[2]["openUrl"], "")  # cannot launch

    def test_creator_tags_and_dates(self):
        cards = store.build_listing("https://api.example.com", ROWS, [])
        beta = [c for c in cards if c["id"] == "b"][0]
        self.assertEqual(beta["creator"], "Bob")
        self.assertEqual(beta["tags"], ["wallpaper", "desktop"])
        self.assertEqual(beta["publishedAt"], "2026-11-14T00:00:00Z")
        self.assertEqual(beta["updatedAt"], "2026-11-26T00:00:00Z")
        alpha = [c for c in cards if c["id"] == "a"][0]
        self.assertEqual(alpha["creator"], "alice")  # username when no display name
        self.assertEqual(alpha["tags"], [])
        gamma = [c for c in cards if c["id"] == "c"][0]
        self.assertEqual(gamma["creator"], "")

    def test_readme_and_docs_never_reach_cards(self):
        cards = store.build_listing("https://api.example.com", ROWS, [])
        beta = [c for c in cards if c["id"] == "b"][0]
        self.assertNotIn("readme", beta)
        self.assertNotIn("docs", beta)
        self.assertNotIn("documentation", beta)
        self.assertEqual(set(beta), {"id", "name", "summary", "description", "category", "creator", "tags",
                                     "icon", "openUrl", "screenshots", "publishedAt", "updatedAt"})

    def test_category_filter(self):
        cards = store.build_listing("https://a", ROWS, ["Tools"])
        self.assertEqual([c["id"] for c in cards], ["b", "c"])

    def test_not_a_list(self):
        self.assertEqual(store.build_listing("https://a", {"error": 1}, []), [])

    def test_settings_validation(self):
        self.assertEqual(store.clean_accent("red; x"), store.DEFAULT_ACCENT)
        self.assertEqual(store.clean_accent("#abc"), "#abc")
        self.assertEqual(store.safe_url("data:text/html,x"), "")
        self.assertEqual(store.safe_url("//evil.com"), "")

    def test_accent_text_contrast(self):
        self.assertEqual(store.accent_text("#f26a1b"), "#17181c")  # ink on signal orange
        self.assertEqual(store.accent_text("#0f766e"), "#ffffff")  # white on the default teal
        self.assertEqual(store.accent_text("#ff0000"), "#17181c")
        self.assertEqual(store.accent_text("#ffffff"), "#17181c")
        self.assertEqual(store.accent_text("#000000"), "#ffffff")
        self.assertEqual(store.accent_text("red; x"), "#ffffff")  # invalid input stays readable


class Server(unittest.TestCase):
    def setUp(self):
        self.calls = []
        def fetch(url):
            self.calls.append(url)
            return ROWS
        self.app = main.App(ENV, fetch=fetch)
        page = (Path(main.HERE / "index.html")).read_bytes()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), main.make_handler(self.app, page))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def tearDown(self):
        self.srv.shutdown()

    def get(self, path):
        return json.load(urllib.request.urlopen(self.url + path))

    def test_config_and_apps(self):
        self.assertEqual(self.get("/api/config"), {"title": "Acme apps", "intro": "", "logo": "https://x/logo.png",
                                                   "accent": "#ff0000", "accentText": "#17181c"})
        self.assertEqual(len(self.get("/api/apps")), 3)
        self.get("/api/apps")
        self.assertEqual(self.calls, ["https://api.example.com/api/public/marketplace/apps?take=200"])  # cached

    def test_security_headers_on_every_response(self):
        for path in ("/", "/front-keeper.js", "/api/apps", "/missing"):
            try:
                r = urllib.request.urlopen(self.url + path)
            except urllib.error.HTTPError as e:
                r = e
            h = r.headers
            self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"], path)
            self.assertEqual(h["X-Frame-Options"], "DENY", path)
            self.assertIn("max-age=31536000", h["Strict-Transport-Security"], path)

    def test_page_and_health(self):
        self.assertIn(b"front-keeper.js", urllib.request.urlopen(self.url + "/").read())
        self.assertEqual(urllib.request.urlopen(self.url + "/health").read(), b"ok")

    def test_unset_base_is_503(self):
        self.app.base = ""
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/api/apps")
        self.assertEqual(cm.exception.code, 503)

    def test_stale_list_kept_when_server_down(self):
        self.get("/api/apps")
        self.app.cached = (0, self.app.cached[1])
        def down(url): raise OSError("down")
        self.app.fetch = down
        self.assertEqual(len(self.get("/api/apps")), 3)

    def test_page_script_has_search_filter_detail(self):
        js = (main.HERE / "front-keeper.js").read_text()
        for needle in ("type=\"search\"", "Search apps or creators", "data-cat", "aria-haspopup", "#/app/",
                       "a.openUrl", "escapeHtml", "Show more", "?show=", "Open to use", "Made by",
                       "a.summary", "a.description"):
            self.assertIn(needle, js)

    def test_app_page_renders_no_readme_or_docs(self):
        sources = {name: (main.HERE / name).read_text()
                   for name in ("main.py", "store.py", "front-keeper.js", "front-keeper.css", "index.html")}
        for name, text in sources.items():
            self.assertNotIn("readme", text.lower(), name)
        for name in ("main.py", "store.py", "front-keeper.js", "front-keeper.css"):
            self.assertNotIn("docs", sources[name].lower(), name)
        # The page's only docs mention is the "How publishing works" link on the list.
        self.assertIn("Want your app here?", sources["index.html"])
        self.assertIn("automaton.monster/docs/", sources["index.html"])

    def test_cards_keep_equal_height_with_long_summary(self):
        css = (main.HERE / "front-keeper.css").read_text()
        for needle in ("-webkit-line-clamp: 2", "line-clamp: 2", "margin: auto 0 0",
                       "align-items: stretch", "height: 100%", "--fk-h", "aspect-ratio"):
            self.assertIn(needle, css)


if __name__ == "__main__":
    unittest.main()
