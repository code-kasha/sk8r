# Result: rootstock, a fresh install set up in one approval

**Date:** 2026-11-15 · **Platform:** Windows 11, PowerShell 7, T3 Code · **Agent in the thread:**
`gpt-6.1-sol` · **sk8r build:** the public `main` (`11cb62a`, version 0.1.0), installed fresh with
`uv tool install git+https://github.com/code-kasha/sk8r`, guide version 7.

**Outcome: success.** On a machine where sk8r had just been uninstalled, one sentence and one
"I approve" took an untouched Django starter to configured, dependencies installed and a server that
answered **HTTP 200**, with three run buttons in T3, in about a minute and a half end to end.

## The project

A Django starter (Django on Python 3.15 through Poetry), `manage.py` at the repository root,
`poetry.lock` present, an existing environment, and a `.env.example` listing 28 settings. It keeps
its plans in `plan/` (`plan/todo.md`), not in a root `TODO.md`. It had never been set up with sk8r.

## What happened

| Time (UTC) | User | Agent / sk8r |
|---|---|---|
| 20:18:57 | "Set this project up with sk8r; follow `sk8r guide`." | Read the project's `AGENTS.md` and plan rules, then `sk8r guide` (v7) |
| 20:19:14 | | `sk8r doctor --json`: ready; `config-missing` (warn), as expected |
| 20:19:17 | | Found the T3 project id with `t3_project_list` |
| 20:19:22 | | `sk8r run --dry-run --json --t3-project <id>`: preset `django`, `python=poetry` inferred from `poetry.lock` |
| 20:19:29 | | Summarised the plan and asked for one yes; advised leaving the context pack off (the project keeps its own plans) |
| 20:19:50 | "I approve" | `sk8r run --yes --t3-project <id>` |
| 20:20:11 | | Done: `poetry install` (nothing to update), 3 `.env` keys added (names only), start check **HTTP 200**, process stopped |
| 20:20:25 | | Reported the four states and Ctrl+R; noted `sk8r status` failed (see below) |

**Approval to verified start: about 21 seconds** (20:19:50 → 20:20:11), with dependencies already
present. **Whole session: 88 seconds.** No trust step appeared in the plan, as designed: the
configuration was written by sk8r itself in that run, so its commands were approved with it.

## What sk8r wrote

`sk8r.toml` and `t3.json` (untracked, left for the user to keep or undo), three buttons in T3's
settings (backup first), and `ALLOWED_HOSTS`, `DATABASE_URL` and `DEBUG` in the ignored `.env`. The
plan printed `program: …\poetry.exe` for the setup command.

## What did not go well

1. **`sk8r status` failed** with "plan file missing on working tree (main): TODO.md". The project has
   not adopted the context pack, yet sk8r assumed the default `TODO.md`; doctor likewise warned
   `plan-missing` and `pack-missing` with the fix "Restore the configured document", although nothing
   was configured.
2. **Task lists outside the root are not found.** The project's list is `plan/todo.md`; detection only
   looks for `TODO.md` or `todo.md` at the root.
3. **Optional settings read as required.** Setup printed "Required app settings:" followed by all 28
   keys from `.env.example` and then "Missing app settings: …" for 25 of them, while doctor calls the
   same keys optional (`env-unset`). The long list is noise for a working app.
4. **The Django preset listens on every network interface** (`runserver 0.0.0.0:8000`) by default,
   unlike `django-vite` and `django-expo`, which use localhost and keep `0.0.0.0` for a `lan` variant.
   The start check uses `127.0.0.1`, but the server is reachable from the local network meanwhile.
5. **"Press Ctrl+R" is out of date.** The buttons appeared in T3 on their own; sk8r's output and the
   guide still tell the user to press Ctrl+R.

## Afterwards

Akash chose to undo the trial: `sk8r undo --yes` removed `sk8r.toml`, `t3.json`, the three T3 buttons
and the setup record, and restored `.env` exactly (two keys that had been empty are empty again, one
added key removed, the user's own values untouched). `git status` was clean afterwards. The undo
listing repeats the setup record (created, modified, created), which is harmless but noisy.

## Not checked

The project's own test suite, macOS and Linux.
