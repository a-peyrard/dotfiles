"""agent_tower — agent-tower's code (the `agent-tower` script beside it runs main()): every agent
session of every host in one tree, one node per workspace, with the selected session's TODO card
on the right (v1 prototype, read-only; README.md beside it).
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Callable, NamedTuple, Protocol
from zoneinfo import ZoneInfo

os.environ.setdefault("COLORTERM", "truecolor")   # tmux and ssh don't always set it

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import agent_tower_probe as probe   # noqa: E402  (it puts ~/.local/bin on sys.path)
from agent_sessions_common import CACHE_DIR, laptop_alias, local_alias, server_config, servers, tilde  # noqa: E402

from rich.console import Console  # noqa: E402
from rich.style import Style  # noqa: E402
from rich.text import Text  # noqa: E402
from textual import events, messages  # noqa: E402
from textual.app import App, ComposeResult  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.command import CommandPalette, Hit, Hits, Provider  # noqa: E402
from textual.containers import Horizontal, Vertical, VerticalScroll  # noqa: E402
from textual.content import Content  # noqa: E402
from textual.geometry import Region, Size  # noqa: E402
from textual.message import Message  # noqa: E402
from textual.reactive import reactive  # noqa: E402
from textual.strip import Strip  # noqa: E402
from textual.widget import Widget  # noqa: E402
from textual.widgets import Input, Markdown, OptionList, Static  # noqa: E402
from textual.widgets.option_list import Option  # noqa: E402

STATE_FILE = CACHE_DIR / "agent-tower-state.json"
GLOW = Path.home() / "dev" / "go" / "home" / "bin" / "glow"
PROBE_SOURCE = Path(probe.__file__).read_text()

LOCAL_EVERY, OTHERS_EVERY = 2.0, 10.0   # s between two refreshes of a host's rows
REMOTE_TIMEOUT = 10                     # s for one tmux-remote call
CARD_EVERY = 10.0                       # s between two reads of the selected session's card
PREVIEW_TICK = 0.05                     # s between two checks whether the output is due a capture
DEBOUNCE = 0.15                         # s the cursor rests on a session before its card is fetched
OUTPUT_PATIENCE = 0.5                   # s the output box keeps the last pane's while the next one's comes
FRESH = 2 * 3600                        # an unread younger than this is new (●), older ○
CONTEXT_HIGH = 80                       # % of its context from which a session's use shows gold
LAPTOP_LATE = 60                        # s: past this, the laptop's rows say how old they are
TREE_WIDTH, TREE_STEP = 80, 4           # the tree's default width, and what < or > changes it by
TREE_MIN, CARD_MIN = 40, 60             # the narrowest tree, and the narrowest card pane it leaves
JUMP_TIMEOUT = 15.0                     # s an agent-jump may take (~0.3–2 s) before it counts as failed
SEARCH_KEY = "ctrl+p"                   # the quick search (Ctrl+K never reaches the app: tmux's root
                                        # table binds C-k to select-pane -U unless the pane runs vim)
WAITING_KEY = "w"                       # the "Waiting on you" view: every card's asks, numbered
STALE_SLACK = 3600                      # s a card's stamp may trail its session's last turn: then stale
LOOK_KEPT = 7 * 86400                   # s a session's last look stays in the state file
PACIFIC = ZoneInfo("America/Los_Angeles")   # the cards' stamps say PT
WAITING_LABEL_MAX = 60                  # columns at most for a session's name in the "Waiting on you" view
VALVE = 5                               # asks a answers that the view shows first (ARP's valve: a number to tune)
# what the "Waiting on you" view's keys may do, m (all) and its answer's (a) among them
WAITING_ACTIONS = ("waiting", "waiting_all", "jump_waiting", "refresh", "quit",
                   "answer", "answer_pick", "answer_type", "answer_send", "answer_cancel")
TELL_SENDER = "agent-tower"             # who an answer comes from, on its first line (swarm-tell's SWARM_NAME)
TELL_WAIT = 10                          # s swarm-tell waits to see a claude take an answer (its --wait)
TELL_TIMEOUT = TELL_WAIT + 30           # s before an answer counts as uncertain (another host: wait + 20 s)
ANSWER_ASK_MAX = 120                    # characters of the ask an answer quotes
ANSWER_OPTIONS_MAX = 9                  # an ask's options at most: a digit picks each
SEEN, QUEUED = "✓", "…"                 # an answered ask's mark: seen (or accepted), sent but not seen yet

HOST_COLOUR = {"green": "#87d787", "purple": "#af87ff"}   # servers.toml's theme → the host's colour
DEFAULT_COLOUR = "#bcbcbc"
# the status bar's glyphs (agent-status-bar's States): ● at work, ◐ idle and read with a background
# job still running (a claude's shell, codex's terminal: the rows' background, item 7)
GLYPH = {"ask": ("●", "#d787af"), "new": ("●", "#d7af5f"), "old": ("○", "#d7af5f"),
         "run": ("●", "#87af87"), "bg": ("◐", "#5f7f5f"), "idle": ("·", "#808080")}
GOLD = GLYPH["new"][1]   # the unread gold; also a session's context use from CONTEXT_HIGH
WORD = {"ask": "asks", "new": "unread", "old": "unread", "run": "working", "bg": "background job",
        "idle": "idle"}
COUNTED = ("ask", "new", "old", "run", "bg")   # a workspace line counts these (idle isn't news)
BADGE = {"muse": "mu", "codex": "cx"}   # claude, the default, stays unbadged (agent-sessions-tui's way)
ACCENT = "#5fafff"   # the badge's colour (agent-sessions-tui's theme primary): apart from hosts and states
DIM, CARD_COLOUR, ROSE, AMBER = "#808080", "#afd7d7", "#d787af", "#d7af87"
# a session's header starts with it: a click runs what Enter does (the app's open: a jump)
JUMP_BUTTON = Text("jump ⏎", style=Style(bold=True, color=ACCENT) + Style.from_meta({"@click": "app.open"}))
USAGE = f"""Usage: agent-tower              every agent session of every host, by workspace, with its TODO card
       agent-tower --snapshot   this host's sessions as the tower reads them (one JSON object)

Keys: j/k move · h/l (←/→) fold/unfold · Space toggle · f focus · F unfold all · p card / card +
output / output only · u read/unread · PgUp/PgDn scroll the card · < > = the tree's width (or drag
the divider) · Enter (or a double-click) jump to the session · {SEARCH_KEY.title()} find a session
and select it · {WAITING_KEY} what waits on you, the {VALVE} asks to answer first (m all of them; a
there answers one) · / filter (names and cards) · r refresh · q quit
Read-only but for u (a session's unread mark), Enter (agent-jump selects the session's window and
brings its tab forward, marking it read) and a in {WAITING_KEY} (swarm-tell posts the answer to that
session, once shown; nothing is typed into a pane): its README says what it reads and writes."""
NO_LAPTOP_MARKS = "the Mac's marks can't be changed from here yet (nothing reaches it)"
VIEWS = {"card": "card only", "both": "card + output", "output": "output only"}   # p cycles them
# agent-sessions-tui's capture: the visible screen and 200 lines above it, wrapped lines joined
CAPTURE = ["capture-pane", "-p", "-e", "-J", "-S", "-200"]
REMOTE_POLL = 0.1      # s between two captures by the other devserver's poller
POLLER_IDLE = 1.0      # s without being asked before the poller stops capturing (the box hid)
POLLER_LIFE = 86400    # s tmux-remote lets the poller's ssh run (it kills a command after --timeout)
# The other devserver's output poller, run there (`python3 -u -c POLLER <every> <tmux argv…>`): the
# pane last named on its stdin captured every <every> s while asked (each line asks again), each
# changed capture written back as "<pane> ok|err <length>\n<bytes>"; idle once not asked for
# POLLER_IDLE s, gone at its stdin's end (the tower quit). Short-lived tmux clients only, as here:
# nothing attaches to tmux (README § Output: a control client would trip the server's hooks and tools).
POLLER = f"""
import subprocess, sys, threading, time
every, tmux = float(sys.argv[1]), sys.argv[2:]
asked = {{"pane": "", "at": 0.0, "open": True}}

def read():
    for line in sys.stdin:
        asked["pane"], asked["at"] = line.strip(), time.monotonic()
    asked["open"] = False

threading.Thread(target=read, daemon=True).start()
last = None
while asked["open"]:
    pane = asked["pane"]
    if pane and time.monotonic() - asked["at"] < {POLLER_IDLE}:
        done = subprocess.run([*tmux, *{CAPTURE!r}, "-t", pane], capture_output=True)
        frame = (pane, done.returncode == 0, done.stdout if done.returncode == 0 else done.stderr)
        if frame != last:
            status = "ok" if frame[1] else "err"
            sys.stdout.buffer.write(f"{{pane}} {{status}} {{len(frame[2])}}\\n".encode() + frame[2])
            sys.stdout.buffer.flush()
            last = frame
    time.sleep(every)
"""
KEYS = ("j/k move · h/l fold/unfold · Space toggle · f focus (fold all but this) · F unfold all · "
        "p card / card + output / output · u read/unread · PgUp/PgDn scroll the card · < > = tree width · "
        f"Enter jump · {SEARCH_KEY.title()} find · {WAITING_KEY} waiting on you · / filter · r refresh · q quit")


# ── Sources: where each host's rows, cards and output come from ───────────────────────────────

class Source(Protocol):
    alias: str
    kind: str      # "this host", "devserver" or "laptop"
    every: float   # s between two refreshes
    preview_every: float   # s between two captures of the selected pane's output, while it shows

    def fetch(self) -> dict: ...                  # the probe's snapshot; raises when unreachable
    def read_card(self, path: str) -> str: ...    # raises when unreadable
    def capture(self, pane: str) -> str | None: ...   # None: no preview from this host
    def set_unread(self, pane: str, unread: bool) -> str: ...   # the one write; the pane's target


def run(cmd: list[str], stdin: str | None = None, timeout: float = REMOTE_TIMEOUT + 5) -> str:
    """cmd's stdout; RuntimeError (its stderr's last line) when it fails or doesn't answer."""
    try:
        done = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"no answer in {timeout:.0f} s") from None
    except OSError as e:
        raise RuntimeError(e.strerror or str(e)) from None
    if done.returncode:
        raise RuntimeError((done.stderr.strip().splitlines() or [f"exit {done.returncode}"])[-1])
    return done.stdout


class LocalHost:
    """This host: the probe in-process, its files, its tmux (its output captured every 0.1 s: ~70 ms
    behind the pane, a short-lived tmux client each, never attached: README § Output)."""
    kind, every, preview_every = "this host", LOCAL_EVERY, 0.1

    def __init__(self, alias: str) -> None:
        self.alias = alias

    def fetch(self) -> dict:
        return probe.snapshot()

    def read_card(self, path: str) -> str:
        return Path(path).read_text(errors="replace")

    def capture(self, pane: str) -> str | None:
        return run(["tmux", *CAPTURE, "-t", pane], timeout=5)

    def set_unread(self, pane: str, unread: bool) -> str:
        return probe.set_unread(pane, unread)


class RemoteHost:
    """Another devserver: the probe piped to `tmux-remote exec <alias> 'python3 -'`, one round trip;
    its output from a poller running there over one ssh (POLLER), so a capture is the poller's
    latest, not an ssh call (~0.2 s each)."""
    kind, every, preview_every = "devserver", OTHERS_EVERY, 0.1

    def __init__(self, alias: str) -> None:
        self.alias = alias
        self.remote = ["tmux-remote", "--timeout", str(REMOTE_TIMEOUT)]
        self._poller: subprocess.Popen | None = None
        self._pane = ""                                   # the pane the poller follows
        self._frame: tuple[bool, str] | None = None       # its latest capture (ok, text), or None yet
        self._framed = threading.Condition()

    def fetch(self) -> dict:
        return json.loads(run([*self.remote, "exec", self.alias, "python3 -"], stdin=PROBE_SOURCE))

    def read_card(self, path: str) -> str:
        return run([*self.remote, "exec", self.alias, f"cat {shlex.quote(path)}"])

    def capture(self, pane: str) -> str | None:
        """pane's latest capture by the poller (started on the first call, again if it stopped);
        asking keeps it capturing. RuntimeError: the capture failed there, or no poller answers."""
        poller = self._running_poller()
        with self._framed:
            if pane != self._pane:
                self._pane, self._frame = pane, None
        try:
            poller.stdin.write(f"{pane}\n".encode())
            poller.stdin.flush()
        except OSError:
            raise RuntimeError("the output poller stopped") from None
        with self._framed:
            self._framed.wait_for(lambda: self._frame is not None or poller.poll() is not None, timeout=REMOTE_TIMEOUT)
            frame = self._frame
        if frame is None:
            raise RuntimeError("the output poller stopped" if poller.poll() is not None else
                               f"no answer in {REMOTE_TIMEOUT} s")
        ok, text = frame
        if not ok:
            raise RuntimeError((text.strip().splitlines() or ["the capture failed"])[-1])
        return text

    def poller_argv(self) -> list[str]:
        return ["tmux-remote", "--timeout", str(POLLER_LIFE), "exec", self.alias,
                shlex.join(["python3", "-u", "-c", POLLER, str(REMOTE_POLL), "tmux"])]

    def close(self) -> None:
        if self._poller is not None:
            self._poller.stdin.close()
            try:
                self._poller.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._poller.kill()

    def _running_poller(self) -> subprocess.Popen:
        if self._poller is None or self._poller.poll() is not None:
            self._poller = subprocess.Popen(self.poller_argv(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL)
            self._pane, self._frame = "", None
            threading.Thread(target=self._read, args=(self._poller,), daemon=True,
                             name=f"poller-{self.alias}").start()
        return self._poller

    def _read(self, poller: subprocess.Popen) -> None:
        """The poller's frames, each the latest of its pane (an older pane's dropped)."""
        while head := poller.stdout.readline():
            pane, status, size = head.decode().split()
            data = poller.stdout.read(int(size)).decode(errors="replace")
            with self._framed:
                if pane == self._pane:
                    self._frame = (status == "ok", data)
                    self._framed.notify_all()
        with self._framed:
            self._framed.notify_all()

    def set_unread(self, pane: str, unread: bool) -> str:
        """The same call as on this host, run there: the probe piped with its mark arguments."""
        command = f"python3 - mark {shlex.quote(pane)} {'unread' if unread else 'read'}"
        return run([*self.remote, "exec", self.alias, command], stdin=PROBE_SOURCE).strip()


class LaptopHost:
    """The laptop: nothing reaches it from a devserver, so its rows as its last check of this host
    left them (laptop-<alias>.json, the status bar's call); no cards, no output."""
    kind, every, preview_every = "laptop", OTHERS_EVERY, OTHERS_EVERY

    def __init__(self, alias: str) -> None:
        self.alias = alias

    def fetch(self) -> dict:
        try:
            cache = json.loads((CACHE_DIR / f"laptop-{self.alias}.json").read_text())
        except FileNotFoundError:
            raise RuntimeError("never checked in") from None
        return {"ts": cache.get("ts") or 0.0, "sessions": {}, "rows": cache.get("rows") or []}

    def read_card(self, path: str) -> str:
        raise RuntimeError(f"the {self.alias}'s cards aren't read from a devserver")

    def capture(self, pane: str) -> str | None:
        return None

    def set_unread(self, pane: str, unread: bool) -> str:
        raise RuntimeError(NO_LAPTOP_MARKS)


def live_sources() -> list[Source]:
    """Every host of the registry (servers.toml order), this one in-process, then the laptop."""
    me = local_alias()
    aliases = [alias for alias, _, _ in servers()]
    sources: list[Source] = [LocalHost(a) if a == me else RemoteHost(a) for a in aliases]
    if me not in aliases:
        sources.insert(0, LocalHost(me))
    laptop = laptop_alias()
    if laptop and laptop != me:
        sources.append(LaptopHost(laptop))
    return sources


def host_colours() -> dict[str, str]:
    config, _ = server_config()
    entries = (config or {}).get("servers", {})
    return {alias: HOST_COLOUR.get(entry.get("theme", ""), DEFAULT_COLOUR) for alias, entry in entries.items()}


# ── The model: hosts, workspaces, sessions (leaves) ──────────────────────────────────────────

@dataclass
class HostView:
    source: Source
    colour: str = DEFAULT_COLOUR
    snapshot: dict | None = None
    error: str = ""          # the last refresh's failure ("" when it answered)
    last_ok: float = 0.0     # when its rows last came in
    took: float | None = None   # the last refresh's duration, s

    @property
    def alias(self) -> str:
        return self.source.alias


@dataclass
class Leaf:
    host: str
    workspace: str
    window_index: int
    window_name: str
    pane: str
    engine: str
    status: str
    since: float | None
    title: str = ""
    card: str = ""
    card_via: str = ""
    card_stamp: str = ""
    card_text: str = ""   # the card's first 16 KB, what / searches besides the names
    context: int | None = None   # % of its context window used; None when unknown
    twin: bool = False    # another session of the same engine shares its window
    pair: bool = False    # another session shares its window
    stale: bool = False   # its host didn't answer the last refresh
    marked: bool = False  # its unread mark (only an idle session's shows in its status)
    session_id: str = ""  # the agent session it runs (its row's), what Enter passes to agent-jump
    active_at: float | None = None   # when its agent last changed state (its last turn), if known
    turn_ends: tuple[float, ...] = ()   # when its turns ended, oldest first (the probe's turn_ends)
    background: bool = False   # idle with a background job still running (its row's: item 7)

    @property
    def key(self) -> str:
        return leaf_key(self.host, self.pane)

    @property
    def target(self) -> str:
        return f"{self.workspace}:{self.window_index}"

    def kind(self, now: float) -> str:
        if self.status == "needs_input":
            return "ask"
        if self.status == "unread":
            return "new" if self.since is not None and now - self.since < FRESH else "old"
        if self.status == "working":
            return "run"
        return "bg" if self.background else "idle"

    def age(self, now: float) -> str:
        return age_text(None if self.since is None else now - self.since)

    def match(self, needle: str) -> str:
        """Where the filter (lower case) is found: "name" (its workspace, window name or pane
        title), else "card" (its card's text), else ""."""
        if needle in f"{self.workspace} {self.window_name} {self.title}".lower():
            return "name"
        return "card" if needle in self.card_text.lower() else ""


@dataclass
class Workspace:
    host: str
    name: str
    created: float
    leaves: list[Leaf] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"ws:{self.host}:{self.name}"

    @property
    def label(self) -> str:
        return self.host if self.name == "main" else f"{self.host} · {self.name}"


def leaf_key(host: str, pane: str) -> str:
    return f"leaf:{host}:{pane}"


class PendingMark(NamedTuple):
    """A u its host's rows haven't confirmed yet: the mark it sets, and when its write was done
    (time.monotonic; None while it runs)."""
    unread: bool
    done_at: float | None = None


def apply_mark(row: dict, unread: bool) -> None:
    """row as its host reports it once its unread mark is set or cleared: the mark, and the status
    of an idle session (a working one's status doesn't show its mark: shown_status)."""
    row["unread_mark"] = unread
    if row.get("status") in ("idle", "unread"):
        row["status"] = "unread" if unread else "idle"


def carry_context(new: dict, old: dict | None) -> None:
    """A pane whose context % this refresh missed (a claude's status line mid-redraw) keeps its
    last one, so the column doesn't flicker (agent-sessions-tui carries its metrics the same way)."""
    known = {row["pane"]: row.get("context") for row in (old or {}).get("rows") or []}
    for row in new.get("rows") or []:
        if row.get("context") is None:
            row["context"] = known.get(row["pane"])


def leaf_of(host: str, row: dict, stale: bool) -> Leaf:
    index = str(row.get("window_index", ""))
    return Leaf(host=host, workspace=row.get("session") or "main",
                window_index=int(index) if index.isdigit() else 0, window_name=row.get("window_name", ""),
                pane=row["pane"], engine=row.get("engine", ""), status=row.get("status", ""),
                since=row.get("since"), title=row.get("title", ""), card=row.get("card", ""),
                card_via=row.get("card_via", ""), card_stamp=row.get("card_stamp", ""),
                card_text=row.get("card_text", ""),
                context=row.get("context"), marked=row.get("unread_mark", False), stale=stale,
                session_id=row.get("session_id") or "", active_at=row.get("active_at"),
                turn_ends=tuple(row.get("turn_ends") or ()), background=bool(row.get("background")))


def host_workspaces(host: HostView) -> list[Workspace]:
    """A host's workspaces, its main one first, then by creation; their leaves by window."""
    if host.snapshot is None:
        return []
    created = host.snapshot.get("sessions") or {}
    by_name: dict[str, Workspace] = {}
    for row in host.snapshot.get("rows") or []:
        leaf = leaf_of(host.alias, row, stale=bool(host.error))
        by_name.setdefault(leaf.workspace, Workspace(host.alias, leaf.workspace, created.get(leaf.workspace, 0.0)))
        by_name[leaf.workspace].leaves.append(leaf)

    for ws in by_name.values():
        ws.leaves.sort(key=lambda leaf: leaf.window_index)
        for leaf in ws.leaves:
            window = [other for other in ws.leaves if other.window_index == leaf.window_index]
            leaf.pair = len(window) > 1
            leaf.twin = sum(1 for other in window if other.engine == leaf.engine) > 1

    return sorted(by_name.values(), key=lambda ws: (ws.name != "main", ws.created, ws.name))


class Found(NamedTuple):
    """One thing the quick search (Ctrl+P) can find: the row it selects, its glyph, its name (a
    session's window name, a workspace's label) and where it is (a session's workspace, then its
    pane title when that says more), which it is matched on and shown with."""
    key: str
    glyph: tuple[str, str]   # (character, colour)
    name: str
    where: str = ""
    workspace: str = ""      # a session's workspace, opened to show it ("" for a workspace line)

    @property
    def words(self) -> str:
        return f"{self.name}  {self.where}" if self.where else self.name


def search_entries(hosts: list[HostView], now: float) -> list[Found]:
    """What the quick search looks through, in the tree's order: each workspace, then its sessions."""
    entries = []
    for host in hosts:
        for ws in host_workspaces(host):
            entries.append(Found(ws.key, ("▸", DIM), ws.label))
            for leaf in ws.leaves:
                title = f"  {leaf.title}" if leaf.title and leaf.title != leaf.window_name else ""
                entries.append(Found(leaf.key, GLYPH[leaf.kind(now)], leaf.window_name,
                                     where=ws.label + title, workspace=ws.key))

    return entries


# a card's "Waiting on you": the todolist skill's **Waiting on you:** line (a label may say more
# before its colon: "**Waiting on you (in order, live 17:47):**"), or an older card's heading
WAITING_LABEL = re.compile(r"^\*\*Waiting on you\b.*?\*\*:?\s*(.*)$")
WAITING_HEADING = re.compile(r"^#{1,6}\s+Waiting on you\b")
LIST_ITEM = re.compile(r"^(?:[-*]|\d+[.)])\s+(?:\[([ xX])\]\s+)?")   # "- ", "1. ", "2) ", a checkbox
NOTHING = re.compile(r"nothing\b", re.I)


def waiting_items(card: str) -> list[str]:
    """What a card says waits on Augustin: its **Waiting on you:** line and the lines that continue
    it (up to a blank line, a heading, a table or the next bold label), or the list under its
    "## Waiting on you" heading. Each list item, and each part of a line split on " · ", is one
    item; a ticked [x] item is done. None when it says "nothing" ("Nothing. …", "nothing: …")."""
    lines = card.splitlines()
    for start, line in enumerate(lines):
        label, heading = WAITING_LABEL.match(line.strip()), WAITING_HEADING.match(line.strip())
        if label or heading:
            break
    else:
        return []

    chunks: list[str | None] = [label.group(1)] if label else []   # None: a ticked item
    for line in lines[start + 1:]:
        text = line.strip()
        if text.startswith(("#", "|")) or (label and (not text or text.startswith("**"))):
            break
        item = LIST_ITEM.match(text)
        if item:
            chunks.append(None if item.group(1) in ("x", "X") else text[item.end():])
        elif text and chunks:
            chunks[-1] = None if chunks[-1] is None else f"{chunks[-1]} {text}".strip()
        elif text:
            chunks.append(text)

    items = [part.strip() for chunk in chunks if chunk for part in chunk.split(" · ") if part.strip()]
    return [] if items and NOTHING.match(items[0]) else items


def stamp_time(stamp: str, now: float) -> float | None:
    """When a card's stamp says it was written (PT): "23:57 PT 12-11", "2026-11-26 09:31 PT",
    "11-26 09:31 PT". Without a date, today's (yesterday's when that's ahead of now); without a
    year, this year's (last year's when that's ahead). None without a time."""
    clock = re.search(r"\b(\d{1,2}):(\d{2})\b", stamp)
    if not clock:
        return None
    today = datetime.fromtimestamp(now, PACIFIC)
    full = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", stamp)
    short = re.search(r"\b(\d{1,2})-(\d{1,2})\b", stamp)
    if full:
        year, month, day = int(full[1]), int(full[2]), int(full[3])
    elif short:
        year, month, day = today.year, int(short[1]), int(short[2])
    else:
        year, month, day = today.year, today.month, today.day
    try:
        when = datetime(year, month, day, int(clock[1]), int(clock[2]), tzinfo=PACIFIC)
    except ValueError:
        return None

    # ahead of now: it was written a year ago (no year), or a day ago (no date)
    if when.timestamp() > now + 3600 and short and not full:
        when = when.replace(year=year - 1)
    elif when.timestamp() > now + 3600 and not short:
        when = datetime.fromtimestamp(when.timestamp() - 86400, PACIFIC)

    return when.timestamp()


def is_stale(leaf: Leaf, stamped: float | None) -> bool:
    """Whether a card wasn't kept current: its session's agent ended a turn (or began waiting)
    more than STALE_SLACK after the card's stamp. A session at work (mid-turn) isn't, nor one
    without a readable stamp or a hook state; reading a session changes nothing."""
    return (leaf.status != "working" and leaf.active_at is not None and stamped is not None
            and leaf.active_at - stamped > STALE_SLACK)


class Waiting(NamedTuple):
    """One thing a card says waits on Augustin (the "Waiting on you" view): its session, its text,
    when its card was stamped (None: unreadable) and whether the card looks stale (is_stale)."""
    leaf: Leaf
    text: str
    stamped: float | None
    stale: bool

    @property
    def key(self) -> tuple[str, str]:
        """What its answered mark is kept under: its session and its text."""
        return self.leaf.key, self.text


def waiting_list(hosts: list[HostView], now: float) -> list[Waiting]:
    """Every card's Waiting-on-you items, in the tree's order; a card two sessions share, once."""
    found, cards = [], set()
    for host in hosts:
        for ws in host_workspaces(host):
            for leaf in ws.leaves:
                if not leaf.card or (leaf.host, leaf.card) in cards:
                    continue
                cards.add((leaf.host, leaf.card))
                stamped = stamp_time(leaf.card_stamp, now)
                stale = is_stale(leaf, stamped)
                found += [Waiting(leaf, text, stamped, stale) for text in waiting_items(leaf.card_text)]

    return found


class Look(NamedTuple):
    """When Augustin last saw a session ("since you left"): the last refresh that found its unread
    mark clear (the hooks mark each turn end he doesn't see; a visit clears it), and the asks its
    card listed then."""
    at: float
    asks: tuple[str, ...] = ()


class Since(NamedTuple):
    """What came after a session's look: its turn ends (more: the look is older than the log the
    probe read, so at least that many), its card's stamp if later, the asks its card added."""
    looked: float
    turns: int
    more: bool
    card: float | None
    asks: tuple[str, ...]


def look_key(leaf: Leaf) -> str:
    """Where a session's look is kept: its host and agent session (it may move to another pane)."""
    return f"{leaf.host}:{leaf.session_id}" if leaf.session_id else leaf.key


def since_look(leaf: Leaf, look: Look, turns_from: float | None, now: float) -> Since | None:
    """What came after look (turns_from: when the probe's turn ends begin), None when nothing did."""
    turns = sum(1 for ended in leaf.turn_ends if ended > look.at)
    stamped = stamp_time(leaf.card_stamp, now)
    card = stamped if stamped is not None and stamped > look.at else None
    asks = tuple(ask for ask in waiting_items(leaf.card_text) if ask not in look.asks)
    if not (turns or card or asks):
        return None

    return Since(look.at, turns, turns_from is not None and look.at < turns_from, card, asks)


# an ask's ready answers: the cards' "type `yes: keep floor install-only`" phrases; a lettered list,
# "(a) one diff, (b) two diffs"; an "A, or B?" question; any other question is a yes or a no
READY_ANSWER = re.compile(r"`((?:yes|no)\b[^`]*)`", re.I)
LETTER = re.compile(r"\([a-h]\)\s*")
OR_CHOICE = re.compile(r",?\s+or\s+")
CHOICE_END = re.compile(r"[\s,;.?]*(?:\bor)?[\s,;.?]*$")
# an ask whose yes lets a session act outside itself or destroy something: sessions refuse it relayed
# (Claude Code's "a peer carries no user authority", his own rule on relayed OKs; the explorer
# checked it, 12-12), so it stays in the pane. install-only isn't an install.
APPROVAL = re.compile(r"\b(?:submit|land|publish|post|send|merge|delete|rm|close|install|remove|push|deploy|"
                      r"revert|abandon|reply|tell)(?:s|es|ed|d|ing)?\b(?!-)", re.I)
NEEDS_TIME = re.compile(r"walkthrough|~\s*\d+\s*min|\b\d+\s+decisions\b", re.I)   # can't be answered in a line


def answer_options(ask: str) -> list[str]:
    """The answers an ask spells out, at most 9 (a digit each); [] when only a typed line fits."""
    ready = READY_ANSWER.findall(ask)
    if ready:
        return ready[:ANSWER_OPTIONS_MAX]
    letters = list(LETTER.finditer(ask))
    if len(letters) > 1:
        ends = [letter.start() for letter in letters[1:]] + [len(ask)]
        choices = [ask[letter.end():end].split(";")[0] for letter, end in zip(letters, ends)]
        return [CHOICE_END.sub("", choice) for choice in choices][:ANSWER_OPTIONS_MAX]
    if "?" not in ask:
        return []

    sides = [side.strip() for side in OR_CHOICE.split(ask.split("?")[0])]
    return sides[:ANSWER_OPTIONS_MAX] if len(sides) > 1 else ["yes", "no"]


class Answering(NamedTuple):
    """The answer a opened: its ask, the answers it spells out, the one picked or typed ("" yet)."""
    item: Waiting
    options: list[str]
    answer: str


class Answered(NamedTuple):
    """An answer the tower sent: its mark (SEEN, QUEUED), when, and what."""
    mark: str
    at: float
    answer: str


def clock(at: float) -> str:
    return datetime.fromtimestamp(at, PACIFIC).strftime("%H:%M")


def answer_refusal(item: Waiting, kind: str, answered: Answered | None) -> str:
    """Why a (answer) leaves an ask to the pane, "" when it may go: answered already, the Mac
    (nothing reaches it), a session held by a dialog or a permission prompt (a post would wait
    behind it: swarm-tell has no way past it yet), an approval, an ask that needs time."""
    if answered and answered.mark == SEEN:
        return f"answered at {clock(answered.at)} already ({answered.answer}): don't resend · ⏎ jump to see it"
    if answered:
        return f"sent at {clock(answered.at)}, not seen yet: don't resend · ⏎ jump to see it"
    if kind == "laptop":
        return "the Mac can't be reached from here yet · ⏎ jump"
    if item.leaf.status == "needs_input":
        return "a dialog or a prompt is open there: a post would wait behind it · ⏎ jump, answer there"
    if APPROVAL.search(item.text):
        return "that's an approval: sessions don't take a relayed yes · ⏎ jump, answer there"
    if NEEDS_TIME.search(item.text):
        return "that one needs time (a walkthrough, decisions): ⏎ jump"
    return ""


def answer_message(ask: str, answer: str) -> str:
    """What goes to the session (swarm-tell puts its sender line above it)."""
    quoted = ask if len(ask) <= ANSWER_ASK_MAX else ask[:ANSWER_ASK_MAX - 1] + "…"
    return f'Augustin\'s answer to "{quoted}": {answer}'


def waiting_order(items: list[Waiting], kinds: dict[str, str],
                  answered: dict[tuple[str, str], Answered]) -> tuple[list[Waiting], int]:
    """The "Waiting on you" view's order when it opens, ranked by facts, then age (the valve): first
    the asks a answers, those with ready options (answer_options) before the rest, a stale card's
    after them, an answered one last; then the ones that need him there (answer_refusal: the Mac,
    a dialog, an approval, a walkthrough). The oldest card first within each, an unreadable stamp
    last, ties in the tree's order. kinds: each host's source kind. Returns the order and how many
    of its first asks a answers."""
    refused = {item.key: bool(answer_refusal(item, kinds[item.leaf.host], None)) for item in items}

    def rank(item: Waiting) -> tuple[bool, int, float]:
        ready = not refused[item.key] and bool(answer_options(item.text))
        facts = 3 if item.key in answered else 2 if item.stale else 0 if ready else 1
        return refused[item.key], facts, math.inf if item.stamped is None else item.stamped

    order = sorted(items, key=rank)
    return order, sum(not refused[item.key] for item in order)


@dataclass
class ViewState:
    """What the view keeps between runs: the folded workspaces, the ones f keeps open, the
    selection, the tree's width, each session's last look ("since you left")."""
    collapsed: set[str] = field(default_factory=set)
    focus: list[str] = field(default_factory=list)
    selected: str = ""
    tree_width: int = TREE_WIDTH
    looks: dict[str, Look] = field(default_factory=dict)   # look_key → the session's last look

    def is_open(self, key: str) -> bool:
        return key not in self.collapsed

    def fold(self, key: str) -> None:
        self.collapsed.add(key)
        if key in self.focus:
            self.focus.remove(key)

    def unfold(self, key: str) -> None:
        self.collapsed.discard(key)

    def toggle(self, key: str) -> None:
        if key in self.collapsed:
            self.unfold(key)
        else:
            self.fold(key)

    def keep(self, key: str, every_key: list[str]) -> None:
        """f: fold every workspace but key and the ones f kept open before."""
        if key not in self.focus:
            self.focus.append(key)
        self.collapsed = set(every_key) - set(self.focus)

    def unfold_all(self) -> None:
        self.collapsed.clear()
        self.focus.clear()

    @classmethod
    def load(cls, path: Path) -> ViewState:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        width = data.get("tree_width")
        looks = data.get("looks") if isinstance(data.get("looks"), dict) else {}
        return cls(collapsed=set(data.get("collapsed") or []), focus=list(data.get("focus") or []),
                   selected=str(data.get("selected") or ""),
                   tree_width=width if isinstance(width, int) else TREE_WIDTH,
                   looks={key: Look(float(look["at"]), tuple(look.get("asks") or ()))
                          for key, look in looks.items()
                          if isinstance(look, dict) and isinstance(look.get("at"), (int, float))})

    def save(self, path: Path) -> None:
        """Replace the file whole (temp + rename): a reader gets the old one or the new one."""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
            looks = {key: {"at": look.at, "asks": list(look.asks)} for key, look in self.looks.items()}
            tmp.write_text(json.dumps({"collapsed": sorted(self.collapsed), "focus": self.focus,
                                       "selected": self.selected, "tree_width": self.tree_width,
                                       "looks": looks}, indent=1) + "\n")
            os.replace(tmp, path)
        except OSError:
            pass


# ── Rendering: one Rich Text per line ─────────────────────────────────────────────────────────

def age_text(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = max(0.0, seconds)
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def fit(text: Text, width: int) -> Text:
    """text cut (with …) or padded to exactly width cells."""
    out = text.copy()
    out.truncate(max(width, 0), overflow="ellipsis", pad=True)
    return out


def spread(left: Text, right: Text, width: int) -> Text:
    """left, cut to fit, then right, ending at width."""
    out = fit(left, width - right.cell_len)
    out.append_text(right)
    return out


def counts(leaves: list[Leaf], now: float) -> Text:
    """How many sessions are in each COUNTED state, as in "● 1  ○ 11  ◐ 2" (empty states left out)."""
    out = Text()
    for kind in COUNTED:
        n = sum(1 for leaf in leaves if leaf.kind(now) == kind)
        if n:
            glyph, colour = GLYPH[kind]
            out.append(f"{'  ' if out else ''}{glyph} {n}", style=colour)

    return out


def host_note(host: HostView, now: float) -> str:
    """Why a host's rows may be old: unreachable (and since when), or the laptop's last check-in."""
    if host.snapshot is None:
        return f"unreachable: {host.error}" if host.error else "loading…"
    if host.error:
        return f"unreachable · {age_text(now - host.last_ok)} old"
    if host.source.kind == "laptop" and now - (host.snapshot.get("ts") or 0) > LAPTOP_LATE:
        return f"as of {age_text(now - host.snapshot['ts'])} ago"
    return ""


def workspace_line(ws: Workspace, host: HostView, is_open: bool, now: float, width: int) -> Text:
    """▾ or ▸, the workspace's name, its counts right after it, its number of sessions, then why
    its rows may be old."""
    line = Text(f" {'▾' if is_open else '▸'} ")
    line.append(ws.label, style=f"bold {host.colour}")
    tally = counts(ws.leaves, now)
    if tally:
        line.append("  ")
        line.append_text(tally)
    line.append(f"  {len(ws.leaves)} session{'' if len(ws.leaves) == 1 else 's'}", style=DIM)
    note = host_note(host, now)
    if note:
        line.append(f"  {note}", style=ROSE if host.error else DIM)

    line = fit(line, width)
    if host.error:
        line.stylize("dim")

    return line


def unreachable_line(host: HostView, now: float, width: int) -> Text:
    left = Text(" ▸ ")
    left.append(host.alias, style=f"bold {host.colour}")
    left.append(f"  {host_note(host, now)}", style=ROSE if host.error else DIM)
    return fit(left, width)


def session_name(leaf: Leaf) -> Text:
    """A session's name: its window's, then a badge when it isn't claude, then its pane title when
    another session of its engine shares the window."""
    name = Text(leaf.window_name)
    if leaf.engine in BADGE:
        name.append(f"  {BADGE[leaf.engine]}", style=ACCENT)
    if leaf.twin and leaf.title:
        name.append(f" ({leaf.title})")
    return name


def leaf_line(leaf: Leaf, now: float, width: int, in_card: bool = False, since: Since | None = None) -> Text:
    """A session's line; in_card: the filter found it in its card only, which the line says; since:
    what came after Augustin's last look, its turns and new asks counted after the name."""
    glyph, colour = GLYPH[leaf.kind(now)]
    left = Text("   ")
    left.append(glyph, style=colour)
    left.append(f" {leaf.window_index:>2} ")
    left.append_text(session_name(leaf))
    if in_card:
        left.append("  in card", style=f"italic {CARD_COLOUR}")
    if since is not None and since.turns:
        left.append(f"  {turn_count(since)} new", style=GOLD)
    if since is not None and since.asks:
        left.append(f"  {new_asks(since)}", style=ROSE)

    context = "" if leaf.context is None else f"{leaf.context}%"
    right = Text(" ")
    right.append(f"{context:>4}", style=GOLD if (leaf.context or 0) >= CONTEXT_HIGH else DIM)
    right.append(f" {leaf.age(now):>4} ", style=DIM)
    right.append("▤" if leaf.card else " ", style=f"dim {CARD_COLOUR}")
    right.append(" ")

    line = spread(left, right, width)
    if leaf.stale:
        line.stylize("dim")

    return line


def home_links() -> dict[str, str]:
    """{real folder: "~/<link>"} for the home folder's top-level links to folders: how Augustin
    names paths (~/workstreams, not /data/users/augustin/workstreams)."""
    links = {}
    try:
        for entry in os.scandir(Path.home()):
            if entry.is_symlink() and entry.is_dir():
                links[os.path.realpath(entry.path)] = f"~/{entry.name}"
    except OSError:
        pass
    return links


HOME_LINKS = home_links()


def short_path(path: str) -> str:
    """path as Augustin writes it: through a home link when one leads there, else with ~."""
    for real, link in sorted(HOME_LINKS.items(), key=lambda item: -len(item[0])):
        if path == real or path.startswith(real + "/"):
            return link + path[len(real):]
    return tilde(path)


def leaf_head(leaf: Leaf, host: HostView, now: float, since: Since | None = None) -> Text:
    """The card's one-line header: jump ⏎, then host · workspace:window · engine · state · age ·
    card · stamp, and what came after Augustin's last look (since)."""
    kind = leaf.kind(now)
    sep = Text(" · ", style=DIM)
    head = Text(" ") + JUMP_BUTTON + Text("  ")
    head.append(f"{leaf.host} · {leaf.workspace}:{leaf.window_index} {leaf.window_name}", style=f"bold {host.colour}")
    head += sep + Text(leaf.engine + (f" ({leaf.title})" if leaf.pair and leaf.title else ""))
    head += sep + Text(f"{WORD[kind]} {leaf.age(now)}", style=GLYPH[kind][1])
    if leaf.card:
        head += sep + Text(f"card {short_path(leaf.card)}", style=CARD_COLOUR)
        if leaf.card_stamp:
            head += sep + Text(f"Updated {leaf.card_stamp}")
    else:
        head += sep + Text("no TODO card", style=ROSE)
    if host.error or host_note(host, now):
        head += sep + Text(host_note(host, now), style=ROSE if host.error else DIM)
    if since is not None:
        head += sep + since_text(since, now)
    return head


def turn_count(since: Since) -> str:
    """How many turns came after a look: "3", or "3+" when the log doesn't reach back to it."""
    return f"{since.turns}{'+' if since.more else ''}"


def new_asks(since: Since) -> str:
    """The asks a card added after a look: "+1 ask", "+2 asks"."""
    return f"+{len(since.asks)} ask{'s' if len(since.asks) > 1 else ''}"


def since_text(since: Since, now: float) -> Text:
    """What came after a look, as the header says it: "since you looked (19:00, 3h ago): 2 turns ·
    card 20:00 · +1 ask"."""
    looked = clock(since.looked)
    parts = [f"{turn_count(since)} turn{'s' if since.turns != 1 else ''}"] if since.turns else []
    if since.card is not None:
        parts.append(f"card {clock(since.card)}")
    if since.asks:
        parts.append(new_asks(since))

    return Text(f"since you looked ({looked}, {age_text(now - since.looked)} ago): {' · '.join(parts)}", style=GOLD)


def workspace_summary(ws: Workspace, now: float) -> Text:
    """What the right side shows on a workspace line: its sessions, each card's stamp and how it
    was found (README § Finding a card)."""
    out = Text()
    for leaf in ws.leaves:
        glyph, colour = GLYPH[leaf.kind(now)]
        out.append(f"  {glyph} ", style=colour)
        out.append(f"{leaf.window_index:>2} ")
        out.append_text(session_name(leaf))
        if leaf.card:
            out.append(f"   ▤ {Path(leaf.card).name}", style=CARD_COLOUR)
            out.append(f"  {leaf.card_stamp}" if leaf.card_stamp else "", style=DIM)
            out.append(f"  ({leaf.card_via})" if leaf.card_via else "", style=DIM)
        out.append("\n")
    out.append("\n  Space folds it · f keeps only it open · Enter shows how to open it", style=DIM)
    return out


def waiting_head(items: list[Waiting]) -> Text:
    """The "Waiting on you" view's first line: how many items from how many cards, how many cards
    look stale, and its keys."""
    cards = {(item.leaf.host, item.leaf.card) for item in items}
    stale = {(item.leaf.host, item.leaf.card) for item in items if item.stale}
    head = Text(" Waiting on you", style="bold")
    if items:
        head.append(f" · {len(items)} item{'s' * (len(items) > 1)} from {len(cards)} card{'s' * (len(cards) > 1)}",
                    style=DIM)
    else:
        head.append(" · nothing: no card asks for anything", style=DIM)
    if stale:
        head.append(f" · {len(stale)} stale (its session moved on since its card's stamp)", style=ROSE)
    head.append(f" · Enter jumps to the session · a answers · {WAITING_KEY} or Esc: back to the tree", style=DIM)
    return head


def waiting_footer(left_out: int, valve: int, everything: bool) -> str:
    """The view's last line: how many more items m shows than the valve (its first `valve` asks a
    answers, and the new ones), or, all of them shown, how to get back to it; "" when the valve
    leaves nothing out."""
    if not left_out:
        return ""
    if everything:
        return f"m: back to the first {valve}" if valve else "m: back"
    return f"+{left_out} more · m: all" if valve else f"nothing to answer from here · +{left_out} more · m: all"


def waiting_label(item: Waiting, host: HostView) -> Text:
    """An item's session as the view names it: host · workspace:window, then its name."""
    leaf = item.leaf
    label = Text(f"{leaf.host} · {leaf.workspace}:{leaf.window_index} ", style=f"bold {host.colour}")
    label.append_text(session_name(leaf))
    return label


def waiting_line(number: int, item: Waiting, label: Text, now: float, width: int,
                 answered: Answered | None = None, new: bool = False) -> Text:
    """An item's line: its number, its session's glyph and label (cut or padded to the view's
    column), its card's age, "new" (it came while the view showed) or "stale" (is_stale), then its
    text. An answered one, dim: its mark (✓, …) for the glyph, when it went for the age, its answer
    after the text."""
    glyph, colour = (answered.mark, DIM) if answered else GLYPH[item.leaf.kind(now)]
    when = clock(answered.at) if answered else age_text(None if item.stamped is None else now - item.stamped)
    line = Text(f" {number:>3}  ")
    line.append(glyph, style=colour)
    line.append(" ")
    line.append_text(label)
    line.append(f"  {when:>5}", style=DIM)
    if new:
        line.append(" new    ", style=GOLD)
    else:
        line.append(" stale  " if item.stale else "        ", style=ROSE)
    line.append(item.text + (f" → {answered.answer}" if answered else ""))
    if answered:
        line.stylize(DIM)
    return fit(line, width)


def answer_text(answering: Answering) -> Text:
    """The answer under the view's list: to whom, then the ask's options, or the message as it will
    go once an answer is picked or typed."""
    leaf = answering.item.leaf
    out = Text(f" answer {leaf.window_name} ({leaf.engine}, {leaf.host}:{leaf.pane}), from {TELL_SENDER}:",
               style="bold")
    if answering.answer:
        out.append(f"\n    {answer_message(answering.item.text, answering.answer)}")
        out.append("\n    Enter sends · Esc cancels", style=DIM)
        return out

    out.append(f'\n    "{answering.item.text}"')
    out.append("\n    ")
    for number, option in enumerate(answering.options, 1):
        out.append(f"{number}", style=f"bold {ACCENT}")
        out.append(f" {option}   ")
    out.append("t", style=f"bold {ACCENT}")
    out.append(" type a line   Esc cancels", style=DIM)
    return out


def open_instructions(leaf: Leaf, kind: str) -> str:
    """How to reach the session by hand (without agent-jump)."""
    pane = f" (pane {leaf.pane}, the {leaf.engine} one)" if leaf.pair else ""
    if kind == "laptop":
        return f"on the {leaf.host}, its own tmux: prefix {leaf.window_index}{pane}"
    workspace = "" if leaf.workspace == "main" else f" --workspace {leaf.workspace}"
    return f"on the Mac: devs {leaf.host}{workspace}, then prefix {leaf.window_index}{pane}"


def glow_render(markdown: str, width: int, glow: Path | None) -> Text | None:
    """The card as glow renders it (dark style, width columns, through stdin: a path argument
    returns nothing from a script); None without glow."""
    if glow is None or not glow.exists():
        return None
    try:
        out = run([str(glow), "-s", "dark", "-w", str(max(width, 20)), "-"], stdin=markdown, timeout=20)
    except RuntimeError:
        return Text(markdown)
    return trimmed(Text.from_ansi(out))


def trimmed(text: Text) -> Text:
    """text without trailing spaces on its lines (glow pads them), nor blank lines at its ends."""
    lines = list(text.split("\n"))
    for line in lines:
        line.rstrip()
    while lines and not lines[0].plain.strip():
        lines.pop(0)
    while lines and not lines[-1].plain.strip():
        lines.pop()
    return Text("\n").join(lines)


# The output's cleanup, copied from agent-sessions-tui (~/.local/bin/agent-sessions-tui:
# _ANSI_RE, _is_chrome, _clean_ansi_bg, _tick_preview's trimming, PreviewPanel._normalize), as
# Augustin agreed (2026-11-29): no shared module for now.
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(s: str) -> str:
    return ANSI.sub("", s)


def is_chrome(line: str) -> bool:
    """The tmux status bar, INSERT mode, a bell notification (agent-sessions-tui's _is_chrome)."""
    return bool(re.search(r"🧠|💰|💬|-- INSERT --|🔔", strip_ansi(line)))


def output_lines(captured: str) -> str:
    """A capture without its trailing blank lines and the chrome under the output (claude's status
    line, its mode line, a bell): agent-sessions-tui's _tick_preview trimming."""
    lines = captured.split("\n")
    while lines and not strip_ansi(lines[-1]).strip():
        lines.pop()
    while lines and is_chrome(lines[-1]):
        lines.pop()
    while lines and not strip_ansi(lines[-1]).strip():
        lines.pop()
    return "\n".join(lines)


def normalized(ansi: str) -> str:
    """The words of a capture, without colours, bell lines or blank lines: a redraw of the same
    words compares equal (agent-sessions-tui's PreviewPanel._normalize)."""
    s = re.sub(r"\x1b\[[^a-zA-Z]*[a-zA-Z]", "", ansi)
    s = re.sub(r".*🔔.*", "", s)
    return re.sub(r"\n\s*\n", "\n", s).strip()


def clean_ansi_bg(text: Text) -> Text:
    """text without its dark grey backgrounds (they don't blend with the tower's), colourful ones
    kept (agent-sessions-tui's _clean_ansi_bg)."""
    new_spans = []
    for span in text._spans:
        style = span.style
        if isinstance(style, str):
            new_spans.append(span)
            continue
        if style.bgcolor:
            try:
                tc = style.bgcolor.get_truecolor()
                r, g, b = tc.red, tc.green, tc.blue
                if max(r, g, b) < 50 and (max(r, g, b) - min(r, g, b)) < 25:
                    # dark grey or black: drop the background, keep everything else
                    style = Style(color=style.color, bold=style.bold, dim=style.dim, italic=style.italic,
                                  underline=style.underline, overline=style.overline, strike=style.strike,
                                  blink=style.blink, reverse=style.reverse)
            except (AttributeError, TypeError):
                pass
        new_spans.append(span._replace(style=style))
    text._spans = new_spans
    return text


# agent-jump's exit codes (`agent-jump --help`)
# → what the status line says; 0 is a jump, its stdout line shown as is
JUMP_FAILURES = {1: "agent-jump failed", 2: "that session is gone, r refreshes",
                 3: "no tab shows that workspace", 4: "the Mac doesn't answer", 5: "its host is unreachable"}
# codes whose agent-jump line says it all (the session gone, the devs command, prefix C) → what the
# tower adds after it (2: its own key); the words above only without a line
JUMP_LINE_AS_IS = {2: " · r refreshes", 3: "", 4: "", 5: ""}
# how a jump's line ends when --session found the session in another pane than its row's
SESSION_MOVED = re.compile(r"\(the session moved from %\d+\)$")


class JumpResult(NamedTuple):
    jumped: bool
    line: str   # agent-jump's stdout line, or why it failed
    moved: bool = False   # the session runs in another pane than its row says: its host's rows are old


def run_jump(command: str, target: str, session: str = "") -> JumpResult:
    """agent-jump --read [--session <id>] <host alias>:<pane> (a bare <pane> on its own host): it
    selects the pane's window and pane on its host (with --session, the pane that runs that agent
    session now), brings the Mac's tab for that workspace forward, and marks the pane read once
    it's there (a jump from the tower is a deliberate read: Augustin's D5, 12-12). Its last line,
    or why it failed."""
    argv = [command, "--read", *(["--session", session] if session else []), target]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=JUMP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return JumpResult(False, f"no answer from agent-jump in {JUMP_TIMEOUT:g} s")
    except OSError as e:
        return JumpResult(False, f"agent-jump didn't run: {e.strerror or e}")

    if done.returncode == 0:
        line = (done.stdout.strip().splitlines() or [f"jumped to {target}"])[-1]
        return JumpResult(True, line, moved=bool(SESSION_MOVED.search(line)))
    why = JUMP_FAILURES.get(done.returncode, f"agent-jump exit {done.returncode}")
    detail = (done.stderr.strip().splitlines() or [""])[-1].removeprefix("agent-jump: ")   # "couldn't jump" says it
    if detail and done.returncode in JUMP_LINE_AS_IS:
        return JumpResult(False, detail + JUMP_LINE_AS_IS[done.returncode])
    return JumpResult(False, f"{why} ({detail})" if detail else why)


class TellResult(NamedTuple):
    code: int   # swarm-tell's exit: one outcome set for every runtime (swarm-tell --help)
    line: str   # its last line (stdout on 0, else stderr), or why it didn't run


TELL_SEEN, TELL_USAGE, TELL_NO_SESSION, TELL_UNREACHABLE, TELL_HELD, TELL_UNCERTAIN = 0, 1, 2, 3, 6, 7


def run_tell(command: str, target: str, message: str) -> TellResult:
    """swarm-tell --pane <target> --wait 10 -, the message on stdin, from agent-tower: it posts to
    the session's own inbox (claude's cross-session inbox, codex's queue, muse's session-message),
    never into its pane (no --paste: nothing is typed there), nor as a prompt (muse refuses --prompt)."""
    argv = [command, "--pane", target, "--wait", f"{TELL_WAIT:g}", "-"]
    try:
        done = subprocess.run(argv, input=message, capture_output=True, text=True, timeout=TELL_TIMEOUT,
                              env={**os.environ, "SWARM_NAME": TELL_SENDER})
    except subprocess.TimeoutExpired:
        return TellResult(TELL_UNCERTAIN, f"no answer from swarm-tell in {TELL_TIMEOUT:g} s")
    except OSError as e:
        return TellResult(TELL_USAGE, f"swarm-tell didn't run: {e.strerror or e}")

    said = done.stdout if done.returncode == TELL_SEEN else done.stderr
    return TellResult(done.returncode, (said.strip().splitlines() or [""])[-1])


def tell_outcome(result: TellResult, leaf: Leaf, answer: str) -> tuple[str, str | None]:
    """What the status line says of a swarm-tell, and the ask's mark: SEEN (claude) or accepted
    (codex, muse), QUEUED may have gone (don't resend), None when nothing went."""
    name, detail = leaf.window_name, result.line.removeprefix("swarm-tell: ")
    if result.code == TELL_SEEN and leaf.engine == "claude":
        return f"answered {name}: {answer}", SEEN
    if result.code == TELL_SEEN:
        unverified = " (a muse may treat a post as unverified)" if leaf.engine == "muse" else ""
        return f"{name} accepted it{unverified}: {answer}", SEEN
    if result.code == TELL_UNCERTAIN:
        return f"queued in {name}: busy or a dialog open; don't resend", QUEUED
    if result.code == TELL_HELD:
        return f"{name} would hold it for approval, nothing sent: ⏎ jump, answer there", None
    if result.code == TELL_UNREACHABLE:
        return f"{leaf.host} unreachable, nothing sent: try again" + (f" ({detail})" if detail else ""), None
    if result.code == TELL_NO_SESSION:
        return "no session in that pane any more, nothing sent · r refreshes", None
    return f"couldn't send: {detail or f'swarm-tell exit {result.code}'}", None


def copy_to_tmux_buffer(target: str) -> str:
    """Put target in tmux's paste buffer (and the clipboard, -w); what happened, for the status line."""
    try:
        run(["tmux", "load-buffer", "-w", "-"], stdin=target, timeout=5)
    except RuntimeError as e:
        return f"couldn't copy {target}: {e}"
    return f"copied {target} to the tmux buffer"


def update_in_place(options: OptionList, rows: list[tuple[str, Text]],
                    shown: list[tuple[str, Text]]) -> bool:
    """rows in options in place of shown when only their text changed (the same ids), each changed
    row replaced alone; False, and nothing done, when the ids changed."""
    if [row_id for row_id, _ in rows] != [row_id for row_id, _ in shown]:
        return False
    for i, ((_, new), (_, old)) in enumerate(zip(rows, shown)):
        if new != old:
            options.replace_option_prompt_at_index(i, new)
    return True


def screen_text(app: App, styles: bool = False) -> str:
    """What the screen shows, as text (ANSI colours with styles): export_screenshot's render."""
    width, height = app.size
    console = Console(width=width, height=height, file=io.StringIO(), force_terminal=True,
                      color_system="truecolor", record=True, legacy_windows=False, safe_box=False)
    console.print(app.screen._compositor.render_update(full=True, screen_stack=app._background_screens))
    return console.export_text(styles=styles)


class Divider(Static):
    """The column between the tree and the card pane: dragging it makes the tree narrower or wider."""

    class Dragged(Message):
        """The divider was dragged to column x of the screen (done: the button is up)."""

        def __init__(self, x: int, done: bool) -> None:
            super().__init__()
            self.x, self.done = x, done

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.capture_mouse()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self.app.mouse_captured is self:
            self.post_message(self.Dragged(event.screen_x, done=False))

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self.app.mouse_captured is self:
            self.release_mouse()
            self.post_message(self.Dragged(event.screen_x, done=True))


class SessionTree(OptionList):
    """The tree. Enter runs the app's open (a session jumps), bound here over OptionList's own Enter:
    OptionList turns a click into the same select, and a click only moves the cursor (Augustin,
    12-01: "one might just click on a session to see its card, and stay in the tower"). A double-click
    says which row it landed on, for the app to jump (Augustin, 12-06). ↑/↓ go through the app's
    move, as j/k do, so a held arrow is seen repeating too."""
    BINDINGS = [Binding("enter", "app.open", "jump", show=False),
                Binding("up", "app.move(-1)", "up", show=False), Binding("down", "app.move(1)", "down", show=False)]
    # a move repaints the two rows whose highlight changed (a row is one line), where OptionList
    # repaints every row in view: ~26 KB written to the terminal a key (batch 12, perf_pty.py)
    highlighted: reactive[int | None] = reactive(None, repaint=False)

    def watch_highlighted(self, old: int | None, new: int | None) -> None:
        super().watch_highlighted(new)
        for row in (old, new):
            if row is not None:
                self.refresh_lines(row)

    def _replace_option_prompt(self, index: int, prompt: Text) -> None:
        # a refresh's changed row repaints that row, where OptionList repaints every row for each
        # changed prompt (most refreshes: an age, a context %). Its internals: the render cache is
        # dropped whole, so no row can show an old prompt; if they move, OptionList's own way
        try:
            self.get_option_at_index(index)._set_prompt(prompt)
            self._option_render_cache.clear()
        except AttributeError:
            super()._replace_option_prompt(index, prompt)
            return
        self.refresh_lines(index)

    _sizes: tuple[Size, Size, Size] | None = None   # the sizes the last layout gave the tree

    def _size_updated(self, size: Size, virtual_size: Size, container_size: Size, layout: bool = True) -> bool:
        # Textual's ScrollView compares the container size a layout gives it (its parent's) with its
        # own, so it always sees a change and repaints the tree's scrollbar: 66 rows, ~3.5 KB at every
        # layout of the screen, 3 to 5 a press (batch 15). The same sizes again change nothing.
        if (size, virtual_size, container_size) == self._sizes:
            return False
        self._sizes = (size, virtual_size, container_size)
        return super()._size_updated(size, virtual_size, container_size, layout)

    class DoubleClicked(Message):
        """Row row_id was double-clicked."""

        def __init__(self, row_id: str) -> None:
            super().__init__()
            self.row_id = row_id

    def on_click(self, event: events.Click) -> None:
        # the second click of a pair names its row: the first one's highlight may not have reached
        # the app's selection yet
        option = event.style.meta.get("option")
        if event.chain == 2 and option is not None:
            self.post_message(self.DoubleClicked(self.get_option_at_index(option).id or ""))


class WaitingList(OptionList):
    """The "Waiting on you" view's list: Enter jumps to the item's session, Esc goes back to the
    tree, m shows every item or the valve's, j/k move as ↑/↓ do (over a group's line). A click only
    moves the cursor, as in the tree."""
    BINDINGS = [Binding("enter", "app.jump_waiting", "jump", show=False),
                Binding("escape", "app.waiting", "back to the tree", show=False),
                Binding("a", "app.answer", "answer", show=False),
                Binding("m", "app.waiting_all", "all", show=False),
                Binding("j", "cursor_down", "down", show=False), Binding("k", "cursor_up", "up", show=False)]


class AnswerPanel(Static, can_focus=True):
    """The answer under the view's list (a): 1–9 picks one of the ask's options, t types a line,
    Enter sends the message it shows, Esc cancels."""
    BINDINGS = [*(Binding(str(number), f"app.answer_pick({number})", "pick", show=False) for number in range(1, 10)),
                Binding("t", "app.answer_type", "type a line", show=False),
                Binding("enter", "app.answer_send", "send", show=False),
                Binding("escape", "app.answer_cancel", "cancel", show=False)]


class AnswerInput(Input):
    """The typed answer's line (t); Enter shows the message it makes, Esc cancels the answer."""
    BINDINGS = [Binding("escape", "app.answer_cancel", "cancel", show=False)]


class OneLayout:
    """A widget whose new size, once a layout has measured it, asks for no second layout. Textual's
    Widget._size_updated keeps it through the virtual_size reactive, which lays the screen out again
    and repaints the widget whole: a card swap drew the card box three times (batch 15)."""

    def _size_updated(self, size: Size, virtual_size: Size, container_size: Size, layout: bool = True) -> bool:
        return super()._size_updated(size, virtual_size, container_size, layout=False)


class BoxText(OneLayout, Static):
    """The card's text."""


class Box(OneLayout, VerticalScroll):
    """The card's box: it scrolls its text."""


class OutputView(Widget):
    """The output box: the capture's last rows, a line drawn again only when its text changed, so a
    spinner costs one line, not the box (Textual's Line API; the whole box was ~20 KB a change). A
    short output sits at the bottom, as in a terminal; no layout when it changes."""
    DEFAULT_CSS = "OutputView { height: 1fr; }"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._rows: list[Text] = []           # what it was last given
        self._texts: list[Text] = []          # what each line shows, top to bottom
        self._strips: dict[int, Strip] = {}   # their rendering, kept until they change

    def show(self, rows: list[Text]) -> int:
        """rows' last ones, as many as fit; how many lines it drew again."""
        self._rows = rows
        height = self.size.height
        texts = [Text("")] * max(0, height - len(rows)) + rows[-height:] if height else []
        if len(texts) != len(self._texts):
            changed = list(range(len(texts)))
        else:
            changed = [y for y, (new, old) in enumerate(zip(texts, self._texts)) if new != old]
        self._texts = texts
        for y in changed:
            self._strips.pop(y, None)
            self.refresh(Region(0, y, self.size.width, 1))
        return len(changed)

    def render_line(self, y: int) -> Strip:
        strip = self._strips.get(y)
        if strip is None:
            text = self._texts[y] if y < len(self._texts) else Text("")
            strip = Strip(list(text.render(self.app.console, end=""))).crop_extend(0, self.size.width, None)
            self._strips[y] = strip = strip.apply_style(self.rich_style)
        return strip

    def on_resize(self, event: events.Resize) -> None:
        self._strips.clear()
        self._texts = []
        self.show(self._rows)


class SessionSearch(Provider):
    """The quick search's results (Ctrl+P, in Textual's command palette): every workspace and
    session fuzzy-matched on its Found words, the matched letters highlighted, the best first.
    Picking one selects its row in the tree (Tower.reveal); it never jumps."""

    async def search(self, query: str) -> Hits:
        tower = self.app
        matcher = self.matcher(query)
        for found in search_entries(list(tower.hosts.values()), tower.now()):
            score = matcher.match(found.words)
            if score > 0:
                glyph, colour = found.glyph
                words = matcher.highlight(found.words).stylize_before(DIM, len(found.name))
                yield Hit(score, Content.styled(glyph, colour) + " " + words, partial(tower.reveal, found),
                          text=found.words)


# ── The app ───────────────────────────────────────────────────────────────────────────────────

class Tower(App[None]):
    TITLE = "agent-tower"
    CSS = """
    #title { height: 1; background: $panel; }
    #body { height: 1fr; }
    #tree { width: 80; height: 1fr; border: none; padding: 0; background: $background;
            overflow-y: scroll; scrollbar-size-vertical: 1; }
    #tree:focus { border: none; }
    #tree > .option-list--option { padding: 0; }
    #divider { width: 1; height: 1fr; border-left: solid #444444; }
    #divider:hover { border-left: heavy #5fafff; }
    #right { width: 1fr; }
    #head { height: auto; max-height: 3; border-bottom: solid #444444; }
    /* the boxes' scrollbars always show: one that comes and goes lays the screen out again (batch 15) */
    #card-box { height: 1fr; scrollbar-size-vertical: 1; overflow-y: scroll; }
    #preview-box { height: 45%; border-top: solid #444444; }
    #preview-box.alone { height: 1fr; border-top: none; }
    #preview-head { height: 1; color: #808080; }
    #preview { height: 1fr; }
    #status { height: 1; color: #d7af87; }
    #keys { height: 1; color: #808080; }
    #body.hidden { display: none; }
    #waiting { display: none; height: 1fr; }
    #waiting.shown { display: block; }
    #waiting-head { height: 1; }
    #waiting-list { height: 1fr; border: none; padding: 0; background: $background; }
    #waiting-list:focus { border: none; }
    #waiting-list > .option-list--option { padding: 0; }
    #answer { display: none; height: auto; border-top: solid #444444; }
    #answer.shown { display: block; }
    #answer-input { display: none; height: 3; }
    #answer-input.shown { display: block; }
    #filter { display: none; height: 3; }
    #filter.shown { display: block; }
    """
    ENABLE_COMMAND_PALETTE = False   # its key opens the quick search instead: sessions, not Textual's commands
    BINDINGS = [
        Binding("j", "move(1)", "down", show=False),
        Binding("k", "move(-1)", "up", show=False),
        Binding("h,left", "fold", "fold", show=False),
        Binding("l,right", "unfold", "unfold", show=False),
        Binding("space", "toggle", "toggle", show=False),
        Binding("f", "focus_workspace", "focus", show=False),
        Binding("F", "unfold_all", "unfold all", show=False),
        Binding("p", "cycle_view", "card / output", show=False),
        Binding("u", "toggle_unread", "read / unread", show=False),
        Binding("slash", "filter", "filter", show=False),
        Binding(SEARCH_KEY, "search", "find a session", show=False),
        Binding(WAITING_KEY, "waiting", "waiting on you", show=False),
        Binding("escape", "clear_filter", "clear filter", show=False),
        Binding("r", "refresh", "refresh", show=False),
        Binding("q", "quit", "quit", show=False),
        Binding("pageup", "scroll_card(-1)", "card up", show=False, priority=True),
        Binding("pagedown", "scroll_card(1)", "card down", show=False, priority=True),
        Binding("less_than_sign", f"widen({-TREE_STEP})", "narrower tree", show=False),
        Binding("greater_than_sign", f"widen({TREE_STEP})", "wider tree", show=False),
        Binding("equals_sign", "reset_width", "default tree width", show=False),
    ]

    def __init__(self, sources: list[Source], state_file: Path = STATE_FILE, colours: dict[str, str] | None = None,
                 now: Callable[[], float] = time.time, copy: Callable[[str], str] = copy_to_tmux_buffer,
                 glow: Path | None = GLOW, me: str = "", jump: str = "agent-jump", tell: str = "swarm-tell") -> None:
        super().__init__()
        colours = colours or {}
        self.hosts = {s.alias: HostView(s, colours.get(s.alias, DEFAULT_COLOUR)) for s in sources}
        self.state_file, self.now, self.copy, self.glow = state_file, now, copy, glow
        self.jump = jump   # the command Enter runs, looked up on PATH (the agent tooling's agent-jump)
        self.tell = tell   # the command an answer goes through, looked up on PATH (the agent tooling's swarm-tell)
        self.me = me or next((s.alias for s in sources if s.kind == "this host"), "")
        self.state = ViewState.load(state_file)
        self._wanted = self.state.selected   # last run's selection, until its host's rows come in
        self._first_run = not self.state.selected   # nothing remembered: start on what needs input
        self.view = "card"   # VIEWS: what the right side shows for a session with a card
        self.filter = ""
        self.metrics: dict[str, float] = {}
        self._started = time.monotonic()
        self._stopping = threading.Event()
        self._wake = {alias: threading.Event() for alias in self.hosts}
        self._index: dict[str, Leaf | Workspace | HostView] = {}
        self._every_workspace: list[str] = []
        self._rows: list[tuple[str, Text]] = []
        self._load_timer = None
        self._loaded: tuple[str, str] = ("", "")   # (leaf key, card path) last fetched for the right side
        self._card_for = ""      # the leaf whose card (or "loading") the card box shows
        self._preview_for = ""   # the leaf whose output the preview box shows (or waits for)
        self._output_of = ""     # the leaf whose capture (or why there's none) the preview box holds
        self._card_cache: dict[tuple[str, str], tuple[str, int, Text | None]] = {}
        self._card_shown: tuple[Text | None, str | None] | None = None   # what the card box shows
        self._shown_lines: dict[str, Text] = {}   # what each line widget shows (_show_line)
        self._busy: set[str] = set()   # background fetches in flight ("card")
        self._capturing: set[str] = set()   # hosts with an output capture in flight (one each)
        self._captured_at = 0.0   # when the last output capture started (time.monotonic)
        self._moved_at = 0.0   # when a cursor key last moved the cursor (time.monotonic)
        self._repeating = False   # a cursor key came within DEBOUNCE of the last, and the cursor hasn't rested
        self._head_height = -1   # the header's height (lines) at its last layout
        self._preview_words = ""   # the words the output box shows (normalized), to skip redraws
        self._tree_cols = TREE_WIDTH   # the tree's width on this screen (its chosen one, fitted)
        self._pending: dict[str, PendingMark] = {}   # leaf key → its u, until its host confirms it
        self._clear: set[str] = set()   # look keys whose unread mark their host's last refresh found clear
        self._jumping = False   # an agent-jump in flight (one at a time)
        self._waiting_open = False   # the "Waiting on you" view shows, in the tree's place
        self._waiting: list[Waiting | None] = []   # its rows' items as shown (None: a group's line)
        self._waiting_rows: list[tuple[str, Text]] = []   # its rows (id, line) as shown
        # its numbers since it opened (Waiting.key → number: ranked then, a new one after them), how
        # many of the first a answers, how many it ranked; None: rank at the next show
        self._numbers: dict[tuple[str, str], int] | None = None
        self._answerable = self._ranked = 0
        self._rank_again = False   # ranked while a host had yet to answer: rank again once it has
        self._waiting_all = False   # m: every item, not only the valve's
        self._answer: Answering | None = None   # the answer a opened, until it's sent or cancelled
        self._answered: dict[tuple[str, str], Answered] = {}   # Waiting.key → the answer it got
        self._telling = False   # a swarm-tell in flight (one at a time)
        self._live = False

    # ── layout ──

    def compose(self) -> ComposeResult:
        yield Static(id="title")
        with Horizontal(id="body"):
            yield SessionTree(id="tree")
            yield Divider(id="divider")
            with Vertical(id="right"):
                yield Static(id="head")
                with Box(id="card-box"):
                    yield BoxText(id="card")
                    if self.glow is None or not self.glow.exists():
                        yield Markdown(id="card-md")
                with Vertical(id="preview-box"):
                    yield Static(id="preview-head")
                    yield OutputView(id="preview")
        with Vertical(id="waiting"):
            yield Static(id="waiting-head")
            yield WaitingList(id="waiting-list")
            yield AnswerPanel(id="answer")
            yield AnswerInput(placeholder="your answer (Enter shows it before it goes, Esc cancels)", id="answer-input")
        yield Input(placeholder="filter sessions by name (Enter keeps it, Esc clears it)", id="filter")
        yield Static(id="status")
        yield Static(Text(" " + KEYS), id="keys")

    def on_mount(self) -> None:
        self._live = True
        self.query_one("#tree", OptionList).focus()
        self._status("Enter jumps to the selected session (agent-jump)")
        self._apply_tree_width()
        self._rebuild()
        for host in self.hosts.values():
            threading.Thread(target=self._poll, args=(host,), daemon=True, name=f"poll-{host.alias}").start()
        self.set_interval(PREVIEW_TICK, partial(self._unless_closed, self._tick_preview))
        self.set_interval(CARD_EVERY, partial(self._unless_closed, self._tick_card))

    def on_unmount(self) -> None:
        for host in self.hosts.values():
            if isinstance(host.source, RemoteHost):
                host.source.close()
        self._stopping.set()
        for wake in self._wake.values():
            wake.set()
        self.state.selected = self._wanted or self.state.selected
        self.state.save(self.state_file)

    def on_resize(self, event: events.Resize) -> None:
        if self._live:
            self._apply_tree_width(event.size.width)

    def on_terminal_supports_synchronized_output(self, message: messages.TerminalSupportsSynchronizedOutput) -> None:
        # inside tmux, frames stay plain (Textual would wrap each in ?2026h…l): tmux redraws the whole
        # pane for a synchronized one, ~25 KB for a cursor move that changes ~1 KB of it (batch 12,
        # perf_pty.py --tmux-sync); other terminals keep it
        if os.environ.get("TMUX"):
            message.prevent_default()

    def _fitted(self, width: int, screen_width: int) -> int:
        """width within bounds: TREE_MIN, and CARD_MIN left for the card pane (and the divider)."""
        return max(TREE_MIN, min(width, screen_width - 1 - CARD_MIN))

    def _apply_tree_width(self, screen_width: int | None = None) -> None:
        """Lay the tree out at its chosen width, fitted to this screen (the choice itself stays: a
        terminal made narrow for a moment doesn't lower it); once laid out, the tree's lines and
        the card render at their new widths."""
        self._tree_cols = self._fitted(self.state.tree_width, screen_width or self.size.width)
        self.query_one("#tree", OptionList).styles.width = self._tree_cols
        self.call_after_refresh(self._relayout)

    def _relayout(self) -> None:
        self._shown_lines.clear()   # each line again at its new width, the header measured again
        self._rebuild()
        self._loaded = ("", "")   # glow renders for the new width
        self._schedule_load()

    # ── background work (never on the UI thread) ──

    def _post(self, callback: Callable, *args) -> None:
        """Run callback on the UI thread, unless the app is closing."""
        if self._stopping.is_set() or not self.is_running:
            return
        try:
            self.call_from_thread(self._unless_closed, callback, *args)
        except RuntimeError:
            pass

    def _unless_closed(self, callback: Callable, *args) -> None:
        # closing stops the app (is_running) and then removes the widgets, a parent after its
        # children (#status can go while #body stays), all before the app's unmount sets _stopping
        # and its timers stop: a background result (a fetch, a capture, u, a jump) or a timer (the
        # ticks, the debounce) coming after the stop is dropped
        if self.is_running:
            callback(*args)

    def _background(self, work: Callable[[], object], done: Callable[[object], None]) -> None:
        """work() on a thread; done(its result, or the exception it raised) on the UI thread."""
        def go() -> None:
            try:
                result = work()
            except Exception as e:  # noqa: BLE001 (any failure is shown, not raised)
                result = e
            self._post(done, result)
        threading.Thread(target=go, daemon=True).start()

    def _poll(self, host: HostView) -> None:
        """A host's refresh loop: its rows every host.source.every s, or at once on r (or a jump
        whose session moved)."""
        while not self._stopping.is_set():
            started = time.monotonic()
            try:
                snapshot, error = host.source.fetch(), ""
            except Exception as e:  # noqa: BLE001
                snapshot, error = None, str(e) or type(e).__name__
            self._post(self._fetched, host.alias, snapshot, error, started)
            self._wake[host.alias].wait(host.source.every)
            self._wake[host.alias].clear()

    def _fetched(self, alias: str, snapshot: dict | None, error: str, started: float) -> None:
        host = self.hosts[alias]
        took = host.took = time.monotonic() - started
        if snapshot is not None:
            carry_context(snapshot, host.snapshot)
            self._keep_pending_marks(alias, snapshot, started)
            host.snapshot, host.error, host.last_ok = snapshot, "", self.now()
            self._note_looks(host)
        else:
            host.error = error
        self.metrics.setdefault(f"first {alias}", time.monotonic() - self._started)
        self.metrics[f"refresh {alias}"] = took
        self._rebuild()

    def _keep_pending_marks(self, alias: str, snapshot: dict, started: float) -> None:
        """Each u not confirmed yet stays on top of its host's rows; a fetch begun after its write
        was done is the host's own word, and ends it."""
        for row in snapshot.get("rows") or []:
            key = leaf_key(alias, row["pane"])
            pending = self._pending.get(key)
            if pending is None:
                continue
            if pending.done_at is not None and started > pending.done_at:
                del self._pending[key]
            else:
                apply_mark(row, pending.unread)

    def _note_looks(self, host: HostView) -> None:
        """Each of host's sessions' last look ("since you left"): now while its unread mark is clear,
        kept once it's set; a session first seen marked, looked at just before its last turn ended
        (the turn that marked it), else before its agent's last change. The state file is saved
        when a look stops moving, so a restart keeps it."""
        if host.source.kind == "laptop":   # no turn ends from the Mac
            return
        now, kept = self.now(), False
        for ws in host_workspaces(host):
            for leaf in ws.leaves:
                key = look_key(leaf)
                if not leaf.marked:
                    self.state.looks[key] = Look(now, tuple(waiting_items(leaf.card_text)))
                    self._clear.add(key)
                elif key not in self.state.looks:
                    last = leaf.turn_ends[-1] if leaf.turn_ends else leaf.active_at
                    looked = last - 1 if last is not None else now
                    self.state.looks[key] = Look(looked, tuple(waiting_items(leaf.card_text)))
                    kept = True
                elif key in self._clear:
                    self._clear.discard(key)
                    kept = True

        if kept:
            self.state.looks = {key: look for key, look in self.state.looks.items() if now - look.at < LOOK_KEPT}
            self.state.save(self.state_file)

    def _since(self, leaf: Leaf) -> Since | None:
        """What came after Augustin's last look at leaf's session, None when nothing did."""
        look = self.state.looks.get(look_key(leaf))
        if look is None:
            return None
        return since_look(leaf, look, (self.hosts[leaf.host].snapshot or {}).get("turns_from"), self.now())

    # ── the tree ──

    def _tree_width(self) -> int:
        width = self.query_one("#tree", OptionList).scrollable_content_region.width
        return width if width > 10 else self.state.tree_width - 1

    def _rebuild(self) -> None:
        """Rebuild the tree's lines from the hosts' rows, the fold state and the filter."""
        now, width, needle = self.now(), self._tree_width(), self.filter.lower()
        rows: list[tuple[str, Text]] = []
        index: dict[str, Leaf | Workspace | HostView] = {}
        every_workspace = []
        for host in self.hosts.values():
            if host.snapshot is None:
                rows.append((f"host:{host.alias}", unreachable_line(host, now, width)))
                index[f"host:{host.alias}"] = host
                continue
            for ws in host_workspaces(host):
                every_workspace.append(ws.key)
                found = {leaf.key: leaf.match(needle) for leaf in ws.leaves} if needle else {}
                leaves = [leaf for leaf in ws.leaves if found[leaf.key]] if needle else ws.leaves
                if needle and not leaves:
                    continue
                # a filter shows its matches in every workspace, folded or not
                is_open = bool(needle) or self.state.is_open(ws.key)
                rows.append((ws.key, workspace_line(ws, host, is_open, now, width)))
                index[ws.key] = ws
                for leaf in leaves if is_open else []:
                    in_card = found.get(leaf.key) == "card"
                    rows.append((leaf.key, leaf_line(leaf, now, width, in_card, self._since(leaf))))
                    index[leaf.key] = leaf
        self._index, self._every_workspace = index, every_workspace
        self._show_rows(rows)
        self._render_title()
        self._render_right()
        item = self._selected()
        if isinstance(item, Leaf) and self._loaded != (item.key, item.card):
            self._schedule_load()
        if self._waiting_open:
            self._show_waiting()

    def _show_rows(self, rows: list[tuple[str, Text]]) -> None:
        """Update the tree in place when only the text changed; else rebuild it, keeping the selection."""
        tree = self.query_one("#tree", OptionList)
        if update_in_place(tree, rows, self._rows):
            self._rows = rows
            return

        ids = [row_id for row_id, _ in rows]
        previous = tree.highlighted or 0
        self._rows = rows
        tree.set_options([Option(prompt, id=row_id) for row_id, prompt in rows])
        if not ids:
            return
        everyone = all(h.snapshot is not None or h.error for h in self.hosts.values())
        if self._wanted in ids or everyone:
            self.state.selected, self._wanted = self._wanted or self.state.selected, ""
        if self._first_run and everyone:
            self._first_run = False
            leaves = [item for item in self._index.values() if isinstance(item, Leaf)]
            first = next((leaf for leaf in leaves if leaf.status == "needs_input"), leaves[0] if leaves else None)
            self.state.selected = first.key if first else self.state.selected
        selected = self.state.selected
        tree.highlighted = ids.index(selected) if selected in ids else min(previous, len(ids) - 1)
        self._select(ids[tree.highlighted])

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        # the tree's highlight only: the "Waiting on you" list's moves leave the tree's selection
        if isinstance(event.option_list, SessionTree) and event.option.id:
            self._select(event.option.id)

    def _select(self, row_id: str) -> None:
        if row_id == self.state.selected and self._loaded[0] == row_id:
            return
        self.state.selected = row_id
        # a cursor key repeating: only the cursor and the header follow, the boxes catch up once
        # the cursor rests (_load_selected); swapping them on each move re-laid out the whole
        # screen, ~70 ms a key (batch 10). A single move loads at once: the debounce is for a held
        # key (it delayed every card by 0.15 s: batch 15)
        if self._repeating:
            self._render_head()
            self._schedule_load()
        else:
            self._load_selected()

    def _selected(self) -> Leaf | Workspace | HostView | None:
        return self._index.get(self.state.selected)

    def _selected_workspace(self) -> Workspace | None:
        item = self._selected()
        if isinstance(item, Leaf):
            ws = self._index.get(f"ws:{item.host}:{item.workspace}")
            return ws if isinstance(ws, Workspace) else None
        return item if isinstance(item, Workspace) else None

    # ── the right side: header, card, output ──

    def _preview_shown(self, item: object) -> bool:
        return isinstance(item, Leaf) and (self.view != "card" or not item.card)

    def _output_alone(self, item: object) -> bool:
        return isinstance(item, Leaf) and (self.view == "output" or not item.card)

    def _head_text(self, item: Leaf | Workspace | HostView | None) -> Text:
        """What the header says: a session's line, a workspace's counts, a silent host, or nothing."""
        now = self.now()
        if isinstance(item, Leaf):
            return leaf_head(item, self.hosts[item.host], now, self._since(item))
        if isinstance(item, Workspace):
            return (Text(" ") + Text(item.label, style=f"bold {self.hosts[item.host].colour}")
                    + Text(f" · {len(item.leaves)} sessions  ", style=DIM) + counts(item.leaves, now))
        if isinstance(item, HostView):
            return Text(" ") + Text(item.alias, style=f"bold {item.colour}") + Text(f" · {host_note(item, now)}", style=ROSE)
        return Text(" no session selected", style=DIM)

    def _render_head(self) -> None:
        """The header, laid out again only when its height changes: a layout on every move cost
        ~20 ms a key (batch 10). Textual measures the new text at the header's width."""
        if not self._show_line("#head", self._head_text(self._selected())):
            return
        head = self.query_one("#head", Static)
        height = head.get_content_height(self.size, self.size, head.content_region.width)
        if height != self._head_height:
            self._head_height = height
            head.refresh(layout=True)

    def _render_right(self) -> None:
        """The header and which boxes show, for the selection; the card and output come later."""
        item, now = self._selected(), self.now()
        self._render_head()
        card_box, preview_box = self.query_one("#card-box"), self.query_one("#preview-box")
        if isinstance(item, Leaf):
            card_box.display = not self._output_alone(item)
            if item.card and self._card_for != item.key:
                cached = self._card_cache.get((item.host, item.card))
                self._card_of(item.key, cached[2] if cached else Text("  loading the card…", style=DIM),
                              cached[0] if cached else None)
        elif isinstance(item, Workspace):
            self._card_of(item.key, workspace_summary(item, now), None)
            card_box.display = True
        elif isinstance(item, HostView):
            waiting = Text("  Its rows show once it answers; r tries again now.", style=DIM)
            self._card_of(self.state.selected, waiting, None)
            card_box.display = True
        else:
            card_box.display = False
        shown_before = preview_box.display
        preview_box.display = self._preview_shown(item)
        preview_box.set_class(self._output_alone(item), "alone")
        if not self._preview_shown(item):
            return

        next_view = {"both": "p: output only", "output": "p: card only"}.get(self.view, "")
        self._show_line("#preview-head", Text(
            f" output · {item.host} {item.pane} · live, read-only (the pane's own screen) · "
            + (next_view if item.card else "this session has no card, so its output shows here"), style=DIM))
        if self._preview_for != item.key:
            last = self._preview_for
            self._preview_for, self._preview_words = item.key, ""
            self._captured_at = 0.0   # a new pane: due at once (_load_selected), once its host is free
            # a box showing the last pane live keeps it until the new one's capture lands: "loading"
            # in between drew the whole box twice, ~18 KB a move (batch 15); a box that was hidden
            # holds an old screen, so it says it at once
            if shown_before and self._output_of == last:
                self.set_timer(OUTPUT_PATIENCE, partial(self._unless_closed, self._output_loading, item.key))
            else:
                self._output_loading(item.key)

    def _output_loading(self, key: str) -> None:
        """The output box says key's output is on its way, unless it came meanwhile."""
        if self._preview_for == key and self._output_of != key:
            self.query_one("#preview", OutputView).show([Text("  loading the output…", style=DIM)])

    def _schedule_load(self) -> None:
        if self._load_timer is not None:
            self._load_timer.stop()
        self._load_timer = self.set_timer(DEBOUNCE, partial(self._unless_closed, self._load_selected))

    def _load_selected(self) -> None:
        """The cursor rests, or moved once: the boxes catch up with it, its output is captured and
        its card read."""
        self._repeating = False
        if self._load_timer is not None:
            self._load_timer.stop()   # a single move after a held key: this load is that one
        self._render_right()
        item = self._selected()
        if not isinstance(item, Leaf):
            return
        self._loaded = (item.key, item.card)
        self._tick_preview()   # its output, if it shows, captured now rather than at the next tick
        if item.card:
            # once the box is laid out: glow renders for its width, which a box just shown hasn't yet
            self.call_after_refresh(self._unless_closed, self._fetch_card, item)

    def _card_width(self) -> int:
        width = self.query_one("#card-box").scrollable_content_region.width
        return (width if width > 20 else 120) - 1

    def _fetch_card(self, leaf: Leaf) -> None:
        source, width, cache_key = self.hosts[leaf.host].source, self._card_width(), (leaf.host, leaf.card)
        cached = self._card_cache.get(cache_key)

        def work() -> tuple[str, Text | None]:
            markdown = source.read_card(leaf.card)
            if cached and cached[0] == markdown and cached[1] == width:
                return markdown, cached[2]
            return markdown, glow_render(markdown, width, self.glow)

        def done(result: object) -> None:
            self._busy.discard("card")
            if not isinstance(result, Exception):
                self._card_cache[cache_key] = (result[0], width, result[1])
            if self.state.selected != leaf.key:
                return
            if isinstance(result, Exception):
                self._show_card(Text(f"  card unreadable: {result}", style=ROSE), None)
            else:
                self._show_card(result[1], result[0])

        self._busy.add("card")
        self._background(work, done)

    def _card_of(self, key: str, rendered: Text | None, markdown: str | None) -> None:
        """key's card (or what stands for it) in the card box; another row's from its top, scrolled
        back within the same layout (a box left scrolled down clamped after it, and Textual's scroll
        path repaints the whole screen, ~52 KB: batch 15)."""
        if key != self._card_for:
            self.query_one("#card-box").scroll_home(animate=False, immediate=True)
        self._show_card(rendered, markdown)
        self._card_for = key

    def _show_card(self, rendered: Text | None, markdown: str | None) -> None:
        """glow's text in the card box; without glow, Textual's Markdown widget. Nothing when it
        shows that already: a draw re-sends the whole box (~20 KB live), and a card re-read at rest
        mostly comes back the same (batch 15)."""
        if (rendered, markdown) == self._card_shown:
            return
        self._card_shown = (rendered, markdown)
        card = self.query_one("#card", Static)
        if rendered is None and markdown is not None:
            card.update("")
            self._show_markdown(markdown)
            return
        self._show_markdown(None)
        card.update(rendered if rendered is not None else Text(""))

    def _show_markdown(self, markdown: str | None) -> None:
        widgets = self.query("#card-md")
        if widgets:
            widgets.first(Markdown).update(markdown or "")
            widgets.first().display = markdown is not None

    def _fetch_preview(self, leaf: Leaf) -> None:
        """Capture the pane's output in the background, unless its host has a capture in flight."""
        if leaf.host in self._capturing:
            return
        source = self.hosts[leaf.host].source

        def done(result: object) -> None:
            self._capturing.discard(leaf.host)
            if self.state.selected == leaf.key:
                self._show_output(leaf, result)

        self._capturing.add(leaf.host)
        self._captured_at = time.monotonic()
        self._background(lambda: source.capture(leaf.pane), done)

    def _show_output(self, leaf: Leaf, captured: object) -> None:
        """A capture in the output box, its bottom in view; nothing redrawn when its words didn't
        change (agent-sessions-tui's PreviewPanel.update_live)."""
        if captured is None:
            text = Text(f"  no preview (the {leaf.host}: nothing reaches it from a devserver)", style=DIM)
        elif isinstance(captured, Exception):
            text = Text(f"  no preview: {captured}", style=ROSE)
        else:
            lines = output_lines(str(captured))
            text = clean_ansi_bg(Text.from_ansi(lines)) if lines.strip() else Text("  no output", style=DIM)
        words = normalized(text.plain)
        if words == self._preview_words:
            return

        self._preview_words, self._output_of = words, leaf.key
        # its last rows, only the lines that changed drawn again: no layout, no scroll (a scroll
        # repainted the whole screen, ~52 KB: batch 15)
        self.query_one("#preview", OutputView).show(list(text.split("\n")))

    def _tick_preview(self) -> None:
        """Capture the shown output once its host's cadence has passed: the one place captures
        start, so moving the cursor quickly captures at most once a tick. None behind the "Waiting
        on you" view: it covers the box, and the other devserver's poller then goes idle."""
        if self._waiting_open:
            return
        item = self._selected()
        if not self._preview_shown(item) or self._preview_for != item.key:   # the box catches up first
            return
        if time.monotonic() - self._captured_at >= self.hosts[item.host].source.preview_every:
            self._fetch_preview(item)

    def _tick_card(self) -> None:
        item = self._selected()
        if isinstance(item, Leaf) and item.card and "card" not in self._busy:
            self._fetch_card(item)

    # ── title and status lines ──

    def _render_title(self) -> None:
        now = self.now()
        hosts = list(self.hosts.values())
        leaves = sum(len(ws.leaves) for host in hosts for ws in host_workspaces(host))
        when = datetime.fromtimestamp(now).astimezone().strftime("%a %m-%d %H:%M %Z")
        title = Text(" agent-tower", style="bold")
        title.append(f"  {self.me} · {when} · {len(hosts)} hosts · {len(self._every_workspace)} workspaces · "
                     f"{leaves} sessions", style=DIM)
        if self.state.focus:
            open_count = sum(1 for key in self._every_workspace if self.state.is_open(key))
            title.append(f"  focus: {open_count} of {len(self._every_workspace)} workspaces open (F opens all)",
                         style=AMBER)
        if self.filter:
            title.append(f"  filter: {self.filter}", style=AMBER)
        for host in hosts:
            if host.error:
                title.append(f"  {host.alias} {host_note(host, now)}", style=ROSE)
        legend = Text()
        for kind, label in (("ask", "needs input"), ("new", "unread < 2h"), ("old", "unread"),
                            ("run", "working"), ("bg", "background job"), ("idle", "idle")):
            legend.append(f"{GLYPH[kind][0]} {label}  ", style=GLYPH[kind][1])
        legend.append("▤ has a TODO card ", style=CARD_COLOUR)
        self._show_line("#title", spread(title, legend, self.size.width))

    def _status(self, message: str, style: str = "") -> None:
        self._show_line("#status", Text(" " + message, style=style))

    def _show_line(self, selector: str, text: Text) -> bool:
        """text in a line widget (the title, the status line, the output's head, the header), unless
        it shows it already: an update re-sends the whole line, and most refreshes and rests change
        none of them (batch 15). No layout of the screen: their height is fixed, or measured by
        _render_head. Whether it changed."""
        if self._shown_lines.get(selector) == text:
            return False
        self._shown_lines[selector] = text
        self.query_one(selector, Static).update(text, layout=False)
        return True

    # ── actions ──

    def action_move(self, step: int) -> None:
        """j/k, ↑/↓: the cursor one row down or up (a held key repeats it)."""
        now = time.monotonic()
        self._repeating, self._moved_at = now - self._moved_at < DEBOUNCE, now
        tree = self.query_one("#tree", OptionList)
        if step > 0:
            tree.action_cursor_down()
        else:
            tree.action_cursor_up()

    def _fold_changed(self) -> None:
        self.state.save(self.state_file)
        self._rebuild()

    def action_fold(self) -> None:
        ws = self._selected_workspace()
        if ws is None:
            return
        self.state.fold(ws.key)
        self.state.selected = ws.key
        self._fold_changed()

    def action_unfold(self) -> None:
        ws = self._selected_workspace()
        if ws is not None and not self.state.is_open(ws.key):
            self.state.unfold(ws.key)
            self._fold_changed()

    def action_toggle(self) -> None:
        if isinstance(self._selected(), Workspace):
            self.state.toggle(self.state.selected)
            self._fold_changed()
        else:
            self.action_fold()

    def action_focus_workspace(self) -> None:
        ws = self._selected_workspace()
        if ws is not None:
            self.state.keep(ws.key, self._every_workspace)
            self._fold_changed()

    def action_unfold_all(self) -> None:
        self.state.unfold_all()
        self._fold_changed()

    def action_toggle_unread(self) -> None:
        """u: the selected session's unread mark set or cleared on its host (agent-sessions-tui's
        toggle), shown at once; a failed write puts it back and says why."""
        leaf = self._selected()
        if not isinstance(leaf, Leaf):
            return
        source = self.hosts[leaf.host].source
        if source.kind == "laptop":
            self._status(f"u: {NO_LAPTOP_MARKS}")
            return

        unread = not leaf.marked
        word = "unread" if unread else "read"
        self._pending[leaf.key] = PendingMark(unread)
        self._mark_row(leaf, unread)

        def done(result: object) -> None:
            if isinstance(result, Exception):
                self._pending.pop(leaf.key, None)
                self._mark_row(leaf, not unread)
                self._status(f"u: couldn't mark {leaf.host} {leaf.target} {word}: {result}")
            else:
                self._pending[leaf.key] = PendingMark(unread, time.monotonic())
                self._status(f"u: marked {word}: {result} ({leaf.host})")

        self._background(lambda: source.set_unread(leaf.pane, unread), done)

    def _mark_row(self, leaf: Leaf, unread: bool) -> None:
        """Show the leaf's mark set or cleared, in its host's rows, before the host confirms it."""
        for row in (self.hosts[leaf.host].snapshot or {}).get("rows") or []:
            if row["pane"] == leaf.pane:
                apply_mark(row, unread)
        self._rebuild()

    def action_cycle_view(self) -> None:
        """p: card only → card + output → output only → card only."""
        views = list(VIEWS)
        self.view = views[(views.index(self.view) + 1) % len(views)]
        item = self._selected()
        no_card = isinstance(item, Leaf) and not item.card
        self._status(f"view: {VIEWS[self.view]}" + (" · this session has no card: its output shows alone"
                                                     if no_card else "") + " · p for the next one")
        self._render_right()

    def _resize_tree(self, width: int, save: bool = True) -> None:
        """Choose a tree width (keys, a drag): what it shows on this screen becomes the choice."""
        self.state.tree_width = self._fitted(width, self.size.width)
        self._apply_tree_width()
        self._status(f"tree: {self.state.tree_width} columns · < narrower · > wider · = back to {TREE_WIDTH}"
                     " · or drag the divider")
        if save:
            self.state.save(self.state_file)

    def action_widen(self, step: int) -> None:
        self._resize_tree(self._tree_cols + step)

    def action_reset_width(self) -> None:
        self._resize_tree(TREE_WIDTH)

    def on_divider_dragged(self, event: Divider.Dragged) -> None:
        # the divider sits just right of the tree: its column is the tree's width
        self._resize_tree(event.x, save=event.done)

    def action_scroll_card(self, pages: int) -> None:
        box = self.query_one("#card-box", VerticalScroll)
        if pages > 0:
            box.scroll_page_down(animate=False)
        else:
            box.scroll_page_up(animate=False)

    def action_open(self) -> None:
        """Enter, or a click on jump ⏎: a session jumps (agent-jump); a workspace line says how to
        open it (agent-jump takes a pane)."""
        item = self._selected()
        if isinstance(item, Leaf):
            self._jump(item)
        elif isinstance(item, Workspace):
            kind = self.hosts[item.host].source.kind
            where = "" if item.name == "main" else f" --workspace {item.name}"
            how = f"its own tmux, session {item.name}" if kind == "laptop" else f"on the Mac: devs {item.host}{where}"
            self._status(f"Enter: {how}")

    def on_session_tree_double_clicked(self, event: SessionTree.DoubleClicked) -> None:
        # a session jumps, as on Enter; on a workspace line, the first click moved the cursor, and
        # that's all
        item = self._index.get(event.row_id)
        if isinstance(item, Leaf):
            self._jump(item)

    def _jump(self, leaf: Leaf) -> None:
        """agent-jump brings the session in front of Augustin, in the background, one at a time;
        without agent-jump, how to get there by hand, its target copied to the tmux buffer."""
        command = shutil.which(self.jump)
        if command is None:
            how = open_instructions(leaf, self.hosts[leaf.host].source.kind)
            self._status(f"Enter: agent-jump isn't on PATH; {how} · {self.copy(leaf.target)}")
            return
        if self._jumping:
            self._status("jumping… (one jump at a time)")
            return

        target = f"{leaf.host}:{leaf.pane}"
        # a pane of the tower's own host goes bare: agent-jump then runs plain tmux, not tmux-remote
        # (~20 ms of the ~110 ms it takes before it asks the Mac: batch 15)
        asked = leaf.pane if leaf.host == self.me else target
        self._jumping = True
        self._status(f"jumping to {target}…")

        def done(result: object) -> None:
            self._jumping = False
            if isinstance(result, JumpResult) and result.jumped:
                self._status(f"jumped: {result.line}")
                if result.moved:
                    self._wake[leaf.host].set()   # its rows name the old pane: refresh that host, as r does
            else:
                why = result.line if isinstance(result, JumpResult) else str(result)
                self._status(f"couldn't jump to {target}: {why}", style=ROSE)

        self._background(lambda: run_jump(command, asked, leaf.session_id), done)

    def action_filter(self) -> None:
        box = self.query_one("#filter", Input)
        box.add_class("shown")
        box.focus()

    def action_clear_filter(self) -> None:
        box = self.query_one("#filter", Input)
        box.value = ""
        box.remove_class("shown")
        self.query_one("#tree", OptionList).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "filter":   # an answer's typed line (AnswerInput) isn't the tree's filter
            return
        self.filter = event.value.strip()
        self._rebuild()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "answer-input":
            self._typed(event.value)
            return
        self.query_one("#tree", OptionList).focus()

    def action_search(self) -> None:
        """The quick search: find a session or a workspace and select it (SessionSearch)."""
        if not CommandPalette.is_open(self):
            self.push_screen(CommandPalette(providers=[SessionSearch],
                                            placeholder="find a session: its name, workspace, host or title "
                                                        "(Enter selects it, Esc closes)"))

    def reveal(self, found: Found) -> None:
        """A quick search's pick: the cursor on its row, a session's folded workspace opened, a /
        filter that hides it cleared. The highlight selects it, as any move does; nothing jumps."""
        if found.workspace and not self.state.is_open(found.workspace):
            self.state.unfold(found.workspace)
            self.state.save(self.state_file)
        self._rebuild()
        if found.key not in self._index and self.filter:
            self.filter = ""
            self.action_clear_filter()
            self._rebuild()
        if found.key not in self._index:   # it went away while the search was open
            self._status(f"{found.name} is gone", style=ROSE)
            return

        tree = self.query_one("#tree", OptionList)
        tree.highlighted = [row_id for row_id, _ in self._rows].index(found.key)

    def action_waiting(self) -> None:
        """w (and Esc in the view): what waits on Augustin, every card's asks numbered, in the tree's
        place (the workflow survey's T2: one list outside the scrollback); or the tree back."""
        if self._waiting_open:
            self._close_answer()
        self._waiting_open = not self._waiting_open
        self.query_one("#body").set_class(self._waiting_open, "hidden")
        self.query_one("#waiting").set_class(self._waiting_open, "shown")
        if self._waiting_open:
            self._numbers, self._waiting_all = None, False   # ranked anew, the valve first
            self._show_waiting()
            self.query_one("#waiting-list", OptionList).focus()
        else:
            self.query_one("#tree", OptionList).focus()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # the "Waiting on you" view is read-only but for its jump: the tree's keys wait for the tree
        return not self._waiting_open or action in WAITING_ACTIONS

    def action_waiting_all(self) -> None:
        """m in the view: every item (the ones that need him there under the rest), or the valve's."""
        self._waiting_all = not self._waiting_all
        self._show_waiting()

    def _show_waiting(self) -> None:
        """The view's items as the hosts' rows say now (it follows each refresh), still while it
        shows (_number_waiting), the valve's or all of them (_waiting_rows_of); the cursor stays on
        its item, never on a group's line."""
        now = self.now()
        items = waiting_list(list(self.hosts.values()), now)
        rows, entries = self._waiting_rows_of(self._number_waiting(items), now)

        self._show_line("#waiting-head", waiting_head(items))
        listing = self.query_one("#waiting-list", OptionList)
        if not update_in_place(listing, rows, self._waiting_rows):
            ids, old = [row_id for row_id, _ in rows], listing.highlighted
            current = self._waiting_rows[old][0] if old is not None and old < len(self._waiting_rows) else ""
            listing.set_options([Option(line, id=row_id, disabled=entry is None)
                                 for (row_id, line), entry in zip(rows, entries)])
            enabled = [i for i, entry in enumerate(entries) if entry is not None]
            if enabled:
                listing.highlighted = (ids.index(current) if current in ids
                                       else next((i for i in enabled if i >= (old or 0)), enabled[-1]))
        self._waiting, self._waiting_rows = entries, rows

    def _number_waiting(self, items: list[Waiting]) -> dict[int, Waiting]:
        """The items by their number in the view: ranked when it opens (waiting_order), each keeps
        its number while it shows (his "3" means one thing), a new one numbered after them all."""
        # a host that answers after the view opened (the tower just started): its asks aren't new
        if self._numbers is None or self._rank_again:
            kinds = {alias: host.source.kind for alias, host in self.hosts.items()}
            order, self._answerable = waiting_order(items, kinds, self._answered)
            self._numbers = {item.key: number for number, item in enumerate(order, 1)}
            self._ranked = len(self._numbers)
            self._rank_again = any(host.snapshot is None and not host.error for host in self.hosts.values())
        for item in items:
            self._numbers.setdefault(item.key, len(self._numbers) + 1)

        return {self._numbers[item.key]: item for item in items}

    def _waiting_rows_of(self, by_number: dict[int, Waiting],
                         now: float) -> tuple[list[tuple[str, Text]], list[Waiting | None]]:
        """The view's rows (id, line) and their items (None: a group's line), in number order: the
        valve (the first VALVE asks a answers, the new ones at the bottom, marked new) and how many
        more m shows; or, after m, all of them, the ones that need him there under a line."""
        valve = min(VALVE, self._answerable)
        in_valve = [number for number in sorted(by_number) if number <= valve or number > self._ranked]
        numbers = sorted(by_number) if self._waiting_all else in_valve
        labels = {number: waiting_label(item, self.hosts[item.leaf.host]) for number, item in by_number.items()}
        column = min(max((label.cell_len for label in labels.values()), default=0), WAITING_LABEL_MAX)

        rows: list[tuple[str, Text]] = []
        entries: list[Waiting | None] = []
        there = next((number for number in numbers if self._answerable < number <= self._ranked), None)
        for number in numbers:
            item = by_number[number]
            if number == there:
                rows.append(("waiting-there", Text("   ── needs you there (⏎ only) ──", style=DIM)))
                entries.append(None)
            rows.append((f"{item.leaf.key}#{number}",
                         waiting_line(number, item, fit(labels[number], column), now, self.size.width,
                                      self._answered.get(item.key), new=number > self._ranked)))
            entries.append(item)

        footer = waiting_footer(len(by_number) - len(in_valve), valve, self._waiting_all)
        if footer:
            rows.append(("waiting-more", Text(f"   {footer}", style=DIM)))
            entries.append(None)

        return rows, entries

    def action_jump_waiting(self) -> None:
        """Enter in the "Waiting on you" view: a jump to the item's session, as Enter in the tree."""
        index = self.query_one("#waiting-list", OptionList).highlighted
        item = self._waiting[index] if index is not None and index < len(self._waiting) else None
        if item:
            self._jump(item.leaf)

    def action_answer(self) -> None:
        """a in the view: the options of the ask under the cursor, under the list; or why it stays in
        the pane (answer_refusal)."""
        index = self.query_one("#waiting-list", OptionList).highlighted
        item = self._waiting[index] if index is not None and index < len(self._waiting) else None
        if item is None:
            return
        refusal = answer_refusal(item, self.hosts[item.leaf.host].source.kind, self._answered.get(item.key))
        if refusal:
            self._status(refusal)
            return

        self._answer = Answering(item, answer_options(item.text), "")
        self._show_answer()

    def action_answer_pick(self, number: int) -> None:
        if self._answer is None:
            return
        if number > len(self._answer.options):
            self._status(f"no option {number} · t types a line")
            return
        self._answer = self._answer._replace(answer=self._answer.options[number - 1])
        self._show_answer()

    def action_answer_type(self) -> None:
        if self._answer is None:
            return
        box = self.query_one("#answer-input", Input)
        box.value = ""
        box.add_class("shown")
        box.focus()

    def _typed(self, value: str) -> None:
        """The typed line's Enter: the message it makes, shown before it goes (an empty line, none)."""
        self.query_one("#answer-input", Input).remove_class("shown")
        if self._answer is None:
            return
        if value.strip():
            self._answer = self._answer._replace(answer=value.strip())
        self._show_answer()

    def action_answer_send(self) -> None:
        """Enter on a shown message: swarm-tell posts it to the session, in the background, one at a
        time; the status line says what came of it (tell_outcome), the ask keeps its mark."""
        if self._answer is None:
            return
        if not self._answer.answer:
            self._status("pick a number, or t to type a line")
            return
        command = shutil.which(self.tell)
        if command is None:
            self._status(f"{self.tell} isn't on PATH: nothing sent · ⏎ jump, answer there", style=ROSE)
            return
        if self._telling:
            self._status("sending… (one answer at a time)")
            return

        item, answer = self._answer.item, self._answer.answer
        leaf = item.leaf
        # a pane of the tower's own host goes bare: swarm-tell posts from here, no tmux-remote
        target = leaf.pane if leaf.host == self.me else f"{leaf.host}:{leaf.pane}"
        self._telling = True
        self._close_answer()
        self._status(f"sending to {leaf.window_name}…")

        def done(result: object) -> None:
            self._telling = False
            told = result if isinstance(result, TellResult) else TellResult(TELL_USAGE, str(result))
            line, mark = tell_outcome(told, leaf, answer)
            if mark:
                self._answered[item.key] = Answered(mark, self.now(), answer)
            self._status(line, style="" if told.code == TELL_SEEN else ROSE)
            if self._waiting_open:
                self._show_waiting()

        self._background(lambda: run_tell(command, target, answer_message(item.text, answer)), done)

    def _show_answer(self) -> None:
        """The open answer under the list, its keys in hand."""
        panel = self.query_one("#answer", Static)
        panel.update(answer_text(self._answer))
        panel.add_class("shown")
        panel.focus()

    def action_answer_cancel(self) -> None:
        self._close_answer()
        self._status("answer cancelled: nothing sent")

    def _close_answer(self) -> None:
        self._answer = None
        self.query_one("#answer", Static).remove_class("shown")
        self.query_one("#answer-input", Input).remove_class("shown")
        if self._waiting_open:
            self.query_one("#waiting-list", OptionList).focus()

    def action_refresh(self) -> None:
        self._status("refreshing every host…")
        for wake in self._wake.values():
            wake.set()
        self._loaded = ("", "")
        self._schedule_load()


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(USAGE)
        return
    if args == ["--snapshot"]:
        print(json.dumps(probe.snapshot(), indent=1))
        return
    if args:
        sys.exit(f"agent-tower: unknown argument {args[0]} (--help)")
    Tower(live_sources(), colours=host_colours(), me=local_alias()).run()


if __name__ == "__main__":
    main()
