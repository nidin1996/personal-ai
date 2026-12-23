"""Time-blocking agent: fits today's board cards into free calendar time.

The LLM decides order and length (priority, overdue work, effort). Code then
checks every block, so nothing lands on a meeting, outside working hours, or
on top of another block.
"""
from datetime import date, datetime, time, timedelta

from langchain_core.prompts import ChatPromptTemplate

from agents.schemas import TimeBlockPlan
from config import TIMEBLOCK_MODEL, WORKDAY_END, WORKDAY_START, get_llm

MIN_BLOCK = timedelta(minutes=15)


def _at(day: date, hhmm: str, tz) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), tzinfo=tz)


def free_windows(day: date, busy: list[tuple[datetime, datetime]], now: datetime) -> list[tuple[datetime, datetime]]:
    """Free time between WORKDAY_START and WORKDAY_END, not before `now`."""
    tz = now.tzinfo
    start, end = _at(day, WORKDAY_START, tz), _at(day, WORKDAY_END, tz)
    if day == now.date():
        # Round up to the next quarter hour.
        rounded = now.replace(second=0, microsecond=0) + timedelta(minutes=(15 - now.minute % 15) % 15)
        start = max(start, rounded)

    windows, cursor = [], start
    for b_start, b_end in sorted(busy):
        if b_end <= cursor or b_start >= end:
            continue
        if b_start - cursor >= MIN_BLOCK:
            windows.append((cursor, b_start))
        cursor = max(cursor, b_end)
    if end - cursor >= MIN_BLOCK:
        windows.append((cursor, end))
    return windows


blocker_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are a time-blocking assistant. Place today's tasks into the free time "
        "windows as focused work blocks. Rules: every block must sit fully inside one "
        "free window; blocks must not overlap; each block is 30-120 minutes; schedule "
        "urgent and overdue tasks first and in the morning when possible; leave 10-15 "
        "minutes between consecutive blocks; a task may get at most one block today; it "
        "is fine to leave tasks out if there is no room. Use only the given task ids and "
        "24-hour HH:MM times."
    ),
    ("human", "Date: {day}\n\nFree windows:\n{windows}\n\nTasks:\n{tasks}"),
])


def propose_blocks(day: date, cards: list[dict], windows: list[tuple[datetime, datetime]]) -> TimeBlockPlan:
    window_text = "\n".join(f"- {a:%H:%M}-{b:%H:%M}" for a, b in windows)
    task_text = "\n".join(
        f"- id={c['id']} | {c['label']} | priority={c.get('priority', 'medium')}"
        f"{' | OVERDUE' if c.get('urgent') else ''} | effort={c['fields'].get('durationDays', 1)} day(s)"
        for c in cards
    )
    llm = get_llm(TIMEBLOCK_MODEL, temperature=0.1)
    chain = blocker_prompt | llm.with_structured_output(TimeBlockPlan)
    return chain.invoke({"day": day.isoformat(), "windows": window_text, "tasks": task_text})


def validate_blocks(
    day: date, proposal: TimeBlockPlan, cards: list[dict], windows: list[tuple[datetime, datetime]]
) -> list[dict]:
    """Keep only blocks that are real tasks, fit a free window and don't overlap."""
    by_id = {c["id"]: c for c in cards}
    tz = windows[0][0].tzinfo if windows else None
    accepted, used = [], set()
    for b in proposal.blocks:
        card = by_id.get(b.task_id)
        if card is None or b.task_id in used:
            continue
        try:
            start, end = _at(day, b.start, tz), _at(day, b.end, tz)
        except ValueError:
            continue
        if end - start < MIN_BLOCK:
            continue
        if not any(w_start <= start and end <= w_end for w_start, w_end in windows):
            continue
        if any(start < a["end"] and a["start"] < end for a in accepted):
            continue
        accepted.append({"card": card, "start": start, "end": end, "reason": b.reason})
        used.add(b.task_id)
    return sorted(accepted, key=lambda a: a["start"])
