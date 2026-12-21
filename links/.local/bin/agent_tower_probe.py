"""agent_tower_probe — one devserver's agent sessions, as agent-tower shows them; and the
tower's one write, a session's unread mark (set_unread, the tower's u).

Runs on the host it describes: inside agent-tower for its own host, and piped to
`tmux-remote exec <alias> 'python3 -'` for the other devserver (one round trip per refresh).
So it stays standard library only, plus ~/.local/bin's agent_sessions_common on that host,
and never uses __file__ (stdin has none).

Read-only but for set_unread: tmux list-panes / list-sessions / capture-pane / display-message,
ps (through status_rows), and plain file reads. Nothing is set in tmux, selected or sent; a
pane's folder is listed once, never walked.

    python3 agent_tower_probe.py                      prints snapshot() as one JSON object
    python3 agent_tower_probe.py mark <pane> unread   set_unread (read: clears it); prints the target
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

HOME = Path.home()
sys.path.insert(0, str(HOME / ".local" / "bin"))
import agent_sessions_common as common  # noqa: E402

DOTS_FILE = common.CACHE_DIR / "statusbar-dots.json"
CARD_NAME = re.compile(r"TODO.*\.md")
# The card's stamp: the template's "Kept current by … Updated 2026-11-26 09:31 PT." (also
# "Updated 08:50 PT 11-25" at a line's end, "as of …"; /todolist's "Updated 21:49 PT 11-29 by
# lead" stops before " by "), else a title's "(11-26 09:31 PT)"
STAMP = re.compile(r"(?:Updated|as of) ([^.\n]*?\d{2}[^.\n]*?)(?:\.|\s+by\s|\s*$)", re.M)
TITLE_STAMP = re.compile(r"^#[^\n]*\(([^()\n]*\d{2}:\d{2}[^()\n]*)\)\s*$", re.M)
# what claude and codex put before a pane title: claude's ✳ or a braille spinner frame
TITLE_DECORATION = re.compile(r"^[✳⠀-⣿]\s*")
# a claude's status line: "… | 🧠 30% | 💰 $8.12 | 💬 1 turns" (agent-sessions-tui's _extract_metrics)
CONTEXT = re.compile(r"🧠\s*(\d+)%")
# transcript path → its reader's last result: a long-lived probe (agent-tower's own host) reads
# only what was appended since; a piped one starts empty each time
USAGE = {}
# the claude wrapper's config (cached by the wrapper on each host): its rewrites say which models
# run with the 1M context window ("claude-opus-5-5" → "claude-opus-5-5[1m]"). Its path names the
# site's tools: it comes from the private site module (agent_site.py beside agent_sessions_common,
# CLAUDE_WRAPPER_CONFIG, $HOME-relative); without one, no model is known to run with the 1M window
try:
    import agent_site  # noqa: E402
    WRAPPER_CONFIG = HOME / agent_site.CLAUDE_WRAPPER_CONFIG
except (ImportError, AttributeError):
    WRAPPER_CONFIG = None
SMALL_WINDOW, LARGE_WINDOW = 200_000, 1_000_000   # claude's context windows, in tokens
TRANSCRIPT_TAIL = 512 * 1024   # bytes read from the end of a transcript for its last answer
CARD_TEXT_MAX = 16 * 1024   # characters of a card carried for the filter (the cards run 1–9 KB)
UNREAD_LOG = common.CACHE_DIR / "unread.log"   # every unread-mark change, by whom (agent-sessions-tui's)
EVENTS_FILE = common.CACHE_DIR / "events.jsonl"   # the transition log: every hook event, every runtime
EVENTS_TAIL = 128 * 1024   # bytes read from its end for the turn ends: ~6-12 h of a day's sessions
TURNS_KEPT = 50   # turn ends kept per session, the newest


def clean_title(title):
    """A pane title without the engine's decoration and codex's " | <window>" tail."""
    return TITLE_DECORATION.sub("", title).split(" | ")[0].strip()


def tmux_lines(*args):
    try:
        out = subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.split("\t") for line in out.splitlines()]


def pane_details():
    """{pane: (title, current path, @todo)} for every pane of this host's tmux server."""
    lines = tmux_lines("list-panes", "-a", "-F", "#{pane_id}\t#{pane_title}\t#{pane_current_path}\t#{@todo}")
    return {parts[0]: tuple(parts[1:4]) for parts in lines if len(parts) == 4}


def session_created():
    """{tmux session (workspace): its creation time}."""
    lines = tmux_lines("list-sessions", "-F", "#{session_name}\t#{session_created}")
    return {name: float(created) for name, created in lines if created.isdigit()}


def dots_since():
    """{pane: since}: when each pane entered its current state, as the status bar's dots saw it."""
    try:
        dots = json.loads(DOTS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return {pane: dot.get("since") for pane, dot in dots.items() if isinstance(dot, dict)}


def swarm_workers(alias):
    """{pane: [(swarm folder, worker name)]}, newest folder first: the workers each swarm folder's
    panes.txt ("name:where:%pane") lists on this host (where = local or this host's alias)."""
    root = Path(os.environ.get("SWARM_ROOT") or common.CACHE_DIR / "swarm")
    listings = []
    for panes in root.glob("*/panes.txt"):
        try:
            listings.append((panes.stat().st_mtime, panes.parent, panes.read_text()))
        except OSError:
            continue
    workers = {}
    for _, folder, text in sorted(listings, key=lambda listing: listing[0], reverse=True):
        for line in text.splitlines():
            name, _, rest = line.partition(":")
            where, _, pane = rest.partition(":")
            if pane and where in ("local", alias):
                workers.setdefault(pane, []).append((folder, name))
    return workers


def listed_cards(folder):
    """The TODO*.md files directly in folder (one listdir, never recursive)."""
    try:
        return [name for name in os.listdir(folder) if CARD_NAME.fullmatch(name)]
    except OSError:
        return []


def find_card(window_name, todo_option, workers, cwd):
    """(path, how) of a pane's TODO card, or ("", ""). In order: its @todo pane option; in the
    swarm folders that list it, TODO-<window name>.md or TODO-<worker name>.md; in its current
    folder, one of those names, else TODO.md, else the newest TODO*.md."""
    if todo_option:
        path = Path(todo_option).expanduser()
        if path.is_file():
            return str(path), "@todo"

    names = list(dict.fromkeys([window_name, *(name for _, name in workers)]))
    for folder, _ in workers:
        for name in names:
            path = folder / f"TODO-{name}.md"
            if path.is_file():
                return str(path), "swarm folder"

    cards = listed_cards(cwd) if cwd else []
    for preferred in [*(f"TODO-{name}.md" for name in names), "TODO.md"]:
        if preferred in cards:
            return os.path.join(cwd, preferred), "current folder"
    if cards:
        newest = max(cards, key=lambda name: os.path.getmtime(os.path.join(cwd, name)))
        return os.path.join(cwd, newest), "current folder (newest TODO*.md)"
    return "", ""


def card_text(path):
    """The card's text, its first CARD_TEXT_MAX characters (what / searches); "" if unreadable."""
    try:
        with open(path, errors="replace") as f:
            return f.read(CARD_TEXT_MAX)
    except OSError:
        return ""


def stamp_in(text):
    """The card's "Updated …" stamp (STAMP, TITLE_STAMP), from its first 4 KB; "" without one."""
    text = text[:4096]
    m = STAMP.search(text) or TITLE_STAMP.search(text)
    return m.group(1).strip() if m else ""


def rows_and_screens():
    """status_rows(), and the screens it captured on the way ({pane: screen}). It reads most
    panes' screens to classify them, and a claude's context % is on its screen: wrapping the
    library's capture_screen for this one call keeps them (in this process; the file is untouched)."""
    screens = {}
    capture = common.capture_screen

    def keeping(pane):
        screens[pane] = capture(pane)
        return screens[pane]

    common.capture_screen = keeping
    try:
        rows = common.status_rows()
    finally:
        common.capture_screen = capture

    return rows, screens


def claude_context(screen):
    """A claude's context use (%) from its status line, None when the screen doesn't show it."""
    m = CONTEXT.search(screen)
    return int(m.group(1)) if m else None


def read_usage(path, reader):
    """reader's result for a transcript, read on from where this process's last reading stopped."""
    if not path:
        return {}
    USAGE[path] = reader(path, USAGE.get(path)) or {}
    return USAGE[path]


def large_window_models():
    """The models the claude wrapper runs with the 1M window: its config's rewrites to a [1m]
    variant; none without that file (or without the site module that names it)."""
    if WRAPPER_CONFIG is None:
        return set()
    try:
        rewrites = json.loads(WRAPPER_CONFIG.read_text())["interactive_default_model"]["rewrites"]
    except (OSError, ValueError, KeyError, TypeError):
        return set()
    return {model for model, variant in rewrites.items() if str(variant).endswith("[1m]")}


def last_claude_usage(path):
    """(model, context tokens) of a claude transcript's last main-thread answer, from its last
    TRANSCRIPT_TAIL bytes; None without one. Context tokens: input + cache creation + cache read,
    what the status line counts. A subagent's message (isSidechain) and an empty one (an API
    error's) don't count."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - TRANSCRIPT_TAIL))
            lines = f.read().splitlines()
    except (OSError, TypeError):
        return None

    for line in reversed(lines):
        if b'"usage"' not in line:
            continue
        try:
            record = json.loads(line)
            message, usage = record["message"], record["message"]["usage"]
            used = sum(usage.get(key) or 0 for key in
                       ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if record.get("type") == "assistant" and not record.get("isSidechain") and used:
            return message.get("model", ""), used

    return None


def claude_transcript_context(path):
    """A claude's context use (%) from its transcript, as its status line computes it (it agreed
    with 🧠 on all 41 panes that showed it, 2026-11-29): the last answer's context tokens over
    its window, 1M for a model the wrapper runs as [1m] (or one already past 200K), else 200K."""
    found = last_claude_usage(path)
    if found is None:
        return None
    model, used = found
    window = LARGE_WINDOW if model in large_window_models() or used > SMALL_WINDOW else SMALL_WINDOW
    return round(used * 100 / window)


def codex_usage_from_tail(path, prev):
    """The library's codex_usage, its first read in this process from the rollout's last
    TRANSCRIPT_TAIL bytes: a rollout runs to 15 MB, and a piped probe starts afresh at every
    refresh (dev_a's 4 rollouts, read whole, took ~120 ms of its probe's ~0.42 s: batch 15).
    The whole rollout when its tail holds no model call. Only the context is right from a tail
    read (its turns aren't counted), which is all the tower shows."""
    try:
        start = os.path.getsize(path) - TRANSCRIPT_TAIL if prev is None else 0
    except (OSError, TypeError):
        start = 0
    if start > 0:
        tail = common.codex_usage(path, {"v": common.CODEX_USAGE_RULES, "offset": start})
        if tail and tail.get("used") is not None:
            return tail
    return common.codex_usage(path, prev)


def transcript_context(engine, state, limits):
    """A session's context use (%), from the transcript its hook state names; None before its
    first model call. claude: claude_transcript_context; muse, codex: the way agent-sessions-tui's
    _transcript_metrics reads them. limits: muse's {model: context limit}."""
    if engine == "claude":
        return claude_transcript_context((state or {}).get("transcript_path"))
    if engine == "muse":
        return common.muse_context_pct(read_usage(common.muse_transcript(state), common.muse_usage), limits)
    return common.codex_context_pct(read_usage((state or {}).get("transcript_path"), codex_usage_from_tail))


def context_of(row, screens, states, limits):
    """A session's context use (%), None when unknown: a claude's from its screen (the one
    status_rows captured, else one capture), else from its transcript; a muse's or codex's from
    its transcript."""
    state, _ = states.get(row["pane"]) or (None, 0.0)
    if row["engine"] == "claude":
        screen = screens.get(row["pane"])
        on_screen = claude_context(screen if screen is not None else common.capture_screen(row["pane"]))
        # a narrow pane cuts the status line before its 🧠: the transcript gives the same figure
        return on_screen if on_screen is not None else transcript_context("claude", state, limits)
    if row["engine"] in ("muse", "codex"):
        return transcript_context(row["engine"], state, limits)
    return None


def active_at(state):
    """When a session's agent last changed state (a turn began or ended, a wait for input began),
    from its hook state (status_since), else that file's time: its last activity, which reading
    the session doesn't change. None without a hook state. state: (state, file time) as
    newest_state_by_pane gives it."""
    if not state:
        return None
    hook, written = state
    try:
        return datetime.fromisoformat((hook or {})["status_since"].replace("Z", "+00:00")).timestamp()
    except (KeyError, AttributeError, ValueError):
        return written


class Turns(NamedTuple):
    """Each session's turn ends ({session id: [epoch, …]}, oldest first) and when the part of the
    transition log they come from begins (None: no log)."""
    ends: dict[str, list[float]]
    since: float | None


def log_event(line):
    """One transition-log line as a dict ({} when it isn't one)."""
    try:
        event = json.loads(line)
    except ValueError:
        return {}
    return event if isinstance(event, dict) else {}


def turn_ends(path=EVENTS_FILE, tail=EVENTS_TAIL):
    """Each session's turn ends, from the transition log's last tail bytes: its hooks' stop events
    (claude's, codex's and muse's), the newest TURNS_KEPT per session; and when the first whole
    line read was logged, so a look older than that counts at least what was found (the tower's
    "since you left")."""
    ends, since = {}, None
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            start = max(0, f.tell() - tail)
            f.seek(start)
            if start:
                f.readline()   # the line the cut went through
            for line in f:
                if since is None:
                    since = log_event(line).get("t")
                if b'"stop"' not in line:
                    continue
                event = log_event(line)
                if event.get("src") == "hook" and event.get("event") == "stop" and event.get("session"):
                    ends.setdefault(event["session"], []).append(float(event["t"]))
    except OSError:
        return Turns({}, None)

    return Turns({session: times[-TURNS_KEPT:] for session, times in ends.items()}, since)


def log_unread(message):
    """A line in unread.log, the way agent-sessions-tui's _log writes one, tagged as the tower's."""
    try:
        with open(UNREAD_LOG, "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} TOWER: {message}\n")
    except OSError:
        pass


def set_unread(pane, unread):
    """The tower's one write: the pane's unread mark set (unread) or cleared, through the shared
    library's update_unread (it holds unread.lock, as the hooks, prefix u and the status bar do),
    logged in unread.log. Clearing also clears a prefix-u protection, as prefix u does; setting
    adds none: the status bar auto-reads a pane only while its window is the one being looked at,
    so a mark set from the tower's own window lasts until that visit (README § Writes). Returns
    the pane as people read it (workspace:window.pane)."""
    lines = tmux_lines("display-message", "-p", "-t", pane, "#{session_name}:#{window_index}.#{pane_index}")
    target = lines[0][0] if lines and lines[0] and lines[0][0] else pane
    why = "(manual toggle in agent-tower)"
    if unread:
        common.update_unread(add={pane})
        log_unread(f"UNREAD+ {target} {why}")
        return target

    protected = pane in common.unread_panes(common.UNREAD_PROTECTED_FILE)
    common.update_unread(remove={pane})
    log_unread(f"UNREAD- {target} {why}")
    if protected:
        common.update_unread(remove={pane}, path=common.UNREAD_PROTECTED_FILE)
        log_unread(f"PROTECT- {target} {why}")

    return target


def snapshot():
    """This host's agent sessions: {"ts", "sessions": {workspace: created}, "rows": [...],
    "turns_from"}, each row status_rows()'s plus since, title, cwd, card, card_via, card_stamp,
    card_text, context, unread_mark (its raw mark: a working session's doesn't show in its status),
    active_at and turn_ends (turn_ends(), from turns_from on)."""
    rows, screens = rows_and_screens()
    panes, since, states = pane_details(), dots_since(), common.newest_state_by_pane()
    marks = common.unread_panes()
    limits = common.muse_context_limits() if any(row["engine"] == "muse" for row in rows) else {}
    workers = swarm_workers(common.local_alias())
    turns = turn_ends()
    for row in rows:
        title, cwd, todo_option = panes.get(row["pane"], ("", "", ""))
        card, via = find_card(row["window_name"], todo_option, workers.get(row["pane"], []), cwd)
        text = card_text(card) if card else ""
        row.update(since=since.get(row["pane"]), title=clean_title(title), cwd=cwd,
                   card=card, card_via=via, card_stamp=stamp_in(text), card_text=text,
                   context=context_of(row, screens, states, limits), unread_mark=row["pane"] in marks,
                   active_at=active_at(states.get(row["pane"])),
                   turn_ends=turns.ends.get(row.get("session_id") or "", []))

    return {"ts": time.time(), "sessions": session_created(), "rows": rows, "turns_from": turns.since}


if __name__ == "__main__":
    if sys.argv[1:2] == ["mark"]:   # piped as `python3 - mark <pane> unread|read` from another host
        print(set_unread(sys.argv[2], sys.argv[3] == "unread"))
    else:
        print(json.dumps(snapshot()))
