"""Manual entries: recurring commitments that go straight into the calendar.

Not ideas, so no extraction or planning: the LLM only reads the text into a
ManualEntry (what, how long, which days, which part of the day, for how long).
Code then finds the time slot that clashes least with the calendar over the
next two weeks.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from langchain_core.prompts import ChatPromptTemplate

from agents.schemas import ALL_DAYS, ManualEntry
from config import JUDGE_MODEL, TIMEZONE, WORKDAY_END, WORKDAY_START, get_llm

LOOKAHEAD_DAYS = 14
SLOT_STEP = timedelta(minutes=30)
WINDOWS = {
    "morning": ("07:00", "12:00"),
    "afternoon": ("12:00", "17:00"),
    "evening": ("17:00", "22:00"),
}

parse_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "Read a recurring commitment the user wants protected in their calendar (for "
        "example job applications, study, exercise). Today is {today} ({weekday}). "
        "Resolve relative dates ('until end of March', 'for two weeks') to YYYY-MM-DD. "
        "Leave minutes null if the user gave no duration. Repeat every day unless they "
        "name days. Leave end_date null if they gave no end, meaning it repeats indefinitely."
    ),
    ("human", "{text}"),
])


def parse_entry(text: str, today: date | None = None) -> ManualEntry:
    today = today or date.today()
    llm = get_llm(JUDGE_MODEL, temperature=0)
    chain = parse_prompt | llm.with_structured_output(ManualEntry)
    return chain.invoke({"today": today.isoformat(), "weekday": today.strftime("%A"), "text": text})


def tz() -> ZoneInfo:
    return ZoneInfo(TIMEZONE)


def first_date(entry: ManualEntry, today: date) -> date:
    """First day on or after the start date that falls on one of the entry's days.
    (Google counts the first event as an occurrence even on a non-matching day.)"""
    d = max(today, date.fromisoformat(entry.start_date)) if entry.start_date else today
    for _ in range(7):
        if ALL_DAYS[d.weekday()] in entry.days:
            return d
        d += timedelta(days=1)
    return d


def occurrences(entry: ManualEntry, start: date, horizon: int = LOOKAHEAD_DAYS) -> list[date]:
    end = date.fromisoformat(entry.end_date) if entry.end_date else None
    out = []
    for i in range(horizon):
        d = start + timedelta(days=i)
        if end and d > end:
            break
        if ALL_DAYS[d.weekday()] in entry.days:
            out.append(d)
    return out


def _candidate_times(entry: ManualEntry) -> list[time]:
    if entry.at_time:
        return [time.fromisoformat(entry.at_time)]
    lo, hi = WINDOWS.get(entry.window, (WORKDAY_START, WORKDAY_END))
    t = datetime.combine(date.today(), time.fromisoformat(lo))
    last = datetime.combine(date.today(), time.fromisoformat(hi)) - timedelta(minutes=entry.minutes)
    out = []
    while t <= last:
        out.append(t.time())
        t += SLOT_STEP
    return out


def rank_slots(entry: ManualEntry, dates: list[date], busy: list[tuple[datetime, datetime]],
               now: datetime, top: int = 3) -> list[dict]:
    """Start times ranked by how many upcoming days they clash with the calendar.
    A slot already in the past today doesn't count as a clash for today."""
    zone = tz()
    ranked = []
    for t in _candidate_times(entry):
        clashes = []
        for d in dates:
            start = datetime.combine(d, t, tzinfo=zone)
            end = start + timedelta(minutes=entry.minutes)
            if end <= now:
                continue
            if any(start < b_end and b_start < end for b_start, b_end in busy):
                clashes.append(d)
        ranked.append({"time": t.strftime("%H:%M"), "clashes": clashes})
    ranked.sort(key=lambda s: (len(s["clashes"]), s["time"]))
    return ranked[:top]


def describe(entry: ManualEntry) -> str:
    if entry.days == ALL_DAYS:
        days = "every day"
    elif entry.days == ALL_DAYS[:5]:
        days = "weekdays"
    elif entry.days == ALL_DAYS[5:]:
        days = "weekends"
    else:
        days = ", ".join(d.capitalize() for d in entry.days)
    until = f"until {entry.end_date}" if entry.end_date else "indefinitely"
    return f"{entry.title}: {entry.minutes} min, {days}, {entry.window if not entry.at_time else 'at ' + entry.at_time}, {until}"
