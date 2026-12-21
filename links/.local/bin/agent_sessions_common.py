"""agent_sessions_common — shared by the agent-session Python tools (agent-status-bar,
agent-sessions-tui, agent-doctor, agent-next). The bash twin is agent-hooks-lib.

Imported from the script's own directory:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    from agent_sessions_common import update_unread
"""

import fcntl
import glob
import hashlib
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from agent_detect import (IDLE, NEEDS_INPUT, STALE_AFTER, WORKING, background_job, classify, hook_status,
                          native_hint, needs_input_kind)

# The agent engines, by process name (comm). A session is a tmux pane whose pane
# process parents one of these: membership is process-based, and every tool counts
# the same way. Muse's comm is "muse"/"muse.real", not "musecode"; codex's launcher
# and the real binary under it are both "codex". The bash twin is agent-hooks-lib's
# AGENT_ENGINES; agent-lib-test checks that they agree.
ENGINE_OF = {
    "claude": "claude",
    "codex": "codex",
    "muse": "muse",
    "muse.real": "muse",
    # muse's aliases: symlinks to its binary, so the process is named after the alias
    "musecode": "muse",
    "tbh": "muse",
}
MEMBER_COMMS = frozenset(ENGINE_OF)


def engine_of(comm):
    """The engine a process name (or path) belongs to, or None."""
    return ENGINE_OF.get(comm.rsplit("/", 1)[-1])


def agent_panes(pane_pid_of, ps):
    """{pane_id: engine} for the panes whose pane process parents an agent process.

    pane_pid_of: {pane_id: pane_pid}, from tmux list-panes; ps: the output of
    `ps -eo pid=,ppid=,comm=`. The membership rule every tool shares.
    """
    engine_of_parent = {}
    for line in ps.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and engine_of(parts[2]):
            engine_of_parent.setdefault(parts[1], engine_of(parts[2]))
    return {pane: engine_of_parent[pid] for pane, pid in pane_pid_of.items() if pid in engine_of_parent}


def newest_state_by_pane():
    """{pane_id: (state, mtime)}: each pane's newest agent-state file, by mtime, across
    every tmux-server pid dir (a resurrected session may still write under an old one).

    Status only: membership comes from agent_panes, so a stale file can't make a pane
    an agent pane. Unreadable files are skipped.
    """
    newest = {}
    for path in (Path.home() / ".agent-sessions" / "state").glob("*/*.json"):
        try:
            state = json.loads(path.read_text())
            mtime = path.stat().st_mtime
        except (OSError, ValueError):
            continue
        pane = state.get("pane_id") if isinstance(state, dict) else None
        if pane and (pane not in newest or mtime > newest[pane][1]):
            newest[pane] = (state, mtime)
    return newest


# claude's own session files: <config dir>/sessions/<pid>.json (agent_peer.config_dir's rule)
CLAUDE_SESSIONS_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "sessions"


def claude_native_status(pane_pid_of, ps):
    """{pane_id: claude's own status} (agent_detect.NATIVE_STATUS: busy, waiting, idle, shell) for
    the claude panes whose claude wrote its session file: CLAUDE_SESSIONS_DIR/<pid>.json of the
    pane's claude, or of any child of it (a launcher named claude runs the session as its child,
    whose name changes: claude on 2.1.319, executable on 2.1.346).

    By process, as agent_panes: a file of a dead claude, or naming a pane in its tmux field, is
    never read. A missing or unreadable file gives nothing (classify then goes by the hooks and
    the screen). pane_pid_of and ps: as agent_panes takes them.
    """
    claude_children, children = {}, {}
    for line in ps.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            children.setdefault(parts[1], []).append(parts[0])
            if engine_of(parts[2]) == "claude":
                claude_children.setdefault(parts[1], []).append(parts[0])
    native = {}
    for pane, pane_pid in pane_pid_of.items():
        pids = claude_children.get(pane_pid, [])
        for pid in pids + [child for pid in pids for child in children.get(pid, [])]:
            try:
                status = json.loads((CLAUDE_SESSIONS_DIR / f"{pid}.json").read_text()).get("status")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(status, str):
                native[pane] = status
                break
    return native


CACHE_DIR = Path.home() / ".cache" / "agent-sessions"
SCREENS_FILE = CACHE_DIR / "statusbar-screens.json"   # pane → [screen hash, since]: the bar's (F6)


def capture_screen(pane):
    """The pane's visible screen, for agent_detect (only fetched when classify needs it)."""
    try:
        return subprocess.run(["tmux", "capture-pane", "-p", "-t", pane],
                              capture_output=True, text=True, check=True, timeout=2).stdout
    except Exception:
        return ""


SCREENS_PER_CALL = 50   # tmux 3.7b refuses a command line past ~8.5 KB (~111 panes)


def capture_screens(panes):
    """{pane: its visible screen} for several panes, SCREENS_PER_CALL a tmux call (capture_screen
    apiece was a fork each: 45 a status bar poll on a dev server, half its time). A pane tmux
    can't read (gone meanwhile) reads empty, as with capture_screen; tmux stops a command
    sequence at its first failure, so the panes after it are asked again. A call that fails
    outright (tmux stalled past its timeout) leaves every pane not read yet empty."""
    screens, rest = {}, list(panes)
    while rest:
        batch = rest[:SCREENS_PER_CALL]
        sep = f"agent-screen-{os.urandom(8).hex()}"   # not a flag: no leading -
        args = ["tmux"]
        for pane in batch:
            args += ["capture-pane", "-p", "-t", pane, ";", "display-message", "-p", sep, ";"]
        try:
            out = subprocess.run(args[:-1], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            screens.update((pane, "") for pane in rest)
            break
        read = out.split(sep + "\n")[:-1]   # one chunk per pane read, each ended by its separator
        screens.update(zip(batch, read))
        if len(read) < len(batch):   # batch[len(read)] failed: empty, the rest asked again
            screens[batch[len(read)]] = ""
            rest = rest[len(read) + 1:]
        else:
            rest = rest[len(batch):]
    return screens


def screen_history():
    """The status bar's screen history (SCREENS_FILE), for pane_status; {} without one."""
    try:
        history = json.loads(SCREENS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return history if isinstance(history, dict) else {}


def pane_status(pane, engine, found, now, get_screen, history, seen=None, native=None):
    """A pane's status, the one way every tool decides it: agent_detect.classify on its newest
    state file (found: (state, mtime) or None), its screen (get_screen(), read only when needed)
    and, for a claude, its own status (native: claude_native_status's, or None). A claude the
    hooks call working, with no event for STALE_AFTER s and no word of its own, is idle once its
    screen has stayed still STATIC_AFTER s: history (pane → [screen hash, since]) says since
    when; seen, if given, gets this pane's entry for the next call (the status bar keeps it)."""
    state, mtime = found if found else (None, 0.0)
    static_for = 0.0
    if (engine == "claude" and native_hint(engine, native) is None and state and hook_status(state) == WORKING
            and now - mtime > STALE_AFTER):
        h = hashlib.md5(get_screen().encode()).hexdigest()
        h0, since = history.get(pane) or (None, now)
        since = since if h0 == h else now
        if seen is not None:
            seen[pane] = [h, since]
        static_for = now - since
    return classify(engine, state, now - mtime, get_screen, static_for, native)


class _ScreenNeeded(Exception):
    """pane_statuses' first pass: classify asked for this pane's screen."""


def _screen_needed():
    raise _ScreenNeeded


class Verdict(NamedTuple):
    status: str         # pane_status's: needs_input, working or idle
    background: bool    # idle, a background job still running (agent_detect.background_job: item 7)
    kind: str = ""      # needs_input: what it waits on, permission or question (needs_input_kind: item 4)


def pane_statuses(engines, states, now, history, native, seen=None):
    """{pane: Verdict} for several panes (engines: pane → engine; states: newest_state_by_pane;
    native: claude_native_status), the screens classify asks for read in one tmux call
    (capture_screens), and only those: a claude whose own status agrees with its hooks needs none.
    A first pass classifies with a get_screen that stops at the first screen asked for; the
    panes it stopped on are classified again, their screens read. An idle pane's background job
    is told from claude's word or the screen read, never a capture of its own. A needs_input
    pane's kind comes from its hook state, else its screen, read in the same call (a claude
    whose own word says waiting before its hooks do)."""
    def status_and_kind(pane, get_screen):
        engine, found = engines[pane], states.get(pane)
        status = pane_status(pane, engine, found, now, get_screen, history, seen, native.get(pane))
        return status, (needs_input_kind(engine, found[0] if found else None, get_screen)
                        if status == NEEDS_INPUT else "")

    verdicts, wanted = {}, []
    for pane in engines:
        try:
            verdicts[pane] = status_and_kind(pane, _screen_needed)
        except _ScreenNeeded:
            wanted.append(pane)
    screens = capture_screens(wanted) if wanted else {}
    for pane in wanted:
        verdicts[pane] = status_and_kind(pane, lambda p=pane: screens[p])

    return {pane: Verdict(status, status == IDLE and background_job(engines[pane], native.get(pane), screens.get(pane)),
                          kind)
            for pane, (status, kind) in verdicts.items()}


def shown_status(status, unread, background=False):
    """What the status bar shows for a pane (its counters): needs_input, working, unread (idle,
    its turn's end not seen yet: an unread mark), background (idle and read, a background job
    still running: item 7) or idle."""
    if status == IDLE and unread:
        return "unread"
    return "background" if status == IDLE and background else status


UNREAD_FILE = CACHE_DIR / "unread.json"
UNREAD_PROTECTED_FILE = CACHE_DIR / "unread-protected.json"   # prefix-u marks auto-read skips
UNREAD_LOCK = CACHE_DIR / "unread.lock"
UNREAD_DWELL_FILE = CACHE_DIR / "unread-dwell.json"           # pane → when you started looking (the bar's)
# A mark is a pane id: it stays with the pane when its window moves. Files from before
# 2026-11-14 hold positions (session:window.pane), converted once by the helpers below.
PANE_ID = re.compile(r"%\d+")


def _marks_in(path):
    """The marks a file holds (its strings); none without a readable list."""
    try:
        marks = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return set()
    return {m for m in marks if isinstance(m, str)} if isinstance(marks, list) else set()


def _panes_by_position():
    """{session:window.pane: pane id} for the live tmux server; None if it doesn't answer."""
    try:
        listing = subprocess.run(["tmux", "list-panes", "-a", "-F",
                                  "#{session_name}:#{window_index}.#{pane_index}\t#{pane_id}"],
                                 capture_output=True, text=True, check=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return dict(line.split("\t", 1) for line in listing.splitlines() if "\t" in line)


def _from_before(marks):
    """True if a mark is a position: the file is from before, not converted yet."""
    return not all(PANE_ID.fullmatch(m) for m in marks)


def _converted(marks):
    """marks with each position from an old file turned into the pane at that position now;
    one that names no pane is dropped. Unchanged while tmux doesn't answer (nothing to map
    them to: they wait for the next write)."""
    if not _from_before(marks):
        return marks
    at = _panes_by_position()
    if at is None:
        return marks
    return {m if PANE_ID.fullmatch(m) else at.get(m) for m in marks} - {None}


def unread_panes(path=UNREAD_FILE):
    """The unread marks (pane ids) in unread.json, or path (UNREAD_PROTECTED_FILE); none
    without a readable file. A file from before is converted on the way (update_unread)."""
    marks = _marks_in(path)
    return update_unread(path=path) if _from_before(marks) else marks


def status_rows():
    """This host's agent panes as the status bar shows them, one dict each: pane, window_index,
    window_name, session (tmux's), where (the window as a reader names it: its index, with its
    session's name first, "oncall:3", when the server has more than one session; agent-hooks-lib's
    pane_where), engine, session_id, status (shown_status of pane_status: the one way; a background
    job doesn't change it: other hosts' count scripts know four), background (idle, a background
    job still running: item 7), quiet (its pings muted: agent-notify quiet's @notify_quiet 1, or a
    quiet swarm worker's @swarm_quiet 1; the status bar's 🔕 rule), snoozed (parked: agent-notify
    snooze's @snooze_until still ahead; the bar's 💤, out of its counts), title (its pane title, as
    the agent set it) and todo (its @todo: its card's path, the switcher's Now line)."""
    listing = subprocess.run(["tmux", "list-panes", "-a", "-F",
                              "#{pane_id}\t#{pane_pid}\t#{window_index}\t#{window_name}\t#{session_name}"
                              "\t#{@notify_quiet}\t#{@swarm_quiet}\t#{@snooze_until}\t#{pane_title}\t#{@todo}"],
                             capture_output=True, text=True).stdout
    ps = subprocess.run(["ps", "-eo", "pid=,ppid=,comm="], capture_output=True, text=True).stdout
    where, pane_pid_of, quiet, snoozed, title, todo = {}, {}, set(), set(), {}, {}
    for line in listing.splitlines():
        parts = line.split("\t")
        if len(parts) >= 5:   # 5: a test's fake tmux from before the quiet fields
            pane_pid_of[parts[0]] = parts[1]
            where[parts[0]] = parts[2:5]
            if "1" in parts[5:7]:
                quiet.add(parts[0])
            if len(parts) > 7 and parts[7].isdigit() and int(parts[7]) > time.time():
                snoozed.add(parts[0])
            title[parts[0]], todo[parts[0]] = (parts[8:10] + ["", ""])[:2]
    several = len({tmux_session for _, _, tmux_session in where.values()}) > 1
    states, history, unread, now = newest_state_by_pane(), screen_history(), unread_panes(), time.time()
    rows = []
    members = agent_panes(pane_pid_of, ps)
    # the screens classify asks for in one call, as the status bar reads them
    verdicts = pane_statuses(members, states, now, history, claude_native_status(pane_pid_of, ps))
    for pane, engine in members.items():
        window_index, window_name, tmux_session = where[pane]
        found = states.get(pane)
        verdict = verdicts[pane]
        rows.append({"pane": pane, "window_index": window_index, "window_name": window_name,
                     "session": tmux_session,
                     "where": f"{tmux_session}:{window_index}" if several else window_index,
                     "engine": engine, "session_id": (found[0].get("session_id") or "") if found else "",
                     "status": shown_status(verdict.status, pane in unread), "background": verdict.background,
                     "quiet": pane in quiet, "snoozed": pane in snoozed, "title": title[pane], "todo": todo[pane]})
    return rows


def status_label(row):
    """A row's status as swarm-sessions prints it: ◐ after an idle one with a background job, 🔕
    when its pings are muted (a row from another host's older tooling has neither: none)."""
    label = f"{row['status']} ◐" if row["status"] == "idle" and row.get("background") else row["status"]
    return f"{label} 🔕" if row.get("quiet") else label


def update_unread(add=(), remove=(), path=UNREAD_FILE):
    """Apply a delta (pane ids) to unread.json (or path, e.g. UNREAD_PROTECTED_FILE) and
    return the resulting set.

    Holds unread.lock (flock, the one agent-hooks-lib's unread_edit takes) and
    re-reads the file first: agent-state's Stop hook, prefix u, the status bar and
    the TUI all write it, and saving a whole set read earlier drops their changes
    (N5). A file from before (positions) is converted first (_converted). The file is
    replaced (temp + os.replace), so a reader gets the old or the new one, never half.
    A corrupt file counts as empty.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(UNREAD_LOCK, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = _marks_in(path)
        new = (_converted(current) - set(remove)) | set(add)
        if new != current:
            tmp = f"{path}.tmp.{os.getpid()}"
            with open(tmp, "w") as f:
                json.dump(sorted(new), f)
            os.replace(tmp, path)
        return new


def mark_read(pane):
    """A deliberate read of pane (a clicked ping, the Mac's jump-ping key; Augustin, 2026-12-02):
    its unread mark, its prefix-u protection and the status bar's dwell entry go at once, with no
    2 s dwell. Returns whether it was unread. The marks change under unread.lock (update_unread);
    the dwell file is the bar's, rewritten whole without the lock: an entry it puts back is
    harmless, dwell only counts for a marked pane. agent-jump --read calls it on the pane's host
    (this module's CLI: mark-read <pane>), the Mac's jump handler for its own panes."""
    was = pane in unread_panes()
    update_unread(remove=[pane])
    update_unread(remove=[pane], path=UNREAD_PROTECTED_FILE)
    try:
        dwell = json.loads(UNREAD_DWELL_FILE.read_text())
    except (OSError, ValueError):
        dwell = {}
    if isinstance(dwell, dict) and pane in dwell:
        del dwell[pane]
        tmp = f"{UNREAD_DWELL_FILE}.tmp.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(dwell, f)
        os.replace(tmp, UNREAD_DWELL_FILE)

    return was


def events_log_path():
    """The transition log: $AGENT_EVENTS_LOG, or ~/.cache/agent-sessions/events.jsonl."""
    return Path(os.environ.get("AGENT_EVENTS_LOG") or CACHE_DIR / "events.jsonl")


def append_event(**fields):
    """Append one JSON line to the transition log (F12): {"t": epoch s.µs, "host": short
    hostname, **fields}, in the compact form agent-hooks-lib's event_log writes. Callers
    log changes only. Rotates first (rotate_events). One write per line. Never raises."""
    log = events_log_path()
    line = json.dumps({"t": round(time.time(), 6), "host": socket.gethostname().split(".")[0], **fields},
                      separators=(",", ":"))
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        rotate_events()
        with open(log, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def rotate_events():
    """Move the log to <log>.1 once it passes AGENT_EVENTS_MAX_BYTES (2000000), holding
    events.lock without waiting for it; one old generation is kept."""
    log = events_log_path()
    limit = int(os.environ.get("AGENT_EVENTS_MAX_BYTES") or 2_000_000)
    try:
        with open(log.parent / "events.lock", "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return
            # read under the lock: a rotation that just ran leaves a small log
            if log.stat().st_size > limit:
                os.replace(log, f"{log}.1")
    except OSError:
        pass


SERVERS_TOML = Path.home() / ".config" / "agent-sessions" / "servers.toml"
SERVERS_TOML_GOOD = CACHE_DIR / "servers-toml-good.json"   # its last good copy, parsed
# servers.toml's keys and their types; any other key is an error (a typo shouldn't pass)
SERVER_FILE_KEYS = {"default": str, "et_command": list, "servers": dict}
SERVER_ENTRY_KEYS = {"host": str, "theme": str, "ssh_tunnel": int, "forward": list, "reverse": list,
                     "laptop": bool, "ssh_agent": str}
_TYPE_NAMES = {str: "a string", int: "a number", list: "a list", dict: "a table", bool: "true or false"}


def _check_keys(table, keys, where):
    for key, value in table.items():
        if key not in keys:
            raise ValueError(f'{where}unknown key "{key}" (known: {", ".join(keys)})')
        want = keys[key]
        if not isinstance(value, want) or (want is int and isinstance(value, bool)):
            raise ValueError(f"{where}{key} should be {_TYPE_NAMES[want]}, not {json.dumps(value)}")


def laptop_ports(entry):
    """The laptop ports a server's ET session holds: its tunnel's, then its forwards'."""
    tunnel = [entry["ssh_tunnel"]] if "ssh_tunnel" in entry else []
    return tunnel + [int(spec.split(":")[0]) for spec in entry.get("forward", [])]


# devbridge's port on a devserver (~/.bin/devbridge's DEVBRIDGE_SERVER_PORT default)
DEVBRIDGE_SERVER_PORT = 19999


def bridge_port(entry):
    """The laptop port the entry forwards to the server's devbridge, None without one: where the
    laptop's devbridge reaches that server, each server on its own (the checker refuses one
    laptop port for two). Derived here once for devbridge, the doctor and nvim-remote-open."""
    for spec in entry.get("forward", []):
        laptop, server = spec.split(":")
        if int(server) == DEVBRIDGE_SERVER_PORT:
            return int(laptop)
    return None


def parse_server_file(text):
    """servers.toml's content, checked (else ValueError, its message for the user): known
    keys of the right type; aliases usable as keys (panes.txt, the caches); a host per
    entry; forward/reverse as "<port>:<port>"; no spaces in values (the bash tools read
    them as words); no laptop port forwarded by two entries (ssh_tunnel and forward's first
    ports); a default naming an entry."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"not valid TOML: {e}") from None
    _check_keys(data, SERVER_FILE_KEYS, "")
    if not all(isinstance(word, str) for word in data.get("et_command", [])):
        raise ValueError("et_command should be a list of strings")
    entries, ports = data.get("servers", {}), {}
    for alias, entry in entries.items():
        where = f"[servers.{alias}]: "
        if not re.fullmatch(r"[A-Za-z0-9_-]+", alias):
            raise ValueError(f"{where}an alias takes letters, digits, - and _ only")
        if not isinstance(entry, dict):
            raise ValueError(f"{where}should be a table")
        _check_keys(entry, SERVER_ENTRY_KEYS, where)
        if not entry.get("host"):
            raise ValueError(f"{where}no host")
        for key in ("forward", "reverse"):
            for spec in entry.get(key, []):
                if not (isinstance(spec, str) and re.fullmatch(r"\d+:\d+", spec)):
                    raise ValueError(f"{where}{key} {json.dumps(spec)} isn't <port>:<port>")
        for key, value in entry.items():
            if isinstance(value, str) and re.search(r"\s", value):
                raise ValueError(f"{where}{key} can't contain spaces")
        for port in laptop_ports(entry):
            if port in ports:
                raise ValueError(f"Mac port {port} is forwarded by both {ports[port]} and {alias}")
            ports[port] = alias
    if "default" not in data:
        raise ValueError('no default = "<alias>" (the server devs opens)')
    if data["default"] not in entries:
        raise ValueError(f'default = "{data["default"]}" names no [servers.<alias>] entry')
    return data


def server_config():
    """(config, error): servers.toml, checked (parse_server_file); (None, None) without one.
    A bad file gives its last good copy (None if it never had one: no servers) and the error,
    for the doctor and `tmux-remote servers`: the tools keep working while it gets fixed."""
    try:
        text = SERVERS_TOML.read_text()
    except FileNotFoundError:
        return None, None
    except OSError as e:
        text, error = None, e.strerror
    try:
        good = json.loads(SERVERS_TOML_GOOD.read_text())
    except (OSError, ValueError):
        good = None
    if text is not None:
        try:
            config = parse_server_file(text)
        except ValueError as e:
            error = str(e)
        else:
            if not isinstance(good, dict) or good.get("config") != config:
                try:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    tmp = f"{SERVERS_TOML_GOOD}.tmp.{os.getpid()}"
                    with open(tmp, "w") as f:
                        json.dump({"saved": time.time(), "config": config}, f)
                    os.replace(tmp, SERVERS_TOML_GOOD)
                except OSError:
                    pass
            return config, None
    if isinstance(good, dict) and isinstance(good.get("config"), dict):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(good.get("saved", 0)))
        return good["config"], f"{tilde(SERVERS_TOML)}: {error}; using the last good copy ({when})"
    return None, f"{tilde(SERVERS_TOML)}: {error}; no servers until it is fixed"


def servers():
    """[(alias, fqdn, source)]: the remote-server registry (F20). $TMUX_REMOTE_SERVERS
    ("alias:fqdn ...") if set, whole (source env); else servers.toml's entries in order
    (source file; server_config), less a laptop entry except on the laptop itself (nobody
    reaches it over ssh); without that file, none. (Discovery and the older servers file
    went with Mac swarm step 9.) agent-hooks-lib's agent_servers prints this list."""
    env = os.environ.get("TMUX_REMOTE_SERVERS", "").split()
    if env:
        return [(a, f, "env") for a, _, f in (t.partition(":") for t in env) if a and f]
    config, _ = server_config()
    entries = (config or {}).get("servers", {})
    me = local_fqdn() if any(e.get("laptop") for e in entries.values()) else ""
    return [(alias, e["host"], "file") for alias, e in entries.items() if not e.get("laptop") or e["host"] == me]


def local_fqdn():
    """This host's name as the registry knows it (`hostname -f`), "" if unknown."""
    try:
        return subprocess.run(["hostname", "-f"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def tilde(path):
    s, home = str(path), str(Path.home())
    return "~" + s[len(home):] if s.startswith(home) else s


def laptop_tunnels():
    """On the laptop (servers.toml's laptop entry is this host): {server host: its tunnel's
    laptop port}; None anywhere else."""
    config, _ = server_config()
    entries = (config or {}).get("servers", {}).values()
    me = local_fqdn() if any(e.get("laptop") for e in entries) else None
    if not any(e.get("laptop") and e["host"] == me for e in entries):
        return None
    return {e["host"]: e["ssh_tunnel"] for e in entries if "ssh_tunnel" in e}


def laptop_alias():
    """servers.toml's laptop entry's alias (on any host), None without one."""
    config, _ = server_config()
    return next((alias for alias, e in (config or {}).get("servers", {}).items() if e.get("laptop")), None)


def local_alias():
    """This host's alias in the registry (its fqdn's), else its short hostname."""
    me = local_fqdn()
    return next((alias for alias, fqdn, _ in servers() if fqdn == me), me.split(".")[0])


def local_theme():
    """This host's entry's theme in servers.toml, "" without one (Mac swarm step 10): tmux loads
    ~/.tmux/themes/<theme>.conf, classic without one. From the file even with
    $TMUX_REMOTE_SERVERS set: that variable replaces the list of servers, not their attributes."""
    config, _ = server_config()
    me = local_fqdn()
    return next((e.get("theme", "") for e in (config or {}).get("servers", {}).values() if e["host"] == me), "")


# The inbox (Mac swarm step 7): what a devserver asks of the laptop waits here, on the
# devserver, until the laptop's next check of it picks it up (agent-inbox).
REQUESTS_DIR = CACHE_DIR / "requests"
REQUEST_TTL = 600   # s until pickup: a prompt shouldn't land after the laptop wakes hours later


def swarm_dir(swarm_id):
    """Swarm <id>'s folder here: $SWARM_ROOT/<id> (default ~/.cache/agent-sessions/swarm), else
    $LEGACY_SWARM_ROOT/<id> (default /tmp/swarm) when that one exists and the root's has no
    panes.txt (a swarm started before 2026-11-18). agent-hooks-lib's swarm_dir, its twin."""
    root = Path(os.environ.get("SWARM_ROOT") or Path.home() / ".cache" / "agent-sessions" / "swarm")
    legacy = Path(os.environ.get("LEGACY_SWARM_ROOT") or "/tmp/swarm")
    d = root / swarm_id
    return legacy / swarm_id if not (d / "panes.txt").is_file() and (legacy / swarm_id).is_dir() else d


def swarm_dir_sh(swarm_id):
    """The shell code that sets d to swarm <id>'s folder where it runs (another host's home and
    roots): agent-hooks-lib's swarm_dir_sh, its twin."""
    q = shlex.quote(swarm_id) if re.search(r"[^\w@%+=:,./-]", swarm_id) else swarm_id
    return (f'd="${{SWARM_ROOT:-$HOME/.cache/agent-sessions/swarm}}/{q}"; [ -f "$d/panes.txt" ] || '
            f'[ ! -d "${{LEGACY_SWARM_ROOT:-/tmp/swarm}}/{q}" ] || d="${{LEGACY_SWARM_ROOT:-/tmp/swarm}}/{q}"')


def local_port_answers(port, timeout=0.2):
    """A listener on this host's TCP <port>: on the laptop, a tunnel an ET session holds."""
    with socket.socket() as s:
        s.settimeout(timeout)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _attr_text(value):
    if isinstance(value, list):
        return ",".join(map(str, value))
    return str(value).lower() if isinstance(value, bool) else str(value)


def servers_listing():
    """(lines, error) for `tmux-remote servers`: each server with its source, servers.toml's
    attributes and this host marked; a laptop entry as a comment (never reached by ssh);
    then where the list comes from: the env and the ~/.env.d file that sets it, or the file
    and its default. error: a bad servers.toml's."""
    me = local_fqdn()
    env = os.environ.get("TMUX_REMOTE_SERVERS", "").strip()
    config, error = (None, None) if env else server_config()
    entries = (config or {}).get("servers", {})
    attrs = {e["host"]: "".join(f" {k}={_attr_text(v)}" for k, v in e.items() if k != "host")
             for e in entries.values()}
    listed = servers()
    lines = [f"{alias:<12} {fqdn:<40} {source}{attrs.get(fqdn, '') if source == 'file' else ''}"
             f"{' (this host)' if fqdn == me else ''}" for alias, fqdn, source in listed]
    shown = {fqdn for _, fqdn, _ in listed}
    lines += [f"# {alias:<10} {e['host']:<40} laptop: never reached by ssh (it reaches the servers through its tunnels)"
              for alias, e in entries.items() if e["host"] not in shown]
    if env:
        sets_it = re.compile(r"^[ \t]*(export[ \t]+)?TMUX_REMOTE_SERVERS=", re.M)
        where = next((tilde(f) for f in sorted(glob.glob(str(Path.home() / ".env.d" / "*" / "*.env*")))
                      if sets_it.search(Path(f).read_text(errors="replace"))), "your environment")
        return lines + [f"# Using $TMUX_REMOTE_SERVERS (set in {where}): while it is set,",
                        f"# {tilde(SERVERS_TOML)} is ignored; unset it to use it."], None
    if config is not None:
        lines.append(f"# from {tilde(SERVERS_TOML)} (default {config['default']})")
    elif not SERVERS_TOML.exists():
        lines.append(f"# no {tilde(SERVERS_TOML)}: no servers")
    return lines, error


MUSE_CATALOG_DIR = Path.home() / ".local" / "share" / "muse" / "model-catalog"
MUSE_SESSIONS_DIR = Path.home() / ".local" / "share" / "muse" / "sessions"


def muse_transcript(state):
    """A session's transcript: the state's transcript_path if any (claude sends it; muse
    1.4.1 sends null), else muse's layout, sessions/<y>/<m>/<d>/<session id>/session.jsonl."""
    if (state or {}).get("transcript_path"):
        return state["transcript_path"]
    sid = (state or {}).get("session_id")
    hits = sorted(MUSE_SESSIONS_DIR.glob(f"*/*/*/{sid}/session.jsonl")) if sid else []
    return str(hits[-1]) if hits else None


def muse_context_limits():
    """{model_id: context_limit} from muse's model catalog."""
    out = {}
    for f in MUSE_CATALOG_DIR.glob("*.json"):
        try:
            rows = json.loads(f.read_text()).get("rows") or []
        except (OSError, ValueError, AttributeError):
            continue
        for r in rows:
            if isinstance(r, dict) and r.get("model_id") and r.get("context_limit"):
                out[r["model_id"]] = r["context_limit"]
    return out


# Bump when muse_usage's rules change: results kept under older rules are read again.
MUSE_USAGE_RULES = 4
# From this muse on, /status anchors its context on the provider's count (see muse_usage).
MUSE_ANCHORED = (1, 4, 5)

# The committed messages muse estimates (see muse_usage), and the fields of each it measures.
MUSE_MESSAGE_FIELDS = {
    "reasoning_committed": ("provider_item_id", "encrypted_content"),
    "assistant_message_committed": ("provider_item_id", "text"),
    "assistant_tool_calls_committed": ("tool_calls",),
    "tool_result_batch_committed": ("results",),
}
MUSE_IDS = ("provider_item_id", "id", "call_id", "name", "tool_call_id")



def _utf8(s):
    return len(s.encode()) if isinstance(s, str) else 0


def _muse_message_tokens(ev):
    """What a committed message adds to muse's next prompt, as muse estimates it
    (estimate_messages_tokens, in muse's agent-context crate):
    per message, its role, ids and text in UTF-8 bytes / 4, rounded up; an encrypted reasoning
    blob counts 2/3 of its bytes; a message per tool result. 0 for any other event. (Muse also
    drops a bash result's "description" before replaying it: a few tokens, not modelled.)"""
    kind = ev.get("kind")
    if kind == "reasoning_committed":
        sizes = [len("assistant") + _utf8(ev.get("provider_item_id"))
                 + _utf8(ev.get("encrypted_content")) * 2 // 3]
    elif kind == "assistant_message_committed":
        sizes = [len("assistant") + _utf8(ev.get("provider_item_id")) + _utf8(ev.get("text"))]
    elif kind == "assistant_tool_calls_committed":
        calls = [t for t in ev.get("tool_calls") or [] if isinstance(t, dict)]
        sizes = [len("assistant") + sum(_utf8(t.get(k)) for t in calls for k in ("id", "call_id", "name", "args"))]
    elif kind == "tool_result_batch_committed":
        sizes = [len("tool") + _utf8(r.get("tool_call_id")) + _utf8(r.get("text"))
                 for r in ev.get("results") or [] if isinstance(r, dict)]
    else:
        return 0
    return sum(-(-n // 4) for n in sizes)


def _muse_anchored(version):
    try:
        return tuple(int(x) for x in str(version).split(".")[:3]) >= MUSE_ANCHORED
    except ValueError:
        return False


def _read_on(path, prev, start):
    """(usage, lines): the usage kept in prev, or start when prev was kept under other rules
    (start's "v") or the file got shorter, and the whole lines appended since its offset, the
    offset moved past them; None when the file can't be read (F13)."""
    u = {**start, **prev} if prev and prev.get("v") == start["v"] else dict(start)
    try:
        with open(path, "rb") as f:
            if os.fstat(f.fileno()).st_size < u["offset"]:
                u = dict(start)
            f.seek(u["offset"])
            data = f.read()
    except OSError:
        return None
    end = data.rfind(b"\n") + 1
    u["offset"] += end
    return u, data[:end].splitlines()


def muse_usage(path, prev=None):
    """A muse transcript, read from where prev stopped: {offset, used, model, turns, ...}.
    used: the context as muse's /status counts it (its "current prompt estimate"). Muse 1.4.5
    on (the build its runtime.session.metadata names): the last call's input tokens plus
    muse's estimate of the messages committed after that call's request (its provider
    anchor, in muse's agent crate); within 0.3K of /status
    on agent-metrics-fixtures/muse-1.4.5 (R1). An older or unnamed build, muse 1.4.4's rules:
    through the first prompt, the last input trace's bytes / 4 (muse's chars/4 proxy; the
    tool definitions aren't in it) plus what the calls after that trace wrote; from the
    second prompt on, the provider's count: the last call's input + output + reasoning
    tokens. Within 0.3K of /status on agent-metrics-fixtures/muse-1.4.4 (finding 18).
    model: the last call's (model_completed events); turns: the user prompts
    (runtime.user_intent.accepted records). Whole lines only; a shorter file, or a prev kept
    under other rules, starts over; an unreadable file returns prev (F13)."""
    start = {"v": MUSE_USAGE_RULES, "offset": 0, "used": None, "model": None, "turns": 0,
             "provider": None, "trace_bytes": None, "since_trace": 0,
             "version": None, "anchor": None, "appended": 0, "pending": 0}
    read = _read_on(path, prev, start)
    if read is None:
        return prev
    u, lines = read
    for line in lines:
        if (b"model_completed" not in line and b"runtime.user_intent.accepted" not in line
                and b"model_input_trace_recorded" not in line and b"_committed" not in line
                and b"runtime.session.metadata" not in line):
            continue
        try:
            rec = json.loads(line)
            ev = rec["payload"].get("event") or {}
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if rec.get("payload_type") == "runtime.user_intent.accepted":
            u["turns"] += 1
        elif rec.get("payload_type") == "runtime.session.metadata":
            u["version"] = ((rec["payload"].get("record") or {}).get("build") or {}).get("semver")
        elif not isinstance(ev, dict):
            continue
        elif ev.get("kind") == "model_input_trace_recorded":
            u["trace_bytes"] = (ev.get("bounded") or {}).get("total_lane_bytes")
            u["since_trace"] = 0
            u["pending"] = 0
        elif ev.get("kind") == "model_completed":
            usage = ev.get("usage") or {}
            wrote = (usage.get("output_tokens") or 0) + (usage.get("reasoning_tokens") or 0)
            u["provider"] = (usage.get("input_tokens") or 0) + wrote
            u["since_trace"] = u.get("since_trace", 0) + wrote
            u["model"] = ev.get("model")
            # the anchor: this call's input; what its request didn't hold came after its trace
            u["anchor"] = usage.get("input_tokens") or 0
            u["appended"] = u["pending"]
        else:
            added = _muse_message_tokens(ev)
            u["pending"] += added
            u["appended"] += added
    if _muse_anchored(u["version"]) and u["anchor"] is not None:
        u["used"] = u["anchor"] + u["appended"]
    elif u.get("provider") is not None:
        estimate = isinstance(u.get("trace_bytes"), int) and u["turns"] <= 1
        u["used"] = u["trace_bytes"] // 4 + u["since_trace"] if estimate else u["provider"]
    return u


def muse_trim(lines):
    """A muse transcript's lines cut down to what muse_usage reads, for fixtures: the version,
    the prompts, the input traces' sizes, the model calls and the committed messages. Ids are
    kept; every other measured string becomes x's of its UTF-8 length (muse counts bytes)."""
    def xs(v):
        return "x" * len(v.encode()) if isinstance(v, str) else v

    def keep(d, ids):
        return {k: (v if k in MUSE_IDS else xs(v)) for k, v in d.items() if k in ids}

    out = []
    for line in lines:
        try:
            rec = json.loads(line)
            payload = rec.get("payload") or {}
            ev = payload.get("event") or {}
        except (ValueError, AttributeError):
            continue
        kind = ev.get("kind") if isinstance(ev, dict) else None
        if rec.get("payload_type") == "runtime.session.metadata":
            semver = ((payload.get("record") or {}).get("build") or {}).get("semver")
            new = {"record": {"build": {"semver": semver}}}
        elif rec.get("payload_type") == "runtime.user_intent.accepted":
            new = {}
        elif kind == "model_input_trace_recorded":
            new = {"event": {"kind": kind, "model_step": ev.get("model_step"),
                             "bounded": {"total_lane_bytes": (ev.get("bounded") or {}).get("total_lane_bytes")}}}
        elif kind == "model_completed":
            new = {"event": {k: ev[k] for k in ("kind", "model", "usage", "finish_reason") if k in ev}}
        elif kind in MUSE_MESSAGE_FIELDS:
            e = {"kind": kind, **keep(ev, MUSE_MESSAGE_FIELDS[kind])}
            if "tool_calls" in e:
                e["tool_calls"] = [keep(t, ("id", "call_id", "name", "args")) for t in ev["tool_calls"]]
            if "results" in e:
                e["results"] = [keep(r, ("tool_call_id", "text")) for r in ev["results"]]
            new = {"event": e}
        else:
            continue
        out.append(json.dumps({"payload_type": rec.get("payload_type"), "payload": new}))
    return out


def _k(n):
    return f"{n / 1000:.1f}K" if n < 100000 else f"{n / 1000:.0f}K"


def muse_context_pct(usage, limits):
    """The context window used, in %, or None (no model call yet, or a model the catalog
    doesn't know)."""
    used, limit = (usage or {}).get("used"), limits.get((usage or {}).get("model"))
    return round(used * 100 / limit) if isinstance(used, int) and limit else None


def _context_text(used, limit, pct, turns):
    """"context 5% used · 50.0K / 1008K · 2 turns": the used %, like claude's statusline
    (🧠 5%) and the TUI cards; "context 50.0K used · 2 turns" without a limit or a %; ""
    before the first model call (no used count)."""
    if not isinstance(used, int):
        return ""
    size = f"{pct}% used · {_k(used)} / {_k(limit)}" if limit and pct is not None else f"{_k(used)} used"
    return f"context {size} · {turns} turn{'' if turns == 1 else 's'}"


def muse_context_text(usage, limits):
    """Muse's context line (_context_text), against the catalog's context_limit for its model:
    no % when the catalog doesn't know the model."""
    usage = usage or {}
    return _context_text(usage.get("used"), limits.get(usage.get("model")),
                         muse_context_pct(usage, limits), usage.get("turns", 0))


# Codex's /status keeps a 12K baseline out of its context %: its "% left" is
# 1 − (used − 12K) / (window − 12K), rounded (agent-metrics-fixtures/codex-0.166.0).
CODEX_BASELINE = 12000
# Bump when codex_usage's rules change: results kept under older rules are read again.
CODEX_USAGE_RULES = 1


def codex_usage(path, prev=None):
    """A codex rollout (the transcript_path its hooks send), read from where prev stopped:
    {offset, used, window, turns, version}. used: the last model call's total tokens (input +
    output, reasoning included: its token_count event's last_token_usage), what codex's /status
    calls used; window: that event's model_context_window; turns: the user's prompts
    (UserMessage items); version: the session_meta's cli_version. Exact, unlike muse's
    estimate: /status reads the same count (agent-metrics-fixtures/codex-0.166.0). Whole lines
    only; a shorter file, or a prev kept under other rules, starts over; an unreadable file
    returns prev."""
    start = {"v": CODEX_USAGE_RULES, "offset": 0, "used": None, "window": None, "turns": 0, "version": None}
    read = _read_on(path, prev, start)
    if read is None:
        return prev
    u, lines = read
    for line in lines:
        if b'"token_count"' not in line and b'"UserMessage"' not in line and b'"session_meta"' not in line:
            continue
        try:
            rec = json.loads(line)
            payload = rec.get("payload") or {}
            kind = payload.get("type")
            if rec.get("type") == "session_meta":
                u["version"] = payload.get("cli_version")
            elif rec.get("type") != "event_msg":
                continue
            elif kind == "token_count":
                # a count without info (rate limits only) changes nothing
                info = payload.get("info") or {}
                total = (info.get("last_token_usage") or {}).get("total_tokens")
                if isinstance(total, int):
                    u["used"], u["window"] = total, info.get("model_context_window")
            elif kind == "item_completed" and (payload.get("item") or {}).get("type") == "UserMessage":
                u["turns"] += 1
        except (ValueError, AttributeError):
            continue
    return u


def codex_context_pct(usage):
    """The context window used, in %, as codex's /status counts it (100 − its "% left", the
    baseline kept out), or None: no model call yet, no window, or a window within the baseline."""
    used, window = (usage or {}).get("used"), (usage or {}).get("window")
    if not isinstance(used, int) or not isinstance(window, int) or window <= CODEX_BASELINE:
        return None
    effective = window - CODEX_BASELINE
    left = max(effective - max(used - CODEX_BASELINE, 0), 0) * 100 / effective
    # rounded half up, as codex's Rust round() does
    return 100 - int(left + 0.5)


def codex_context_text(usage):
    """Codex's context line (_context_text), against the window its rollout names."""
    usage = usage or {}
    return _context_text(usage.get("used"), usage.get("window"), codex_context_pct(usage), usage.get("turns", 0))


# The claude wrapper's config (cached by the wrapper on each host): its rewrites say which models
# run with the 1M context window ("claude-opus-5-5" → "claude-opus-5-5[1m]"). Its path names the
# site's tools: it comes from the private site module (agent_site.py beside this file,
# CLAUDE_WRAPPER_CONFIG, $HOME-relative); without one, no model is known to run with the 1M window
try:
    import agent_site
    WRAPPER_CONFIG = Path.home() / agent_site.CLAUDE_WRAPPER_CONFIG
except (ImportError, AttributeError):
    WRAPPER_CONFIG = None
SMALL_WINDOW, LARGE_WINDOW = 200_000, 1_000_000   # claude's context windows, in tokens
TRANSCRIPT_TAIL = 512 * 1024   # bytes read from the end of a transcript on a first read
# Bump when claude_usage's rules change: results kept under older rules are read again.
CLAUDE_USAGE_RULES = 1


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


def claude_usage(path, prev=None):
    """A claude transcript, read from where prev stopped, else from its last TRANSCRIPT_TAIL
    bytes (a transcript runs to 25 MB): {offset, used, model}. used: the last main-thread
    answer's context tokens, input + cache creation + cache read, what its status line counts;
    model: that answer's. A subagent's answer (isSidechain) and an empty one (an API error's)
    don't count. Whole lines only; a shorter file, or a prev kept under other rules, starts
    over; an unreadable file returns prev (None on a first read)."""
    start = {"v": CLAUDE_USAGE_RULES, "offset": 0, "used": None, "model": None}
    if not prev:
        try:
            prev = dict(start, offset=max(0, os.path.getsize(path) - TRANSCRIPT_TAIL))
        except (OSError, TypeError):
            return None
    read = _read_on(path, prev, start)
    if read is None:
        return prev
    u, lines = read
    for line in lines:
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
            u["used"], u["model"] = used, message.get("model", "")
    return u


def claude_context_pct(usage, large_models):
    """A claude's context use (%), as its status line computes it (agent-tower's probe's rule,
    which agreed with 🧠 on all 41 panes that showed it, 2026-11-29): the last answer's context
    tokens over its window, 1M for a model the wrapper runs with it (large_models:
    large_window_models()) or one already past 200K, else 200K; None before its first answer."""
    used, model = (usage or {}).get("used"), (usage or {}).get("model")
    if not isinstance(used, int):
        return None
    window = LARGE_WINDOW if model in large_models or used > SMALL_WINDOW else SMALL_WINDOW
    return round(used * 100 / window)


def codex_trim(lines):
    """A codex rollout's lines cut down to what codex_usage reads, for fixtures: codex's version,
    each token count's last call and window (no rate limits), the user's prompts without their
    text; the rest dropped."""
    out = []
    for line in lines:
        try:
            rec = json.loads(line)
            payload = rec.get("payload") or {}
            kind = payload.get("type")
            if rec.get("type") == "session_meta":
                new = {"type": "session_meta", "payload": {"cli_version": payload.get("cli_version")}}
            elif rec.get("type") != "event_msg":
                continue
            elif kind == "token_count":
                info = payload.get("info")
                kept = {k: info.get(k) for k in ("last_token_usage", "model_context_window")} if info else None
                new = {"type": "event_msg", "payload": {"type": kind, "info": kept}}
            elif kind == "item_completed" and (payload.get("item") or {}).get("type") == "UserMessage":
                new = {"type": "event_msg", "payload": {"type": kind, "item": {"type": "UserMessage"}}}
            else:
                continue
        except (ValueError, AttributeError):
            continue
        out.append(json.dumps(new))
    return out


if __name__ == "__main__":
    # The bash tools' way to the one registry parser (agent-hooks-lib's agent_servers):
    #   agent_sessions_common.py servers             "alias fqdn source [key=value...]" per
    #                                                line: servers.toml's attributes, then
    #                                                bridge_port=<laptop port> (bridge_port)
    #   agent_sessions_common.py servers --listing   tmux-remote servers' table
    #   agent_sessions_common.py servers --laptop    the laptop entry's alias, or nothing
    #   agent_sessions_common.py servers --theme     this host's theme, or nothing (tmux.conf)
    #   agent_sessions_common.py servers --alias     this host's alias, else its short hostname
    #   agent_sessions_common.py mark-read <pane>    mark_read: that pane read, now
    #   agent_sessions_common.py native <pane>       claude's own status in that pane (busy,
    #                                                waiting, idle, shell), or nothing
    if sys.argv[1:] == ["servers"]:
        config, _ = server_config()
        entries = {e["host"]: e for e in (config or {}).get("servers", {}).values()}
        for alias, fqdn, source in servers():
            attrs = entries.get(fqdn, {}) if source == "file" else {}
            port = bridge_port(attrs)
            print(alias, fqdn, source, *(f"{k}={_attr_text(v)}" for k, v in attrs.items() if k != "host"),
                  *([f"bridge_port={port}"] if port else []))
    elif sys.argv[1:] == ["servers", "--laptop"]:
        print(laptop_alias() or "")
    elif sys.argv[1:] == ["servers", "--theme"]:
        print(local_theme())
    elif sys.argv[1:] == ["servers", "--alias"]:
        print(local_alias())
    elif len(sys.argv) == 3 and sys.argv[1] == "mark-read":
        mark_read(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "native":
        pane_pid = subprocess.run(["tmux", "display-message", "-p", "-t", sys.argv[2], "#{pane_pid}"],
                                  capture_output=True, text=True).stdout.strip()
        ps = subprocess.run(["ps", "-eo", "pid=,ppid=,comm="], capture_output=True, text=True).stdout
        print(claude_native_status({sys.argv[2]: pane_pid}, ps).get(sys.argv[2], "") if pane_pid else "")
    elif sys.argv[1:] == ["servers", "--listing"]:
        lines, error = servers_listing()
        print("\n".join(lines))
        if error:
            sys.exit(f"tmux-remote: {error}")
    else:
        sys.exit("usage: agent_sessions_common.py servers [--listing | --laptop | --theme | --alias]"
                 " | mark-read <pane> | native <pane>")
