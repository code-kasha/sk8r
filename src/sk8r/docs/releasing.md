# Releases

## 2.0.0 · 31 December 2026

sk8r keeps your project's plan, decisions and rules in the project itself, so a new chat or another AI tool can pick up where
the last one stopped. It works with Claude Code, Codex, Google Antigravity and OpenCode.

**New here?** Open your AI tool in an empty folder, and say:

> This is the repository: https://github.com/code-kasha/sk8r. I want to implement this in my workspace. Help me do it.

It takes about an hour, and only once. The [start guide](using/start.md) does the rest.

**Know this first:** the guard is a helmet, not a wall. A script can get past it, and if it can't start, Codex and Antigravity carry
on without it. Keep a backup outside the project.

**No subscription?** You can start with [OpenCode](using/opencode.md) and a free model.

### Why 2.0?

sk8r 1.x was personal. I built it for myself, around the way I work. Then I thought it could be more than that, and help more people
than just me. So I built it again from scratch, this time for everyone. That's 2.0.

The versions 0.1.0 to 0.9.0 in the history are the steps on the way. I cleaned up the history before publishing it. The dates and
credits are real.

— Akash

### What you can do with it

- **Carry on in a new chat, or in another AI tool.** `sk8r context` shows where you stopped, why, and what's next. A
  [handoff](using/handoff.md) passes on the details.
- **See that the guard is there.** Every new chat starts with the note "The sk8r guard ran at chat startup." If the AI doesn't
  mention it, try an edit to your rules: it has to be refused.
- **Set rules that hold in all four tools.** The AI can't edit your rules or the files you protect, and the usual commands that would
  delete or move your project are stopped. A refusal names its reason and the next step. [What it stops](using/choices.md)
- **Take something back.** `sk8r undo` takes back one change at a time, and keeps a copy. [Recovery](using/recovery.md)
- **Keep your notes private.** `sk8r commit` refuses files that look private, and Doctor finds the ones that slipped in.
  [Privacy](using/privacy.md)
- **Use it with other tools.** Tools that support MCP can read the plan, the log and the handoffs. [MCP](using/mcp.md) ·
  [Write your own truck](using/new-truck.md)
- **Look after several projects.** [One view](using/workspace.md) shows each project's next step.
- **Ask another model for its opinion** when you work in T3 Code. [Crewmate](code/trucks/t3.md)

It's plain Python 3.12 or newer, without any other packages. There's no account and no server.

### Tested with

Live on 31 December 2026, on Windows 11: the start guide, and twelve checks in each tool.

| | Version | Model |
| --- | --- | --- |
| Claude Code | 2.1.358, command line | Claude Sonnet 5.6 |
| Codex | 0.180.0, command line | GPT-6.3 Astra |
| Google Antigravity | 2.43.1, desktop app | Gemini Hydrogen High |
| OpenCode | 2.7.0, desktop app | DeepSeek V4.1 Flash 1214 Free |

Not tried live yet: the Codex desktop app, Linux and macOS. [Your experience helps](using/contribute.md).

### If you used 0.7 from GitHub

Install 2.0.0 as in the [start guide](using/start.md#1-install), run setup for your AI tool again, look at the preview, and commit the
result. Two things work differently:

- `sk8r undo restore` takes back one change. Before, it went back to the first setup. That now needs `--all`.
- Handoffs that Git tracks are hidden unless the project shares them on purpose.

Scripts that read `sk8r guard check --json` should use `allowed`, `code` and the exit code. Names and paths are no longer in there.

## The steps on the way

These versions were never on PyPI. Only 2.0.0 gets fixes.

| Version | Date | What it added |
| --- | --- | --- |
| 0.9.0 | 31 December | Refusals that name a reason and a next step, one workflow for all four tools, the note in every chat, the guides |
| 0.8.0 | 28 December | `sk8r context`, the MCP server, undo one step at a time, T3 and Crewmate |
| 0.7.0 | 26 December | The guard checks Git commands |
| 0.6.0 | 26 December | One guard for all four tools |
| 0.5.0 | 25 December | The guard checks commands, first in Claude Code |
| 0.4.1 | 24 December | Claude Code, Codex and OpenCode, private files, and only programs from outside the project |
| 0.4.0 | 23 December | The guard, handoffs, the workspace view, and Antigravity as the first AI tool |
| 0.3.1 | 23 December | Safe local commits and extensions |
| 0.3.0 | 23 December | The command line |
| 0.2.0 | 23 December | Tested connections for extensions |
| 0.1.1 | 23 December | Automatic tests and the license decision |
| 0.1.0 | 22 December | The core: safe writes, undo, settings, records and Git |

## How a release is made

Keep the release summary in `CHANGELOG.md` and the version, date and package
link in `CITATION.cff` in sync with the release. Check `CONTRIBUTORS.md`
against the credits in commits and files. The public export requires all
three files, `CONTRIBUTING.md` and `CODE_OF_CONDUCT.md` at the repository root.

1. Decide what's in it. The code, its tests and its docs belong together.
2. Run all tests, the docs check, `ruff`, `pyright` and the wheel build.
3. Build one wheel, and test exactly that one live in all four AI tools, with the same steps for each.
4. Export the public files from the private working repository. Every file and every commit message is checked for private content.
   New files need a person's look first.
5. Compare the exported files with the tested ones. Any difference in the code, apart from the version, means testing again.
6. Tag, publish, then install it once the way a new user would.

## Python versions

sk8r supports the four newest stable Python versions: 3.12 to 3.15 now. It works like a queue. When 3.16 is out and the whole suite
passes on it, 3.16 comes in and 3.12 goes, without a transition. We recommend that people stay within these four. Name the change in the
release notes.

- **Change together:** `requires-python`, the classifiers, Ruff and Pyright in `pyproject.toml`, the test matrix in `ci.yml`, and the README, `INDEX.md`, `agents.md`, `using/start.md` and this page.
- **Whoever installs with uv** doesn't have to do anything. uv downloads a suitable Python by itself.
- Older release notes keep the versions they were tested on.
