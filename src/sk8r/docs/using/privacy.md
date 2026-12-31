# Keep private files out of a shared repository

Read this before you push a project that uses sk8r, or make its repository public. It covers
what sk8r shares, how to keep the rest private, and what to do if a private file was already committed.

## What is shared and what stays private

| File | By default | To change it |
| --- | --- | --- |
| `sk8r.toml`, `TODO.md`, `log.md` | Shared once you commit them | Use [local setup](#keep-your-notes-private) for your own notes. |
| Handoffs in `.sk8r/handoffs/` | Private: Git ignores them | Set `share_handoffs = true`. See the [handoff guide](handoff.md#share-handoffs-with-your-team). |
| Backups, undo history, locks and unfinished writes | Private: in `.git/sk8r`, or a folder Git ignores | Keep them private. They hold copies of your files. |
| Settings files from an AI tool setup, such as `.claude/settings.json` | Shared once you commit them | Leave out that tool's setup. |

`sk8r.toml` can name your team, the AI models it uses and the agreement they follow. Put only what
everyone may read in it. In a public repository, that also applies to every line of `TODO.md` and `log.md`.

## Check before you share

```sh
sk8r setup plan
sk8r doctor
```

`setup plan` prints the contents of each project file it would share. It can't show the contents of a
file that differs from its template, such as a `TODO.md` you have edited, so open that file yourself.
With `--json`, the contents are exact, including characters a terminal hides.

Doctor reports private files by name. It doesn't read their contents, so a password inside
`notes.txt` goes unnoticed.

| Finding | Meaning |
| --- | --- |
| `private.staged` | A private file would be in the next commit. |
| `private.tracked` | A private file is in the repository now. |
| `private.unignored` | `git add -A` would pick up a private file. |
| `private.history` | A private file was removed, but earlier commits still have it. |
| `private.history_unchecked` | Doctor couldn't read the earlier commits, often because there are too many to read in time. |

`sk8r commit` refuses to commit a file that looks private. You can still commit its deletion. If you keep the
file and only stop tracking it, commit that with Git. To share
such a file on purpose, check its contents and commit it with Git directly.

sk8r can't stop `git add -A` followed by `git commit` from including your own `.env`. Add such files
to `.gitignore` first. If even the file name is private, use `.git/info/exclude`, which isn't shared.

## Keep your notes private

Use local setup to keep the log, the Pulse and handoffs out of the project folder:

```sh
sk8r setup apply --mode local --yes
```

After that, `log`, `pulse` and `handoff` commands use the local records, even when the project has a
shared `sk8r.toml`. This lets a team share its policy while your notes stay on your computer. If you
chose a folder with `--state-dir`, pass the same `--state-dir` every time. Without it, sk8r can't find
your local setup, and writes to the project.

To go back, run `sk8r setup plan --mode project`. The preview includes a step that switches the local
setup off. Your local notes stay where they are, and aren't copied to the project.

## Keep a state folder inside the project private

Outside Git, or with `--state-dir`, sk8r may keep its state inside the project. It adds a `.gitignore` there
so that Git ignores the whole folder. If the folder already has files of yours, sk8r leaves it alone,
and Doctor reports the private files that Git would pick up.

## Clean up a private file you already committed

1. **Replace exposed secrets first.** If you pushed the commit, treat every password, key and token in it
   as known to others. Create new ones and cancel the old ones. Cleaning up Git doesn't undo a leak.
2. **Stop tracking the file.** `git rm --cached -- path/to/file` keeps your copy on disk. Add the path to
   `.gitignore`, then commit the removal with `git commit`.
3. **Decide whether to rewrite history.** The file is still in earlier commits, and in other branches and tags.
   Rewriting changes every later commit, so agree on it with everyone who has a copy.
   - If you never pushed the commit, rewriting it only affects your copy.
   - If you did, use a tool made for this, such as
     [git filter-repo](https://github.com/newren/git-filter-repo), on a fresh clone. Then ask your Git host
     how to remove cached copies. Forks and existing clones keep the old commits.
4. **Check the result.** Run `sk8r doctor` again. It looks at commits on your branches, tags and remote
   branches. Stashes and commits that no branch or tag reaches aren't included.

sk8r doesn't rewrite history or push. Those steps are yours to run.
