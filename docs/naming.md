# Naming and stages of ideas

Status: agreed design, not implemented yet.

## Codes

| Item | Code | Example |
|---|---|---|
| Prospect (not planned yet) | `YYMMDD-country` | `261224-chile` |
| Idea (planned) | `YYMMDD-ore` | `261224-malachite` |

- `YYMMDD` is the date the idea was first captured, in the local time zone (Europe/Berlin). It never changes, even when a prospect is assayed.
- The database keeps its own hidden integer id. The code is what you see and type, and what file names and Jantt use, e.g. `data/plans/idea-261224-malachite.json`.

### Ore names (ideas)

chalcopyrite, bornite, chalcocite, covellite, cuprite, malachite, azurite, chrysocolla

- Picked **at random** from the names not held by an open idea.
- Unique among open ideas, so the name alone identifies one (`show malachite`).
- Freed when the idea is refined (`done`), parked or dropped. The date keeps old and new ideas apart (`261224-malachite` vs `270315-malachite`).
- Each ore's colour marks its idea on the Gantt and Kanban:

| Ore | Colour |
|---|---|
| malachite | green |
| azurite | deep blue |
| cuprite | red |
| chalcopyrite | brass yellow |
| bornite | peacock purple |
| covellite | indigo |
| chrysocolla | turquoise |
| chalcocite | dark grey |

### Country names (prospects)

Chile, DRC, Peru, China

- Unique among open prospects, so the name alone identifies one (`show chile`).
- Freed when the prospect is assayed or dropped.
- Keep it to these four for now; more countries can be added later if needed.

## Stages

```
prospect → concentrate → smelting → refined
(country)  (ore, planned)  (in progress)  (done: ore name freed)
```

- **Forward** through the stages, plus one way back: **park**.
- **Smelting** starts automatically when the first task begins (in the Gantt or on the Kanban).
- **Refined** is detected when all Gantt tasks are done. garam-chai asks "malachite looks finished, mark it done? [y/N]" (or you type `done malachite`), so an ore is never freed by accident. *(proposed, to confirm)*
- **Park** (`park malachite`) moves a concentrate or smelting idea back to the prospect line (replaces the earlier "no going back" rule):
  - it gets a free country, and its ore is freed
  - it keeps its date, notes and plan
  - when assayed again it gets a random free ore (maybe a different one), and you are asked "reuse the old plan, or plan again?" *(proposed, to confirm)*
  - calendar blocks are left as they are
- **Drop** (`drop <name>`) deletes an item at any stage, keeps a trash copy and frees its name.

## Kinds of work

| Kind | Examples | Plan phases (proposed) |
|---|---|---|
| **software** | C++ colour-palette generator | design → build → test → release |
| **writing** | Louis Pasteur stamp article; "making my personal-ai" article | research → outline → draft → edit → publish |

- Routines (e.g. applying for jobs) are separate; see `docs/workflow.md`.
- The kind shapes the plan's phases, and shows as a label on the Gantt and Kanban.
- *(Proposed, to confirm: garam-chai detects the kind itself when it reads the idea.)*

## What happens when you type an idea

You never decide "prospect or idea" yourself. garam-chai checks in this order:

1. **Matches a running idea?** It asks "Add to malachite?" and, on yes, revises that idea's plan.
2. **Matches a prospect?** It asks "Add to chile?" and, on yes, appends your new thoughts to that prospect. It is not planned. *(proposed, to confirm)*
3. **New:**
   - an ore name is free: it goes straight to **concentrate**, gets a random free ore and is planned
   - all 8 ores are taken: it becomes a **prospect** with a free country, not planned
   - all 8 ores and all 4 countries are taken: garam-chai says so and **does not save** it. Finish, park or drop something first. The typed text stays in the conversation history.

A follow-up keeps the code of the idea or prospect it was added to.

## Assaying a prospect

- When an ore name is freed, garam-chai tells you, e.g. "azurite is free, 3 prospects waiting".
- **You choose** which prospect to assay. Nothing is automatic.
- On assay, the prospect gets a random free ore, its country is freed, and it is **planned at that moment**. Its date stays the same.

## Migrating the existing ideas

- Back up `data/ideas.db` and `data/plans/` first.
- Each existing idea gets a date code from its `created_at` and a random free ore.
- Its stage follows its Gantt chart:
  - **refined** if all tasks are done
  - **smelting** if any task has started
  - **concentrate** if none has
- Plan files are renamed from `idea-<n>.json` to `idea-<code>.json`.

## Parking an idea

Parking an idea is done with prospects (`park`). There is no separate "bench".

## See also

- Commands, automatic steps and the daily board: `docs/workflow.md`
- Layout: `docs/layout.md`
