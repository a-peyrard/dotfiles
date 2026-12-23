---
name: quiet-mode
description: Mute or unmute this session's pings (agent-notify quiet): its turn-end and reminder pings stop, a permission prompt or question still pings, and its window shows 🔕 in the status bar. Use when the user says "quiet mode", "mute this session", "stop pinging me for this one", "no notifications here", "unmute", "quiet off", or asks whether this session is muted. Not for all sessions at once (that's `agent-notify mode`) or for spawning a silent swarm worker (`swarm-spawn --quiet`).
---

# quiet-mode — mute one session's routine pings

A session pings the user when its turn ends, on a reminder, and when it needs an answer.
Quiet mode drops the first two for this pane only; a needs-input ping still goes out, so a
muted session never waits unseen on a question. Every other session, and the global mode
(`agent-notify mode`: off, slack, native, auto), stays as it is.

## Do

```bash
agent-notify quiet on     # mute this pane (TMUX_PANE)
agent-notify quiet off    # unmute
agent-notify quiet        # say whether it is on or off
```

- It prints `on` or `off`: tell the user which, in one line. On: the window's 🔕 shows in the
  status bar within a few seconds.
- Another session's pane: add `--pane %N` (only when the user names it; `swarm-sessions -v`
  maps a window to its pane).
- Exit 2: no pane (not in tmux, no `--pane`). Tell the user it isn't set; don't retry.

## Lasts

As long as the pane: a new session in the same pane stays muted until `quiet off`; a closed
pane forgets it. It doesn't follow the session to another pane or host.
