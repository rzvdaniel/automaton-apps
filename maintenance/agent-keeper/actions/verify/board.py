"""Agent board logic shared by the Pick up Action and the Agent Keeper page (the build copies this file next to the app).

Plain functions over a small GitHub client, so the tests can pass a fake. The token is only ever sent to api.github.com in an
Authorization header and is never printed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://api.github.com"
USER_AGENT = "Automaton-Agent-Keeper/1.0"
READY, RUNNING, REVIEW, DONE, INBOX = "Ready for agents", "Running", "Verify", "Done", "Inbox"
DEFAULT_REPOS = "automaton automaton-apps automaton-monster"
DEFAULT_BOARD = "rzvdaniel/17"
HOME_REPO = "automaton"  # agent-issue.yml and the runner live here; every repository is started by dispatching it here
DONE_WHEN = re.compile(r"(^|\n)\W*Done when", re.I)
OWNER_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")
BOARD = re.compile(r"^([A-Za-z0-9_.\-]+)/([0-9]{1,6})$")
NOT_SHAPED_COMMENT = "Moved back to Inbox: the issue has the needs-shape label or no Done when section. Add a Done when, then move the card to Ready for agents."

QUEUE_LABEL = "queue-when-unblocked"


class BoardError(RuntimeError):
    """A failure that is safe to show: it never contains the token."""


@dataclass
class Config:
    token: str
    owner: str = "rzvdaniel"
    number: int = 17
    repos: list = field(default_factory=lambda: DEFAULT_REPOS.split())
    parallel: int = 1
    runner_repo: str = ""
    pool: list = field(default_factory=lambda: parse_pool(DEFAULT_POOL))
    pool_notice: str = ""
    verify_enabled: bool = True
    api_base_url: str = ""
    api_key: str = ""
    review_cli: str = "claude"
    review_model: str = "opus"
    finish_runner: str = ""

    def review_problem(self) -> str:
        """Why the review settings cannot work, or "". The finish step runs on GitHub-hosted runners unless AGENT_FINISH_RUNNER names a self-hosted one, and only Claude Code is installed there."""
        return review_problem(self.review_cli, self.finish_runner)

    def dispatch_inputs(self, agent: "Agent") -> dict:
        """Implementation on the agent's default model; the review and security pass run on the review settings (AGENT_REVIEW_CLI/AGENT_REVIEW_MODEL), whatever tool wrote the code."""
        return {"agent_cli": agent.cli, "agent_model": agent.model, "review_cli": self.review_cli, "review_model": self.review_model}

    def verify_dispatch_inputs(self, agent: "Agent", version: str = "") -> dict:
        """Inputs for verify-release.yml: version plus the tool and the strong model of the chosen agent."""
        pairs = {"version": version, "agent_cli": agent.cli, "agent_model": agent.strong}
        return {k: v for k, v in pairs.items() if v}

    @classmethod
    def from_env(cls, env) -> "Config":
        token = (env.get("AGENT_GH_TOKEN") or "").strip()
        if not token:
            raise BoardError("The secret AGENT_GH_TOKEN is not set.")
        match = BOARD.match((env.get("AGENT_BOARD") or "").strip() or DEFAULT_BOARD)
        if not match:
            raise BoardError("AGENT_BOARD must look like owner/number, for example rzvdaniel/17.")
        repos = (env.get("AGENT_REPOS") or "").replace(",", " ").split() or DEFAULT_REPOS.split()
        if not all(OWNER_NAME.match(r) for r in repos):
            raise BoardError("AGENT_REPOS has characters that are not allowed.")
        raw = (env.get("AGENT_PARALLEL") or "1").strip()
        if raw not in ("1", "2"):
            raise BoardError("AGENT_PARALLEL must be 1 or 2.")
        runner_repo = (env.get("AGENT_REPO") or "").strip().removeprefix("https://github.com/").strip("/")
        pool, notice = pool_from_env(env)
        verify_raw = (env.get("VERIFY_ENABLED") or "true").strip().lower()
        if verify_raw in ("true", "on", "1"):
            verify_enabled = True
        elif verify_raw in ("false", "off", "0"):
            verify_enabled = False
        else:
            raise BoardError("VERIFY_ENABLED must be true or false.")
        review_cli = (env.get("AGENT_REVIEW_CLI") or "").strip().lower() or "claude"
        review_model = (env.get("AGENT_REVIEW_MODEL") or "").strip() or ("opus" if review_cli == "claude" else "")
        if review_cli not in CLIS:
            raise BoardError("AGENT_REVIEW_CLI must be claude, agy or muse.")
        if not review_model or not MODEL_NAME.match(review_model):
            raise BoardError("AGENT_REVIEW_MODEL must be set to a model name of the review tool.")
        api_base_url = (env.get("AUTOMATON_API_URL") or env.get("API_BASE_URL") or "").strip().rstrip("/")
        return cls(token, match.group(1), int(match.group(2)), repos, int(raw), runner_repo,
                   pool, notice, verify_enabled, api_base_url, (env.get("APP_AUTOMATON_API_KEY") or "").strip(),
                   review_cli, review_model, (env.get("AGENT_FINISH_RUNNER") or "").strip())

    def full(self, repo: str) -> str:
        return repo if "/" in repo else f"{self.owner}/{repo}"


MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}$")
CLIS = ("claude", "agy", "muse")
TOOL_NAMES = {"claude": "Claude Code", "agy": "Antigravity", "muse": "Muse Code"}
CLAUDE_ALIASES = ("sonnet", "opus", "haiku")
DEFAULT_POOL = "claude:sonnet:opus"
LIMITS_VARIABLE = "AGENT_LIMITS"  # a repository variable on the home repository: {"claude": <epoch seconds the limit ends>}
LEGACY_KEYS = ("AGENT_CLI", "AGENT_MODEL", "AGENT_REVIEW_CLI", "AGENT_REVIEW_MODEL", "AGENT_FALLBACK_CLI", "AGENT_FALLBACK_MODEL",
               "AGENT_VERIFY_CLI", "AGENT_VERIFY_MODEL")


HOSTED_RUNNER = re.compile(r"^(ubuntu|windows|macos)-", re.I)


def review_problem(review_cli: str, finish_runner: str) -> str:
    """The finish step runs on a GitHub-hosted runner when AGENT_FINISH_RUNNER is empty or a hosted label (ubuntu-latest, ...); only claude runs there."""
    runner = (finish_runner or "").strip()
    hosted = not runner or bool(HOSTED_RUNNER.match(runner))
    if hosted and review_cli != "claude":
        return (f"AGENT_REVIEW_CLI={review_cli} needs a self-hosted runner for the finish step: set AGENT_FINISH_RUNNER to one, "
                "or use claude on hosted runners. No card is started until this is fixed.")
    return ""


@dataclass(frozen=True)
class Agent:
    cli: str
    model: str
    strong: str


def parse_pool(raw: str) -> list:
    """AGENT_POOL: agents in order of preference, separated by commas or spaces, each cli:model:strong (for example claude:sonnet:opus)."""
    agents = []
    for item in (raw or "").replace(",", " ").split():
        parts = item.split(":")
        if len(parts) != 3 or not all(parts):
            raise BoardError(f"AGENT_POOL entry {item!r} must look like cli:model:strong, for example claude:sonnet:opus.")
        cli, model, strong = parts[0].lower(), parts[1], parts[2]
        if cli not in CLIS:
            raise BoardError(f"AGENT_POOL entry {item!r}: the tool must be claude, agy or muse.")
        for name in (model, strong):
            if not MODEL_NAME.match(name):
                raise BoardError(f"AGENT_POOL entry {item!r} has characters that are not allowed.")
            if cli == "claude" and name not in CLAUDE_ALIASES and not name.startswith("claude-"):
                raise BoardError(f"AGENT_POOL entry {item!r}: {name} is not a Claude model.")
            if cli == "agy" and name in CLAUDE_ALIASES:
                raise BoardError(f"AGENT_POOL entry {item!r}: {name} is a Claude alias, not an agy model.")
            if cli == "muse" and not name.startswith("muse-"):
                raise BoardError(f"AGENT_POOL entry {item!r}: {name} is not a Muse model (they start with muse-, for example muse-spark-1.3).")
        if any(a.cli == cli for a in agents):
            raise BoardError(f"AGENT_POOL lists {cli} twice; each tool is one agent.")
        agents.append(Agent(cli, model, strong))
    return agents


def pool_from_env(env) -> tuple:
    """(pool, notice). AGENT_POOL wins. Without it, an install that still has the old AGENT_CLI, AGENT_MODEL, AGENT_REVIEW_* settings
    gets an equivalent pool of one agent and a notice; the fallback and verify settings are dropped. Nothing set: Claude Code on sonnet/opus."""
    raw = (env.get("AGENT_POOL") or "").strip()
    old = [k for k in LEGACY_KEYS if (env.get(k) or "").strip()]
    if raw:
        old = [k for k in old if not k.startswith("AGENT_REVIEW_")]  # the review settings are live again
        return parse_pool(raw), (("The old settings " + ", ".join(old) + " are ignored; remove them.") if old else "")
    if not old:
        return parse_pool(DEFAULT_POOL), ""
    cli = (env.get("AGENT_CLI") or "claude").strip().lower()
    model = (env.get("AGENT_MODEL") or "").strip() or ("sonnet" if cli == "claude" else "")
    review_cli = (env.get("AGENT_REVIEW_CLI") or cli).strip().lower()
    strong = (env.get("AGENT_REVIEW_MODEL") or "").strip() if review_cli == cli else ""
    strong = strong or ("opus" if cli == "claude" else model)
    try:
        pool = parse_pool(f"{cli}:{model}:{strong}")
    except BoardError:
        return parse_pool(DEFAULT_POOL), f"The old agent settings could not be migrated; using AGENT_POOL={DEFAULT_POOL}. Set AGENT_POOL in this app's Settings."
    return pool, f"Migrated from {', '.join(old)} to AGENT_POOL={cli}:{model}:{strong}. Set AGENT_POOL in this app's Settings and remove the old settings."


_LIMIT_WORDS = re.compile(r"usage limit|(5-hour|weekly|session) limit reached|hit your limit|reached your .{0,30}limit|out of (extra )?usage", re.I)
_LIMIT_EPOCH = re.compile(r"usage limit reached\|(\d{9,11})", re.I)
_LIMIT_CLOCK = re.compile(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)


MAX_LIMIT = 7 * 86400  # no note can hold an agent back for longer than a week


def claude_limit(text: str, now: float):
    """Claude Code's output: None unless it says a usage limit was hit, else the epoch second the limit ends. Understands
    "Claude AI usage limit reached|<epoch>" and "... limit ... resets 4pm" (clock times are UTC, the runner's zone);
    a limit message without a time counts as one hour."""
    text = text or ""
    if not _LIMIT_WORDS.search(text):
        return None
    match = _LIMIT_EPOCH.search(text)
    if match:
        return min(float(match.group(1)), now + MAX_LIMIT)
    match = _LIMIT_CLOCK.search(text)
    if match:
        hour, minute, ampm = int(match.group(1)), int(match.group(2) or 0), (match.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if hour < 24 and minute < 60:
            until = int(now // 86400) * 86400 + hour * 3600 + minute * 60
            return float(until if until > now else until + 86400)
    return float(now + 3600)


_MUSE_WORDS = re.compile(r"(usage|window|weekly|session) limit|(window|weekly):\s*100%\s*used|out of (extra )?usage", re.I)
_MUSE_RESET = re.compile(r"resets?\s+in\s+(?:(\d+)\s*d\w*\s*)?(?:(\d+)\s*h\w*\s*)?(?:(\d+)\s*m\w*)?", re.I)


def muse_limit(text: str, now: float):
    """Muse Code's output: None unless it says a usage limit was hit, else the epoch second the limit ends. Understands
    "Window: 100% used, resets in 2h 10m" (days, hours and minutes); a limit message without a readable time counts as one hour."""
    text = text or ""
    if not _MUSE_WORDS.search(text):
        return None
    match = _MUSE_RESET.search(text)
    if match and any(match.groups()):
        days, hours, minutes = (int(g or 0) for g in match.groups())
        seconds = days * 86400 + hours * 3600 + minutes * 60
        if seconds > 0:
            return float(now + min(seconds, MAX_LIMIT))
    return float(now + 3600)


ADAPTERS = {"claude": claude_limit, "muse": muse_limit}  # a tool without an adapter is always available


def tool_limit(cli: str, text: str, now: float):
    adapter = ADAPTERS.get(cli)
    return adapter(text, now) if adapter else None


def read_limits(gh, config) -> dict:
    """{cli: epoch seconds} from the AGENT_LIMITS variable of the home repository; a missing or damaged variable is no limits."""
    try:
        data = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/variables/{LIMITS_VARIABLE}") or {}
        raw = json.loads(data.get("value") or "{}")
    except (BoardError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: float(v) for k, v in raw.items() if k in CLIS and isinstance(v, (int, float))}


def write_limits(gh, config, limits: dict) -> None:
    base = f"/repos/{config.full(HOME_REPO)}/actions/variables"
    body = {"name": LIMITS_VARIABLE, "value": json.dumps({k: int(v) for k, v in sorted(limits.items())})}
    try:
        gh.request("PATCH", f"{base}/{LIMITS_VARIABLE}", body)
    except BoardError as error:
        if "HTTP 404" not in str(error):
            raise
        gh.request("POST", base, body)


STARTED_NOTE = "Agent Keeper started this card on "
STARTED = re.compile(r"^Agent Keeper started this card on (?P<tool>[a-z]+)(?![a-z])")


def started_tool(card: dict) -> str:
    """The tool Agent Keeper last started this card on (its newest note), or "" for a card started before the note existed."""
    for comment in reversed(card.get("comments") or []):
        match = STARTED.match((comment.get("body") or "").strip())
        if match:
            return match["tool"]
    return ""


def busy_tools(config, board: dict, taken) -> set:
    """The tools that run a card now. Only when the pool has several tools: with one tool a second card shares it, as before."""
    if len({a.cli for a in config.pool}) < 2:
        return set()
    return {started_tool(c) for c in board["cards"] if (c["repo"], c["number"]) in set(taken)} - {""}


def choose_agent(config, limits: dict, now: float, busy=()):
    """(the first agent of the pool that is not limited and whose tool runs no card, None), or (None, the earliest time one of them is
    free again; None when every agent that is not limited is busy)."""
    soonest = None
    for agent in config.pool:
        until = limits.get(agent.cli, 0)
        if until > now:
            soonest = until if soonest is None else min(soonest, until)
        elif agent.cli not in busy:
            return agent, None
    return None, soonest


def no_agent_message(config, until, busy, then: str = "nothing picked") -> str:
    """Why choose_agent found nobody: every agent is limited, or the ones that are not limited already run a card."""
    if busy and any(a.cli in busy for a in config.pool):
        names = ", ".join(sorted(TOOL_NAMES.get(c, c) for c in busy))
        return f"Every agent that is not limited already runs a card ({names}); {then}."
    return limit_message(config, until, then)


def limit_states(config, limits: dict, now: float) -> list:
    """For the Overview: one row per agent, available or limited until a time."""
    return [{"cli": a.cli, "name": TOOL_NAMES.get(a.cli, a.cli), "model": a.model, "strong": a.strong,
             "limitedUntil": limits[a.cli] if limits.get(a.cli, 0) > now else None} for a in config.pool]


def limit_message(config, until: float, then: str = "nothing picked") -> str:
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(until, timezone.utc).strftime("%H:%M")
    if len(config.pool) == 1:
        return f"{TOOL_NAMES.get(config.pool[0].cli, config.pool[0].cli)}: limited until {stamp} UTC; {then}."
    return f"Every agent in the pool is limited; the first is free at {stamp} UTC; {then}."


def learn_limits(gh, config, board: dict, now: float) -> dict:
    """Reads the failure notes of failed cards for a usage limit, saves when it ends and puts the card back (agent:failed removed) so it
    runs again once an agent is free. Returns the limits in force."""
    limits = read_limits(gh, config)
    changed = False
    for card in board["cards"]:
        if card["short"] not in config.repos or not card["open"] or "agent:failed" not in card["labels"] or card["status"] not in (READY, RUNNING):
            continue
        note = failure_comment(card)
        if not note or (note.get("author") or {}).get("login") not in TRUSTED_LOGINS:
            continue  # the repository is public: only the workflow's own note may say an agent is limited
        body = note.get("body") or ""
        named = re.search(r"\btool (\w+)", body)  # a note that names its tool is read for that tool first
        for agent in sorted(config.pool, key=lambda a: a.cli != (named.group(1) if named else None)):
            until = tool_limit(agent.cli, body, now)
            if until is None:
                continue
            if until > limits.get(agent.cli, 0):
                limits[agent.cli], changed = until, True
            try:
                gh.request("DELETE", f"/repos/{card['repo']}/issues/{card['number']}/labels/agent:failed")
                card["labels"] = [x for x in card["labels"] if x != "agent:failed"]
                if card["status"] != READY:
                    move(gh, board, card, READY)
            except BoardError:
                pass
            break
    if changed:
        try:
            write_limits(gh, config, limits)
        except BoardError:
            pass
    return limits


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class GitHub:
    """api.github.com over urllib: REST and GraphQL."""

    def __init__(self, token: str, timeout: float = 30):
        self.token, self.timeout = token, timeout
        self.last_headers = None

    def request(self, method: str, path: str, body=None):
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json", "User-Agent": USER_AGENT,
                   "X-GitHub-Api-Version": "2022-11-28"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            with build_opener(_NoRedirect()).open(Request(API + path, data=data, method=method, headers=headers), timeout=self.timeout) as response:
                raw = response.read(8_000_000).decode("utf-8")
                self.last_headers = response.headers
                return json.loads(raw) if raw else None
        except HTTPError as error:
            raise BoardError(f"GitHub answered HTTP {error.code} for {method} {path.split('?')[0]}.") from None
        except (URLError, OSError, ValueError) as error:
            raise BoardError(f"GitHub could not be reached: {type(error).__name__}.") from None

    def get(self, path):
        return self.request("GET", path)

    def graphql(self, query: str, variables: dict):
        out = self.request("POST", "/graphql", {"query": query, "variables": variables})
        if not isinstance(out, dict) or out.get("errors") or not out.get("data"):
            raise BoardError("GitHub's GraphQL API refused the board query (does the token have the project scope?).")
        return out["data"]


PROJECT_FIELDS = """
id
field(name: "Status") { ... on ProjectV2SingleSelectField { id options { id name } } }
items(first: 100) { nodes {
  id
  status: fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
  content { ... on Issue {
    number title state body url repository { nameWithOwner }
    labels(first: 30) { nodes { name } }
    comments(last: 30) { nodes { author { login } body createdAt url } }
    closedByPullRequestsReferences(first: 5, includeClosedPrs: true) { nodes { number url state mergedAt createdAt headRefName reviews(last: 10) { nodes { state body createdAt authorAssociation } } } }
    timelineItems(last: 20, itemTypes: [CROSS_REFERENCED_EVENT]) { nodes { ... on CrossReferencedEvent { source { ... on PullRequest { number url state mergedAt createdAt headRefName reviews(last: 10) { nodes { state body createdAt authorAssociation } } } } } } }
    labelEvents: timelineItems(last: 50, itemTypes: [LABELED_EVENT]) { nodes { ... on LabeledEvent { createdAt label { name } } } }
  } }
} }
"""
QUERY = "query($login: String!, $number: Int!) { repositoryOwner(login: $login) { ... on User { projectV2(number: $number) { %s } } ... on Organization { projectV2(number: $number) { %s } } } }" % (PROJECT_FIELDS, PROJECT_FIELDS)


def load_board(gh: GitHub, config: Config) -> dict:
    """The board as {"id", "field", "options", "cards"}; cards are issues in board order, with the status, labels and any pull request."""
    owner = (gh.graphql(QUERY, {"login": config.owner, "number": config.number}) or {}).get("repositoryOwner") or {}
    project = owner.get("projectV2")
    if not project:
        raise BoardError(f"Board {config.owner}/{config.number} was not found.")
    cards = []
    for node in (project.get("items") or {}).get("nodes") or []:
        issue = node.get("content") or {}
        if not issue.get("number"):
            continue
        prs = {}
        for pr in (issue.get("closedByPullRequestsReferences") or {}).get("nodes") or []:
            prs[pr["number"]] = dict(pr, closes=True)  # Closes/Fixes #N: only these (or the card's own branch) count as the work done
        for event in (issue.get("timelineItems") or {}).get("nodes") or []:
            pr = (event or {}).get("source") or {}
            if pr.get("number"):
                prs.setdefault(pr["number"], pr)
        started = [e.get("createdAt") for e in (issue.get("labelEvents") or {}).get("nodes") or []
                   if e and (e.get("label") or {}).get("name") == "agent:go" and e.get("createdAt")]
        repo = issue["repository"]["nameWithOwner"]
        cards.append({
            "item": node["id"], "repo": repo, "short": repo.split("/")[-1], "number": issue["number"], "title": issue.get("title") or "",
            "url": issue.get("url") or "", "status": (node.get("status") or {}).get("name") or "", "open": issue.get("state") == "OPEN",
            "body": issue.get("body") or "", "labels": [x["name"] for x in (issue.get("labels") or {}).get("nodes") or []],
            "comments": (issue.get("comments") or {}).get("nodes") or [],
            "prs": sorted(prs.values(), key=lambda p: p["number"]),
            "started": _ts(max(started)) if started else None,  # when agent:go was last put on the issue: the start of the current run
        })
    status_field = project.get("field") or {}
    return {"id": project["id"], "field": status_field.get("id"), "options": {o["name"]: o["id"] for o in status_field.get("options") or []}, "cards": cards}


def run_prs(card: dict) -> list:
    """The pull requests opened by the card's current run: created at or after agent:go was last added. Older ones (earlier runs, other
    work that mentions the issue) are ignored. When the start or a PR's creation time is unknown, the PR counts."""
    started = card.get("started")
    return [p for p in card["prs"] if not started or not _ts(p.get("createdAt")) or _ts(p["createdAt"]) >= started]


TRUSTED_REVIEW_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}


def _first_line(body: str) -> str:
    for line in (body or "").splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _is_changes_needed(review: dict) -> bool:
    return review.get("state") == "CHANGES_REQUESTED" or _first_line(review.get("body") or "").startswith("CHANGES NEEDED")


def _is_trusted_review(review: dict) -> bool:
    return (review.get("authorAssociation") in TRUSTED_REVIEW_ASSOCIATIONS
            and review.get("state") in ("CHANGES_REQUESTED", "APPROVED", "COMMENTED"))


def needs_changes_pr(card: dict) -> tuple[dict, int] | None:
    """Return (pr, changes_needed_count) for the first open PR whose latest trusted review asks for changes, or None."""
    for pr in card["prs"]:
        if pr.get("state") not in (None, "OPEN"):
            continue
        events = [e for e in ((pr.get("reviews") or {}).get("nodes") or []) if e and _is_trusted_review(e)]
        events.sort(key=lambda e: _ts(e.get("createdAt")) or 0)
        if events and _is_changes_needed(events[-1]):
            return pr, sum(1 for e in events if _is_changes_needed(e))
    return None


def shaped(card: dict) -> bool:
    return "needs-shape" not in card["labels"] and bool(DONE_WHEN.search(card["body"]))


def failure_comment(card: dict) -> dict | None:
    """The last comment the agent workflow posted about a failed run."""
    found = [c for c in card["comments"] if (c.get("body") or "").startswith("Agent run ")]
    return found[-1] if found else None


AGENT_RUN = re.compile(r"^Agent run:\s*tool\s+(?P<tool>[A-Za-z0-9_.\-]+)(?:,\s*model\s+(?P<model>[A-Za-z0-9][A-Za-z0-9._:/\-]*))?,\s*(?P<min>[0-9]+(?:\.[0-9]+)?)\s*min,\s*"
                       r"fallback:\s*(?P<fallback>yes|no),\s*exit\s+(?P<exit>-?[0-9]+)\.?\s*$", re.I)


def parse_agent_run(body: str) -> dict | None:
    """The record line the implementer step comments on an issue (automaton#1866):
    "Agent run: tool claude, model sonnet, 12 min, fallback: yes, exit 0." Anything else, a failure note included, is None."""
    for line in (body or "").splitlines():
        match = AGENT_RUN.match(line.strip())
        if match:
            return {"tool": match["tool"].lower(), "model": match["model"] or "", "minutes": float(match["min"]),
                    "fallback": match["fallback"].lower() == "yes", "exit": int(match["exit"])}
    return None


def agent_records(cards: list) -> list:
    """Every record line found in the cards' recent comments, newest first, with the card and its pull request."""
    found = []
    for card in cards:
        prs = run_prs(card)
        pr = prs[-1] if prs else None
        for comment in card["comments"]:
            record = parse_agent_run(comment.get("body") or "")
            at = _ts(comment.get("createdAt"))
            if not record or not at:
                continue
            record.update(repo=card["repo"], short=card["short"], number=card["number"], title=card["title"], url=card["url"], at=at,
                          pr={"number": pr["number"], "url": pr.get("url") or "", "state": pr.get("state") or ""} if pr else None)
            record["result"] = "success" if record["exit"] == 0 and pr else "failed"
            found.append(record)
    return sorted(found, key=lambda r: -r["at"])


def pr_pill(pr: dict | None) -> dict | None:
    """What the Next up pill says about a card's pull request: PR merged (the issue is still open, so it waits for the rest), PR open or PR closed."""
    if not pr:
        return None
    state = (pr.get("state") or "").upper()
    if state == "MERGED" or pr.get("mergedAt"):
        return {"label": "PR merged", "tone": "ok", "note": "waits for the rest of the issue"}
    if state == "CLOSED":
        return {"label": "PR closed", "tone": "warning", "note": ""}
    return {"label": "PR open", "tone": "", "note": ""}


OFF_BOARD_DAYS = 8  # covers this week's usage window
_off_board_cache: dict = {}  # (repo, number) -> (fetched at, issue node); a pass runs every 10 minutes, so entries live that long
OFF_BOARD_TTL = 600
PR_FIELDS = "number url state mergedAt createdAt"


def _off_board_issues(gh: GitHub, wanted: list, now: float) -> dict:
    """{(repo, number): issue node} for issues that left the board, one GraphQL call for the ones not fetched in the last 10 minutes."""
    missing = [key for key in wanted if not (_off_board_cache.get(key) and now - _off_board_cache[key][0] < OFF_BOARD_TTL)]
    if missing:
        parts = []
        for i, (repo, number) in enumerate(missing):
            owner, name = repo.split("/")
            parts.append(f'r{i}: repository(owner: "{owner}", name: "{name}") {{ issue(number: {int(number)}) {{ title url '
                         f"closedByPullRequestsReferences(first: 5, includeClosedPrs: true) {{ nodes {{ {PR_FIELDS} }} }} "
                         f"timelineItems(last: 20, itemTypes: [CROSS_REFERENCED_EVENT]) {{ nodes {{ ... on CrossReferencedEvent {{ source {{ ... on PullRequest {{ {PR_FIELDS} }} }} }} }} }} }} }}")
        data = gh.graphql("query { " + " ".join(parts) + " }", {}) or {}
        for i, key in enumerate(missing):
            _off_board_cache[key] = (now, ((data.get(f"r{i}") or {}).get("issue")) or {})
    return {key: _off_board_cache[key][1] for key in wanted if key in _off_board_cache}


def off_board_records(gh: GitHub, config: Config, board_cards: list, now: float) -> list:
    """Record lines of issues that left the board or closed (their card is gone, so agent_records never sees them): the recent
    "Agent run:" comments of each repository in one call, the pull requests of those issues in one more."""
    from datetime import datetime, timezone
    since = datetime.fromtimestamp(now - OFF_BOARD_DAYS * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {(c["repo"], c["number"]) for c in board_cards}
    found = []
    for short in config.repos:
        repo = config.full(short)
        comments = []
        try:
            for page in (1, 2, 3):  # busy repositories have more than 100 comments a week; the newest 300 cover the runs
                chunk = gh.get(f"/repos/{repo}/issues/comments?since={since}&sort=created&direction=desc&per_page=100&page={page}")
                comments += chunk if isinstance(chunk, list) else []
                if not isinstance(chunk, list) or len(chunk) < 100:
                    break
        except BoardError:
            pass
        for comment in comments:
            number = str(comment.get("issue_url") or "").rsplit("/", 1)[-1]
            if number.isdigit() and (repo, int(number)) not in known and parse_agent_run(comment.get("body") or ""):
                found.append((repo, int(number), {"body": comment["body"], "createdAt": comment.get("created_at")}))
    if not found:
        return []
    try:
        issues = _off_board_issues(gh, sorted({(r, n) for r, n, _ in found}), now)
    except BoardError:
        issues = {}
    cards = []
    for repo, number, comment in found:
        node = issues.get((repo, number)) or {}
        prs = {pr["number"]: pr for pr in (node.get("closedByPullRequestsReferences") or {}).get("nodes") or [] if pr}
        for event in (node.get("timelineItems") or {}).get("nodes") or []:
            pr = (event or {}).get("source") or {}
            if pr.get("number"):
                prs.setdefault(pr["number"], pr)
        record = parse_agent_run(comment["body"]) or {}
        at = _ts(comment["createdAt"]) or 0
        # the run's own pull request was opened while it ran: not before it started, not long after it ended (a later one mentioning the issue is another run's)
        own = [p for p in prs.values() if not _ts(p.get("createdAt")) or _ts(p["createdAt"]) <= at + 600]
        cards.append({"repo": repo, "short": repo.split("/")[-1], "number": number, "title": node.get("title") or "", "url": node.get("url") or f"https://github.com/{repo}/issues/{number}",
                      "comments": [comment], "prs": sorted(own, key=lambda p: p["number"]), "started": at - record.get("minutes", 0) * 60 - 300})
    return agent_records(cards)


def _median(values: list):
    ordered = sorted(values)
    if not ordered:
        return None
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def tool_summary(records: list) -> dict:
    """Per tool: runs, median minutes, runs that opened a pull request, runs that ran as the fallback."""
    out = {}
    for record in records:
        item = out.setdefault(record["tool"], {"runs": 0, "minutes": [], "prs": 0, "fallbacks": 0})
        item["runs"] += 1
        item["minutes"].append(record["minutes"])
        item["prs"] += 1 if record["pr"] else 0
        item["fallbacks"] += 1 if record["fallback"] else 0
    return {tool: {"runs": v["runs"], "median": _median(v["minutes"]), "prs": v["prs"], "fallbacks": v["fallbacks"]} for tool, v in out.items()}


def tool_usage(records: list, now: float) -> dict:
    """Per tool, from the records alone: today (since 00:00 UTC), the last 5 hours and this week (since Monday 00:00 UTC), as runs and busy
    minutes. A run's busy time is the part of [end - minutes, end] inside the window."""
    from datetime import datetime, timezone
    day = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    windows = {"today": day.timestamp(), "hours5": now - 5 * 3600, "week": day.timestamp() - day.weekday() * 86400}
    out = {}
    for record in records:
        item = out.setdefault(record["tool"], {name: {"runs": 0, "busy": 0.0, "prs": 0} for name in windows})
        end, start = record["at"], record["at"] - record["minutes"] * 60
        for name, since in windows.items():
            if end >= since:
                item[name]["runs"] += 1
                item[name]["prs"] += 1 if record["pr"] else 0
            item[name]["busy"] += max(0.0, min(end, now) - max(start, since)) / 60
    return {tool: {name: {"runs": w["runs"], "busyMinutes": round(w["busy"], 1), "prs": w["prs"]} for name, w in item.items()} for tool, item in out.items()}


def area(card: dict) -> str | None:
    """Which part of the product a card touches (a label area:<name>); other repositories are their own area. None when unknown."""
    for label in card["labels"]:
        if label.startswith(("area:", "area/")):
            return label[5:].lower()
    return None if card["short"] == HOME_REPO else card["short"]


def move(gh: GitHub, board: dict, card: dict, status: str) -> None:
    option = board["options"].get(status)
    if not option or not board["field"]:
        raise BoardError(f"The board has no status {status}.")
    mutation = ("mutation($p: ID!, $i: ID!, $f: ID!, $o: String!) { updateProjectV2ItemFieldValue(input: {projectId: $p, itemId: $i, fieldId: $f, "
                "value: {singleSelectOptionId: $o}}) { projectV2Item { id } } }")
    gh.graphql(mutation, {"p": board["id"], "i": card["item"], "f": board["field"], "o": option})
    card["status"] = status


def move_to_bottom(gh: GitHub, board: dict, card: dict) -> None:
    """Puts a card after the last other card of its column (best effort: the order is never needed for correctness)."""
    last = [c for c in board["cards"] if c["status"] == card["status"] and c is not card]
    if not last:
        return
    mutation = ("mutation($p: ID!, $i: ID!, $a: ID!) { updateProjectV2ItemPosition(input: {projectId: $p, itemId: $i, afterId: $a}) "
                "{ items(first: 1) { totalCount } } }")
    try:
        gh.graphql(mutation, {"p": board["id"], "i": card["item"], "a": last[-1]["item"]})
    except BoardError:
        pass


def _ref(blocker: dict, repo: str) -> str:
    name = (blocker.get("repository") or {}).get("full_name")
    return f"#{blocker['number']}" if not name or name == repo else f"{name}#{blocker['number']}"


MERGED_QUERY = ("query($o: String!, $r: String!, $n: Int!) { repository(owner: $o, name: $r) { issue(number: $n) { "
                "closedByPullRequestsReferences(first: 10, includeClosedPrs: true) { nodes { number state } } } } }")


def blocker_done(gh: GitHub, board: dict, blocker: dict, repo: str):
    """None while the blocker is still open work, else the pull request number that merged for it (0 when none is needed): closed as
    completed, a merged pull request closes it, or its card is in Verify or Done."""
    if blocker.get("state") == "closed":
        return None if blocker.get("state_reason") == "not_planned" else 0
    name = (blocker.get("repository") or {}).get("full_name") or repo
    on_board = next((c for c in board["cards"] if c["repo"] == name and c["number"] == blocker["number"]), None)
    prs = list(on_board["prs"]) if on_board else []
    if on_board and on_board["status"] in (REVIEW, DONE):
        return max((p["number"] for p in prs if p.get("state") == "MERGED"), default=0)
    if not on_board:
        try:
            owner, _, short = name.partition("/")
            data = gh.graphql(MERGED_QUERY, {"o": owner, "r": short, "n": blocker["number"]})
            prs = (((data.get("repository") or {}).get("issue") or {}).get("closedByPullRequestsReferences") or {}).get("nodes") or []
        except (BoardError, AttributeError):
            prs = []
    merged = [p["number"] for p in prs if p.get("state") == "MERGED"]
    return max(merged) if merged else None


def queue_unblocked(gh: GitHub, board: dict, config: Config) -> list:
    """Inbox cards labelled queue-when-unblocked move to Ready for agents (bottom) once every blocker (GitHub issue dependency) is
    closed as completed, or done another way (a merged pull request closes it, or its card is in Verify or Done). A blocker closed as not planned gets one comment and the card stays in Inbox. Returns what moved."""
    moved = []
    for card in list(board["cards"]):
        if card["status"] != INBOX or QUEUE_LABEL not in card["labels"] or card["short"] not in config.repos or not card["open"]:
            continue
        base = f"/repos/{card['repo']}/issues/{card['number']}"
        try:
            blockers = gh.get(base + "/dependencies/blocked_by?per_page=100") or []
        except BoardError:
            continue
        if not blockers:
            continue
        refs = lambda items: ", ".join(_ref(b, card["repo"]) for b in items)
        dropped = [b for b in blockers if b.get("state") == "closed" and b.get("state_reason") == "not_planned"]
        merged = {}
        if not dropped:
            for b in blockers:
                merged[b["number"]] = blocker_done(gh, board, b, card["repo"])
            if any(v is None for v in merged.values()):
                continue
        if dropped:
            text = f"Not queued: {refs(dropped)} was closed as not planned. Remove the blocker or move the card yourself."
            if not any((c.get("body") or "") == text for c in card["comments"][-1:]):
                try:
                    gh.request("POST", base + "/comments", {"body": text})
                except BoardError:
                    pass
            continue
        describe = lambda items, m: ", ".join(
            _ref(b, card["repo"]) + (f" (merged in PR #{m[b['number']]})" if m.get(b["number"]) and b.get("state") != "closed" else "") for b in items)
        try:
            move(gh, board, card, READY)
        except BoardError:
            continue
        move_to_bottom(gh, board, card)
        board["cards"].remove(card)
        board["cards"].append(card)  # the pass picks in board order, so a queued card waits behind the ones already Ready
        try:
            gh.request("POST", base + "/comments", {"body": f"Unblocked by {describe(blockers, merged)}; queued."})
        except BoardError:
            pass
        try:
            gh.request("DELETE", base + f"/labels/{QUEUE_LABEL}")
        except BoardError:
            pass
        card["labels"].remove(QUEUE_LABEL)
        moved.append(f"{card['repo']}#{card['number']} to {READY}")
    return moved


ACTIVE_RUN_STATUSES = {"queued", "in_progress", "waiting", "pending", "requested"}


def active_workflow_runs(gh: GitHub, config: Config, ignore_run: str = "") -> list:
    """In-flight runs of agent-issue.yml in the home repository, without the run named by ignore_run (the one that is ending and
    kicked this pass: it must not block the next card)."""
    try:
        listing = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/workflows/agent-issue.yml/runs?per_page=10") or {}
    except BoardError:
        return []
    return [r for r in (listing.get("workflow_runs") or [])
            if r.get("status") in ACTIVE_RUN_STATUSES and not (ignore_run and str(r.get("id")) == ignore_run)]


def runs_in_flight(gh: GitHub, config: Config, ignore_run: str = "") -> int:
    """How many agent-issue.yml runs are queued or running (#2045). GitHub keeps one waiting run per concurrency group and cancels
    the rest, so a card starts only while this is below parallel. When the runs cannot be listed, the slot counts as taken."""
    try:
        listing = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/workflows/agent-issue.yml/runs?per_page=10") or {}
    except BoardError:
        return config.parallel
    return sum(1 for r in (listing.get("workflow_runs") or [])
               if r.get("status") in ACTIVE_RUN_STATUSES and not (ignore_run and str(r.get("id")) == ignore_run))


def running_issues(gh: GitHub, config: Config) -> list:
    """Open issues labelled agent:go in the picked repositories."""
    found = []
    for repo in config.repos:
        for issue in gh.get(f"/repos/{config.full(repo)}/issues?labels=agent:go&state=open&per_page=20") or []:
            if "pull_request" not in issue:
                found.append((config.full(repo), issue["number"]))
    return found


def start(gh: GitHub, config: Config, board: dict, card: dict, agent: Agent, branch: str = "") -> None:
    """Starts a run for a card of any repository by dispatching agent-issue.yml in the home repository, then moves it to Running.
    No label marks it: a queued or running agent-issue.yml run is what keeps the slot taken."""
    path = f"/repos/{config.full(HOME_REPO)}/actions/workflows/agent-issue.yml/dispatches"
    base = {"repo": card["repo"], "number": str(card["number"])}
    extra = config.dispatch_inputs(agent)
    if branch:
        extra["branch"] = branch
    try:
        gh.request("POST", path, {"ref": "main", "inputs": {**base, **extra}})
    except BoardError as error:
        # GitHub answers 422 for inputs the workflow does not declare yet: start the run on the repository variables instead.
        if not extra or "HTTP 422" not in str(error):
            raise
        gh.request("POST", path, {"ref": "main", "inputs": base})
    try:
        move(gh, board, card, RUNNING)
    except BoardError:
        pass  # the run already started; the board is only a view
    try:
        # Says which tool runs the card, so a second slot goes to another tool.
        gh.request("POST", f"/repos/{card['repo']}/issues/{card['number']}/comments",
                   {"body": f"{STARTED_NOTE}{agent.cli} ({agent.model})."})
    except BoardError:
        pass


def retry(gh: GitHub, config: Config, repo: str, number: int) -> str:
    """Run again: removes agent:failed and starts the card when a slot is free; otherwise it waits in Ready for its turn."""
    board = load_board(gh, config)
    card = next((c for c in board["cards"] if c["repo"] == repo and c["number"] == number), None)
    if not card or card["short"] not in config.repos:
        raise BoardError("That card is not on the board.")
    if "agent:failed" not in card["labels"]:
        raise BoardError("That card has not failed.")
    gh.request("DELETE", f"/repos/{repo}/issues/{number}/labels/agent:failed")
    card["labels"].remove("agent:failed")
    if not shaped(card):
        raise BoardError("The card has no Done when, so it cannot start.")
    if len(running_issues(gh, config)) >= config.parallel or runs_in_flight(gh, config) >= config.parallel:
        if card["status"] != READY:
            move(gh, board, card, READY)
        return "Another run is going; the card is back in Ready for agents and starts when it ends."
    import time
    busy = busy_tools(config, board, running_issues(gh, config))
    agent, until = choose_agent(config, read_limits(gh, config), time.time(), busy)
    if not agent:
        if card["status"] != READY:
            move(gh, board, card, READY)
        return no_agent_message(config, until, busy, "the card waits in Ready for agents")
    start(gh, config, board, card, agent)
    return "Started."


def stop_run(gh: GitHub, config: Config, repo: str, number: int, run_id: int) -> str:
    """Cancels a running agent run and puts its card back in Ready for agents with a comment. Only a run that is in flight can be named."""
    active = active_workflow_runs(gh, config)
    if not any(r.get("id") == run_id for r in active):
        raise BoardError("That run is not running any more.")
    mine = [{"id": r.get("id"), "title": r.get("display_title") or r.get("name") or "", "endedAt": None} for r in active]
    if _run_for({"number": number}, mine, len(running_issues(gh, config))) != run_id:
        raise BoardError("That run does not belong to this card.")
    board = load_board(gh, config)
    card = next((c for c in board["cards"] if c["repo"] == repo and c["number"] == number), None)
    if not card or card["short"] not in config.repos:
        raise BoardError("That card is not on the board.")
    gh.request("POST", f"/repos/{config.full(HOME_REPO)}/actions/runs/{run_id}/cancel")
    try:
        gh.request("DELETE", f"/repos/{repo}/issues/{number}/labels/agent:go")
    except BoardError:
        pass  # already gone
    try:
        move(gh, board, card, READY)
    except BoardError:
        pass
    gh.request("POST", f"/repos/{repo}/issues/{number}/comments", {"body": "Agent run stopped from Agent Keeper; the card is back in Ready for agents."})
    return "Run stopped; the card is back in Ready for agents."


TRUSTED_LOGINS = {"rzvdaniel", "rzvdaniel-bot"}
NEXT_ROUND = re.compile(r"next round", re.I)


def merged_pr_blocking(card: dict) -> dict | None:
    """A merged pull request that already did the card's work (it closes the issue or is on the card's own agent/<N>- branch), or None. A "next round" comment from the owner or the bot that is newer
    than the merge means the work goes on, so then nothing blocks. A merge time that is unknown counts as older than any comment."""
    own = f"agent/{card['number']}-"
    merged = [p for p in card["prs"] if p.get("state") == "MERGED"
              and (p.get("closes") or str(p.get("headRefName") or "").startswith(own))]  # a mention or "Part of #N" does not
    if not merged:
        return None
    pr = max(merged, key=lambda p: _ts(p.get("mergedAt")) or 0)
    merged_at = _ts(pr.get("mergedAt")) or 0
    for c in card["comments"]:
        if (c.get("author") or {}).get("login") in TRUSTED_LOGINS and NEXT_ROUND.search(c.get("body") or "") \
                and (_ts(c.get("createdAt")) or 0) > merged_at:
            return None
    return pr


def pick_up(gh: GitHub, config: Config, runner_ok=None, ignore_run: str = "") -> dict:
    """One pass (ignore_run: id of the agent-issue.yml run that is ending and started this pass; it does not count as busy): shape check -> Inbox; then start the top Ready card and move it to Running. Agent Keeper moves no other card along the flow: the run moves its card by its own PR (#2034) if a slot is free."""
    result = {"picked": "", "message": "", "moved": []}
    runner_ok = runner_ok or runner_registered
    board = load_board(gh, config)
    home_running = [c for c in board["cards"]
                    if c["status"] == RUNNING and c["short"] in config.repos
                    and c["open"] and "agent:go" not in c["labels"]]
    taken = None
    active_home = []
    if home_running:
        taken = running_issues(gh, config)
        untracked = max(0, len(active_workflow_runs(gh, config, ignore_run)) - len(taken))
        active_home = home_running[:untracked]
    active_home_ids = {c["item"] for c in active_home}
    result["moved"] += queue_unblocked(gh, board, config)
    if config.review_problem():
        result["message"] = config.review_problem()
        return result
    if not runner_ok(gh, config):
        result["message"] = "The runner is not set up yet; nothing picked."
        return result
    if verify_running(verify_runs(gh, config)):
        result["message"] = "Release verification is running; Pick up is waiting."
        return result
    if taken is None:
        taken = running_issues(gh, config)
    for card in active_home:
        key = (card["repo"], card["number"])
        if key not in taken:
            taken.append(key)
    if len(taken) >= config.parallel:
        result["message"] = "An agent:go issue is open; nothing to pick."
        return result
    if runs_in_flight(gh, config, ignore_run) >= config.parallel:
        result["message"] = "An agent run is queued or running; nothing to pick."
        return result
    import time
    now = time.time()
    limits = learn_limits(gh, config, board, now)
    busy = busy_tools(config, board, taken)
    agent, until = choose_agent(config, limits, now, busy)
    if not agent:
        result["message"] = no_agent_message(config, until, busy)
        return result
    running_areas = {a for a in (area(c) for c in board["cards"] if (c["repo"], c["number"]) in taken) if a}
    for card in board["cards"]:
        if card["status"] not in (REVIEW, READY) or card["short"] not in config.repos or not card["open"]:
            continue
        if any(lbl in card["labels"] for lbl in ("agent:human-review", "agent:failed", "agent:go")):
            continue
        nc = needs_changes_pr(card)
        if not nc:
            continue
        pr, rounds = nc
        if rounds > 2:
            try:
                move(gh, board, card, INBOX)
            except BoardError:
                continue
            gh.request("POST", f"/repos/{card['repo']}/issues/{card['number']}/labels", {"labels": ["agent:human-review"]})
            gh.request("POST", f"/repos/{card['repo']}/issues/{card['number']}/comments",
                       {"body": f"Moved to Inbox: PR #{pr['number']} still needs changes after 2 fix rounds."})
            result["moved"].append(f"{card['repo']}#{card['number']} to {INBOX}")
            continue
        if taken and (not area(card) or area(card) in running_areas):
            continue
        start(gh, config, board, card, agent, branch=pr.get("headRefName") or "")
        result["picked"] = f"{card['repo']}#{card['number']}"
        result["message"] = f"Picked {result['picked']} (PR #{pr['number']} needs changes)."
        return result
    for card in board["cards"]:
        if card["status"] != READY or card["short"] not in config.repos or not card["open"]:
            continue
        if not shaped(card):
            # Move first and comment only once: a card that cannot be moved is skipped, not commented on every pass.
            try:
                move(gh, board, card, INBOX)
            except BoardError:
                continue
            if not any((c.get("body") or "") == NOT_SHAPED_COMMENT for c in card["comments"][-1:]):
                gh.request("POST", f"/repos/{card['repo']}/issues/{card['number']}/comments", {"body": NOT_SHAPED_COMMENT})
            result["moved"].append(f"{card['repo']}#{card['number']} to {INBOX}")
            continue
        if "agent:failed" in card["labels"]:
            continue
        if merged_pr_blocking(card):
            continue  # its own PR already merged: the card is not started again, and Agent Keeper does not move it (#2034)
        if taken and (not area(card) or area(card) in running_areas):
            continue  # a second run starts only in another area than the one running
        start(gh, config, board, card, agent)
        result["picked"] = f"{card['repo']}#{card['number']}"
        result["message"] = f"Picked {result['picked']}."
        return result
    result["message"] = result["message"] or "No Ready card."
    return result


VERSION = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def server_version(api_base_url: str, api_key: str = "") -> str:
    """Installed server version from the authenticated GET /api/server/health (needs server:read), or empty string."""
    if not api_base_url or not api_key or not api_base_url.startswith(("http://", "https://")):
        return ""
    try:
        req = Request(f"{api_base_url.rstrip('/')}/api/server/health",
                      headers={"User-Agent": USER_AGENT, "Authorization": f"Bearer {api_key}", "Accept": "application/json"})
        with build_opener(_NoRedirect()).open(req, timeout=10) as response:
            data = json.loads(response.read(65536).decode("utf-8"))
    except (HTTPError, URLError, OSError, ValueError):
        return ""
    server = data.get("server") if isinstance(data, dict) else None
    version = str(server.get("version") or "").strip() if isinstance(server, dict) else ""
    return version if VERSION.match(version) else ""


def verify_runs(gh: GitHub, config: Config, strict: bool = False) -> list:
    """Recent runs of verify-release.yml on HOME_REPO; strict raises BoardError instead of answering empty."""
    try:
        listing = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/workflows/verify-release.yml/runs?per_page=20") or {}
        return listing.get("workflow_runs") or []
    except BoardError:
        if strict:
            raise
        return []


def verify_running(runs: list) -> dict | None:
    """The active (queued or in-progress) verify-release.yml run, if any."""
    return next((r for r in runs if r.get("status") != "completed"), None)


def verify(gh: GitHub, config: Config, force: bool = False, get_version=None) -> dict:
    """One pass of release verification: dispatch verify-release.yml when enabled, no agent:go runs, cards wait in Verify, and the installed version is not yet verified."""
    if not config.verify_enabled and not force:
        return {"started": False, "version": "", "message": "Verification off."}
    if running_issues(gh, config) or active_workflow_runs(gh, config):
        return {"started": False, "version": "", "message": "An agent:go issue is open; Verify is waiting."}
    runs = verify_runs(gh, config, strict=True)
    if verify_running(runs):
        return {"started": False, "version": "", "message": "Release verification is already running."}
    version = (get_version or (lambda: server_version(config.api_base_url, config.api_key)))()
    if not force:
        board = load_board(gh, config)
        if not any(c["status"] == REVIEW and c["short"] in config.repos and c["open"] for c in board["cards"]):
            return {"started": False, "version": "", "message": "No cards waiting in Verify."}
        if not version:
            return {"started": False, "version": "", "message": "Test server version is unknown."}
        if any(r.get("status") == "completed" and version in (r.get("display_title") or "") for r in runs):
            return {"started": False, "version": version, "message": f"Version {version} is already verified."}
    import time
    now = time.time()
    agent, until = choose_agent(config, read_limits(gh, config), now)
    if not agent:
        return {"started": False, "version": version, "message": limit_message(config, until, "Verify is waiting")}
    path = f"/repos/{config.full(HOME_REPO)}/actions/workflows/verify-release.yml/dispatches"
    inputs = config.verify_dispatch_inputs(agent, version)
    try:
        gh.request("POST", path, {"ref": "main", "inputs": inputs})
    except BoardError as error:
        if "HTTP 422" not in str(error) or not inputs:
            raise
        for fallback in ({"version": version} if version else {}, {}):
            if fallback == inputs:
                continue
            try:
                gh.request("POST", path, {"ref": "main", "inputs": fallback})
                break
            except BoardError as again:
                if "HTTP 422" not in str(again) or not fallback:
                    raise
    return {"started": True, "version": version, "message": f"Started verification for {version}." if version else "Started verification."}


def token_scopes(gh: GitHub):
    """The scopes of a classic token (X-OAuth-Scopes of GET /user) as a list, or None when GitHub does not say (a fine-grained token)."""
    gh.last_headers = None
    gh.get("/user")
    value = gh.last_headers.get("X-OAuth-Scopes") if gh.last_headers is not None else None
    return None if value is None else [x.strip() for x in value.split(",") if x.strip()]


def scope_problem(scopes) -> str | None:
    if scopes is None:
        return None
    missing = [s for s in ("project", "repo", "workflow") if s not in scopes]
    if not missing:
        return None
    return "The AGENT_GH_TOKEN has no " + ", ".join(missing) + " scope, so Pick up cannot work. Create a token with the project, repo and workflow scopes and save it as the AGENT_GH_TOKEN secret."


def runner_registered(gh: GitHub, config: Config) -> bool:
    """False only when GitHub says the repository has no runner labelled agent. If it cannot tell (the token may not read runners), True."""
    repo = config.runner_repo or config.full(HOME_REPO)
    path = f"/repos/{repo}/actions/runners?per_page=100" if "/" in repo else f"/orgs/{repo}/actions/runners?per_page=100"
    try:
        runners = (gh.get(path) or {}).get("runners") or []
    except BoardError:
        return True
    return any(any(label.get("name") == "agent" for label in r.get("labels") or []) for r in runners)


def _run_for(card: dict, runs: list, taken: int):
    """The id of the in-flight run that belongs to this card, or None when it cannot be told: the run's title names the issue number,
    or there is exactly one run and one running card."""
    active = [r for r in runs if r["endedAt"] is None]
    named = [r for r in active if re.search(rf"(?<![0-9]){card['number']}(?![0-9])", r.get("title") or "")]
    if len(named) == 1:
        return named[0].get("id")
    return active[0].get("id") if len(active) == 1 and taken == 1 else None


def snapshot(gh: GitHub, config: Config, now: float | None = None) -> dict:
    """What the Queue tab shows: running, failed, next up and the last runs of agent-issue.yml."""
    import time
    from datetime import datetime, timezone
    now = now or time.time()
    board = load_board(gh, config)
    mine = [c for c in board["cards"] if c["short"] in config.repos and c["open"]]
    taken = set(running_issues(gh, config))
    limits = read_limits(gh, config)
    agent_now = choose_agent(config, limits, now)[0]

    def brief(card, **extra):
        return dict({"repo": card["repo"], "short": card["short"], "number": card["number"], "title": card["title"], "url": card["url"],
                     "pr": card["prs"][-1] if card["prs"] else None, "prPill": pr_pill(card["prs"][-1] if card["prs"] else None)}, **extra)
    runs = []
    try:
        listing = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/workflows/agent-issue.yml/runs?per_page=10") or {}
        for run in listing.get("workflow_runs") or []:
            started = _ts(run.get("run_started_at") or run.get("created_at"))
            ended = _ts(run.get("updated_at"))
            runs.append({"id": run.get("id"), "title": run.get("display_title") or run.get("name") or "", "result": run.get("conclusion") or run.get("status") or "",
                         "url": run.get("html_url") or "", "startedAt": started, "endedAt": ended if run.get("status") == "completed" else None})
    except BoardError:
        pass
    midnight = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    failed = []
    for card in mine:
        if "agent:failed" in card["labels"] and card["status"] in (READY, RUNNING):
            comment = failure_comment(card) or {}
            failed.append(brief(card, reason=(comment.get("body") or "")[:200], readUrl=comment.get("url") or card["url"],
                                at=_ts(comment.get("createdAt"))))
    mine_cards = [c for c in board["cards"] if c["short"] in config.repos]
    records = sorted(agent_records(mine_cards) + off_board_records(gh, config, board["cards"], now), key=lambda r: -r["at"])
    v_runs = verify_runs(gh, config)
    v_active = verify_running(v_runs)
    last_v = v_active or (v_runs[0] if v_runs else None)
    verify_row = None
    if last_v:
        v_status = "running" if last_v.get("status") != "completed" else ("done" if last_v.get("conclusion") == "success" else "failed")
        verify_row = {
            "release": last_v.get("display_title") or last_v.get("name") or "",
            "status": v_status,
            "startedAt": _ts(last_v.get("run_started_at") or last_v.get("created_at")),
            "endedAt": _ts(last_v.get("updated_at")) if last_v.get("status") == "completed" else None,
            "url": last_v.get("html_url") or "",
        }
    agent_busy = bool(taken) or any(r["endedAt"] is None for r in runs)
    has_verify_cards = any(c["status"] == REVIEW and c["short"] in config.repos and c["open"] for c in mine)
    waiting = "pick" if v_active else ("verify" if (agent_busy and config.verify_enabled and has_verify_cards) else None)
    return {
        "records": records[:40],
        "tools": tool_summary(records[:40]),
        "usage": tool_usage(records, now),
        "agent": {"tool": agent_now.cli if agent_now else config.pool[0].cli, "model": agent_now.model if agent_now else config.pool[0].model},
        "pool": limit_states(config, limits, now),
        "poolNotice": config.pool_notice,
        "now": now,
        "running": [brief(c, status=c["status"], started=_ts(next((r for r in runs if r["endedAt"] is None), {}).get("startedAt")),
                          runId=_run_for(c, runs, len(taken)))
                    for c in mine if (c["repo"], c["number"]) in taken],
        "failed": failed,
        "verify": [brief(c) for c in mine if c["status"] == REVIEW],
        "ready": [brief(c, shaped=shaped(c)) for c in mine if c["status"] == READY and "agent:failed" not in c["labels"]],
        "runs": runs,
        "doneToday": sum(1 for r in runs if r["result"] == "success" and (r["endedAt"] or 0) >= midnight),
        "parallel": config.parallel,
        "verification": {"enabled": config.verify_enabled, "waiting": waiting, "run": verify_row},
    }


def _ts(value):
    from datetime import datetime
    if isinstance(value, (int, float)):
        return value
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() if value else None
    except (ValueError, AttributeError):
        return None
