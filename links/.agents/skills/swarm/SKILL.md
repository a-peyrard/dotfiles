---
name: swarm
description: Inter-session communication — delegate tasks to new sessions or ask existing sessions for help, on this devserver or another (tmux; claude, muse or codex). Use when the user asks to ask another session, delegate to a new session, send to window N, or talk between agent sessions.
argument-hint: <what to ask or delegate, in plain words>
---

Inter-session communication — delegate tasks to new sessions or ask existing sessions for help.

## Arguments

Parse from $ARGUMENTS (the text after /swarm; if your harness leaves it unexpanded, the user's message). Supports natural language:

**Examples:**
- `/swarm delegate investigating GPU errors on host xyz to a new session`
- `/swarm ask window 5 what command we need for the heron migration`
- `/swarm ask the nvc session to fix the highlight issue`
- `/swarm delegate this test failure to another session`
- `/swarm delegate the build to a session on myserver` — spawn on a **remote devserver**
- `/swarm status` — show active swarms
- `/swarm status --all` — sessions across all devservers

## Cross-Devserver Concept

Sessions can live on **other devservers**, not just this host. All cross-server
access goes through `tmux-remote` (the SSH-transport wrapper) — never call raw
`ssh`. Servers are addressed by **alias** (`dev_b`, `myserver`, …) from the server
registry, `tmux-remote servers` (`~/.config/agent-sessions/servers.toml`;
`$TMUX_REMOTE_SERVERS`, if set, replaces it); the local host is `local`. The Mac (the file's laptop entry) is never reached
over ssh: it reaches the devservers through its `devs` tabs' tunnels, and a devserver asks a Mac
session through a queue the Mac picks up every ~10 s (see "Ask existing", Mac pane).

- **Liveness first**: cross-server needs a live ControlMaster. Before any remote
  op, check `tmux-remote health`. Masters normally reopen themselves (the status
  bar reconnects within ~2 min, and on every tmux attach). If the target server is
  still `DOWN`, **stop and ask the user to press `prefix C`** (a popup that
  reconnects). An agent session can't create the master, only reuse it:
  `tmux-remote connect` refuses inside one.
- **Tooling on other hosts**: `tmux-remote health` also shows each host's tooling
  stamp (`· tooling <rev>`). If a remote is behind or `unstamped`, the user can
  ship it with `agent-sync <alias>`.
- **Discovery**: `swarm-sessions --all` lists sessions on every server
  (`[alias]`-prefixed; `[alias unreachable]` if a master is down).
- **panes.txt is 3-field** `name:server:pane` — `swarm-wait`/`swarm-send`/
  `swarm-close` auto-route to the right host. Cross-server `swarm-wait` is
  poll-based (~3s latency vs instant locally) — expected, not a bug. It brings
  the answer back here: `response-<name>.md`, and the file the worker handed to
  `swarm-respond`, under that file's name. A server naming this host (`local`, or its alias)
  is a local worker in every tool (agent-hooks-lib's `swarm_panes`); `swarm-spawn --server
  <this host>` records `local`.
- **A worker's pane carries a tag**, `@swarm_worker <id>/<name>` (swarm-spawn sets it, since
  2026-11-29). swarm-close, `swarm-send --name`, swarm-nudge, swarm-list and debate-round act on
  a pane only while it has the tag: after a tmux restart panes.txt's numbers name other panes,
  which count as the worker gone (nothing typed or killed; swarm-send exits 2). agent-thaw
  re-tags the workers it resumes and rewrites their panes.txt lines. An existing session you
  ask has no tag, so swarm-close never touches it.
- **A dead worker comes back with `swarm-resume --id <id> --name <name>`** (OOM-killed, closed,
  a tmux restart): its launcher's environment and flags, its conversation resumed (the session
  `swarm-close` recorded, else the one its last turn end recorded, else the last snapshot's, or
  `--session <id>`), its tag and panes.txt line, back in the window it was in while that window is
  there (else beside a live worker of its swarm, else a new window; `--workspace` forces one). A live one only with `--restart`, which closes it first (its
  background jobs end). `swarm-send` to a closed or dead worker exits 2 and names this command.
- **A session started by hand in a worker's place** (not by `swarm-resume`): make it the worker
  with `swarm-attach --id <id> --name <name> --pane <pane>` (its panes.txt line, its tag; refused
  while the old worker still runs). It has no SWARM_* env: it hands answers in with
  `swarm-respond --id <id> --name <name> <file>`.
- **Close idle workers, resume them on a follow-up** (Augustin, 2026-11-30: each idle claude
  worker holds ~2 GB and a pane): once a worker's final answer is in and you don't send it more
  right away, `swarm-close --id <id> --name <name>` (no `--cleanup`): its folder and its session
  stay, and `swarm-resume` brings it back with its whole conversation when a follow-up comes.
  `--cleanup` only when the work is finished for good (its diff landed, the question closed);
  agent-freeze removes a folder with no worker alive after 14 days unwritten anyway. Results
  worth keeping go to the project, not the swarm folder. Not a worker mid-turn or running a
  background job (it ends with it).
- **Rounds** (since 2026-11-29): `swarm-send` waits while the target's composer holds text
  (someone typing), up to `SWARM_SEND_HOLD` s (90), then exits 5; a new round moves the last
  answer aside as `response-<name>-r<N>.md`; `swarm-wait` returns an answer once `swarm-respond`
  signals it (or the worker stops working), never a file half written; `swarm-respond` prints
  one line saying what it sent. A muse or codex worker that never gets its prompt, or stops at a
  boot dialog, fails fast: `swarm-wait` exits 1 with the reason.
- **Existing/manual remote sessions** (not in any panes.txt) are reachable by
  address: `swarm-send … --pane <alias>:<pane>` (or `--pane <pane> --server
  <alias>`). A remote pane behaves exactly like a local one — same flags, same
  result — because `agent-inject` forwards over `tmux-remote`. No registry entry
  needed.
- **Folder trust, on the host that runs the worker**: claude and codex each ask to
  trust a folder they don't know (claude per folder, a trusted parent covering its
  subfolders). `swarm-spawn` refuses a claude worker in an untrusted folder (exit 1,
  with the fix); a codex worker fails fast. Trust the folder there first:
  `swarm-trust <dir>` (claude) or `swarm-trust --runtime codex <dir>`
  (`tmux-remote exec <alias> "swarm-trust <dir>"` on another host), or spawn with
  `--yolo`. Never answer claude's dialog with Enter: its first choice is "No, exit".
- Everything else (follow-ups, `swarm-respond`, cleanup) is identical to local —
  the server field in panes.txt is what makes it transparent.

## Protocol

**The swarm's folder** is `~/.cache/agent-sessions/swarm/<id>/` on each host (since 2026-11-18;
`/tmp`'s daily cleanup deleted a swarm's files once 4 days old). Write paths in prompts as
`~/.cache/...`, not the absolute path: the Mac's home isn't a devserver's. A spawned worker has
its folder as `$SWARM_DIR`. A swarm begun under `/tmp/swarm/<id>/` keeps that folder until it
ends; the tools find either.

**Workspaces** (a *workspace* is a tmux session; a *session*, here and when the user says it,
is an agent session): a host may have several, a `heron` one beside the main one. Pane ids are
unique across workspaces, so every tool here works from and to any of them. Each host's main
workspace is named `main`: workers spawned with `--server` (or `--main-session`) open there,
whatever workspace the user views. To put a worker in another workspace, name it:
`swarm-spawn --workspace heron …` here, `swarm-spawn --server dev_b --workspace heron …` on
another host (made if it isn't there; not for the Mac yet). Window labels then carry the
workspace (`heron:3`).

### Step 1: Parse Intent

Determine the operation from `$ARGUMENTS`:

1. **Delegate** ("delegate X to a new session", "spawn a session for X"): Create a new session with a task.
2. **Ask existing** ("ask window N", "ask the X session"): Send a question to an existing session.
3. **Status** ("status", "list"): Show active swarms.
4. **Tell** (an ack, a report, an FYI for another session, no answer file): Step 5b.

### Step 2: Status (if requested)

```bash
swarm-list -v
```

For cross-server status (`status --all`, or when the user mentions other
devservers), also show server liveness and remote sessions:

```bash
tmux-remote health        # which servers are reachable
swarm-sessions --all      # sessions across all servers, [alias]-prefixed
```

Show the output and stop.

### Step 3: Delegate to New Session

1. Generate a swarm ID: `swarm-$(date +%s)`, and **name the worker** (`<name>` below; never the
   generic `delegate`: the user sees the name on the worker's window and session title, and
   several `delegate` windows can't be told apart):
   - **A worker that reports back to this session:** this session's window name, then the task:
     `heron-fix-batch`, `ibis-psu-audit`. The window name:
     `tmux display-message -t "$TMUX_PANE" -p '#W'`, lowercased, spaces turned into `-`.
   - **An independent session the user will take over:** a short name for the work alone:
     `devbridge-logs`, `pico8-muse`.
   - Lowercase letters, digits and `-` only (the name goes into file names and shell commands),
     about 24 characters at most, unique within the swarm.
2. Write the task prompt to `~/.cache/agent-sessions/swarm/<id>/prompt-<name>.md`. The prompt must include:
   - Context: what the user asked, relevant background from this conversation
   - The task to accomplish
   - Response instructions: "When done, write your complete response to `~/.cache/agent-sessions/swarm/<id>/response-<name>.md` and then run `swarm-respond ~/.cache/agent-sessions/swarm/<id>/response-<name>.md`"
3. Spawn the session (defaults to a Claude Code worker):
   ```bash
   swarm-spawn --id <id> --name <name> --prompt-file ~/.cache/agent-sessions/swarm/<id>/prompt-<name>.md
   ```
   **Engine:** add `--runtime muse` or `--runtime codex` to spawn a **Muse** or
   **Codex** worker instead of Claude (default is `claude`; those are the three
   runtimes). Muse always runs `--yolo`; codex runs with its launcher's default
   permissions (full access, its approvals auto-reviewed): add `--yolo` only when
   the user asks for it. swarm-spawn names either (`/name`, `/rename`) and then
   submits the prompt. `--agent` is claude-only. Everything downstream —
   `swarm-wait`, `swarm-respond`, follow-ups, cleanup — is identical for every
   engine.
   ```bash
   swarm-spawn --runtime muse --id <id> --name <name> \
       --prompt-file ~/.cache/agent-sessions/swarm/<id>/prompt-<name>.md
   ```
   **Codex stops at boot** in two cases, and the worker then fails fast
   (`swarm-wait` / `swarm-wait-boot` exit 1, the fix in the error; `swarm-close`
   it):
   - a folder codex doesn't trust yet ("Trust this folder?"): trust the worker's
     folder first, `swarm-trust --runtime codex <dir>` (the `--cwd` you pass, else
     this pane's folder; on another host, run it there);
   - its hooks waiting for review ("Hooks need review", after any change to
     `~/.codex/hooks.json`): trusting them is the user's (`codex`, then `/hooks`;
     the trust records sync with `~/.codex`). Tell the user; don't work around it.
   ```bash
   swarm-trust --runtime codex "$PWD"
   swarm-spawn --runtime codex --id <id> --name <name> \
       --prompt-file ~/.cache/agent-sessions/swarm/<id>/prompt-<name>.md
   ```
   **Remote server** (user asked to delegate to `myserver`/another devserver):
   first verify it's reachable (`tmux-remote health`; if DOWN, ask the user to
   press `prefix C` and stop), then add `--server <alias>`:
   ```bash
   swarm-spawn --server myserver --id <id> --name <name> \
       --prompt-file ~/.cache/agent-sessions/swarm/<id>/prompt-<name>.md
   ```
   The worker opens in that host's main workspace (`main`). In a folder that host's
   claude doesn't trust, the spawn is refused with the fix: run
   `tmux-remote exec myserver "swarm-trust <dir>"`, then spawn again.

   **On the Mac** (`--server mac`, from a devserver; `tmux-remote health` can't show it, but
   `swarm-sessions --all` lists the Mac as of its last check): the spawn waits until the Mac's
   next check (~10 s while its tab is open) opens the worker as a background window in the
   Mac's main workspace, then prints its pane, as for a devserver (up to ~90 s; never picked up:
   exit 1, the request taken back, so no stray worker later). The worker starts in the Mac's
   trusted `~/workstreams`; `--cwd` must name a folder under the Mac's home (a devserver path
   is refused). Everything after (`swarm-send` by name, `swarm-wait`, `swarm-nudge`,
   `swarm-close --cleanup`) works as for any worker, through the Mac's inbox. Any runtime;
   a codex worker needs codex's trust on the Mac first (`swarm-trust --runtime codex
   ~/workstreams` there, and its hooks: the user's `/hooks`), else it fails fast, as on a
   devserver. Nothing reaches the Mac to trust it from here: its own session does it.
4. Tell the user the session is spawned and where to find it.
5. Wait for the response:
   ```bash
   swarm-wait --id <id> --name <name> --timeout 300
   ```
6. Read the response file and present it to the user:
   ```bash
   cat ~/.cache/agent-sessions/swarm/<id>/response-<name>.md
   ```
7. Close the worker once its answer is in, unless you send it more right away:
   `swarm-close --id <id> --name <name>` (no `--cleanup`); a follow-up resumes it
   (`swarm-resume`, see above).

### Step 4: Ask Existing Session

1. Identify the target — run `swarm-sessions -v` to list all agent sessions (claude, muse, codex):
   ```bash
   swarm-sessions -v          # local sessions
   swarm-sessions --all -v    # include sessions on other devservers ([alias]-prefixed)
   ```
   Match the user's description (window number or session name) to a pane ID.
   **For a session on another devserver**, use `--all`; its pane is addressed
   as `<alias>:<pane>` (e.g. `myserver:%42`). This works even for a session that
   was started manually (not by `swarm-spawn`, so not in any `panes.txt`) —
   addressing is by alias, not the registry.
   **IMPORTANT:** Only target panes running `claude`, `muse` or `codex` (all shown by swarm-sessions). Never send to nvim or shell panes.
   If ambiguous (multiple panes in the same window), show the list and ask the user.

2. Generate a swarm ID: `swarm-ask-$(date +%s)`
3. Get your own pane ID and window, with its workspace (`main:5`: there may be several
   workspaces, a `heron` one beside `main`), for the header. Always pass `-t "$TMUX_PANE"`:
   without it `display-message` answers for the pane the user is looking at, not yours.
   ```bash
   my_pane=$TMUX_PANE
   my_window=$(tmux display-message -t "$TMUX_PANE" -p '#{session_name}:#{window_index}')
   ```

4. Write the question as a prompt file at `~/.cache/agent-sessions/swarm/<id>/question.md`. Use the
   Write tool, not an unquoted shell heredoc: backticks in the text would run as
   commands.
   ```
   [Swarm request from "<this-session-name>" | window:<my_window> | pane:<my_pane> | id:<swarm-id>]

   <the question, with relevant context>

   When done, write your answer to ~/.cache/agent-sessions/swarm/<id>/response-answer.md
   Then run: swarm-respond --id <id> --name answer ~/.cache/agent-sessions/swarm/<id>/response-answer.md
   ```
   The header includes window number and pane ID so the receiving session can identify the sender and respond back if needed. The `--id` and `--name` args are required because the target session doesn't have SWARM_ID/SWARM_NAME env vars.

5. Send it:
   ```bash
   swarm-send ~/.cache/agent-sessions/swarm/<id>/question.md --pane <target-pane-id>
   # Remote session — address the same way, identical behavior:
   swarm-send ~/.cache/agent-sessions/swarm/<id>/question.md --pane myserver:%42
   swarm-send ~/.cache/agent-sessions/swarm/<id>/question.md --pane %42 --server myserver   # equivalent
   ```
   A remote `--pane` is forwarded over SSH (via `agent-inject` → `tmux-remote`),
   so there's nothing extra to do — a remote pane behaves like a local one.

   **Exit codes** (from `agent-inject`, which verifies the submit):
   - `0`: submitted (or queued to an agent that was already working).
   - `3`: stalled, not submitted after two Enters. Capture the pane
     (`tmux capture-pane -t <pane> -p`) and tell the user; don't loop.
   - `4`: the pane shows a permission/question dialog, so nothing was pasted. Tell
     the user; only use `agent-inject --force` if they ask.

   **Remote pane that isn't in any panes.txt:** `swarm-wait` finds the response
   through panes.txt, so write a throwaway line first:
   `echo "answer:<alias>:%<pane>" > ~/.cache/agent-sessions/swarm/<id>/panes.txt`, and create the dir
   on the remote too (`tmux-remote exec <alias> "mkdir -p ~/.cache/agent-sessions/swarm/<id>"`).
   **Never `swarm-close` that id** (it would kill the user's pane); delete the
   dirs instead.

   **A pane on the Mac** (`mac:%N`, from a devserver; `swarm-sessions --all` lists the Mac's
   sessions as of its last check): nothing reaches the Mac, so the prompt waits in this host's
   queue until the Mac's next check (~10 s while its tab is open). Write the throwaway line
   (`echo "answer:mac:%N" > ~/.cache/agent-sessions/swarm/<id>/panes.txt`), skip the remote `mkdir` (the Mac's
   pickup makes the folder there), and send by name so a failed paste is reported to the swarm:
   `swarm-send ~/.cache/agent-sessions/swarm/<id>/question.md --id <id> --name answer`. It prints `queued for mac
   (…)` and exits 0; the paste's own result comes through `swarm-wait`: exit 1 with the reason
   for a stalled paste, a dialog, a gone pane, or a request the Mac didn't pick up within 10 min
   (asleep, or its tab closed); exit 3 when the session ended its turn without answering. The
   Mac's `swarm-respond` copies the answer back here.

6. Wait for the response:
   ```bash
   swarm-wait --id <id> --name answer --timeout 300
   ```

7. Read and present:
   ```bash
   cat ~/.cache/agent-sessions/swarm/<id>/response-answer.md
   ```

### Step 5: Quick Question (no file needed)

If the question is short and doesn't need a structured response, skip files entirely:

1. Write the question to a temp file (swarm-send requires a file):
   ```bash
   echo "<question>" > /tmp/swarm-quick-$$.txt
   swarm-send /tmp/swarm-quick-$$.txt --pane <target-pane-id>   # local or alias:%pane for remote
   rm /tmp/swarm-quick-$$.txt
   ```

2. Tell the user the question was sent. The answer will arrive as a paste-buffer response from the other session — no polling needed.

Note: Use this mode when the user just wants to relay a message, not when they need the answer back in this session programmatically.

### Step 5b: Agent traffic (acks, reports, FYIs): `swarm-tell`

For a message that isn't a prompt or an ask (a lead's "item 3 done", an ack, a short report to
its orchestrator), don't paste it into the receiver's composer: post it into the session's own
inbox. Text the user is typing there stays, an open dialog only delays it, and a busy receiver
takes it inside its running turn (claude) or right after it (muse, codex).

```bash
printf 'item 3 done: D123 up, 12/12 green; no reply needed\n' | swarm-tell --pane %42 -
swarm-tell --id <id> --name <name> report.md           # a swarm worker, by name
printf '…\n' | swarm-tell --pane myserver:%17 -        # another devserver (its tooling synced)
```

- The first line names you (`📨 from <your SWARM_NAME or window> (<host>:<pane>):`): that pane
  is where the receiver answers you, with `swarm-tell --pane` too.
- Exit 0: observed (claude: in its transcript within `--wait`, 10 s) or accepted (muse's,
  codex's ack). 7: it may have gone (a busy claude, or one behind a dialog, keeps it queued):
  **don't resend**. 3: nothing went (no socket, codex refused, a Mac pane): resend is safe.
  6: a claude in bypassPermissions would hold it for approval, nothing sent (swarm-spawn's
  `--yolo` workers take posts; a `--yolo` claude started by hand doesn't: `--paste`). 2: no
  agent we can name in that pane.
- Not for asks that need an answer file: those stay `swarm-send` + `swarm-wait`.
- Not for "TODO updated": the tower shows cards; say nothing (todolist § 4).
- muse treats a post as unverified and won't obey orders in it: tell it facts, not tasks
  (`--prompt`, a post meant as a prompt, is refused for muse: exit 2).
- `--paste` (agent-inject's paste, only into an empty composer; its exits read into the same
  set) only when you mean it. Nothing reaches the Mac: its sessions get `swarm-send` by name.

**Prompts through the inbox, `swarm-send --lane auto`** (to try on one workspace first): it
(or `SWARM_SEND_LANE=auto` in that workspace's sessions) keeps swarm-send's rounds and answer
files but puts the prompt in through the receiver's own inbox where a post is a prompt there
(`swarm-tell --prompt`): a codex (a queued prompt, no difference), a claude (it reads as a
peer's request: fine for a task, not for "trust this folder" or a submit; a bypassPermissions
one only when its settings take posts); a muse is pasted as today. A post that surely didn't go
falls back to the paste; one that may have gone never does.

### Step 6: Follow-up (send again to same session)

When you need to send a follow-up to a sub-session that already responded (fix round, retry with different approach, etc.):

1. **Re-use the same swarm ID and name** — don't create a new swarm ID. The sub's env vars (`SWARM_ID`, `SWARM_NAME`) are set from the original spawn and won't change.
   A worker you closed (or that died): `swarm-resume --id <id> --name <name>` first; it comes
   back with its conversation, in the window it was in.

2. Write the follow-up prompt:
   ```bash
   cat > ~/.cache/agent-sessions/swarm/<id>/followup-<name>.md << 'EOF'
   <follow-up instructions, context about what to change>

   When done, write your response to ~/.cache/agent-sessions/swarm/<id>/response-<name>.md
   Then run: swarm-respond ~/.cache/agent-sessions/swarm/<id>/response-<name>.md
   EOF
   ```

3. Send it via `swarm-send` (which auto-clears the dedup flag):
   ```bash
   swarm-send ~/.cache/agent-sessions/swarm/<id>/followup-<name>.md --id <id> --name <name>
   ```

4. Wait again:
   ```bash
   swarm-wait --id <id> --name <name> --timeout 300
   ```

5. Read the new response.

**Critical:** Always use `swarm-send --id <id> --name <name>` (not `--pane`) for follow-ups. This addresses the session by its swarm name, and `swarm-send` automatically clears the signal dedup flag so `swarm-respond` can fire again.

## Rules

- Always include enough context in the prompt for the receiving session to work independently. It hasn't seen this conversation.
- For delegate tasks, the prompt should be self-contained — explain what, why, and where to find relevant files.
- For questions to existing sessions, be concise — the receiving session has its own context.
- **For follow-ups, always re-use the original swarm ID** — never create a new one. The sub-session's env vars are bound to the original ID.
- **`swarm-wait` exit 2 (timeout):** run `swarm-nudge --id <id> --name <name>` once, then `swarm-wait` again. It presses Enter if the prompt sits unsent in the worker's composer, and otherwise re-sends the "write the response file, then `swarm-respond`" instruction. Don't write your own nudge. **Exit 1:** the worker died or quit; the error file it prints has its exit code and the last lines of its pane.
- **`swarm-wait` exit 3 (the worker ended its turn without answering):** often it asked the user something, or it left a background shell running (a worker waiting for its background agents, or resumed by itself, reads working: `swarm-wait` keeps waiting for it); don't close it, and don't poll by hand. After exit 3 or 2 (not with `--timeout 0`), `swarm-wait` leaves a watcher: when the answer comes later (from another host or the Mac too), a notice lands in your pane: `[swarm] <name> answered after your swarm-wait stopped (swarm <id>): read <file>`. Read that file then. It leaves on a new round (`swarm-send`), on `swarm-close`, or after 12 h.
- Don't delegate trivial tasks that are faster to do inline.
- After receiving a response, summarize it for the user — don't just dump the raw file.
- Clean up: an idle worker gets `swarm-close --id <id> --name <name>` (resumable); the whole
  swarm `swarm-close --id <id> --cleanup` once the work is finished for good.
- **No AskUserQuestion in an orchestrator** (a session its leads report to): an open dialog
  stops every pasted send to it (12-09: 309 min). A decision goes to its card's Waiting on you,
  one "▶ Augustin:" line in its reply, and a ping; it keeps serving its leads (Augustin, 12-12).

## Notifications (quiet by placement)

Where a worker opens decides whether it pings (Augustin, 2026-12-01):
- **Split into an existing window** (beside you, the default mode; `--window N` that exists):
  **quiet**. It reports to whoever runs that window (you, an orchestrator, a lead), who relays
  what matters. Its window still shows its dot; 🔕 only when every agent there is quiet.
- **In a window of its own** (`--window`, `--window-from`, `--workspace`, `--main-session`,
  `--new-session`, `--server`): **loud**, like any session. A lead, or a session the user takes
  over, pings when it needs him.
- `--quiet` / `--loud` decide instead (both: refused). Quiet means `SWARM_QUIET=1` and the
  pane's `@swarm_quiet` (muse's hooks read the mark); `agent-notify` skips its pings, local and
  remote. `--target` keeps the loud default.

Rule of thumb, **who surfaces the result to the user?** A batch fan-out in windows of their own
that you collect and relay: add `--quiet`. A helper split into a lead's window that the user
talks to directly: `--loud`. When a worker you spawned is closed, `swarm-close` also removes its
pings from the Mac (best effort).
