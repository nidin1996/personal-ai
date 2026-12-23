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

from config import BOARDS_DIR, PLANS_DIR
from integrations.jantt_files import DONE_STATUSES, SCHEMA_URL, read_doc, write_doc

# One colour per idea on the board.
IDEA_COLORS = ["#38BDF8", "#F59E0B", "#10B981", "#A78BFA", "#F43F5E", "#14B8A6", "#EAB308", "#6366F1"]
PRIORITY_RANK = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def board_path(day: date) -> Path:
    return Path(BOARDS_DIR) / f"kanban-{day.isoformat()}.json"


def _plan_files() -> list[Path]:
    return sorted(Path(PLANS_DIR).glob("idea-*.json"))


def _latest_board(up_to: date) -> Path | None:
    boards = [b for b in sorted(Path(BOARDS_DIR).glob("kanban-*.json")) if b.stem[7:] <= up_to.isoformat()]
    return boards[-1] if boards else None


def sync_boards(up_to: date | None = None) -> int:
    """Copy cards you moved on the latest board back into the idea plans.

    Only cards whose status differs from the status they were built with are
    copied, so an untouched card never overwrites a change made in the idea's
    own Gantt view. Returns how many tasks changed."""
    board = _latest_board(up_to or date.today())
    if board is None:
        return 0

    moved: dict[tuple[int, str], dict] = {}
    for card in (read_doc(board) or {}).get("tasks", []):
        f = card.get("fields") or {}
        if "ideaId" in f and "sourceTaskId" in f and card.get("status") != f.get("statusAtBuild"):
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
            status = card["status"]
            progress = 1.0 if status in DONE_STATUSES else card.get("progress", task.get("progress", 0.0))
            if (status, progress) != (task.get("status"), task.get("progress")):
                task["status"], task["progress"] = status, progress
                dirty, changed = True, changed + 1
        if dirty:
            write_doc(path, doc)
    return changed


def build_board(day: date | None = None) -> tuple[Path, int]:
    """Create or refresh the board for `day` (default today). Returns (path, card count)."""
    day = day or date.today()
    sync_boards(day)

    path = board_path(day)
    existing = {t["id"]: t for t in (read_doc(path) or {}).get("tasks", [])}

    categories, cards = {}, []
    for i, plan_file in enumerate(_plan_files()):
        doc = read_doc(plan_file)
        idea_id = int(doc["meta"]["garamChaiIdeaId"])
        cat = f"idea-{idea_id}"
        for task in doc.get("tasks", []):
            if task.get("milestone") or task.get("status") in DONE_STATUSES:
                continue
            if date.fromisoformat(task["start"]) > day:
                continue  # not started yet
            card_id = f"{day.isoformat()}-{task['id']}"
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
                },
            })
            categories[cat] = {"label": doc["meta"]["title"], "color": IDEA_COLORS[i % len(IDEA_COLORS)]}

    # Cards already finished today stay on today's board, so you can see them.
    built_ids = {c["id"] for c in cards}
    for card_id, card in existing.items():
        if card_id not in built_ids and card.get("status") in DONE_STATUSES:
            cards.append(card)
            categories.setdefault(card["category"], {"label": card["category"], "color": "#94A3B8"})

    cards.sort(key=lambda c: (PRIORITY_RANK.get(c.get("priority"), 2), c["fields"].get("plannedEnd", "")))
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
    """Unfinished cards on the day's board (used by the time blocker)."""
    doc = read_doc(board_path(day or date.today())) or {}
    return [c for c in doc.get("tasks", []) if c.get("status") not in DONE_STATUSES]
