"""Convert idea plans to Jantt JSON, and read/write/open Jantt files.

Each idea gets one file, PLANS_DIR/idea-<id>.json. Tasks are scheduled back to
back on working days (Mon-Fri), one phase after another. Task ids are stable
across revisions so statuses set in Jantt survive, and ids are never reused
(Jantt's Copilot refuses to re-add an id it has seen deleted).
"""
import json
import shlex
import subprocess
from datetime import date, timedelta
from pathlib import Path

from agents.schemas import IdeaPlan
from config import JANTT_CLI, JANTT_SCHEMA_PATH, PLANS_DIR

SCHEMA_URL = "https://ahmadhassan-bted.github.io/Jantt/schema/v1.json"
PHASES = ("initiation", "planning", "execution", "closure")
PHASE_STYLE = {
    "initiation": ("Initiation", "#38BDF8"),
    "planning": ("Planning", "#A78BFA"),
    "execution": ("Execution", "#F59E0B"),
    "closure": ("Closure", "#10B981"),
}
DONE_STATUSES = {"completed", "done", "skipped", "canceled", "cancelled", "aborted"}


# ---------- working days ----------

def next_workday(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def add_workdays(start: date, days: int) -> date:
    """The date of the last working day of a task that starts on `start`."""
    d, left = next_workday(start), days - 1
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d


# ---------- conversion ----------

def _key(label: str) -> str:
    return " ".join(label.lower().split())


def plan_to_jantt(idea_id: int, title: str, plan: IdeaPlan, previous: dict | None = None) -> dict:
    """Build a Jantt document. `previous` is the idea's current Jantt document, if any:
    its start date, matching task ids, statuses and progress are kept."""
    prev_tasks = {
        _key(t.get("label", "")): t
        for t in (previous or {}).get("tasks", [])
        if not t.get("_deleted") and not t.get("milestone")
    }
    prev_meta = (previous or {}).get("meta", {})
    revision = int(prev_meta.get("garamChaiRevision", 0)) + (1 if previous else 0)
    start = date.fromisoformat(prev_meta["start"]) if prev_meta.get("start") else date.today()
    cursor = next_workday(start)

    tasks, last_id, new_n = [], None, 0
    for phase_name in PHASES:
        phase = getattr(plan, phase_name)
        for t in phase.tasks:
            old = prev_tasks.get(_key(t.name))
            if old:
                task_id = old["id"]
            else:
                new_n += 1
                task_id = f"i{idea_id}-r{revision}-{new_n}"
            end = add_workdays(cursor, t.duration_days)
            task = {
                "id": task_id,
                "label": t.name,
                "category": phase_name,
                "phase": PHASE_STYLE[phase_name][0],
                "start": cursor.isoformat(),
                "end": end.isoformat(),
                "priority": t.priority,
                "status": (old or {}).get("status", "not-started"),
                "progress": (old or {}).get("progress", 0.0),
                "fields": {"ideaId": idea_id, "durationDays": t.duration_days},
            }
            if last_id:
                task["dependsOn"] = last_id
            tasks.append(task)
            last_id, cursor = task_id, next_workday(end + timedelta(days=1))

        # A milestone at the end of each phase, carrying its deliverables.
        milestone_day = date.fromisoformat(tasks[-1]["end"]) if tasks else cursor
        tasks.append({
            "id": f"i{idea_id}-{phase_name}-done",
            "label": f"{PHASE_STYLE[phase_name][0]} complete",
            "category": phase_name,
            "phase": PHASE_STYLE[phase_name][0],
            "start": milestone_day.isoformat(),
            "end": milestone_day.isoformat(),
            "milestone": True,
            "dependsOn": last_id,
            "notes": "Goal: " + phase.goal + "\nDeliverables:\n- " + "\n- ".join(phase.deliverables),
            "fields": {"ideaId": idea_id},
        })
        last_id = tasks[-1]["id"]

    return {
        "$schema": SCHEMA_URL,
        "meta": {
            "title": title,
            "start": start.isoformat(),
            "end": tasks[-1]["end"],
            "scale": "week",
            "calendar": "standard",
            "linkRouting": "orthogonal",
            "showCriticalPath": True,
            "autoCascade": False,
            "garamChaiIdeaId": idea_id,
            "garamChaiRevision": revision,
        },
        "categories": {k: {"label": v[0], "color": v[1]} for k, v in PHASE_STYLE.items()},
        "tasks": tasks,
    }


def removed_task_ids(previous: dict | None, new_doc: dict) -> list[str]:
    """Ids in `previous` that the new document no longer has."""
    new_ids = {t["id"] for t in new_doc["tasks"]}
    return [
        t["id"] for t in (previous or {}).get("tasks", [])
        if not t.get("_deleted") and t["id"] not in new_ids
    ]


def idea_id_of(doc: dict | None) -> int | None:
    """Which saved idea a Jantt document belongs to, if any."""
    if not doc:
        return None
    meta_id = doc.get("meta", {}).get("garamChaiIdeaId")
    if meta_id is not None:
        return int(meta_id)
    for t in doc.get("tasks", []):
        task_id = (t.get("fields") or {}).get("ideaId")
        if task_id is not None:
            return int(task_id)
    return None


# ---------- files ----------

def plan_path(idea_id: int) -> Path:
    return Path(PLANS_DIR) / f"idea-{idea_id}.json"


def read_doc(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.exists() else None


def validate(doc: dict) -> None:
    """Raise ValueError if the document breaks Jantt's JSON schema."""
    if not JANTT_SCHEMA_PATH or not Path(JANTT_SCHEMA_PATH).exists():
        return
    import jsonschema

    schema = json.loads(Path(JANTT_SCHEMA_PATH).read_text())
    errors = sorted(jsonschema.Draft7Validator(schema).iter_errors(doc), key=lambda e: list(e.path))
    if errors:
        e = errors[0]
        where = "/".join(str(p) for p in e.path)
        raise ValueError(f"Invalid Jantt plan at {where or '<root>'}: {e.message}")


def write_doc(path: Path, doc: dict) -> Path:
    validate(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2))
    tmp.replace(path)  # atomic, so an open Jantt page never reads half a file
    return path


def export_idea(idea_id: int, title: str, plan: IdeaPlan) -> Path:
    """Write (or refresh) the idea's Jantt file, keeping statuses set in Jantt."""
    path = plan_path(idea_id)
    return write_doc(path, plan_to_jantt(idea_id, title, plan, read_doc(path)))


_open_viewers: list[subprocess.Popen] = []


def open_in_jantt(path: Path) -> subprocess.Popen:
    """Open the file in Jantt's browser viewer. Edits there save back to the file."""
    cmd = shlex.split(JANTT_CLI) + ["open", str(path), "--port", "0"]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
    _open_viewers.append(proc)
    return proc


def close_viewers() -> None:
    for proc in _open_viewers:
        if proc.poll() is None:
            proc.terminate()
