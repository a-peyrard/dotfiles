---
name: session-refresh
description: >-
  Only when the user asks for it (/session-refresh, or names this skill): refresh this session:
  write its handoff and kick-off, run the session-debrief, then restart it fresh in the same pane
  (/clear, the kick-off pasted; window, @todo card and nvim kept) or in a successor window.
argument-hint: "[in a new window] [then <the first step>]"
disable-model-invocation: true
---

# session-refresh — handoff, debrief, then a fresh session

Augustin's routine, automated (12-11: "I always do the same thing, ask for a handoff, then
trigger the session debrief, and finally either close the session, open a new one, or do clear,
and finally copy the prompt"). This skill does it in one turn; `agent-refresh`, its last call,
restarts the session once the turn ends. Usage and limits: `agent-refresh --help`.

## 0. Before anything

- Words after `/session-refresh`: "in a new window" (or "successor", "new session") means
  `--window` in step 4; the rest is the first step the kick-off gives the fresh session.
- **Not now** (say so in one line and stop) while something of yours would land in a session
  that doesn't know it: a worker you spawned that is still live (collect its answer, then
  `swarm-close` it), a background shell or watch you started (wait for it or stop it), a question
  to him still open.

## 1. The handoff

- **Where:** the folder of this pane's card (`tmux show -pqv -t "$TMUX_PANE" @todo`), else the
  PARA project this session works in, else `~/.cache/agent-sessions/handoffs/`. Name:
  `handoff-<YYYY-MM-DD>-<session>.md` (`<session>` as the todolist skill names cards). Under
  `~/gdrive`: compose it locally, copy it, compare the two (global memory
  `reference_gdrive_stacked_mounts.md`).
- **What (≤ 60 lines, ≤ 100 columns):** a TL;DR (where the work stands, two lines); the items
  left, in order, each with its state and next step; what waits on him; the live state worth
  knowing (branches, worktrees, workers, deploys) and how to check each; the traps met; Refs.
- **Then:** the card's **Now:** "refreshing: handoff written, debrief, then a fresh session" with
  a fresh stamp; a PARA project's Status block points its "Start here" at the handoff.

## 2. The kick-off

`kickoff-<session>.md` beside the handoff, ≤ 15 lines, pasted as the fresh session's first
message:

```
You are <session> (<workspace:window>), restarted fresh by Augustin's session refresh
(agent-refresh) at <HH:MM PT>: the restart was his tooling's, not an interruption.
Read <handoff path>, then your card <card path> (this pane's @todo).
<the skill to follow, if the session ran one: "Follow the night-shift skill (...)">
Before acting, check what may have been in flight (the handoff's live state: a message half
sent, a build, a worker's answer).
Then continue without asking: <the first step>.
```

A swarm worker's kick-off also names its response file and `swarm-respond` (the fresh session
keeps `SWARM_ID` and `SWARM_NAME`, not the protocol it was told).

## 3. The debrief

Read `~/.agents/skills/session-debrief/SKILL.md` and follow it in full (none on this host: skip
this step): it is user-only for the Skill tool, and `/session-refresh` is his ask for it. Then
append its Changelog to the handoff under `## Debrief (<HH:MM PT>)`, so it survives the clear.

If the debrief needs his answer before the restart (a question, a change to confirm): stop
here, say what waits; run step 4 in the turn after his answer.

## 4. The restart

The turn's last tool call:
- same pane (the default): `agent-refresh --prompt <kick-off>`
- successor window: `agent-refresh --prompt <kick-off> --window` (its name: yours with `-2`;
  `--name` to choose)

Exit 3: do what it says (a background shell to stop or wait for, a refresh already pending), then
run it again. Exit 1: fix the kick-off (missing, empty, over an hour old) or the pane. Exit 0:
end the turn with one line, "Refreshing: a fresh session starts on <kick-off> once this turn
ends (log: <log>)", and nothing after it: the helper waits for the turn to end.

## What to know

- Same pane keeps the pane, window, `@todo`, nvc's pairing, the swarm tag and the name; the old
  conversation stays on disk (`/resume`). claude restarts with `/clear`, codex with `/new`, muse
  with `/clear`; codex and muse get their name back (`swarm-name`) before the kick-off.
- `--window` leaves this session running: he closes it; the card moves to the successor.
- The helper gives up, typing nothing more, when he types in the composer for 90 s, a dialog
  opens, or the restart doesn't take; tmux shows it, the log says why, and the kick-off's copy
  sits beside the log (`~/.cache/agent-sessions/refresh/`) for him to paste.
- A 🧠 on a window's status-bar label means an agent there passed 60% of its context: his cue
  for a refresh, nothing a session acts on or mentions.
- Context is his to track: never run this skill on your own (memory
  `feedback_compaction_only_above_90.md`).
