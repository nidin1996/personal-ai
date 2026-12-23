"""Google Calendar access for the time blocker.

Reuses the sign-in (credentials.json / token.json) and calendar id from
GoogleCalenderMCP.py, so there is one OAuth setup for both.
"""
from datetime import datetime, timedelta, timezone as dt_timezone

from GoogleCalenderMCP import DEFAULT_CALENDAR_ID, get_calendar_service

# Marks events this app created, so it can find (and skip) its own blocks.
TAG_KEY = "garamChai"


def _calendar_id() -> str:
    if not DEFAULT_CALENDAR_ID:
        raise RuntimeError(
            "No calendar id in the keychain. Store it with: "
            "python3 -c \"import keyring; keyring.set_password('GoogleCalender', 'default', '<calendar id>')\""
        )
    return DEFAULT_CALENDAR_ID


def busy_intervals(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Busy times on the calendar between start and end (timezone-aware datetimes)."""
    cal = _calendar_id()
    body = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": [{"id": cal}]}
    result = get_calendar_service().freebusy().query(body=body).execute()
    busy = result["calendars"][cal].get("busy", [])
    tz = start.tzinfo
    return [
        (datetime.fromisoformat(b["start"].replace("Z", "+00:00")).astimezone(tz),
         datetime.fromisoformat(b["end"].replace("Z", "+00:00")).astimezone(tz))
        for b in busy
    ]


def blocked_task_ids(start: datetime, end: datetime) -> set[str]:
    """Task ids that already have a time block from this app in the window."""
    events = get_calendar_service().events().list(
        calendarId=_calendar_id(),
        timeMin=start.isoformat(),
        timeMax=end.isoformat(),
        privateExtendedProperty=f"{TAG_KEY}=1",
        singleEvents=True,
    ).execute().get("items", [])
    return {
        e["extendedProperties"]["private"].get("taskId")
        for e in events
        if e.get("extendedProperties", {}).get("private", {}).get("taskId")
    }


def create_block(summary: str, start: datetime, end: datetime, description: str, task_id: str) -> str:
    body = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start.isoformat()},
        "end": {"dateTime": end.isoformat()},
        "transparency": "opaque",
        "extendedProperties": {"private": {TAG_KEY: "1", "taskId": task_id}},
    }
    created = get_calendar_service().events().insert(calendarId=_calendar_id(), body=body).execute()
    return created.get("htmlLink", "")


# ---------- recurring routines ----------

RRULE_DAYS = {"mon": "MO", "tue": "TU", "wed": "WE", "thu": "TH", "fri": "FR", "sat": "SA", "sun": "SU"}
PRIORITY_COLOR = "11"  # Google's "Tomato": stands out from ordinary events


def create_recurring(summary: str, first_start: datetime, minutes: int, days: list[str],
                     until: datetime | None, timezone: str, description: str, routine_key: str) -> dict:
    """One recurring event series. `until` None = repeats indefinitely."""
    rule = "RRULE:FREQ=WEEKLY;BYDAY=" + ",".join(RRULE_DAYS[d] for d in days)
    if until is not None:
        rule += ";UNTIL=" + until.astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    end = first_start + timedelta(minutes=minutes)
    body = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": first_start.replace(tzinfo=None).isoformat(), "timeZone": timezone},
        "end": {"dateTime": end.replace(tzinfo=None).isoformat(), "timeZone": timezone},
        "recurrence": [rule],
        "colorId": PRIORITY_COLOR,
        "transparency": "opaque",  # shows as busy, so the time blocker plans around it
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 10}]},
        "extendedProperties": {"private": {TAG_KEY: "1", "routine": routine_key}},
    }
    return get_calendar_service().events().insert(calendarId=_calendar_id(), body=body).execute()


def get_event(event_id: str) -> dict | None:
    try:
        event = get_calendar_service().events().get(calendarId=_calendar_id(), eventId=event_id).execute()
    except Exception:
        return None
    return None if event.get("status") == "cancelled" else event


def delete_event(event_id: str) -> None:
    """Deletes the whole series for a recurring event."""
    get_calendar_service().events().delete(calendarId=_calendar_id(), eventId=event_id).execute()
