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
from urllib.parse import urlsplit

import keeper

try:
    import board
    import nightly
except ImportError:  # from the source folder, before the build copies it
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions", "pick"))
    import board
    import nightly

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
        self.cache = {}  # name -> (time, value): the agents and the picker for 30 seconds, the newest tool versions for an hour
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
                    "pool": [{"cli": a.cli, "model": a.model, "strong": a.strong} for a in self.settings.pool], "poolNotice": self.settings.pool_notice, "repos": self.settings.repos.replace(",", " ").split(), "hasToken": bool(self.settings.gh_token), "inAutomaton": self.settings.in_automaton, "pickToken": bool(self.state.get("pickTokenHash")),
                    "config": {"repo": self.settings.repo, "name": self.settings.name, "labels": self.settings.labels, "user": self.settings.user, "docker": self.settings.docker}}

    def config(self):
        return board.Config.from_env({"AGENT_GH_TOKEN": self.settings.gh_token, "AGENT_BOARD": self.settings.board, "AGENT_REPOS": self.settings.repos,
                                      "AGENT_PARALLEL": self.settings.parallel, "AGENT_REPO": self.settings.repo,
                                      **self.settings.agent_env})

    def cached(self, name: str, ttl: float, make):
        with self.lock:
            hit = self.cache.get(name)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        value = make()
        with self.lock:
            self.cache[name] = (time.time(), value)
        return value

    def agents(self) -> dict:
        """The pool with its limits (one GitHub request), kept for 30 seconds. A failure becomes a message, never a stack trace."""
        def make():
            try:
                config = self.config()
                pool = board.limit_states(config, board.read_limits(self.api or board.GitHub(config.token), config), time.time())
                return {"ok": True, "pool": pool, "poolNotice": config.pool_notice}
            except board.BoardError as error:
                return {"ok": False, "message": str(error), "pool": []}
        return self.cached("agents", 30, make)

    def picker(self) -> dict:
        """The picker line: when the last agent-issue.yml run started and whether GitHub accepts the token for the board (two requests at most), kept for 30 seconds."""
        def make():
            if not self.settings.gh_token:
                return {"ok": True, "lastPass": None, "token": "missing", "message": "No AGENT_GH_TOKEN secret is saved."}
            try:
                config = self.config()
                gh = self.api or board.GitHub(config.token)
                accepted = board.board_readable(gh, config)
                total = board.board_total(gh, config) if accepted else 0
                return {"ok": True, "lastPass": board.last_agent_run(gh, config) if accepted else None,
                        "token": "ok" if accepted else "rejected", "message": "" if accepted else "GitHub token rejected",
                        "unread": board.unread_note(total, board.MAX_CARDS),
                        "release": board.verify_report(board.verify_runs(gh, config)) if accepted else None,
                        "lastWait": self.state.get("lastWait")}
            except board.BoardError as error:
                return {"ok": False, "lastPass": None, "token": "unknown", "message": str(error)}
        return self.cached("picker", 30, make)

    def waiting(self) -> dict:
        """The cards waiting for the owner, each with what it waits for and what restarts it, kept for 30 seconds."""
        def make():
            if not self.settings.gh_token:
                return {"ok": True, "cards": []}
            try:
                config = self.config()
                return {"ok": True, "cards": board.waiting_cards(board.load_board(self.api or board.GitHub(config.token), config), config)}
            except board.BoardError as error:
                return {"ok": False, "message": str(error), "cards": []}
        return self.cached("waiting", 30, make)

    def nightly(self) -> dict:
        """The last nightly full check (release, passed, failed or running, run link), kept for 30 seconds."""
        def make():
            if not self.settings.gh_token:
                return {"ok": True, "last": None}
            try:
                config = self.config()
                return {"ok": True, "last": nightly.last_result(self.api or board.GitHub(config.token), config)}
            except board.BoardError as error:
                return {"ok": False, "last": None, "message": str(error)}
        return self.cached("nightly", 30, make)

    def catch_up_nightly(self) -> None:
        """Starts a missed night on start: the last 02:00 UTC passed without a dispatch. A release that already has a passed or running full check starts nothing."""
        if not self.settings.gh_token:
            return
        try:
            config = self.config()
            gh = self.api or board.GitHub(config.token)
            if nightly.due(nightly.read_record(gh, config), time.time()):
                log("nightly: " + nightly.nightly(gh, config)["message"])
        except board.BoardError as error:
            log(f"nightly catch-up failed: {error}")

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

    def new_pick_token(self) -> str:
        """Makes the token for pick-now, keeps only its hash and returns the token once. A new one replaces the old."""
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.state["pickTokenHash"] = hashlib.sha256(token.encode()).hexdigest()
        self.save()
        log("pick-now token created")
        return token

    def record_wait(self, result: dict) -> None:
        """Keeps the last reason a pass picked nothing, with its time, until a pass picks a card."""
        with self.lock:
            if result.get("waiting"):
                self.state["lastWait"] = {"reason": result["waiting"], "message": result.get("message", ""), "at": time.time()}
            elif result.get("picked"):
                self.state.pop("lastWait", None)
        self.save()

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
        self.record_wait(result)
        with self.lock:
            self.cache.pop("agents", None)
            self.cache.pop("picker", None)
        log(f"pick-now: {result.get('picked') or 'nothing picked'}")
        return 200, {"status": "ok", **result}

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
            if not path.startswith("/api/run/"):
                return self.json(404, {"error": "Not found"})
            token = body.get("token") if isinstance(body, dict) and isinstance(body.get("token"), str) else None
            code, payload = app.start(path[len("/api/run/"):], (token or "").strip() or None, self.headers.get("X-Automaton-Viewer-Token"))
            self.json(code, payload)

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/health":
                return self.send_body(200, b"ok", "text/plain")
            if path == "/api/agents":
                return self.json(200, app.agents())
            if path == "/api/picker":
                return self.json(200, app.picker())
            if path == "/api/waiting":
                return self.json(200, app.waiting())
            if path == "/api/nightly":
                return self.json(200, app.nightly())
            if path == "/api/token":
                return self.json(200, {"problem": app.token_problem()})
            if path == "/api/latest":
                return self.json(200, app.latest())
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
    threading.Thread(target=app.catch_up_nightly, daemon=True).start()
    log(f"Agent Keeper listening on port {port}")
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(app)).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
