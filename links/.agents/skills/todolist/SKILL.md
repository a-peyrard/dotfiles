---
name: todolist
description: >-
  Create and keep current this session's TODO card: a short "where are we" file that agent-tower
  shows beside the session's leaf, so Augustin sees at a glance what the session is for, where
  it is (its items in a progress table) and what waits on him. Use when he types /todolist, asks
  for a TODO / todo list / "where are we" file, when a swarm brief or an orchestrator tells you
  to keep one, or when you start work that spans several turns or waits on him. Not for a pure
  Q&A session; not a plan, a log or a PARA Status block.
argument-hint: "[open | close | show]  (none: create it if missing, keep it current)"
---

# todolist — this session's TODO card

The card is a status Augustin reads at a glance after a context switch, in agent-tower, which
shows the whole card. It is the tower's handoff line for this session: there is no other note.
Keep it short and current. Plans, logs and evidence stay where they are (`NOTES.md`,
`evidence-*.md`, the PARA project). Decided with him on 2026-11-29: a card for every session
that works past one turn or waits on him; read in the tower, in nvim only when he asks; no done
items; the fixed head; found through `@todo`.

## 1. Find or create the file

1. Already have one (this conversation, the brief, or `tmux show -pqv -t "$TMUX_PANE" @todo`)?
   Use it. A worker spawned with `swarm-spawn --todo <path>` has `@todo` set already: write
   the card there.
2. Otherwise the path is `<work folder>/TODO-<session>.md`. `<session>` is this session's own
   name (`/rename`, `swarm-spawn --name`: a helper sharing its lead's window gets its own card,
   `TODO-wren-claude.md` beside `TODO-wren.md`), else the tmux window name; lowercased, spaces →
   `-` (`tmux display-message -t "$TMUX_PANE" -p '#W'`). `<work folder>` is the first that applies:
   - `$SWARM_DIR` (a swarm worker);
   - the folder the brief names;
   - the workstream folder (`~/workstreams/<task>/`);
   - the PARA project folder;
   - else `~/.cache/agent-sessions/todo/`.

   Never `/tmp`: it's cleaned nightly. Under `~/gdrive`, write it the gdrive way: compose it in
   a local file, copy it over, compare the two (global memory
   `reference_gdrive_stacked_mounts.md`).
3. Write it from the template (§ 3). Take the stamp from a fresh
   `env TZ=America/Los_Angeles date +'%H:%M PT %m-%d'`.
4. Register it, with an absolute path: `tmux set -p -t "$TMUX_PANE" @todo <absolute path>`. The
   tower finds the card through it first. After a resume in another pane, check it
   (`tmux show -pqv -t "$TMUX_PANE" @todo`) and set it again if it's empty.

## 2. In nvim, only when he asks

He reads cards in agent-tower; open one beside you only on request.
- `/todolist open`: `nvc <file>:1`. It reuses the nvim paired with this pane, or spawns one
  beside you that leaves the focus where it was; nvim rereads the card from disk every 2 s.
  Never close or reuse other panes in the window: they may be his shells.
- `/todolist show`: print the card in chat, no pane.
- `/todolist close`: `nvc quit` (this pane's nvim only); the file stays.

## 3. What goes in it (≤ 15 lines plus the table's rows, blank lines not counted; a board ≤ ~30)

```
# <short task name> — <workspace:window>

<1-2 sentences: what triggered this work and what "done" means> · <origin: post, task, SEV, diff>
Updated <HH:MM PT MM-DD> by <session>

**Now:** <what is running, or "nothing running">
**Next:** <the next step, and who takes it: you / me / <person>>
**Waiting on you:** <each decision or OK, with where to act> (or "nothing")
**Waiting on others:** <person: what, since when> (or leave the line out)

## Items
| Item | Progress | Win | Where we are |
|---|---|---|---|
| **1 <short name> (<ID>)** ← | ▓▓▓▓▓▓▓▓░░ 80% | 3 | <a few words> |
| 2 <short name> | ▓▓▓░░░░░░░ 30% | — | <a few words> |

Scale: <step 10%> → <step 30%> → … → <done 100%>

Refs:
- [<plan>](<path>): <a short sentence: what it is, why he'd open it>
- [<log>](<path>): <every step, timestamped>
```

Rules:
- **Blank lines between its blocks,** as in code (Augustin, 2026-11-30): title / description and
  stamp / Now, Next, Waiting / Items / Refs. Never one block of text. An older card without
  them gets them at its next rewrite; don't edit other sessions' cards just for this.
- **The head stands alone:** everything down to **Waiting on you** (about the first 10 lines)
  carries the card. Keep the labels `Now`, `Next` and `Waiting on you`, and the stamp line
  `Updated <HH:MM PT MM-DD> by <session>`, exactly: the tower reads them.
- **Items are a progress table** (Augustin, 12-03 on the lark and kestrel-fpf
  cards, "this is sweet like this"; the rule for every card since 12-04): one row per work item,
  so he sees at a glance how close each one is and which has a window.
  - **Order** (Augustin, 12-18): rows numbered in the order the work gets done, the current
    one first. Items the goal doesn't need (a guide, later work, a how-to) go in a second
    table: the first titled with the goal's path ("The POC, in the order we do it"), the
    second "Not needed for the POC". Rows that share one status are one row.
  - **Progress:** a 10-block bar (`▓` done, `░` left) and its %, read off a scale written once
    under the table (`Scale: analysed 10% → coded 20% → … → in review 80% → landed 100%`), so
    the % is reproducible, not a guess. One scale per kind of work (code: built → reviewed →
    measured; docs: started → drafted → reviewed → shared → agreed), so the bars don't all
    sit at "built 80%". Work with a rollout gets two bar columns, `Code` and
    `Deploy` (each with its own scale line): coded and deployed are different milestones.
  - **Win:** the window working on it, or `—`. **Where we are:** a few words.
  - **Narrow:** no other columns; details (drivers, scope) go in a short key under the table.
    Count characters, not bytes, for the 100 columns (`▓` is 3 bytes: `awk length` overcounts).
  - **The current item stands out:** its name in bold with `←` after it, `| **1 …** ← |`
    (Augustin, 12-02). The bold catches the eye; the arrow is the marker tools can key on.
  - Every numbered thing has a short name too ("2 cable lookup", not "change 2"). Finished
    items leave the table (Augustin, 11-29 and 12-11); a head bar or counter still counts
    them. A one-step card needs no table: one line under Items.
  - A step-by-step review with him keeps a checklist instead: one checkbox per step, `[x]` when
    he OKs it, `←` on the current one.
- **IDs beside names:** every diff and task carries its ID beside its short name ("2 cable
  lookup (D123456789)", "T123456789"), so he can click or copy it; a group lists each ID ("the 5
  parked diffs: D…, D…"). Keep lines ≤ 100 columns by shortening words, never by dropping an ID
  (Augustin, 12-02).
- **Refs, always the last block:** `Refs:`, then one line per document,
  `- [name](path): a short sentence saying what it is`: a bare list of links tells him nothing
  (Augustin, 12-04, the kestrel-fpf card). Paths relative to the card's folder (or absolute);
  a line over 100 characters puts its sentence on the next line, indented two spaces; check
  each path exists. In nvim, Enter or a double-click on a link opens it in the same window,
  Ctrl-o comes back to the card (nvim's config `b21e349`: an nvim started before it needs
  `nvc restart`).
- **Refs: only the documents of the work** (Augustin, 12-06: ~20 on the kestrel-fpf orchestrator's
  card, and a review session listing the personas file). A document makes the list when the work
  turns on it (the plan, its reports or findings, your log, the project note) and this session
  really wrote it or worked from it. Not the tools and references it used along the way (a skill,
  the personas, a memory, a doc read once), nor every file it touched. No fixed count: a session
  that worked from ten documents lists ten. Drop a line once the work has moved past it (a
  superseded handoff, a finished item's report). A board lists its own documents only: each worker's
  card holds the worker's.
- **Plain words:** no jargon he didn't use himself, no evidence, no tables but the progress
  table, no plan text; ≤ 100 columns.
- **An orchestrator's card is a board:** the cross-worker "Waiting on you" first, then the
  progress table of every item (Win: its worker's window), each worker's own card for details.

## 4. Keep it current

- Edit it in the same turn as every change of state (a step done, a new blocker, his decision, a
  diff's state), never later. Recompute **Now:** and **Next:** on every write, from the items
  below them: they drift when he works out of order.
- Before ending a turn in which the state changed, check that the stamp is this turn's.
- Live numbers carry their time: "84 stuck (05:30)".
- A worker's card is its report, and the tower shows it: it never messages its orchestrator that
  the card changed ("TODO updated" is not a message). Asked for a refresh, it rewrites the card
  and answers through the response file the ask names (Augustin, 12-12: 112 of 814 lead-started
  orchestrator turns were such notices).

## 5. Closing

When the work ends: **Now:** "done: <outcome>"; **Next:** "nothing" (or the follow-up and its
owner); a fresh stamp. Leave the file and its `@todo`.
