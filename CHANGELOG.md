# Changelog

All notable changes to sk8r are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and sk8r uses
[semantic versioning](https://semver.org/) from 1.0 onwards.

## [1.0.2] — 2026-11-19

Fixes found by the first real project to adopt sk8r.

### Fixed

- T3 button ids follow T3's rule (1 to 24 of `a-z`, `0-9`, `-`): a long id keeps its start and
  ends in a short hash. Previously a variant's check button could exceed 24 characters, and T3
  refused the whole set.
- A profile that doctor blocks no longer stops every other profile's T3 buttons: it is left out
  with a warning, and doctor's `t3.json` check agrees.
- Editing tool settings in `pyproject.toml` no longer asks for setup: the uv and Poetry setups in
  the presets watch only their lock file. Existing `sk8r.toml` files keep their inputs until edited.
- Django presets no longer write generic settings the app may not read: the settings file sits
  beside `manage.py`, defaults fill only keys the project's example file lists, and there is no
  SQLite `DATABASE_URL` default. `sk8r setup` and `sk8r run` name the file before writing.

### Changed

- `sk8r run --t3 auto` is the new default: buttons go straight into T3's settings when the T3
  project is known, and into `t3.json` otherwise. T3 has no import for `t3.json`, so the
  instructions to import it are gone.
- sk8r remembers a repository's T3 project id after the first `--t3-project`, so later runs need
  none; worktrees share it.
- Backups of T3's settings go into sk8r's own folder and only the newest 3 are kept; nothing is
  written beside T3's settings file any more.
- Your T3 project defaults (model, thread mode) are written into a project only with
  `--t3-defaults`.
- `sk8r trust` and the approval prompt name what changed (`added:` and `removed:` lines) last,
  right above the question, and doctor's `trust-changed` names up to three changes instead of
  only counting them.
- `sk8r run` no longer offers `sk8r pack init` to a project that already has a context pack.
- Agent guide version 10.

### Added

- `[pack] max_task_chars` cuts long task titles in the context pack with an ellipsis, keeping
  each `file:line` reference (0, the default, keeps them whole).
- **Project presets:** a repository's own `.sk8r/presets/<name>.toml` is found before sk8r's
  presets by `--preset`, `sk8r presets` and `sk8r run`'s detection, and wins when it matches.
  Doctor's `preset-drift` warns when a profile added from it no longer matches the preset;
  `sk8r init --preset <name> --replace <profile>` updates the profile after showing the diff.
- Detect paths can list alternatives (`a | b`) and use `*` in one folder; `django-expo` now
  detects an Expo app inside a workspace (`frontend/apps/*/app.*`).
- `sk8r t3 clean` removes sk8r buttons left in T3's settings (repository gone, id replaced, or
  a project you name) and old sk8r backups beside T3's settings, after showing them and asking.
  Doctor reports them as `t3-leftovers`.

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
