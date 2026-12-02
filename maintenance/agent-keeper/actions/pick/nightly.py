"""The nightly full release install check: dispatch release-install-check.yml (depth full, mode all) for the newest server release
unless that release already has a passed or running full run. The last dispatch is kept in a repository variable of the home repository."""

from __future__ import annotations

import json
import time

import board

CHECK_REPO = "automaton"
WORKFLOW = "release-install-check.yml"
RECORD_VARIABLE = "AGENT_NIGHTLY"  # {"version", "runId", "url", "dispatchedAt"} of the last dispatch
NIGHTLY_HOUR = 2  # UTC


def newest_release(gh, config) -> str:
    """The newest published server release, as a version like 0.2.212 (server-v tags, no drafts or prereleases)."""
    for release in gh.get(f"/repos/{config.full(CHECK_REPO)}/releases?per_page=30") or []:
        tag = str(release.get("tag_name") or "")
        if tag.startswith("server-v") and not release.get("draft") and not release.get("prerelease"):
            return tag[len("server-v"):]
    raise board.BoardError("No published server release found.")


def read_record(gh, config) -> dict:
    try:
        data = gh.get(f"/repos/{config.full(board.HOME_REPO)}/actions/variables/{RECORD_VARIABLE}") or {}
        record = json.loads(data.get("value") or "{}")
    except (board.BoardError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def write_record(gh, config, record: dict) -> None:
    base = f"/repos/{config.full(board.HOME_REPO)}/actions/variables"
    body = {"name": RECORD_VARIABLE, "value": json.dumps(record, sort_keys=True)}
    try:
        gh.request("PATCH", f"{base}/{RECORD_VARIABLE}", body)
    except board.BoardError as error:
        if "HTTP 404" not in str(error):
            raise
        gh.request("POST", base, body)


def run_outcome(gh, config, run_id) -> str:
    """running, passed, failed or unknown for one run of the check."""
    try:
        run = gh.get(f"/repos/{config.full(CHECK_REPO)}/actions/runs/{int(run_id)}") or {}
    except (board.BoardError, TypeError, ValueError):
        return "unknown"
    if run.get("status") != "completed":
        return "running"
    return "passed" if run.get("conclusion") == "success" else "failed"


def last_result(gh, config) -> dict | None:
    """What the page shows: {"version", "state", "url", "dispatchedAt"} of the last nightly run, or None when none ran yet."""
    record = read_record(gh, config)
    if not record.get("runId"):
        return None
    url = record.get("url") or ""
    return {"version": record.get("version"), "state": run_outcome(gh, config, record["runId"]),
            "url": url if str(url).startswith("https://github.com/") else None, "dispatchedAt": record.get("dispatchedAt")}


def due(record: dict, now: float) -> bool:
    """True when the last 02:00 UTC has passed without a dispatch (a missed night, started on the next start)."""
    slot = now - (now % 86400) + NIGHTLY_HOUR * 3600
    if slot > now:
        slot -= 86400
    try:
        return float(record.get("dispatchedAt") or 0) < slot
    except (TypeError, ValueError):
        return True


def find_run(gh, config, since: float, tries: int = 6, sleep=time.sleep):
    """The workflow_dispatch run created at or after `since` (the dispatch call returns no run id)."""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since - 5))
    for attempt in range(tries):
        listing = gh.get(f"/repos/{config.full(CHECK_REPO)}/actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&created=%3E%3D{stamp}&per_page=5") or {}
        runs = listing.get("workflow_runs") or []
        if runs:
            return min(runs, key=lambda r: r.get("created_at") or "")
        if attempt + 1 < tries:
            sleep(5)
    return None


def nightly(gh, config, now: float | None = None, sleep=time.sleep) -> dict:
    """One pass: dispatch the full check for the newest release unless it has a passed or running full run."""
    now = time.time() if now is None else now
    version = newest_release(gh, config)
    record = read_record(gh, config)
    if record.get("version") == version and record.get("runId"):
        outcome = run_outcome(gh, config, record["runId"])
        if outcome in ("passed", "running"):
            return {"started": False, "version": version, "state": outcome, "message": f"{version} already has a full check ({outcome}); nothing started."}
    gh.request("POST", f"/repos/{config.full(CHECK_REPO)}/actions/workflows/{WORKFLOW}/dispatches",
               {"ref": "main", "inputs": {"version": version, "depth": "full", "mode": "all"}})
    run = find_run(gh, config, now, sleep=sleep)
    record = {"version": version, "runId": run.get("id") if run else None, "url": run.get("html_url") if run else None, "dispatchedAt": int(now)}
    write_record(gh, config, record)
    return {"started": True, "version": version, "state": "running", "url": record["url"], "message": f"Started the full check for {version}."}
