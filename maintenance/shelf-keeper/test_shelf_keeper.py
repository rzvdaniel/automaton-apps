import urllib.error, json, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer

import main, store

CAT_A = {"schemaVersion": 1, "repo": "o/a", "apps": [
    {"id": "zed", "name": "Zed", "summary": "Last", "category": "Tools", "folder": "tools/zed", "commit": "a" * 40,
     "permissions": ["x:read"], "publisher": {"name": "Pub"}, "minServerVersion": "0.2.1"},
    {"id": "alpha", "name": "Alpha <b>", "summary": "First one", "category": "Monitoring", "folder": "m/alpha", "commit": "b" * 40, "permissions": []},
    {"id": "bad", "name": "Bad", "folder": "../etc", "commit": "zz"},
    {"name": "no id"},
]}
CAT_B = {"repo": "o/b", "apps": [
    {"id": "alpha", "name": "Alpha", "summary": "Other", "category": "Tools", "folder": "alpha", "commit": "c" * 40},
]}
ENV = {"CATALOGS": "o/a, o/b@dev", "TITLE": "Acme", "ACCENT_COLOR": "#ff0000"}


class Parsing(unittest.TestCase):
    def test_parse_catalog(self):
        cards = store.parse_catalog("o/a", CAT_A)
        self.assertEqual([c["id"] for c in cards], ["zed", "alpha", "bad"])
        zed = cards[0]
        self.assertEqual(zed["permissions"], ["x:read"])
        self.assertEqual(zed["sourceUrl"], "https://github.com/o/a/tree/" + "a" * 40 + "/tools/zed")
        self.assertEqual(cards[2]["folder"], "")  # unsafe folder dropped

    def test_not_a_catalog(self):
        self.assertEqual(store.parse_catalog("o/a", ["x"]), [])
        self.assertEqual(store.parse_catalog("o/a", {"apps": "x"}), [])

    def test_merge_two_sources(self):
        merged = store.merge([store.parse_catalog("o/a", CAT_A), store.parse_catalog("o/b", CAT_B)])
        self.assertEqual([c["key"] for c in merged], ["o/b:alpha", "o/a:alpha", "o/a:bad", "o/a:zed"])
        again = store.merge([store.parse_catalog("o/a", CAT_A), store.parse_catalog("o/a", CAT_A)])
        self.assertEqual(len(again), 3)

    def test_search_and_category(self):
        merged = store.merge([store.parse_catalog("o/a", CAT_A), store.parse_catalog("o/b", CAT_B)])
        self.assertEqual([c["key"] for c in store.search(merged, "first")], ["o/a:alpha"])
        self.assertEqual([c["key"] for c in store.search(merged, "", "Tools")], ["o/b:alpha", "o/a:zed"])
        self.assertEqual([c["key"] for c in store.search(merged, "ALPHA", "Tools")], ["o/b:alpha"])
        self.assertEqual(store.search(merged, "nothing"), [])

    def test_sources_and_settings(self):
        self.assertEqual(store.parse_sources("o/a, o/b@dev,o/a,bad,x/../y@../z"), [("o/a", "main"), ("o/b", "dev")])
        self.assertEqual(store.parse_sources(""), [("rzvdaniel/automaton-apps", "main")])
        self.assertEqual(store.catalog_url("o/a", "main"), "https://raw.githubusercontent.com/o/a/main/catalog.json")
        self.assertEqual(store.clean_accent("red; x"), store.DEFAULT_ACCENT)


class Server(unittest.TestCase):
    def setUp(self):
        self.calls = []
        def fetch(url, limit=0):
            self.calls.append(url)
            if url.endswith("/o/a/main/catalog.json"):
                return json.dumps(CAT_A).encode()
            if url.endswith("/o/b/dev/catalog.json"):
                return json.dumps(CAT_B).encode()
            if url.endswith("README.md"):
                return b"# Docs"
            raise OSError("down")
        self.app = main.App(ENV, fetch=fetch)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), main.make_handler(self.app, b"<html>shelf-keeper.js</html>"))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def tearDown(self):
        self.srv.shutdown()

    def test_security_headers_on_every_response(self):
        for path in ("/", "/shelf-keeper.js", "/api/apps", "/missing"):
            try:
                r = urllib.request.urlopen(self.url + path)
            except urllib.error.HTTPError as e:
                r = e
            h = r.headers
            self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"], path)
            self.assertEqual(h["X-Frame-Options"], "DENY", path)
            self.assertIn("max-age=31536000", h["Strict-Transport-Security"], path)

    def get(self, path):
        return json.load(urllib.request.urlopen(self.url + path))

    def test_apps_merged_and_cached(self):
        self.assertEqual(len(self.get("/api/apps")), 4)
        self.get("/api/apps")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.get("/api/config")["title"], "Acme")

    def test_one_catalog_down_other_shown(self):
        self.app.sources = [("o/a", "main"), ("o/missing", "main")]
        self.assertEqual(len(self.get("/api/apps")), 3)

    def test_all_down_is_502_but_stale_kept(self):
        self.get("/api/apps")
        self.app.cached = (0, self.app.cached[1])
        def down(url, limit=0): raise OSError("down")
        self.app.fetch = down
        self.assertEqual(len(self.get("/api/apps")), 4)
        fresh = main.App(ENV, fetch=down)
        with self.assertRaises(OSError):
            fresh.apps()

    def test_no_readme_endpoint(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/api/readme?key=o%2Fa:zed")
        self.assertEqual(cm.exception.code, 404)
        self.assertFalse([u for u in self.calls if u.endswith("README.md")])

    def test_optional_card_fields(self):
        c = store.parse_catalog("o/a", {"apps": [{"id": "x", "name": "X", "icon": "javascript:1", "description": "D",
            "screenshots": ["https://e.com/a.png", "http://e.com/b.png"], "tags": ["t", " "]}]})[0]
        self.assertEqual((c["icon"], c["description"], c["screenshots"], c["tags"]), ("", "D", ["https://e.com/a.png"], ["t"]))

    def test_relative_assets_resolve_at_commit(self):
        c = store.parse_catalog("o/a", {"apps": [{"id": "x", "name": "X", "folder": "m/x", "commit": "a" * 40,
            "icon": "icon.svg", "screenshots": ["screenshots/01.png", "../x.png"]}]})[0]
        base = "https://raw.githubusercontent.com/o/a/" + "a" * 40 + "/m/x/"
        self.assertEqual((c["icon"], c["screenshots"]), (base + "icon.svg", [base + "screenshots/01.png"]))

    def test_logo_setting(self):
        self.assertEqual(main.App({"LOGO_URL": "https://e.com/l.png"}, fetch=None).config()["logo"], "https://e.com/l.png")
        self.assertEqual(main.App({"LOGO_URL": "javascript:x"}, fetch=None).config()["logo"], "")

    def test_page_and_health(self):
        self.assertIn(b"shelf-keeper.js", urllib.request.urlopen(self.url + "/").read())
        self.assertEqual(urllib.request.urlopen(self.url + "/health").read(), b"ok")

    def test_page_script_has_search_filter_detail(self):
        js = (main.HERE / "shelf-keeper.js").read_text()
        for needle in ("type=\"search\"", "data-cat", "#/app/", "Show more", "show", "escapeHtml", "About"):
            self.assertIn(needle, js)

    def test_app_page_has_no_readme_or_docs(self):
        js = (main.HERE / "shelf-keeper.js").read_text()
        for banned in ("readme", "README", "Docs", "api/readme"):
            self.assertNotIn(banned, js)
        self.assertIn("-webkit-line-clamp: 2", (main.HERE / "shelf-keeper.css").read_text())
        self.assertIn("height: 100%", (main.HERE / "shelf-keeper.css").read_text())


if __name__ == "__main__":
    unittest.main()
