# Changelog

All notable changes to sk8r are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and sk8r uses
[semantic versioning](https://semver.org/) from 1.0 onwards.

## [1.0.1] — 2026-11-16

### Fixed

- The project page on PyPI shows the logo and working links: the README now uses absolute URLs,
  since PyPI cannot resolve paths relative to the repository.

## [1.0.0] — 2026-11-16

The first release on PyPI (`uv tool install sk8r`), rehearsed as 1.0.0rc1 on TestPyPI.

### Added

- **Repository trust** (`sk8r trust`): sk8r runs a project's declared commands only after you
  approve them once on your machine; any change to them asks again and shows what changed.
  Approvals live outside the repository. `sk8r run`'s plan includes the commands when they are
  new or changed; configuration sk8r writes itself is approved automatically. Doctor reports the
  trust state, and the agent guide (version 7) tells assistants to show the commands in full.

### Changed

- `sk8r status`, `sk8r pack` and doctor work in projects that never adopted the context pack:
  status says there is no task list and suggests `sk8r pack init` instead of failing.
- When `sk8r.toml` sets no records branch, sk8r uses `main`, then `master`, then the checked-out
  branch, so status, pack and the commit hook work in `master` repositories.
- `sk8r pack init` also finds task lists in `plan/` and `docs/`.
- The `django` preset serves on localhost by default; a `lan` variant serves on the local network.
- Setup separates required from optional app settings and shortens long lists.
- Run buttons appear in T3 on their own; Ctrl+R is only a fallback (agent guide version 8).
- The start check only connects to this machine (`localhost`, `127.0.0.0/8`, `[::1]`); other
  `check_url` hosts are configuration errors and external preview URLs are never fetched.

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
