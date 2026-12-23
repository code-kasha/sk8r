# sk8r 2.0

[![CI](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml/badge.svg)](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/code-kasha/sk8r?label=release)](https://github.com/code-kasha/sk8r/releases)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)](https://github.com/code-kasha/sk8r/blob/main/pyproject.toml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-sk8r--docs-0A7EA4)](https://github.com/code-kasha/sk8r-docs)

> [!NOTE]
> **Under active development.** `sk8r` 2.0 is being built here (`sk8r.core`, `sk8r.cli`, `sk8r.guard`, `sk8r.handoff`, `sk8r.workspace`, `sk8r.trucks.agy`, `sk8r.trucks.claude`, `sk8r.trucks.codex`, and offline companion docs in `sk8r.docs`). While the 2.0 release is in progress, [**sk8r 1.x is live — try it out here**](https://github.com/code-kasha/sk8r-1.x).

Keep a project moving between people and AI chats without losing context or silently corrupting files.

**What ships here today:** a zero-dependency Python 3.11+ **core library** (`sk8r.core`), its offline companion docs (`sk8r.docs`), a thin stdlib **CLI** (`sk8r.cli`, via `sk8r` or `python -m sk8r` — see [`code/cli.md`](src/sk8r/docs/code/cli.md)), domain packages for committed agreement guards (`sk8r.guard`), session handoffs (`sk8r.handoff`), and read-only workspace status (`sk8r.workspace`), plus the Bucket 2 client trucks for Antigravity (`sk8r.trucks.agy`, opt-in via `--ext agy`), Claude Code (`sk8r.trucks.claude`, opt-in via `--ext claude`) and Codex (`sk8r.trucks.codex`, opt-in via `--ext codex`). `sk8r.core` stays strictly independent of AI clients and sibling packages.

Use `sk8r setup plan|apply`, `sk8r guard check`, `sk8r handoff write|list|read|close`, `sk8r status --workspace`, `sk8r commit`, `sk8r undo list|preview|restore|resolve`, `sk8r doctor`, `sk8r --ext agy ...`, `sk8r --ext claude ...`, and `sk8r --ext codex ...`.

## The three project records

- **`TODO.md` (with a top `Pulse` section)** — where the work stands right now and what the next chat should do first.
- **`log.md`** — an append-only record of *why* decisions changed, so the next chat does not undo them.
- **`sk8r.toml`** — project settings (validated against defaults; a project can tighten safety rules, never loosen personal ones).

## How the pieces connect

```text
SetupEngine + SettingsStore  ──►  RecordsStore (Pulse & log.md)
                                          │
                                          ▼
         CoreGit (safe local commits) ◄── SafeFileWriter (locks, backups, atomic swap) ──► UndoStore
                                          ▲
                         CoreConnection (seam for extensions & AI-client adapters)
```

Start at [`src/sk8r/docs/INDEX.md`](src/sk8r/docs/INDEX.md) for the full map (or open [`code/core/safewrite.md`](src/sk8r/docs/code/core/safewrite.md) or [`code/core/git.md`](src/sk8r/docs/code/core/git.md) first).

## Try it in 10 seconds

Run from this folder with `PYTHONPATH=src` (uses a temporary folder only):

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.errors import ConcurrentChangeError
from sk8r.core.safewrite import SafeFileWriter, snapshot_file

with TemporaryDirectory() as tmp:
    root = Path(tmp) / "day-trip"
    root.mkdir()
    writer = SafeFileWriter(root, state_dir=Path(tmp) / "state")
    writer.write_text("trip.txt", "Saturday")
    snap = snapshot_file(root / "trip.txt")
    saved = writer.write_text("trip.txt", "Sunday", expected_snapshot=snap)
    assert saved.backup_path and saved.backup_path.read_bytes() == b"Saturday"
    try:
        writer.write_text("trip.txt", "Monday", expected_snapshot=snap)
    except ConcurrentChangeError:
        print("Stale edit blocked; Sunday survived.")
```

## Build on `sk8r.core` in your own package

Use `Project` as the single composition root wiring settings, safe file I/O, undo, records, setup, doctor, and `CoreConnection` (`EXTENSION_API_VERSION = 1`):

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core import Extension, Project

with TemporaryDirectory() as tmp:
    root = Path(tmp) / "my-app"
    root.mkdir()
    project = Project(root, state_dir=Path(tmp) / "state")
    project.connection.register(Extension(name="my-pkg", messages={"my.01": "Ready: {name}"}))
    plan = project.setup.plan_setup(mode="project", guard_choice="strict", project_name="my-app")
    project.setup.apply_setup(plan, confirmed=True)
    project.records().append_log("Initialized workspace")
    print(project.catalogue.render("my.01", name="my-app"))
```

## What is here

- `src/sk8r/` — the package code, split into small comment-free files with one job each.
- `src/sk8r/docs/` — companion docs shipped inside the package (`import sk8r; sk8r.docs.read("INDEX.md")`), carrying the design decisions, ruled-out alternatives, and honest limits locked to the same commit as the code.
- `tests/` — fast checks guarding safety boundaries, doc-to-code sync, and real regressions.
- `AGENTS.md` — short working rules for AI assistants.


## Run checks locally

Use Python 3.11 or newer and Git. From this folder in PowerShell:

```powershell
$env:PYTHONPATH = "$PWD/src"
python -B -m unittest discover -s tests
```

The core has no third-party runtime dependencies.
