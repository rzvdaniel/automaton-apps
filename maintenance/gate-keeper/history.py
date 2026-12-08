"""Local SQLite history for Gate Keeper so attack origins persist beyond active ban expiry."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

RETENTION_DAYS = 30
DAY = 86400


def _iso(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: str | None) -> int | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return int((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp())


class History:
    def __init__(self, path: str | None):
        self.path = path
        if path:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with closing(self._connect()) as db:
                with db:
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS ban_events ("
                        "jail TEXT NOT NULL, ip TEXT NOT NULL, banned_at INTEGER NOT NULL, "
                        "expires_at INTEGER, country TEXT, PRIMARY KEY (jail, ip, banned_at))"
                    )
                    db.execute("CREATE INDEX IF NOT EXISTS idx_ban_events_time ON ban_events (banned_at)")
                    db.execute("CREATE INDEX IF NOT EXISTS idx_ban_events_ip ON ban_events (ip)")

    def _connect(self) -> sqlite3.Connection:
        assert self.path is not None
        return sqlite3.connect(self.path, timeout=5)

    def record(self, jails: list[dict], now: float) -> None:
        if not self.path:
            return
        rows = []
        for jail in jails:
            name = jail.get("name") or ""
            for ban in jail.get("bans") or []:
                ip = ban.get("ip")
                banned_epoch = _parse_iso(ban.get("bannedAt"))
                if not ip or banned_epoch is None:
                    continue
                rows.append((name, ip, banned_epoch, _parse_iso(ban.get("expiresAt")), ban.get("country") or ""))
        cutoff = int(now - RETENTION_DAYS * DAY)
        try:
            with closing(self._connect()) as db:
                with db:
                    if rows:
                        db.executemany(
                            "INSERT OR IGNORE INTO ban_events (jail, ip, banned_at, expires_at, country) VALUES (?, ?, ?, ?, ?)",
                            rows,
                        )
                    db.execute("DELETE FROM ban_events WHERE banned_at < ?", (cutoff,))
        except sqlite3.Error:
            pass

    def origins_since(self, since_epoch: float) -> list[tuple[str, int]]:
        if not self.path:
            return []
        try:
            with closing(self._connect()) as db:
                rows = db.execute(
                    "SELECT country, COUNT(*) FROM ban_events WHERE banned_at >= ? AND country != '' "
                    "GROUP BY country ORDER BY COUNT(*) DESC, country ASC",
                    (int(since_epoch),),
                ).fetchall()
            return [(str(code), int(count)) for code, count in rows]
        except sqlite3.Error:
            return []

    def ip_summary(self, ip: str, now: float) -> dict:
        empty = {"count30d": 0, "jails": [], "firstSeen": None, "lastSeen": None}
        if not self.path:
            return empty
        cutoff = int(now - RETENTION_DAYS * DAY)
        try:
            with closing(self._connect()) as db:
                row = db.execute(
                    "SELECT COUNT(*), MIN(banned_at), MAX(banned_at) FROM ban_events WHERE ip = ? AND banned_at >= ?",
                    (ip, cutoff),
                ).fetchone()
                jails = [
                    r[0] for r in db.execute(
                        "SELECT DISTINCT jail FROM ban_events WHERE ip = ? AND banned_at >= ? ORDER BY jail",
                        (ip, cutoff),
                    ).fetchall()
                ]
        except sqlite3.Error:
            return empty
        if not row or not row[0]:
            return empty
        return {"count30d": int(row[0]), "jails": jails, "firstSeen": _iso(row[1]), "lastSeen": _iso(row[2])}
