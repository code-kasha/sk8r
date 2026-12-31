# sk8r Docs Index

These companion docs ship inside the `sk8r.docs` Python package (`src/sk8r/docs/`). They explain how `sk8r` is built, how it works, and where its honest limits are.

**Scope of this repo:** `sk8r` is a zero-dependency Python 3.11+ library (`sk8r.core`) with a thin stdlib CLI (`sk8r.cli`) and opt-in client trucks (`sk8r.trucks`). Python files stay comment-free so the code reads cleanly, and only classes and their methods may have docstrings; the conscious choices, ruled-out alternatives, Git/OS quirks, and test gaps live here instead — locked to the exact same commit as the code.

**AI agents:** start with [`agents.md`](agents.md), the short version.
This repository keeps its shared plan in `TODO.md` at the root so the default
Pulse reader can find it. Keep supporting review notes under `.sk8r/notes/`.
See the [licensing decision](licensing.md) for why sk8r uses Apache-2.0.
Use the [paired release checklist](releasing.md) to keep the code and public docs aligned.

## Ask when context is unclear

**Design principle** — People rely on AI for help. AI relies on people for
precise context. When either side is unsure, ask. The AI should first check
the available project records, explain what it knows, and ask the smallest
question that would resolve the ambiguity.

If two models share a display name, ask which provider and model ID the person
means. Keep the roster private. The answer clarifies the person's intent.
Guard still checks the active model and the requested action against project rules.

## Offline discovery (wheel or checkout)

Whether you are reading from a source checkout or an installed wheel, `sk8r.docs` is exposed directly on `sk8r` with zero network access required:

```python
import sk8r

sk8r.docs.list_topics()
print(sk8r.docs.read("INDEX.md"))
print(sk8r.docs.read("code/core/git.md"))
```

## How the pieces connect (where to start)

For local consultations see the [T3 workflow](code/trucks/t3.md) and
[Crewmate conversation map](code/crewmate.md).

`SetupEngine` + `SettingsStore` configure a project -> `RecordsStore` maintains `TODO.md` (with its top `Pulse`) and append-only `log.md` -> `SafeFileWriter` protects every write with locks, backups, and atomic swaps -> `UndoStore` previews and restores earlier versions, `CoreGit` makes safe local-only commits, and `CoreConnection` plugs in external extensions and AI-client adapters.

- **New to the codebase?** Start with [`code/core/safewrite.md`](code/core/safewrite.md) or [`code/core/git.md`](code/core/git.md).
- **For AI agents and contributors:** Every `.py` file's opening `Docs:` header points directly to its local companion doc (`src/sk8r/docs/code/core/git.md` -> `sk8r.docs.read("code/core/git.md")`). Decision IDs (`GIT-D3`, `SW-D1`, `UNDO-D4`) are permanent identifiers independent of section order. Each module has its own short companion doc so readers and agents only load what they need.

## CLI entry point (shipped today)

| Module | Code | Companion doc | Decision IDs | Status |
| --- | --- | --- | --- | --- |
| CLI entry point | `src/sk8r/cli/` | [`code/cli.md`](code/cli.md) | `CLI-D#` | Ready |
| Read-only project context briefing | `src/sk8r/context/` | [`code/context.md`](code/context.md) | `CTX-D#` | Ready |
| Read-only MCP stdio server | `src/sk8r/mcp/` | [`code/mcp.md`](code/mcp.md) | `MCP-D#` | Ready |
| Agreement & write guard | `src/sk8r/guard/` | [`code/guard.md`](code/guard.md) | `GUARD-D#` | Ready |
| Session handoffs & storage | `src/sk8r/handoff/` | [`code/handoff.md`](code/handoff.md) | `HANDOFF-D#` | Ready |
| Read-only workspace status | `src/sk8r/workspace/` | [`code/workspace.md`](code/workspace.md) | `WS-D#` | Ready |

## Client trucks (Bucket 2)

| Module | Code | Companion doc | Decision IDs | Status |
| --- | --- | --- | --- | --- |
| Truck blueprint and shared check | `src/sk8r/trucks/shared/` | [`code/trucks/shared.md`](code/trucks/shared.md) | `TRUCK-D#` | Ready |
| Google Antigravity | `src/sk8r/trucks/antigravity/` | [`code/trucks/antigravity.md`](code/trucks/antigravity.md) | `AGY-D#` | Ready |
| Claude Code (`claude`) | `src/sk8r/trucks/claude/` | [`code/trucks/claude.md`](code/trucks/claude.md) | `CLAUDE-D#` | Ready |
| Codex (`codex`) | `src/sk8r/trucks/codex/` | [`code/trucks/codex.md`](code/trucks/codex.md) | `CODEX-D#` | Ready |
| OpenCode (`opencode`) | `src/sk8r/trucks/opencode/` | [`code/trucks/opencode.md`](code/trucks/opencode.md) | `OPENCODE-D#` | Ready |
| T3 sessions and consultations | `src/sk8r/trucks/t3/` | [`code/trucks/t3.md`](code/trucks/t3.md) | `T3-D#`, `CREW-D#` | Ready |
| Crewmate conversation map | `src/sk8r/crewmate/` | [`code/crewmate.md`](code/crewmate.md) | `MAP-D#` | Ready |

## Core modules (shipped today)

| Module | Code | Companion doc | Decision IDs | Status |
| --- | --- | --- | --- | --- |
| Project composition facade | `src/sk8r/core/project.py` | [`code/core/project.md`](code/core/project.md) | `PROJ-D#` | Ready |
| Git safety & local commits | `src/sk8r/core/git/` | [`code/core/git.md`](code/core/git.md) | `GIT-D#` | Ready |
| Safe file writes & backups | `src/sk8r/core/safewrite/` | [`code/core/safewrite.md`](code/core/safewrite.md) | `SW-D#` | Ready |
| Settings & TOML patching | `src/sk8r/core/settings/` | [`code/core/settings.md`](code/core/settings.md) | `SET-D#` | Ready |
| One-go setup & drift checks | `src/sk8r/core/setup/` | [`code/core/setup.md`](code/core/setup.md) | `SETUP-D#` | Ready |
| Read-only health & leak checks | `src/sk8r/core/doctor/` | [`code/core/doctor.md`](code/core/doctor.md) | `DOC-D#` | Ready |
| Undo history & safe restore | `src/sk8r/core/undo/` | [`code/core/undo.md`](code/core/undo.md) | `UNDO-D#` | Ready |
| Extension connection & dispatch | `src/sk8r/core/connection/` | [`code/core/connection.md`](code/core/connection.md) | `CONN-D#` | Ready |
| Plan Pulse & append-only logs | `src/sk8r/core/records/` | [`code/core/records.md`](code/core/records.md) | `REC-D#` | Ready |
| Program lookup | `src/sk8r/core/programs.py` | [`code/core/programs.md`](code/core/programs.md) | `PROG-D#` | Ready |
| Path validation & link safety | `src/sk8r/core/paths.py` | [`code/core/paths.md`](code/core/paths.md) | `PATH-D#` | Ready |
| Domain exception hierarchy | `src/sk8r/core/errors.py` | [`code/core/errors.md`](code/core/errors.md) | `ERR-D#` | Ready |
| Message catalogue & overrides | `src/sk8r/core/messages.py` | [`code/core/messages.md`](code/core/messages.md) | `MSG-D#` | Ready |

## End-user task guides

These walkthroughs cover the library and CLI workflows, and setting up each AI-client truck.

| Guide | Topic |
| --- | --- |
| [`using/start.md`](using/start.md) | **Start here.** An AI agent guides someone from download to ready |
| [`using/setup.md`](using/setup.md) | Choose where setup stores settings, review the preview, and check the committed agreement |
| [`using/privacy.md`](using/privacy.md) | Check what a project shares, keep notes private, and clean up a private file you committed |
| [`using/records.md`](using/records.md) | Carry a decision into the next chat via Pulse and `log.md` |
| [`using/handoff.md`](using/handoff.md) | Leave a next action and references, then pick up or close the handoff |
| [`using/context.md`](using/context.md) | Get a compact read-only project briefing with `sk8r context` |
| [`using/mcp.md`](using/mcp.md) | Run the read-only MCP stdio server (`sk8r mcp serve`) and inspect its six tools |
| [`using/workspace.md`](using/workspace.md) | Check Git state, next steps and open handoff counts across projects |
| [`using/recovery.md`](using/recovery.md) | Save changes, handle conflicts, and undo safely |
| [`using/questions.md`](using/questions.md) | **A question?** Go straight to the part that answers it |
| [`using/choices.md`](using/choices.md) | See what the guard stops in every tool, what it doesn't, and whose choice that is |
| [`using/antigravity.md`](using/antigravity.md) | Preview and install the Antigravity plugin, then check its files |
| [`using/claude.md`](using/claude.md) | Preview and install the Claude Code hooks and workflow skill |
| [`using/codex.md`](using/codex.md) | Preview and install the Codex hooks and workflow skill |
| [`using/opencode.md`](using/opencode.md) | Preview and install the OpenCode plugin and workflow skill |
| [`using/new-truck.md`](using/new-truck.md) | Write a truck for another AI tool, with a complete example |
| [`using/contribute.md`](using/contribute.md) | See which systems and AI tools are tried, try an open one, and share what you find |
