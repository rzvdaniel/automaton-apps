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


def parse_tags(value) -> list[str]:
    """The listing's tags as a list; it sends one comma-separated string."""
    parts = [str(v) for v in value] if isinstance(value, list) else str(value or "").split(",")
    return [p.strip() for p in parts if p.strip()]


def accent_text(accent: str) -> str:
    """Readable text on the brand colour: dark ink on light colours, white on dark ones (WCAG contrast)."""
    try:
        code = accent.strip().lstrip("#")
        if len(code) == 3:
            code = "".join(c * 2 for c in code)
        rgb = [int(code[i:i + 2], 16) / 255 for i in (0, 2, 4)]

        def luminance(channels):
            def linear(c):
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            r, g, b = (linear(c) for c in channels)
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        background = luminance(rgb)
        white = 1.05 / (background + 0.05)
        ink = (background + 0.05) / (luminance([0x17 / 255, 0x18 / 255, 0x1C / 255]) + 0.05)
        return "#17181c" if ink >= white else "#ffffff"
    except (ValueError, IndexError):
        return "#ffffff"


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
        "creator": str(raw.get("creatorDisplayName") or raw.get("creatorPublicUsername") or ""),
        "tags": parse_tags(raw.get("tags")),
        "icon": asset_url(base, raw.get("thumbnailUrl")),
        "openUrl": safe_url(raw.get("publicUrl")) if raw.get("canLaunch", True) else "",
        "screenshots": [{"url": asset_url(base, s["imageUrl"]), "caption": str(s.get("caption") or "")} for s in shots],
        "publishedAt": str(raw.get("publishedAt") or ""),
        "updatedAt": str(raw.get("updatedAt") or raw.get("publishedAt") or ""),
    }


def build_listing(base: str, rows, allowed: list[str]) -> list[dict]:
    """Cards sorted by name; when `allowed` is not empty only those categories (case-insensitive) are kept."""
    wanted = {c.lower() for c in allowed}
    cards = [c for c in (card(base, r) for r in rows if isinstance(rows, list)) if c]
    if wanted:
        cards = [c for c in cards if c["category"].lower() in wanted]
    return sorted(cards, key=lambda c: c["name"].lower())
