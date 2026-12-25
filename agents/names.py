"""Idea codes: YYMMDD-<ore> for planned ideas, YYMMDD-<country> for prospects.

See docs/naming.md. A name is unique among open (not refined) items, so the
name alone identifies one: "malachite", or a unique start of it such as "mal".
"""
import random
from datetime import datetime
from zoneinfo import ZoneInfo

from config import TIMEZONE

# Copper ores and the colour each one marks its idea with.
ORES = {
    "malachite": "#1FA055",     # green
    "azurite": "#1F4FA8",       # deep blue
    "cuprite": "#B3261E",       # red
    "chalcopyrite": "#C9A227",  # brass yellow
    "bornite": "#8E44AD",       # peacock purple
    "covellite": "#3F3D99",     # indigo
    "chrysocolla": "#1FB5AD",   # turquoise
    "chalcocite": "#4B5563",    # dark grey
}
# Prospects (not planned yet): where we might mine next.
COUNTRIES = {"chile": "Chile", "drc": "DRC", "peru": "Peru", "china": "China"}

PROSPECT = "prospect"
CONCENTRATE = "concentrate"
SMELTING = "smelting"
REFINED = "refined"
STAGES = (PROSPECT, CONCENTRATE, SMELTING, REFINED)
RUNNING = (CONCENTRATE, SMELTING)

MIN_PREFIX = 3  # shortest start of a name accepted on its own ("mal")


def today_stamp(now: datetime | None = None) -> str:
    """YYMMDD for the local date (TIMEZONE), e.g. "261224"."""
    now = now or datetime.now(ZoneInfo(TIMEZONE))
    return now.astimezone(ZoneInfo(TIMEZONE)).strftime("%y%m%d")


def make_code(stamp: str, name: str) -> str:
    return f"{stamp}-{name}"


def pick_free(pool, taken: set[str]) -> str | None:
    """A random name from `pool` that is not in `taken`, or None if all are."""
    free = sorted(set(pool) - taken)
    return random.choice(free) if free else None


def display(name: str) -> str:
    """How a name is shown: ores in lower case, countries as written ("DRC")."""
    return COUNTRIES.get(name, name)


def title_label(name: str) -> str:
    """A name at the start of a title: "Malachite", "DRC"."""
    return COUNTRIES.get(name) or name.capitalize()


def color_of(name: str) -> str:
    return ORES.get(name, "#94A3B8")


def resolve(text: str, rows: list) -> tuple[object | None, str]:
    """Find the item the user means. `rows` need code, name and stage.

    Accepts a full code (any stage, e.g. "261224-malachite"), or for open items
    the name ("malachite", "chile") or a unique start of it ("mal").
    Returns (row, "") or (None, reason).
    """
    key = text.strip().lower().lstrip("#")
    if not key:
        return None, "Give a name, e.g. malachite or chile."
    by_code = [r for r in rows if r["code"] == key]
    if by_code:
        return by_code[0], ""
    open_rows = [r for r in rows if r["stage"] != REFINED]
    exact = [r for r in open_rows if r["name"] == key]
    if exact:
        return exact[0], ""
    if len(key) >= MIN_PREFIX:
        starts = [r for r in open_rows if r["name"].startswith(key)]
        if len(starts) == 1:
            return starts[0], ""
        if len(starts) > 1:
            names = ", ".join(sorted(display(r["name"]) for r in starts))
            return None, f"'{text.strip()}' could be {names}; type more of the name."
    return None, f"Nothing open is called '{text.strip()}'. See 'list'."
