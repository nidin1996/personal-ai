# Naming and stages of ideas

Status: agreed design, not implemented yet.

## Codes

| Kind | Code | Example |
|---|---|---|
| Prospect (not planned yet) | `YYMMDD-country` | `261224-chile` |
| Idea (planned) | `YYMMDD-ore` | `261224-malachite` |

- `YYMMDD` is the date the idea was first captured, in the local time zone (Europe/Berlin). It never changes, even when a prospect is assayed.
- The database keeps its own hidden integer id. The code is what you see and type, and what file names and Jantt use, e.g. `data/plans/idea-261224-malachite.json`.

### Ore names (ideas)

chalcopyrite, bornite, chalcocite, covellite, cuprite, malachite, azurite, chrysocolla

- Picked **at random** from the names not held by an open idea.
- Unique among open ideas, so the name alone identifies one (`idea show malachite`).
- Freed when the idea is refined or removed. The date keeps old and new ideas apart (`261224-malachite` vs `270315-malachite`).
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

- Unique among open prospects, so the name alone identifies one (`prospect show chile`).
- Freed when the prospect is assayed or removed.
- Keep it to these four for now; more countries can be added later if needed.

## Stages

```
prospect → concentrate → smelting → refined
(country)  (ore, planned)  (in progress)  (done: ore name freed)
```

- **One way only.** No stage can go back. A concentrate or smelting idea can only move on to refined.
- **Remove** deletes an idea at any stage, keeps a trash copy and frees its name.

## Rules for a new idea

1. An ore name is free: the idea goes straight to **concentrate**. It gets a random free ore and is planned, as today.
2. All 8 ores are taken: it becomes a **prospect** with a free country. It is **not planned**.
3. All 8 ores and all 4 countries are taken: garam-chai says so and **does not save** it. Finish or remove something first. The typed text stays in the conversation history.

A follow-up that continues an open idea keeps that idea's code.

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

Parking an idea is done with prospects. There is no separate "bench".

## Not decided yet

- Command words (`WORD_DICT`): `prospect`, `assay`, `refine`, …
- Layout: see `docs/layout.md`.
