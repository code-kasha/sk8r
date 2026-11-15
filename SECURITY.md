# Security policy

## Reporting a vulnerability

Please report security problems **privately** through GitHub's
[private vulnerability reporting](https://github.com/code-kasha/sk8r/security/advisories/new),
not in a public issue. Include the sk8r version, your platform, steps to reproduce and the impact
you see. You can expect an acknowledgement within a week.

## What counts

sk8r runs commands from a project's `sk8r.toml`, edits `.env` files and writes editor settings, so
these matter most:

- a way to make sk8r run a command, write a file or install something **without** the user's
  confirmation;
- a way for `sk8r.toml`, `t3.json` or a preset to escape the repository folder;
- any `.env` value appearing in sk8r's output, JSON, logs or journal;
- `sk8r undo` or the start check deleting or stopping something sk8r did not create;
- damage to editor settings beyond sk8r's own entries.

## A note on trust

`sk8r start`, `sk8r setup`, `sk8r verify` and `sk8r run` execute the commands declared in a
project's `sk8r.toml`. sk8r shows those commands, each with the full path of the program it runs,
and runs them only after you approve them on your machine (`sk8r trust`); any change to them asks
again. Approvals are stored outside the repository. Programs are found only in the absolute folders
on `PATH`, never in the project or current folder, and the start check only connects to this machine.

Approving a project's commands trusts that project's code, as running it by hand would: sk8r cannot
inspect or sandbox `manage.py`, `package.json` scripts or the install scripts of dependencies. Review
the commands before approving them in a repository you do not trust.

T3 can run a project's setup automatically whenever it creates a worktree
(`setup_on_worktree`). sk8r turns that on only for projects whose commands you have approved.
If a committed `t3.json` turns it on for a project you have not approved, `sk8r doctor` warns
(`t3-worktree-untrusted`); review it with `sk8r trust`, or rewrite the buttons with
`sk8r run --t3 file`. After revoking an approval, rewrite the buttons the same way.

Every Git command sk8r runs has Git's `core.fsmonitor` turned off, so a repository's own Git
settings cannot start a program through it. Other settings in a copied `.git` folder are Git's
responsibility: clone a project you do not trust rather than opening a copied folder.

## Supported versions

sk8r is pre-1.0; fixes go into the latest release only.
