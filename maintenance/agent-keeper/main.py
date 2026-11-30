"""Agent Keeper: turns a Runner machine into a GitHub Actions agent machine through runner:host-exec, from one page.

An administrator starts each run on the page; the platform checks that person and the approval on every call. The app keeps
no token: a registration or removal token goes to the script once, on standard input.
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import keeper

try:
    import board
except ImportError:  # from the source folder, before the build copies it
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions", "pick"))
    import board

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/keeper.js": ("keeper.js", "text/javascript; charset=utf-8"), "/keeper.css": ("keeper.css", "text/css; charset=utf-8"),
    "/ui/app.css": ("ui/app.css", "text/css; charset=utf-8"), "/ui/app.js": ("ui/app.js", "text/javascript; charset=utf-8"),
}
CODES = {"ok": 200, "not_approved": 403, "forbidden": 403, "not_found": 404, "conflict": 409, "invalid": 400, "no_key": 403, "not_configured": 404}


def log(text: str) -> None:
    print(text, flush=True)


class Keeper:
    def __init__(self, env=None):
        self.settings = keeper.Settings(env)
        self.path = os.path.join((env or os.environ).get("AUTOMATON_APP_DATA_DIR", "data"), "state.json")
        self.lock = threading.Lock()
        self.running = None  # {"action", "startedAt"} while a script runs
        self.state = self.load()
        self.cache = {}  # name -> (time, value): the queue for 30 seconds, the newest tool versions for an hour
        self.api = None  # replaced in tests
        self.pick_lock = threading.Lock()  # one pick-up pass at a time, whoever asks
        self.wrong_delay = 2.0  # seconds a wrong pick-now token waits for its answer

    def load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as handle:
                state = json.load(handle)
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".tmp", "w", encoding="utf-8") as handle:
                json.dump(self.state, handle)
            os.replace(self.path + ".tmp", self.path)
        except OSError as error:
            log(f"Could not save the last result: {type(error).__name__}")

    def view(self, admin: bool) -> dict:
        with self.lock:
            last = {k: v for k, v in (self.state.get("last") or {}).items() if k in keeper.ACTIONS}
            return {"admin": admin, "missing": self.settings.missing(), "running": self.running, "last": last,
                    "status": self.state.get("status"), "parallel": int(self.settings.parallel), "board": self.settings.board,
                    "agents": self.settings.agent_choice, "repos": self.settings.repos.replace(",", " ").split(), "hasToken": bool(self.settings.gh_token), "inAutomaton": self.settings.in_automaton, "pickToken": bool(self.state.get("pickTokenHash")),
                    "config": {"repo": self.settings.repo, "name": self.settings.name, "labels": self.settings.labels, "user": self.settings.user, "docker": self.settings.docker}}

    def config(self):
        return board.Config.from_env({"AGENT_GH_TOKEN": self.settings.gh_token, "AGENT_BOARD": self.settings.board, "AGENT_REPOS": self.settings.repos,
                                      "AGENT_PARALLEL": self.settings.parallel, "AGENT_REPO": self.settings.repo,
                                      "VERIFY_ENABLED": self.settings.verify_enabled, "AUTOMATON_API_URL": self.settings.api_base_url,
                                      "APP_AUTOMATON_API_KEY": self.settings.api_key,
                                      **self.settings.agent_choice})

    def cached(self, name: str, ttl: float, make):
        with self.lock:
            hit = self.cache.get(name)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        value = make()
        with self.lock:
            self.cache[name] = (time.time(), value)
        return value

    def queue(self) -> dict:
        """The Queue tab's data from GitHub, kept for 30 seconds. A failure becomes a message, never a stack trace."""
        def make():
            try:
                config = self.config()
                return {"ok": True, "data": board.snapshot(self.api or board.GitHub(config.token), config)}
            except board.BoardError as error:
                return {"ok": False, "message": str(error)}
        return self.cached("queue", 30, make)

    def token_problem(self) -> str | None:
        """Why the saved token cannot pick up (a missing scope), or None. Checked once an hour; an unreachable GitHub says nothing."""
        if not self.settings.gh_token:
            return "No AGENT_GH_TOKEN secret is saved, so Pick up cannot work. Save a token with the project, repo and workflow scopes."
        def make():
            try:
                return board.scope_problem(board.token_scopes(self.api or board.GitHub(self.settings.gh_token)))
            except board.BoardError:
                return None
        return self.cached("scopes", 3600, make)

    def latest(self) -> dict:
        return self.cached("latest", 3600, keeper.latest_versions)

    def sync_repo_variables(self) -> None:
        if not self.settings.gh_token or "/" not in self.settings.repo:
            return
        try:
            errors = keeper.sync_repo_variables(board.GitHub(self.settings.gh_token, timeout=15), self.settings.repo, self.settings.agent_choice)
            if errors:
                log("Could not sync some repo variables: " + "; ".join(errors))
            else:
                with self.lock:
                    self.cache.pop("repo_variables", None)
        except Exception as error:
            log(f"Could not sync repo variables: {type(error).__name__}")

    def repo_variables(self) -> dict:
        """Agent role variables read back from AGENT_REPO, kept for 30 seconds."""
        def make():
            if not self.settings.gh_token or "/" not in self.settings.repo:
                return {"ok": False, "variables": {}}
            try:
                variables = keeper.read_repo_variables(board.GitHub(self.settings.gh_token, timeout=15), self.settings.repo)
                return {"ok": True, "variables": variables}
            except board.BoardError as error:
                return {"ok": False, "error": str(error), "variables": {}}
        return self.cached("repo_variables", 30, make)

    def run_again(self, repo: str, number) -> tuple[int, dict]:
        if not isinstance(number, int) or not isinstance(repo, str):
            return 400, {"status": "invalid", "message": "Say which card."}
        try:
            config = self.config()
            message = board.retry(self.api or board.GitHub(config.token), config, repo, number)
        except board.BoardError as error:
            return 400, {"status": "invalid", "message": str(error)}
        with self.lock:
            self.cache.pop("queue", None)
        log(f"run again {repo}#{number}")
        return 200, {"status": "ok", "message": message}

    def new_pick_token(self) -> str:
        """Makes the token for pick-now, keeps only its hash and returns the token once. A new one replaces the old."""
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.state["pickTokenHash"] = hashlib.sha256(token.encode()).hexdigest()
        self.save()
        log("pick-now token created")
        return token

    def pick_now(self, header: str | None) -> tuple[int, dict]:
        """The same pass as the Pick up Action, for a caller holding the pick-now token (the end of an agent run)."""
        with self.lock:
            saved = self.state.get("pickTokenHash")
        given = header[7:].strip() if header and header[:7].lower() == "bearer " else ""
        ok = bool(saved) and hmac.compare_digest(hashlib.sha256(given.encode()).hexdigest(), saved)
        if not ok:
            time.sleep(self.wrong_delay)  # a delay after each wrong try
            return 401, {"status": "unauthorized", "message": "Wrong or missing token."}
        if not self.settings.gh_token:
            return 400, {"status": "invalid", "message": "No AGENT_GH_TOKEN secret is saved."}
        if not self.pick_lock.acquire(blocking=False):
            return 409, {"status": "conflict", "message": "A pick up is already running."}
        try:
            config = self.config()
            result = board.pick_up(self.api or board.GitHub(config.token), config)
        except board.BoardError as error:
            return 502, {"status": "error", "message": str(error)}
        finally:
            self.pick_lock.release()
        with self.lock:
            self.cache.pop("queue", None)
        log(f"pick-now: {result.get('picked') or 'nothing picked'}")
        return 200, {"status": "ok", **result}

    def live(self, run_id: str, viewer: str | None) -> tuple[int, dict]:
        """One run's progress and last output lines, read from the machine and masked; the platform checks the viewer."""
        try:
            body = keeper.build_live_request(self.settings, run_id)
        except ValueError as error:
            return 400, {"status": "invalid", "message": str(error)}
        if self.settings.missing():
            return 400, {"status": "invalid", "message": self.settings.missing()}
        status, data, message = keeper.host_exec(self.settings, body, viewer, 30)
        if status != "ok" or not isinstance(data, dict):
            return CODES.get(status, 502), {"status": status, "message": message or "The machine could not be read."}
        secrets = (self.settings.gh_token, self.settings.api_key, viewer or "")
        return 200, {"status": "ok", **keeper.parse_live(data.get("output") or "", secrets)}

    def stop(self, repo, number, run_id) -> tuple[int, dict]:
        if not isinstance(number, int) or isinstance(number, bool) or not isinstance(repo, str) or not isinstance(run_id, int) or isinstance(run_id, bool):
            return 400, {"status": "invalid", "message": "Say which run."}
        try:
            config = self.config()
            message = board.stop_run(self.api or board.GitHub(config.token), config, repo, number, run_id)
        except board.BoardError as error:
            return 400, {"status": "invalid", "message": str(error)}
        with self.lock:
            self.cache.pop("queue", None)
        log(f"stop run {run_id} {repo}#{number}")
        return 200, {"status": "ok", "message": message}

    def pick_run_now(self) -> tuple[int, dict]:
        """Run now on the Queue page: the same pass as the Pick up schedule, once at a time (a pass already running answers 409)."""
        if not self.settings.gh_token:
            return 400, {"status": "invalid", "message": "No AGENT_GH_TOKEN secret is saved."}
        if not self.pick_lock.acquire(blocking=False):
            return 409, {"status": "conflict", "message": "A pick up is already running."}
        try:
            config = self.config()
            result = board.pick_up(self.api or board.GitHub(config.token), config)
        except board.BoardError as error:
            return 502, {"status": "error", "message": str(error)}
        finally:
            self.pick_lock.release()
        with self.lock:
            self.cache.pop("queue", None)
        log(f"pick up now: {result.get('picked') or 'nothing picked'}")
        return 200, {"status": "ok", "picked": result.get("picked") or "",
                     "message": ("Picked " + result["picked"] + ".") if result.get("picked") else result.get("message") or "Nothing to pick."}

    def verify_now(self) -> tuple[int, dict]:
        try:
            config = self.config()
            result = board.verify(self.api or board.GitHub(config.token), config, force=True)
        except board.BoardError as error:
            return 400, {"status": "invalid", "message": str(error)}
        with self.lock:
            self.cache.pop("queue", None)
        log(f"verify now: {result.get('message', '')}")
        if not result.get("started"):
            return 409, {"status": "conflict", "message": result.get("message", "")}
        return 200, {"status": "ok", "message": result.get("message", "")}

    def start(self, action: str, token: str | None, viewer: str | None) -> tuple[int, dict]:
        """Validates and starts one run. Status runs in the request; the others in a thread (they take minutes)."""
        if action not in keeper.ACTIONS:
            return 404, {"error": "Not found"}
        if self.settings.missing():
            return 400, {"status": "invalid", "message": self.settings.missing()}
        try:
            body = keeper.build_request(self.settings, action, token)
        except ValueError as error:
            return 400, {"status": "invalid", "message": str(error)}
        with self.lock:
            if self.running:
                return 409, {"status": "conflict", "message": f"{self.running['action']} is still running."}
            self.running = {"action": action, "startedAt": time.time()}
        if action == "status":
            self.run(action, body, token, viewer)
            return 200, self.view(True)
        threading.Thread(target=self.run, args=(action, body, token, viewer), daemon=True).start()
        return 202, self.view(True)

    def refresh_status(self, viewer: str | None) -> None:
        """Reads the machine again after a change, so the page never shows the state from before it. A failure leaves no status."""
        try:
            started = time.time()
            status, data, message = keeper.host_exec(self.settings, keeper.build_request(self.settings, "status", None), viewer, keeper.TIMEOUTS["status"] + 240)
            if status == "ok" and isinstance(data, dict) and data.get("exitCode") == 0:
                result = {"at": started, "endedAt": time.time(), "status": "ok", "message": None, "exitCode": 0, "timedOut": False, "output": ""}
                with self.lock:
                    self.state["status"] = dict(result, parsed=keeper.parse_status(data.get("output") or ""))
        except Exception as error:  # the run itself already succeeded
            log(f"status after run failed: {type(error).__name__}")

    def run(self, action: str, body: dict, token: str | None, viewer: str | None) -> None:
        started = time.time()
        try:
            status, data, message = keeper.host_exec(self.settings, body, viewer, keeper.TIMEOUTS[action] + 240)
        except Exception as error:  # a bug must never leave the app stuck on "running"
            status, data, message = "error", None, f"The run failed: {type(error).__name__}."
        result = {"at": started, "endedAt": time.time(), "status": status, "message": message, "exitCode": None, "timedOut": False, "output": ""}
        if status == "ok" and isinstance(data, dict):
            result.update(exitCode=data.get("exitCode"), timedOut=bool(data.get("timedOut")),
                          output=keeper.scrub("\n".join(x for x in (data.get("output"), data.get("error")) if x), token))
        with self.lock:
            if action == "status":
                self.state["status"] = dict(result, parsed=keeper.parse_status(result["output"]) if result["exitCode"] == 0 else None, output="")
            else:
                self.state.setdefault("last", {})[action] = result
                self.state["status"] = None  # what it said before this run is no longer true
        if action != "status" and status == "ok" and result["exitCode"] == 0:
            self.refresh_status(viewer)
        with self.lock:
            self.running = None
        self.save()
        log(f"{action}: {status} exit={result['exitCode']}")  # never the output or the input


def make_handler(app: Keeper):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AgentKeeper"

        def log_message(self, format, *args):
            pass

        def send_body(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status: int, payload: dict) -> None:
            self.send_body(status, json.dumps(payload).encode(), "application/json")

        def admin(self) -> bool:  # display only; the server checks the viewer token on every host command
            return app.settings.in_automaton and (self.headers.get("X-Automaton-Viewer-Role") or "").lower() == "administrator"

        def do_POST(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/pick-now":  # called by CI, so no page header; the bearer token is the proof
                return self.json(*app.pick_now(self.headers.get("Authorization")))
            if not path.startswith("/api/") or self.headers.get("X-Agent-Keeper") != "1":
                return self.json(404, {"error": "Not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(max(0, min(length, 4000))).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                body = {}
            if path == "/api/pick-token":  # shown once; under Automaton only an administrator, standalone the app's own login decides
                if app.settings.in_automaton and not self.admin():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can create the token."})
                return self.json(200, {"status": "ok", "token": app.new_pick_token()})
            if path == "/api/retry":  # the GitHub token acts here, so the platform's administrator role is required
                if not self.admin():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can run a card again."})
                body = body if isinstance(body, dict) else {}
                return self.json(*app.run_again(body.get("repo"), body.get("number")))
            if path == "/api/stop":  # the GitHub token acts here, so the platform's administrator role is required
                if not self.admin():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can stop a run."})
                body = body if isinstance(body, dict) else {}
                return self.json(*app.stop(body.get("repo"), body.get("number"), body.get("run")))
            if path == "/api/pick":
                if not self.admin():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can run Pick up."})
                return self.json(*app.pick_run_now())
            if path == "/api/verify":
                if not self.admin():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can start verification."})
                return self.json(*app.verify_now())
            if not path.startswith("/api/run/"):
                return self.json(404, {"error": "Not found"})
            token = body.get("token") if isinstance(body, dict) and isinstance(body.get("token"), str) else None
            code, payload = app.start(path[len("/api/run/"):], (token or "").strip() or None, self.headers.get("X-Automaton-Viewer-Token"))
            self.json(code, payload)

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/health":
                return self.send_body(200, b"ok", "text/plain")
            if path == "/api/queue":
                return self.json(200, app.queue())
            if path == "/api/live":  # the output of a run: administrators only
                if not self.admin():
                    return self.json(403, {"status": "forbidden", "message": "Only a system administrator can watch a run."})
                run = (parse_qs(urlsplit(self.path).query).get("run") or [""])[0]
                return self.json(*app.live(run, self.headers.get("X-Automaton-Viewer-Token")))
            if path == "/api/token":
                return self.json(200, {"problem": app.token_problem()})
            if path == "/api/latest":
                return self.json(200, app.latest())
            if path == "/api/repo-variables":
                return self.json(200, app.repo_variables())
            if path == "/api/state":
                return self.json(200, app.view(self.admin()))
            entry = STATIC.get(path)
            if not entry:
                return self.json(404, {"error": "Not found"})
            try:
                with open(os.path.join(HERE, entry[0]), "rb") as handle:
                    return self.send_body(200, handle.read(), entry[1])
            except OSError:
                return self.json(404, {"error": "Not found"})

    return Handler


def main() -> int:
    try:
        app = Keeper()
    except keeper.ConfigError as error:
        print(f"Invalid setting: {error}", file=sys.stderr)
        return 2
    port = int(os.environ.get("AUTOMATON_PORT", "8080"))
    threading.Thread(target=app.sync_repo_variables, daemon=True).start()
    log(f"Agent Keeper listening on port {port}")
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(app)).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
