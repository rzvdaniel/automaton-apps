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


class VerifySettingsTests(unittest.TestCase):
    def test_config_forwards_verify_settings(self):
        app = main.Keeper(dict(BASE, AGENT_GH_TOKEN="x" * 20, VERIFY_ENABLED="false", AUTOMATON_APP_DATA_DIR=tempfile.mkdtemp()))
        c = app.config()
        self.assertFalse(c.verify_enabled)
        self.assertEqual((c.api_base_url, c.api_key), ("http://api.test", "key"))

    def test_bad_verify_enabled_is_rejected(self):
        with self.assertRaises(keeper.ConfigError):
            settings(VERIFY_ENABLED="maybe")

    def test_verify_action_board_is_a_copy_of_pick(self):
        here = os.path.dirname(os.path.abspath(__file__))
        read = lambda d: open(os.path.join(here, "actions", d, "board.py"), "rb").read()
        self.assertEqual(read("verify"), read("pick"))

    def test_verify_action_runs_from_its_own_folder(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("main.py", "board.py"):
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(open(os.path.join(here, "actions", "verify", name), "rb").read())
            out = subprocess.run(["python3", os.path.join(tmp, "main.py")], capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertNotIn("ModuleNotFoundError", out.stderr)
        self.assertIn("AGENT_GH_TOKEN", out.stderr)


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

    def test_run_again_needs_an_administrator_and_the_header(self):
        self.assertEqual(self.post("/api/retry", {"repo": "a/b", "number": 1})[0], 403)
        self.assertEqual(self.post("/api/retry", {"repo": "a/b", "number": 1}, {"X-Automaton-Viewer-Role": "administrator", "X-Agent-Keeper": "0"})[0], 404)

    def test_run_again_without_the_github_secret_says_so(self):
        code, body = self.post("/api/retry", {"repo": "a/b", "number": 1}, {"X-Automaton-Viewer-Role": "administrator"})
        self.assertEqual(code, 400)
        self.assertIn("AGENT_GH_TOKEN", body["message"])

    def test_queue_without_the_secret_is_a_message_not_an_error(self):
        with urlopen(self.url + "/api/queue") as r:
            body = json.loads(r.read())
        self.assertFalse(body["ok"])
        self.assertIn("AGENT_GH_TOKEN", body["message"])

    def test_static_files_and_health(self):
        for path in ("/", "/health", "/keeper.js", "/keeper.css", "/ui/app.css", "/ui/app.js"):
            with urlopen(self.url + path) as r:
                self.assertEqual(r.status, 200, path)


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


class PickRunNowTests(ServerTests):
    ADMIN = {"X-Automaton-Viewer-Role": "administrator"}

    def test_only_an_administrator_can_run_it(self):
        self.assertEqual(self.post("/api/pick")[0], 403)

    def test_runs_the_pass_and_reports_the_result(self):
        self.app.settings.gh_token = "x" * 20
        self.app.api = type("G", (), {})()
        orig = main.board.pick_up
        main.board.pick_up = lambda gh, config, runner_ok=None: {"picked": "", "message": "An agent:go issue is open; nothing to pick.", "moved": []}
        try:
            code, body = self.post("/api/pick", {}, self.ADMIN)
            self.assertEqual((code, body["message"]), (200, "An agent:go issue is open; nothing to pick."))
            main.board.pick_up = lambda gh, config, runner_ok=None: {"picked": "rzvdaniel/automaton#7", "message": "", "moved": []}
            self.assertEqual(self.post("/api/pick", {}, self.ADMIN)[1]["message"], "Picked rzvdaniel/automaton#7.")
            self.assertTrue(self.app.pick_lock.acquire(blocking=False))  # released after each pass
            self.assertEqual(self.post("/api/pick", {}, self.ADMIN)[0], 409)
            self.app.pick_lock.release()
        finally:
            main.board.pick_up = orig


class LiveTests(unittest.TestCase):
    def test_request_checks_the_run_id_and_reads_only(self):
        body = keeper.build_live_request(settings(), "123")
        self.assertIn("AK_RUN=123", body["script"])
        self.assertIn("agent-runs", body["script"])
        for bad in ("", "1;rm -rf /", "../x", None):
            with self.assertRaises(ValueError):
                keeper.build_live_request(settings(), bad)

    def test_mask_hides_tokens_and_secret_values(self):
        text = "git push ghp_" + "a" * 30 + " and gho_" + "b" * 20 + " Authorization: Bearer abcdefghijklmnop1 mine=SuperSecretValue1"
        out = keeper.mask(text, ("SuperSecretValue1",))
        for leaked in ("ghp_", "gho_", "abcdefghijklmnop1", "SuperSecretValue1"):
            self.assertNotIn(leaked, out)

    def test_parse_live_keeps_200_lines_marks_commands_and_masks(self):
        rows = "\n".join(f"12:00:{i % 60:02d} line {i}" for i in range(250)) + "\n12:01:00 $ pytest -q\n12:01:01 ghs_" + "c" * 25
        out = keeper.parse_live('json={"step":"implement","files":3,"added":10,"removed":2,"testsPassed":1,"testsRunning":1}\n---\n' + rows)
        self.assertEqual((out["step"], out["files"], len(out["lines"])), ("implement", 3, 200))
        self.assertTrue(out["lines"][-2]["cmd"])
        self.assertNotIn("ghs_", json.dumps(out))

    def test_parse_live_survives_garbage(self):
        out = keeper.parse_live('json={nope\n---\n')
        self.assertEqual((out["step"], out["lines"], out["found"]), (None, [], False))


class LiveServerTests(ServerTests):
    ADMIN = {"X-Automaton-Viewer-Role": "administrator"}

    def get(self, path, headers=None):
        h = {"X-Automaton-Viewer-Token": "viewer-jwt"}
        h.update(headers or {})
        try:
            with urlopen(Request(self.url + path, headers=h)) as r:
                return r.status, json.loads(r.read())
        except HTTPError as e:
            return e.code, json.loads(e.read())

    def test_live_is_for_administrators_and_masks_the_saved_token(self):
        self.app.settings.gh_token = "tok_" + "z" * 20
        Fake.reply = (200, {"exitCode": 0, "output": 'json={"step":"pr"}\n---\n10:00:00 $ echo ' + self.app.settings.gh_token, "error": ""})
        self.assertEqual(self.get("/api/live?run=5")[0], 403)
        code, body = self.get("/api/live?run=5", self.ADMIN)
        self.assertEqual((code, body["step"]), (200, "pr"))
        self.assertNotIn("zzzz", json.dumps(body))
        self.assertEqual(self.get("/api/live?run=x", self.ADMIN)[0], 400)

    def test_stop_needs_an_administrator_and_valid_numbers(self):
        self.assertEqual(self.post("/api/stop", {"repo": "a/b", "number": 1, "run": 2})[0], 403)
        self.assertEqual(self.post("/api/stop", {"repo": "a/b", "number": "1", "run": 2}, self.ADMIN)[0], 400)


if __name__ == "__main__":
    unittest.main()
