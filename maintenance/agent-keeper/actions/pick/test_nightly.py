import json
import unittest

import board
import nightly

CONFIG = board.Config("t")


class Fake:
    def __init__(self, release="server-v0.2.212", record=None, outcome=("completed", "success"), created=True):
        self.release, self.record, self.outcome, self.created, self.calls = release, record, outcome, created, []

    def get(self, path):
        if "/releases" in path:
            return [{"tag_name": "v9", "draft": False}, {"tag_name": "server-v0.2.213", "draft": True},
                    {"tag_name": "server-v0.2.214", "prerelease": True}, {"tag_name": self.release}]
        if "/actions/variables/" in path:
            if self.record is None:
                raise board.BoardError("HTTP 404")
            return {"value": json.dumps(self.record)}
        if "/actions/runs/" in path:
            return {"status": self.outcome[0], "conclusion": self.outcome[1]}
        if "release-install-check.yml/runs" in path:
            return {"workflow_runs": [{"id": 77, "html_url": "https://github.com/r/77", "created_at": "2026-12-02T02:00:03Z"}] if self.created else []}
        return {}

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "PATCH" and self.record is None:
            raise board.BoardError("HTTP 404")


def dispatches(gh):
    return [c for c in gh.calls if c[1].endswith("/dispatches")]


class NightlyTest(unittest.TestCase):
    def test_dispatches_full_all_for_newest_release_and_records_it(self):
        gh = Fake()
        out = nightly.nightly(gh, CONFIG, now=1000000.0, sleep=lambda s: None)
        self.assertTrue(out["started"])
        self.assertEqual(dispatches(gh)[0][2], {"ref": "main", "inputs": {"version": "0.2.212", "depth": "full", "mode": "all"}})
        self.assertEqual(out["url"], "https://github.com/r/77")
        saved = json.loads([c for c in gh.calls if c[0] == "POST" and c[1].endswith("/variables")][0][2]["value"])
        self.assertEqual((saved["version"], saved["runId"]), ("0.2.212", 77))

    def test_second_start_for_a_passed_release_does_nothing(self):
        gh = Fake(record={"version": "0.2.212", "runId": 77})
        out = nightly.nightly(gh, CONFIG)
        self.assertFalse(out["started"])
        self.assertEqual(gh.calls, [])

    def test_running_check_is_not_started_twice(self):
        gh = Fake(record={"version": "0.2.212", "runId": 77}, outcome=("in_progress", None))
        self.assertFalse(nightly.nightly(gh, CONFIG)["started"])
        self.assertEqual(dispatches(gh), [])

    def test_failed_run_or_new_release_starts_again(self):
        self.assertTrue(nightly.nightly(Fake(record={"version": "0.2.212", "runId": 77}, outcome=("completed", "failure")), CONFIG, now=1.0, sleep=lambda s: None)["started"])
        self.assertTrue(nightly.nightly(Fake(record={"version": "0.2.211", "runId": 70}), CONFIG, now=1.0, sleep=lambda s: None)["started"])

    def test_run_not_found_still_records_dispatch(self):
        gh = Fake(created=False)
        out = nightly.nightly(gh, CONFIG, now=1.0, sleep=lambda s: None)
        self.assertTrue(out["started"])
        self.assertIsNone(out["url"])

    def test_last_result_and_due(self):
        self.assertIsNone(nightly.last_result(Fake(), CONFIG))
        res = nightly.last_result(Fake(record={"version": "0.2.212", "runId": 77, "url": "https://github.com/x", "dispatchedAt": 5}, outcome=("completed", "failure")), CONFIG)
        self.assertEqual((res["version"], res["state"]), ("0.2.212", "failed"))
        day = 20000 * 86400
        self.assertTrue(nightly.due({}, day + 3 * 3600))
        self.assertFalse(nightly.due({"dispatchedAt": day + 2 * 3600 + 5}, day + 3 * 3600))
        self.assertTrue(nightly.due({"dispatchedAt": day - 3600}, day + 3 * 3600))
        self.assertFalse(nightly.due({"dispatchedAt": day - 3600}, day + 3600))


if __name__ == "__main__":
    unittest.main()
