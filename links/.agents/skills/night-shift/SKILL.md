---
name: night-shift
description: Keep working through the night on what this session has in progress, without stopping for Augustin unless something crucial needs him, then hand him a morning report to debrief. Use when he types /night-shift, or says he's going to bed and the session should keep going ("don't stop if you don't need me", "do as much as you can tonight", "we'll debrief tomorrow morning"). Not for launching a separate unattended session on another machine.
argument_hint: "[until HH:MM] [focus, in plain words]"
---

# night-shift — keep going overnight, debrief in the morning

Augustin goes to bed and wants this session to finish as much as it can of what's in progress,
on its own, and to tell him in the morning what it did (his words, 12-07: "don't stop if you
don't need me to solve something crucial, try to do as much as you can this night, and we will
debrief everything that you've done tomorrow morning").

Arguments: an end time (`until 07:30`; default 08:00 PT) and a focus ("finish the open
fixes"); without a focus, the work in progress on this session's TODO card.

## 1. Plan the night (before any work)

On this session's TODO card (the `todolist` skill: create it if there's none):
- **Now:** "night shift until 08:00 PT: <the first item>".
- **Items:** what you can finish without him, in the order you'll do it, from the card and the
  conversation. Nothing new he didn't ask for: an idea goes into the report as a proposal.
- **Waiting on you:** what only he can do (§ 2), each with where to act.
Say the plan in chat in a few lines (he may still be there), then start.

## 2. Work, and park what needs him

Take the items in order; keep the card current at each item boundary. Every usual rule holds
(tests before code, worktrees, one concern per commit, no `find`/`grep` over a virtual-filesystem checkout...).

**Park and move on, never wait for him**, when an item needs:
- a decision that's his (a design choice, a trade-off, scope);
- an outward action: a submit for review (even a draft), a post, comment, message or
  email, a task edit, anything another person sees;
- a deletion of his files, branches or clones; a change to rules, settings, permissions or
  the dotfiles' sync; anything in the global rules' ASK FIRST.
Write it under **Waiting on you** (one line: the ask and your recommendation), keep what you can
of the item (a branch, a draft, the analysis), and take the next item.

**Pings: as usual.** Leave quiet mode alone: he may still be working a while, and turn-end pings
help him then.

**Urgent ping only for what's crucial**, so he sees at once where to look in the morning:
`agent-urgent "<what, and where to look>"` (the `urgent-ping` skill). Crucial means:
- a blocker that stops the night's main work and only he can lift;
- a risk to production, data, or his machines (a disk filling, sessions about to be OOM-killed);
- something that can't wait for morning (a reservation expiring, a land failing).
One ping per issue, short; never for an ordinary parked item.

**Never sit idle.** A build, a test run or CI to wait for: run it in the background (or a
Monitor, or a scheduled wake-up) and keep going on something else, or let its notification wake
you. Don't end a turn "waiting for you" while an item you can do remains. Stamp status checks
with the Pacific time.

## 3. Past 70% context: a handoff and a successor

Read the status line's 🧠 (`tmux capture-pane -p -t "$TMUX_PANE" | grep -o '🧠 [0-9]*%'`) at
each item boundary; never guess it. Past 70%, at the next boundary (after a commit, between
items):
1. Write a handoff beside the card (`handoff-<date>-night-<session>.md`): where the night's work is,
   the items left in order, what's parked, and a kick-off prompt. The kick-off opens with "Follow
   the night-shift skill (/night-shift until <same end>)", names the handoff and the card, and names
   the morning report (§ 4) as its response file: swarm-spawn's preamble makes every worker answer
   one, and the report is what this one hands in (`swarm-respond <report>` when its night ends).
2. Start the successor in a window of its own, with the `swarm` skill's `swarm-spawn`: name
   `<this session's name>-2` (`-3` after that), the same working folder, the kick-off as its
   prompt file, `--window`, `--todo <the same card>`. A refused folder: `swarm-trust <dir>`,
   then spawn again. Check it booted (its pane shows it working on the prompt).
3. Put it on the card (**Now:** "handed to <name> (<window>) at HH:MM") and in the report, then
   stop: do nothing more in this session. He closes it in the morning.

## 4. Morning report

When the items are done, everything left needs him, or the end time comes:
- Write `report-<date>-overnight-<session>.md` in the work folder (the PARA project, the
  workstream, else beside the card; `<session>` as in `TODO-<session>.md`: workers sharing a
  swarm folder overwrote each other's report, 12-07): a TL;DR; **Done** (each item: commits,
  the tests' red then green, the evidence); **In progress** (where it stopped, the next
  step); **Waiting on you** (each a decision, with your recommendation); the urgent pings
  sent; what a successor took over.
- The card: **Now:** "night done: <outcome>" (or "handed to …"), **Next:** "you: the debrief",
  a fresh stamp, the report in its Refs. A PARA project's Status block too.
- End the turn with a short line: the report's path and the count (done, in progress, waiting).

When he comes back and asks for the debrief ("debrief", "good morning", "what did you do?"):
walk him through the report with the `results-walkthrough` skill.
