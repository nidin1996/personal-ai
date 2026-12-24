# Commands, automatic steps and the daily board

Status: agreed design, not implemented yet. Items marked *(proposed, to confirm)* still need a yes.

See `docs/naming.md` for codes, ore and country names, and stages; `docs/layout.md` for the interface.

## Commands (`WORD_DICT`)

Names already say what they are (ores are running ideas, countries are prospects), so commands are plain verbs with no `idea`/`prospect` nouns.

```python
WORD_DICT = {
    # anything else typed → new idea, or added to a matching running idea / prospect
    "list":    "running ideas, the prospect line, and routines",
    "show":    "show <name>      e.g. show malachite / show chile",
    "assay":   "assay <country>  prospect → running (gets an ore, gets planned)",
    "park":    "park <ore>       running → prospect (frees the ore)",
    "done":    "done <ore>       running → refined (frees the ore)",
    "drop":    "drop <name>      delete it (asks first; copy goes to trash)",
    "routine": ["add", "list", "remove"],     # e.g. applying for jobs
    "ui":      "open the playground (Gantt, Kanban, Notes, Copilot)",
    "new":     "forget the conversation (extra; rarely needed)",
}
```

*(Proposed, to confirm: the words `assay`, `park`, `done`, `drop`.)*

Gone compared with today's CLI:
- `gantt <id>` and `gantt all`: replaced by the playground's project list (`ui`).
- `sync`, `today` and `timeblock`: now automatic (below).

## Automatic steps

| Step | When | What |
|---|---|---|
| **sync** | every save in the playground | the bridge copies board changes into the idea files |
| **today** | first time garam-chai or the playground opens each day | builds that day's board |
| **block** | right after `today` | proposes time slots, then **one confirmation** `[Y/n]` before writing to Google Calendar |

`new` is the only one of the old four still typed by hand.

## The daily board

### What goes on it

1. **Routines, every day**, at their fixed times (e.g. 09:00–10:00 apply for jobs).
2. **Project tasks of the day's kind**, chosen by progress:
   - tasks already in progress first (finish before starting)
   - then tasks that are ready (all the tasks they depend on are done)
   - ideas behind schedule before ideas on track
   - tasks still waiting on unfinished tasks are left out
3. **Only what fits** in the day's focused hours (below).

### Alternating by day

- One kind per day: a **software day**, then a **writing day**, and so on.
- The kind switches from the **last day you actually worked**, not by weekday, so a day off doesn't break the pattern.
- **Fallback:** if nothing of today's kind is ready, the day uses the other kind rather than staying empty.
- Tasks of the other kind wait for their next day, and the board shows them as "next writing day" / "next software day".

### Hours

- Focused project work: **5–6 hours a day**, apart from routines. There are no fixed obligations right now.
- Suggested settings:
  - Gantt: 1 day = **5 hours** (the cautious end, so plans don't slip)
  - daily board: fill up to **6 hours**
- The planner estimates **hours** per task (new), e.g. "palette parser: 6 h". The Gantt converts hours to days.
- Each task is blocked for **the hours it has left, up to the free time available**. A 6-hour task on a day with 4 free hours gets 4 hours today and 2 on its next day of that kind.

### Example: a software day

```
09:00–10:00  routine   apply for jobs
10:00–13:00  software  malachite: palette parser          (in progress, 3 h left)
14:00–17:00  software  cuprite: personal-ai memory store  (behind schedule)
```

## Still open

- The *(proposed, to confirm)* items here and in `docs/naming.md`:
  - kind detected automatically
  - prospect matches appended as notes, not planned
  - "reuse the old plan, or plan again?" when re-assaying a parked idea
  - `done` asks for confirmation when all tasks look finished
  - the command words
