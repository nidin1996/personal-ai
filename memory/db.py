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


def ideas_missing_embedding() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT id, raw_text, title FROM ideas WHERE embedding IS NULL OR scope IS NULL"
        ).fetchall()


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
