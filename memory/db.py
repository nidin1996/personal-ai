import json
import sqlite3
from pathlib import Path
from config import DB_PATH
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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


def save_idea(raw_text: str, card: ConceptCard, plan: IdeaPlan) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO ideas (raw_text, title, tags, plan) VALUES (?, ?, ?, ?)",
            (raw_text, card.title, json.dumps(card.tags), plan.model_dump_json()),
        )
        return int(cur.lastrowid)


def list_ideas() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT id, title, tags, created_at FROM ideas ORDER BY id DESC"
        ).fetchall()


def get_plan(idea_id: int) -> tuple[str, IdeaPlan] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT title, plan FROM ideas WHERE id = ?", (idea_id,)
        ).fetchone()
    if row is None:
        return None
    return row["title"], IdeaPlan.model_validate_json(row["plan"])
