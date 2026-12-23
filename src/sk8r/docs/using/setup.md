# Set up a project and choose what to share

Run the examples from a throwaway folder called `day-trip`. Check the project location first. Then decide where sk8r should keep its settings.

| If you want to… | Choose | What to check |
| --- | --- | --- |
| Let a teammate pick up the plan from a fresh copy | `--mode project` | Review which project files to commit and share. |
| Keep your settings and records local | `--mode local` | Check the team's AI rules and review the state directory. |

## Review the proposed changes

Choose a mode for your first `setup plan`, `setup check`, or `setup apply`. If you omit the mode after configuring setup, the CLI looks for project settings first, then settings in the state directory.

```sh
sk8r setup plan --mode project --json
```

In an empty project, the preview lists `sk8r.toml` for settings, `TODO.md` for the plan and Pulse,
and `log.md` for the history. Setup writes these files to the worktree. Staging and committing
them are separate steps. Outside Git, project mode can also create `.sk8r-state` for internal state.

Local setup creates only `sk8r.toml` in the state directory. Later record commands can use
that directory with `--local`. Inside Git, the default state directory is under Git metadata,
including in a linked worktree. Outside Git, provide a state directory outside the project.
Use the same `--state-dir` for preview, apply, and later commands.

```sh
sk8r setup plan --mode local --state-dir ../day-trip-state --json
```

Setup collects the steps in one preview. Check the guard choice and any change outside this project.
Saving a guard preference alone does not prove the guard is running. If an extension asks to change
an external file, review its location carefully. Project undo does not restore external settings.
To apply, keep the same mode and options, pass `--yes`, and give `--expect-digest` the
`plan_digest` from the JSON preview. If the digest has changed, run `setup plan` again and
review the new proposal before applying.
Running setup again with the same choices skips matching steps. Check for failed extension steps
even when there are no pending changes.

With the built-in strict defaults, setup rejects `soft` and `off` for a project before writing.
If you request a stricter setting, review the old and new values in the preview before approving.
Setup preserves comments, spacing and line endings when changing a single-line setting. It leaves
an unchanged configuration alone. If the value you want to change spans multiple lines or sits
inside an inline table, setup stops before writing. Edit that value by hand and preview setup again.

## Check the project agreement

`sk8r guard check` checks the repository's committed policy and agreement. The project owner
prepares and commits `sk8r.toml` with its `[agents]` and `[teammates]` policy and the agreement file
(default `AGENTS.md`) before an agent relies on the check.

```sh
sk8r guard check --model your-model-id --path TODO.md --json
```

Use an active teammate key or its configured model ID, and the project-relative path you intend to change.
The command reports an allow or deny decision and any next step. Supply both flags to check
both model membership and the target path. See the [guard reference](../code/guard.md) for the
rules and limits of this read-only check.

## Before sharing a repository

The planned local workflow keeps existing instructions and hooks intact. If a name is taken, choose
an unused one. Check that any local notes in the working tree are excluded through Git's local exclude
list before relying on that protection. The current core setup does not configure those exclusions.
Other working copies may share the list.

Excluding a file does not remove it from a commit. Check staged files before committing and outgoing commits
before pushing. A note added in one commit and removed in the next is still in the first commit.
For manual pushes, run the check yourself unless you approved the optional hook. Point each new chat at
your local notes. A teammate's fresh copy won't contain them.

## Change a setting for one project

The default project kind is `code`. For a trip with general files, set `kind = "general"` in the
existing `[project]` section of the shared project's `sk8r.toml`. Check the effective value in this
project and in another project that uses the default. Only the trip should change.

If a value is invalid, correct the reported setting. sk8r explains the allowed values (see the
[settings module doc](../code/core/settings.md)).
A project may tighten guard rules. Only you can loosen them in your own settings.

## Local Git safety boundaries

`sk8r.core.git` treats every repository as potentially untrusted: before running Git, it neutralizes
repository hooks (via an empty `core.hooksPath`), clean/smudge/process filters (clearing them and
setting `required=false`), external diff/merge drivers, `core.fsmonitor`, and GPG signing rather than
running repo-configured tools (see the [Git module doc](../code/core/git.md)).

The core can inspect local Git state and make a path-scoped local commit. Pushing, fetching, merging,
deleting branches, and rewriting history are rejected by core Git; sending changes to a remote is
always a separate action.

*Planned workflow:* For a folder owned by another account, any future one-time ownership exception
workflow would require reviewing the exact folder and command before granting it.

Next, [record a decision](records.md).
