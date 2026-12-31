# sk8r for AI agents

**Helping someone use sk8r?** Read [`using/start.md`](using/start.md) and follow it. You don't need the rest of this page.
**Answering a question about sk8r?** Find it in [`using/questions.md`](using/questions.md), and read only the part it links to.
**Changing sk8r itself?** Read on. `README.md` is for people: don't read it unless your task is to edit it.

sk8r is a Python 3.12+ library and CLI with no runtime dependencies. It keeps a project's plan, log and settings safe
and readable between chats.

## Working on sk8r

[Ask when context is unclear](INDEX.md#ask-when-context-is-unclear). Check the
records first. If an ambiguity still affects the outcome, ask the person for
the missing detail. A clarification does not lift a Guard refusal.

When the person asks to **wrap up** and the project has `.sk8r/routines.toml`,
follow its mapping and the [wrap-up procedure](code/trucks/t3.md#wrap-up).
Save the task, scope, decisions and next action immediately. Skip all project
checks during wrap-up. Record unfinished verification as pending.
In T3, a saved handoff alone is incomplete. Require the current thread's
settlement receipt before reporting that settlement is scheduled. This
applies across harnesses, including after a restart or compaction.
Questions, examples and quoted requests do not trigger it.

In T3, when the person directly addresses a model for an opinion (such as
`@Opus, take a look`), follow [Crewmate](code/trucks/t3.md). This also applies
inside a consultation. Examples, quoted mentions and discussion of aliases are inert.
For requests to find, trace or resume past consultations, use the same guide's
local history commands. An invitation never implies a project task or a handoff.

1. Follow `AGENTS.md`.
2. Find your module in [`INDEX.md`](INDEX.md), then read only that module's doc. Each `.py` file names its doc under `Docs:`.
3. Change the code, its tests and its doc together.

| Path | Job |
| --- | --- |
| `src/sk8r/core/` | Safe writes, undo, settings, records, setup, Doctor, Git. Never imports the packages below |
| `src/sk8r/cli/` | The `sk8r` command |
| `src/sk8r/context/`, `guard/`, `handoff/`, `mcp/`, `workspace/` | Project context briefings, agreement checks, session handoffs, read-only MCP server, status across projects |
| `src/sk8r/trucks/`, `crewmate/` | One adapter for each AI client, the T3 workflow, and the map of consultations between models |

For development, run the checks from the repository root with `PYTHONPATH` set to `src`. The first one runs the test files in
parallel. Name a file to run only that one, such as `tests/test_guard.py`:

```sh
python -B .github/scripts/run-tests.py
ruff check src tests .github/scripts
pyright
```

The test helper disables automatic maintenance for each Git command it runs.
Otherwise Git can remove `maintenance.lock` while a test copies a repository
or compares directory snapshots to verify that Doctor made no changes.

## Using sk8r in another project

`sk8r docs read using/start.md` takes a person from download to ready, one step at a time. `sk8r docs list` shows
the other guides. In a project that already uses sk8r, start with `sk8r context`. To connect another AI tool, read
`using/new-truck.md`.
