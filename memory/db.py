import json
import sqlite3
from pathlib import Path
from config import DB_PATH
from agents.matcher import cosine
from agents.schemas import ConceptCard, IdeaPlan


def _connect() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def init_db() -> None:
    with _connect() as conn:
        # Older versions stored problem/target_user/solution. Keep that data by
        # renaming the old table instead of dropping it.
        cols = _columns(conn, "ideas")
        if cols and "plan" not in cols:
            conn.execute("ALTER TABLE ideas RENAME TO ideas_legacy")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS ideas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                raw_text TEXT NOT NULL,
                title TEXT NOT NULL,
                tags TEXT NOT NULL,
                plan TEXT NOT NULL,
                scope TEXT,
                embedding TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Ideas saved before scope/embedding existed: add the columns empty and
        # let backfill fill them in.
        cols = _columns(conn, "ideas")
        for col in ("scope", "embedding"):
            if col not in cols:
                conn.execute(f"ALTER TABLE ideas ADD COLUMN {col} TEXT")

        # Conversation memory: every message, and which idea it was about.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversation (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                idea_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


def save_idea(raw_text: str, card: ConceptCard, plan: IdeaPlan, embedding: list[float]) -> int:
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO ideas (raw_text, title, tags, plan, scope, embedding)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                raw_text,
                card.title,
                json.dumps(card.tags),
                plan.model_dump_json(),
                card.scope,
                json.dumps(embedding),
            ),
        )
        return int(cur.lastrowid)


def list_ideas() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT id, title, tags, created_at FROM ideas ORDER BY id DESC"
        ).fetchall()


def find_similar_ideas(embedding: list[float], min_score: float, k: int = 5) -> list[dict]:
    """The k saved ideas closest in meaning to `embedding`, best first."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, title, scope, embedding FROM ideas WHERE embedding IS NOT NULL"
        ).fetchall()

    scored = []
    for row in rows:
        score = cosine(embedding, json.loads(row["embedding"]))
        if score >= min_score:
            scored.append({"id": row["id"], "title": row["title"], "scope": row["scope"], "score": score})
    return sorted(scored, key=lambda m: m["score"], reverse=True)[:k]


def set_scope_and_embedding(idea_id: int, scope: str, embedding: list[float]) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE ideas SET scope = ?, embedding = ? WHERE id = ?",
            (scope, json.dumps(embedding), idea_id),
        )


def get_idea(idea_id: int) -> sqlite3.Row | None:
    with _connect() as conn:
        return conn.execute(
            "SELECT id, raw_text, title, tags, plan, scope FROM ideas WHERE id = ?", (idea_id,)
        ).fetchone()


def update_idea(idea_id: int, new_text: str, plan: IdeaPlan) -> None:
    """Append a follow-up note to an idea and replace its plan."""
    with _connect() as conn:
        conn.execute(
            "UPDATE ideas SET raw_text = raw_text || ? || ?, plan = ? WHERE id = ?",
            ("\n\n--- follow-up ---\n\n", new_text, plan.model_dump_json(), idea_id),
        )


def get_plan(idea_id: int) -> tuple[str, IdeaPlan] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT title, plan FROM ideas WHERE id = ?", (idea_id,)
        ).fetchone()
    if row is None:
        return None
    return row["title"], IdeaPlan.model_validate_json(row["plan"])


# ---------- conversation memory ----------

def add_turn(role: str, content: str, idea_id: int | None = None, session: str = "cli") -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO conversation (session, role, content, idea_id) VALUES (?, ?, ?, ?)",
            (session, role, content, idea_id),
        )


def recent_turns(limit: int = 10, session: str = "cli") -> list[sqlite3.Row]:
    """The last `limit` messages, oldest first."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT role, content, idea_id, created_at FROM conversation "
            "WHERE session = ? ORDER BY id DESC LIMIT ?",
            (session, limit),
        ).fetchall()
    return list(reversed(rows))


def focused_idea_id(session: str = "cli") -> int | None:
    """The idea the conversation is currently about: the most recent one mentioned."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT idea_id FROM conversation WHERE session = ? AND idea_id IS NOT NULL "
            "ORDER BY id DESC LIMIT 1",
            (session,),
        ).fetchone()
    return row["idea_id"] if row else None


def clear_conversation(session: str = "cli") -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM conversation WHERE session = ?", (session,))


def set_plan(idea_id: int, plan: IdeaPlan) -> None:
    """Replace an idea's plan without adding a follow-up note (used by replan)."""
    with _connect() as conn:
        conn.execute("UPDATE ideas SET plan = ? WHERE id = ?", (plan.model_dump_json(), idea_id))


# ---------- routines (manual entries) ----------

def _ensure_routines(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS routines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            minutes INTEGER NOT NULL,
            days TEXT NOT NULL,          -- JSON list, e.g. ["mon","tue"]
            start_time TEXT NOT NULL,    -- HH:MM local time
            start_date TEXT NOT NULL,
            end_date TEXT,               -- NULL = indefinitely
            notes TEXT NOT NULL DEFAULT '',
            event_id TEXT,
            event_link TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)


def save_routine(title: str, minutes: int, days: list[str], start_time: str, start_date: str,
                 end_date: str | None, notes: str, event_id: str, event_link: str) -> int:
    with _connect() as conn:
        _ensure_routines(conn)
        cur = conn.execute(
            """INSERT INTO routines (title, minutes, days, start_time, start_date, end_date, notes, event_id, event_link)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, minutes, json.dumps(days), start_time, start_date, end_date, notes, event_id, event_link),
        )
        return int(cur.lastrowid)


def list_routines(active_only: bool = True) -> list[sqlite3.Row]:
    with _connect() as conn:
        _ensure_routines(conn)
        sql = "SELECT * FROM routines" + (" WHERE active = 1" if active_only else "") + " ORDER BY start_time"
        return conn.execute(sql).fetchall()


def get_routine(routine_id: int) -> sqlite3.Row | None:
    with _connect() as conn:
        _ensure_routines(conn)
        return conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()


def deactivate_routine(routine_id: int) -> None:
    with _connect() as conn:
        _ensure_routines(conn)
        conn.execute("UPDATE routines SET active = 0 WHERE id = ?", (routine_id,))


def delete_idea(idea_id: int) -> dict | None:
    """Delete an idea and return what was deleted (None if there was no such idea).
    Conversation turns about it are kept but no longer point at it, so the
    conversation's focus moves back to the previous idea."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE conversation SET idea_id = NULL WHERE idea_id = ?", (idea_id,))
        conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
    deleted = dict(row)
    deleted.pop("embedding", None)  # large and re-computable
    return deleted
