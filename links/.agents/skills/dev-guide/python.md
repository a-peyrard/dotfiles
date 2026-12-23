# Dev guide: Python

On top of [SKILL.md](SKILL.md). The repo's own rules (its Python rules file, type checker and linter) win
where they conflict.

- **Tuples become `NamedTuple` or dataclass once shared**: a tuple is fine if it's a one-off in a
  single function; as soon as it has several uses (a dict key built in one place and read in
  another, a type alias, a field of another type), use a `typing.NamedTuple` (immutable, still a
  tuple: hashable, sortable, a JSON list) or a `@dataclass`, and read fields by name, not `t[0]`.
  Narrow with `isinstance(x, TheNamedTuple)`, not `isinstance(x, tuple)`. (2026-11-05, a
  check's `Denial`, `ToolExit`, `Signal`.)
