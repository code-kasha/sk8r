# Result: lead-platform, four attempts and what each one taught

**Date:** 2026-11-15 · **Platform:** Windows 11, PowerShell 7, T3 Code · **Project:** a Django REST
API in `backend/` (`requirements.txt`, no virtual environment) and a React/Vite app in `frontend/`
(pnpm), PostgreSQL in production.

**Outcome: partly successful, and the most useful test so far.** Each attempt failed in a different
place, and each failure became a fix in sk8r. In the end sk8r configured the project, created the
backend's virtual environment and installed its pinned dependencies; the remaining blocker was the
app's own database setting, which sk8r now fills automatically for new projects.

## Attempt 1: stopped at the first step (sk8r fault)

- **What happened:** the agent ran `sk8r doctor --json`, which reported the missing `sk8r.toml` as a
  **block** (`config-invalid`). The guide said to stop on blocks, so nothing was written; no buttons
  appeared.
- **Why:** a missing `sk8r.toml` is a new project's normal start, and no test had covered it.
- **Fixed in Step 2.10:** a missing file is now `config-missing`, a warning.

## Attempt 2: the backend button ran the wrong Python (mostly sk8r's fault)

Reported by Akash in `docs/sk8r-test-feedback.md` in the lead-platform repository.

- The automatic preview proposed `python=uv` with `uv sync`, although the backend has only
  `requirements.txt` (presets had fixed defaults).
- The agent then chose `python=plain` explicitly (an agent mistake), so the backend commands used the
  global `python` and setup installed only Node packages.
- Doctor and the dry run passed: they only proved that `python` existed on PATH.
- Clicking **backend (lan)** failed in `migrate`:
  `ModuleNotFoundError: No module named 'decouple'`. The global interpreter (Python 3.14) had
  Django 5.2.17; the project pins Django 6.0.7 and python-decouple 3.8.
- The buttons appeared only after Ctrl+R and a manual import of `t3.json`.
- **Fixed in Step 2.11:** choices are inferred from the project's files (`requirements.txt` → `venv`);
  `plain` warns; setup is recorded, so an empty or outdated `.venv` is not "set up"; `sk8r start`
  refuses tabs whose setup is incomplete; a reviewable `--replace` repair.

## Attempt 3: repair and install approved, then the database (project configuration)

Each action approved separately by Akash.

| Action | Result |
|---|---|
| Repair (`sk8r init --preset django-vite --replace dev --yes`) | Only the generated profile changed: backend default and LAN commands moved to the venv's Python; a Python setup entry added. `t3.json` unchanged, so no re-import |
| Setup (`sk8r setup dev --yes`) | Both entries completed: pnpm packages, then `backend/.venv` with **35 Python packages**, including Django 6.0.7, djangorestframework 3.17.1, python-decouple 3.8. Imports of `django` and `decouple` confirmed in the venv |
| Doctor | No blocks; the backend plan used `backend\.venv\Scripts\python.exe` |
| One backend launch | `migrate` ran in the venv and stopped: `ImproperlyConfigured: settings.DATABASES is improperly configured. Please supply the ENGINE value.` Nothing left listening on port 8000 |

**Why:** the project builds `DATABASES` from `DATABASE_URL` (PostgreSQL, empty default), and no
usable value reached Django. The `.env` file was never opened by the assistant.

## Attempt 4: SQLite for local development

- Akash chose SQLite for local work. Two lines were appended to the git-ignored `.env` without reading
  it: a dated comment and `DATABASE_URL=sqlite:///db.sqlite3`.
- Evidence afterwards: `backend/db.sqlite3` was written at 16:36:03 (local time), so `migrate` ran; the
  setup records were refreshed at 16:36:18–23. No HTTP answer was recorded, so a running server is
  **not confirmed** for lead-platform.
- **Automated in Step 2.13:** setup now fills missing local-development settings (Django:
  `DATABASE_URL=sqlite:///db.sqlite3`, a generated `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`), names only,
  never overwriting a value. **Step 2.14** adds the start check that would have confirmed it.

## The four states for lead-platform today

| State | Result |
|---|---|
| Configured | yes (repaired `venv` profile; `sk8r.toml` and `t3.json` uncommitted in the project) |
| Dependencies installed | yes (both setup entries recorded) |
| Dry-run verified | yes |
| Launched | **not confirmed** (migrations ran; no HTTP answer recorded) |

## Terminal output kept from the runs

From the approved launch in attempt 3 (stderr, last lines):

```text
  File ".../backend/.venv/Lib/site-packages/django/db/backends/dummy/base.py", line 21, in complain
    raise ImproperlyConfigured(
django.core.exceptions.ImproperlyConfigured: settings.DATABASES is improperly configured. Please supply the ENGINE value. Check settings documentation for more details.
```

From the approved setup in attempt 3:

```text
Done in 5ms using pnpm v12.3.4
Successfully installed Django-6.0.7 ... djangorestframework-3.17.1 ... python-decouple-3.8 ...
  Completed: Node dependencies
  Completed: Python virtual environment and requirements
```

## What lead-platform changed in sk8r

| Failure | Fix |
|---|---|
| Missing `sk8r.toml` blocked the guide | `config-missing` warns (2.10) |
| `uv` proposed for a requirements project | Inference from manifests (2.11) |
| Global Python with the wrong Django | `venv` choice, `{venv_python}`, `plain` warning (2.10, 2.11) |
| Empty `.venv` counted as set up | Recorded setup with input hashes; start refuses until complete (2.11) |
| A Node failure could stop the Python setup | Independent setup entries (2.11) |
| Buttons needed a manual import | Written directly into T3's settings, then Ctrl+R (2.12) |
| No database setting | Local-development `.env` defaults (2.13) |
| "Ready" without proof of a start | `sk8r verify` and the four states (2.14) |

## Limits of this result

- Windows only; one machine.
- lead-platform was never re-run end to end with the final build (Steps 2.12–2.14); that run is the
  next useful data point.
