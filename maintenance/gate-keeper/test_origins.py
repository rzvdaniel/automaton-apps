import os
import tempfile
import unittest

import gate
import geoip
import history


class GeoIPTests(unittest.TestCase):
    def test_build_and_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "geo.bin.gz")
            count = geoip.build_table([
                "1.1.1.0,1.1.1.255,AU",
                "198.51.100.0,198.51.100.255,CA",
                "8.8.8.0,8.8.8.255,US",
                "bad,line,XX",
            ], path)
            self.assertEqual(count, 3)
            table = geoip.GeoIP.load(path)
            self.assertEqual(table.lookup("8.8.8.8"), "US")
            self.assertEqual(table.lookup("1.1.1.1"), "AU")
            self.assertIsNone(table.lookup("127.0.0.1"))
            self.assertIsNone(table.lookup("not-an-ip"))


class HistoryAndOriginsTests(unittest.TestCase):
    def test_records_and_summarizes_origins_and_ip(self):
        now = 1775000000.0
        with tempfile.TemporaryDirectory() as tmp:
            store = history.History(os.path.join(tmp, "history.sqlite3"))
            jails = [{
                "name": "sshd",
                "bans": [
                    {"ip": "8.8.8.8", "bannedAt": gate.iso(now - 600), "expiresAt": gate.iso(now + 600), "country": "US"},
                    {"ip": "1.1.1.1", "bannedAt": gate.iso(now - 300), "expiresAt": None, "country": "AU"},
                ],
            }]
            store.record(jails, now)
            store.record(jails, now)
            self.assertEqual(store.origins_since(now - gate.DAY), [("AU", 1), ("US", 1)])
            summary = store.ip_summary("8.8.8.8", now)
            self.assertEqual(summary["count30d"], 1)
            self.assertEqual(summary["jails"], ["sshd"])

    def test_home_card_includes_top_origins(self):
        state = gate.view(
            "ok",
            {"reported": True, "running": True, "ageSeconds": 0, "jails": [
                {"name": "sshd", "enabled": True, "lastHour": 1, "last24Hours": 5, "banned": 1,
                 "bans": [{"ip": "8.8.8.8", "bannedAt": "2026-04-01T00:00:00Z", "expiresAt": None, "country": "US", "countryName": "United States"}]}
            ]},
            "",
            1775000000.0,
        )
        card = gate.build_card(state)
        charts = [b for b in card["blocks"] if b["type"] == "chart"]
        self.assertEqual(len(charts), 1)
        self.assertEqual(charts[0]["kind"], "bar")
        self.assertEqual(charts[0]["labels"], ["US"])
        self.assertEqual(charts[0]["series"][0]["values"], [1])
        self.assertFalse(any(b["type"] == "buttons" for b in card["blocks"]))
