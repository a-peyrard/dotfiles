"""agent_swap — the swap warning beside the load: how much swap is used, its colour, a ping.

A swap filling up is the early sign of a server getting slow: on one up for weeks, its memory
partly swapped out, every fork stalled tmux ~10 ms (devservers, 2026-12-12). tmux-status-share's
leader shows status_segment() as its builtin @swap, once a tick, read from /proc/meminfo in its
own process (no fork); agent-doctor's swap check reads swap_use() and level(). Turning red pings
once an episode: until it's back under amber (the gap between the two is the hysteresis), its
file (EPISODE_FILE) says one is open, whichever follower leads. The tmux server's own memory in
swap shows too, in gold from TMUX_SWAP_MB: what stalled it (2026-12-12: 423M of it swapped, the
host's swap at 30%), whatever the host's.

Env (tests, or a try under the thresholds): AGENT_SWAP_AMBER (60) and AGENT_SWAP_RED (80), in % of
the swap; AGENT_SWAP_TMUX_MB (256); AGENT_SWAP_MEMINFO (/proc/meminfo); AGENT_SWAP_PROC (/proc:
the server's <pid>/status); AGENT_SWAP_NOTIFY (notify: the ping's command, given the message and
the title).
"""
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import NamedTuple


def _number(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


AMBER = _number("AGENT_SWAP_AMBER", 60)
RED = _number("AGENT_SWAP_RED", 80)
TMUX_SWAP_MB = _number("AGENT_SWAP_TMUX_MB", 256)
MEMINFO = os.environ.get("AGENT_SWAP_MEMINFO") or "/proc/meminfo"
PROC = os.environ.get("AGENT_SWAP_PROC") or "/proc"
# The status bar's gold and rose (agent-status-bar's ORANGE and RED)
COLOUR = {"amber": "#d4a060", "red": "#c07088"}
EPISODE_FILE = Path.home() / ".cache" / "agent-sessions" / "swap-red.json"   # a red episode's
NOTIFY_MODE_FILE = Path.home() / ".config" / "agent-sessions" / "notify-mode"   # agent-notify's
PING_TIMEOUT = 15   # s: a ping still running then is killed (devbridge didn't answer)
_pings = []   # the pings started and not reaped yet: a leader lives for days


class SwapUse(NamedTuple):
    used_kb: int
    total_kb: int

    @property
    def percent(self):
        return self.used_kb * 100 // self.total_kb if self.total_kb else 0


def swap_use(path=MEMINFO):
    """The swap in use (SwapTotal - SwapFree) from /proc/meminfo; None when it can't be read (the
    Mac has no such file)."""
    fields = {}
    try:
        with open(path) as f:
            for line in f:
                if line.startswith("Swap"):
                    name, _, rest = line.partition(":")
                    fields[name] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        return None
    if "SwapTotal" not in fields or "SwapFree" not in fields:
        return None
    return SwapUse(fields["SwapTotal"] - fields["SwapFree"], fields["SwapTotal"])


def process_swap_kb(pid):
    """A process's memory in swap (VmSwap in its /proc status), kB; None when unreadable."""
    try:
        with open(f"{PROC}/{pid}/status") as f:
            for line in f:
                if line.startswith("VmSwap:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def level(percent):
    """'red' from RED %, 'amber' from AMBER %, else 'ok'."""
    if percent >= RED:
        return "red"
    return "amber" if percent >= AMBER else "ok"


def size_text(kb):
    """A size in kB, compact: 423M, 81G."""
    return f"{kb / 1048576:.0f}G" if kb >= 1048576 else f"{kb / 1024:.0f}M"


def notify_mode():
    try:
        return NOTIFY_MODE_FILE.read_text().strip()
    except OSError:
        return ""


def ping(use):
    """The red episode's ping, not waited for: notify's (devbridge: a Mac notification, as
    agent-notify's native mode sends one); none when agent-notify's mode is off."""
    if notify_mode() == "off":
        return
    host = socket.gethostname().split(".")[0]
    title = f"⇄ swap {use.percent}% on {host}"
    message = (f"{size_text(use.used_kb)} of {size_text(use.total_kb)} swap used: forks slow down, "
               f"tmux stalls. What holds it: agent-doctor --feature swap")

    notifier = os.environ.get("AGENT_SWAP_NOTIFY") or shutil.which("notify") or str(Path.home() / ".bin/notify")
    try:
        _pings.append(subprocess.Popen(["timeout", str(PING_TIMEOUT), notifier, message, title],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL))
    except OSError:
        pass


def watch_episode(use, shown):
    """Red with no episode open: open one and ping; under amber: close it. Reaps the pings
    started before."""
    _pings[:] = [p for p in _pings if p.poll() is None]
    if shown == "red" and not EPISODE_FILE.exists():
        EPISODE_FILE.parent.mkdir(parents=True, exist_ok=True)
        EPISODE_FILE.write_text(json.dumps({"since": time.time(), "percent": use.percent}))
        ping(use)
    elif shown == "ok":
        EPISODE_FILE.unlink(missing_ok=True)


def status_segment(tmux_pid=None):
    """@swap, once a tick: the host's swap from amber ('⇄ 64%', in the bar's gold or rose;
    turning red pings, once an episode) and the tmux server's (tmux_pid's) from TMUX_SWAP_MB
    ('tmux 423M', gold); '' when neither."""
    use = swap_use()
    shown = level(use.percent) if use else "ok"
    if use:
        watch_episode(use, shown)
    parts = [f"{use.percent}%"] if shown != "ok" else []

    tmux_kb = process_swap_kb(tmux_pid) if tmux_pid else None
    if tmux_kb and tmux_kb >= TMUX_SWAP_MB * 1024:
        parts.append(f"tmux {size_text(tmux_kb)}")
        shown = "amber" if shown == "ok" else shown

    if not parts:
        return ""
    return f"#[fg={COLOUR[shown]}]⇄ {' · '.join(parts)}#[default]"
