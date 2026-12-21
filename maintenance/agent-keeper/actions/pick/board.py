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


def pause_comment(waiting_for: str, to_continue: str) -> str:
    return f"Waiting for: {waiting_for}\nTo continue: {to_continue}"


NOT_SHAPED_COMMENT = pause_comment("the issue has the needs-shape label or no Done when section (the card went back to Inbox).",
                                   "fix the issue, then move the card to Ready for agents.")

QUEUE_LABEL = "queue-when-unblocked"
MAX_CARDS = 3000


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

    def dispatch_inputs(self, agent: "Agent") -> dict:
        """Implementation on the agent's default model; the review and security pass run on the entry's reviewer, whatever tool wrote the code."""
        return {"agent_cli": agent.cli, "agent_model": agent.model, "review_cli": agent.review_cli, "review_model": agent.review_model}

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
        return cls(token, match.group(1), int(match.group(2)), repos, int(raw), runner_repo,
                   pool, notice)

    def full(self, repo: str) -> str:
        return repo if "/" in repo else f"{self.owner}/{repo}"


MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}$")
CLIS = ("claude", "agy", "muse")
TOOL_NAMES = {"claude": "Claude Code", "agy": "Antigravity", "muse": "Muse Code"}
CLAUDE_ALIASES = ("sonnet", "opus", "haiku")
DEFAULT_POOL = "claude:sonnet/claude:opus"
LIMITS_VARIABLE = "AGENT_LIMITS"  # a repository variable on the home repository: {"claude": <epoch seconds the limit ends>}
LEGACY_KEYS = ("AGENT_CLI", "AGENT_MODEL", "AGENT_REVIEW_CLI", "AGENT_REVIEW_MODEL", "AGENT_FALLBACK_CLI", "AGENT_FALLBACK_MODEL",
               "AGENT_VERIFY_CLI", "AGENT_VERIFY_MODEL")


@dataclass(frozen=True)
class Agent:
    cli: str
    model: str
    review_cli: str
    review_model: str

    @property
    def strong(self) -> str:
        return self.review_model


def parse_pool(raw: str) -> list:
    """AGENT_POOL: entries in order of preference, separated by commas or spaces, each tool:model/reviewtool:reviewmodel (for example
    muse:muse-spark-1.3-contributor/claude:opus). The old tool:model:strong still parses as tool:model/tool:strong."""
    agents = []
    for item in (raw or "").replace(",", " ").split():
        example = "for example claude:sonnet/claude:opus"
        if "/" in item:
            halves = item.split("/")
            pairs = [h.split(":") for h in halves]
            if len(halves) != 2 or any(len(p) != 2 or not all(p) for p in pairs):
                raise BoardError(f"AGENT_POOL entry {item!r} must look like tool:model/reviewtool:reviewmodel, {example}.")
            (cli, model), (review_cli, review_model) = pairs
        else:
            parts = item.split(":")
            if len(parts) != 3 or not all(parts):
                raise BoardError(f"AGENT_POOL entry {item!r} must look like tool:model/reviewtool:reviewmodel, {example}.")
            cli, model, review_model = parts
            review_cli = cli
        cli, review_cli = cli.lower(), review_cli.lower()
        for tool, name in ((cli, model), (review_cli, review_model)):
            if tool not in CLIS:
                raise BoardError(f"AGENT_POOL entry {item!r}: the tool must be claude, agy or muse.")
            if not MODEL_NAME.match(name):
                raise BoardError(f"AGENT_POOL entry {item!r} has characters that are not allowed.")
            if tool == "claude" and name not in CLAUDE_ALIASES and not name.startswith("claude-"):
                raise BoardError(f"AGENT_POOL entry {item!r}: {name} is not a Claude model.")
            if tool == "agy" and name in CLAUDE_ALIASES:
                raise BoardError(f"AGENT_POOL entry {item!r}: {name} is a Claude alias, not an agy model.")
            if tool == "muse" and not name.startswith("muse-"):
                raise BoardError(f"AGENT_POOL entry {item!r}: {name} is not a Muse model (they start with muse-, for example muse-spark-1.3).")
        if any(a.cli == cli for a in agents):
            raise BoardError(f"AGENT_POOL lists {cli} twice; each tool is one agent.")
        agents.append(Agent(cli, model, review_cli, review_model))
    return agents


def pool_from_env(env) -> tuple:
    """(pool, notice). AGENT_POOL wins. Without it, an install that still has the old AGENT_CLI, AGENT_MODEL, AGENT_REVIEW_* settings
    gets an equivalent pool of one agent and a notice; the fallback and verify settings are dropped. Nothing set: Claude Code on sonnet/opus."""
    raw = (env.get("AGENT_POOL") or "").strip()
    old = [k for k in LEGACY_KEYS if (env.get(k) or "").strip()]
    if raw:
        return parse_pool(raw), (("The old settings " + ", ".join(old) + " are ignored; remove them.") if old else "")
    if not old:
        return parse_pool(DEFAULT_POOL), ""
    cli = (env.get("AGENT_CLI") or "claude").strip().lower()
    model = (env.get("AGENT_MODEL") or "").strip() or ("sonnet" if cli == "claude" else "")
    review_cli = (env.get("AGENT_REVIEW_CLI") or cli).strip().lower()
    review_model = (env.get("AGENT_REVIEW_MODEL") or "").strip() or ("opus" if review_cli == "claude" else model)
    entry = f"{cli}:{model}/{review_cli}:{review_model}"
    try:
        pool = parse_pool(entry)
    except BoardError:
        return parse_pool(DEFAULT_POOL), f"The old agent settings could not be migrated; using AGENT_POOL={DEFAULT_POOL}. Set AGENT_POOL in this app's Settings."
    return pool, f"Migrated from {', '.join(old)} to AGENT_POOL={entry}. Set AGENT_POOL in this app's Settings and remove the old settings."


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
    return [{"cli": a.cli, "name": TOOL_NAMES.get(a.cli, a.cli), "model": a.model, "strong": a.review_model, "reviewCli": a.review_cli,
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
items(first: 100, after: $after) { totalCount pageInfo { hasNextPage endCursor } nodes {
  id
  status: fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
  content { ... on Issue {
    number title state body url repository { nameWithOwner }
    labels(first: 30) { nodes { name } }
    comments(last: 30) { nodes { author { login } body createdAt url } }
    closedByPullRequestsReferences(first: 5, includeClosedPrs: true) { nodes { number url state mergedAt createdAt headRefName reviews(last: 10) { nodes { state body createdAt authorAssociation } } } }
    timelineItems(last: 20, itemTypes: [CROSS_REFERENCED_EVENT]) { nodes { ... on CrossReferencedEvent { source { ... on PullRequest { number url state mergedAt createdAt headRefName body reviews(last: 10) { nodes { state body createdAt authorAssociation } } } } } } }
    labelEvents: timelineItems(last: 50, itemTypes: [LABELED_EVENT]) { nodes { ... on LabeledEvent { createdAt label { name } } } }
  } }
} }
"""
QUERY = "query($login: String!, $number: Int!, $after: String) { repositoryOwner(login: $login) { ... on User { projectV2(number: $number) { %s } } ... on Organization { projectV2(number: $number) { %s } } } }" % (PROJECT_FIELDS, PROJECT_FIELDS)


def load_board(gh: GitHub, config: Config) -> dict:
    """The board as {"id", "field", "options", "cards"}; cards are issues in board order, with the status, labels and any pull request."""
    nodes, after = [], None
    for _ in range(MAX_CARDS // 100):
        owner = (gh.graphql(QUERY, {"login": config.owner, "number": config.number, "after": after}) or {}).get("repositoryOwner") or {}
        project = owner.get("projectV2")
        if not project:
            raise BoardError(f"Board {config.owner}/{config.number} was not found.")
        items = project.get("items") or {}
        nodes += items.get("nodes") or []
        page = items.get("pageInfo") or {}
        after = page.get("endCursor")
        if not page.get("hasNextPage") or not after:
            break
    cards = []
    for node in nodes:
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


def unread_note(total: int, read: int) -> str:
    return f"board has {total} cards, only {read} are read" if total > read else ""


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
            text = pause_comment(f"{refs(dropped)} was closed as not planned, so the card is not queued.", "remove the blocker or move the card to Ready for agents yourself.")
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


def running_cards(board: dict, config) -> list:
    return [c for c in board["cards"] if c["status"] == RUNNING and c["short"] in config.repos and c["open"]]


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
    No label marks it: the card in Running is what keeps the slot taken (#2045)."""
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


TRUSTED_LOGINS = {"rzvdaniel", "rzvdaniel-bot"}
NEXT_ROUND = re.compile(r"next round", re.I)


def merged_pr_blocking(card: dict) -> dict | None:
    """A merged pull request that already did the card's work (it closes the issue or is on the card's own agent/<N>- branch), or None. A "next round" comment from the owner or the bot that is newer
    than the merge means the work goes on, so then nothing blocks. A merge time that is unknown counts as older than any comment."""
    own = f"agent/{card['number']}-"
    part_of = re.compile(r"\bpart of\s+(\S+/\S+)?#%d\b" % card["number"], re.I)
    merged = [p for p in card["prs"] if p.get("state") == "MERGED"
              and (p.get("closes") or (str(p.get("headRefName") or "").startswith(own)
                                       and not part_of.search(p.get("body") or "")))]  # a mention or "Part of #N" does not
    if not merged:
        return None
    pr = max(merged, key=lambda p: _ts(p.get("mergedAt")) or 0)
    merged_at = _ts(pr.get("mergedAt")) or 0
    for c in card["comments"]:
        if (c.get("author") or {}).get("login") in TRUSTED_LOGINS and not (c.get("body") or "").startswith("Waiting for: ") and NEXT_ROUND.search(c.get("body") or "") \
                and (_ts(c.get("createdAt")) or 0) > merged_at:
            return None
    return pr


def finished_own_pr(card: dict) -> dict | None:
    own = f"agent/{card['number']}-"
    merged = [p for p in card["prs"] if p.get("state") == "MERGED" and (p.get("closes") or str(p.get("headRefName") or "").startswith(own))
              and (_ts(p.get("createdAt")) or 0) >= (card.get("started") or 0)]
    return max(merged, key=lambda p: _ts(p.get("mergedAt")) or 0) if merged else None


def idle_running_comment(pr: dict) -> str:
    return pause_comment(f"PR #{pr['number']} is merged and no agent run works on this card, so it moved to {REVIEW}.",
                         "close the issue if the work is done, or comment \"next round\" and move it to Ready for agents.")


def merged_skip_comment(pr: dict) -> str:
    return pause_comment(f"PR #{pr['number']} already merged and closes this Ready card, so it is skipped.",
                         "close the issue if the work is done, or comment \"next round\" to continue it.")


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
    if not runner_ok(gh, config):
        return waiting(result, "runner", "The runner is not set up yet; nothing picked.")
    checking = verify_running(verify_runs(gh, config))
    if checking:
        return waiting(result, "release", "Release verification is running; Pick up is waiting." + verify_detail(checking))
    if taken is None:
        taken = running_issues(gh, config)
    for card in active_home:
        key = (card["repo"], card["number"])
        if key not in taken:
            taken.append(key)
    if len(taken) >= config.parallel:
        return waiting(result, "agent_go", "An agent:go issue is open; nothing to pick.")
    import time
    now = time.time()
    limits = learn_limits(gh, config, board, now)
    holders = []
    for c in running_cards(board, config):
        pr = None if c["item"] in active_home_ids or (c["repo"], c["number"]) in taken else finished_own_pr(c)
        if not pr:
            holders.append(c)
            continue
        try:
            move(gh, board, c, REVIEW)
        except BoardError:
            holders.append(c)
            continue
        said = idle_running_comment(pr)
        if not any((x.get("body") or "") == said for x in c["comments"]):
            gh.request("POST", f"/repos/{c['repo']}/issues/{c['number']}/comments", {"body": said})
        result["moved"].append(f"{c['repo']}#{c['number']} to {REVIEW}")
    if len(holders) >= config.parallel:
        why = ["an agent run works on it" if c["item"] in active_home_ids or (c["repo"], c["number"]) in taken
               else "no agent run works on it but no merged pull request of its own closes it" for c in holders]
        return waiting(result, "running", "; ".join(f"{c['short']}#{c['number']} is in Running ({w})" for c, w in zip(holders, why)) + "; nothing to pick until it leaves.")
    busy = busy_tools(config, board, taken)
    agent, until = choose_agent(config, limits, now, busy)
    if not agent:
        return waiting(result, "limit" if until else "busy", no_agent_message(config, until, busy))
    running_areas = {a for a in (area(c) for c in board["cards"] if (c["repo"], c["number"]) in taken) if a}
    for card in board["cards"]:
        if card["status"] not in (REVIEW, READY, INBOX) or card["short"] not in config.repos or not card["open"]:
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
                       {"body": pause_comment(f"PR #{pr['number']} still needs changes after 2 fix rounds (the card went back to Inbox).",
                                              "say what to change in a comment and move the card to Ready for agents, or close the pull request.")})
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
        blocking = merged_pr_blocking(card)
        if blocking:
            # its own PR already merged: the card is not started again, and Agent Keeper does not move it (#2034). Say why once.
            said = merged_skip_comment(blocking)
            if not any((c.get("body") or "") == said for c in card["comments"]):
                gh.request("POST", f"/repos/{card['repo']}/issues/{card['number']}/comments", {"body": said})
            continue
        if taken and (not area(card) or area(card) in running_areas):
            continue  # a second run starts only in another area than the one running
        start(gh, config, board, card, agent)
        result["picked"] = f"{card['repo']}#{card['number']}"
        result["message"] = f"Picked {result['picked']}."
        return result
    result["message"] = result["message"] or "No Ready card."
    return result


def waiting_cards(board: dict, config: Config) -> list:
    """Open cards in Inbox or Ready whose last pause comment ("Waiting for:" and "To continue:") has no later comment from the owner or the bot, oldest first."""
    found = []
    for card in board["cards"]:
        if card["status"] not in (INBOX, READY) or card["short"] not in config.repos or not card["open"]:
            continue
        comments = card["comments"]
        for index in range(len(comments) - 1, -1, -1):
            lines = (comments[index].get("body") or "").split("\n")
            if lines[0].startswith("Waiting for: ") and len(lines) > 1 and lines[1].startswith("To continue: "):
                break
        else:
            continue
        if any((c.get("author") or {}).get("login") in TRUSTED_LOGINS for c in comments[index + 1:]):
            continue
        found.append({"repo": card["short"], "number": card["number"], "title": card["title"], "url": card["url"],
                      "waitingFor": lines[0][len("Waiting for: "):], "toContinue": lines[1][len("To continue: "):],
                      "since": _ts(comments[index].get("createdAt")) or 0})
    return sorted(found, key=lambda c: c["since"])


def waiting(result: dict, reason: str, message: str) -> dict:
    result["message"] = message
    result["waiting"] = reason
    return result


def verify_detail(run: dict) -> str:
    version = (run.get("display_title") or "").strip()
    started = _ts(run.get("run_started_at") or run.get("created_at"))
    text = " (" + version + ")" if version else ""
    return text + (f" since {_clock(started)} UTC" if started else "")


def _clock(epoch: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%H:%M")


def verify_report(runs: list) -> dict:
    """The release check holding the queue now (title, start) and how long the finished ones took, newest first."""
    active = verify_running(runs)
    done = []
    for run in runs:
        if run.get("status") != "completed":
            continue
        start, end = _ts(run.get("run_started_at") or run.get("created_at")), _ts(run.get("updated_at"))
        if start and end and end >= start:
            done.append({"title": run.get("display_title") or "", "minutes": round((end - start) / 60), "ended": end})
    return {"active": {"title": active.get("display_title") or "", "started": _ts(active.get("run_started_at") or active.get("created_at"))} if active else None,
            "finished": done[:5]}


def verify_runs(gh: GitHub, config: Config) -> list:
    """Recent runs of verify-release.yml on HOME_REPO (empty when GitHub cannot be read)."""
    try:
        listing = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/workflows/verify-release.yml/runs?per_page=20") or {}
        return listing.get("workflow_runs") or []
    except BoardError:
        return []


def verify_running(runs: list) -> dict | None:
    """The active (queued or in-progress) verify-release.yml run, if any."""
    return next((r for r in runs if r.get("status") != "completed"), None)


def last_agent_run(gh: GitHub, config: Config):
    """When the newest agent-issue.yml run on the home repository started (epoch seconds), or None when there is none. One request."""
    listing = gh.get(f"/repos/{config.full(HOME_REPO)}/actions/workflows/agent-issue.yml/runs?per_page=1") or {}
    runs = listing.get("workflow_runs") or []
    return _ts(runs[0].get("run_started_at") or runs[0].get("created_at")) if runs else None


def board_readable(gh: GitHub, config: Config) -> bool:
    """True when GitHub accepts the token for the board (one GraphQL request); False when it refuses it. An unreachable GitHub raises BoardError."""
    try:
        gh.graphql("query($login: String!, $number: Int!) { repositoryOwner(login: $login) { ... on User { projectV2(number: $number) { id } } ... on Organization { projectV2(number: $number) { id } } } }",
                   {"login": config.owner, "number": config.number})
        return True
    except BoardError as error:
        if "HTTP 401" in str(error) or "HTTP 403" in str(error) or "refused the board query" in str(error):
            return False
        raise


def board_total(gh: GitHub, config: Config) -> int:
    out = gh.graphql("query($login: String!, $number: Int!) { repositoryOwner(login: $login) { ... on User { projectV2(number: $number) { items(first: 1) { totalCount } } } ... on Organization { projectV2(number: $number) { items(first: 1) { totalCount } } } } }",
                     {"login": config.owner, "number": config.number})
    return int(((((out or {}).get("repositoryOwner") or {}).get("projectV2") or {}).get("items") or {}).get("totalCount") or 0)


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


def _ts(value):
    from datetime import datetime
    if isinstance(value, (int, float)):
        return value
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() if value else None
    except (ValueError, AttributeError):
        return None
