# Result: operations-api, set up end to end in one approval

**Date:** 2026-11-15 · **Platform:** Windows 11, PowerShell 7, T3 Code · **Agent in the thread:**
`gpt-6.1-sol` · **sk8r build:** `4b9f007` (Step 2.14, the same code later merged into `main` as
`77b63a0`), guide version 4.

**Outcome: success.** One sentence and one "approve it" took an untouched Django project to
configured, dependencies installed and a server that answered **HTTP 200**, with run buttons in T3
after a Ctrl+R. No manual import, no hand-edited `.env`.

## The project

A Django REST API (Python 3.13, Django 5.2, uv, Ruff, pytest), `manage.py` at the repository root,
`uv.lock` present, an existing `.venv`, a `.env.example` listing 12 settings. It had never been set
up with sk8r.

## What the user did

| Time (UTC) | User | Agent / sk8r |
|---|---|---|
| 12:46:43 | "Set this project up with sk8r; follow `sk8r guide`." | Read the guide (v4), the project's docs and `AGENTS.md` |
| 12:46:56 | | `sk8r doctor --json`: ready; `config-missing` (warn), as expected for a new project |
| 12:46:59 | | Found the T3 project id with `t3_project_list` |
| 12:47:05 | | `sk8r run --dry-run --json --t3-project <id>`: plan shown |
| 12:47:11 | | Asked for one yes for the whole plan |
| 12:47:39 | "approve it" | `sk8r run --yes --json --t3-project <id>` |
| 12:47:50 | | Finished: all four states true, `launched: HTTP 200` |
| 12:48:21 | | The project's own checks: Ruff, formatting, `manage.py check`, migrations, **346 tests passed**, OpenAPI schema valid |
| 12:48:32 | | Committed `sk8r.toml` and `t3.json` locally; told the user to press Ctrl+R |
| 12:49:36 (18:19:36 local) | Clicked **server check** in T3 | `sk8r verify dev --tab server`: HTTP 200 again |
| 12:49:42 (18:19:42 local) | Clicked **dev setup** in T3 | `uv sync`, recorded again |

**Time from approval to a verified start: about 11 seconds** (12:47:39 → 12:47:50). The fast
install is because the project already had a `.venv` with its packages: `uv sync` reported
"Resolved 31 packages in 1ms, Checked 29 packages in 138ms". A fresh clone would spend longer here.

## The plan sk8r showed and carried out

1. Write `sk8r.toml`: preset `django`, `python=uv` (inferred from `uv.lock`), port 8000.
2. Write `t3.json` (3 buttons).
3. Write the 3 buttons into T3's settings for this project (backup made first).
4. Setup: `uv sync`.
5. App settings: add `SECRET_KEY`, `ALLOWED_HOSTS`, `DATABASE_URL`, `DEBUG` to `.env` (names only;
   values never shown).
6. Start check: `uv run python manage.py runserver 0.0.0.0:8000`, wait for
   `http://127.0.0.1:8000/admin/login/`, stop it.

## The four states (from sk8r's JSON result)

| State | Result | Reason |
|---|---|---|
| Configured | yes | configuration exists |
| Dependencies installed | yes | setup recorded |
| Dry-run verified | yes | doctor paths/programs passed |
| Launched (server) | **yes** | **HTTP 200** |

`port_free: true` after the check: sk8r stopped its own server.

## Terminal output kept by sk8r

The start check captures the app's output under `.git/sk8r/verify/`. Both runs, verbatim:

```text
Watching for file changes with StatReloader
[15/Nov/2026 18:17:49] "GET /admin/login/ HTTP/1.1" 200 4164
```

```text
Watching for file changes with StatReloader
[15/Nov/2026 18:19:36] "GET /admin/login/ HTTP/1.1" 200 4164
```

The first comes from `sk8r run`, the second from the user clicking **server check** in T3. Output
from the **server** button itself is not stored by T3 or sk8r.

## Buttons in T3 (after Ctrl+R)

| Button | Command |
|---|---|
| server | `sk8r start dev --tab server --here` |
| server check | `sk8r verify dev --tab server` |
| dev setup | `sk8r setup dev --yes` |

## Warnings, and what was not shown

- `env-unset` (warn, never blocking): 8 optional settings from `.env.example` without defaults
  (`DJANGO_SETTINGS_MODULE`, `CSRF_TRUSTED_ORIGINS`, `ORGANISATION_NAME`, `ORGANISATION_SECTOR`,
  `TRUST_PROXY_HTTPS`, `SITE_REVISION`, `DEMO_UNTIL`, `DEMO_PASSWORD`). The app started without them.
- `plan-missing`, `pack-missing`: the project does not use sk8r's context pack; expected.
- sk8r's change journal recorded 7 entries, so `sk8r undo` can reverse the setup.

## Limits of this result

- One project, one machine, Windows only.
- Dependencies were already present, so this does not measure a cold install.
- The agent also committed `sk8r.toml` and `t3.json` in the project, following the project's own
  rules; sk8r itself does not commit.
- In `--json` mode, sk8r's human preview on stderr still prints the plan as JSON; the readable
  numbered plan appears in plain mode. A cosmetic follow-up.
