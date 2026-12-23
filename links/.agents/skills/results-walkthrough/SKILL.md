---
name: results-walkthrough
description: >-
  Present work an agent has done (an investigation, a set of checks, a gap analysis, a fix, a
  draft diff) to Augustin as a short interactive walkthrough: the problem and the goal, then one
  step per message with what was done, what was found and how sure it is, his follow-ups answered
  before moving on, the same "where we are" progress list every time, and one decision at a time.
  Use it whenever he asks to be walked through results or work done ("explain step by step",
  "walk me through what you did", "show me the results", "noob style", "where are we?",
  "next"), when handing back the results of autonomous work, or when presenting another
  session's findings to him. Not for decoding the jargon of a pasted text (noob) or for an
  end-of-session debrief (session-debrief).
---

# Results walkthrough

The goal is that Augustin understands what was done, why, and what came out of it, well enough to
decide and to explain it to someone else. He reads in a terminal, often between other windows,
and asks follow-ups when he wants depth: a short message he reads beats a complete one he skims.
`references/example.md` shows each message type from the session this skill came from.

## Before the first message

- **Have the evidence for every step:** the command or code read, its output, the verdict, and
  whether it is verified or inferred. Read the work's notes or results file if there is one;
  otherwise re-run the cheap checks, or say the claim was not re-checked. A walkthrough is only as
  good as this trail.
- **Re-check live state** (a diff's status, a task, a SEV) before stating it: notes go stale.
- **Build the step list** (4-7 steps): the chain of the system being explained (collect → detect
  → decide → repair → part) or the order of the work. Name the system each step touches. Keep
  this list, its names and its numbering for the whole walkthrough.
- **Write every step out now**, each in its final shape (§ One message per step): what was done,
  the findings with their evidence quoted (command or path, output), the code to open, the step's
  decision with its options. Every read and check happens here, not after his "next". A long
  walkthrough keeps them as files beside the work (`walkthrough/step-NN.md`). On "next", show the
  next step as written (open its code if it has some); new reads only for his questions, or when
  live state changed. Keep the TODO card's **Now:** on the current step. Augustin, 2026-12-03:
  steps gathered after each "next" took minutes; he left for other work and lost the thread.

## The frame (first message)

- The problem in one or two sentences, and the end goal: what "done" means.
- The progress list with every step pending.
- "Next: step 1. Ready?" (or start step 1 if he asked to go straight in).

## One message per step

```
**Where we are:**
1. ✅ <step 1 name> (<system>): <its question, a few words>
2. ⏭ **<step 2 name> (<system>):** <its question>
3. <step 3 name> (<system>): <its question>
...

**Step N/Y: <name> (<system>)**
- What it is: one line, plain words, terms defined on first use.
- What we did: each check with its tool, one line each.
- What we found: numbers and names, each marked verified, inferred, or not checked.
**Verdict:** one line, with ✅, ⚠️ or ❌.

Next: <the next step or the open follow-up>. Ready?
```

Every step message, and every follow-up answer within a step, opens with the full "Where we
are" list (below) and `N/Y` in the step's title (Y = the steps in the list). Augustin,
2026-11-29: he context-switches mid-walkthrough and wants to see, on every step, what came
before, where he is and what's left, each step with its question.

Stay on the step until he says "next". Results that need a table get a narrow one, with short
headers explained under it.

## "Where we are": always this list

Show it in the frame, whenever he asks where we are, and when resuming after a detour (a
follow-up thread, a side task, a break). Back after a break (his message comes long after
yours, or he asks "where were we?"), open with one line before it: **We were at:** step N/Y,
<name>; last decision: <it, or none yet>. Same steps, same names, same numbers each time:

```
**Where we are:**
1. ✅ Collect (the metrics agent)
2. ✅ Detect (the health check)
3. ✅ Decide (the event router), plus the side task: the change, now a draft diff
4. ⏭ **Repair (the repair service):** what each plan does vs the spec's ladder
5. Part (the inventory)
6. Wrap-up: the findings, then the message to the spec's owner
```

✅ done, ⏭ (bold) the current step with what is left in it, plain = not started. A side task
goes on the line of the step it came from, not as a new step. If a step must be added, add it to
the list and say so. He asked for this one format after getting a different shape each time he
asked "where were we?".

## Follow-ups

- Answer the question he asked, briefly. Check the code or data rather than guess, and label
  what is inferred.
- When a later check overturns something you said, say so plainly: what you said, what is true,
  how you found out. Fix the notes too.
- Side findings and questions for other people go into a file as they come up (for example
  `questions-for-<person>.md`), not into a growing list in chat.
- After a detour, show the progress list and say which step you are back on.

## Decisions

- One decision per message, explained first, with your recommendation as option (a); one line
  per option.
- Don't act on a decision before his answer, unless he already authorized it.

## Commands he runs

Only the group whose output you need next. Each command in its own code block, followed by its
one-line explanation; then the next command.

## Style

- Short bullets and sentences. No preamble, no recap he didn't ask for.
- Define a label the first time; no internal IDs (say what the thing is); introduce a person
  (name, role) the first time.
- End every message with the next step or the one question.

## Wrap-up (last step)

The findings as a short list (each verified or inferred), the open questions and who answers
them, and what's next. Update the project's status and notes before the session ends.
