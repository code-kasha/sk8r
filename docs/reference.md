# sk8r reference

sk8r supports Windows and Linux. macOS testing is limited to GitHub Actions. sk8r has yet to be tested on a real Mac.
See [where sk8r works](../README.md#where-it-works).

| Topic | Commands and settings |
|---|---|
| [Project records](records-reference.md) | Status, the records branch, briefing and plan setup, pack refresh |
| [Run profiles and T3 settings](run-reference.md) | Run, start, configure, set up, verify, diagnose, remove buttons or undo setup |
| [Repository trust](trust-reference.md) | Show, grant or revoke approval to run project commands |
| [Teams and branches](team-reference.md) | Team settings, agreements, task briefs and branch checks |
| [Local model commands](local-reference.md) | Task checks, questions, answers and finish reports |
| [Checkpoints](checkpoint-reference.md) | Named folders, backup location, save, verify and switch |
| [Shareable lists](share-reference.md) | Select files and export a local copy |
| [User defaults](defaults-reference.md) | Defaults file, preference keys and overrides |
| [Hooks and reminders](hooks-reference.md) | Manual integration, staged refresh and chat length warning settings |

See [All commands](commands.md) for a summary. Use `sk8r <command> --help` for the options a command accepts.

In an interactive terminal, bare `sk8r` shows the sk8r mark before the usage help, and `sk8r --version`
shows the version alongside the mark. Set `NO_COLOR` for the same layout in plain text.
The banner says “Built and tested on Windows. Not tested on Linux, macOS or other terminals.”
With redirected output, `sk8r --version` prints only the version line.

## Options every command takes

Use these shared options where the command's help lists them.

- `--project PATH` selects a folder in the Git repository to work on. The default is the current folder.
  For example, `sk8r status --project ./notes` reads the project in `./notes` without changing folders.
  `sk8r t3 clean` uses `--project ID` for a T3 project identifier.
