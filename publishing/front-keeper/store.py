"""Front Keeper: turns the server's public marketplace listing into the cards the page shows."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
DEFAULT_ACCENT = "#0f766e"
DEFAULT_TITLE = "Apps"


def clean_accent(value: str | None) -> str:
    value = (value or "").strip()
    return value if HEX_COLOR.match(value) else DEFAULT_ACCENT


def safe_url(value: str | None) -> str:
    """Only http(s) addresses or a path on this site; anything else (javascript:, data:) becomes empty."""
    value = (value or "").strip()
    if not value:
        return ""
    if value.startswith("/") and not value.startswith("//"):
        return value
    parts = urlsplit(value)
    return value if parts.scheme in ("http", "https") and parts.netloc else ""


def parse_categories(raw: str | None) -> list[str]:
    return [c.strip() for c in (raw or "").split(",") if c.strip()]


def asset_url(base: str, url: str | None) -> str:
    """Makes a listing's image address absolute against the server it came from."""
    if not url:
        return ""
    return safe_url(urljoin(base.rstrip("/") + "/", url.lstrip("/")) if not url.startswith(("http://", "https://")) else url)


def card(base: str, raw: dict) -> dict | None:
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("name"):
        return None
    shots = raw.get("screenshots") if isinstance(raw.get("screenshots"), list) else []
    shots = sorted((s for s in shots if isinstance(s, dict) and s.get("imageUrl")), key=lambda s: s.get("sortOrder") or 0)
    return {
        "id": str(raw["id"]),
        "name": str(raw["name"]),
        "summary": str(raw.get("summary") or ""),
        "description": str(raw.get("description") or ""),
        "category": str(raw.get("category") or ""),
        "icon": asset_url(base, raw.get("thumbnailUrl")),
        "openUrl": safe_url(raw.get("publicUrl")) if raw.get("canLaunch", True) else "",
        "screenshots": [{"url": asset_url(base, s["imageUrl"]), "caption": str(s.get("caption") or "")} for s in shots],
        "updatedAt": str(raw.get("updatedAt") or raw.get("publishedAt") or ""),
    }


def build_listing(base: str, rows, allowed: list[str]) -> list[dict]:
    """Cards sorted by name; when `allowed` is not empty only those categories (case-insensitive) are kept."""
    wanted = {c.lower() for c in allowed}
    cards = [c for c in (card(base, r) for r in rows if isinstance(rows, list)) if c]
    if wanted:
        cards = [c for c in cards if c["category"].lower() in wanted]
    return sorted(cards, key=lambda c: c["name"].lower())
