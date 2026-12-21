import os
import re
import json
import unittest

import board
from board import Config, BoardError

BODY = "Goal\n\n**Done when**\nit works"


def card(number, status="Ready for agents", repo="rzvdaniel/automaton", labels=(), body=BODY, prs=(), comments=()):
    return {"item": f"I{number}", "repo": repo, "short": repo.split("/")[-1], "number": number, "title": f"t{number}", "url": f"u{number}",
            "status": status, "open": True, "body": body, "labels": list(labels), "comments": list(comments), "prs": list(prs)}


class Fake:
    def __init__(self, cards, taken=(), runners=None, runs=()):
        self.cards, self.taken, self.calls = cards, list(taken), []
        self.blockers = {}
        self.runners = runners or {"runners": [{"labels": [{"name": "agent"}]}]}
        self.runs = list(runs)

    def get(self, path):
        if "labels=agent:go" in path:
            repo = path.split("/repos/")[1].split("/issues")[0]
            return [{"number": n} for r, n in self.taken if r == repo]
        if "/actions/runners" in path:
            return self.runners
        if "/actions/workflows/agent-issue.yml/runs" in path:
            return {"workflow_runs": self.runs}
        if "/dependencies/blocked_by" in path:
            return self.blockers.get(path.split("/issues/")[1].split("/")[0], [])
        return {}

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))

    def graphql(self, query, variables):
        if "updateProjectV2ItemPosition" in query:
            self.calls.append(("after", variables["i"], variables["a"]))
            return {}
        if "updateProjectV2ItemFieldValue" in query:
            self.calls.append(("move", variables["i"], variables["o"]))
            return {}
        start = int(variables.get("after") or 0)
        page = self.cards[start:start + 100]
        return {"repositoryOwner": {"projectV2": {"id": "P", "field": {"id": "F", "options": [{"id": "o-" + n, "name": n} for n in ("Inbox", "Ready for agents", "Running", "Verify", "Done")]},
                "items": {"totalCount": len(self.cards), "pageInfo": {"hasNextPage": start + 100 < len(self.cards), "endCursor": str(start + 100)}, "nodes": [{"id": c["item"], "status": {"name": c["status"]}, "content": {
                    "number": c["number"], "title": c["title"], "state": "OPEN" if c.get("open", True) else "CLOSED", "body": c["body"], "url": c["url"], "repository": {"nameWithOwner": c["repo"]},
                    "labels": {"nodes": [{"name": n} for n in c["labels"]]}, "comments": {"nodes": c["comments"]},
                    "closedByPullRequestsReferences": {"nodes": c["prs"]}, "timelineItems": {"nodes": [{"source": p} for p in c.get("mentions", [])]},
                    "labelEvents": {"nodes": c.get("events", [])}}} for c in page]}}}}


def cfg(**kw):
    return Config("tok", parallel=kw.pop("parallel", 1), **kw)


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        c = Config.from_env({"AGENT_GH_TOKEN": "x"})
        self.assertEqual((c.owner, c.number, c.repos, c.parallel), ("rzvdaniel", 17, board.DEFAULT_REPOS.split(), 1))

    def test_rejects_bad_values(self):
        for env in ({}, {"AGENT_GH_TOKEN": "x", "AGENT_BOARD": "nope"}, {"AGENT_GH_TOKEN": "x", "AGENT_PARALLEL": "3"}, {"AGENT_GH_TOKEN": "x", "AGENT_REPOS": "a/b"}):
            with self.assertRaises(BoardError):
                Config.from_env(env)


def blocker(n, reason="completed", state="closed"):
    return {"number": n, "state": state, "state_reason": reason if state == "closed" else None, "repository": {"full_name": "rzvdaniel/automaton"}}


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.cards = [card(7, "Inbox", labels=["queue-when-unblocked"]), card(8)]

    def run_pick(self, blockers):
        gh = Fake(self.cards, runners={"runners": []})
        gh.blockers = {"7": blockers}
        board.pick_up(gh, cfg())
        return gh

    def test_all_blockers_completed_queues_at_bottom(self):
        gh = self.run_pick([blocker(5), blocker(6)])
        self.assertIn(("move", "I7", "o-Ready for agents"), gh.calls)
        self.assertIn(("after", "I7", "I8"), gh.calls)
        self.assertIn(("POST", "/repos/rzvdaniel/automaton/issues/7/comments", {"body": "Unblocked by #5, #6; queued."}), gh.calls)
        self.assertIn(("DELETE", "/repos/rzvdaniel/automaton/issues/7/labels/queue-when-unblocked", None), gh.calls)

    def test_queued_card_does_not_jump_the_ready_queue(self):
        gh = Fake(self.cards)
        gh.blockers = {"7": [blocker(5)]}
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#8")

    def test_open_blocker_or_none_stays(self):
        for blockers in ([blocker(5), blocker(6, state="open")], []):
            gh = self.run_pick(blockers)
            self.assertFalse([c for c in gh.calls if c[0] == "move"])

    def test_open_blocker_with_merged_pr_on_board_queues_with_pr_named(self):
        self.cards.append(card(5, "Running", prs=[{"number": 1804, "state": "MERGED"}]))
        gh = self.run_pick([blocker(5, state="open")])
        self.assertIn(("move", "I7", "o-Ready for agents"), gh.calls)
        self.assertIn(("POST", "/repos/rzvdaniel/automaton/issues/7/comments", {"body": "Unblocked by #5 (merged in PR #1804); queued."}), gh.calls)

    def test_open_blocker_in_verify_queues_and_open_pr_does_not(self):
        self.cards.append(card(5, "Verify"))
        self.assertIn(("move", "I7", "o-Ready for agents"), self.run_pick([blocker(5, state="open")]).calls)
        self.cards[-1].update(status="Inbox", prs=[{"number": 9, "state": "CLOSED"}])
        self.assertFalse([c for c in self.run_pick([blocker(5, state="open")]).calls if c[0] == "move"])

    def test_not_planned_comments_once_and_stays(self):
        gh = self.run_pick([blocker(5, "not_planned")])
        self.assertFalse([c for c in gh.calls if c[0] == "move"])
        posts = [c for c in gh.calls if c[0] == "POST" and c[1].endswith("/issues/7/comments")]
        self.assertEqual(len(posts), 1)
        self.cards[0]["comments"] = [{"body": posts[0][2]["body"]}]
        gh = self.run_pick([blocker(5, "not_planned")])
        self.assertFalse([c for c in gh.calls if c[0] == "POST"])

    def test_unlabelled_or_other_column_ignored(self):
        self.cards = [card(7, "Inbox"), card(9, "Verify", labels=["queue-when-unblocked"])]
        gh = Fake(self.cards, runners={"runners": []})
        gh.blockers = {"7": [blocker(5)], "9": [blocker(5)]}
        board.pick_up(gh, cfg())
        self.assertFalse([c for c in gh.calls if c[0] == "move"])


class PickTests(unittest.TestCase):
    def test_picks_a_ready_card_on_the_last_of_three_pages(self):
        cards = [card(n, status="Done") for n in range(1, 250)] + [card(250)]
        fake = Fake(cards)
        self.assertEqual(len(board.load_board(fake, cfg())["cards"]), 250)
        board.pick_up(fake, cfg())
        self.assertIn(("move", "I250", "o-Running"), fake.calls)

    def test_picks_top_ready_card_in_automaton(self):
        gh = Fake([card(1), card(2)])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#1")
        self.assertIn(("move", "I1", "o-Running"), gh.calls)
        self.assertEqual(gh.calls[0][1], "/repos/rzvdaniel/automaton/actions/workflows/agent-issue.yml/dispatches")
        self.assertEqual(gh.calls[0][2], {"ref": "main", "inputs": {"repo": "rzvdaniel/automaton", "number": "1", "agent_cli": "claude", "agent_model": "sonnet", "review_cli": "claude", "review_model": "opus"}})
        self.assertFalse([c for c in gh.calls if "/labels" in c[1]])

    def test_other_repo_is_dispatched_before_it_moves_to_running(self):
        gh = Fake([card(5, repo="rzvdaniel/automaton-apps")])
        board.pick_up(gh, cfg())
        self.assertEqual(gh.calls[0][1], "/repos/rzvdaniel/automaton/actions/workflows/agent-issue.yml/dispatches")
        self.assertEqual(gh.calls[0][2]["inputs"], {"repo": "rzvdaniel/automaton-apps", "number": "5", "agent_cli": "claude", "agent_model": "sonnet", "review_cli": "claude", "review_model": "opus"})
        self.assertEqual(gh.calls[1], ("move", "I5", "o-Running"))
        self.assertFalse([c for c in gh.calls if "/labels" in c[1]])

    def test_failed_dispatch_leaves_the_card_in_ready(self):
        class Fails(Fake):
            def request(self, method, path, body=None):
                raise board.BoardError("GitHub answered HTTP 500.")
        gh = Fails([card(5, repo="rzvdaniel/automaton-apps")])
        with self.assertRaises(board.BoardError):
            board.pick_up(gh, cfg())
        self.assertFalse([c for c in gh.calls if c[0] == "move"])

    RUN = {"id": 77, "status": "in_progress", "display_title": "x"}

    def test_running_apps_card_with_an_active_run_holds_the_slot(self):
        gh = Fake([card(5, "Running", repo="rzvdaniel/automaton-apps"), card(6)], runs=[self.RUN])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "")
        self.assertFalse([c for c in gh.calls if "dispatches" in c[1]])

    def test_a_card_in_running_holds_the_slot(self):
        gh = Fake([card(5, "Running"), card(6)])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "")
        self.assertIn("automaton#5 is in Running", out["message"])
        self.assertFalse([c for c in gh.calls if "dispatches" in c[1]])

    MERGED_OWN = {"number": 9, "state": "MERGED", "headRefName": "agent/5-work", "body": "Part of #5", "mergedAt": "2026-12-17T10:00:00Z"}

    def test_idle_running_card_with_merged_own_pr_moves_to_verify_and_does_not_block(self):
        gh = Fake([card(5, "Running", prs=[self.MERGED_OWN]), card(6)])
        out = board.pick_up(gh, cfg())
        self.assertIn(("move", "I5", "o-Verify"), gh.calls)
        self.assertEqual(len([c for c in gh.calls if c[:2] == ("POST", "/repos/rzvdaniel/automaton/issues/5/comments")]), 1)
        self.assertEqual(out["picked"], "rzvdaniel/automaton#6")

    def test_running_card_with_a_run_in_flight_still_blocks(self):
        gh = Fake([card(5, "Running", prs=[self.MERGED_OWN]), card(6)], runs=[self.RUN])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "")
        self.assertNotIn(("move", "I5", "o-Verify"), gh.calls)
        self.assertEqual(out["waiting"], "agent_go")

    def test_skip_message_names_card_and_reason(self):
        gh = Fake([card(5, "Running"), card(6)])
        self.assertIn("automaton#5 is in Running (no agent run works on it but no merged", board.pick_up(gh, cfg())["message"])

    def test_empty_running_starts_the_top_ready_card(self):
        gh = Fake([card(5, "Done"), card(6), card(7)])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#6")

    def test_ignore_run_keeps_other_runs_busy(self):
        gh = Fake([card(5, "Running", repo="rzvdaniel/automaton-apps"), card(6)], runs=[self.RUN])
        out = board.pick_up(gh, cfg(), ignore_run="78")
        self.assertEqual(out["picked"], "")

    def test_agent_pool_goes_as_dispatch_inputs(self):
        gh = Fake([card(5, repo="rzvdaniel/automaton-apps")])
        board.pick_up(gh, Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": "agy:m-1/claude:opus"}))
        self.assertEqual(gh.calls[0][2]["inputs"], {"repo": "rzvdaniel/automaton-apps", "number": "5",
                                                    "agent_cli": "agy", "agent_model": "m-1", "review_cli": "claude", "review_model": "opus"})

    def test_inputs_the_workflow_does_not_know_fall_back(self):
        class Refuses(Fake):
            def request(self, method, path, body=None):
                super().request(method, path, body)
                if "dispatches" in path and len(body["inputs"]) > 2:
                    raise board.BoardError("GitHub answered HTTP 422 for POST x.")
        gh = Refuses([card(5, repo="rzvdaniel/automaton-apps")])
        board.pick_up(gh, cfg())
        self.assertEqual(gh.calls[1][2]["inputs"], {"repo": "rzvdaniel/automaton-apps", "number": "5"})

    def test_ignored_run_input_is_digits_only(self):
        import main
        self.assertEqual(main.ignored_run('{"ignore_run": "123"}'), "123")
        self.assertEqual(main.ignored_run('{"input": {"ignore_run": "123"}}'), "123")
        for raw in ("", "{}", "not json", '{"ignore_run": "1; rm"}', '{"ignore_run": null}', "[]"):
            self.assertEqual(main.ignored_run(raw), "")

    def test_pool_is_validated(self):
        env = {"AGENT_GH_TOKEN": "t"}
        for bad in ("bash:a:b", "claude:sonnet", "claude:sonnet:gemini-4", "agy:sonnet:x", "claude:a b:opus", "claude:sonnet:opus,claude:haiku:opus"):
            with self.assertRaises(board.BoardError, msg=bad):
                Config.from_env({**env, "AGENT_POOL": bad})
        c = Config.from_env({**env, "AGENT_POOL": "Claude:sonnet:opus agy:gemini-4:gemini-4-high"})
        self.assertEqual([a.cli for a in c.pool], ["claude", "agy"])
        self.assertEqual(Config.from_env(env).pool, board.parse_pool("claude:sonnet:opus"))

    def test_old_settings_migrate_to_a_pool(self):
        c = Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_CLI": "claude", "AGENT_MODEL": "haiku", "AGENT_REVIEW_MODEL": "claude-opus-4", "AGENT_VERIFY_CLI": "agy"})
        self.assertEqual(c.pool, [board.Agent("claude", "haiku", "claude", "claude-opus-4")])
        self.assertIn("Migrated from AGENT_CLI, AGENT_MODEL, AGENT_REVIEW_MODEL, AGENT_VERIFY_CLI", c.pool_notice)
        c = Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": "claude:sonnet:opus", "AGENT_CLI": "agy"})
        self.assertEqual(c.pool, [board.Agent("claude", "sonnet", "claude", "opus")])
        self.assertIn("ignored", c.pool_notice)
        self.assertEqual(Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_CLI": "agy", "AGENT_MODEL": "gemini-4"}).pool, [board.Agent("agy", "gemini-4", "agy", "gemini-4")])

    def test_claude_limit_adapter(self):
        now = board._ts("2026-11-30T11:20:00Z")
        self.assertIsNone(board.claude_limit("all fine, 5 tests passed", now))
        self.assertEqual(board.claude_limit("Claude AI usage limit reached|%d" % (now + 7200), now), now + 7200)
        self.assertEqual(board.claude_limit("You've hit your limit \u00b7 resets 4pm", now), board._ts("2026-11-30T16:00:00Z"))
        self.assertEqual(board.claude_limit("5-hour limit reached, resets 9:30am", now), board._ts("2026-12-01T09:30:00Z"))
        self.assertEqual(board.claude_limit("Usage limit reached", now), now + 3600)

    def test_limited_agent_blocks_pick_up_and_the_next_one_takes_over(self):
        import time
        until = time.time() + 3600
        class Limited(Fake):
            def get(self, path):
                if path.endswith("/actions/variables/AGENT_LIMITS"):
                    return {"value": json.dumps({"claude": until})}
                return super().get(path)
        one = Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": "claude:sonnet:opus"})
        gh = Limited([card(1)])
        out = board.pick_up(gh, one)
        self.assertEqual(out["picked"], "")
        self.assertIn("Claude Code: limited until", out["message"])
        self.assertFalse([c for c in gh.calls if "dispatches" in c[1]])
        two = Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": "claude:sonnet:opus agy:gemini-4/claude:opus"})
        gh = Limited([card(1)])
        self.assertEqual(board.pick_up(gh, two)["picked"], "rzvdaniel/automaton#1")
        self.assertEqual(gh.calls[0][2]["inputs"]["agent_cli"], "agy")
        self.assertEqual(gh.calls[0][2]["inputs"]["review_model"], "opus")
        self.assertEqual([a["limitedUntil"] for a in board.limit_states(two, {"claude": until}, time.time())], [until, None])

    def test_an_expired_limit_lets_the_next_card_start(self):
        import time
        class Past(Fake):
            def get(self, path):
                if path.endswith("/actions/variables/AGENT_LIMITS"):
                    return {"value": json.dumps({"claude": time.time() - 5})}
                return super().get(path)
        self.assertEqual(board.pick_up(Past([card(1)]), cfg())["picked"], "rzvdaniel/automaton#1")

    def test_a_limit_in_a_failure_note_is_saved_and_the_card_goes_back(self):
        import time
        note = {"body": "Agent run failed: Claude AI usage limit reached|%d" % (time.time() + 7200), "url": "c", "createdAt": "2026-11-30T11:20:00Z", "author": {"login": "rzvdaniel-bot"}}
        note["body"] = "Agent run ended: " + note["body"]
        gh = Fake([card(1, labels=["agent:failed"], comments=[note]), card(2)])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "")
        self.assertIn("limited until", out["message"])
        saved = [c for c in gh.calls if c[0] in ("POST", "PATCH") and "variables" in c[1]]
        self.assertTrue(saved)
        self.assertIn(("DELETE", "/repos/rzvdaniel/automaton/issues/1/labels/agent:failed", None), gh.calls)

    def test_muse_in_the_pool(self):
        env = {"AGENT_GH_TOKEN": "t"}
        c = Config.from_env({**env, "AGENT_POOL": "claude:sonnet:opus muse:muse-spark-1.3:muse-spark-1.3"})
        self.assertEqual(c.pool[1], board.Agent("muse", "muse-spark-1.3", "muse", "muse-spark-1.3"))
        owner = Config.from_env({**env, "AGENT_POOL": "claude:sonnet:opus muse:muse-spark-1.3-contributor:muse-wonder-1.0"})
        self.assertEqual(owner.pool[1], board.Agent("muse", "muse-spark-1.3-contributor", "muse", "muse-wonder-1.0"))
        for bad in ("muse:sonnet:opus", "muse:gemini-4:muse-spark-1.3", "muse:muse-spark-1.3:x", "muse:muse-a:muse-b muse:muse-a:muse-b"):
            with self.assertRaises(board.BoardError, msg=bad):
                Config.from_env({**env, "AGENT_POOL": bad})
        gh = Fake([card(5, repo="rzvdaniel/automaton-apps")])
        board.pick_up(gh, Config.from_env({**env, "AGENT_POOL": "muse:muse-spark-1.3/claude:opus"}))
        self.assertEqual(gh.calls[0][2]["inputs"], {"repo": "rzvdaniel/automaton-apps", "number": "5", "agent_cli": "muse",
                                                    "agent_model": "muse-spark-1.3", "review_cli": "claude", "review_model": "opus"})

    def test_muse_reviewer_is_accepted(self):
        env = {"AGENT_GH_TOKEN": "t", "AGENT_POOL": "claude:sonnet/muse:muse-wonder-1.0"}
        gh = Fake([card(5, repo="rzvdaniel/automaton-apps")])
        board.pick_up(gh, Config.from_env(env))
        self.assertEqual(gh.calls[0][2]["inputs"]["review_cli"], "muse")

    def test_pool_entry_names_implementer_and_reviewer(self):
        env = {"AGENT_GH_TOKEN": "t"}
        c = Config.from_env({**env, "AGENT_POOL": "muse:muse-spark-1.3-contributor/claude:opus claude:sonnet/claude:opus"})
        self.assertEqual(c.pool, [board.Agent("muse", "muse-spark-1.3-contributor", "claude", "opus"), board.Agent("claude", "sonnet", "claude", "opus")])
        self.assertEqual(c.dispatch_inputs(c.pool[0]), {"agent_cli": "muse", "agent_model": "muse-spark-1.3-contributor", "review_cli": "claude", "review_model": "opus"})
        self.assertEqual(board.parse_pool("claude:sonnet:opus"), board.parse_pool("claude:sonnet/claude:opus"))
        self.assertEqual(Config.from_env(env).pool, board.parse_pool("claude:sonnet/claude:opus"))
        for bad in ("claude:sonnet/opus", "claude:sonnet/claude:opus/x", "claude:sonnet/bogus:opus", "claude:sonnet/claude:muse-a", "claude:sonnet/muse:opus", "claude:/claude:opus"):
            with self.assertRaises(board.BoardError, msg=bad):
                board.parse_pool(bad)

    def test_muse_limit_adapter(self):
        now = 1_000_000.0
        self.assertIsNone(board.muse_limit("all fine, 5 tests passed", now))
        self.assertIsNone(board.muse_limit("GitHub API rate limit reached, retry later", now))
        self.assertEqual(board.muse_limit("Window: 100% used, resets in 2h 10m", now), now + 7800)
        self.assertEqual(board.muse_limit("Weekly usage limit reached, resets in 3d 4h", now), now + 3 * 86400 + 4 * 3600)
        self.assertEqual(board.muse_limit("Window limit reached, resets in 45m", now), now + 2700)
        self.assertEqual(board.muse_limit("usage limit reached, try later", now), now + 3600)
        self.assertEqual(board.muse_limit("usage limit reached, resets in 900d", now), now + board.MAX_LIMIT)

    def test_a_muse_note_limits_muse_and_not_claude(self):
        import time
        note = {"body": "Agent run hit the 90m time cap (tool muse, model muse-spark-1.3, 3 min, fallback: no) and was stopped.\n\n    Window: 100% used, resets in 1h 20m",
                "url": "c", "createdAt": "2026-11-30T11:20:00Z", "author": {"login": "rzvdaniel-bot"}}
        c = Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": "claude:sonnet:opus muse:muse-spark-1.3/claude:opus"})
        gh = Fake([card(1, labels=["agent:failed"], comments=[note]), card(2)])
        before = time.time()
        out = board.pick_up(gh, c)
        saved = [json.loads(call[2]["value"]) for call in gh.calls if call[0] in ("POST", "PATCH") and "variables" in call[1]]
        self.assertEqual(list(saved[-1]), ["muse"])
        self.assertAlmostEqual(saved[-1]["muse"], before + 4800, delta=60)
        self.assertEqual(out["picked"], "rzvdaniel/automaton#1")  # the card went back to Ready and claude still has quota
        self.assertEqual([call[2]["inputs"]["agent_cli"] for call in gh.calls if "dispatches" in call[1]], ["claude"])

    def test_a_stranger_cannot_set_a_limit_and_an_epoch_is_capped(self):
        note = {"body": "Agent run x: usage limit reached|99999999999", "url": "c", "createdAt": "2026-11-30T11:20:00Z", "author": {"login": "stranger"}}
        gh = Fake([card(1, labels=["agent:failed"], comments=[note]), card(2)])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#2")
        self.assertFalse([c for c in gh.calls if "variables" in c[1]])
        self.assertEqual(board.claude_limit("Claude AI usage limit reached|99999999999", 1000.0), 1000.0 + board.MAX_LIMIT)
        self.assertIsNone(board.claude_limit("GitHub API rate limit reached, retry later", 0))

    def test_nothing_while_an_agent_go_issue_is_open(self):
        gh = Fake([card(1)], taken=[("rzvdaniel/automaton", 9)])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "")
        self.assertEqual(gh.calls, [])

    def test_skips_failed_and_sends_unshaped_to_inbox(self):
        gh = Fake([card(1, labels=["agent:failed"]), card(2, labels=["needs-shape"]), card(3, body="no section"), card(4)])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#4")
        self.assertIn(("move", "I2", "o-Inbox"), gh.calls)
        self.assertIn(("move", "I3", "o-Inbox"), gh.calls)
        self.assertNotIn(("move", "I1", "o-Running"), gh.calls)

    def test_unshaped_card_that_cannot_move_is_not_commented(self):
        class Stuck(Fake):
            def graphql(self, query, variables):
                if "updateProjectV2ItemFieldValue" in query and variables["i"] == "I2":
                    raise BoardError("move refused")
                return super().graphql(query, variables)
        gh = Stuck([card(2, labels=["needs-shape"]), card(4)])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#4")
        self.assertFalse([c for c in gh.calls if c[0] == "POST" and "/issues/2/comments" in c[1]])

    def test_unshaped_card_already_told_is_moved_without_a_new_comment(self):
        told = {"author": {"login": "bot"}, "body": board.NOT_SHAPED_COMMENT, "createdAt": "2026-11-26T10:00:00Z", "url": "u"}
        gh = Fake([card(2, labels=["needs-shape"], comments=[told])])
        board.pick_up(gh, cfg())
        self.assertIn(("move", "I2", "o-Inbox"), gh.calls)
        self.assertFalse([c for c in gh.calls if c[0] == "POST" and "/issues/2/comments" in c[1]])

    def test_skips_while_the_runner_is_not_set_up(self):
        gh = Fake([card(1)], runners={"runners": []})
        out = board.pick_up(gh, cfg(runner_repo="rzvdaniel/automaton"))
        self.assertEqual(out["picked"], "")
        self.assertEqual([c for c in gh.calls if c[0] != "move"], [])

    def test_unreadable_runner_list_does_not_block(self):
        gh = Fake([card(1)])
        gh.runners = {"runners": [{"labels": [{"name": "agent"}]}]}
        self.assertEqual(board.pick_up(gh, cfg(runner_repo="rzvdaniel/automaton"))["picked"], "rzvdaniel/automaton#1")

    def test_running_card_with_a_pull_request_is_left_where_it_is(self):
        pr = {"number": 469, "url": "p", "state": "OPEN"}
        gh = Fake([card(467, status="Running", repo="rzvdaniel/automaton-apps", prs=[pr]), card(7, status="Running", repo="rzvdaniel/automaton-monster")])
        out = board.pick_up(gh, cfg())
        self.assertFalse([c for c in gh.calls if c[0] == "move"])
        self.assertEqual(out["moved"], [])

    def test_running_card_ignores_a_pull_request_older_than_its_run(self):
        go = [{"createdAt": "2026-11-27T20:43:00Z", "label": {"name": "agent:go"}}]
        old = {"number": 1830, "state": "MERGED", "createdAt": "2026-11-20T10:00:00Z"}
        gh = Fake([dict(card(1829, status="Running", prs=[old]), events=go)])
        board.pick_up(gh, cfg())
        self.assertFalse([c for c in gh.calls if c[0] == "move"])

    def test_running_card_is_not_moved_for_a_pull_request_opened_after_its_start(self):
        go = [{"createdAt": "2026-11-27T20:43:00Z", "label": {"name": "agent:go"}}]
        old = {"number": 1830, "state": "MERGED", "createdAt": "2026-11-20T10:00:00Z"}
        new = {"number": 1900, "state": "OPEN", "createdAt": "2026-11-27T21:10:00Z"}
        gh = Fake([dict(card(1829, status="Running", prs=[old, new]), events=go)])
        board.pick_up(gh, cfg())
        self.assertFalse([c for c in gh.calls if c[0] == "move"])

    def test_second_run_only_in_another_area(self):
        running = card(9, status="Running", labels=["area:studio"])
        gh = Fake([running, card(1, labels=["area:studio"]), card(2, labels=["area:runner"])], taken=[("rzvdaniel/automaton", 9)])
        self.assertEqual(board.pick_up(gh, cfg(parallel=2))["picked"], "rzvdaniel/automaton#2")
        gh = Fake([running, card(1)], taken=[("rzvdaniel/automaton", 9)])
        self.assertEqual(board.pick_up(gh, cfg(parallel=2))["picked"], "")  # unknown area never runs beside another


class MergedPrTests(unittest.TestCase):
    PR = {"number": 7, "state": "MERGED", "mergedAt": "2026-11-29T10:00:00Z"}

    def comment(self, body, at, login="rzvdaniel"):
        return {"author": {"login": login}, "body": body, "createdAt": at}

    def test_merged_pr_skips_the_card_without_moving_or_commenting(self):
        gh = Fake([card(1, prs=[self.PR]), card(2)])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#2")
        self.assertNotIn(("move", "I1", "o-Done"), gh.calls)
        self.assertFalse([c for c in gh.calls if c[:2] == ("POST", "/repos/rzvdaniel/automaton/issues/1/labels")])

    def test_merged_pr_that_only_mentions_the_card_does_not_skip_it(self):
        c = card(1)
        c["mentions"] = [self.PR]
        gh = Fake([c])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#1")
        self.assertNotIn(("move", "I1", "o-Done"), gh.calls)

    def test_merged_pr_on_the_cards_own_branch_skips_it(self):
        c = card(1)
        c["mentions"] = [dict(self.PR, headRefName="agent/1-fix-it")]
        gh = Fake([c, card(2)])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#2")
        self.assertNotIn(("move", "I1", "o-Done"), gh.calls)

    def test_merged_part_of_pr_on_own_branch_does_not_block(self):
        c = card(1)
        c["mentions"] = [dict(self.PR, headRefName="agent/1-fix-it", body="Part of #1")]
        self.assertEqual(board.pick_up(Fake([c]), cfg())["picked"], "rzvdaniel/automaton#1")

    def test_closing_merged_pr_skip_is_commented_once_over_two_passes(self):
        c = card(1, prs=[dict(self.PR, closes=True)])
        gh = Fake([c])
        board.pick_up(gh, cfg())
        posts = [x for x in gh.calls if x[:2] == ("POST", "/repos/rzvdaniel/automaton/issues/1/comments")]
        self.assertEqual(len(posts), 1)
        c["comments"].append({"author": {"login": "rzvdaniel-bot"}, "body": posts[0][2]["body"], "createdAt": "2026-12-03T00:00:00Z"})
        board.pick_up(gh, cfg())
        posts = [x for x in gh.calls if x[:2] == ("POST", "/repos/rzvdaniel/automaton/issues/1/comments")]
        self.assertEqual(len(posts), 1)

    def test_newer_next_round_comment_is_picked(self):
        gh = Fake([card(1, prs=[self.PR], comments=[self.comment("Next round: fix the rest", "2026-11-29T12:00:00Z")])])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "rzvdaniel/automaton#1")

    def test_older_or_untrusted_next_round_comment_does_not_count(self):
        old = self.comment("next round", "2026-11-29T09:00:00Z")
        stranger = self.comment("next round", "2026-11-29T12:00:00Z", login="someone")
        gh = Fake([card(1, prs=[self.PR], comments=[old, stranger])])
        self.assertEqual(board.pick_up(gh, cfg())["picked"], "")

    def test_issue_without_pr_or_with_open_pr_is_picked(self):
        self.assertEqual(board.pick_up(Fake([card(1)]), cfg())["picked"], "rzvdaniel/automaton#1")
        open_pr = {"number": 8, "state": "OPEN"}
        self.assertEqual(board.pick_up(Fake([card(1, prs=[open_pr])]), cfg())["picked"], "rzvdaniel/automaton#1")


class ScopeTests(unittest.TestCase):
    def gh(self, header):
        class G(board.GitHub):
            def get(self, path):
                self.last_headers = {} if header is None else {"X-OAuth-Scopes": header}
                return {}
        return G("t")

    def test_missing_project(self):
        problem = board.scope_problem(board.token_scopes(self.gh("repo, workflow")))
        self.assertIn("no project scope", problem)

    def test_complete_and_unknown(self):
        self.assertIsNone(board.scope_problem(board.token_scopes(self.gh("project, repo, workflow"))))
        self.assertIsNone(board.scope_problem(board.token_scopes(self.gh(None))))  # fine-grained token: no header


class NeedsChangesTests(unittest.TestCase):
    def _pr(self, number=10, branch="fix/10", reviews=(), state="OPEN"):
        return {"number": number, "url": f"u/{number}", "state": state, "headRefName": branch,
                "reviews": {"nodes": list(reviews)}}

    def _rev(self, state="COMMENTED", body="", at="2026-11-28T10:00:00Z", assoc="COLLABORATOR"):
        return {"state": state, "body": body, "createdAt": at, "authorAssociation": assoc}

    def test_picks_pr_needing_changes_before_ready_card(self):
        pr = self._pr(1878, "fix/1876", reviews=[self._rev("COMMENTED", "CHANGES NEEDED\nTier: low", "2026-11-28T10:00:00Z")])
        gh = Fake([
            card(1, status="Ready for agents"),
            card(1876, status="Verify", repo="rzvdaniel/automaton-apps", prs=[pr]),
        ])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton-apps#1876")
        dispatches = [c for c in gh.calls if c[0] == "POST" and "dispatches" in c[1]]
        self.assertEqual(dispatches[0][2]["inputs"]["branch"], "fix/1876")

    def test_dispatches_branch_for_home_repo_without_double_trigger(self):
        pr = self._pr(1878, "fix/1876", reviews=[self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T10:00:00Z", assoc="OWNER")])
        gh = Fake([
            card(1, status="Ready for agents"),
            card(1876, status="Verify", repo="rzvdaniel/automaton", prs=[pr]),
        ])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#1876")
        dispatches = [c for c in gh.calls if c[0] == "POST" and "dispatches" in c[1]]
        self.assertEqual(len(dispatches), 1)
        self.assertEqual(dispatches[0][2]["inputs"], {"repo": "rzvdaniel/automaton", "number": "1876", "branch": "fix/1876", "agent_cli": "claude", "agent_model": "sonnet", "review_cli": "claude", "review_model": "opus"})
        self.assertFalse([c for c in gh.calls if c[0] == "POST" and "/labels" in c[1]])
        self.assertIn(("move", "I1876", "o-Running"), gh.calls)

    def test_ignores_untrusted_reviews_and_substring_mentions(self):
        untrusted = self._pr(10, "fix/10", reviews=[
            self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T10:00:00Z", assoc="NONE"),
            self._rev("COMMENTED", "CHANGES NEEDED", "2026-11-28T11:00:00Z", assoc="CONTRIBUTOR"),
        ])
        quoted = self._pr(11, "fix/11", reviews=[
            self._rev("COMMENTED", "Addressed CHANGES NEEDED from earlier", "2026-11-28T10:00:00Z", assoc="OWNER"),
        ])
        gh = Fake([
            card(1, status="Ready for agents"),
            card(2, status="Verify", prs=[untrusted]),
            card(3, status="Verify", prs=[quoted]),
        ])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#1")

    def test_ignores_pr_when_newer_review_approved_or_clean_commented(self):
        pr_approved = self._pr(10, "fix/10", reviews=[
            self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T10:00:00Z"),
            self._rev("APPROVED", "LGTM", "2026-11-28T11:00:00Z"),
        ])
        pr_clean_comment = self._pr(11, "fix/11", reviews=[
            self._rev("COMMENTED", "CHANGES NEEDED\nImportant: 1", "2026-11-28T10:00:00Z"),
            self._rev("COMMENTED", "Tier: low - looks good\nImportant: 0, Nit: 0", "2026-11-28T11:00:00Z"),
        ])
        gh = Fake([
            card(1, status="Ready for agents"),
            card(2, status="Verify", prs=[pr_approved]),
            card(3, status="Verify", prs=[pr_clean_comment]),
        ])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#1")

    def test_untrusted_approval_cannot_suppress_trusted_changes_needed(self):
        pr = self._pr(10, "fix/10", reviews=[
            self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T10:00:00Z", assoc="COLLABORATOR"),
            self._rev("APPROVED", "LGTM", "2026-11-28T11:00:00Z", assoc="NONE"),
        ])
        gh = Fake([card(1, status="Ready for agents"), card(2, status="Verify", repo="rzvdaniel/automaton-apps", prs=[pr])])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton-apps#2")

    def test_home_repo_branch_run_not_redispatched_while_active(self):
        pr = self._pr(1878, "fix/1876", reviews=[self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T10:00:00Z", assoc="OWNER")])
        pr["createdAt"] = "2026-11-28T09:00:00Z"
        cards = [
            card(1, status="Ready for agents"),
            card(1876, status="Verify", repo="rzvdaniel/automaton", prs=[pr]),
        ]
        gh = Fake(cards)
        first = board.pick_up(gh, cfg())
        self.assertEqual(first["picked"], "rzvdaniel/automaton#1876")
        # Simulate board state after start() moved the card to Running and the dispatched workflow is in progress.
        cards[1]["status"] = "Running"
        gh.runs = [{"status": "in_progress"}]
        second = board.pick_up(gh, cfg())
        self.assertEqual(second["picked"], "")
        self.assertEqual(second["moved"], [])
        dispatches = [c for c in gh.calls if c[0] == "POST" and "dispatches" in c[1]]
        self.assertEqual(len(dispatches), 1)
        # Once the workflow finishes and the review is cleared, the card is not moved back (the run does that).
        gh.runs = [{"status": "completed"}]
        cards[1]["status"] = "Done"
        pr["reviews"]["nodes"].append(self._rev("APPROVED", "LGTM", "2026-11-28T10:30:00Z", assoc="OWNER"))
        third = board.pick_up(gh, cfg())
        self.assertNotIn("rzvdaniel/automaton#1876 to Verify", third["moved"])
        self.assertEqual(third["picked"], "rzvdaniel/automaton#1")

    def test_moves_to_inbox_after_two_fix_rounds(self):
        pr = self._pr(10, "fix/10", reviews=[
            self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T09:00:00Z"),
            self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T10:00:00Z"),
            self._rev("CHANGES_REQUESTED", "CHANGES NEEDED", "2026-11-28T11:00:00Z"),
        ])
        gh = Fake([card(2, status="Verify", prs=[pr])])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "")
        self.assertIn("rzvdaniel/automaton#2 to Inbox", out["moved"])
        self.assertIn(("move", "I2", "o-Inbox"), gh.calls)
        self.assertTrue(any(c[0] == "POST" and "/labels" in c[1] and c[2] == {"labels": ["agent:human-review"]} for c in gh.calls))
        self.assertTrue(any(c[0] == "POST" and "/comments" in c[1] and "2 fix rounds" in c[2]["body"] for c in gh.calls))

    def test_inbox_card_whose_pr_needs_changes_is_picked_again(self):
        pr = self._pr(2533, "agent/2530-x", reviews=[self._rev("CHANGES_REQUESTED", "changes", "2026-11-28T10:00:00Z", assoc="OWNER")])
        gh = Fake([card(5, status="Inbox", prs=[pr])])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#5")

    def test_inbox_card_marked_human_review_is_left_alone(self):
        pr = self._pr(2533, "agent/2530-x", reviews=[self._rev("CHANGES_REQUESTED", "changes", "2026-11-28T10:00:00Z", assoc="OWNER")])
        c = card(5, status="Inbox", prs=[pr])
        c["labels"] = ["agent:human-review"]
        out = board.pick_up(Fake([c]), cfg())
        self.assertEqual(out["picked"], "")


class OnlyReadyToRunningTests(unittest.TestCase):
    """Agent Keeper moves a card only from Ready to Running (#2034): a PR's merge or close is the run's business."""

    def test_pick_up_moves_only_ready_to_running(self):
        cards = [
            card(10, status="Verify", prs=[{"number": 100, "state": "MERGED"}]),
            card(20, status="Verify", prs=[{"number": 200, "state": "CLOSED"}]),
            card(30, status="Inbox", prs=[{"number": 300, "state": "OPEN"}]),
            card(40, status="Done"),
            card(1),
        ]
        gh = Fake(cards)
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#1")
        self.assertEqual([c for c in gh.calls if c[0] == "move"], [("move", "I1", "o-Running")])
        self.assertEqual(out["moved"], [])


class VerifyWaitTests(unittest.TestCase):
    def _gh(self, cards=None, running=None, v_runs=None):
        cards = cards or []
        running = running or []
        v_runs = v_runs or []
        calls = []

        class Fake:
            def graphql(self, q, v):
                return {"repositoryOwner": {"projectV2": {
                    "id": "P", "field": {"id": "F", "options": [{"id": "O1", "name": "Verify"}]},
                    "items": {"nodes": cards},
                }}}

            def get(self, path):
                if "labels=agent:go" in path:
                    return running if "rzvdaniel/automaton/" in path else []
                if "verify-release.yml/runs" in path:
                    return {"workflow_runs": v_runs}
                if "agent-issue.yml/runs" in path:
                    return {"workflow_runs": []}
                return []

            def request(self, method, path, body=None):
                calls.append((method, path, body))
                return {}

        return Fake(), calls


    def test_pickup_waits_while_verify_runs(self):
        gh, calls = self._gh(v_runs=[{"status": "in_progress", "display_title": "1.2.3"}])
        res = board.pick_up(gh, cfg(), runner_ok=lambda g, c: True)
        self.assertEqual(res["picked"], "")
        self.assertIn("waiting", res["message"].lower())
        self.assertEqual(calls, [])


class WaitingReasonTests(unittest.TestCase):
    def test_release_check_is_named_with_its_start(self):
        gh, _ = VerifyWaitTests._gh(self, v_runs=[{"status": "in_progress", "display_title": "0.2.234", "run_started_at": "2026-12-11T18:10:00Z"}])
        res = board.pick_up(gh, cfg(), runner_ok=lambda g, c: True)
        self.assertEqual(res["waiting"], "release")
        self.assertIn("0.2.234", res["message"])
        self.assertIn("18:10", res["message"])

    def test_runner_not_set_up_is_a_waiting_reason(self):
        gh, _ = VerifyWaitTests._gh(self)
        res = board.pick_up(gh, cfg(), runner_ok=lambda g, c: False)
        self.assertEqual(res["waiting"], "runner")

    def test_report_gives_the_active_check_and_how_long_finished_ones_took(self):
        runs = [{"status": "in_progress", "display_title": "0.2.235", "run_started_at": "2026-12-12T09:00:00Z"},
                {"status": "completed", "display_title": "0.2.234", "run_started_at": "2026-12-11T18:10:00Z", "updated_at": "2026-12-11T19:30:00Z"}]
        report = board.verify_report(runs)
        self.assertEqual(report["active"]["title"], "0.2.235")
        self.assertEqual(report["finished"][0]["minutes"], 80)
        self.assertIsNone(board.verify_report([])["active"])


class ParallelAgentTests(unittest.TestCase):
    POOL = "claude:sonnet:opus muse:muse-spark-1.3/claude:opus"

    def config(self):
        return Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": self.POOL, "AGENT_PARALLEL": "2"})

    def started(self, tool):
        return {"body": f"Agent Keeper started this card on {tool} (m).", "createdAt": "2026-11-30T10:00:00Z"}

    def cards(self, running_tool="claude"):
        comments = [self.started(running_tool)] if running_tool else []
        return [card(1, "Running", labels=["area:api"], comments=comments), card(2, labels=["area:ui"])]

    def dispatched(self, gh):
        return [c[2]["inputs"]["agent_cli"] for c in gh.calls if "dispatches" in c[1]]

    def test_next_card_goes_to_muse_while_claude_runs(self):
        gh = Fake(self.cards(), taken=[("rzvdaniel/automaton", 1)])
        out = board.pick_up(gh, self.config())
        self.assertEqual(out["picked"], "rzvdaniel/automaton#2")
        self.assertEqual(self.dispatched(gh), ["muse"])
        self.assertIn(("POST", "/repos/rzvdaniel/automaton/issues/2/comments", {"body": "Agent Keeper started this card on muse (muse-spark-1.3)."}), gh.calls)

    def test_muse_running_sends_the_next_card_to_claude(self):
        gh = Fake(self.cards("muse"), taken=[("rzvdaniel/automaton", 1)])
        board.pick_up(gh, self.config())
        self.assertEqual(self.dispatched(gh), ["claude"])

    def test_muse_limited_picks_nothing_and_says_why(self):
        import time
        gh = Fake(self.cards(), taken=[("rzvdaniel/automaton", 1)])
        gh.get_orig = gh.get
        gh.get = lambda path: {"value": json.dumps({"muse": int(time.time()) + 3600})} if "variables/AGENT_LIMITS" in path else gh.get_orig(path)
        out = board.pick_up(gh, self.config())
        self.assertEqual(out["picked"], "")
        self.assertEqual(out["message"], "Every agent that is not limited already runs a card (Claude Code); nothing picked.")
        self.assertEqual(self.dispatched(gh), [])

    def test_same_area_still_waits(self):
        cards = self.cards()
        cards[1]["labels"] = ["area:api"]
        gh = Fake(cards, taken=[("rzvdaniel/automaton", 1)])
        self.assertEqual(board.pick_up(gh, self.config())["picked"], "")

    def test_unknown_running_tool_or_single_tool_pool_keeps_the_old_pick(self):
        gh = Fake(self.cards(None), taken=[("rzvdaniel/automaton", 1)])
        board.pick_up(gh, self.config())
        self.assertEqual(self.dispatched(gh), ["claude"])
        gh = Fake(self.cards(), taken=[("rzvdaniel/automaton", 1)])
        board.pick_up(gh, Config.from_env({"AGENT_GH_TOKEN": "t", "AGENT_POOL": "claude:sonnet:opus", "AGENT_PARALLEL": "2"}))
        self.assertEqual(self.dispatched(gh), ["claude"])

    def test_choose_agent_skips_busy_tools(self):
        c = self.config()
        self.assertEqual(board.choose_agent(c, {}, 0, {"claude"})[0].cli, "muse")
        self.assertEqual(board.choose_agent(c, {"muse": 100}, 0, {"claude"}), (None, 100))
        self.assertEqual(board.choose_agent(c, {}, 0, {"claude", "muse"}), (None, None))


if __name__ == "__main__":
    unittest.main()


class WaitingCardsTests(unittest.TestCase):
    def pause(self, text, at, login="rzvdaniel-bot"):
        return {"author": {"login": login}, "body": text, "createdAt": at, "url": "u"}

    def test_every_pause_the_board_causes_writes_both_lines(self):
        pr = {"number": 7, "state": "MERGED", "closes": True, "mergedAt": "2026-11-29T10:00:00Z"}
        gh = Fake([card(1, body="no section"), card(2, prs=[pr])])
        board.pick_up(gh, cfg())
        bodies = [c[2]["body"] for c in gh.calls if c[0] == "POST" and c[1].endswith("/comments")]
        self.assertEqual(len(bodies), 2)
        for body in bodies:
            first, second = body.split("\n")
            self.assertTrue(first.startswith("Waiting for: ") and second.startswith("To continue: "))

    def test_changes_needed_after_two_rounds_writes_both_lines(self):
        review = lambda n: {"state": "CHANGES_REQUESTED", "body": "x", "createdAt": f"2026-11-2{n}T10:00:00Z", "authorAssociation": "OWNER"}
        pr = {"number": 9, "state": "OPEN", "headRefName": "agent/1-x", "reviews": {"nodes": [review(1), review(2), review(3)]}}
        gh = Fake([card(1, prs=[pr])])
        out = board.pick_up(gh, cfg())
        self.assertEqual(out["moved"], ["rzvdaniel/automaton#1 to Inbox"])
        body = [c[2]["body"] for c in gh.calls if c[0] == "POST" and c[1].endswith("/comments")][0]
        self.assertTrue(body.startswith("Waiting for: ") and "\nTo continue: " in body)

    def test_lists_the_card_oldest_first_and_drops_it_once_it_moves_on(self):
        old = card(1, status="Inbox", comments=[self.pause(board.NOT_SHAPED_COMMENT, "2026-11-26T10:00:00Z")])
        new = card(2, status="Inbox", comments=[self.pause(board.pause_comment("a", "b"), "2026-12-01T10:00:00Z")])
        moved = card(3, status="Inbox", comments=[self.pause(board.NOT_SHAPED_COMMENT, "2026-11-27T10:00:00Z"),
                                                   self.pause("Agent Keeper started this card.", "2026-11-28T10:00:00Z")])
        running = card(4, status="Running", comments=[self.pause(board.NOT_SHAPED_COMMENT, "2026-11-27T10:00:00Z")])
        cards = [new, old, moved, running]
        found = board.waiting_cards({"cards": [dict(c, short=c["repo"].split("/")[-1]) for c in cards]}, cfg())
        self.assertEqual([c["number"] for c in found], [1, 2])
        self.assertTrue(found[0]["waitingFor"] and found[0]["toContinue"])
        self.assertEqual(found[1]["toContinue"], "b")
