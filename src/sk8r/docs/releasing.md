# Paired release checklist

Use this checklist for each code and public docs release until sk8r 2.0 has a dedicated directory in `sk8r-docs`.

1. Agree on the release scope and pair the code and docs changes with links to the tracking issues. Record the candidate commit in each repository.
2. In the code repository, update the package version and homepage. Run the core suite, doc sync, type checks, and wheel build. Check that the wheel includes the packaged docs and license.
3. In the public docs repository, rerun every runnable example against that exact code candidate. Use temporary project and state directories. Record the code SHA, platform, Python version, and results, and label any interactive walkthrough that still needs a live run.
4. Update both short homepages together. Show the current version. Pin public links to the code tag, including its packaged docs index and any linked decision records. Publish or resolve the code tag before publishing docs that link to it.
5. Review the pair together. After publication, check that the tag resolves to the reviewed code commit, the public docs point to the same release, and links resolve. Record both published SHAs in the release issue.

## Python versions

sk8r supports the four newest stable Python versions: 3.12 to 3.15 now. It works like a queue. When 3.16 is out and the whole suite
passes on it, 3.16 comes in and 3.12 goes, without a transition. We recommend that people stay within these four. Name the change in the
release notes.

- **Change together:** `requires-python`, the classifiers, Ruff and Pyright in `pyproject.toml`, the test matrix in `ci.yml`, and the README, `INDEX.md`, `agents.md`, `using/start.md` and this page.
- **Whoever installs with uv** doesn't have to do anything. uv downloads a suitable Python by itself.
- Older release notes keep the versions they were tested on.

## v0.8.0rc2 (local candidate)

- **Install it with uv:** `uv tool install "sk8r>=2"`. It goes out as plain `2.0.0`, because uv skips versions such as `2.0.0rc1` unless someone asks for them. See the [start guide](using/start.md#1-install).
- **Antigravity users** can rerun [project setup](using/antigravity.md) to upgrade a versionless plugin manifest. Review local edits first.
- **OpenCode users** should rerun setup to refresh the plugin. Review local edits before replacing a changed plugin. See the [OpenCode guide](using/opencode.md).
- **Guard** gives a stable identifier, a recovery step and separate instructions for the agent. Protected nested names and model rosters stay out of hook refusals. Command checks now follow nested arguments to `xargs`.
- **Truck authors** should [check migration guidance](using/new-truck.md#upgrade-an-existing-truck). Only `None` means no objection. Custom refusal text requires explicit opt-in.
- **Workspace status** shows next steps and local handoff counts, including older Pulse formats. [Review the report before sharing it](using/workspace.md).
- **Resuming work** now includes [project context](using/context.md), a [read-only MCP server](using/mcp.md) and [T3 consultations](code/trucks/t3.md). Tracked handoffs are hidden unless explicitly shared.
- **Undo** takes back one change by default and keeps a copy. If verification fails, follow the [recovery guide](using/recovery.md).

- **CLI compatibility change.** `sk8r guard check` hides lead names, nested protected paths and patterns in text and JSON. In JSON, `leads` is now always empty and `agreement_path` always null. A denied `target_path` is null, except for a root-level filename such as `.env`. Scripts should use `allowed`, `code` and the exit code. See [the guide](using/setup.md#check-the-project-agreement).

## Verified baseline

`v0.6.0` at `73051e6` pairs with [public docs at `3e5e1cf`](https://github.com/code-kasha/sk8r-docs/tree/3e5e1cf).
The suite ran 276 tests on Python 3.11–3.14, including Windows CI on Python 3.12, with no failures. `ruff`, `pyright`, and the wheel build were green. All nine public examples passed on Windows with Python 3.14.5.

## v0.7.0

**After you update**

- **Claude Code and OpenCode:** run setup again and commit the result. Until then your earlier checks keep working. [Claude Code](using/claude.md) · [OpenCode](using/opencode.md)
- **Antigravity and Codex:** nothing to do if you ran setup with 0.6.0. Otherwise run it again and commit the result, to have delete and move commands checked too. In Codex, trust the changed hooks afterwards. [Antigravity](using/antigravity.md) · [Codex](using/codex.md)

**Fixes**

- **Claude Code, please update:** Claude Code didn't ask sk8r about delete and move commands behind `sudo`, `env`, `exec`, or `xargs` with options, nor about `rg --pre` and `start`. Our guide said that `sudo` and `xargs` were covered. Plain `rm` and `mv` were always checked. [Reference](code/trucks/claude.md)
- **Antigravity:** plugins from 0.4.0 to 0.5.0 work again after an update. 0.6.0 removed the program they start, so Antigravity edited without a guard until you ran setup. [Reference](code/trucks/antigravity.md)
- **PowerShell:** a program followed by `-ne`, such as `sed -ne`, was read as a comparison, so a delete command inside it could pass. [Reference](code/guard.md)
- **Doctor:** for an older Antigravity plugin, it tests the program that the plugin really starts. [Reference](code/trucks/antigravity.md)

**New**

- **Git commands:** `git rm`, `git mv` and `git worktree remove` are stopped when they hit your rules, guard files or project. `git submodule foreach` and `git rebase --exec` are checked for the command they run. [Reference](code/guard.md)
- **Your unsaved work stays yours:** commands such as `git reset --hard` and `git clean` are left to you on purpose. The guides say why.
- **Fewer false alarms:** `sed`, `awk`, `pytest -k` and, in PowerShell, `gh pr` and `gh issue` may mention text such as "rm -rf". [Reference](code/guard.md)
- **Saved Git settings and nicknames:** sk8r reads the command. It doesn't read your saved Git settings or look up nicknames, and the guides say why. Saving a nickname with a delete or move command in it is stopped, in Git and in `gh`. [Reference](code/guard.md)

## v0.6.0

**After you update**

- **Antigravity:** the truck is now called `antigravity`. Use `--ext antigravity` and `sk8r-antigravity-hook` instead of `agy`. **Run setup again and commit the result.** Until then, the old hook can't start, and Antigravity lets edits through. [Guide](using/antigravity.md)
- **Codex:** file edits stay guarded. To check delete and move commands too, run setup again, then **trust the changed hooks in Codex.** From setup until you trust them, nothing is checked. [Guide](using/codex.md)
- **OpenCode:** file edits stay guarded. To check delete and move commands too, run setup again and commit the result. [Guide](using/opencode.md)
- **Claude Code:** nothing to do.

**Security fixes. Please update.**

- **Windows:** another name for a drive, such as `\\?\Volume{...}`, is refused. Before, it could lead past the check to protected files, for edits in OpenCode and for delete and move commands in Claude Code. Paths that start with PowerShell's `FileSystem::` are checked like all others. [Reference](code/guard.md)
- **Nested projects:** the Codex and Antigravity guards follow the rules of the project that owns the file. Before, a session in an outer project could edit a nested project's `sk8r.toml`, agreement and guard files. [Reference](code/trucks/shared.md)
- **OpenCode:** a model from another provider can't pass as yours by putting your provider in its name. [Reference](code/trucks/opencode.md)
- **Antigravity:** without a working folder, a relative path is refused. Before, it could be checked against the wrong open project. File names with accents are read correctly on Windows. [Reference](code/trucks/antigravity.md)
- **All trucks:** a file that has another name through a hard link can't be edited, `agents.md` counts as `AGENTS.md` on every system, and `never_create` covers both ways of writing an accented letter. [Reference](code/trucks/shared.md)

**New**

- **Delete and move commands are checked in every truck.** Codex, Antigravity and OpenCode now do what Claude Code did in 0.5.0, and tell the AI when a command changed the project's rules. If the check can't start, OpenCode blocks the command, while Antigravity and Codex let it through. [Reference](code/guard.md)
- **The guard reads commands more like the shell does:** special spaces, curly quotes, `cmd` carets, redirects, `start` and `rg --pre`. Searching for text such as "rm -rf" is no longer stopped in PowerShell. It still doesn't catch scripts, or names that are put together on purpose. [Reference](code/guard.md)
- **Codex was tested live:** in the CLI 0.180.0 and its app server, with scripted answers instead of a model. The desktop app and macOS weren't tested. [Results](code/trucks/codex.md)
- **Every truck works the same:** all four use one shared check and the same tests. A file in another sk8r project follows that project's rules, and files outside every sk8r project are left to your AI tool. Antigravity and Codex refused both before. **OpenCode edits files outside a project without asking,** unless you add a rule. [Guide](using/opencode.md)
- **Truck blueprint:** classes to build a truck for another AI tool from. The names may change until 2.0.0. [Guide](using/new-truck.md) · [Reference](code/trucks/shared.md)
- **Setup tells you more:** the preview says what the guard checks, what happens if it can't start, and what stays your responsibility. It also suggests trying sk8r in a practice project first. [Guide](using/setup.md)
- **Doctor tells you more:** short notes name the checks a truck doesn't have. For Codex, Doctor runs the hook program, finds hooks that are switched off, start the wrong program or have settings that Codex rejects, and reminds you about trust. For Antigravity, it accepts Windows line endings.
- **Codex:** setup can update its own entries and keeps your formatting. The project notes come back after Codex compacts a chat. [Guide](using/codex.md)
- **OpenCode:** a teammate's short name from `[teammates]` works, like in the other trucks. If you name a provider, only that provider is accepted. [Guide](using/opencode.md)

## v0.5.0

- **Guard for commands in Claude Code:** delete and move commands are checked before they run, and Claude is told when a command changes the project's rules. Run `sk8r --ext claude setup` again to get it. Teammates on 0.4.1 can keep working, but their commands aren't checked. [Guide](using/claude.md) · [Reference](code/guard.md)
- **Guard files:** all four trucks protect the guard files of every tool. Antigravity also refuses hard links to `sk8r.toml` and the agreement. [Reference](code/guard.md)
- **Undo:** works after Git changes line endings, and keeps older steps when part of its history is damaged. [Reference](code/core/undo.md)
- **Doctor and records:** a `TODO.md` that isn't UTF-8 is named as such, and log entries with several lines keep their words apart. [Reference](code/core/records.md)

## v0.4.1

- **Security fix:** sk8r starts only programs that are installed outside the project. Update from 0.4.0 or older. [Reference](code/core/programs.md)
- **Faster guard check:** one Git call instead of six before each file edit. [Reference](code/guard.md)

- **Locks and undo ([#34](https://github.com/code-kasha/sk8r/pull/34)):** a crashed command no longer leaves the project locked, and `sk8r undo resolve` clears recovery markers you have checked. [Recovery guide](using/recovery.md)
- **Claude Code truck ([#35](https://github.com/code-kasha/sk8r/pull/35)):** `--ext claude`, with the `sk8r-claude-hook` console script. [Guide](using/claude.md) · [Reference](code/trucks/claude.md)
- **Codex truck ([#36](https://github.com/code-kasha/sk8r/pull/36)):** `--ext codex`, with the `sk8r-codex-hook` console script. [Guide](using/codex.md) · [Reference](code/trucks/codex.md)
- **Private files ([#37](https://github.com/code-kasha/sk8r/pull/37)):** Git ignores handoffs by default, `sk8r commit` refuses private files, and Doctor reports more of them. [Guide](using/privacy.md)
- **OpenCode truck ([#39](https://github.com/code-kasha/sk8r/pull/39)):** `--ext opencode`, with the `sk8r-opencode-hook` console script. If you used its plugin from `main` before this release, run setup again. [Guide](using/opencode.md) · [Reference](code/trucks/opencode.md)

## v0.4.0

Added core safety hardening (committed-but-unrecorded undo recovery markers, centralized private-state symlink/reparse protection, lock diagnostics, acyclic `sk8r.core`), the first AI-client truck (`sk8r.trucks.agy`, opt-in via `--ext agy`, with the dedicated `sk8r-agy-hook` console script), Markdown handoff/Pulse/Doctor/Setup hardening, and Windows Python 3.12 CI coverage.
[Antigravity truck reference](code/trucks/antigravity.md) · [Antigravity user guide](using/antigravity.md) · [Recovery guide](using/recovery.md)

## v0.3.1

`v0.3.1` at `24250dd` added safe local commits (`sk8r commit` over `CoreGit`) and explicit opt-in extension loading (`--ext` / `sk8r ext list|run` via `CoreConnection`).

## v0.3.0

`v0.3.0` at `c547b4a` pairs with [public docs at `3bd2ec7`](https://github.com/code-kasha/sk8r-docs/tree/3bd2ec75ed9834ff229f70a4c2699cfe4df2197b). The suite passed 49 tests on Python 3.11–3.13.
