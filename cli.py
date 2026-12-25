import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from agents.contextualizer import contextualize
from agents.extractor import extract_idea
from agents.matcher import embed, judge_continuation
from agents.names import COUNTRIES, ORES, PROSPECT, REFINED, RUNNING, display, resolve
from agents.planner import plan_idea, revise_plan
from agents.schemas import ConceptCard, IdeaPlan
from config import SIMILARITY_THRESHOLD
from integrations.daily_board import build_board, open_cards, refresh_stages, sync_boards
from integrations.jantt_files import (
    DONE_STATUSES, close_viewers, export_idea, move_doc, open_in_jantt, plan_path, read_doc,
)
from integrations.portfolio import build_portfolio, sync_portfolio
from memory.db import (
    NO_PLAN,
    add_turn,
    assay_idea,
    clear_conversation,
    find_similar_ideas,
    focused_idea_id,
    free_names,
    get_idea,
    get_plan,
    init_db,
    list_ideas,
    park_idea,
    recent_turns,
    refine_idea,
    deactivate_routine,
    delete_idea,
    get_routine,
    list_routines,
    save_idea,
    save_routine,
    set_plan,
    unmigrated_count,
    update_idea,
)

WORD_DICT = {'idea' : ['plan', 'replan', 'remove'],
             'routine': ['schedule', 'remove',],
             'bench': ['idea', 'article'],
             'show' : ['plan', 'routine']}

HISTORY_TURNS = 10  # how many recent messages the contextualizer sees

HELP = """Ideas are named by date and copper ore (261224-malachite) while running, and by
date and country (261224-chile) while they wait as prospects. Type the name, or its
first letters (mal), wherever a command takes <name>.

Commands:
  <your idea>     plan a new idea, or a follow-up to the one in focus ("make it cheaper").
                  If all 8 ores are taken, it waits as a prospect, unplanned
  history         recent conversation and the idea in focus
  new             forget the conversation and start a fresh topic
  list            running ideas, prospects and refined ideas
  plan <name>     print an idea's plan
  replan <name>   re-plan a running idea with the current planner (asks first)
  assay <country> turn a prospect into a running idea: it gets an ore and a plan
  park <ore>      move a running idea back to the prospects (frees its ore; keeps its plan)
  done <ore>      mark a running idea refined (frees its ore; asks first)
  remove <name>   delete an idea and its Gantt file (asks first; a copy goes to the trash folder)
  routine <text>  protect a recurring commitment in your calendar, e.g.
                  'routine apply for jobs 1 hour every weekday morning until March'
  routines        list routines and check they're still in the calendar
  routine remove <id>   delete a routine and its calendar series (asks first)
  gantt <ore>     open a running idea's Gantt chart in Jantt (edits save back)
  gantt all       open one Gantt chart with every running idea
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


def who(row) -> str:
    return f"{row['code']} — {row['title']}"


def find(arg: str, stages=None, usage: str = ""):
    """The idea the user named, or None (after saying why). `stages`: allowed stages."""
    row, why = resolve(arg, list_ideas())
    if row is None:
        print(f"{why}\n" + (f"Usage: {usage}\n" if usage and not arg.strip() else ""))
        return None
    if stages and row["stage"] not in stages:
        print(f"{who(row)} is {row['stage']}; this needs a {' or '.join(stages)} idea.\n")
        return None
    return get_idea(row["id"])


def file_of(row) -> Path:
    """Where an idea's Jantt file is, by stage."""
    folder = {PROSPECT: "parked", REFINED: "refined"}.get(row["stage"], "")
    return plan_path(row["code"], folder)


def export(row, plan: IdeaPlan) -> None:
    path = export_idea(row["id"], row["code"], row["title"], plan)
    print(f"Gantt file: {path}  (open it with: gantt {row['name']})\n")


def announce_free(ore: str) -> None:
    """Tell the user an ore is free, and which prospects are waiting for one."""
    waiting = [r for r in list_ideas() if r["stage"] == PROSPECT]
    line = f"{ore} is free again."
    if waiting:
        names = ", ".join(display(r["name"]) for r in waiting)
        line += f" {len(waiting)} prospect(s) waiting: {names}. Assay one with: assay <country>"
    print(line + "\n")


def open_gantt(arg: str) -> None:
    arg = arg.strip()
    if arg in {"", "all"}:
        path, count = build_portfolio()
        print(f"Combined chart: {count} running idea(s) → {path}")
        print("Opening in Jantt. Status/progress edits sync back with 'sync'; reschedule inside each idea's own chart.\n")
        open_in_jantt(path)
        return
    row = find(arg, RUNNING, "gantt <ore>  or  gantt all")
    if row is None:
        return
    path = plan_path(row["code"])
    if not path.exists():
        found = get_plan(row["id"])
        if found is None:
            print(f"{who(row)} has no plan yet.\n")
            return
        export_idea(row["id"], row["code"], *found)
    add_turn("assistant", f"Opened the Gantt chart of {who(row)}.", row["id"])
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
    print(f"Updating the plan for {idea['name']}...")
    current = IdeaPlan.model_validate_json(idea["plan"])
    plan = revise_plan(idea["title"], idea["raw_text"], current, text)
    update_idea(idea["id"], text, plan)
    print(f"\nUpdated {who(idea)}")
    print_plan(plan)
    export(idea, plan)
    add_turn("assistant", f"Updated the plan of {who(idea)}: {text}", idea["id"])


def card_of(row) -> ConceptCard:
    return ConceptCard(title=row["title"], scope=row["scope"] or row["title"], tags=json.loads(row["tags"]))


def replan(arg: str) -> None:
    row = find(arg, RUNNING, "replan <ore>")
    if row is None:
        return
    print(f"Re-planning {who(row)}...")
    plan = plan_idea(row["raw_text"], card_of(row))
    print_plan(plan)
    print("Tasks whose names changed start again from 0% in Jantt; same-named tasks keep their status.")
    if input("Replace the current plan with this one? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Kept the current plan.\n")
        return
    set_plan(row["id"], plan)
    export(row, plan)
    add_turn("assistant", f"Re-planned {who(row)}.", row["id"])


def assay(arg: str) -> None:
    row = find(arg, (PROSPECT,), "assay <country>")
    if row is None:
        return
    if not free_names()[0]:
        print("All 8 ores are taken. Finish (done), park or remove a running idea first.\n")
        return
    plan = None
    if row["plan"] != NO_PLAN:  # parked earlier: it still has its old plan
        answer = input(f"{row['name']} has its plan from before it was parked. "
                       "Reuse it, or plan again? [R/p] ").strip().lower()
        if answer in {"", "r", "reuse"}:
            plan = IdeaPlan.model_validate_json(row["plan"])
    if plan is None:
        print(f"Planning {who(row)}...")
        plan = plan_idea(row["raw_text"], card_of(row))
    old = row
    row = assay_idea(row["id"], plan)
    if row is None:
        print(f"No ore is free for {old['code']}: the free one was already used in a code on that "
              "date, or was just taken. Nothing changed.\n")
        return
    # A parked file keeps statuses and the never-reuse list of task ids.
    move_doc(plan_path(old["code"], "parked"), plan_path(row["code"]), row["code"])
    print(f"\nAssayed: {old['code']} is now {who(row)}")
    print_plan(plan)
    export(row, plan)
    if row["name"] in refresh_stages():  # tasks started before it was parked
        print(f"Its tasks had already started, so {row['name']} is smelting.\n")
    add_turn("assistant", f"Assayed prospect {old['code']} into {who(row)}.", row["id"])


def park(arg: str) -> None:
    row = find(arg, RUNNING, "park <ore>")
    if row is None:
        return
    if input(f"Park {who(row)}? It frees {row['name']} and keeps its plan. [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Kept it running.\n")
        return
    old = row
    row = park_idea(row["id"])
    if row is None:
        print("All 4 prospect countries are taken, so there is no room to park it. Nothing changed.\n")
        return
    move_doc(plan_path(old["code"]), plan_path(row["code"], "parked"), row["code"])
    print(f"Parked: {old['code']} is now prospect {row['code']}.")
    add_turn("assistant", f"Parked {old['code']} as prospect {row['code']}.", row["id"])
    announce_free(old["name"])


def done(arg: str) -> None:
    row = find(arg, RUNNING, "done <ore>")
    if row is None:
        return
    doc = read_doc(plan_path(row["code"]))
    tasks = [t for t in (doc or {}).get("tasks", []) if not t.get("milestone") and not t.get("_deleted")]
    finished = sum(1 for t in tasks if t.get("status") in DONE_STATUSES)
    print(f"{who(row)}: {finished} of {len(tasks)} task(s) done.")
    if input(f"Mark it refined? This frees {row['name']}. [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Kept it running.\n")
        return
    refine_idea(row["id"])
    move_doc(plan_path(row["code"]), plan_path(row["code"], "refined"))
    print(f"Refined: {row['code']}. Done.")
    add_turn("assistant", f"Marked {who(row)} refined.", row["id"])
    announce_free(row["name"])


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

    row = find(arg, None, "remove <name>")
    if row is None:
        return
    path = file_of(row)
    doc = read_doc(path)
    started = [t["label"] for t in (doc or {}).get("tasks", []) if t.get("status") not in (None, "not-started")]
    print(f"{who(row)}  ({row['stage']})")
    print(f"  Gantt file: {path}" if doc else "  No Gantt file.")
    if started:
        print(f"  {len(started)} task(s) already have progress: " + "; ".join(started[:5]))
    if input("Delete this idea and its Gantt file? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Kept it.\n")
        return

    # Safety net: keep a copy of everything before deleting.
    deleted = delete_idea(row["id"])
    trash = Path(PLANS_DIR) / "trash" / f"idea-{row['code']}-{datetime.now():%Y%m%d-%H%M%S}.json"
    trash.parent.mkdir(parents=True, exist_ok=True)
    trash.write_text(json.dumps({"idea": deleted, "jantt": doc}, indent=2, default=str))
    if doc is not None:
        path.unlink()
    print(f"Removed {row['code']}. A copy is in {trash}")
    print("Time blocks already in your calendar for its tasks were left as they are.\n")
    if row["stage"] in RUNNING:
        announce_free(row["name"])


def show_history() -> None:
    turns = recent_turns(HISTORY_TURNS)
    if not turns:
        print("No conversation yet.\n")
        return
    for t in turns:
        speaker = "you" if t["role"] == "user" else "assistant"
        print(f"  [{t['created_at'][11:16]}] {speaker}: {t['content']}")
    focus_id = focused_idea_id()
    focus = get_idea(focus_id) if focus_id else None
    print(f"\n  In focus: {who(focus)}\n" if focus else "\n  No idea in focus.\n")


STAGE_HEADINGS = {
    "smelting": "Running · smelting (in progress)",
    "concentrate": "Running · concentrate (planned, not started)",
    "prospect": "Prospects (waiting for an ore, not planned)",
    "refined": "Refined (done)",
}


def show_list() -> None:
    rows = list_ideas()
    if not rows:
        print("No ideas saved yet.\n")
        return
    for stage, heading in STAGE_HEADINGS.items():
        group = [r for r in rows if r["stage"] == stage]
        if group:
            print(f"\n  {heading}")
            for r in group:
                print(f"    {r['code']:<22} {r['title']}")
    free_ores, free_countries = free_names()
    print(f"\n  Free ores: {len(free_ores)} of {len(ORES)} · free countries: {len(free_countries)} of {len(COUNTRIES)}\n")


def main():
    init_db()
    if unmigrated_count():
        print("Some ideas were saved before ideas had names (261224-malachite).")
        print("Run once:  python3 -m scripts.migrate_names   (it backs up data/ first)")
        return
    for name in refresh_stages():
        print(f"{name} has started: now smelting.")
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
                show_list()
                continue

            if command.startswith("plan "):
                row = find(user_input[5:], None, "plan <name>")
                if row is None:
                    continue
                found = get_plan(row["id"])
                if found is None:
                    print(f"{who(row)} is a prospect and isn't planned yet. "
                          f"Assay it with 'assay {row['name']}' when an ore is free.\n")
                    continue
                title, plan = found
                note = "  (kept from before it was parked)" if row["stage"] == PROSPECT else ""
                print(f"\nPlan for {who(row)}{note}")
                print_plan(plan)
                add_turn("assistant", f"Showed the plan of {who(row)}.", row["id"])
                continue

            if command.startswith("assay "):
                assay(user_input[6:])
                continue

            if command.startswith("park "):
                park(user_input[5:])
                continue

            if command.startswith("done "):
                done(user_input[5:])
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
            if focus and focus["stage"] not in RUNNING:
                focus = None  # only running ideas take follow-ups for now
            focus_desc = f"{focus['name']} ({focus['title']}): {focus['scope'] or ''}" if focus else None
            history = [(t["role"], t["content"]) for t in recent_turns(HISTORY_TURNS)]
            ctx = contextualize(user_input, history, focus_desc)
            add_turn("user", user_input)
            text = ctx.standalone.strip() or user_input
            if text != user_input:
                print(f"  Understood as: {text}")

            in_idea = None
            if focus and ctx.about_focused_idea:
                answer = input(f"Update {who(focus)}? [Y/n] ").strip().lower()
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
                    print(f"\nThis looks like a continuation of {match['code']} — {match['title']}")
                    print(f"  Why: {verdict.reason}")
                    answer = input("Update that idea's plan? [Y/n] ").strip().lower()
                    if answer in {"", "y", "yes"}:
                        in_idea = get_idea(match["id"])
                else:
                    print(f"  New idea: {verdict.reason}")

            if in_idea:
                revise(in_idea, text)
                continue

            free_ores, free_countries = free_names()
            if not free_ores and not free_countries:
                print("\nAll 8 ores and all 4 prospect countries are taken, so this wasn't saved.")
                print("Finish (done), park or remove something first. Your text is in 'history'.\n")
                continue

            plan = None
            if free_ores:
                print("Planning idea...")
                plan = plan_idea(text, card)
            row = save_idea(text, card, plan, embedding)
            if row is None:
                print("\nEverything was taken just now, so this wasn't saved. Your text is in 'history'.\n")
                continue

            if row["stage"] == PROSPECT:
                print(f"\nAll 8 ores are taken, so it waits as prospect {who(row)}.")
                print(f"Assay it with 'assay {row['name']}' once an ore is free.\n")
                add_turn("assistant", f"Saved new prospect {who(row)}: {card.scope}", row["id"])
                continue
            print(f"\nSaved as {who(row)}")
            print_plan(plan)
            export(row, plan)
            add_turn("assistant", f"Saved new idea {who(row)}: {card.scope}", row["id"])
    finally:
        close_viewers()


if __name__ == "__main__":
    main()
