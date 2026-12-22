# Set up a project and choose what to share

*Scope: this walkthrough shows the end-user flow powered by `sk8r.core`. The core setup engine ships today (see [`code/core/setup.md`](../code/core/setup.md)); interactive chat prompts and CLI/guard wrappers below are planned separately.*

Start in a throwaway folder called `day-trip`. Use this request with the AI helping you set up sk8r.

> Show me where sk8r would keep the plan and log for this folder. List every file you would create or change.
> Wait for me to review the list.

Check the project location first. Then decide who needs to see your notes.

| If you want to… | Choose | What to check |
| --- | --- | --- |
| Let a teammate pick up the plan from a fresh copy | Shared records | The team agrees to share the listed records. |
| Keep your own notes in someone else's repository | Local records | Check the team's AI rules first. Make sure setup leaves existing files alone. |

## Review the proposed changes

In an empty shared project, the core proposes three files. Look for `sk8r.toml` for settings,
`TODO.md` for the plan and Pulse, and `log.md` for the history. Local mode creates settings in
sk8r's state directory instead. It leaves those three project paths alone. Check both folders shown
in the preview. Local mode uses Git metadata for storage, including in a linked working copy.
Outside Git, choose a separate state directory outside your project or local setup will stop.

Setup collects the steps in one preview. Check the guard choice and any change outside this project.
Saving a guard preference alone does not prove the guard is running. If an extension asks to change
an external file, review its location carefully. Project undo does not restore external settings.
Approve only the list you reviewed. If a file changes between preview and setup, review the new proposal.
Running setup again with the same choices skips matching steps. Check for failed extension steps
even when there are no pending changes.

With the built-in strict defaults, setup rejects `soft` and `off` for a project before writing.
If you request a stricter setting, review the old and new values in the preview before approving.
Setup preserves comments, spacing and line endings when changing a single-line setting. It leaves
an unchanged configuration alone. If the value you want to change spans multiple lines or sits
inside an inline table, setup stops before writing. Edit that value by hand and preview setup again.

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
