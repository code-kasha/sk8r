# sk8r for AI agents

The short version of the project, for agents. `README.md` is for people: don't read it unless your task is to edit it.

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

Run `sk8r docs read using/setup.md`. Show the person the setup plan and wait for their yes before applying it.
`sk8r docs list` shows the other guides. To connect another AI tool, read `using/new-truck.md`.
