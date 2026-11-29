"""Agent Keeper logic: build the four host scripts, run one on a machine through runner:host-exec, read the answer.

Plain functions, testable without a server. The app stores no token: a registration or removal token is passed to the script on
standard input once, and is never written to a file, a log or the saved result.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

HERE = os.path.dirname(os.path.abspath(__file__))
USER_AGENT = "Automaton-Agent-Keeper/1.0"
GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
TOKEN = re.compile(r"^[A-Za-z0-9_\-]{10,200}$")
NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
LABELS = re.compile(r"^[A-Za-z0-9_.\-]+(,[A-Za-z0-9_.\-]+)*$")
USER = re.compile(r"^[a-z_][a-z0-9_\-]{0,31}$")
REPO = re.compile(r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+)?$")
ACTIONS = ("setup", "status", "remove", "update-tools")
NEEDS_TOKEN = ("remove",)  # setup needs one only while the machine is not registered; the script says so
TIMEOUTS = {"setup": 1800, "status": 60, "remove": 300, "update-tools": 1200}
OUTPUT_LIMIT = 20000
AGENT_ROLES = (
    ("AGENT_CLI", "AGENT_MODEL"),
    ("AGENT_REVIEW_CLI", "AGENT_REVIEW_MODEL"),
    ("AGENT_FALLBACK_CLI", "AGENT_FALLBACK_MODEL"),
    ("AGENT_VERIFY_CLI", "AGENT_VERIFY_MODEL"),
)
AGENT_ROLE_KEYS = tuple(k for pair in AGENT_ROLES for k in pair)
CLAUDE_ALIASES = ("sonnet", "opus", "haiku")
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}$")
RUN_ID = re.compile(r"^[0-9]{1,20}$")
LIVE_TIMEOUT = 15
SECRET_PATTERNS = (
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9_]{10,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}\b"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)[^\s\"']+"),
    re.compile(r"(?i)(\b(?:token|secret|password|api[_-]?key)\s*[=:]\s*[\"']?)[A-Za-z0-9_\-\.]{16,}"),
)


class ConfigError(ValueError):
    """A setting is invalid; the message says which one."""


class Settings:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.api_base_url = (env.get("AUTOMATON_API_URL", "").strip() or env.get("API_BASE_URL", "").strip()).rstrip("/")
        self.in_automaton = bool(env.get("AUTOMATON_API_URL", "").strip())  # only then are the viewer headers the platform's
        self.api_key = env.get("APP_AUTOMATON_API_KEY", "").strip()
        self.runner_id = env.get("AGENT_MACHINE_ID", "").strip()
        if self.runner_id and not GUID.match(self.runner_id):
            raise ConfigError("AGENT_MACHINE_ID must be the machine's id (a GUID shown in Studio under Runners)")
        repo = env.get("AGENT_REPO", "").strip().removeprefix("https://github.com/").strip("/")
        if repo and not REPO.match(repo):
            raise ConfigError("AGENT_REPO must be owner/repo, or just an organisation name")
        self.repo = repo
        self.name = env.get("AGENT_RUNNER_NAME", "").strip() or "agent-keeper"
        self.labels = env.get("AGENT_RUNNER_LABELS", "").strip().replace(" ", "") or "agent"
        self.docker = env.get("AGENT_DOCKER_ACCESS", "").strip().lower() == "true"
        self.user = env.get("AGENT_RUNNER_USER", "").strip() or "agent"
        self.parallel = (env.get("AGENT_PARALLEL", "").strip() or "1")
        if self.parallel not in ("1", "2"):
            raise ConfigError("AGENT_PARALLEL must be 1 or 2")
        self.gh_token = env.get("AGENT_GH_TOKEN", "").strip()
        self.agent_choice = {}
        for cli_key, model_key in AGENT_ROLES:
            cli = env.get(cli_key, "").strip().lower()
            if cli not in ("", "claude", "agy"):
                raise ConfigError(f"{cli_key} must be claude or agy")
            model = env.get(model_key, "").strip()
            if model and not MODEL_NAME.match(model):
                raise ConfigError(f"{model_key} has characters that are not allowed")
            if cli == "claude" and model and model not in CLAUDE_ALIASES and not model.startswith("claude-"):
                raise ConfigError(f"{model_key} ({model}) is not a Claude model")
            if cli == "agy" and model and model in CLAUDE_ALIASES:
                raise ConfigError(f"{model_key} ({model}) is a Claude alias, not an agy model")
            self.agent_choice[cli_key] = cli
            self.agent_choice[model_key] = model
        self.board = (env.get("AGENT_BOARD", "").strip() or "rzvdaniel/17")
        self.repos = (env.get("AGENT_REPOS", "").strip() or "automaton automaton-apps automaton-monster")
        for value, pattern, label in ((self.name, NAME, "AGENT_RUNNER_NAME"), (self.labels, LABELS, "AGENT_RUNNER_LABELS"), (self.user, USER, "AGENT_RUNNER_USER")):
            if not pattern.match(value):
                raise ConfigError(f"{label} has characters that are not allowed")

    @property
    def github_url(self) -> str:
        return "https://github.com/" + self.repo if self.repo else ""

    def missing(self) -> str | None:
        """What must be set before a host script can run, or None."""
        if not self.runner_id:
            return "Set AGENT_MACHINE_ID to the machine this app manages."
        if not self.repo:
            return "Set AGENT_REPO to the repository (owner/repo) or organisation the runner belongs to."
        return None


def read_script(action: str) -> str:
    if action not in ACTIONS:
        raise ValueError("unknown action")
    parts = []
    for name in ("common.sh", action + ".sh"):
        with open(os.path.join(HERE, "scripts", name), encoding="utf-8") as handle:
            parts.append(handle.read())
    return "\n".join(parts)


def build_request(settings: Settings, action: str, token: str | None) -> dict:
    """The host-exec body. The settings are validated and quoted into a header; the token goes only into stdin."""
    if action in NEEDS_TOKEN and not token:
        raise ValueError("Enter a runner removal token.")
    if token and not TOKEN.match(token):
        raise ValueError("That does not look like a runner token (letters, digits, - and _ only).")
    header = "".join(f"{key}={shlex.quote(value)}\n" for key, value in
                     (("AK_USER", settings.user), ("AK_URL", settings.github_url), ("AK_NAME", settings.name), ("AK_LABELS", settings.labels),
                      ("AK_DOCKER", "true" if settings.docker else "false"), ("AK_PARALLEL", settings.parallel)))
    stdin = (token + "\n") if token and action in ("setup", "remove") else None
    return {"script": header + read_script(action), "stdin": stdin, "timeoutSeconds": TIMEOUTS[action]}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


STATUS_CODES = {400: "invalid", 401: "not_approved", 403: "forbidden", 404: "not_found", 409: "conflict"}


def host_exec(settings: Settings, body: dict, viewer_token: str | None, timeout: float, opener=None) -> tuple[str, dict | None, str | None]:
    """POST /api/server/runners/{id}/host-exec. Returns (status, data, message); status is ok, forbidden, not_approved, not_found,
    conflict, invalid, no_key, not_configured or error."""
    if not settings.api_base_url:
        return "not_configured", None, "The server address (AUTOMATON_API_URL) is not set."
    if not settings.api_key:
        return "no_key", None, "The app has no key yet."
    headers = {"Authorization": "Bearer " + settings.api_key, "Accept": "application/json", "Content-Type": "application/json", "User-Agent": USER_AGENT}
    if viewer_token:
        headers["X-Automaton-Viewer-Token"] = viewer_token
    request = Request(f"{settings.api_base_url}/api/server/runners/{settings.runner_id}/host-exec", method="POST", headers=headers,
                      data=json.dumps(body).encode("utf-8"))
    try:
        with (opener or build_opener(_NoRedirect())).open(request, timeout=timeout) as response:
            return "ok", json.loads(response.read(4_000_000).decode("utf-8") or "null"), None
    except HTTPError as error:
        message = ""
        try:
            parsed = json.loads(error.read(10_000).decode("utf-8"))
            message = str(parsed.get("error") or parsed.get("message") or "")
        except (ValueError, OSError, AttributeError):
            pass
        if error.code == 403 and not message:
            message = "Only a system administrator can do this, on a machine they approved this app for (host access must be on)."
        return STATUS_CODES.get(error.code, "error"), None, message or f"The server answered HTTP {error.code}."
    except (URLError, OSError, ValueError) as error:
        return "error", None, f"The server could not be reached: {type(error).__name__}."


def scrub(text: str, token: str | None) -> str:
    """The script's output, without the token (the server already masks lines that repeat the input) and cut to a limit."""
    text = text or ""
    if token:
        text = text.replace(token, "***")
    return text[-OUTPUT_LIMIT:]


def mask_secrets(text: str, extra: tuple[str, ...] = ()) -> str:
    """Mask known token formats and any configured secret values before text leaves the server."""
    out = text or ""
    for secret in extra:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "***")
    for pattern in SECRET_PATTERNS:
        if pattern.groups:
            out = pattern.sub(r"\1***", out)
        else:
            out = pattern.sub("***", out)
    return out


def _mask_value(value, extra: tuple[str, ...]):
    if isinstance(value, str):
        return mask_secrets(value, extra)
    if isinstance(value, list):
        return [_mask_value(item, extra) for item in value]
    if isinstance(value, dict):
        return {k: _mask_value(v, extra) for k, v in value.items()}
    return value


def build_live_request(settings: Settings, run_id: str) -> dict:
    """Host-exec body to read live metadata and the last 200 log lines of an active run."""
    run_id = str(run_id or "").strip()
    if not RUN_ID.match(run_id):
        raise ValueError("Run id must be digits only.")
    with open(os.path.join(HERE, "scripts", "live.sh"), encoding="utf-8") as handle:
        script = handle.read()
    header = f"AK_USER={shlex.quote(settings.user)}\nAK_RUN_ID={shlex.quote(run_id)}\n"
    return {"script": header + script, "stdin": None, "timeoutSeconds": LIVE_TIMEOUT}


def parse_live_output(output: str, extra_secrets: tuple[str, ...] = ()) -> dict:
    """Parse ---META--- and ---LOG--- sections from live.sh and mask all secrets."""
    text = output or ""
    meta_raw, log_raw = "", ""
    if "---META---" in text and "---LOG---" in text:
        after_meta = text.split("---META---", 1)[1]
        meta_raw, log_raw = after_meta.split("---LOG---", 1)
    else:
        log_raw = text
    meta = {}
    meta_raw = meta_raw.strip()
    if meta_raw:
        try:
            parsed = json.loads(meta_raw)
            if isinstance(parsed, dict):
                meta = _mask_value(parsed, extra_secrets)
        except ValueError:
            meta = {}
    lines = [mask_secrets(line, extra_secrets) for line in log_raw.lstrip("\n").splitlines()[-200:]]
    return {"meta": meta, "lines": lines}


def read_live(settings: Settings, run_id: str, viewer_token: str | None, opener=None) -> tuple[str, dict | None, str | None]:
    """Read live run metadata and log lines through runner:host-exec."""
    try:
        body = build_live_request(settings, run_id)
    except ValueError as error:
        return "invalid", None, str(error)
    status, data, message = host_exec(settings, body, viewer_token, LIVE_TIMEOUT + 30, opener=opener)
    if status != "ok" or not isinstance(data, dict):
        return status, None, message
    if data.get("exitCode") != 0:
        return "error", None, mask_secrets((data.get("error") or data.get("output") or "Could not read live output.").strip(),
                                           (settings.gh_token, settings.api_key))
    extra = tuple(s for s in (settings.gh_token, settings.api_key) if s)
    return "ok", parse_live_output(data.get("output") or "", extra), None


def parse_status(output: str) -> dict:
    """Turns the status script's name=value lines into the figures the page shows."""
    values = {}
    for line in (output or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and re.match(r"^[a-z_]+$", key):
            values[key] = value.strip()
    registered = values.get("registered") == "yes"
    service = values.get("service", "none")
    if not registered:
        state = "not set up"
    elif service != "active":
        state = "offline"
    elif values.get("busy") == "yes":
        state = "busy"
    elif values.get("listening", "0") not in ("", "0"):
        state = "online, idle"
    else:
        state = "starting"
    def number(key):
        return int(values[key]) if values.get(key, "").isdigit() else None
    return {
        "state": state, "registered": registered, "service": service, "url": values.get("url") or None,
        "runnerName": values.get("runner_name") or None, "job": values.get("job") or None,
        "tools": {key[5:]: values[key] for key in sorted(values) if key.startswith("tool_") and values[key]},
        "diskTotal": number("disk_total"), "diskUsed": number("disk_used"),
        "dockerPath": values.get("docker_path") or None, "dockerTotal": number("docker_total"), "dockerUsed": number("docker_used"),
        "runners": number("runner_count"), "since": number("since"), "worktrees": number("worktrees"),
    }


LATEST = {
    "claude": ("https://registry.npmjs.org/@anthropic-ai/claude-code/latest", lambda d: d.get("version")),
    "gh": ("https://api.github.com/repos/cli/cli/releases/latest", lambda d: (d.get("tag_name") or "").lstrip("v")),
    "runner": ("https://api.github.com/repos/actions/runner/releases/latest", lambda d: (d.get("tag_name") or "").lstrip("v")),
}


def latest_versions(opener=None) -> dict:
    """Newest released version of the tools that have a public release feed. A tool that cannot be read is left out."""
    found = {}
    for key, (url, pick) in LATEST.items():
        try:
            request = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
            with (opener or build_opener(_NoRedirect())).open(request, timeout=10) as response:
                version = pick(json.loads(response.read(1_000_000).decode("utf-8")))
            if isinstance(version, str) and re.match(r"^[0-9][0-9A-Za-z.\-]{0,30}$", version):
                found[key] = version
        except (URLError, OSError, ValueError, AttributeError):
            continue
    return found


def version_of(text: str) -> str:
    match = re.search(r"[0-9]+(\.[0-9]+)+", text or "")
    return match.group(0) if match else ""


def sync_repo_variables(gh, repo: str, choices: dict[str, str]) -> list[str]:
    """Write or delete the eight agent role variables on AGENT_REPO; returns any error messages."""
    if not repo or "/" not in repo:
        return []
    errors = []
    base = f"/repos/{repo}/actions/variables"
    for key in AGENT_ROLE_KEYS:
        value = (choices.get(key) or "").strip()
        try:
            if value:
                try:
                    gh.request("PATCH", f"{base}/{key}", {"name": key, "value": value})
                except Exception as error:
                    if "HTTP 404" in str(error):
                        gh.request("POST", base, {"name": key, "value": value})
                    else:
                        raise
            else:
                try:
                    gh.request("DELETE", f"{base}/{key}")
                except Exception as error:
                    if "HTTP 404" not in str(error):
                        raise
        except Exception as error:
            errors.append(f"{key}: {error}")
    return errors


def read_repo_variables(gh, repo: str) -> dict[str, str]:
    """Read the agent role variables back from AGENT_REPO."""
    if not repo or "/" not in repo:
        return {}
    data = gh.request("GET", f"/repos/{repo}/actions/variables?per_page=100") or {}
    found = {}
    for item in data.get("variables") or []:
        name = item.get("name")
        if name in AGENT_ROLE_KEYS:
            found[name] = (item.get("value") or "").strip()
    return found
