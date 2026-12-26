# sk8r for AI agents

**Helping someone use sk8r?** Read [`using/start.md`](using/start.md) and follow it. You don't need the rest of this page.
**Changing sk8r itself?** Read on. `README.md` is for people: don't read it unless your task is to edit it.

sk8r is a Python 3.11+ library and CLI with no runtime dependencies. It keeps a project's plan, log and settings safe
and readable between chats.

## Working on sk8r

1. Follow `AGENTS.md`.
2. Find your module in [`INDEX.md`](INDEX.md), then read only that module's doc. Each `.py` file names its doc under `Docs:`.
3. Change the code, its tests and its doc together.

| Path | Job |
| --- | --- |
| `src/sk8r/core/` | Safe writes, undo, settings, records, setup, Doctor, Git. Never imports the packages below |
| `src/sk8r/cli/` | The `sk8r` command |
| `src/sk8r/context/`, `guard/`, `handoff/`, `mcp/`, `workspace/` | Project context briefings, agreement checks, session handoffs, read-only MCP server, status across projects |
| `src/sk8r/trucks/` | One adapter for each AI client |

Run the checks from the repository root, with `PYTHONPATH` set to `src`:

```sh
python -B -m unittest discover -s tests
ruff check src tests
pyright
```

## Using sk8r in another project

`sk8r docs read using/start.md` takes a person from download to ready, one step at a time. `sk8r docs list` shows
the other guides. In a project that already uses sk8r, start with `sk8r context`. To connect another AI tool, read
`using/new-truck.md`.
