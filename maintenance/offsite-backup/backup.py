"""Server calls for the Backup Warden page: read the server's backups and ask it to make a new one."""

from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

USER_AGENT = "Automaton-Offsite-Backup"
MINIMUM_KEEP, MAXIMUM_KEEP = 3, 365
TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
BACKUP_NAME = re.compile(r"automaton-[0-9]{8}T[0-9]{6}Z")
APP_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
STATUS = {400: "invalid", 403: "forbidden", 404: "not_found", 409: "conflict", 503: "unavailable"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # the app key is never sent to another address
        return None


class Settings:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.api_base_url = (env.get("AUTOMATON_API_URL", "").strip() or env.get("API_BASE_URL", "").strip()).rstrip("/")
        self.api_key = env.get("APP_AUTOMATON_API_KEY", "").strip()


def call(settings: Settings, method: str, path: str, viewer_token: str | None = None, timeout: float = 30, opener=None,
         body: dict | None = None, permission: str = "backups:run"):
    """Calls one fixed endpoint. Returns (status, data, message); status is ok, forbidden, not_found, conflict,
    unavailable, no_key, not_configured or error."""
    if not settings.api_base_url:
        return "not_configured", None, "The server address (AUTOMATON_API_URL) is not set."
    if not settings.api_key:
        return "no_key", None, "The app has no key yet."
    headers = {"Authorization": "Bearer " + settings.api_key, "Accept": "application/json", "User-Agent": USER_AGENT}
    if viewer_token:
        headers["X-Automaton-Viewer-Token"] = viewer_token
    payload = b"" if method == "POST" else None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode()
    request = Request(settings.api_base_url + path, method=method, headers=headers, data=payload)
    try:
        with (opener or build_opener(_NoRedirect())).open(request, timeout=timeout) as response:
            return "ok", json.loads(response.read(2_000_000).decode("utf-8") or "null"), None
    except HTTPError as error:
        status = STATUS.get(error.code)
        if not status:
            return "error", None, f"The server answered HTTP {error.code}."
        message = ""
        try:
            answer = json.loads(error.read(10_000).decode("utf-8"))
            message = answer.get("error") or answer.get("message") or ""
        except (ValueError, OSError, AttributeError):
            pass
        if status == "forbidden":
            message = "Only a system administrator can do this, and an administrator must approve " + permission + " for this app."
        return status, None, message or f"The server answered HTTP {error.code}."
    except (URLError, OSError, ValueError) as error:
        return "error", None, f"The server could not be reached: {type(error).__name__}."


def backups(settings: Settings, **kwargs):
    """The server's backups (permission backups:read), reduced to what the page shows."""
    status, data, message = call(settings, "GET", "/api/Install/backups", **kwargs)
    if status != "ok" or not isinstance(data, dict):
        return status, None, message
    items = [b for b in data.get("backups") or [] if isinstance(b, dict)]
    nightly = [b for b in items if not is_safety(b)]
    newest = max(nightly, key=lambda b: str(b.get("createdAt") or ""), default=None)
    return "ok", {
        "settings": _settings(data, items),
        "warnings": _warnings(data.get("warnings")),
        "lastSuccessAt": data.get("lastSuccessAt"), "lastError": data.get("lastError"), "count": len(nightly), "safetyCount": len(items) - len(nightly),
        "newest": {"name": newest.get("name"), "createdAt": newest.get("createdAt"), "sizeBytes": newest.get("sizeBytes")} if newest else None,
    }, None


def is_safety(item: dict) -> bool:
    kind = str(item.get("kind") or item.get("type") or "").lower()
    return "safety" in kind or "safety" in str(item.get("name") or "").lower()


def _warnings(raw) -> list:
    found = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            item = {"message": item}
        if not isinstance(item, dict):
            continue
        message = str(item.get("message") or item.get("warning") or "").strip()[:300]
        app = str(item.get("appName") or item.get("app") or item.get("appId") or "").strip()[:128]
        if message or app:
            found.append({"app": app, "message": message})
    return found[:20]


def _settings(data: dict, items: list) -> dict | None:
    # Servers without the settings request (rzvdaniel/automaton#2200) do not send nightlyTime at all.
    if "nightlyTime" not in data or not isinstance(data.get("keep"), int) or data["keep"] < 1:
        return None
    return {"keep": data["keep"], "time": data.get("nightlyTime"), "nextRunAt": data.get("nextRunAt"), "count": len([b for b in items if not is_safety(b)]),
            "usedBytes": sum((b.get("sizeBytes") or 0) + (b.get("archiveSizeBytes") or 0) for b in items)}


def save_settings(settings: Settings, viewer_token: str | None, keep, time, **kwargs):
    """Asks the server to change how many backups it keeps and when the nightly backup runs (permission backups:run)."""
    if not viewer_token:
        return "forbidden", None, "Only a system administrator can do this, and an administrator must approve backups:run for this app."
    if type(keep) is not int or not MINIMUM_KEEP <= keep <= MAXIMUM_KEEP or not isinstance(time, str) or not TIME.fullmatch(time):
        return "invalid", None, f"Keep between {MINIMUM_KEEP} and {MAXIMUM_KEEP} backups and give the nightly time as HH:mm (UTC)."
    status, data, message = call(settings, "PUT", "/api/Install/backups/settings", viewer_token, body={"keep": keep, "time": time}, **kwargs)
    if status == "not_found":
        message = "This server cannot change backup settings from an app. Update the server."
    return status, data, message


def restorable(settings: Settings, **kwargs):
    """The backups still on the server with the apps each holds, and the last app restore."""
    status, data, message = call(settings, "GET", "/api/Install/backups", **kwargs)
    # Servers without the app restore (rzvdaniel/automaton#2201) do not send appRestore at all.
    if status != "ok" or not isinstance(data, dict) or "appRestore" not in data:
        return status, None, message
    names_status, listed, _ = call(settings, "GET", "/api/apps/status", permission="apps:read-status", **kwargs)
    names = {str(a.get("id")): str(a.get("name")) for a in listed if isinstance(a, dict) and a.get("name")} if names_status == "ok" and isinstance(listed, list) else {}
    found = []
    for item in data.get("backups") or []:
        apps = [{"id": a["id"], "name": names.get(a["id"]) or a["id"], "sizeBytes": a.get("sizeBytes") or 0}
                for a in (item.get("apps") or []) if isinstance(a, dict) and APP_ID.fullmatch(str(a.get("id")))]
        if apps and BACKUP_NAME.fullmatch(str(item.get("name"))):
            found.append({"name": item["name"], "createdAt": item.get("createdAt"), "apps": sorted(apps, key=lambda a: a["name"].lower())})
    found.sort(key=lambda b: b["name"], reverse=True)
    return "ok", {"backups": found, "last": data.get("appRestore"), "namesMissing": names_status != "ok"}, None


def restore_app(settings: Settings, viewer_token: str | None, backup, app, **kwargs):
    """Asks the server to restore one app's data from a backup it still has (permission backups:restore)."""
    if not viewer_token:
        return "forbidden", None, "Only a system administrator can do this, and an administrator must approve backups:restore for this app."
    if not isinstance(backup, str) or not BACKUP_NAME.fullmatch(backup) or not isinstance(app, str) or not APP_ID.fullmatch(app):
        return "invalid", None, "Choose a backup that is still on the server and an app that backup holds data for."
    status, data, message = call(settings, "POST", "/api/Install/backups/restore-app", viewer_token,
                                 body={"backup": backup, "app": app}, permission="backups:restore", **kwargs)
    if status == "not_found":
        message = "This server cannot restore one app from an app. Update the server."
    return status, data, message


def run_backup(settings: Settings, viewer_token: str | None, **kwargs):
    """Asks the server for a new backup (permission backups:run). The viewer's token is what proves an administrator pressed the button."""
    if not viewer_token:
        return "forbidden", None, "Only a system administrator can do this, and an administrator must approve backups:run for this app."
    return call(settings, "POST", "/api/Install/backups/run", viewer_token, **kwargs)
