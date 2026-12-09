# Repository trust reference

## Repository trust: `sk8r trust`

A repository's `sk8r.toml` decides what sk8r runs. Before `sk8r start` (including the T3 run
buttons), `sk8r setup` and `sk8r verify` run a project's commands, you approve them once on
this machine; any later change to them asks again and shows what changed.

```text
sk8r trust                 show the commands, resolved programs and approval state
sk8r trust --yes           approve them on this machine
sk8r trust --revoke        remove the approval
sk8r trust --json          the same facts as one versioned object (trust_version 1)
```

What counts: every tab and setup command with its folder, variants, `requires`, automatic
worktree setup, start-check URLs, and app-setting files and default names (values are shown
only as a short tag, never printed). Their SHA-256 is the fingerprint you approve.
Command lines refer to numbered entries in the program list. Commands that resolve the same
program to the same path share an entry.

- Approvals are stored per user in `trust.json` beside `defaults.toml`, keyed by the
  repository's folder, never inside a repository: a copied repository cannot arrive approved.
- Without approval, `start`, `setup` and `verify` show the commands and ask; without a terminal
  they refuse and point to `sk8r trust`. `setup --yes` (what the T3 setup button runs) confirms
  the setup only; it never approves commands you have not seen.
- `sk8r run`'s plan includes the commands whenever they are new or changed, so its one approval
  (or `--yes` after you approved the plan in chat) covers them.
- Configuration that sk8r writes itself (`sk8r run` from a preset, `sk8r init`) is approved
  automatically, unless the file already held commands you had not approved.
- When the commands changed, `sk8r trust` and the approval prompt list them all and then,
  last, right above the question, what changed: `added: ...` and `removed: ...` lines. Doctor's
  `trust-changed` names up to three of them.
- `sk8r doctor` reports `trust-needed`, `trust-changed` or `trust-ready`; `start --dry-run`
  shows the state without asking. Commands that only read (`status`, `pack`, `doctor`) need no
  approval.

Trust covers what sk8r runs, not what the project's own code does once it runs: approving
`python manage.py runserver` trusts that project's code, as running it by hand would.

sk8r disables Git's `core.fsmonitor` for Git commands it starts. A copy of a repository's `.git`
folder can still hold other local Git settings. Clone a repository you do not trust before opening it.
