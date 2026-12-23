# Dev guide: Rust

On top of [SKILL.md](SKILL.md). The repo's rules and `clippy` win where they conflict.

- **Branch on a mode with a `match` at the call site**, not inside a helper that takes the mode.
- **Don't compute placeholder values (an empty map) only to satisfy a borrow.**
