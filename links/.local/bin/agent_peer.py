"""agent_peer — post into a local claude session's own cross-session inbox (its socket).

Claude Code gives every session an inbox: the one its SendMessage tool writes to. A post lands
outside the composer (his half-typed text stays), waits behind an open dialog, rides a busy
session's running turn (priority "next"), and starts a turn on an idle one. Any process of the
same user can post, the way Claude Code's own debug log shows (`[uds-messaging] Inject
messages`): one auth line with the session's peer token, then one JSON line per message.

Where things are (Claude Code 2.1.319, peerProtocol 1; checked the night of 2026-12-09):
- <config>/sessions/<pid>.json: the session's record (messagingSocketPath, tmux, status,
  sessionId, name); <config> is $CLAUDE_CONFIG_DIR, else ~/.claude;
- <config>/sessions/<pid>.<hash>.key: {"peerToken": ...};
- <config>/projects/<slug>/<sessionId>.jsonl: its transcript; a delivered post is an entry with
  the uuid we sent; user entries carry the session's permissionMode.
A session in bypassPermissions holds every post for its user's approval (a dialog), unless its
settings say "crossSessionInbound": "accept": post() refuses those (HeldError).
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import socket
import subprocess
import time
import uuid as uuidlib
from dataclasses import asdict, dataclass
from pathlib import Path

PRIORITIES = ("now", "next", "later")
TRANSCRIPT_TAIL = 512 * 1024


class PeerError(Exception):
    """The post couldn't be made: no session, or its inbox didn't answer."""


class NoSessionError(PeerError):
    pass


class InboxError(PeerError):
    pass


class HeldError(PeerError):
    pass


class UncertainError(PeerError):
    """The connection broke after the post may have gone: never resend it."""


@dataclass(frozen=True)
class Peer:
    pid: int
    proc_start: str
    session_id: str
    name: str
    status: str
    socket: str
    mode: str | None
    accepts_held: bool
    transcript: str | None

    def would_hold(self) -> bool:
        return self.mode == "bypassPermissions" and not self.accepts_held

    def as_json(self) -> str:
        return json.dumps(asdict(self))


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _parents() -> dict[int, int]:
    out = subprocess.run(["ps", "-eo", "pid=,ppid="], capture_output=True, text=True).stdout
    parents: dict[int, int] = {}
    for line in out.splitlines():
        fields = line.split()
        if len(fields) == 2:
            parents[int(fields[0])] = int(fields[1])
    return parents


def _descends_from(pid: int, ancestor: int, parents: dict[int, int]) -> bool:
    while pid > 1:
        if pid == ancestor:
            return True
        pid = parents.get(pid, 0)
    return False


def _pane_pid(pane: str) -> int | None:
    out = subprocess.run(
        ["tmux", "display-message", "-p", "-t", pane, "#{pane_pid}"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    return int(out) if out.isdigit() else None


def _records() -> list[dict]:
    records = []
    for path in glob.glob(str(config_dir() / "sessions" / "*.json")):
        try:
            record = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record.get("pid"), int) and _alive(record["pid"]):
            records.append(record)
    return records


def _transcript(session_id: str) -> str | None:
    found = glob.glob(str(config_dir() / "projects" / "*" / f"{session_id}.jsonl"))
    return found[0] if found else None


def _tail(path: str | None) -> str:
    if path is None:
        return ""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - TRANSCRIPT_TAIL))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _last_mode(transcript: str | None) -> str | None:
    tail = _tail(transcript)
    marker = '"permissionMode":"'
    at = tail.rfind(marker)
    if at < 0:
        return None
    start = at + len(marker)
    return tail[start : tail.find('"', start)]


def _accepts_held(pid: int) -> bool:
    """Its launch's --settings, or the user's settings.json, say crossSessionInbound accept."""
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        cmdline = ""
    if '"crossSessionInbound":"accept"' in cmdline.replace(" ", ""):
        return True
    try:
        settings = json.loads((config_dir() / "settings.json").read_text())
    except (OSError, ValueError):
        return False
    return settings.get("crossSessionInbound") == "accept"


def _peer(record: dict) -> Peer:
    transcript = _transcript(record.get("sessionId", ""))
    return Peer(
        pid=record["pid"],
        proc_start=str(record.get("procStart", "")),
        session_id=record.get("sessionId", ""),
        name=record.get("name") or "",
        status=record.get("status") or "unknown",
        socket=record.get("messagingSocketPath") or "",
        mode=_last_mode(transcript),
        accepts_held=_accepts_held(record["pid"]),
        transcript=transcript,
    )


def find_by_pane(pane: str) -> Peer:
    """The claude session running in tmux pane <pane> (this host's tmux, or $TMUX's)."""
    pane_pid = _pane_pid(pane)
    found = []
    if pane_pid is not None:
        parents = _parents()
        found = [r for r in _records() if _descends_from(r["pid"], pane_pid, parents)]
    if len(found) > 1:
        raise NoSessionError(f"{len(found)} claude sessions in {pane}: which one is meant is unclear")
    if not found:
        raise NoSessionError(f"no claude session in {pane}")

    return _peer(found[0])


def _token(peer: Peer) -> str:
    """The session's peer token: from its key file whose procStart is the record's (a dead
    session's key may be left under a reused pid); a lone key when the record names none."""
    keys = []
    for path in glob.glob(str(config_dir() / "sessions" / f"{peer.pid}.*.key")):
        try:
            key = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            continue
        if "peerToken" in key:
            keys.append(key)
    matching = [k for k in keys if str(k.get("procStart", "")) == peer.proc_start]
    if matching:
        return matching[0]["peerToken"]
    if len(keys) == 1 and not peer.proc_start:
        return keys[0]["peerToken"]

    raise InboxError(f"no inbox key of session {peer.pid}'s process (procStart {peer.proc_start})")


def post(peer: Peer, text: str, priority: str = "next", uuid: str | None = None) -> str:
    """Post <text> into <peer>'s inbox; returns the uuid sent (the transcript entry's, later)."""
    if peer.would_hold():
        raise HeldError(
            f"{peer.name or peer.pid} runs in bypassPermissions: a post would wait for its user's "
            'approval. Its settings need "crossSessionInbound": "accept".'
        )
    if not peer.socket:
        raise InboxError(f"session {peer.pid} has no inbox socket")
    uuid = uuid or str(uuidlib.uuid4())
    auth = {"type": "auth", "token": _token(peer)}
    message = {
        "type": "user",
        "message": {"role": "user", "content": text},
        "priority": priority,
        "uuid": uuid,
    }
    payload = (json.dumps(auth) + "\n" + json.dumps(message) + "\n").encode()
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(5)
        try:
            conn.connect(peer.socket)
        except OSError as e:
            raise InboxError(f"its inbox ({peer.socket}) didn't answer: {e}") from e
        try:
            conn.sendall(payload)
            conn.shutdown(socket.SHUT_WR)
            while conn.recv(4096):
                pass
        except OSError as e:
            raise UncertainError(f"the connection to its inbox broke mid-post ({e}): it may have gone") from e

    return uuid


def delivered(peer: Peer, uuid: str) -> bool:
    return f'"uuid":"{uuid}"' in _tail(_transcript(peer.session_id) or peer.transcript)


def wait_delivered(peer: Peer, uuid: str, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        if delivered(peer, uuid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


# --- One post to any runtime: the lanes swarm-tell uses (claude, muse, codex) -----------------
#
# Each lane posts by an id bound to the pane, never by a name alone: claude by its session record
# (the one live record descending from the pane), muse and codex by the session id agent-state's
# hooks recorded for that pane. Every lane ends in one Outcome; only UNREACHABLE (nothing went)
# is safe to resend.

OBSERVED, ACCEPTED, UNCERTAIN, HELD, UNREACHABLE, NO_SESSION = (
    "observed",
    "accepted",
    "uncertain",
    "held",
    "unreachable",
    "no session",
)
EXIT_OF = {OBSERVED: 0, ACCEPTED: 0, NO_SESSION: 2, UNREACHABLE: 3, HELD: 6, UNCERTAIN: 7}

# What codex and muse print when they refuse before anything is queued: the only failures that
# are safe to resend (any other failure may come after the post went: uncertain)
REFUSED_BEFORE_SENDING = ("No active session found matching", "session_messaging_unavailable")


@dataclass(frozen=True)
class Outcome:
    state: str
    detail: str

    @property
    def exit_code(self) -> int:
        return EXIT_OF[self.state]


@dataclass(frozen=True)
class Receiver:
    pane: str
    runtime: str  # claude, muse, codex, or "" (none we can name)
    session_id: str  # muse / codex: agent-state's id for the pane; claude: from its record
    endpoint: str = ""  # codex: its own app-server's socket (unix://…)


def codex_endpoint(pane: str) -> str:
    """The socket of the app-server codex's launcher runs beside the codex in <pane>, or "".

    An interactive codex is two processes, `app-server --listen unix:///tmp/codex-rc-XXXX/s`
    and its TUI; the path's link goes after startup, the socket stays at
    /tmp/codex-daemon-<uid>/<sha256 of that path>. A plain `codex queue` writes to the shared
    queue and the session takes it only at its next turn (the night of 12-09: two posts sat until
    a third came through --remote, then all three ran); through this socket it starts a turn at
    once.
    """
    pane_pid = _pane_pid(pane)
    if pane_pid is None:
        return ""
    parents = _parents()
    for pid in parents:
        if not _descends_from(pid, pane_pid, parents):
            continue
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        if "app-server" in args and "--listen" in args[:-1]:
            listen = args[args.index("--listen") + 1]
            if not listen.startswith("unix://"):
                continue
            hashed = Path(f"/tmp/codex-daemon-{os.getuid()}") / hashlib.sha256(listen[7:].encode()).hexdigest()
            for sock in (hashed, Path(listen[7:])):
                if sock.is_socket():
                    return f"unix://{sock}"

    return ""


def pane_runtime(pane: str) -> str:
    """claude, muse or codex: agent-hooks-lib's agent_pane_engine (the pane's child's name)."""
    lib = Path(__file__).resolve().parent / "agent-hooks-lib"
    out = subprocess.run(
        ["bash", "-c", '. "$1" && agent_pane_engine "$2"', "_", str(lib), pane],
        capture_output=True,
        text=True,
    ).stdout.strip()
    return out if out in ("claude", "muse", "codex") else ""


def _agent_started(pane: str) -> float:
    """When the agent now in <pane> started (epoch), or 0: the pane's oldest engine process."""
    pane_pid = _pane_pid(pane)
    if pane_pid is None:
        return 0
    out = subprocess.run(["ps", "-eo", "pid=,ppid=,etimes=,comm="], capture_output=True, text=True).stdout
    now, parents, ages = time.time(), {}, {}
    for line in out.splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and fields[0].isdigit():
            parents[int(fields[0])] = int(fields[1])
            if Path(fields[3]).name in ("claude", "muse", "codex"):
                ages[int(fields[0])] = int(fields[2])
    mine = [age for pid, age in ages.items() if _descends_from(pid, pane_pid, parents)]

    return now - max(mine) if mine else 0


def pane_bound_session(pane: str) -> str:
    """The session id agent-state's hooks recorded for <pane>, or "": the newest of its files,
    not older than the agent running there now (a crashed session leaves its file behind).
    agent-hooks-lib's pane_session_id's rule, plus that liveness check."""
    tmux_pid = subprocess.run(
        ["tmux", "display-message", "-p", "#{pid}"], capture_output=True, text=True
    ).stdout.strip()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_agent_started(pane) - 5))
    newest = ("", "")
    for path in glob.glob(str(Path.home() / ".agent-sessions" / "state" / tmux_pid / "*.json")):
        try:
            state = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            continue
        since = state.get("status_since", "")
        if state.get("pane_id") == pane and since >= started and since >= newest[0]:
            newest = (since, state.get("session_id", ""))

    return newest[1]


def receiver(pane: str) -> Receiver:
    runtime = pane_runtime(pane)
    session_id = pane_bound_session(pane) if runtime in ("muse", "codex") else ""
    endpoint = codex_endpoint(pane) if runtime == "codex" else ""
    return Receiver(pane, runtime, session_id, endpoint)


def _cli_outcome(command: list[str], text_in: str | None, ack: str, who: str) -> Outcome:
    """Run a runtime's own CLI (muse, codex) and read its answer as an Outcome."""
    try:
        proc = subprocess.run(command, input=text_in, capture_output=True, text=True)
    except OSError as e:  # no such binary; a message too long for a command line (E2BIG)
        return Outcome(UNREACHABLE, f"{command[0]} couldn't run, nothing sent: {e}")
    said = (proc.stdout + proc.stderr).strip()
    if proc.returncode == 0 and ack in said:
        return Outcome(ACCEPTED, f"accepted by {who}")
    if any(marker in said for marker in REFUSED_BEFORE_SENDING):
        return Outcome(UNREACHABLE, f"{who} refused it, nothing sent: {said}")

    return Outcome(UNCERTAIN, f"{who} answered '{said}': it may have gone; don't resend")


def deliver_claude(rx: Receiver, text: str, wait: float) -> Outcome:
    pane = rx.pane
    try:
        peer = find_by_pane(pane)
        uuid = post(peer, text, "next")
    except NoSessionError as e:
        return Outcome(NO_SESSION, str(e))
    except HeldError as e:
        return Outcome(HELD, f"{e} Or pick the paste lane: --paste.")
    except InboxError as e:
        return Outcome(UNREACHABLE, str(e))
    except UncertainError as e:
        return Outcome(UNCERTAIN, f"{e}; don't resend")
    who = f"{peer.name or peer.pid} (claude, {pane})"
    if wait_delivered(peer, uuid, wait):
        return Outcome(OBSERVED, f"observed by {who}")

    return Outcome(
        UNCERTAIN,
        f"uncertain: posted to {who}, not in its transcript within {wait:g}s (busy, or a dialog "
        "open: claude keeps it queued); don't resend",
    )


def deliver_muse(rx: Receiver, text: str) -> Outcome:
    command = ["muse", "session-message", "send", "--target", rx.session_id]
    return _cli_outcome(command, text, "accepted by Session", f"{rx.session_id} (muse, {rx.pane})")


def deliver_codex(rx: Receiver, text: str) -> Outcome:
    if not rx.endpoint:
        return Outcome(
            NO_SESSION,
            f"no app-server for the codex in {rx.pane} (a plain codex queue would wait for its "
            "next turn): nothing sent; --paste picks the paste lane",
        )
    command = ["codex", "queue", "--thread", rx.session_id, "--message", text, "--remote", rx.endpoint]
    return _cli_outcome(command, None, "Queued message", f"{rx.session_id} (codex, {rx.pane})")


def deliver(rx: Receiver, text: str, wait: float) -> Outcome:
    """Post <text> to <rx> through its runtime's own inbox; never through its composer."""
    if rx.runtime == "claude":
        return deliver_claude(rx, text, wait)
    if rx.runtime in ("muse", "codex") and not rx.session_id:
        return Outcome(
            NO_SESSION,
            f"no {rx.runtime} session bound to {rx.pane} (agent-state has none): "
            "nothing sent; --paste picks the paste lane",
        )
    if rx.runtime == "muse":
        return deliver_muse(rx, text)
    if rx.runtime == "codex":
        return deliver_codex(rx, text)

    return Outcome(NO_SESSION, f"no claude, muse or codex session in {rx.pane}: nothing sent")
