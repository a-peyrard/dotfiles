---
name: debate
description: Orchestrate a multi-round adversarial debate across tmux panes — reviewer sessions (personas; claude, muse or codex) critique and refine a plan through structured rounds while you defend and revise. Use when the user asks for a debate, a review by several personas, or /debate.
argument-hint: "[--rounds N] [--with a,b] [--runtime claude|muse|codex] [--server alias], or plain words"
---

Orchestrate a multi-round adversarial debate across tmux panes. Reviewer sessions critique and refine a plan through structured rounds while the master session (you) defends and revises.

## Arguments

Parse from $ARGUMENTS (the text after /debate; if your harness leaves it unexpanded, the user's message). Supports two formats:

**Structured:** `--rounds 2 --with grumpy,verifier [--runtime muse] [--server dev_b]`
**Natural language:** `"debate this plan with grumpy, justin, and augustin in 4 rounds"`

Examples:
- `/debate --rounds 2 --with grumpy,verifier`
- `/debate --with verifier`
- `/debate debate this with grumpy and ai-justin`
- `/debate 4 rounds with grumpy, ai-augustin, verifier`
- `/debate --with grumpy,verifier --runtime muse`
- `/debate debate this with grumpy and justin using muse agents`
- `/debate --with grumpy,ai-justin --runtime codex`
- `/debate --with grumpy,ai-justin --server dev_b`
- `/debate debate this with grumpy and verifier, reviewers on dev_b`

## Protocol

Follow these steps exactly. Use the Bash tool for all tmux operations.

### Step 1: Parse and Validate

1. Parse `$ARGUMENTS` to extract:
   - **Rounds**: look for `--rounds N`, or `N rounds`, or a number followed by "rounds". Default to 2.
   - **Personas**: look for `--with name1,name2`, or extract persona names mentioned in natural language. Match against available files in `~/.claude/personas/` (strip `ai-` prefix if needed, e.g., "justin" matches `ai-justin.md`).
   - **Runtime**: look for `--runtime <engine>`, or natural language like "using muse agents", "with codex reviewers", "muse debate". One of `claude` (default), `muse`, `codex`. This picks the harness each reviewer pane runs — it is independent of which personas are used.
   - **Server**: look for `--server <alias>`, or natural language like "reviewers on dev_b", "run them on dev_b". A `tmux-remote servers` alias; default: this host. See "Reviewers on another host" below.
2. For each persona name, read `~/.claude/personas/<name>.md` and parse the YAML frontmatter:
   - `type`: "persona" or "agent"
   - `agent`: (agents only) the `--agent` value
   - Body text below the frontmatter is the persona prompt (personas only)
3. If any persona file is missing, tell the user and list available personas from `ls ~/.claude/personas/`.

### Step 2: Setup

1. Generate a debate ID: `debate-$(date +%s)`
2. Create working directory: `mkdir -p ~/.cache/agent-sessions/swarm/<debate-id>`
3. Record the master pane ID: `$TMUX_PANE` (not `tmux display-message -p '#{pane_id}'`, which returns the pane the user is looking at)
4. Choose a short topic name based on what you've been discussing (e.g., "migration-plan", "cache-redesign")

### Step 3: Write the Plan

Based on the conversation so far, write a clear, structured summary of the plan to `~/.cache/agent-sessions/swarm/<debate-id>/plan-v1.md`. This is what reviewers will critique. Include enough context for an independent reviewer to understand the plan without prior conversation.

Every round prompt carries the plan's text inline (`[contents of …]` below), never a path to it: a reviewer on another host can't read this host's `/tmp`. The same goes for anything else a prompt points to under `/tmp`.

### Step 4: Spawn Reviewer Panes with Initial Prompt

For Round 1, pass the initial prompt directly to the agent as a CLI argument via `swarm-spawn --prompt-file` — no need to wait for session initialization or use tmux send-keys.

First, construct the Round 1 prompt for each reviewer and write it to `~/.cache/agent-sessions/swarm/<debate-id>/prompt-round-1-<persona>.txt`.

**Round 1 prompt (persona type):**
```
# Debate Review — Round 1

## Your Persona
[body from persona .md file]

## Protocol
You are participating in a structured debate review. Review the plan below through your persona's lens. Be specific: what would you change, what concerns do you have, what works well.

IMPORTANT: You have a TIME LIMIT of 3 minutes to complete your review and save the file. Be concise and focused — prioritize your top concerns. The orchestrator will time out after 3.5 minutes.

At the END of your review, include a verdict line in this exact format:
VERDICT: <COLOR>
Where <COLOR> is one of:
- GREEN — I approve this plan as-is, no changes needed
- YELLOW — minor concerns, close to approval
- ORANGE — significant concerns that need addressing
- RED — major issues, substantial rework needed

CRITICAL: When you finish your review, you MUST save your COMPLETE response (including the VERDICT line) to this exact path using the Write tool:
~/.cache/agent-sessions/swarm/<debate-id>/round-1-<persona-name>.md

Then run this command: swarm-respond ~/.cache/agent-sessions/swarm/<debate-id>/round-1-<persona-name>.md

Do NOT skip the Write or swarm-respond steps. The orchestrator is waiting for this file.

## The Plan
[contents of ~/.cache/agent-sessions/swarm/<debate-id>/plan-v1.md]
```

**Round 1 prompt (agent type):** Same but without "Your Persona" section.

Then spawn all reviewers using `swarm-spawn` (WITHOUT `--wait-boot` — spawn all in parallel first):

```bash
# runtime: claude (default) | muse | codex; server: an alias, or empty for this host — from Step 1
runtime="<runtime>"
server="<alias>"

# codex stops at boot in a folder it doesn't trust yet ("Trust this folder?"): trust the
# reviewers' folder first, on the host they run on. Codex reviewers on the Mac (--server mac):
# nothing reaches the Mac, so its ~/workstreams (where they start) must already be trusted
# there (swarm-trust --runtime codex ~/workstreams, run on the Mac): skip this for the laptop.
laptop=$(. "$HOME/.local/bin/agent-hooks-lib" && agent_servers --laptop)
if [ "$runtime" = codex ] && [ "$server" != "$laptop" ]; then
    trust=(swarm-trust --runtime codex "$HOME/gdrive")
    if [ -n "$server" ]; then tmux-remote exec "$server" "${trust[*]}"; else "${trust[@]}"; fi
fi

# Phase 1: Spawn all reviewers (fast, all boot in parallel)
for persona in <persona1> <persona2> ...; do
    args=(--id "<debate-id>" --name "$persona" --cwd "$HOME/gdrive" --quiet --prompt-file "~/.cache/agent-sessions/swarm/<debate-id>/prompt-round-1-${persona}.txt")
    [ "$runtime" != "claude" ] && args+=(--runtime "$runtime")
    [ -n "$server" ] && args+=(--server "$server")   # reviewers on another host
    # --agent is claude-only: muse's --agents wants a JSON overlay, not a name; codex has none.
    # Agent-type personas therefore require the claude runtime — see the runtime
    # notes below.
    [ "$type" = "agent" ] && [ "$runtime" = "claude" ] && args+=(--agent "$agent_name")
    pane_id=$(swarm-spawn "${args[@]}")
    echo "  $persona → $pane_id"
done

# Phase 2: Wait for all to finish booting (handshake) — every runtime.
# swarm-wait-boot waits for the reviewer pane's agent-state to show a Stop after
# the spawn (exit 0), or returns at once if the reviewer died (exit 1, reason
# printed); exit 2 = timed out.
for persona in <persona1> <persona2> ...; do
    swarm-wait-boot --id "<debate-id>" --name "$persona"
done
```

**IMPORTANT:** Do NOT use `--wait-boot` when spawning multiple sessions — it blocks, making spawns sequential. Spawn all first (parallel boot), then `swarm-wait-boot` for each.

### Runtime notes (`--runtime`)

| Runtime | Boot handshake | Agent-type personas | Notes |
|---|---|---|---|
| `claude` (default) | ✅ `swarm-wait-boot` | ✅ `--agent` | Full support |
| `muse` | ✅ `swarm-wait-boot` | ❌ | Always runs `--yolo` |
| `codex` | ✅ `swarm-wait-boot` | ❌ | Its launcher's default permissions; `~/gdrive` trusted first (`swarm-trust --runtime codex`); its hooks trusted by the user (`/hooks`); on the Mac too (`--server mac`), its `~/workstreams` and hooks trusted there first |

- **Persona-type personas work on every runtime** — the persona is just prompt text embedded in the round prompt, so nothing is runtime-specific.
- **Agent-type personas are claude-only.** If the user asks for an agent-type persona with `--runtime muse` or `--runtime codex`, say so and offer either the claude runtime or a persona-type substitute — do not silently drop the `--agent`.
- A reviewer that dies at startup (any runtime) leaves `~/.cache/agent-sessions/swarm/<debate-id>/error-<persona>.md` with its exit code and the last lines of its pane. `debate-round` shows it as `DEAD` with that reason.
- A codex reviewer that stops at boot fails the same way, the fix in its reason: "Trust this folder?" (run the `swarm-trust` above) or "Hooks need review" (codex's hooks changed: trusting them is the user's, `codex` then `/hooks`, and the trust records sync with `~/.codex`; tell the user, or offer the claude runtime).
- A reviewer still silent at the timeout gets one `swarm-nudge` from `debate-round`: it presses Enter if the prompt sits unsent in the composer (`[Pasted …]`), otherwise it re-sends the save + `swarm-respond` instruction. Don't write your own nudge; for a one-off, run `swarm-nudge --id <debate-id> --name <persona> --file ~/.cache/agent-sessions/swarm/<debate-id>/round-<N>-<persona>.md`.

### Reviewers on another host (`--server`)

`swarm-spawn --server <alias>` runs a reviewer on another devserver; the rest of the protocol is unchanged.

- **Before spawning:** `tmux-remote health` must show the host `ok`. If it is DOWN, stop and ask the user to press `prefix C`.
- **Where they run:** each reviewer is a new background window in that host's main workspace (its tmux session `main`), not a pane next to yours. In a directory the host doesn't trust yet, a claude reviewer blocks on the trust dialog: accept it once with `tmux-remote --server <alias> send-keys -t <pane> Enter` (`swarm-spawn` prints the pane). A second devserver showed no dialog for a synced folder as `--cwd` (2026-10-07).
- **Prompts:** inline everything (Step 3). The save path `~/.cache/agent-sessions/swarm/<debate-id>/round-<N>-<persona>.md` is on the reviewer's host: its `swarm-spawn` made that dir there.
- **Answers come back through `swarm-respond`:** the reviewer writes its round file on its host; when it runs `swarm-respond`, `debate-round` brings that file here under the same name (through `swarm-wait`), then tallies it as a local one. A reviewer that writes the file but skips `swarm-respond` isn't seen until the nudge reminds it. Keep the `swarm-respond` line in every prompt.
- **Round 2+:** `debate-round` sends through `swarm-send`, which reaches a remote pane the same way.
- **Closing:** `swarm-close --id <debate-id> --kill` closes every reviewer on every host; add `--cleanup` to remove the swarm dir here and there (it refuses, naming them, while one is alive or a host doesn't answer).
- **Reviewers on the Mac** (`--server mac`, from a devserver; any runtime, codex once its hooks and `~/workstreams` are trusted on the Mac): the same protocol through the Mac's inbox. Each spawn waits for the Mac's next check (~10 s while its tab is open) and opens the reviewer in the Mac's main workspace (in its trusted `~/workstreams`; a devserver `--cwd` is refused); rounds 2+ are queued for it, and its round file comes back when it runs `swarm-respond`. It's DEAD only once the Mac reports its paste failed or its pane gone; `swarm-close` closes it through the Mac (and `--cleanup` waits for the Mac's confirmation).

### Step 5: Wait for Responses

Wait for all reviewers at once with `debate-round`. Round 1 sends nothing (the prompt went out at spawn): it waits for every `round-1-<persona>.md` in parallel, nudges each reviewer still silent at the timeout once, waits a grace period, and prints the verdict table:

```bash
debate-round "<debate-id>" 1 --timeout 300 --grace 120
# ai-justin YELLOW
# grumpy ORANGE
# verifier TIMEOUT
```

Rows are `<persona> <GREEN|YELLOW|ORANGE|RED|NONE>`, or `TIMEOUT`, `DEAD` (its reason is printed below the table) or `UNSENT`. Exit `0` when everyone answered, `2` otherwise. For a TIMEOUT, warn the user and offer to wait longer (`debate-round "<debate-id>" 1 --timeout 180 <persona>` waits for that one again) or skip. Verifier consistently takes 3-5 minutes because it really verifies code, so don't lower `--timeout` for it.

Don't loop `swarm-wait` per reviewer: the timeouts add up in series. `debate-round` can run for `--timeout` + `--grace` seconds (7 min by default): give the Bash call a longer timeout (e.g. 480000 ms), or run it in the background and read its output when it finishes.

### Step 6: Read Responses, Summarize, and Display Convergence Matrix

After each round:

1. Verdicts: the `debate-round` table. To re-read them later: `debate-verdicts <debate-id> 1` (`round-1` works too) — outputs `<persona> <COLOR>` per line. It exits 1 with a message when the debate dir or the round's files are missing; a listed persona without a file prints `TIMEOUT`.
2. Present a **concise one-line summary** per reviewer in your conversation response — NOT the full text:

```
**AI-Justin (YELLOW):** Drop read-as-arrive, fix Enter key, add rollout criteria.
**Grumpy (ORANGE):** the table's schema missing, no line-splitting, cursor type inconsistent.
```

Rules for summaries:
- Extract only concerns that would change the plan. Drop stylistic/editorial feedback.
- One line per reviewer: persona name, verdict, key actionable points.
- Full text stays in the file — the user can read it in the reviewer pane or via `nvc`.

3. Display the convergence matrix as a **markdown emoji table in your conversation response**. Do NOT use Bash or ANSI escape codes — those get collapsed by Claude Code's TUI.

```
### Convergence Matrix

|              | R1  | R2  | R3  |
|--------------|-----|-----|-----|
| AI-Justin    | 🟡  | 🟢  | 🟢 (skip) |
| AI-Augustin  | 🟠  | 🟢  | 🟢 (skip) |
| Grumpy       | 🔴  | 🟡  | 🟢  |
```

Matrix rules:
- Columns added dynamically per round
- Emoji: 🟢 GREEN, 🟡 YELLOW, 🟠 ORANGE, 🔴 RED, ⏱️ TIMEOUT
- Skipped reviewers (GREEN in previous round): show `🟢 (skip)`

### Step 7: Early Stopping Check

After displaying the convergence matrix, check if ALL reviewers are GREEN for the current round. If so:

1. Announce: "All reviewers approve — stopping early after round N (of M requested)."
2. Skip remaining rounds and go directly to Step 10 (Final Summary).

If not all green but some are, continue to the next round.

### Step 8: Master Revises (You)

After presenting all critiques and the matrix:
- Address each reviewer's concerns
- Defend decisions you disagree with, explaining why
- Incorporate valid feedback into the plan
- Write the revised plan to `~/.cache/agent-sessions/swarm/<debate-id>/plan-v{N+1}.md`

### Step 9: Subsequent Rounds (2 to N)

For each remaining round:

#### 9a. Construct the Round N Prompt

```
# Debate Review — Round <N>

## What Changed
The plan author revised the plan based on all feedback from round <N-1>.

### Author's Revised Plan and Response
[master's response to THIS reviewer's specific critique + brief summary of changes]

### What Other Reviewers Said (Round <N-1>)
[2-3 bullet summary per other reviewer — key points only, not full text]

## Revised Plan
[contents of plan-v<N>.md]

## Your Task
Review the revised plan. Have your previous concerns been addressed? Any new issues?

IMPORTANT: You have a TIME LIMIT of 3 minutes. Be concise — focus on whether your concerns were addressed.
```

Write it to `~/.cache/agent-sessions/swarm/<debate-id>/prompt-round-<N>-<persona>.txt` (with the Write tool). Don't add the verdict/save/`swarm-respond` lines: `debate-round` appends them with the right path and id. If one text fits every reviewer, write a single `prompt-round-<N>.txt` instead; `{persona}` in it is replaced per reviewer.

#### 9b. Send, Wait and Tally with debate-round

```bash
debate-round "<debate-id>" <N> --timeout 300 --grace 120
```

It sends round N only to the reviewers who were not GREEN in round N-1 (GREEN reviewers have approved), through `swarm-send`, which verifies each submit. Then it waits in parallel, nudges the silent ones once and prints the table, as in Step 5. If the revision is substantial (>50% of the plan changed), re-engage everyone by naming them: `debate-round "<debate-id>" <N> <persona1> <persona2> ...`.

An `UNSENT` row means `swarm-send` failed for that reviewer: it stalled (exit 3), or the reviewer shows a permission/question dialog (exit 4, nothing was pasted). Capture its pane and tell the user.

#### 9c. Read, Display Matrix, Check Early Stop, Revise

Same as Steps 6-8. Write revised plan to `plan-v{N+1}.md`. No cleanup between rounds: `debate-round` clears the previous files.

### Step 10: Write Final Plan

Write the final revised plan to `~/.cache/agent-sessions/swarm/<debate-id>/plan-v<last>.md` (sequential numbering — e.g., `plan-v3.md` after 2 rounds of revision). This must be a complete, standalone document — not a delta.

**Always include a `## TL;DR — What the debate changed` section at the top** (right after the title). This is a bullet list of every change the debate introduced — concise, scannable, no context needed. The user already knows the plan; they want to see what's different. Example:

```
## TL;DR — What the debate changed
- Added short-term relief section for rate limiting
- The client library simplified: skip dual-call, just migrate consumers
- The old parser explicitly frozen until the new API validates
- Shadow at 1-5%, not 100%
- Ramp slowed to 3 days/phase with go/no-go criteria
```

### Step 11: Final Summary

After all rounds are complete (or early stop):

1. Write `debate-summary.md` to `~/.cache/agent-sessions/swarm/<debate-id>/` containing:
   - Final convergence matrix (text version)
   - Key changes from v1 (table format)
   - Resolved disagreements (checklist)
   - Accepted tradeoffs
2. Display the final convergence matrix as a markdown emoji table in your conversation response
3. **Close reviewer panes FIRST** (unless `--keep` flag was passed) — this must happen before opening nvim so the pane split is clean (equal halves). It closes reviewers on another host too:
   ```bash
   swarm-close --id "<debate-id>" --kill
   ```
4. **Then** offer to open both files in the user's nvim, and run `nvc` only if they say yes (global rules, `~/.agents/AGENTS.md`: don't open nvim unless the user explicitly asks; 2026-10-13 debate skipped this step for that reason):
   ```bash
   nvc ~/.cache/agent-sessions/swarm/<debate-id>/debate-summary.md
   nvc ~/.cache/agent-sessions/swarm/<debate-id>/plan-v<last>.md
   ```
5. Present a concise summary in conversation — include the numbered list of changes so the user can cherry-pick
6. **Do NOT update the original project document.** The debated plan stays in `~/.cache/agent-sessions/swarm/<debate-id>/`. Ask the user what to accept:
   - "Accept all" → copy the final plan to the project doc
   - "Accept 1, 3, 5 but not 2, 4" → apply only the selected changes
   - "Let me review first" → wait
   The debate produces recommendations. The user decides what ships. All-GREEN convergence is NOT automatic approval.

### Step 12: Point-by-Point Review (Optional)

After presenting the summary, ask the user: **"Want to review the changes point by point?"**

If yes, walk through each change from the TL;DR list one at a time. For each change:

1. **State the change** — what was added/removed/modified
2. **Motivation** — what problem it solves, with a concrete example of what would break without it
3. **Who pushed for it** — which persona(s) raised the concern, in which round
4. **Opposition** — if any persona argued against it, summarize their counterargument and how it was resolved
5. **Impact** — what this means for implementation (new file, modified file, new convention, etc.)

Then ask: **"Accept, skip, or modify?"**
- **Accept** — change stays in the final plan
- **Skip** — change removed from the final plan
- **Modify** — user describes what they want different, master adjusts

After going through all points, write the cherry-picked final plan (only accepted changes) to `~/.cache/agent-sessions/swarm/<debate-id>/plan-v<last>-accepted.md` and copy to the project docs.

If the user says "accept all" at any point during the review, stop iterating and accept remaining changes.

## Rules

- When the plan cites code, add to every prompt: "verify the code on the main branch, not a local checkout that may be stale", followed by the site's own way to read it, if it has one: `bash -c '. ~/.local/bin/agent-site-lib 2>/dev/null && site_code_check_hint'` (nothing printed: none). On 2026-10-13 the Verifier read a stale checkout and reported 4 paths where the main branch had 5. Re-check a reviewer's code claim on the main branch before relaying it.
- Always re-select the master pane after tmux operations: `tmux select-pane -t <master-pane-id>`
- The master pane must stay in position 0 (top-left) after tiling
- Timeout: `debate-round --timeout 300` per round (all reviewers in parallel), then one nudge and `--grace 120` — if still missing, warn the user and offer to wait or skip
- `debate-round` checks reviewer panes before sending and reports dead ones as `DEAD` with their reason
- Keep the plan summary factual and structured — reviewers need concrete details to critique
- When revising, be specific about what changed and why
- Use atomic file writes where possible: write to `.tmp`, then `mv` to final path
- Between rounds, summarize prior critiques rather than including full text (context management)
- Each reviewer should see: revised plan + master's targeted response to THEIR critique + brief summary of other reviewers' key points
- Early stop: if all reviewers are GREEN after any round, stop the debate immediately
- All reviewer prompts MUST include `swarm-respond` instructions — this is how the master gets notified
