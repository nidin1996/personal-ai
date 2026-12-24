# Gantt, Kanban and Notes interface

Status: agreed design, not implemented yet.

## Decision

Use the **Jantt playground** (the app `npm run dev` starts in the Jantt repo), trimmed down and connected to garam-chai's files. garam-chai keeps its changes as a **patch file**. The Jantt folder itself is never modified.

### Why the playground

- `jantt open` serves the standalone viewer: a Gantt chart only. It has no Kanban, Notes or Copilot.
- `@jantt/react` also provides only the Gantt chart.
- Kanban, Notes and Copilot exist only in the playground (`apps/playground`).

### Why a patch file

- garam-chai holds only the difference from upstream, so it is small, readable and easy to learn from.
- The local Jantt folder stays clean.
- Jantt is MIT-licensed; its license notice is kept with the patched copy.

## Pinned Jantt version

| | |
|---|---|
| Repository | Jantt (local copy at `/Users/vadassery/Documents/Jantt`) |
| Commit | `8494d29` |
| Note | The local copy also has uncommitted changes in `package-lock.json` and `packages/mcp/bin/jantt-mcp.js`. The patch is made against the clean commit, not those changes. |

This goes in the README once implemented.

## How it will run

```
ui/
  jantt-playground.patch   # garam-chai's changes to apps/playground
  setup                    # script: clean copy of Jantt at the pinned commit → apply patch → install
```

1. The setup script makes a clean copy of Jantt at `8494d29` (outside the user's Jantt folder), applies the patch and installs.
2. The playground runs with `VITE_GARAM_CHAI=true`.
3. Upgrading Jantt: re-apply the patch on a newer commit, fix any conflicts, update the pinned hash.

## What the patch changes (all behind `VITE_GARAM_CHAI=true`)

### 1. Fewer tabs

- Show only **Gantt, Kanban and Notes**.
  - Gantt: planning
  - Kanban: today's work
  - Notes: bench and reading
- Tasks (list), Canvas and Summary are hidden.
- The shown tabs are a single list, so bringing one back is a one-word change.
- Where: `apps/playground/src/components/layout/ViewToolbar.tsx` (`allViewTabs`, around line 125).

### 2. No cloud

- Hide the cloud bar, sign-in and sharing (`components/layout/Navbar.tsx`, `CloudBar.tsx`).
- Do not start Firebase, so nothing contacts Jantt's cloud project. The playground has built-in Firebase defaults in `firebase/firebaseConfig.ts`.
- The code stays in place, only hidden, so upstream updates merge cleanly.

### 3. garam-chai files as storage

- Today the playground stores projects in the browser (`services/storage/local-storage-service.ts`). Importing a file makes a browser copy that never saves back.
- The patch adds a **garam-chai storage mode**: projects are loaded from and saved to garam-chai through the bridge.
- The project list shows:
  - each open idea (`261224-malachite`, …), see `docs/naming.md`
  - today's Kanban board
  - the combined chart of all ideas
- Edits save straight back to the files, so `sync`, the daily board and the combined chart keep working.
- Where: `apps/playground/src/hooks/useProjectState.ts` and the storage service.

### 4. Copilot

- The playground's Copilot (`components/copilot/`, `hooks/useCopilot.ts`) uses an OpenAI-compatible provider with a configurable address, and localhost is allowed.
- It points at the garam-chai bridge (`server/copilot_bridge.py`, port from `BRIDGE_PORT`).
- To check: Copilot edits land in the files through the storage mode above.

## Bridge changes (garam-chai side)

The bridge serves both the Copilot and the plan files, so one local process does both:

- list projects (ideas, today's board, combined chart)
- load a project
- save a project (validated against the Jantt schema, written atomically)
- push changes to open pages when a file changes on disk (as `jantt open` does)
- CORS: allow the local playground address

## Order of work

1. **Trim:** the switch, three tabs, hide cloud.
2. **Connect files:** the bridge serves and saves plans; the playground lists ideas, today's board and the combined chart.
3. **Copilot check:** the playground's Copilot talks to the bridge, and its edits land in the files.
4. **Ore colours and stages:** together with the numbering work in `docs/naming.md`.

## Not decided yet

- How the bench (parked ideas and articles) uses the Notes tab.
- Command words (`WORD_DICT`), including one to start the interface.
