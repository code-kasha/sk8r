# Checkpoint command and settings reference

## Folders outside the project and checkpoints: `sk8r checkpoint`

A project can declare folders it owns elsewhere on the machine, such as a manuscript in Documents or an app's
settings in AppData. Tell your AI which folders to declare in `sk8r.toml` and review the paths before checkpointing.

```toml
[folders.editor-settings]
base = "appdata"                          # home, documents, appdata, localappdata or saved_games
path = "DraftDesk"                        # relative to the base
holds = "Editor settings"                 # shown in the briefing

[folders.manuscript]
path = "D:/Writing/Field Notes"           # absolute (a drive or / path, or ~/) when there is no base
include = ["chapters/**", "notes/**"]     # default: everything
exclude = ["**/*.log"]
max_size = "5 GB"                         # default 2 GB; decimal units

[checkpoints]
dir = "E:/Checkpoints/field-notes"         # default: sk8r's user folder, checkpoints/<project>/
```

- **Bases** are found per platform. On Windows, `documents` and `saved_games` are the known
  folders (they follow redirection such as OneDrive), `appdata` is `%APPDATA%` and `localappdata`
  `%LOCALAPPDATA%`. On Linux, `appdata` is `XDG_CONFIG_HOME` or `~/.config` and `localappdata`
  `XDG_DATA_HOME` or `~/.local/share`. The `saved_games` base is available on Windows.
- **Another machine** can use its own location. Ask your AI to set it in the user's `defaults.toml`, for example
  `[folders."<project>".manuscript] path = "E:/Writing/Field Notes"`. `[checkpoints] dir` there is
  used (with `/<project>` added) when `sk8r.toml` sets none.
- **Refused:** a folder that is missing, the home folder or a drive root itself, the project or a
  folder inside it, a folder containing the project, and a checkpoint folder inside the project or
  overlapping a declared folder. Patterns are case-sensitive. Links are recorded, never followed.

```text
sk8r checkpoint save LABEL [--note TEXT] [--folder NAME]... [--dry-run] [--yes] [--json]
sk8r checkpoint list [--json]
sk8r checkpoint verify LABEL|--latest [--quick] [--json]
sk8r checkpoint guard [--folder NAME]... [--quick] [--json]
sk8r checkpoint switch LABEL [--folder NAME]... [--allow-hard-links] [--dry-run] [--yes] [--json]
```

`save` measures every folder first and refuses, copying nothing, when one is missing, covers no
files or is over its `max_size`. It shows the plan and asks once. Each file is hashed while it is
read, written with its modification time, then read back and hashed again; the checkpoint is
written as `<UTC time>-<label>.partial` and renamed when finished. A file that cannot be read (for
example, locked by a running app), changes while it is read, or does not read
back the same makes its folder *incomplete*. Exit 0 only when the checkpoint is reliable.

A checkpoint folder holds `folders/<name>/...`, `checkpoint.json` (version 1: label, note, kind,
time, each folder's location, status and problems, and every file's size, modification time and
SHA-256) and a README. Checkpoints are private copies of your own files and may hold account
details. `sk8r undo` does not remove them.

`verify` re-reads every file (`--quick`: presence and sizes) and also reports files that are not
listed; exit 0 when reliable. `list` shows each checkpoint with its kind, folders, size and
whether its sizes still match.

**The backup gate.** A project is *protected* when, for every declared folder, a complete
checkpoint still verifies, and *current* when the live files still match it (paths, sizes and
modification times). `sk8r checkpoint guard` hashes the checkpoints and exits 0 only when the
project is protected and current; otherwise it says what to save and exits 1. Agents and scripts
run it before changing a declared folder; sk8r's own `switch` (below) checks for itself.
`sk8r status` adds a `Protection:` line (sizes only) and `protection` in JSON. Doctor reports
`backup-missing` (block), `backup-stale` (warn), `backup-ready`, `folder-missing` (warn) and
`checkpoints-invalid` (block). The briefing's generated block lists the declared folders as
declared, never their live state, so it stays the same on every machine.

`sk8r checkpoint switch LABEL` makes the declared folders match a checkpoint. It refuses unless
every declared folder has a reliable checkpoint, checks every file of the target, shows what will be
added, overwritten and removed, and asks once. Then it:

1. saves the current state as a `safety` checkpoint (`before-<label>`) and verifies it in full;
2. checks that no file to be replaced is in use or read-only, and that nothing changed since the plan;
3. writes each file beside its target, checks it and moves it into place; removals come last;
4. compares every live file with the checkpoint.

A problem in the first two leaves the folders untouched. A failure after that, Ctrl+C included, puts
back what was changed from the safety checkpoint and checks the result. If sk8r itself is killed or
the power goes, run `sk8r checkpoint switch <safety checkpoint>`, whose name was printed before the
first change.

**Hard links.** Some programs use hard links to keep one file under two names. A switch would
replace one name with a separate copy: both contents are safe, but the link is lost and switching back
does not rejoin it, so that program may report changed files. `switch` therefore refuses when a file to
be replaced or removed is hard-linked; the plan counts them. Use the program's own tools for those
folders, choose others with `--folder`, or accept the loss with `--allow-hard-links`.

Only files your patterns cover are touched, and a file is removed only if the checkpoint's own
patterns covered it too. Folders left empty by a removal are removed. Links are neither followed nor
recreated. Without `--folder`, every folder in the checkpoint is switched. Exit 0 means the folders
match the checkpoint; 1 means not confirmed, stopped or put back. `--json` gives `state`:
`planned`, `unchanged`, `switched`, `stopped`, `restored` or `failed` (not fully put back).
Safety checkpoints are never removed automatically. After a switch `guard` still passes, because
the live files match a reliable checkpoint, though not the newest one.
