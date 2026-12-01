"""Shelf Keeper: reads catalog.json files and turns them into the cards the page shows."""

from __future__ import annotations

import re
from urllib.parse import quote

HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
SOURCE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?:@([A-Za-z0-9_./-]{1,100}))?$")
SAFE_PART = re.compile(r"^[A-Za-z0-9_.-]+$")
COMMIT = re.compile(r"^[0-9a-fA-F]{7,64}$")
DEFAULT_ACCENT = "#0f766e"
DEFAULT_TITLE = "Apps to install"
DEFAULT_SOURCES = "rzvdaniel/automaton-apps"


def clean_accent(value: str | None) -> str:
    value = (value or "").strip()
    return value if HEX_COLOR.match(value) else DEFAULT_ACCENT


def parse_sources(raw: str | None) -> list[tuple[str, str]]:
    """`owner/repo` or `owner/repo@branch`, comma-separated; invalid entries and repeats are dropped. Empty means the default."""
    out: list[tuple[str, str]] = []
    for part in (raw or "").replace("\n", ",").split(","):
        m = SOURCE.match(part.strip())
        if m and ".." not in (m.group(2) or "") and (m.group(1), m.group(2) or "main") not in out:
            out.append((m.group(1), m.group(2) or "main"))
    return out or parse_sources(DEFAULT_SOURCES)


def catalog_url(repo: str, ref: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{quote(ref, safe='/')}/catalog.json"


def safe_url(value) -> str:
    value = str(value or "")
    return value if value.startswith("https://") and len(value) <= 500 and not any(c in value for c in " \"'<>\\") else ""


def asset_url(value, repo: str, folder: str, commit: str) -> str:
    """An https address as is; a safe relative path becomes its raw.githubusercontent.com address at the listed commit."""
    value = str(value or "").strip()
    if value.startswith("https://"):
        return safe_url(value)
    parts = value.split("/")
    if folder and commit and all(SAFE_PART.match(p) and p != ".." for p in parts):
        return f"https://raw.githubusercontent.com/{repo}/{commit}/{folder}/{value}"
    return ""


def parse_catalog(source_repo: str, data) -> list[dict]:
    """The cards of one catalog.json; entries without an id, name or a safe folder/commit are skipped."""
    rows = data.get("apps") if isinstance(data, dict) else None
    repo = data.get("repo") if isinstance(data, dict) else None
    repo = repo if isinstance(repo, str) and SOURCE.match(repo) and "@" not in repo else source_repo
    cards = []
    for raw in rows if isinstance(rows, list) else []:
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("name"):
            continue
        folder, commit = str(raw.get("folder") or ""), str(raw.get("commit") or "")
        folder_ok = bool(folder) and all(SAFE_PART.match(p) and p != ".." for p in folder.split("/"))
        commit_ok = bool(COMMIT.match(commit))
        perms = raw.get("permissions") if isinstance(raw.get("permissions"), list) else []
        publisher = raw.get("publisher") if isinstance(raw.get("publisher"), dict) else {}
        shots = raw.get("screenshots") if isinstance(raw.get("screenshots"), list) else []
        tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
        cards.append({
            "key": f"{repo}:{raw['id']}",
            "id": str(raw["id"]),
            "name": str(raw["name"]),
            "summary": str(raw.get("summary") or ""),
            "category": str(raw.get("category") or ""),
            "permissions": [str(p) for p in perms],
            "publisher": str(publisher.get("name") or ""),
            "minServerVersion": str(raw.get("minServerVersion") or ""),
            "description": str(raw.get("description") or "")[:4000],
            "icon": asset_url(raw.get("icon"), repo, folder_ok and folder, commit_ok and commit),
            "screenshots": [u for u in (asset_url(x, repo, folder_ok and folder, commit_ok and commit) for x in shots[:8]) if u],
            "tags": [str(t)[:30] for t in tags[:8] if str(t).strip()],
            "version": str(raw.get("version") or ""),
            "catalog": repo,
            "folder": folder if folder_ok else "",
            "commit": commit if commit_ok else "",
            "sourceUrl": f"https://github.com/{repo}/tree/{commit}/{folder}" if folder_ok and commit_ok else "",
        })
    return cards


def merge(lists: list[list[dict]]) -> list[dict]:
    """All cards of all catalogs, sorted by name; the first catalog wins when the same key appears twice."""
    seen: dict[str, dict] = {}
    for cards in lists:
        for c in cards:
            seen.setdefault(c["key"], c)
    return sorted(seen.values(), key=lambda c: (c["name"].lower(), c["key"]))


def search(cards: list[dict], query: str = "", category: str = "") -> list[dict]:
    q = (query or "").strip().lower()
    return [c for c in cards
            if (not category or c["category"] == category)
            and (not q or q in f"{c['name']} {c['summary']} {c['category']}".lower())]
