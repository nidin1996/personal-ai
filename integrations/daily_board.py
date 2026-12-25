"""Daily Kanban boards built from the idea plans.

A board for a day holds every task, across all ideas, that has started and is
not finished. Tasks you don't finish stay unfinished in their idea plan, so
they come back on the next day's board by themselves.

Status flows both ways:
- Moving a card on the board (in Jantt's Kanban view) saves to the board file.
- sync_boards() copies those statuses back into the idea plans.
"""
from datetime import date
from pathlib import Path

from agents.names import color_of
from config import BOARDS_DIR, PLANS_DIR
from integrations.jantt_files import DONE_STATUSES, SCHEMA_URL, has_started, read_doc, write_doc

PRIORITY_RANK = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def board_path(day: date) -> Path:
    return Path(BOARDS_DIR) / f"kanban-{day.isoformat()}.json"


def _plan_files() -> list[Path]:
    """Running ideas' files (parked/ and refined/ are subfolders, so left out)."""
    return sorted(Path(PLANS_DIR).glob("idea-*.json"))


def idea_name(doc: dict) -> str:
    """The ore of a running idea's file ("malachite"); "" for files without a code."""
    return (doc["meta"].get("garamChaiCode") or "")[7:]


def refresh_stages() -> list[str]:
    """Mark running ideas whose first task has started as smelting.
    Returns the names that changed."""
    from memory.db import mark_smelting

    changed = []
    for path in _plan_files():
        doc = read_doc(path)
        if has_started(doc) and mark_smelting(int(doc["meta"]["garamChaiIdeaId"])):
            changed.append(idea_name(doc))
    return changed


def _latest_board(up_to: date) -> Path | None:
    boards = [b for b in sorted(Path(BOARDS_DIR).glob("kanban-*.json")) if b.stem[7:] <= up_to.isoformat()]
    return boards[-1] if boards else None


def _was_changed(card: dict) -> bool:
    """True if the card was edited in Jantt since it was built."""
    f = card.get("fields") or {}
    if card.get("status") != f.get("statusAtBuild"):
        return True
    return "progressAtBuild" in f and card.get("progress") != f["progressAtBuild"]


def push_changes(cards: list[dict]) -> int:
    """Copy status/progress from edited cards (board or combined view) back into
    the idea plans. Untouched cards are ignored, so they never overwrite a change
    made in an idea's own Gantt view. Returns how many tasks changed."""
    moved: dict[tuple[int, str], dict] = {}
    for card in cards:
        f = card.get("fields") or {}
        if "ideaId" in f and "sourceTaskId" in f and _was_changed(card):
            moved[(int(f["ideaId"]), f["sourceTaskId"])] = card

    changed = 0
    for path in _plan_files():
        doc = read_doc(path)
        idea_id = int(doc["meta"].get("garamChaiIdeaId", -1))
        dirty = False
        for task in doc.get("tasks", []):
            card = moved.get((idea_id, task["id"]))
            if not card:
                continue
            status = card.get("status", task.get("status"))
            progress = 1.0 if status in DONE_STATUSES else card.get("progress", task.get("progress", 0.0))
            if (status, progress) != (task.get("status"), task.get("progress")):
                task["status"], task["progress"] = status, progress
                dirty, changed = True, changed + 1
        if dirty:
            write_doc(path, doc)
    refresh_stages()
    return changed


def sync_boards(up_to: date | None = None) -> int:
    """Copy cards you moved on the latest board back into the idea plans."""
    board = _latest_board(up_to or date.today())
    if board is None:
        return 0
    return push_changes((read_doc(board) or {}).get("tasks", []))


def _routines_today(day: date) -> list:
    import json
    from memory.db import list_routines

    weekday = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][day.weekday()]
    return [
        r for r in list_routines()
        if weekday in json.loads(r["days"])
        and r["start_date"] <= day.isoformat()
        and (r["end_date"] is None or day.isoformat() <= r["end_date"])
    ]


def build_board(day: date | None = None) -> tuple[Path, int]:
    """Create or refresh the board for `day` (default today). Returns (path, card count)."""
    day = day or date.today()
    sync_boards(day)

    path = board_path(day)
    existing = {t["id"]: t for t in (read_doc(path) or {}).get("tasks", [])}

    categories, cards = {}, []
    for plan_file in _plan_files():
        doc = read_doc(plan_file)
        idea_id = int(doc["meta"]["garamChaiIdeaId"])
        name = idea_name(doc) or f"i{idea_id}"
        cat = f"idea-{name}"
        for task in doc.get("tasks", []):
            if task.get("milestone") or task.get("status") in DONE_STATUSES:
                continue
            if date.fromisoformat(task["start"]) > day:
                continue  # not started yet
            card_id = f"{day.isoformat()}-{name}-{task['id']}"  # task ids repeat across ideas
            prior = existing.get(card_id, {})
            overdue = date.fromisoformat(task["end"]) < day
            cards.append({
                "id": card_id,
                "label": task["label"],
                "category": cat,
                "start": day.isoformat(),
                "end": day.isoformat(),
                "status": prior.get("status", task.get("status", "not-started")),
                "progress": prior.get("progress", task.get("progress", 0.0)),
                "priority": task.get("priority", "medium"),
                "urgent": overdue or task.get("priority") == "urgent",
                "notes": (
                    f"{doc['meta']['title']} · {task.get('phase', '')} · "
                    f"planned {task['start']} → {task['end']}" + (" · OVERDUE" if overdue else "")
                ),
                "fields": {
                    "ideaId": idea_id,
                    "sourceTaskId": task["id"],
                    "durationDays": (task.get("fields") or {}).get("durationDays", 1),
                    "plannedEnd": task["end"],
                    "statusAtBuild": task.get("status", "not-started"),
                    "progressAtBuild": task.get("progress", 0.0),
                },
            })
            categories[cat] = {"label": doc["meta"]["title"], "color": color_of(name)}

    # Today's routines (manual entries) as cards. They already have a calendar
    # slot, so the time blocker skips them; their status lives only on the board.
    for r in _routines_today(day):
        card_id = f"{day.isoformat()}-r{r['id']}"
        prior = existing.get(card_id, {})
        cards.append({
            "id": card_id,
            "label": r["title"],
            "category": "routines",
            "start": day.isoformat(),
            "end": day.isoformat(),
            "status": prior.get("status", "not-started"),
            "progress": prior.get("progress", 0.0),
            "priority": "high",
            "notes": f"Routine · {r['start_time']} for {r['minutes']} min (in your calendar)",
            "fields": {"routineId": r["id"], "time": r["start_time"]},
        })
        categories["routines"] = {"label": "Routines", "color": "#EF4444"}

    # Cards already finished today stay on today's board, so you can see them.
    built_ids = {c["id"] for c in cards}
    running = {int(read_doc(f)["meta"]["garamChaiIdeaId"]) for f in _plan_files()}
    for card_id, card in existing.items():
        idea = (card.get("fields") or {}).get("ideaId")
        if idea is not None and int(idea) not in running:
            continue  # the idea was removed, parked or refined
        if card_id not in built_ids and card.get("status") in DONE_STATUSES:
            cards.append(card)
            categories.setdefault(card["category"], {"label": card["category"], "color": "#94A3B8"})

    cards.sort(key=lambda c: (
        0 if "routineId" in c["fields"] else 1,
        c["fields"].get("time", ""),
        PRIORITY_RANK.get(c.get("priority"), 2),
        c["fields"].get("plannedEnd", ""),
    ))
    board = {
        "$schema": SCHEMA_URL,
        "meta": {
            "title": f"Daily board · {day.strftime('%a %d %b %Y')}",
            "start": day.isoformat(),
            "end": day.isoformat(),
            "scale": "day",
            "garamChaiBoardDate": day.isoformat(),
        },
        "categories": categories or {"none": {"label": "Nothing scheduled", "color": "#94A3B8"}},
        "tasks": cards,
    }
    write_doc(path, board)
    return path, len(cards)


def open_cards(day: date | None = None) -> list[dict]:
    """Unfinished idea cards on the day's board (used by the time blocker).
    Routines are left out: they already have their own calendar slot."""
    doc = read_doc(board_path(day or date.today())) or {}
    return [
        c for c in doc.get("tasks", [])
        if c.get("status") not in DONE_STATUSES and "routineId" not in (c.get("fields") or {})
    ]
