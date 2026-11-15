# Changelog

All notable changes to sk8r are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and sk8r uses
[semantic versioning](https://semver.org/) from 1.0 onwards.

## [0.1.0] — 2026-11-15

The first public version.

### Added

- **One-approval setup** (`sk8r run`): identify the project from presets, infer choices from its
  files, write `sk8r.toml`, install dependencies, fill missing local-development settings, add run
  buttons to T3 Code, and verify that servers start, all after a single yes.
- **Launching** (`sk8r start`): one terminal tab per process in Windows Terminal, tmux or
  Terminal.app, or printed commands; `--tab <t> --here` runs one tab in the current terminal.
  Plans name the full path of every program, found only in the absolute folders on `PATH`.
- **Presets**: `django`, `django-vite`, `django-expo`, `fastapi-vite`, `node-next`, `python-server`,
  with Python choices `venv`, `uv`, `poetry` and `plain`, and Node choices `pnpm`, `npm` and `yarn`.
- **Setup** (`sk8r setup`): declared, confirmed, recorded with input hashes, independent entries.
- **App settings**: missing or empty `.env` keys filled with local-development defaults; values are
  never printed or overwritten.
- **Start check** (`sk8r verify`): background launch, real HTTP answer, own process tree stopped,
  busy ports refused.
- **Readiness check** (`sk8r doctor`): read-only findings with stable codes and fixes, `--json`.
- **Undo** (`sk8r undo`): every write journalled and reversible, including editor buttons.
- **Agent guide** (`sk8r guide`): versioned instructions for AI assistants.
- **Project status and briefing** (`sk8r status`, `sk8r pack`), an optional advisory commit hook,
  and an optional Claude Code reminder.
- **Context-pack adoption** (`sk8r pack init`): one approved, undoable plan creates the briefing
  from a template, finds `TODO.md` or `todo.md` (keeping its exact spelling) or creates a starter
  list, records the plan, pack and records branch in `sk8r.toml`, adds a start-here block to
  `AGENTS.md`, and fills the generated block. `--hook` integrates the pre-commit refresh (existing
  hooks extended, `core.hooksPath` respected); `--remind claude` merges the Claude Code reminder.
  `sk8r run --pack` and the `[pack] adopt` default offer it in the one-approval plan.
