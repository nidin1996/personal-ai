import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from agents.contextualizer import contextualize
from agents.extractor import extract_idea
from agents.matcher import embed, judge_continuation
from agents.planner import plan_idea, revise_plan
from agents.schemas import ConceptCard, IdeaPlan
from config import SIMILARITY_THRESHOLD
from integrations.daily_board import build_board, open_cards, sync_boards
from integrations.jantt_files import close_viewers, export_idea, open_in_jantt, plan_path
from integrations.portfolio import build_portfolio, sync_portfolio
from memory.db import (
    add_turn,
    clear_conversation,
    find_similar_ideas,
    focused_idea_id,
    get_idea,
    get_plan,
    init_db,
    list_ideas,
    recent_turns,
    deactivate_routine,
    delete_idea,
    get_routine,
    list_routines,
    save_idea,
    save_routine,
    set_plan,
    update_idea,
)

WORD_DICT = {'idea' : ['plan', 'replan', 'remove'],
             'routine': ['schedule', 'remove',],
             'bench': ['idea', 'article'],
             'show' : ['plan', 'routine']}

HISTORY_TURNS = 10  # how many recent messages the contextualizer sees

HELP = """Commands:
  <your idea>     plan a new idea, or a follow-up to the one in focus ("make it cheaper")
  history         recent conversation and the idea in focus
  new             forget the conversation and start a fresh topic
  list            saved ideas
  plan <id>       print an idea's plan
  replan <id>     re-plan a saved idea with the current planner (asks first)
  remove <id>     delete an idea and its Gantt file (asks first; a copy goes to the trash folder)
  routine <text>  protect a recurring commitment in your calendar, e.g.
                  'routine apply for jobs 1 hour every weekday morning until March'
  routines        list routines and check they're still in the calendar
  routine remove <id>   delete a routine and its calendar series (asks first)
  gantt <id>      open an idea's Gantt chart in Jantt (edits save back)
  gantt all       open one Gantt chart with every idea
  today           build today's Kanban board and open it in Jantt
  sync            copy status changes from today's board and the combined chart into the ideas
  timeblock       block time in Google Calendar for today's board (asks first)
  quit"""


def print_plan(plan: IdeaPlan) -> None:
    for name in ("initiation", "planning", "execution", "closure"):
        phase = getattr(plan, name)
        print(f"\n  {name.upper()}")
        print(f"    Goal: {phase.goal}")
        if phase.milestone:
            print(f"    Milestone: {phase.milestone}")
        print("    Tasks:")
        for task in phase.tasks:
            together = "  ∥ with previous" if task.parallel else ""
            print(f"      - {task.name}  ({task.duration_days}d, {task.priority}){together}")
        print("    Deliverables:")
        for item in phase.deliverables:
            print(f"      - {item}")
    print()


def export(idea_id: int, title: str, plan: IdeaPlan) -> None:
    path = export_idea(idea_id, title, plan)
    print(f"Gantt file: {path}  (open it with: gantt {idea_id})\n")


def open_gantt(arg: str) -> None:
    arg = arg.strip().lstrip("#")
    if arg in {"", "all"}:
        path, count = build_portfolio()
        print(f"Combined chart: {count} idea(s) → {path}")
        print("Opening in Jantt. Status/progress edits sync back with 'sync'; reschedule inside each idea's own chart.\n")
        open_in_jantt(path)
        return
    if not arg.isdigit():
        print("Usage: gantt <id>  or  gantt all\n")
        return
    idea_id = int(arg)
    path = plan_path(idea_id)
    if not path.exists():
        # Ideas saved before the Jantt integration have no file yet.
        found = get_plan(idea_id)
        if found is None:
            print(f"No idea with id {idea_id}.\n")
            return
        export_idea(idea_id, *found)
    row = get_idea(idea_id)
    if row is not None:
        add_turn("assistant", f"Opened the Gantt chart of idea #{idea_id} '{row['title']}'.", idea_id)
    print(f"Opening {path} in Jantt...\n")
    open_in_jantt(path)


def open_today() -> None:
    path, count = build_board()
    print(f"Today's board: {count} card(s) → {path}")
    print("Opening in Jantt; switch to the Kanban view. Run 'sync' after moving cards.\n")
    open_in_jantt(path)


def timeblock() -> None:
    from agents.timeblocker import free_windows, propose_blocks, validate_blocks
    from integrations import gcal

    today = date.today()
    build_board(today)
    now = datetime.now().astimezone()
    day_start = datetime.combine(today, time.min, tzinfo=now.tzinfo)
    day_end = day_start + timedelta(days=1)

    already = gcal.blocked_task_ids(day_start, day_end)
    cards = [c for c in open_cards(today) if c["id"] not in already]
    if not cards:
        print("Nothing left to block today.\n")
        return
    windows = free_windows(today, gcal.busy_intervals(day_start, day_end), now)
    if not windows:
        print("No free time left in today's working hours.\n")
        return

    print(f"Planning {len(cards)} task(s) into {len(windows)} free window(s)...")
    blocks = validate_blocks(today, propose_blocks(today, cards, windows), cards, windows)
    if not blocks:
        print("The agent couldn't fit any valid blocks. Try again, or widen WORKDAY_START/END.\n")
        return

    print("\nProposed time blocks:")
    for b in blocks:
        print(f"  {b['start']:%H:%M}–{b['end']:%H:%M}  {b['card']['label']}  — {b['reason']}")
    left_out = [c["label"] for c in cards if c["id"] not in {b["card"]["id"] for b in blocks}]
    if left_out:
        print("  Not scheduled today: " + "; ".join(left_out))

    if input(f"\nAdd these {len(blocks)} block(s) to Google Calendar? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Nothing added.\n")
        return
    for b in blocks:
        gcal.create_block(
            summary=f"Focus: {b['card']['label']}",
            start=b["start"],
            end=b["end"],
            description=f"{b['card'].get('notes', '')}\n\nWhy now: {b['reason']}",
            task_id=b["card"]["id"],
        )
    print(f"Added {len(blocks)} block(s) to your calendar.\n")


def revise(idea, text: str) -> None:
    print(f"Updating the plan for Idea #{idea['id']}...")
    current = IdeaPlan.model_validate_json(idea["plan"])
    plan = revise_plan(idea["title"], idea["raw_text"], current, text)
    update_idea(idea["id"], text, plan)
    print(f"\nUpdated Idea #{idea['id']}: {idea['title']}")
    print_plan(plan)
    export(idea["id"], idea["title"], plan)
    add_turn("assistant", f"Updated the plan of idea #{idea['id']} '{idea['title']}': {text}", idea["id"])


def replan(arg: str) -> None:
    arg = arg.strip().lstrip("#")
    row = get_idea(int(arg)) if arg.isdigit() else None
    if row is None:
        print("Usage: replan <id>  (see 'list' for ids)\n")
        return
    card = ConceptCard(title=row["title"], scope=row["scope"] or row["title"], tags=json.loads(row["tags"]))
    print(f"Re-planning idea #{row['id']} — {row['title']}...")
    plan = plan_idea(row["raw_text"], card)
    print_plan(plan)
    print("Tasks whose names changed start again from 0% in Jantt; same-named tasks keep their status.")
    if input("Replace the current plan with this one? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Kept the current plan.\n")
        return
    set_plan(row["id"], plan)
    export(row["id"], row["title"], plan)
    add_turn("assistant", f"Re-planned idea #{row['id']} '{row['title']}'.", row["id"])


def _entry_of(row):
    from agents.schemas import ManualEntry

    return ManualEntry(
        title=row["title"], minutes=row["minutes"], days=json.loads(row["days"]),
        at_time=row["start_time"], start_date=row["start_date"], end_date=row["end_date"],
    )


def add_routine(text: str) -> None:
    from agents.routines import describe, first_date, occurrences, parse_entry, rank_slots, tz
    from integrations import gcal

    print("Reading the routine...")
    entry = parse_entry(text)
    while entry.minutes is None:
        answer = input(f"How many minutes for '{entry.title}' each time? (Enter to cancel) ").strip()
        if not answer:
            print("Cancelled.\n")
            return
        if answer.isdigit() and 5 <= int(answer) <= 480:
            entry.minutes = int(answer)
        else:
            print("  A number of minutes between 5 and 480, please.")

    zone = tz()
    now = datetime.now(zone)
    dates = occurrences(entry, first_date(entry, now.date()))
    # Start with the first occurrence whose slot can still happen.
    if not dates:
        print("No days of that routine fall in the period you gave.\n")
        return

    busy = gcal.busy_intervals(
        datetime.combine(dates[0], time.min, tzinfo=zone),
        datetime.combine(dates[-1] + timedelta(days=1), time.min, tzinfo=zone),
    )
    slots = rank_slots(entry, dates, busy, now)
    if not slots:
        print(f"No {entry.minutes}-minute slot fits in the {entry.window} window.\n")
        return

    print(f"\n{describe(entry)}")
    print(f"Checked your calendar for the next {len(dates)} occurrence(s):")
    for i, slot in enumerate(slots, 1):
        end = (datetime.combine(date.today(), time.fromisoformat(slot["time"])) + timedelta(minutes=entry.minutes)).strftime("%H:%M")
        if slot["clashes"]:
            days = ", ".join(d.strftime("%a %d %b") for d in slot["clashes"][:4])
            more = "…" if len(slot["clashes"]) > 4 else ""
            note = f"clashes on {len(slot['clashes'])} day(s): {days}{more}"
        else:
            note = "free on every day"
        print(f"  {i}) {slot['time']}–{end}  {note}")
    choice = input(f"Pick a slot [1-{len(slots)}], or Enter to cancel: ").strip()
    if not (choice.isdigit() and 1 <= int(choice) <= len(slots)):
        print("Cancelled.\n")
        return
    slot_time = time.fromisoformat(slots[int(choice) - 1]["time"])

    # First event: the first occurrence that hasn't already passed.
    first_start = next(
        (datetime.combine(d, slot_time, tzinfo=zone) for d in dates
         if datetime.combine(d, slot_time, tzinfo=zone) + timedelta(minutes=entry.minutes) > now),
        None,
    )
    if first_start is None:
        print("Every occurrence in that period has already passed.\n")
        return
    until = datetime.combine(date.fromisoformat(entry.end_date), time(23, 59), tzinfo=zone) if entry.end_date else None

    entry.at_time = slot_time.strftime("%H:%M")
    print(f"\nWill add: {describe(entry)}, starting {first_start:%a %d %b}.")
    if input("Add it to Google Calendar? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Nothing added.\n")
        return

    event = gcal.create_recurring(
        summary=entry.title,
        first_start=first_start,
        minutes=entry.minutes,
        days=entry.days,
        until=until,
        timezone=zone.key,
        description=(entry.notes + "\n\n" if entry.notes else "") + "Protected routine (garam-chai).",
        routine_key=f"{entry.title}@{first_start.isoformat()}",
    )
    # Make sure it really is in the calendar before recording it.
    if gcal.get_event(event["id"]) is None:
        print("Google accepted the event but it can't be found in the calendar; nothing recorded.\n")
        return
    routine_id = save_routine(
        entry.title, entry.minutes, entry.days, entry.at_time, first_start.date().isoformat(),
        entry.end_date, entry.notes, event["id"], event.get("htmlLink", ""),
    )
    print(f"Added routine #{routine_id} and confirmed it's in your calendar: {event.get('htmlLink', '')}\n")


def show_routines() -> None:
    from agents.routines import describe
    from integrations import gcal

    rows = list_routines()
    if not rows:
        print("No routines yet. Add one with: routine <what, how long, when>\n")
        return
    for row in rows:
        present = gcal.get_event(row["event_id"]) is not None
        flag = "" if present else "   ⚠ missing from calendar (deleted there?)"
        print(f"#{row['id']} — {describe(_entry_of(row))}{flag}")
    print()


def remove_routine(arg: str) -> None:
    from integrations import gcal

    arg = arg.strip().lstrip("#")
    row = get_routine(int(arg)) if arg.isdigit() else None
    if row is None or not row["active"]:
        print("Usage: routine remove <id>  (see 'routines')\n")
        return
    prompt = f"Delete routine #{row['id']} '{row['title']}' and its whole calendar series? [y/N] "
    if input(prompt).strip().lower() not in {"y", "yes"}:
        print("Kept it.\n")
        return
    if gcal.get_event(row["event_id"]) is not None:
        gcal.delete_event(row["event_id"])
    deactivate_routine(row["id"])
    print(f"Removed routine #{row['id']}.\n")


def remove_idea(arg: str) -> None:
    from config import PLANS_DIR
    from integrations.jantt_files import read_doc

    arg = arg.strip().lstrip("#")
    row = get_idea(int(arg)) if arg.isdigit() else None
    if row is None:
        print("Usage: remove <id>  (see 'list' for ids)\n")
        return
    path = plan_path(row["id"])
    doc = read_doc(path)
    started = [t["label"] for t in (doc or {}).get("tasks", []) if t.get("status") not in (None, "not-started")]
    print(f"Idea #{row['id']} — {row['title']}")
    print(f"  Gantt file: {path}" + ("" if doc else " (none)"))
    if started:
        print(f"  {len(started)} task(s) already have progress: " + "; ".join(started[:5]))
    if input("Delete this idea and its Gantt file? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Kept it.\n")
        return

    # Safety net: keep a copy of everything before deleting.
    deleted = delete_idea(row["id"])
    trash = Path(PLANS_DIR) / "trash" / f"idea-{row['id']}-{datetime.now():%Y%m%d-%H%M%S}.json"
    trash.parent.mkdir(parents=True, exist_ok=True)
    trash.write_text(json.dumps({"idea": deleted, "jantt": doc}, indent=2, default=str))
    if doc is not None:
        path.unlink()
    print(f"Removed idea #{row['id']}. A copy is in {trash}")
    print("Time blocks already in your calendar for its tasks were left as they are.\n")


def show_history() -> None:
    turns = recent_turns(HISTORY_TURNS)
    if not turns:
        print("No conversation yet.\n")
        return
    for t in turns:
        who = "you" if t["role"] == "user" else "assistant"
        print(f"  [{t['created_at'][11:16]}] {who}: {t['content']}")
    focus_id = focused_idea_id()
    focus = get_idea(focus_id) if focus_id else None
    print(f"\n  In focus: #{focus['id']} {focus['title']}\n" if focus else "\n  No idea in focus.\n")


def main():
    init_db()
    print(f"Idea Assistant (CLI)\n{HELP}\n")

    try:
        while True:
            user_input = input("Idea> ").strip()
            if not user_input:
                continue
            command = user_input.lower()

            if command in {"quit", "exit"}:
                break

            if command in {"help", "?"}:
                print(HELP + "\n")
                continue

            if command == "list":
                rows = list_ideas()
                if not rows:
                    print("No ideas saved yet.")
                for row in rows:
                    tags = ", ".join(json.loads(row["tags"]))
                    print(f"#{row['id']} — {row['title']}  [{tags}]")
                print()
                continue

            if command.startswith("plan "):
                arg = user_input[5:].strip().lstrip("#")
                if not arg.isdigit():
                    print("Usage: plan <id>\n")
                    continue
                found = get_plan(int(arg))
                if found is None:
                    print(f"No idea with id {arg}.\n")
                    continue
                title, plan = found
                print(f"\nPlan for Idea #{arg}: {title}")
                print_plan(plan)
                add_turn("assistant", f"Showed the plan of idea #{arg} '{title}'.", int(arg))
                continue

            if command == "routines":
                show_routines()
                continue

            if command.startswith("routine remove "):
                remove_routine(user_input[15:])
                continue

            if command.startswith("routine "):
                add_routine(user_input[8:].strip())
                continue

            if command.startswith("remove "):
                remove_idea(user_input[7:])
                continue

            if command.startswith("replan "):
                replan(user_input[7:])
                continue

            if command == "gantt" or command.startswith("gantt "):
                open_gantt(user_input[5:])
                continue

            if command == "today":
                open_today()
                continue

            if command == "sync":
                changed = sync_boards() + sync_portfolio()
                print(f"Updated {changed} task(s) in the idea plans.\n")
                continue

            if command == "timeblock":
                timeblock()
                continue

            if command == "new":
                clear_conversation()
                print("Conversation cleared. The next message starts a fresh topic.\n")
                continue

            if command == "history":
                show_history()
                continue

            # Conversation memory: resolve follow-ups against recent turns and
            # the idea in focus, before anything else reads the message.
            focus = get_idea(focused_idea_id()) if focused_idea_id() else None
            focus_desc = f"#{focus['id']} {focus['title']}: {focus['scope'] or ''}" if focus else None
            history = [(t["role"], t["content"]) for t in recent_turns(HISTORY_TURNS)]
            ctx = contextualize(user_input, history, focus_desc)
            add_turn("user", user_input)
            text = ctx.standalone.strip() or user_input
            if text != user_input:
                print(f"  Understood as: {text}")

            in_idea = None
            if focus and ctx.about_focused_idea:
                answer = input(f"Update idea #{focus['id']} — {focus['title']}? [Y/n] ").strip().lower()
                if answer in {"", "y", "yes"}:
                    in_idea = focus

            if in_idea:
                revise(in_idea, text)
                continue

            print("Extracting concept card...")
            card = extract_idea(text)
            print(f"  Title: {card.title}")
            print(f"  Scope: {card.scope}")
            print(f"  Tags:  {', '.join(card.tags)}")

            # Is this a continuation of a saved idea? Embeddings find the closest
            # saved ideas by meaning, the judge decides, and the user confirms.
            embedding = embed(card.scope)
            candidates = find_similar_ideas(embedding, SIMILARITY_THRESHOLD)
            if candidates:
                print("Checking whether this continues a saved idea...")
                verdict = judge_continuation(text, card.scope, candidates)
                if verdict.is_continuation:
                    match = next(c for c in candidates if c["id"] == verdict.idea_id)
                    print(f"\nThis looks like a continuation of #{match['id']} — {match['title']}")
                    print(f"  Why: {verdict.reason}")
                    answer = input("Update that idea's plan? [Y/n] ").strip().lower()
                    if answer in {"", "y", "yes"}:
                        in_idea = get_idea(match["id"])
                else:
                    print(f"  New idea: {verdict.reason}")

            if in_idea:
                revise(in_idea, text)
                continue

            print("Planning idea...")
            plan = plan_idea(text, card)
            idea_id = save_idea(text, card, plan, embedding)

            print(f"\nSaved as Idea #{idea_id}: {card.title}")
            print_plan(plan)
            export(idea_id, card.title, plan)
            add_turn("assistant", f"Saved new idea #{idea_id} '{card.title}': {card.scope}", idea_id)
    finally:
        close_viewers()


if __name__ == "__main__":
    main()
