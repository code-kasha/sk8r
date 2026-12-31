# What the guard stops, and whose choice the rest is

This page holds for Claude Code, Codex, Antigravity and OpenCode. Each guide adds only what is special to its tool.

## What it checks

| When | What gets refused |
| --- | --- |
| The AI edits a file | `sk8r.toml`, the agreement file, a `never_create` match, a guard file of any tool, a file with hard links, a target or model it can't identify, and any edit by a model that isn't an active teammate |
| The AI runs a delete or move command | Anything that hits the project folder, its Git history, the home folder, `sk8r.toml`, the agreement file, a guard file of any tool, or another sk8r project |
| The AI runs `git rm` (also `--cached`), `git mv` or `git worktree remove` | The same targets. The commands inside `git submodule foreach` and `git rebase -x` / `--exec` are checked too |
| A command has run | Nothing. If `sk8r.toml`, the agreement or a guard file changed, the AI is told to let the person know |

**Guard files** are the settings, hooks, plugins and sk8r skills of all four tools, whichever the project uses. A file in a
nested or neighbouring sk8r project follows that project's own agreement.

An edit or command that passes still goes through the AI tool's normal permission questions.

## When the guard refuses

A refusal looks like this: `sk8r: [guard.never_create] Write blocked for report.txt`, with the reason and what to do.

- **Report the identifier and the reason,** and show the person the change you would have made. Leave the target alone.
- **Never retry another way.** Check the tool's result and the file itself before you report success. A tool can end without
  an error even when the edit was refused.
- **`guard.unavailable`:** the check couldn't run. Run `sk8r --ext TOOL doctor`.
- **"Can't tell which files":** say it more clearly. `cd build; rm -rf *` is stopped, `cd build && rm -rf *` and
  `rm -rf build/*` go through. Windows PowerShell 5.1 has no `&&`, so name the folder there: `Remove-Item build/*`. Unknown
  variables and piped deletes such as `Get-ChildItem ... | Remove-Item` need an explicit path.

## sk8r's choices

| What it does | Why | What the person can do |
| --- | --- | --- |
| Leaves `git reset --hard`, `git clean`, `git checkout -- .`, `git restore`, `git switch -f`, `git stash drop`, `git branch -D` and `git push --force` alone | It protects the rules and the project. Unsaved work and branch history are the person's to manage | Commit often, and put "ask before" rules in `AGENTS.md` |
| Reads the command, not what it starts: scripts, Python's `shutil.rmtree`, `robocopy /MIR`, `rsync --delete`, `[IO.File]::Delete(...)` and MCP tools get past it | It's a helmet, not a wall, and no antivirus | Watch what the AI runs, and keep a backup outside the project |
| Doesn't read saved Git settings, or look up nicknames in Git or `gh` | Whoever saved a nickname that deletes things decided what it does. Settings and new nicknames inside the command itself are checked | Know your own nicknames |
| Says no when it isn't sure, also to something harmless | A question costs less than a lost project | Say the command more clearly |
| Never lets an AI edit the rules or guard files, even when that's the task | The person owns the rules | Make the change in their own editor, and commit it |
| Refuses files with hard links | A second name can hide a protected file | Replace the link with a separate copy |
| Counts rules only once they're committed | Nobody can loosen them quietly | Commit `sk8r.toml` and the agreement |
| Leaves files outside every sk8r project to the AI tool | Tools keep their own plans and memory there | Use the AI tool's permissions, see below |

## The AI tool's choices

sk8r can't change these. A guard that can't start can't refuse anything, so then the tool decides what happens. **If an edit
or command went through without a check, tell the person,** what it was, and that they should look at it.

**How to notice:** every new chat starts with `The sk8r guard ran at chat startup.` If the AI didn't get that note, the hook didn't run. Codex may leave the
line out when you ask, so there, [try an edit](start.md#5-see-it-work-and-see-it-miss) instead.

| | Claude Code | Codex | Antigravity | OpenCode |
| --- | --- | --- | --- | --- |
| **The hook can't start** | Edits and checked commands are blocked | **They go through** | **They go through** | Edits and checked commands are blocked |
| **Before hooks run at all** | Start in the repository's main folder | Trust them in `/hooks`, again after each change | The folder may need to be trusted | Nothing |
| **Which commands reach sk8r** | Those that match a list | Every `Bash` call | Every `run_command` | Those a quick filter can't rule out |
| **Files outside every sk8r project** | Its own permissions | Its sandbox and approvals. Some folders, such as `/tmp`, may be writable without asking | Asks by default. The Auto and Turbo presets ask less | **Edited without asking,** unless [a rule](opencode.md#choices-and-boundaries) says otherwise |
| **What Doctor can't see** | Hooks switched off in the user's own settings | Trust, and the user's own settings | Trust, and the plugin switched off | Global settings and plugins |

The guides have the details: [Claude Code](claude.md), [Codex](codex.md), [Antigravity](antigravity.md),
[OpenCode](opencode.md). The reasons and tests are in the [guard reference](../code/guard.md).
