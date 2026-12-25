"""One Gantt chart with every idea on it.

PLANS_DIR/all-ideas.json is rebuilt from the idea files each time it is
opened: each idea in its ore's colour, tasks grouped by idea, dependencies kept.
Status and progress changes made in it are copied back to the idea files
(dates are not: reschedule inside an idea's own chart).
"""
from pathlib import Path

from agents.names import color_of, title_label
from config import PLANS_DIR
from integrations.daily_board import _plan_files, idea_name, push_changes
from integrations.jantt_files import SCHEMA_URL, read_doc, write_doc


def _scoped(name: str, task_id: str) -> str:
    return f"{name}-{task_id}"


def portfolio_path() -> Path:
    return Path(PLANS_DIR) / "all-ideas.json"


def sync_portfolio() -> int:
    """Copy status/progress edits from the combined chart back into the ideas."""
    doc = read_doc(portfolio_path())
    return push_changes(doc.get("tasks", [])) if doc else 0


def build_portfolio() -> tuple[Path, int]:
    """Rebuild the combined chart. Returns (path, number of ideas)."""
    sync_portfolio()  # don't lose edits made in the previous combined chart

    categories, tasks, starts, ends = {}, [], [], []
    plan_files = _plan_files()
    for i, plan_file in enumerate(plan_files):
        doc = read_doc(plan_file)
        idea_id = int(doc["meta"]["garamChaiIdeaId"])
        name = idea_name(doc) or f"i{idea_id}"
        cat = f"idea-{name}"
        categories[cat] = {"label": doc["meta"]["title"], "color": color_of(name)}
        for task in doc.get("tasks", []):
            if task.get("_deleted"):
                continue
            copy = {k: v for k, v in task.items() if k != "fields"}
            # Task ids repeat across ideas ("1.1-..."), so prefix them with the idea.
            copy["id"] = _scoped(name, task["id"])
            if task.get("dependsOn"):
                deps = task["dependsOn"]
                copy["dependsOn"] = [_scoped(name, d) for d in deps] if isinstance(deps, list) else _scoped(name, deps)
            if task.get("wbs"):
                copy["wbs"] = f"{i + 1}.{task['wbs']}"
            copy["category"] = cat  # colour by idea; the phase stays in "phase"
            copy["fields"] = {
                **(task.get("fields") or {}),
                "ideaId": idea_id,
                "sourceTaskId": task["id"],
                "statusAtBuild": task.get("status"),
                "progressAtBuild": task.get("progress"),
            }
            if task.get("milestone"):
                copy["label"] = f"{title_label(name)} · {task['label']}"
            tasks.append(copy)
            starts.append(task["start"])
            ends.append(task["end"])

    doc = {
        "$schema": SCHEMA_URL,
        "meta": {
            "title": f"All running ideas ({len(plan_files)})",
            "start": min(starts) if starts else None,
            "end": max(ends) if ends else None,
            "scale": "month",
            "calendar": "standard",
            "linkRouting": "orthogonal",
            # Separate projects: one shared critical path would just paint the
            # longest idea red, so colour by idea instead.
            "showCriticalPath": False,
            "autoCascade": False,
        },
        "categories": categories or {"none": {"label": "No ideas yet", "color": "#94A3B8"}},
        "tasks": tasks,
    }
    doc["meta"] = {k: v for k, v in doc["meta"].items() if v is not None}
    write_doc(portfolio_path(), doc)
    return portfolio_path(), len(plan_files)
