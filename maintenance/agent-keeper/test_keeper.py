import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import keeper
import main

RUNNER = "11111111-2222-3333-4444-555555555555"
BASE = {"AUTOMATON_API_URL": "http://api.test", "APP_AUTOMATON_API_KEY": "key", "AGENT_MACHINE_ID": RUNNER, "AGENT_REPO": "acme/widgets"}
SECRET = "AABBCCDDEE1234567890"


def settings(**extra):
    return keeper.Settings(dict(BASE, **extra))




class SettingsTests(unittest.TestCase):
    def test_defaults_and_url(self):
        s = settings()
        self.assertEqual((s.name, s.labels, s.user, s.github_url), ("agent-keeper", "agent", "agent", "https://github.com/acme/widgets"))
        self.assertIsNone(s.missing())

    def test_docker_access_is_off_unless_true(self):
        self.assertFalse(settings().docker)
        self.assertFalse(settings(AGENT_DOCKER_ACCESS="yes").docker)
        self.assertTrue(settings(AGENT_DOCKER_ACCESS="true").docker)
        self.assertNotIn("AK_DOCKER=true", keeper.build_request(settings(), "setup", None)["script"])
        self.assertIn("AK_DOCKER=true\n", keeper.build_request(settings(AGENT_DOCKER_ACCESS="true"), "setup", None)["script"])

    def test_setup_pins_downloads(self):
        text = keeper.read_script("setup")
        self.assertNotIn("releases/latest", text)
        self.assertRegex(text, r"RUNNER_SHA_X64=[0-9a-f]{64}")
        self.assertRegex(text, r"RUNNER_SHA_ARM64=[0-9a-f]{64}")

    def test_repo_url_form_and_org(self):
        self.assertEqual(settings(AGENT_REPO="https://github.com/acme/widgets/").repo, "acme/widgets")
        self.assertEqual(settings(AGENT_REPO="acme").github_url, "https://github.com/acme")

    def test_missing(self):
        self.assertIn("AGENT_MACHINE_ID", keeper.Settings({}).missing())
        self.assertIn("AGENT_REPO", keeper.Settings({"AGENT_MACHINE_ID": RUNNER}).missing())

    def test_rejects_bad_values(self):
        for key, value in (("AGENT_MACHINE_ID", "nope"), ("AGENT_REPO", "a b"), ("AGENT_RUNNER_NAME", "x;rm"), ("AGENT_RUNNER_LABELS", "a,$(id)"), ("AGENT_RUNNER_USER", "Root x")):
            with self.assertRaises(keeper.ConfigError, msg=key):
                settings(**{key: value})

    def test_review_settings_are_gone(self):
        with open(os.path.join(os.path.dirname(__file__), "automaton.json"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("AGENT_REVIEW_CLI", text)
        self.assertNotIn("AGENT_REVIEW_MODEL", text)

    def test_agent_pool_validation_and_migration(self):
        self.assertEqual([a.cli for a in settings(AGENT_POOL="claude:sonnet:opus agy:gemini-4:gemini-4-high").pool], ["claude", "agy"])
        self.assertEqual(settings().pool[0].strong, "opus")
        for bad in ("bash:a:b", "claude:sonnet", "agy:sonnet:x"):
            with self.assertRaises(keeper.ConfigError, msg=bad):
                settings(AGENT_POOL=bad)
        old = settings(AGENT_CLI="claude", AGENT_MODEL="haiku", AGENT_VERIFY_CLI="agy")
        self.assertEqual((old.pool[0].cli, old.pool[0].model), ("claude", "haiku"))
        self.assertIn("Migrated", old.pool_notice)


class BuildTests(unittest.TestCase):
    def test_token_goes_only_to_stdin(self):
        body = keeper.build_request(settings(), "setup", SECRET)
        self.assertEqual(body["stdin"], SECRET + "\n")
        self.assertNotIn(SECRET, json.dumps({k: v for k, v in body.items() if k != "stdin"}))

    def test_settings_are_quoted_into_header(self):
        body = keeper.build_request(settings(AGENT_RUNNER_LABELS="agent,gpu"), "status", None)
        self.assertTrue(body["script"].startswith("AK_USER=agent\nAK_URL=https://github.com/acme/widgets\nAK_NAME=agent-keeper\nAK_LABELS=agent,gpu\nAK_DOCKER=false\n"))
        self.assertIsNone(body["stdin"])

    def test_remove_needs_a_token_and_setup_does_not(self):
        with self.assertRaises(ValueError):
            keeper.build_request(settings(), "remove", None)
        self.assertIsNone(keeper.build_request(settings(), "setup", None)["stdin"])

    def test_bad_token_is_refused(self):
        for bad in ("short", "has space 123456", "a;rm -rf /abc", "x" * 201):
            with self.assertRaises(ValueError):
                keeper.build_request(settings(), "setup", bad)

    def test_token_not_sent_for_status_or_update(self):
        for action in ("status", "update-tools"):
            self.assertIsNone(keeper.build_request(settings(), action, SECRET)["stdin"])

    def test_unknown_action(self):
        with self.assertRaises(ValueError):
            keeper.read_script("../x")


class ScriptTests(unittest.TestCase):
    def test_scripts_parse(self):
        for action in keeper.ACTIONS:
            script = keeper.read_script(action)
            result = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_scripts_never_echo_or_trace_the_token(self):
        for action in keeper.ACTIONS:
            script = keeper.read_script(action)
            self.assertNotIn("set -x", script)
            self.assertNotRegex(script, r"(echo|printf)[^\n]*AK_TOKEN")
            self.assertNotRegex(script, r"--token")

    def test_status_script_runs_locally_without_changing_anything(self):
        script = "AK_USER=nosuchuser_ak\nAK_URL=x\nAK_NAME=x\nAK_LABELS=agent\n" + keeper.read_script("status")
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("registered=no", result.stdout)
        self.assertIn("service=none", result.stdout)
        self.assertEqual(keeper.parse_status(result.stdout)["state"], "not set up")


class BusyProbeTests(unittest.TestCase):
    def test_busy_probe_matches_the_process_name_only(self):
        # The Runner runs the whole script as `bash -c <script>`: `pgrep -f` would match that command line and always say busy.
        script = keeper.read_script("status")
        self.assertIn("pgrep -x Runner.Worker", script)
        self.assertNotIn("pgrep -f", script)


class ParseTests(unittest.TestCase):
    def test_states(self):
        base = "registered=yes\nservice=active\nbusy=no\nlisten"
        self.assertEqual(keeper.parse_status("registered=no")["state"], "not set up")
        self.assertEqual(keeper.parse_status("registered=yes\nservice=inactive")["state"], "offline")
        self.assertEqual(keeper.parse_status("registered=yes\nservice=active\nbusy=yes\nlistening=1")["state"], "busy")
        self.assertEqual(keeper.parse_status("registered=yes\nservice=active\nbusy=no\nlistening=3")["state"], "online, idle")
        self.assertEqual(keeper.parse_status("registered=yes\nservice=active\nbusy=no\nlistening=0")["state"], "starting")

    def test_tools_and_disk(self):
        parsed = keeper.parse_status("registered=yes\nservice=active\ntool_gh=2.1\ntool_claude=\ndisk_total=100\ndisk_used=40\njob=build")
        self.assertEqual(parsed["tools"], {"gh": "2.1"})
        self.assertEqual((parsed["diskTotal"], parsed["diskUsed"], parsed["job"]), (100, 40, "build"))

    def test_scrub(self):
        self.assertEqual(keeper.scrub("a " + SECRET + " b", SECRET), "a *** b")
        self.assertEqual(len(keeper.scrub("x" * 50000, None)), keeper.OUTPUT_LIMIT)


class DiskAndLatestTests(unittest.TestCase):
    def test_two_disks_when_docker_has_its_own(self):
        p = keeper.parse_status("registered=yes\nservice=active\ndisk_total=100\ndisk_used=40\ndocker_path=/mnt/d\ndocker_total=400\ndocker_used=60\nrunner_count=2")
        self.assertEqual((p["diskTotal"], p["diskUsed"], p["dockerPath"], p["dockerTotal"], p["dockerUsed"], p["runners"]), (100, 40, "/mnt/d", 400, 60, 2))
        self.assertIsNone(keeper.parse_status("registered=yes\ndisk_total=1")["dockerTotal"])

    def test_status_reads_agy_since_and_worktrees(self):
        p = keeper.parse_status("registered=yes\nservice=active\nsince=1700000000\ntool_agy=1.5.18\ntool_claude=2.1.3 (Claude Code)\nworktrees=2")
        self.assertEqual((p["since"], p["worktrees"], p["tools"]["agy"]), (1700000000, 2, "1.5.18"))

    def test_latest_versions_ignore_junk_and_failures(self):
        class Opener:
            def open(self, request, timeout):
                if "claude-code" in request.full_url:
                    raise OSError("down")
                import io
                body = {"tag_name": "v2.105.0"} if "cli/cli" in request.full_url else {"tag_name": "<script>"}
                return io.BytesIO(json.dumps(body).encode())
        self.assertEqual(keeper.latest_versions(Opener()), {"gh": "2.105.0"})

    def test_parallel_setting(self):
        self.assertEqual(settings().parallel, "1")
        with self.assertRaises(keeper.ConfigError):
            settings(AGENT_PARALLEL="3")
        self.assertIn("AK_PARALLEL=2", keeper.build_request(settings(AGENT_PARALLEL="2"), "setup", None)["script"])


class MuseSetupTests(unittest.TestCase):
    def test_header_says_whether_the_pool_has_muse(self):
        self.assertIn("AK_MUSE=false\n", keeper.build_request(settings(), "setup", None)["script"])
        pool = keeper.build_request(settings(AGENT_POOL="claude:sonnet:opus muse:muse-spark-1.3:muse-spark-1.3"), "setup", None)
        self.assertIn("AK_MUSE=true\n", pool["script"])

    def test_setup_installs_the_apparmor_profile_only_for_muse(self):
        text = keeper.read_script("setup")
        start = text.index('if [ "${AK_MUSE:-false}" = "true" ]')
        block = text[start:text.index('\nfi\n', start) + 4].replace("/etc/apparmor.d", "$AA")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = tmp.replace("\\", "/")
            aa, bin_dir, log = tmp + "/apparmor.d", tmp + "/bin", tmp + "/log"
            os.makedirs(aa)
            os.makedirs(bin_dir)
            with open(bin_dir + "/apparmor_parser", "w", newline="\n") as handle:
                handle.write('#!/bin/sh\necho "apparmor_parser $*" >> "' + log + '"\n')
            os.chmod(bin_dir + "/apparmor_parser", 0o755)
            head = f'log() {{ echo "== $*"; }}\nhave() {{ command -v "$1" >/dev/null 2>&1; }}\nAK_USER=agent\nAK_HOME=/home/agent\nPATH="{re.sub(r"^([A-Za-z]):", lambda m: "/" + m.group(1).lower(), bin_dir)}:$PATH"\nAA="{aa}"\n'

            def run(muse):
                done = subprocess.run([shutil.which("bash") or "bash", "-s"], input=(head + "AK_MUSE=" + muse + "\n" + block).encode(), capture_output=True)
                return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode(), done.stderr.decode())
            self.assertEqual(run("false").returncode, 0)
            self.assertEqual(os.listdir(aa), [])
            first = run("true")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("profile installed and loaded", first.stdout, first.stderr)
            with open(aa + "/muse") as handle:
                profile = handle.read()
            self.assertIn("profile muse /home/agent/.local/bin/muse-bin-* flags=(unconfined) {\n  userns,\n", profile)
            self.assertIn("include <tunables/global>", profile)
            with open(log) as handle:
                self.assertIn("apparmor_parser -r " + aa + "/muse", handle.read())
            self.assertIn("profile already in place", run("true").stdout)


class Fake(BaseHTTPRequestHandler):
    calls = []
    reply = (200, {"exitCode": 0, "timedOut": False, "output": "== done\nregistered=no", "error": ""})

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.calls.append((self.path, dict(self.headers), body))
        code, payload = Fake.reply
        raw = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TokenProblemTests(unittest.TestCase):
    def test_reports_missing_scope_and_missing_token(self):
        app = main.Keeper(dict(BASE, AGENT_GH_TOKEN="x" * 20, AUTOMATON_APP_DATA_DIR=tempfile.mkdtemp()))
        class G:
            last_headers = None
            def get(self, path):
                self.last_headers = {"X-OAuth-Scopes": "repo, workflow"}
        app.api = G()
        self.assertIn("no project scope", app.token_problem())
        none = main.Keeper(dict(BASE, AUTOMATON_APP_DATA_DIR=tempfile.mkdtemp()))
        self.assertIn("No AGENT_GH_TOKEN", none.token_problem())


class ServerTests(unittest.TestCase):
    def setUp(self):
        Fake.calls = []
        Fake.reply = (200, {"exitCode": 0, "timedOut": False, "output": "== done\nregistered=no\nvalue " + SECRET, "error": ""})
        self.fake = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.fake.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        env = dict(BASE, AUTOMATON_API_URL=f"http://127.0.0.1:{self.fake.server_port}", AUTOMATON_APP_DATA_DIR=self.tmp.name)
        self.app = main.Keeper(env)
        self.http = HTTPServer(("127.0.0.1", 0), main.make_handler(self.app))
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"

    def tearDown(self):
        self.fake.shutdown()
        self.http.shutdown()
        self.tmp.cleanup()

    def post(self, path, body=None, headers=None):
        h = {"X-Agent-Keeper": "1", "Content-Type": "application/json", "X-Automaton-Viewer-Token": "viewer-jwt"}
        h.update(headers or {})
        try:
            with urlopen(Request(self.url + path, data=json.dumps(body or {}).encode(), headers=h, method="POST")) as r:
                return r.status, json.loads(r.read())
        except HTTPError as e:
            return e.code, json.loads(e.read())

    def wait(self):
        for _ in range(200):
            if not self.app.running:
                return
            threading.Event().wait(0.02)

    def test_status_runs_in_request_and_forwards_viewer_token(self):
        code, body = self.post("/api/run/status")
        self.assertEqual(code, 200)
        path, headers, sent = Fake.calls[0]
        self.assertEqual(path, f"/api/server/runners/{RUNNER}/host-exec")
        self.assertEqual(headers["X-Automaton-Viewer-Token"], "viewer-jwt")
        self.assertEqual(headers["Authorization"], "Bearer key")
        self.assertEqual(body["status"]["parsed"]["state"], "not set up")

    def test_setup_token_is_used_once_and_never_stored(self):
        code, _ = self.post("/api/run/setup", {"token": SECRET})
        self.assertEqual(code, 202)
        self.wait()
        self.assertEqual(Fake.calls[0][2]["stdin"], SECRET + "\n")
        self.assertNotIn(SECRET, json.dumps(Fake.calls[0][2]["script"]))
        with open(self.app.path, encoding="utf-8") as handle:
            saved = handle.read()
        self.assertNotIn(SECRET, saved)
        self.assertIn("***", saved)
        with urlopen(self.url + "/api/state") as r:
            self.assertNotIn(SECRET, r.read().decode())

    def test_status_is_read_again_after_a_change(self):
        Fake.reply = (200, {"exitCode": 0, "timedOut": False, "output": "registered=yes\nservice=active\nbusy=no\nlistening=2", "error": ""})
        self.post("/api/run/update-tools")
        self.wait()
        self.assertEqual(len(Fake.calls), 2)
        self.assertEqual(self.app.state["status"]["parsed"]["state"], "online, idle")

    def test_failed_change_leaves_no_old_status(self):
        self.post("/api/run/status")
        Fake.reply = (200, {"exitCode": 1, "timedOut": False, "output": "ERROR", "error": ""})
        self.post("/api/run/update-tools")
        self.wait()
        self.assertIsNone(self.app.state["status"])
        self.assertEqual(len(Fake.calls), 2)

    def test_server_refusal_is_saved_with_its_message(self):
        Fake.reply = (403, {"error": "Host access is turned off."})
        self.post("/api/run/status")
        with urlopen(self.url + "/api/state") as r:
            state = json.loads(r.read())
        self.assertEqual(state["status"]["status"], "forbidden")
        self.assertEqual(state["status"]["message"], "Host access is turned off.")

    def test_header_required_and_unknown_action(self):
        self.assertEqual(self.post("/api/run/status", headers={"X-Agent-Keeper": "0"})[0], 404)
        self.assertEqual(self.post("/api/run/bogus")[0], 404)

    def test_bad_token_is_400_and_nothing_is_sent(self):
        self.assertEqual(self.post("/api/run/remove", {"token": "bad token!"})[0], 400)
        self.assertEqual(self.post("/api/run/remove", {})[0], 400)
        self.assertEqual(Fake.calls, [])

    def test_second_run_while_one_runs_is_409(self):
        self.app.running = {"action": "setup", "startedAt": 0}
        self.assertEqual(self.post("/api/run/status")[0], 409)

    def test_admin_flag_is_display_only(self):
        def state(role):
            h = {"X-Automaton-Viewer-Role": role} if role else {}
            with urlopen(Request(self.url + "/api/state", headers=h)) as r:
                return json.loads(r.read())["admin"]
        self.assertTrue(state("Administrator"))
        self.assertFalse(state("viewer"))
        self.assertFalse(state(None))




    def test_static_files_and_health(self):
        for path in ("/", "/health", "/keeper.js", "/keeper.css", "/ui/app.css", "/ui/app.js"):
            with urlopen(self.url + path) as r:
                self.assertEqual(r.status, 200, path)


class ReadOnlyTests(ServerTests):
    ADMIN = {"X-Automaton-Viewer-Role": "administrator"}

    class Gh:
        """A GitHub that answers the three reads the Machine tab needs."""
        def __init__(self, reject=False):
            self.reject, self.calls = reject, []

        def get(self, path):
            self.calls.append(path)
            if "actions/variables" in path:
                return {"value": json.dumps({"claude": 4102444800})}
            if "agent-issue.yml/runs" in path:
                return {"workflow_runs": [{"run_started_at": "2026-12-01T21:10:00Z"}]}
            return {}

        def graphql(self, query, variables):
            self.calls.append("graphql")
            if self.reject:
                raise main.board.BoardError("GitHub answered HTTP 401 for POST /graphql.")
            return {"repositoryOwner": {"projectV2": {"id": "P"}}}

        def request(self, method, path, body=None):
            return self.get(path)

    def test_removed_endpoints_answer_404(self):
        for path in ("/api/queue", "/api/live?run=5", "/api/verify", "/api/retry", "/api/stop", "/api/pick"):
            for method in ("GET", "POST"):
                req = Request(self.url + path, data=b"{}" if method == "POST" else None, method=method, headers={"X-Agent-Keeper": "1", **self.ADMIN})
                with self.assertRaises(HTTPError, msg=path) as err:
                    urlopen(req)
                self.assertEqual(err.exception.code, 404, path)

    def test_agents_returns_the_pool_with_limited_until_in_one_request(self):
        self.app.settings.gh_token = "x" * 20
        self.app.api = self.Gh()
        with urlopen(self.url + "/api/agents") as r:
            body = json.loads(r.read())
        self.assertTrue(body["ok"])
        self.assertEqual((body["pool"][0]["cli"], body["pool"][0]["limitedUntil"]), ("claude", 4102444800))
        with urlopen(self.url + "/api/agents") as r:
            r.read()
        self.assertEqual(len(self.app.api.calls), 1)  # one request, then cached

    def test_picker_returns_the_last_pass_and_the_token_result(self):
        self.app.settings.gh_token = "x" * 20
        self.app.api = self.Gh()
        with urlopen(self.url + "/api/picker") as r:
            body = json.loads(r.read())
        self.assertEqual((body["token"], body["lastPass"]), ("ok", main.board._ts("2026-12-01T21:10:00Z")))
        self.assertLessEqual(len(self.app.api.calls), 4)
        self.app.cache.clear()
        self.app.api = self.Gh(reject=True)
        with urlopen(self.url + "/api/picker") as r:
            body = json.loads(r.read())
        self.assertEqual((body["token"], body["lastPass"]), ("rejected", None))

    def test_picker_keeps_the_last_waiting_reason_with_its_time(self):
        self.app.settings.gh_token = "x" * 20
        self.app.api = self.Gh()
        self.app.record_wait({"waiting": "limit", "message": "Claude Code is at its usage limit.", "picked": ""})
        with urlopen(self.url + "/api/picker") as r:
            body = json.loads(r.read())
        self.assertEqual((body["lastWait"]["reason"], body["lastWait"]["message"]), ("limit", "Claude Code is at its usage limit."))
        self.assertGreater(body["lastWait"]["at"], 0)
        self.app.record_wait({"picked": "automaton#1", "waiting": None})
        self.app.cache.clear()
        with urlopen(self.url + "/api/picker") as r:
            self.assertIsNone(json.loads(r.read())["lastWait"])

    def test_page_shows_the_waiting_reason_and_the_release_check(self):
        with open(os.path.join(os.path.dirname(__file__), "keeper.js"), encoding="utf-8") as handle:
            script = handle.read()
        for needle in ("Waiting for the release check of", "Not picking up (", "Release checks took"):
            self.assertIn(needle, script)

    def test_waiting_endpoint_lists_cards_with_both_lines(self):
        self.app.settings.gh_token = "x" * 20
        cards = [{"short": "automaton", "repo": "rzvdaniel/automaton", "number": 5, "title": "T", "url": "u", "status": "Inbox", "open": True,
                  "comments": [{"author": {"login": "rzvdaniel-bot"}, "body": "Waiting for: a\nTo continue: b", "createdAt": "2026-12-01T10:00:00Z"}]}]
        original = main.board.load_board
        main.board.load_board = lambda gh, config: {"cards": cards}
        try:
            self.app.api = self.Gh()
            with urlopen(self.url + "/api/waiting") as r:
                body = json.loads(r.read())
        finally:
            main.board.load_board = original
        self.assertEqual((body["cards"][0]["waitingFor"], body["cards"][0]["toContinue"]), ("a", "b"))
        self.assertIn("Waiting for you", open(os.path.join(os.path.dirname(__file__), "keeper.js"), encoding="utf-8").read())

    def test_picker_line_says_when_the_board_is_larger_than_what_is_read(self):
        self.assertEqual(main.board.unread_note(5000, 3000), "board has 5000 cards, only 3000 are read")
        self.assertEqual(main.board.unread_note(250, 3000), "")

    def test_picker_without_the_secret_says_so(self):
        with urlopen(self.url + "/api/picker") as r:
            body = json.loads(r.read())
        self.assertEqual(body["token"], "missing")

    def test_nightly_endpoint_without_token(self):
        with urlopen(self.url + "/api/nightly") as r:
            self.assertEqual(json.loads(r.read()), {"ok": True, "last": None})

    def test_manifest_has_no_verify(self):
        here = os.path.dirname(os.path.abspath(__file__))
        manifest = json.load(open(os.path.join(here, "automaton.json"), encoding="utf-8"))
        names = [x["name"] for x in manifest["application"]["schedules"]]
        self.assertEqual(names, ["Pick up", "Nightly check"])
        self.assertNotIn("VERIFY_ENABLED", [x["name"] for x in manifest["application"]["settings"]])
        self.assertFalse(os.path.exists(os.path.join(here, "actions", "verify")))

    def test_page_has_machine_and_setup_tabs_and_no_queue_or_extra_buttons(self):
        here = os.path.dirname(os.path.abspath(__file__))
        html = open(os.path.join(here, "index.html"), encoding="utf-8").read()
        js = open(os.path.join(here, "keeper.js"), encoding="utf-8").read()
        self.assertEqual(re.findall(r'data-tab="(\w+)"', html), ["machine", "setup"])
        self.assertIn('tab = "machine"', js)
        self.assertIn('TABS.indexOf(name) >= 0 ? name : "machine"', js)  # an old #queue address opens Machine
        for gone in ("api/queue", "api/retry", "api/stop", "api/live", "api/verify", "api/pick\"", "pick-run-now", "verify-now", "data-again", "data-watch"):
            self.assertNotIn(gone, js)


class PickNowTests(ServerTests):
    def make(self):
        self.app.wrong_delay = 0
        code, body = self.post("/api/pick-token", {}, {"X-Automaton-Viewer-Role": "administrator"})
        self.assertEqual(code, 200)
        return body["token"]

    def pick(self, auth):
        h = {"Authorization": auth} if auth else {}
        try:
            with urlopen(Request(self.url + "/api/pick-now", data=b"{}", headers=h, method="POST")) as r:
                return r.status, json.loads(r.read())
        except HTTPError as e:
            return e.code, json.loads(e.read())

    def test_token_needs_an_administrator_and_is_stored_hashed(self):
        self.app.wrong_delay = 0
        self.assertEqual(self.post("/api/pick-token")[0], 403)
        token = self.make()
        with open(self.app.path, encoding="utf-8") as handle:
            saved = handle.read()
        self.assertNotIn(token, saved)
        self.assertIn("pickTokenHash", saved)

    def test_wrong_or_missing_token_is_401_and_picks_nothing(self):
        self.assertEqual(self.pick("Bearer nope")[0], 401)  # no token made yet
        self.make()
        self.assertEqual(self.pick("Bearer nope")[0], 401)
        self.assertEqual(self.pick(None)[0], 401)

    def test_right_token_runs_pick_up(self):
        token = self.make()
        self.app.settings.gh_token = "x" * 20
        called = []
        original = main.board.pick_up
        main.board.pick_up = lambda gh, config: called.append(1) or {"picked": "a/b#1", "message": "Picked a/b#1.", "moved": []}
        self.app.api = object()
        try:
            code, body = self.pick("Bearer " + token)
        finally:
            main.board.pick_up = original
        self.assertEqual((code, body["picked"], called), (200, "a/b#1", [1]))

    def test_new_token_replaces_the_old(self):
        old = self.make()
        self.make()
        self.assertEqual(self.pick("Bearer " + old)[0], 401)

    def test_manifest_opens_pick_now_path(self):
        from pathlib import Path
        manifest = json.loads((Path(__file__).resolve().parent / "automaton.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["application"]["openPaths"], ["/api/pick-now"])








if __name__ == "__main__":
    unittest.main()


class ActionFolderTest(unittest.TestCase):
    """An Action only gets its own folder: every entrypoint must import from an empty directory."""

    def test_each_action_imports_alone(self):
        import sys
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions")
        for name in sorted(os.listdir(root)):
            src = os.path.join(root, name)
            if not os.path.isfile(os.path.join(src, "main.py")):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                dst = os.path.join(tmp, name)
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "test_*.py"))
                code = ("import importlib.util,sys,os;sys.path.insert(0,os.path.dirname(sys.argv[1]));s=importlib.util.spec_from_file_location('m',sys.argv[1]);"
                        "m=importlib.util.module_from_spec(s);s.loader.exec_module(m)")
                r = subprocess.run([sys.executable, "-c", code, os.path.join(dst, "main.py")], cwd=tmp, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")

    def test_shared_modules_match_pick(self):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions")
        for f in ("board.py", "nightly.py"):
            with open(os.path.join(root, "pick", f)) as a, open(os.path.join(root, "nightly", f)) as b:
                self.assertEqual(a.read(), b.read(), f"actions/nightly/{f} must equal actions/pick/{f}")
