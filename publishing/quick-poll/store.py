from contextlib import contextmanager
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MAX_QUESTION_LEN = 200
MAX_OPTION_LEN = 120
MIN_OPTIONS = 2
MAX_OPTIONS = 8


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class PollStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS polls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE,
                    question TEXT NOT NULL,
                    allow_multiple INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS options (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    poll_id INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    label TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS votes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    poll_id INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
                    option_id INTEGER NOT NULL REFERENCES options(id) ON DELETE CASCADE,
                    voter_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(poll_id, option_id, voter_id)
                );
                CREATE INDEX IF NOT EXISTS idx_options_poll ON options(poll_id, position);
                CREATE INDEX IF NOT EXISTS idx_votes_poll ON votes(poll_id);
                """
            )

    def create_poll(self, question: str, options: list[str], allow_multiple: bool = False) -> dict:
        clean_q = (question or "").strip()
        if not clean_q:
            raise ValueError("Question is required.")
        if len(clean_q) > MAX_QUESTION_LEN:
            raise ValueError(f"Question must be at most {MAX_QUESTION_LEN} characters.")

        clean_opts = [o.strip() for o in (options or []) if isinstance(o, str) and o.strip()]
        if len(clean_opts) < MIN_OPTIONS:
            raise ValueError(f"Provide at least {MIN_OPTIONS} non-empty options.")
        if len(clean_opts) > MAX_OPTIONS:
            raise ValueError(f"Provide at most {MAX_OPTIONS} options.")
        for opt in clean_opts:
            if len(opt) > MAX_OPTION_LEN:
                raise ValueError(f"Each option must be at most {MAX_OPTION_LEN} characters.")

        slug = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8].lower()
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO polls (slug, question, allow_multiple, created_at) VALUES (?, ?, ?, ?)",
                (slug, clean_q, 1 if allow_multiple else 0, now),
            )
            poll_id = cur.lastrowid
            for idx, label in enumerate(clean_opts):
                conn.execute(
                    "INSERT INTO options (poll_id, position, label) VALUES (?, ?, ?)",
                    (poll_id, idx, label),
                )
        return self.get_poll(slug)  # type: ignore[return-value]

    def get_poll(self, slug: str, voter_id: str | None = None) -> dict | None:
        clean_slug = (slug or "").strip().lower()
        if not clean_slug:
            return None
        with self._connect() as conn:
            poll = conn.execute(
                "SELECT id, slug, question, allow_multiple, created_at FROM polls WHERE slug = ?",
                (clean_slug,),
            ).fetchone()
            if poll is None:
                return None

            rows = conn.execute(
                """
                SELECT o.id, o.label, COUNT(v.id) AS vote_count
                FROM options o
                LEFT JOIN votes v ON v.option_id = o.id
                WHERE o.poll_id = ?
                GROUP BY o.id
                ORDER BY o.position ASC
                """,
                (poll["id"],),
            ).fetchall()

            voted_option_ids: list[int] = []
            if voter_id:
                voted_rows = conn.execute(
                    "SELECT option_id FROM votes WHERE poll_id = ? AND voter_id = ?",
                    (poll["id"], voter_id),
                ).fetchall()
                voted_option_ids = [r["option_id"] for r in voted_rows]

            total_voters = conn.execute(
                "SELECT COUNT(DISTINCT voter_id) AS c FROM votes WHERE poll_id = ?",
                (poll["id"],),
            ).fetchone()["c"]

        total_votes = sum(r["vote_count"] for r in rows)
        return {
            "slug": poll["slug"],
            "question": poll["question"],
            "allowMultiple": bool(poll["allow_multiple"]),
            "createdAt": poll["created_at"],
            "totalVotes": total_votes,
            "totalVoters": total_voters,
            "hasVoted": len(voted_option_ids) > 0,
            "votedOptionIds": voted_option_ids,
            "options": [
                {"id": r["id"], "label": r["label"], "votes": r["vote_count"]}
                for r in rows
            ],
        }

    def vote(self, slug: str, option_ids: list[int], voter_id: str) -> dict:
        if not voter_id or len(voter_id) > 64:
            raise ValueError("Invalid voter token.")
        unique_ids = list(dict.fromkeys(int(x) for x in option_ids))
        if not unique_ids:
            raise ValueError("Select at least one option.")

        with self._connect() as conn:
            poll = conn.execute(
                "SELECT id, allow_multiple FROM polls WHERE slug = ?",
                ((slug or "").strip().lower(),),
            ).fetchone()
            if poll is None:
                raise KeyError("Poll not found.")

            if not poll["allow_multiple"] and len(unique_ids) > 1:
                raise ValueError("This poll allows only one choice.")

            already = conn.execute(
                "SELECT 1 FROM votes WHERE poll_id = ? AND voter_id = ? LIMIT 1",
                (poll["id"], voter_id),
            ).fetchone()
            if already is not None:
                raise PermissionError("You have already voted on this poll.")

            valid_rows = conn.execute(
                "SELECT id FROM options WHERE poll_id = ?",
                (poll["id"],),
            ).fetchall()
            valid_ids = {r["id"] for r in valid_rows}
            if any(oid not in valid_ids for oid in unique_ids):
                raise ValueError("Invalid option selected.")

            now = _now_iso()
            for oid in unique_ids:
                conn.execute(
                    "INSERT INTO votes (poll_id, option_id, voter_id, created_at) VALUES (?, ?, ?, ?)",
                    (poll["id"], oid, voter_id, now),
                )
        return self.get_poll(slug, voter_id=voter_id)  # type: ignore[return-value]


def default_db_path() -> Path:
    data_dir = os.environ.get("AUTOMATON_APP_DATA_DIR") or os.environ.get("AUTOMATON_DATA_DIR") or os.environ.get("DATA_DIR") or "data"
    return Path(data_dir) / "quick-poll.db"
