---
name: nvc
description: >-
  Drive the user's Neovim from an agent session with `nvc`: open a file at a line, highlight
  functions, blocks or line ranges, read the notes the user left in the editor, review a commit
  or a range of commits (full diff view or light review with gutter signs), propose changes as an
  interactive diff, read diagnostics and open buffers. Use whenever the user says "show me",
  "open in nvim", "highlight", "display" some code, mentions notes ("my notes", "notes from the
  IDE"), asks to review a commit or a diff in nvim, or when a prompt arrives with an `[nvim ...]`
  context header (sent from nvim).
---

# nvc: the agent's handle on the user's Neovim

`nvc` (`~/.local/bin/nvc`, `nvc --help` for every command) talks to one Neovim per agent pane, the
one *paired* with this pane: it starts it beside your pane when none runs (without taking the
focus) and remembers the pairing, so later calls reach the same editor. It's a thin transport:
the logic lives in the nvim config (`~/.config/nvim/lua/claude/`).

## When to use it

- The user says "show me", "open in nvim", "highlight", "display" some code: open or highlight it.
- The user mentions notes ("my notes", "notes from the IDE", "get my notes"): `nvc notes`.
- The user asks to review a commit, a range of commits or a diff in nvim: `nvc review`.
- You propose changes to a file the user owns and wants to pick from: `nvc diff-review`.
- A prompt starts with an `[nvim ...]` header: the user sent it from nvim (`<leader>c*`). They're
  in nvim: work in the buffer the header names, and don't create new files for the answer.

## Rules

- **Never `nvc cmd` when a subcommand exists.** `nvc cmd '<keys>'` types raw keys: an escape
  hatch for what nothing else covers (then check `nvc errors`).
- **Don't open nvim unless the user asked** for something shown in it.
- **Close with `nvc quit`**, never `nvc cmd ':qa!'`. **`nvc kill` only when the user asks** (a hung
  nvim): it force-kills.
- **nvc or the nvim config blocks you or lacks something:** use a workaround if there is one, and
  tell the user; don't patch `nvc` or `~/.config/nvim` yourself unless asked.
- **Never set `NVC_TMPDIR`**: it moves the pairing and notes files (the test suite sets it).

## Show code

```bash
nvc src/server.rs:42                                   # open at a line
nvc --highlight-function src/server.rs:42              # the function around that line
nvc --highlight src/server.rs:57                       # any block: a loop, an if, the imports
nvc --highlight-lines src/server.rs:10-20,35-40        # line ranges
nvc --highlight-function src/a.rs:12 --highlight-lines src/b.rs:3-9   # flags chain
nvc --clear                                            # remove the highlights
```

Files open in the tab's editing window, never in a popup (a prompt the user is typing in keeps
its focus). A file from another repository moves nvim's tab to that repository's root (a
tab-local cwd). nvim rereads files changed on disk within ~2 s: no reload needed after you edit
one it shows.

## Read what the user sees

- `nvc diagnostics [file]`: the language servers' diagnostics (severity, source, path).
- `nvc buffers`: the listed buffers with their state (`modified`, `not loaded`, `active`).
- `nvc expr '<vimscript expression>'`: anything else, read-only.

These three, and `nvc notes`, need a running nvim: with none they exit 1, "No nvim instance
running", and start nothing.

## Notes the user leaves in the editor

The user marks code with notes (`<leader>nc`); they follow their text when the file changes.

1. `nvc notes`: every note, each with an id `[<n>]`, its file, line and code.
2. Address each, then remove it: `nvc notes remove <n>`. Don't `nvc notes clear` unless asked.
3. Run `nvc notes` again before moving on (to a debate, a handoff, applying changes): the user
   keeps adding notes while reviewing.

A note whose text you rewrote or deleted stays, marked `(orphaned)`, at its last line.

## Reviews

`cd` into the repository first: nvc passes your shell's directory (nvim's cwd is a fallback).

- `nvc review <rev>`: full diff view (diffview) of a commit against its parent; it checks the
  commit out first. `nvc review .`: the current commit, in place.
- `nvc review --light [<rev>]`: a **light review**: the files the commit changes open as normal
  buffers, the gutter marks what changed, the language servers work (go to definition,
  references). No rev: the uncommitted changes. With a rev it closes the repository's other
  buffers, so the buffer list is the commit's files.
- `nvc review --light X..[Y]`: every commit after X up to Y, the gutter against X. Y must be
  the checked-out commit (its default; nvc never checks out for a light review), and X an
  ancestor of it.
- `--focus <path>[:<line>]` (with `--light`): end on that file and line, to walk the user through
  stops: then `nvc <file>:<line>` and `--highlight-lines` for each stop.
- `--amend` / `--since-publish`: only what changed since the commit's previous version / since
  its last published version.
- `nvc review --close`: end a light review: back to the buffers, the current one and the cwd
  from before it (light reviews in a row count as one).

Review the real files of a checkout, not copies elsewhere: outside a project the language
servers don't start, and navigation dies with them.

## Propose changes

```bash
cat proposed.py | nvc diff-review path/to/file.py     # side-by-side diff in nvim
```

The user takes hunks (`do`/`dp`), then accepts or rejects; the result comes back to your pane.
`echo "text" | nvc send` (or `--file <path>`) types a prompt into the paired agent pane.

## Pairing and sessions

- `nvc sessions`: every nvim and the agent pane it's paired with, alive or dead.
- `nvc pair [--nvim <pane>]`: pair this pane with its window's nvim that has no agent pane (the
  pairing files were lost). An agent pane's first call that needs nvim does it by itself when the
  window has exactly one such nvim.
- `nvc clean`: remove the files of dead pairs.
- `nvc restart`: save the session, restart nvim, restore it (after a config change). Use it only
  on an idle nvim with nothing unsaved, then check that `nvc expr 'getpid()'` answers.

## Results

Status messages go to stderr, a value (`nvc expr`) to stdout; a failure exits non-zero with the
reason. `cmd`, `restart`, `quit` and `debug attach` report nothing themselves: check `nvc errors`
(startup errors, notifications, `:messages`) after them. Debugging: `nvc debug set-breakpoints
<file:line> ...`, `nvc debug attach`, `nvc debug clear-breakpoints` (DAP).
