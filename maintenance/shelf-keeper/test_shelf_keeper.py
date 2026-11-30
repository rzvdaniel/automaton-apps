import json, threading, unittest, urllib.request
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
        self.assertEqual(store.readme_url(zed), "https://raw.githubusercontent.com/o/a/" + "a" * 40 + "/tools/zed/README.md")
        self.assertEqual(cards[2]["folder"], "")  # unsafe folder dropped
        self.assertEqual(store.readme_url(cards[2]), "")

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

    def test_readme(self):
        self.assertEqual(self.get("/api/readme?key=o%2Fa:zed"), {"text": "# Docs"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/api/readme?key=http://evil/x")
        self.assertEqual(cm.exception.code, 404)
        self.assertNotIn("evil", " ".join(self.calls))

    def test_page_and_health(self):
        self.assertIn(b"shelf-keeper.js", urllib.request.urlopen(self.url + "/").read())
        self.assertEqual(urllib.request.urlopen(self.url + "/health").read(), b"ok")

    def test_page_script_has_search_filter_detail(self):
        js = (main.HERE / "shelf-keeper.js").read_text()
        for needle in ("type=\"search\"", "data-cat", "#/app/", "Permissions it asks for", "escapeHtml", "api/readme"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
