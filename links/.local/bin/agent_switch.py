"""agent_switch — the session switcher's rows (agent-switch, prefix j): every agent session of every
host, ranked by what needs you, one line each for fzf.

Cached rows only, so the list is ready in ~50 ms (Augustin's budget: 300): this host's from the
status bar's dots file (every agent pane, its status as the bar shows it and since when, at most
one tick old) and one tmux list-panes (names, pane titles, cards); the other devservers' from
remote-rows-<alias>.json, which the bar's count call leaves every ~10 s; the laptop's from
laptop-<alias>.json, which its own count call leaves here. Each row also shows its card's Now
line (the pane's @todo), read on the host that has the card: here at open, elsewhere in the count
call (switch_rows).

Standard library only and Python 3.9, nothing from agent_sessions_common (its tomllib needs 3.11):
agent-switch runs it on /usr/bin/python3 -I -S, ~20 ms to start where the devservers' python3
takes ~60 (2026-12-12). The status bar imports switch_rows from here, on every host.

    python3 agent_switch.py --list [<query>]    the ranked lines: <how>\t<target>\t<session>\t<shown
                                                part>; a query puts the sessions it names first
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from typing import NamedTuple

# os.path, not pathlib: ~3 ms less to start
CACHE_DIR = os.path.expanduser("~/.cache/agent-sessions")
DOTS_FILE = os.path.join(CACHE_DIR, "statusbar-dots.json")   # the bar's: pane → {dot, since}
TICK_FILE = os.path.join(CACHE_DIR, "statusbar-prev.json")   # written every tick: this host's rows' age
# agent_sessions_common's last good copy of servers.toml, written on every good read (the bar's,
# every tick): the registry, in JSON
REGISTRY_FILE = os.path.join(CACHE_DIR, "servers-toml-good.json")

NOW_LINE = re.compile(r"^\*\*Now:\*\*\s*(.*?)\s*$", re.M)   # the todolist card's head
CARD_HEAD = 4096           # bytes of a card read for its Now line (it is in the first ~10 lines)
CARD_BUDGET = 0.15         # s for every card's read: a stuck ~/gdrive mount mustn't hold the list
CARD_READERS = 8           # threads reading cards (one per card: 8.4 ms for 46 cards, 8: 3.9 ms)
SOURCE_LATE = 30           # s: past this, a host's rows say how old they are
# what claude and codex put before a pane title: claude's ✳ or a braille spinner frame (the
# tower's TITLE_DECORATION)
TITLE_DECORATION = re.compile(r"^[✳⠀-⣿]\s*")

# Where a row stands: the groups in order; within needs input the longest waiting first, within
# the others the newest first (a list you pick from: the latest are the likeliest)
ATTENTION = ("needs_input", "unread", "working", "idle")
WORDS = {"needs_input": "needs input", "unread": "unread", "working": "working", "idle": "idle"}
# the status bar's dot colours (agent-status-bar's RED, ORANGE, GREEN, GREY)
COLOUR = {"needs_input": (192, 112, 136), "unread": (212, 160, 96), "working": (136, 192, 136),
          "idle": (160, 152, 128)}
DIM = "\x1b[2m"
RESET = "\x1b[0m"


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def card_now(path):
    """The card's **Now:** line (the todolist template's), "" without a card or one."""
    if not path:
        return ""
    try:
        with open(os.path.expanduser(path), errors="replace") as f:
            m = NOW_LINE.search(f.read(CARD_HEAD))
    except OSError:
        return ""
    return m.group(1) if m else ""


def with_nows(rows):
    """rows, each with now: its card's Now line (its todo, the card's path, dropped: it means
    nothing on another host). CARD_READERS threads share the cards, given CARD_BUDGET s in all: a
    card whose read hangs leaves its row, and the rows its reader had left, without one."""
    nows = {}
    carded = [row for row in rows if row.get("todo")]

    def read(share):
        for row in share:
            nows[row["pane"]] = card_now(row["todo"])

    readers = [threading.Thread(target=read, args=(carded[i::CARD_READERS],), daemon=True)
               for i in range(min(CARD_READERS, len(carded)))]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + CARD_BUDGET
    for reader in readers:
        reader.join(max(0.0, deadline - time.monotonic()))
    found = dict(nows)
    return [{**{k: v for k, v in row.items() if k != "todo"}, "now": found.get(row["pane"], "")}
            for row in rows]


def switch_rows(rows):
    """rows (agent_sessions_common.status_rows()'s) with what the switcher shows besides: since
    (when its dot took its status: this host's dots file) and now (its card's Now line). The
    status bar's count call runs it on each devserver (remote-rows-<alias>.json on the host that
    asks), and the laptop's payload on the laptop (laptop-<alias>.json on each devserver)."""
    dots = read_json(DOTS_FILE) or {}
    since = {pane: dot.get("since") for pane, dot in dots.items() if isinstance(dot, dict)}
    return with_nows([{**row, "since": since.get(row["pane"])} for row in rows])


def local_rows():
    """This host's agent sessions, from what the status bar keeps: its dots (the agent panes,
    their statuses as it shows them, since when) and one tmux list-panes (with each pane's
    @snooze_until: agent-notify snooze's, parked till then)."""
    dots, now = read_json(DOTS_FILE) or {}, time.time()
    try:
        listing = subprocess.run(
            ["tmux", "list-panes", "-a", "-F",
             "#{pane_id}\t#{session_name}\t#{window_index}\t#{window_name}\t#{pane_title}\t#{@todo}"
             "\t#{@snooze_until}"],
            capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        listing = ""

    rows = []
    for line in listing.splitlines():
        parts = line.split("\t")
        dot = dots.get(parts[0]) if len(parts) == 7 else None
        if not isinstance(dot, dict):
            continue
        pane, session, window_index, window_name, title, todo, snooze_until = parts
        rows.append({"pane": pane, "session": session, "window_index": window_index,
                     "window_name": window_name, "title": title, "todo": todo,
                     "status": dot.get("dot"), "since": dot.get("since"), "session_id": "",
                     "snoozed": snooze_until.isdigit() and int(snooze_until) > now})

    return with_nows(rows)


def short(host):
    return host.split(".")[0]


def hosts():
    """(this host's alias, the laptop's alias or None, the other devservers' aliases), from the
    registry; this host found by its short name. Without a registry: its short name, no others."""
    me = socket.gethostname()
    config = (read_json(REGISTRY_FILE) or {}).get("config") or {}
    entries = config.get("servers") or {}
    alias = next((a for a, e in entries.items() if short(e.get("host", "")) == short(me)), short(me))
    laptop = next((a for a, e in entries.items() if e.get("laptop")), None)
    others = [a for a, e in entries.items() if a != alias and not e.get("laptop")]
    return alias, laptop, others


class Source(NamedTuple):
    """One host's rows."""
    alias: str
    rows: list
    age: float | None   # how old its rows are (s); None: unknown


def sources(now, me, laptop, others):
    """A Source for every host (hosts()): this one first, then the other devservers and the
    laptop, from the bar's caches."""
    try:
        tick_age = now - os.stat(TICK_FILE).st_mtime
    except OSError:
        tick_age = None
    found = [Source(me, local_rows(), tick_age)]

    cached = [(alias, os.path.join(CACHE_DIR, f"remote-rows-{alias}.json")) for alias in others]
    if laptop and laptop != me:
        cached.append((laptop, os.path.join(CACHE_DIR, f"laptop-{laptop}.json")))
    for alias, path in cached:
        data = read_json(path)
        if isinstance(data, dict) and isinstance(data.get("rows"), list):
            found.append(Source(alias, data["rows"], now - (data.get("ts") or 0)))

    return found


def attention_key(row):
    """Where a row stands in the list (sorted on this): the sessions waiting on you first, the
    longest waiting first; then unread, working and idle ones, each newest first; a snoozed one
    (agent-notify snooze) after them all, as the bar leaves it out of its boxes and prefix N
    skips it. prefix N (agent-next) ranks the same groups oldest first, a queue it walks."""
    status = row.get("status")
    group = ATTENTION.index(status) if status in ATTENTION else len(ATTENTION)
    if row.get("snoozed"):
        group = len(ATTENTION) + 1
    since = row.get("since") or 0.0
    return (group, since if status == "needs_input" else -since)


def name_rank(row, query):
    """Where a session's name puts it for what's typed (agent-switch reloads the list at each
    change): 0 its name is the query, 1 its name starts with it, 2 any other (Augustin, 12-21:
    a short name left its session behind the windows and names that start with it). No query, or one of several words: 0 for
    all, fzf's order among equal matches stays the attention order."""
    query = query.strip().lower().lstrip("^'").rstrip("$")
    if not query or " " in query:
        return 0
    name = (row.get("window_name") or "").lower()
    return 0 if name == query else 1 if name.startswith(query) else 2


def age_text(seconds):
    """agent-tower's ages: minutes, hours, days."""
    seconds = max(0.0, seconds)
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def where(row):
    """Its window as workspace:index."""
    return f"{row.get('session') or 'main'}:{row.get('window_index', '')}"


def session_name(row, twins):
    """Its window's name; its pane title after it when another session shares its window (the
    tower's way)."""
    title = TITLE_DECORATION.sub("", row.get("title") or "").split(" | ")[0].strip()
    return f"{row['window_name']} ({title})" if twins and title else row["window_name"]


class Listed(NamedTuple):
    """One row ready to show."""
    alias: str   # its host's
    row: dict
    label: str   # its host's alias, with the rows' age once late
    name: str    # session_name


def listed(found, query=""):
    """Every row of every Source as Listed, in attention order, the sessions a query names first."""
    rows = []
    for source in found:
        late = source.age is not None and source.age > SOURCE_LATE
        label = f"{source.alias} ~{age_text(source.age)}" if late else source.alias
        windows = [where(row) for row in source.rows]
        for row in source.rows:
            rows.append(Listed(source.alias, row, label, session_name(row, windows.count(where(row)) > 1)))
    return sorted(rows, key=lambda item: (name_rank(item.row, query), attention_key(item.row)))


def jump_fields(item, me, on_laptop):
    """(how, target, session) for agent-switch's Enter: on the laptop, agent-jump-click
    <alias>:<pane> (a ping's click: devbridge from there reaches no devserver's agent-jump); else
    agent-jump --read, a pane of this host bare (plain tmux, no tmux-remote: the tower's way)."""
    row = item.row
    session = row.get("session_id") or ""
    if on_laptop:
        return "click", f"{item.alias}:{row['pane']}", session
    return "jump", row["pane"] if item.alias == me else f"{item.alias}:{row['pane']}", session


def lines(found, now, me, on_laptop, query=""):
    """The lines agent-switch feeds fzf: <how>\t<target>\t<session>\t<shown part>, the shown part
    padded into columns: a dot in its status's colour (a snoozed session: 💤), status and age,
    host, workspace:window, name, Now line."""
    items = listed(found, query)
    label_width = max((len(item.label) for item in items), default=0)
    where_width = max((len(where(item.row)) for item in items), default=0)
    name_width = max((len(item.name) for item in items), default=0)

    out = []
    for item in items:
        row = item.row
        status, since = row.get("status") or "?", row.get("since")
        state = WORDS.get(status, status) + (f" {age_text(now - since)}" if since else "")
        r, g, b = COLOUR.get(status, COLOUR["idle"])
        dot = "💤" if row.get("snoozed") else f"\x1b[38;2;{r};{g};{b}m●{RESET} "   # both two cells wide
        shown = (f"{dot}{state:<15} {DIM}{item.label:<{label_width}}{RESET}"
                 f"  {where(row):<{where_width}}  {item.name:<{name_width}}")
        if row.get("now"):
            shown += f"  {DIM}Now:{RESET} {row['now']}"
        out.append("\t".join([*jump_fields(item, me, on_laptop), shown]))

    return out


def main():
    if sys.argv[1:2] != ["--list"] or len(sys.argv) > 3:
        sys.exit("usage: agent_switch.py --list [<query>]")
    query = sys.argv[2] if len(sys.argv) == 3 else ""
    now = time.time()
    me, laptop, others = hosts()
    out = lines(sources(now, me, laptop, others), now, me, on_laptop=laptop == me, query=query)
    try:
        sys.stdout.write("".join(f"{line}\n" for line in out))
        sys.stdout.flush()
    except BrokenPipeError:   # fzf closed before the list was read (an early Enter or Esc)
        os._exit(0)


if __name__ == "__main__":
    main()
