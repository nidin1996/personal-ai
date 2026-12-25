import json
import sqlite3
from pathlib import Path
from config import DB_PATH
from agents.matcher import cosine
from agents.names import (
    CONCENTRATE, COUNTRIES, ORES, PROSPECT, REFINED, RUNNING, SMELTING,
    make_code, pick_free, today_stamp,
)
from agents.schemas import ConceptCard, IdeaPlan

# An idea row's plan is "" while it is a prospect (not planned yet).
NO_PLAN = ""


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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                code TEXT,
                name TEXT,
                stage TEXT
            )
        """)

        # Older databases: add missing columns empty. scope/embedding are filled
        # in by backfill; code/name/stage by scripts/migrate_names.py.
        cols = _columns(conn, "ideas")
        for col in ("scope", "embedding", "code", "name", "stage"):
            if col not in cols:
                conn.execute(f"ALTER TABLE ideas ADD COLUMN {col} TEXT")
        # A code is never repeated, and an open name (ore or country) is held by
        # one item at a time. The database enforces both, so the CLI and the
        # Copilot bridge can't hand out the same name at once.
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ideas_code ON ideas(code)")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ideas_open_name ON ideas(name) "
            f"WHERE stage != '{REFINED}'"
        )
        # Codes an idea gave up when it was parked or assayed: never handed out again.
        conn.execute("CREATE TABLE IF NOT EXISTS retired_codes (code TEXT PRIMARY KEY)")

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


def _taken(conn: sqlite3.Connection, stamp: str | None = None) -> set[str]:
    """Names held by open items. With `stamp`, also names already used in a code
    on that date (e.g. a refined 261224-malachite), since codes never repeat."""
    taken = {r["name"] for r in conn.execute(
        f"SELECT name FROM ideas WHERE name IS NOT NULL AND stage != '{REFINED}'"
    )}
    if stamp:
        for table in ("ideas", "retired_codes"):
            taken |= {r["code"][7:] for r in conn.execute(
                f"SELECT code FROM {table} WHERE code LIKE ?", (f"{stamp}-%",)
            )}
    return taken


def free_names() -> tuple[list[str], list[str]]:
    """(free ores, free countries) for a new idea saved today."""
    with _connect() as conn:
        taken = _taken(conn, today_stamp())
    return sorted(set(ORES) - taken), sorted(set(COUNTRIES) - taken)


def unmigrated_count() -> int:
    """Ideas saved before codes existed (fix with scripts/migrate_names.py)."""
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM ideas WHERE code IS NULL").fetchone()[0]


def save_idea(raw_text: str, card: ConceptCard, plan: IdeaPlan | None, embedding: list[float]) -> dict | None:
    """Save a new idea and give it a name. Returns the saved row as a dict, or
    None if every ore and every country is taken (nothing is saved then).

    With a plan it becomes a running idea (concentrate) with a random free ore.
    Without one, or if the last ore was taken meanwhile, it becomes a prospect
    with a random free country, and is not planned.
    """
    stamp = today_stamp()
    with _connect() as conn:
        taken = _taken(conn, stamp)
        ore = pick_free(ORES, taken) if plan is not None else None
        if ore:
            name, stage, plan_json = ore, CONCENTRATE, plan.model_dump_json()
        else:
            name, stage, plan_json = pick_free(COUNTRIES, taken), PROSPECT, NO_PLAN
        if name is None:
            return None
        cur = conn.execute(
            """
            INSERT INTO ideas (raw_text, title, tags, plan, scope, embedding, code, name, stage)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                raw_text,
                card.title,
                json.dumps(card.tags),
                plan_json,
                card.scope,
                json.dumps(embedding),
                make_code(stamp, name),
                name,
                stage,
            ),
        )
        idea_id = int(cur.lastrowid)
    return dict(get_idea(idea_id))


_STAGE_ORDER = f"""CASE stage WHEN '{SMELTING}' THEN 0 WHEN '{CONCENTRATE}' THEN 1
                   WHEN '{PROSPECT}' THEN 2 ELSE 3 END"""


def list_ideas() -> list[sqlite3.Row]:
    """Every idea: running first, then prospects, then refined; newest first in each."""
    with _connect() as conn:
        return conn.execute(
            "SELECT id, code, name, stage, title, tags, created_at FROM ideas "
            f"ORDER BY {_STAGE_ORDER}, code DESC"
        ).fetchall()


def find_similar_ideas(embedding: list[float], min_score: float, k: int = 5) -> list[dict]:
    """The k running ideas closest in meaning to `embedding`, best first.
    Prospects and refined ideas are not offered as continuations."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, code, name, title, scope, embedding FROM ideas "
            f"WHERE embedding IS NOT NULL AND stage IN ('{RUNNING[0]}', '{RUNNING[1]}')"
        ).fetchall()

    scored = []
    for row in rows:
        score = cosine(embedding, json.loads(row["embedding"]))
        if score >= min_score:
            scored.append({
                "id": row["id"], "code": row["code"], "name": row["name"],
                "title": row["title"], "scope": row["scope"], "score": score,
            })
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
            "SELECT id, raw_text, title, tags, plan, scope, code, name, stage, created_at "
            "FROM ideas WHERE id = ?",
            (idea_id,),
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
    if row is None or row["plan"] == NO_PLAN:
        return None
    return row["title"], IdeaPlan.model_validate_json(row["plan"])


# ---------- stages (docs/naming.md) ----------

def _stamp_of(conn: sqlite3.Connection, idea_id: int) -> str:
    return conn.execute("SELECT code FROM ideas WHERE id = ?", (idea_id,)).fetchone()["code"][:6]


def _rename(conn: sqlite3.Connection, idea_id: int, name: str, stage: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO retired_codes (code) SELECT code FROM ideas WHERE id = ?", (idea_id,)
    )
    conn.execute(
        "UPDATE ideas SET name = ?, stage = ?, code = ? WHERE id = ?",
        (name, stage, make_code(_stamp_of(conn, idea_id), name), idea_id),  # the date never changes
    )


def assay_idea(idea_id: int, plan: IdeaPlan) -> dict | None:
    """Prospect -> concentrate: a random free ore, and the plan. Frees the
    prospect's country. Returns the updated row, or None if no ore is free."""
    with _connect() as conn:
        ore = pick_free(ORES, _taken(conn, _stamp_of(conn, idea_id)))
        if ore is None:
            return None
        _rename(conn, idea_id, ore, CONCENTRATE)
        conn.execute("UPDATE ideas SET plan = ? WHERE id = ?", (plan.model_dump_json(), idea_id))
    return dict(get_idea(idea_id))


def park_idea(idea_id: int) -> dict | None:
    """Running -> prospect: a random free country; the ore is freed. The plan is
    kept, to offer it again on assay. Returns the updated row, or None if no
    country is free."""
    with _connect() as conn:
        country = pick_free(COUNTRIES, _taken(conn, _stamp_of(conn, idea_id)))
        if country is None:
            return None
        _rename(conn, idea_id, country, PROSPECT)
    return dict(get_idea(idea_id))


def refine_idea(idea_id: int) -> None:
    """Running -> refined. Its ore is free again (the open-name rule ignores
    refined ideas); the code stays as a record."""
    with _connect() as conn:
        conn.execute("UPDATE ideas SET stage = ? WHERE id = ?", (REFINED, idea_id))


def mark_smelting(idea_id: int) -> bool:
    """Concentrate -> smelting (the first task has started). True if it changed."""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE ideas SET stage = ? WHERE id = ? AND stage = ?", (SMELTING, idea_id, CONCENTRATE)
        )
        return cur.rowcount > 0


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
