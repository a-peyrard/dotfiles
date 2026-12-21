"""agent_detect — an agent's status from its screen and its hook state (F5).

One module for agent-status-bar and agent-sessions-tui (and agent-detect, the CLI).
Per engine, a table of rules over the pane's visible screen, checked against real
captures in agent-detect-fixtures/<engine>/<state>/ by agent-detect-test.

    detect(engine, screen) -> Match | None     what the screen alone shows
    classify(engine, hook_state, state_age, get_screen, native=…) -> WORKING | NEEDS_INPUT | IDLE
    needs_input_kind(engine, hook_state, get_screen) -> PERMISSION | QUESTION | ""

What the captures showed (claude 2.1.284, muse-model-a, 2026-09-29):
- claude working: a spinner line above the composer, "✢ Zesting… (3s · ↓ 165 tokens)";
  no "esc to interrupt" any more. While text streams there is no spinner at all, so
  an empty composer is not evidence of idle: claude is judged by the marker line
  nearest the composer (spinner, "✻ Brewed for 51s · done", "⎿  Interrupted", or the
  user's prompt, which decides nothing).
- claude dialogs replace the composer: "❯ 1. …" selectors with "Esc to cancel"
  (AskUserQuestion), "Would you like to proceed?" (ExitPlanMode). Its folder-trust dialog
  (claude 2.1.319, 2026-11-12) has unnumbered choices, "❯ No, exit" first, over "Enter to
  confirm · Esc to cancel". A tool's permission dialog (2.1.319, 2026-12-12): "Do you want
  to proceed?" over "❯ 1. Yes", "Esc to cancel · Tab to amend".
- muse working: always a status line with "esc to interrupt" above the composer
  (thinking, running a command, auto-review, retrying), so its bare composer is idle.
- muse dialogs: "Would you like to run the following command?" + "Allow this stage
  once" (herdr's "Always allow in this workspace" isn't on 1.3); "Do you trust this
  workspace?" + "Trust and continue". Paired, since muse can print any one phrase.
- muse pickers (/theme) draw a preview of a muse screen: an overlay, checked first.

What the captures showed (codex-cli 0.166.0, 2026-11-09):
- codex draws its composer as "› …" (a placeholder when empty) with no rule lines, the
  turns' prompts above it the same way.
- codex working: "• Working (5s • esc to interrupt)" above the composer (its header can
  change; a background terminal adds "· 1 background terminal running"). While text
  streams the line is gone, as claude's spinner, so codex is judged by the marker line
  nearest the composer too: the working line, "Worked for 25s • 7:04 PM" or
  "■ Conversation interrupted".
- codex dialogs: request_user_input's box (footer "… | enter to submit answer | esc to
  interrupt"), "Trust this folder?", "Hooks need review"; /permissions is a picker
  ("enter select · esc back"): an overlay.
- codex's default mode asks through request_user_input_async instead: the turn goes on (the
  model sleeps on its clocksleep tool, the working line stays), the question waits in the
  queue above the composer ("? 1 question · 16s", "shift+← to answer"); shift+← opens its
  answer panel in the composer's place: the question, an indented "› 1. …" selector and a
  footer "enter submit   ^] skip   shift+→ main prompt".
"""

import os
import re
from dataclasses import dataclass, field

WORKING, NEEDS_INPUT, IDLE = "working", "needs_input", "idle"
OVERLAY = "overlay"   # a menu over the agent: the screen says nothing about its status
# What a needs_input waits on: a permission (a command to run, a folder or hooks to trust: one
# key) or a question (a question, a plan to read); prefix N puts permissions first
PERMISSION, QUESTION = "permission", "question"

_ESCAPES = re.compile(r"\x1b\[[0-9;:?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]")
_RULE_LINE = re.compile(r"^\s*─{8,}\s*$")
_CODEX_COMPOSER = re.compile(r"› |\s+› \d+\. ")   # its prompt, or a dialog's selector (indented in a panel)


@dataclass(frozen=True)
class Rule:
    """A screen rule: every `all` pattern matches and no `none` pattern does, in `region`.

    Regions: "tail" (the last 15 non-empty lines), "bottom" (the last 2), "history"
    (the non-empty lines above the composer), "above" (the last 4 of them), "marker" (the
    one marker line nearest the composer: see MARKERS), "screen" (all of it).
    composer=True: only when a composer (claude, muse: a "❯" line between two rules;
    codex: its last "› " line, or a dialog's "› 1. …" selector) is on screen.
    kind: a needs_input rule's PERMISSION or QUESTION.
    """
    name: str
    state: str
    all: tuple = ()
    none: tuple = ()
    region: str = "tail"
    composer: bool = False
    kind: str = ""


# Lines that mark where a claude turn stands, nearest the composer first.
MARKERS = {
    "claude": (
        r"^\S+ [A-Z][\w'-]*…",                  # spinner: "✢ Zesting… (3s · ↓ 165 tokens)"
        r"^\S+ [A-Z][\w'-]* for \d+[smh]\b",    # turn done: "✻ Brewed for 51s · done 3:13 PM"
        r"^\S+ Waiting for \d+ background ",    # "✻ Waiting for 1 background agent to finish"
        r"^\s*⎿\s+Interrupted\b",               # "⎿  Interrupted · What should Claude do instead?"
        r"^❯\s+\S",                             # the user's prompt: a turn began, decides nothing
    ),
    "codex": (
        r"^• .*\(.*\besc to interrupt\)",       # working: "• Working (5s • esc to interrupt)"
        r"^\s*Worked for \d",                    # turn done: "  Worked for 25s • 7:04 PM"
        r"^■ Conversation interrupted\b",        # "■ Conversation interrupted - use /feedback …"
        r"^› \S",                               # the user's prompt: a turn began, decides nothing
    ),
}

_ESC_TO_INTERRUPT = r"(?i)\besc\s+to\s+interrupt\b"

RULES = {
    "claude": (
        Rule("plan approval", NEEDS_INPUT, all=(r"Would you like to proceed\?", r"^\s*❯ 1\. Yes"), kind=QUESTION),
        # a tool waiting for approval ("Bash command … Do you want to proceed? ❯ 1. Yes", claude
        # 2.1.319), before the selection dialog it also is
        Rule("permission dialog", NEEDS_INPUT, all=(r"^\s*Do you want to .*\?$", r"^\s*❯ 1\. Yes", r"Esc to cancel"),
             kind=PERMISSION),
        Rule("selection dialog", NEEDS_INPUT, all=(r"^\s*❯ \d+\. ", r"Esc to cancel"), kind=QUESTION),
        # AskUserQuestion by its footer, at column 0 (a quote in the transcript is indented):
        # its selector can leave the tail (wrapped option descriptions in a narrow pane) or
        # have no number (the cursor on Submit, where the footer gains "ctrl+g to edit in Vim").
        Rule("question box", NEEDS_INPUT, all=(r"^Enter to select · ", r" · Esc to cancel$"), kind=QUESTION),
        # "Is this a project you trust?" in a folder claude doesn't trust: its choices have no
        # number and the first is "No, exit", so an Enter quits (claude 2.1.319)
        Rule("folder trust", NEEDS_INPUT,
             all=(r"^\s*(❯\s+)?Yes, I trust this folder$", r"^\s*Enter to confirm · Esc to cancel$"), kind=PERMISSION),
        Rule("spinner", WORKING, region="marker", all=(MARKERS["claude"][0],)),
        Rule("turn done", IDLE, region="marker", all=(MARKERS["claude"][1],)),
        # The turn ended on background work (agents, shells): claude resumes by itself when it
        # lands, so the session is working though its Stop hook fired (claude 2.1.310)
        Rule("background wait", WORKING, region="marker", all=(MARKERS["claude"][2],)),
        Rule("interrupted", IDLE, region="marker", all=(MARKERS["claude"][3],)),
        Rule("fresh session", IDLE, region="screen", all=(r"Claude Code v\d",), none=(r"^\s*❯\s+\S",)),
    ),
    "muse": (
        Rule("picker overlay", OVERLAY, region="bottom", all=(r"\besc go back\b",)),
        Rule("command approval", NEEDS_INPUT,
             all=(r"Would you like to run the following command\?", r"Allow this stage once"), kind=PERMISSION),
        Rule("trust workspace", NEEDS_INPUT, all=(r"Do you trust this workspace\?", r"Trust and continue"),
             kind=PERMISSION),
        # With MUSE_EXPERIMENTAL_PLUGINS, new or changed plugin hooks stop it at boot until
        # trusted: the choice ("1. Review hooks 2. Trust all and continue 3. Continue without
        # trusting", a muse session's report, 2026-11-20), then one screen per hook
        # ("Enter / a: Trust this hook", captured on a dev server that day): the title is above
        # the last 15 lines
        Rule("plugin hooks review", NEEDS_INPUT, region="screen",
             all=(r"^\s*Review plugin hooks$", r"Trust (all and continue|this hook)"), kind=PERMISSION),
        Rule("esc to interrupt", WORKING, region="above", all=(_ESC_TO_INTERRUPT,)),
        Rule("idle composer", IDLE, region="above", none=(_ESC_TO_INTERRUPT,), composer=True),
    ),
    "codex": (
        Rule("picker overlay", OVERLAY, region="bottom", all=(r"^\s*enter select · esc back$",)),
        # request_user_input's box by its footer, the last line
        Rule("question box", NEEDS_INPUT, region="bottom", all=(r"\| enter to submit answer \|",), kind=QUESTION),
        # request_user_input_async (the default mode's question): the turn goes on, the model
        # sleeping under its working line, so it comes first; the question waits in the queue,
        # the last lines above the composer
        Rule("async question", NEEDS_INPUT, region="above",
             all=(r"^\s+\? \d+ questions?\b", r"^\s+shift\+← to answer$"), kind=QUESTION),
        # ... and its answer panel (shift+←), in the composer's place, by its footer
        Rule("answer panel", NEEDS_INPUT, region="bottom", all=(r"^\s*enter submit\b", r"\bshift\+→ main prompt$"),
             kind=QUESTION),
        Rule("trust folder", NEEDS_INPUT, all=(r"Trust this folder\?", r"^› 1\. Trust and continue"), kind=PERMISSION),
        Rule("hooks review", NEEDS_INPUT, all=(r"^\s*Hooks need review$", r"Continue without trusting"), kind=PERMISSION),
        Rule("working line", WORKING, region="marker", all=(MARKERS["codex"][0],)),
        Rule("turn done", IDLE, region="marker", all=(MARKERS["codex"][1],)),
        Rule("interrupted", IDLE, region="marker", all=(MARKERS["codex"][2],)),
        Rule("fresh session", IDLE, region="history", all=(r">_ OpenAI Codex \(v\d",), none=(r"^› \S",)),
    ),
}


@dataclass
class Match:
    state: str
    rule: str
    evidence: list = field(default_factory=list)
    kind: str = ""


def screen_lines(screen):
    """The screen's lines, escape sequences removed, trailing blanks dropped."""
    return [_ESCAPES.sub("", line).rstrip() for line in screen.splitlines()]


def _composer(engine, lines):
    """Index of the line where the composer starts, or None: codex's last "› " line (a
    dialog's "› 1. …" selector stands in for it, indented in the answer panel, where the
    composer goes); else the rule line above a "❯" line with a rule below it too."""
    if engine == "codex":
        return next((i for i in range(len(lines) - 1, -1, -1) if _CODEX_COMPOSER.match(lines[i])), None)
    for i in range(len(lines) - 2, 0, -1):
        if lines[i].lstrip().startswith("❯") and _RULE_LINE.match(lines[i - 1]) and _RULE_LINE.match(lines[i + 1]):
            return i - 1
    return None


def _region(engine, rule, lines, composer):
    non_empty = [line for line in lines if line.strip()]
    if rule.region == "tail":
        return non_empty[-15:]
    if rule.region == "bottom":
        return non_empty[-2:]
    if rule.region == "screen":
        return non_empty
    history = [line for line in lines[:composer] if line.strip()] if composer is not None else non_empty
    if rule.region == "history":
        return history
    if rule.region == "above":
        return history[-4:]
    if rule.region == "marker":
        markers = [re.compile(p) for p in MARKERS.get(engine, ())]
        return next(([line] for line in reversed(history) if any(m.search(line) for m in markers)), [])
    raise ValueError(f"unknown region {rule.region!r}")


def _matches(pattern, region):
    rx = re.compile(pattern, re.M)
    return [line for line in region if rx.search(line)]


def _evidence(engine, rule, lines, composer):
    """The lines by which the screen (lines, its composer's index) satisfies rule, or None."""
    if rule.composer and composer is None:
        return None
    region = _region(engine, rule, lines, composer)
    evidence = [_matches(p, region) for p in rule.all]
    if all(evidence) and not any(_matches(p, region) for p in rule.none):
        return [line for found in evidence for line in found]
    return None


def detect(engine, screen):
    """The first rule of the engine's table that the screen satisfies, as a Match, or None."""
    lines = screen_lines(screen)
    composer = _composer(engine, lines)
    for rule in RULES.get(engine, ()):
        evidence = _evidence(engine, rule, lines, composer)
        if evidence is not None:
            return Match(rule.state, rule.name, evidence, rule.kind)
    return None


# An idle agent's background job (item 7): claude ends its turn-done line with "· 1 shell still
# running" (2.1.310); codex shows "1 background terminal running · /ps to view · /stop to close"
# above its composer (0.175.0); muse shows none (not in its captures, nor in its binary's strings).
BACKGROUND = {
    "claude": Rule("shells still running", IDLE, region="marker", all=(r" · \d+ shells? still running$",)),
    "codex": Rule("background terminals", IDLE, region="above", all=(r"^\s*\d+ background terminals? running\b",)),
}


def background_job(engine, native, screen):
    """Whether an idle agent still runs a background job (a shell, a terminal): claude's own word
    (native: shell) when it has one, else its screen's BACKGROUND rule (screen None: not read)."""
    if native_hint(engine, native) is not None:
        return native == "shell"
    rule = BACKGROUND.get(engine)
    if rule is None or screen is None:
        return False
    lines = screen_lines(screen)
    return _evidence(engine, rule, lines, _composer(engine, lines)) is not None


# ── Hook state + screen ─────────────────────────────────────────────────────

NEEDS_INPUT_TOOLS = {"permission_prompt", "elicitation_dialog"}   # dialog notifications
DIALOG_TOOLS = {"AskUserQuestion", "ExitPlanMode", "request_user_input"}   # tools that wait on the user (N4; codex's question)
STALE_AFTER = 5   # seconds without a hook event before "working" is checked against the screen
# A working claude's screen always changes (a spinner timer, streamed text, tool output); an
# idle one is still (checked live on 2.1.285). So a screen no rule decides, unchanged this
# long while the hook still says working, is idle: the rewind an Esc during thinking leaves
# in a fresh session (no marker), or a missed Stop (F6 gap).
STATIC_AFTER = float(os.environ.get("AGENT_STATIC_AFTER") or 10)


# claude's own status for its session, in its ~/.claude/sessions/<pid>.json (S1; seen live on
# 2.1.319, 2026-12-12): busy while a turn runs (its background agents too), waiting on a dialog
# (an AskUserQuestion box: "input needed"; a plan approval: "permission prompt"), idle the moment a
# turn ends, is interrupted (no Stop hook: N2) or a dialog is dismissed with Esc, shell when idle
# with a background shell still running. A value not listed here gives no hint.
NATIVE_STATUS = {"busy": WORKING, "waiting": NEEDS_INPUT, "idle": IDLE, "shell": IDLE}


def native_hint(engine, native):
    """The status claude's own word (native) says, or None: another engine, no word, or a value
    NATIVE_STATUS doesn't know (a newer claude's)."""
    return NATIVE_STATUS.get(native) if engine == "claude" else None


def hook_status(state):
    """The status a state file says: needs_input (a dialog notification, or a tool that
    asks the user: a --dangerously-skip-permissions claude sends no notification for
    those), working, or idle."""
    status, tool = state.get("status"), state.get("current_tool") or ""
    if tool in DIALOG_TOOLS or (status == "waiting" and tool in NEEDS_INPUT_TOOLS):
        return NEEDS_INPUT
    if status == "working":
        return WORKING
    return IDLE


def classify(engine, hook_state, state_age, get_screen, screen_static_for=0.0, native=None):
    """An agent pane's status. get_screen() returns its screen; called only when needed.

    - claude, with its own word (native, NATIVE_STATUS): waiting is needs_input; the same
      status as the hooks', that status, the screen unread (two sources, no dialog either
      knows of); a different one (an interrupt, a dismissed dialog, background agents, no
      state file), the screen is read for a dialog only (it wins), else claude's word. The
      rules below are for the other engines and a claude without one.
    - No state file (a muse before its first prompt, a host without the hooks): the
      screen decides; no rule, or an overlay, reads as idle.
    - A state file saying idle, with a dialog on screen: needs_input (a dialog no hook
      reported); claude only, with a working screen: working (a turn that ended on its
      background agents: claude resumes by itself when they finish, the resume's hooks
      fire then).
    - A state file saying working, with no hook event for STALE_AFTER s (F6): the screen
      may say needs_input (muse's approvals fire no Notification: N3) or idle (claude's
      Stop doesn't fire on an interrupt: N2; a missed Stop). A spinner, streaming text
      or an overlay leaves it working.
    - claude only: when no rule decides, a screen unchanged for STATIC_AFTER s (the
      caller tracks it: screen_static_for) with the state that old too means idle.
    - codex only: a state file saying working, however fresh, with a question on screen:
      needs_input (while its async question waits, the model sleeps on clocksleep, 60 s a
      call, then again: the hooks look fresh each minute).
    """
    hint = native_hint(engine, native)
    if hint is not None:
        if hint == NEEDS_INPUT or (hook_state and hook_status(hook_state) == hint):
            return hint
        match = detect(engine, get_screen())
        return NEEDS_INPUT if match and match.state == NEEDS_INPUT else hint
    if not hook_state:
        match = detect(engine, get_screen())
        return match.state if match and match.state != OVERLAY else IDLE
    status = hook_status(hook_state)
    if status == IDLE:
        match = detect(engine, get_screen())
        if match and match.state == NEEDS_INPUT:
            return NEEDS_INPUT
        return WORKING if engine == "claude" and match and match.state == WORKING else IDLE
    if status == WORKING and state_age <= STALE_AFTER and engine == "codex":
        match = detect(engine, get_screen())
        return NEEDS_INPUT if match and match.state == NEEDS_INPUT else WORKING
    if status == WORKING and state_age > STALE_AFTER:
        match = detect(engine, get_screen())
        if match and match.state in (NEEDS_INPUT, IDLE):
            return match.state
        if engine == "claude" and match is None and min(state_age, screen_static_for) >= STATIC_AFTER:
            return IDLE
    return status


def needs_input_kind(engine, hook_state, get_screen):
    """What a pane classify calls needs_input waits on, PERMISSION or QUESTION, found the way
    classify found it: the hook state's tool when the hook said needs_input (claude's permission
    notification: a permission; a tool that asks, a plan, an MCP form: a question), else the
    screen's rule. "" when neither says (no dialog on screen). get_screen as classify's."""
    if hook_state and hook_status(hook_state) == NEEDS_INPUT:
        return PERMISSION if hook_state.get("current_tool") == "permission_prompt" else QUESTION
    match = detect(engine, get_screen())
    return match.kind if match else ""
