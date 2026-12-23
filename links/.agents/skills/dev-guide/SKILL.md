---
name: dev-guide
description: >
  Augustin's coding preferences, any language: consistency, DRY, simplicity, tests (given/when/then,
  it_should_ names, tests before refactoring), one concern per step, readable structure, blank lines
  as paragraphs; Python: shared tuples become NamedTuples or dataclasses. Read before writing,
  changing or reviewing code, plus the file for the language
  (python.md, rust.md); check the diff against it before calling a change done.
---

# Dev guide

Augustin's preferences for code in any language. Repo rules (its agent rules files, linters) win
where they conflict. Language-specific preferences live beside this file, one file per language: read
the one for the language you're writing.

| File | Language |
|---|---|
| [python.md](python.md) | Python |
| [rust.md](rust.md) | Rust |

A preference that holds in one language only goes in that language's file (create it if needed,
and add a row above); one that holds everywhere goes here.

## Preferences

- **Consistency first**: Before writing or modifying code, always read the surrounding code to match its style, patterns, and conventions. Don't introduce a new pattern when one already exists nearby.
- **DRY**: Don't repeat yourself. Extract shared logic. If you see duplication, refactor it.
- **Keep it simple**: MVP-focused. Challenge over-engineering. Don't add abstractions, configurability, or indirection unless there's a clear need right now. Ask "do we really need this?" before adding complexity.
- **Tests**: Follow the existing test patterns in the codebase. Look at neighboring test files for structure, naming, fixtures, and assertion style before writing new tests. Use given/when/then structure in test bodies. Name tests as sentences starting with `it_should_` (`it_should_return_error_when_device_not_found`); add the `test_` prefix only where the framework requires it (Python `unittest`, pytest). In an existing file, weigh what the new tests add to it: adding several tests to a file with only a few, use this style; adding one or two to a file with many, follow the file's convention. Say which you chose when presenting the change.
- **Tests before refactoring**: When refactoring, write or update tests FIRST against the current behavior, verify they pass, THEN refactor. The tests serve as a safety net to validate correctness of the refactor. Never refactor and write new tests in the same step.
- **One concern per step**: Don't combine behavior changes with structural changes. Separate refactoring (no behavior change) from feature work (behavior change). This makes each step independently verifiable.
- **Readable structure**: a top-level function should read like the algorithm's pseudo code (each step a call or a short block, in order); make branching on a mode visible where it happens, not hidden inside a helper; keep sibling helpers the same kind (all free functions or all methods). Add a short comment before a step whose *why* isn't visible in the code; not on self-explanatory lines.
- **Blank lines as punctuation**: Use blank lines to separate logical concepts within functions — like paragraphs in prose. Group tightly related lines together (vertical density), separate distinct steps with a blank line (vertical openness). A wall of uninterrupted code is hard to scan. Don't go overboard — but never write a 20-line method as one unbroken block either. Settled cases (Augustin, 2026-11-20, a review; Python and Rust alike):
  - Setup lines stay with the loop they feed: an accumulator or cursor init (`devices: set[int] = set()`, `current = address`) sits right above its `for`/`while`, no blank line between.
  - A short loop body (5-6 lines) stays compact: no blank line after a `continue`/`return` guard inside it. Two consecutive loops are two steps: a blank line between them.
  - A final `return` after a block (loop, `if`, `with`) gets a blank line before it, so it doesn't read as part of the block.

  ```python
  owner_by_path: dict[str, int] = {}
  for item in items:
      path = normalize_path(item.path)
      if path is None:
          continue
      owner = self._owner_of(self._parents_of(path, index))
      if owner is not None:
          owner_by_path[item.path] = owner

  claims = collections.Counter(owner_by_path.values())
  resolved: set[str] = set()
  for item in items:
      owner = owner_by_path.get(item.path)
      if owner is None or claims[owner] > 1:
          continue
      item.owner = f"user{owner}"
      resolved.add(item.path)

  return resolved
  ```

## Before calling a change done

Read the diff, not the editor buffer, against the list above and the language file. Code ported
from a prototype or an experiment counts as new code: it gets the same check. The comments that
led to this guide (2026-11-05: blank lines, in a Python stack and in a Rust session) were all on
code that looked finished.
