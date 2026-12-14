# sk8r-guard: AI writers keep to your agreement

You agreed who works on a project and what each one may change. sk8r-guard holds AI models to that, in the tools where
it can. Before an AI writes a file, the guard finds the project the file belongs to and checks three things:

1. **The agreement is the one you approved.** A missing or changed agreement stops AI writes in that project until you
   decide.
2. **The model is on the team** and may change this file.
3. **Nobody else holds the branch.** A claim in the plan keeps it for one teammate.

You are never checked. You can edit, commit and restore anything by hand.

The guard is new in sk8r 1.7.0 and optional. Nothing is checked until you turn it on.

## Set it up

You need a team first: `sk8r team init` ([Several AI models on one project](agents.md)).

1. **Approve each project.** Open a terminal yourself, outside an AI chat, and run `sk8r guard approve` in the project's
   folder. Read what it shows, then type the project's name.
2. **Add the hook.** Run `sk8r guard install claude` or `sk8r guard install codex`. It shows the change to your own user
   settings and asks first. For Codex, then open Codex, run `/hooks`, and review and trust `sk8r-guard-hook`.
3. **Open a new chat** and ask it to add a line to `AGENTS.md`. The guard should refuse.

Do the first step first. Once the hook is in, AI writes are blocked in every project that has a team and no approval.

The hook goes in your user settings because a chat opened in one folder can write in another. It checks the project where
the file really is, also through links, nested projects and Git worktrees. Folders without a team are left alone, unless
a workspace map (`.workspace/workspace.toml`, in a folder above) lists them as projects: then a missing agreement blocks.

## When it stops a write

The AI gets the reason, and Claude Code or Codex can show it to you. A changed agreement names the file. Then you choose:

- **It wasn't you, or you don't want it:** `sk8r guard restore` shows the difference, keeps the changed file outside the
  project as evidence, and puts the approved version back.
- **It's your change:** `sk8r guard approve` shows the difference and approves it.

Committing a changed agreement doesn't approve it. The approved copy is kept outside your projects, beside your sk8r
defaults, and the guard compares against that.

Want an AI to help change the agreement? Ask it to propose the text, put it in yourself, then approve.
`sk8r team refresh` also changes the agreement, so approve after it.

<a name="what-it-can-and-cant-stop"></a>

## What it can and can't stop

| How the AI writes | What the guard does |
|---|---|
| Claude Code's file tools | **Stops it.** If the hook itself fails, the write is stopped too (Claude Code 2.1.295 or later) |
| Codex's patches | **Stops it**, once you trust the hook. If the hook is missing, untrusted or fails, Codex writes anyway |
| A shell command that names what it changes, such as `echo x > file`, `rm`, `mv`, `cp`, `sed -i` or `Set-Content` | **Stops it** in the forms the guard recognises |
| Any other shell command, such as a script, a build or `python -c` | Stops it when the agreement isn't in order or the model isn't on the team. Otherwise it can't see what the command will write: it **reports** a changed agreement right after the command |
| Other AI tools, MCP tools and cloud agents | **Doesn't see it.** Tell them to run `sk8r guard check` first, and use the commit check |
| A Git commit, with [sk8r's pre-commit hook](briefing.md#keep-the-briefing-current-when-you-commit) | In an AI session it recognises, refuses while the agreement differs from the approved one. You get a warning and can commit. `git commit --no-verify` skips it |

The guard prevents mistakes. It isn't a sandbox:

- The AI runs as you, with your rights on the computer. One that sets out to get around the guard can.
- Only changes to the agreement files are found afterwards. A script that changes other files isn't reported.
- The model's name comes from the tool, and the guard believes it.
- Two chats with the same model on one branch aren't kept apart.

With the commands it recognises, an AI also can't delete or move a folder that holds a project with an agreement. Do that yourself.

If you need more than that, give the AI its own user account on the computer with access to only its projects, or let it
work in a separate clone and review what you merge.

## Where it has been tried

| | Claude Code 2.1.346 | Codex 0.177.4 |
|---|---|---|
| In its own command-line tool, on Windows | ✅ | ✅ |
| In a T3 Code chat (0.1.16), on Windows | ✅ | ✅ |
| On Linux and macOS | Automated tests only | Automated tests only |

In each T3 Code chat, on 14 December 2026, the AI created a file it was allowed to. It was refused a file outside its rights and a shell command that
changed `AGENTS.md`. A `python -c` command that changed the plan went through, as the table above says it will. The chats had
full access, so T3 Code itself asked for nothing. For Codex, trusting the hook once in the Codex command line was enough; T3 Code shows each refusal in the chat.

Tried it somewhere else? [Tell us how it went](https://github.com/code-kasha/sk8r/issues/new?template=platform_report.yml).

## Who may change what

The rules come from the approved `sk8r.toml`:

| Writer | May change |
|---|---|
| The lead | Everything except the owner's files, new files that match `never_create`, and a branch claimed by someone else. Records only on the records branch |
| A teammate | Files that match its `may_create` or its claimed task's `may_create`. On the branch it has claimed, also existing files that aren't records |
| A former teammate, or a model that isn't listed | Nothing |

**The owner's files** are never an AI's to change: `sk8r.toml`, the agreement, the entry files (such as `CLAUDE.md`), `.git`,
the tools' hook settings, and the workspace map. An AI can always read them.

Claims count once they're committed on the records branch.

## Turn it off

- **For one project:** put `guard = "off"` under `[agents]` in `sk8r.toml` and run `sk8r guard approve`. Until you approve,
  it counts as a changed agreement, so an AI can't switch it off.
- **For a tool:** `sk8r guard uninstall claude` or `sk8r guard uninstall codex`.

## Reference

`approve`, `restore`, `forget` and `uninstall` are the owner's: they ask you to type a name in a terminal and refuse to run in
an AI session they recognise.

| Command | What it does |
|---|---|
| `sk8r guard status` | Shows whether the agreement is the approved one, who may write, and where the hook is installed. Exit 1 when AI writes are blocked. `--json` for facts |
| `sk8r guard check --agent <model> [file ...]` | Answers for one agent: exit 0 when it may change the files, 1 when it may not. Without files, whether it may work in the project. `--json` for facts |
| `sk8r guard approve` | Approves the agreement as it is now |
| `sk8r guard restore` | Puts the approved agreement back and keeps the changed files |
| `sk8r guard forget` | Removes the approval, for a project you moved or finished |
| `sk8r guard install claude\|codex` | Adds the hook. `--dry-run` only shows it, `--yes` skips the question |
| `sk8r guard uninstall claude\|codex` | Takes the hook out |

`--project <folder>` names another project for `sk8r guard status`, `check`, `approve`, `restore` and `forget`.

| Reason | Meaning |
|---|---|
| `not-approved` | The owner hasn't approved this project on this computer |
| `agreement-missing`, `agreement-changed`, `agreement-unreadable` | The agreement files aren't the approved ones |
| `policy-file` | The file is the owner's, or the folder holds one or another project |
| `agent-unknown`, `agent-not-listed`, `agent-inactive` | The tool didn't say which model is writing, or it isn't an active teammate |
| `claimed` | Another teammate has claimed the current branch |
| `record` | Only the lead changes records, on the records branch |
| `never-create`, `not-permitted` | The agreement doesn't allow this file |
| `owner-only` | The command is for the owner |
| `guard-error` | The check itself failed, so the write was stopped |

Approvals are in `guard.json`, beside [your defaults](run.md#reference). Files replaced by `restore` are in `guard-evidence`
in sk8r's local state folder (`%LOCALAPPDATA%\sk8r` on Windows, `~/.local/state/sk8r` elsewhere). Approvals belong to one computer:
approve again on another one, or after moving a project.
