"""Convert idea plans to Jantt JSON, and read/write/open Jantt files.

Each running idea gets one file, PLANS_DIR/idea-<code>.json, e.g.
idea-261224-malachite.json (see docs/naming.md). Parked ideas' files wait in
PLANS_DIR/parked/, refined ones are kept in PLANS_DIR/refined/; only the files
directly in PLANS_DIR appear on the daily board and the combined chart.
Inside each file, meta.garamChaiIdeaId is the idea's hidden database id: it
never changes, while the code does when a prospect is assayed. Tasks are scheduled back to
back on working days (Mon-Fri), one phase after another. Task ids are stable
across revisions so statuses set in Jantt survive, and ids are never reused
(Jantt's Copilot refuses to re-add an id it has seen deleted).
"""
import json
import re
import shlex
import subprocess
from datetime import date, timedelta
from pathlib import Path

from agents.names import title_label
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
ID_SCHEME = 2  # readable "<wbs>-<name>" task ids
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


def _slug(text: str, words: int = 3) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:words]) or "task"


def _deps(ids: list[str]):
    if not ids:
        return None
    return ids[0] if len(ids) == 1 else list(ids)


def _groups(tasks: list) -> list[list]:
    """Split a phase's tasks into groups that run at the same time. A task marked
    parallel joins the group of the task before it; otherwise it starts a new one."""
    groups: list[list] = []
    for t in tasks:
        if t.parallel and groups:
            groups[-1].append(t)
        else:
            groups.append([t])
    return groups


def plan_to_jantt(idea_id: int, title: str, plan: IdeaPlan, previous: dict | None = None,
                  code: str | None = None) -> dict:
    """Build a Jantt document. `previous` is the idea's current Jantt document, if any:
    its start date, matching task ids, statuses and progress are kept.

    Scheduling: phases run one after another. Inside a phase, tasks marked
    parallel start together with the task before them; the next group waits for
    all of them, and so does the phase's milestone. Only the longest chain ends
    up on the critical path.

    Ids look like "2.3-design-color-picker" (WBS + name). An id is never reused:
    every id ever issued is kept in meta.garamChaiUsedIds, because Jantt's
    Copilot refuses to re-add an id it has seen deleted.
    """
    prev_meta = (previous or {}).get("meta", {})
    prev_live = [t for t in (previous or {}).get("tasks", []) if not t.get("_deleted")]
    prev_tasks = {_key(t.get("label", "")): t for t in prev_live if not t.get("milestone")}
    # Files from before readable ids: keep statuses, but issue new readable ids.
    keep_ids = prev_meta.get("garamChaiIdScheme") == ID_SCHEME
    used = set(prev_meta.get("garamChaiUsedIds", [])) | {t["id"] for t in prev_live}
    revision = int(prev_meta.get("garamChaiRevision", 0)) + (1 if previous else 0)
    start = date.fromisoformat(prev_meta["start"]) if prev_meta.get("start") else date.today()
    cursor = next_workday(start)

    issued: set[str] = set()

    def new_id(base: str) -> str:
        candidate, n = base, 2
        while candidate in used or candidate in issued:
            candidate, n = f"{base}-v{n}", n + 1
        return candidate

    tasks: list[dict] = []
    waiting_on: list[str] = []  # what the next group must wait for
    for p_num, phase_name in enumerate(PHASES, 1):
        phase = getattr(plan, phase_name)
        phase_label = PHASE_STYLE[phase_name][0]
        k = 0
        for group in _groups(phase.tasks):
            group_ids, group_end = [], cursor
            for t in group:
                k += 1
                old = prev_tasks.get(_key(t.name))
                task_id = old["id"] if (old and keep_ids) else new_id(f"{p_num}.{k}-{_slug(t.name)}")
                issued.add(task_id)
                end = add_workdays(cursor, t.duration_days)
                task = {
                    "id": task_id,
                    "wbs": f"{p_num}.{k}",
                    "label": t.name,
                    "category": phase_name,
                    "phase": phase_label,
                    "start": cursor.isoformat(),
                    "end": end.isoformat(),
                    "priority": t.priority,
                    "status": (old or {}).get("status", "not-started"),
                    "progress": (old or {}).get("progress", 0.0),
                    "fields": {"ideaId": idea_id, "durationDays": t.duration_days},
                }
                if t.detail:
                    task["description"] = t.detail
                if _deps(waiting_on):
                    task["dependsOn"] = _deps(waiting_on)
                tasks.append(task)
                group_ids.append(task_id)
                group_end = max(group_end, end)
            waiting_on, cursor = group_ids, next_workday(group_end + timedelta(days=1))

        # The phase's milestone waits for everything still open in the phase.
        milestone_day = date.fromisoformat(max(t["end"] for t in tasks)) if tasks else cursor
        milestone_id = f"M{p_num}-{phase_name}"
        issued.add(milestone_id)
        milestone = {
            "id": milestone_id,
            "wbs": f"{p_num}.{k + 1}",
            "label": phase.milestone or f"{phase_label} complete",
            "category": phase_name,
            "phase": phase_label,
            "start": milestone_day.isoformat(),
            "end": milestone_day.isoformat(),
            "milestone": True,
            "notes": "Goal: " + phase.goal + "\nDeliverables:\n- " + "\n- ".join(phase.deliverables),
            "fields": {"ideaId": idea_id},
        }
        if _deps(waiting_on):
            milestone["dependsOn"] = _deps(waiting_on)
        tasks.append(milestone)
        waiting_on = [milestone_id]
        cursor = next_workday(milestone_day + timedelta(days=1))

    return {
        "$schema": SCHEMA_URL,
        "meta": {
            "title": (f"{title_label(code[7:])} · " if code else "") + title[:1].upper() + title[1:],
            "start": start.isoformat(),
            "end": max(t["end"] for t in tasks),
            "scale": "week",
            "calendar": "standard",
            "linkRouting": "orthogonal",
            "showCriticalPath": True,
            "autoCascade": False,
            "garamChaiIdeaId": idea_id,
            **({"garamChaiCode": code} if code else {}),
            "garamChaiRevision": revision,
            "garamChaiIdScheme": ID_SCHEME,
            "garamChaiUsedIds": sorted(used | issued),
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

def plan_path(code: str, folder: str = "") -> Path:
    """Where an idea's Jantt file lives. folder: "" (running), "parked" or "refined"."""
    return Path(PLANS_DIR) / folder / f"idea-{code}.json"


def has_started(doc: dict | None) -> bool:
    """True once any task has a status other than not-started, or any progress."""
    return any(
        t.get("status") not in (None, "not-started") or (t.get("progress") or 0) > 0
        for t in (doc or {}).get("tasks", [])
        if not t.get("milestone") and not t.get("_deleted")
    )


def all_done(doc: dict | None) -> bool:
    tasks = [t for t in (doc or {}).get("tasks", []) if not t.get("milestone") and not t.get("_deleted")]
    return bool(tasks) and all(t.get("status") in DONE_STATUSES for t in tasks)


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


def export_idea(idea_id: int, code: str, title: str, plan: IdeaPlan) -> Path:
    """Write (or refresh) a running idea's Jantt file, keeping statuses set in Jantt."""
    path = plan_path(code)
    return write_doc(path, plan_to_jantt(idea_id, title, plan, read_doc(path), code=code))


def move_doc(src: Path, dst: Path, code: str | None = None) -> Path | None:
    """Move an idea's file (e.g. into parked/), updating its code. None if there was no file."""
    doc = read_doc(src)
    if doc is None:
        return None
    if code:
        meta = doc["meta"]
        old = meta.get("garamChaiCode")
        meta["garamChaiCode"] = code
        prefix = f"{title_label(old[7:])} · " if old else ""
        if prefix and meta.get("title", "").startswith(prefix):
            meta["title"] = f"{title_label(code[7:])} · " + meta["title"][len(prefix):]
    write_doc(dst, doc)
    src.unlink()
    return dst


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
