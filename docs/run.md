# Set up a code project

If you downloaded a website or an app and want to run it on your computer, sk8r can help your chat set it up.
First [install sk8r](start.md#install-sk8r) and open the folder that holds the code.

## Show the plan

Open your project folder in Codex or Claude Code. In T3 Code, use **Add Project → Local folder** and choose
**New thread**. Then send this message:

> Set this project up with sk8r. Follow `sk8r guide` and show me the whole plan before you start.

The plan names the detected [preset](presets.md), settings, buttons, dependencies, local keys, commands
that need approval and any address to check. Ask which files support the preset choice if it is unclear.

In a terminal, `sk8r run --dry-run` shows the plan. In T3 Code, the chat can look up the project that should
get the buttons. To skip T3 registration, including `t3.json`, add `--t3 off` to the preview and the approved run.

## Say yes and see what worked

Approve the plan once. Review each start-check result, including the HTTP status and whether cleanup succeeded.

To start the app for yourself, look for the project's run button in the T3 thread header, or open **Actions**.
If the run button has a dropdown, it is labelled **Script actions**.
If a button written to the settings file is missing, reload T3 Code with **Ctrl+R**. When sk8r wrote a `t3.json`
file instead, you can import its actions under **Settings → Projects → Actions** on versions of T3 Code that offer
that menu. [T3 Code's guide to project actions](https://github.com/pingdotgg/t3code/blob/main/docs/user/t3-json.md#project-actions-scripts)
describes the options.

Without T3 Code, `sk8r start --list` shows your run profiles. `sk8r start <profile>` starts the one you choose.

## If setup needs help

| What you see | What to do |
|---|---|
| No suitable preset | Preview a briefing with `sk8r pack init --dry-run`, or [set up a custom profile](#custom-profiles) to launch the app. |
| A setup command fails | Give the chat the failed command and its message. After you fix the cause, sk8r can reuse setup steps that already passed and are still current. |
| A setting is missing | Ask `sk8r doctor` what key is needed. Use the project's setup instructions to fill in the value on your computer. |
| The port is already in use | Ask the chat which address the plan is checking. Stop a program you own if you meant to close it, or choose another port in the project. |
| You want to reverse the setup | Run `sk8r undo --dry-run`, then `sk8r undo` after checking the list. It explains any changes it has to leave in place. |

If you also want the project to carry notes into the next chat, ask for a briefing and plan with `sk8r pack init`.
See [Reference](#reference) for settings and command options.

### Custom profiles

Ask your chat to read the project's own setup instructions and define its launch commands in
`sk8r.toml`, using the `[run.dev]` section in the [run profile example](contributing-presets.md#the-file).
Ask for `sk8r config check` to validate the file, then `sk8r start PROFILE --dry-run` to review the
commands, with `PROFILE` replaced by the name your chat chose. Once the plan looks right,
`sk8r start PROFILE` launches it. To register T3 buttons, preview `sk8r run --dry-run` again.

## Reference

### `sk8r run`

`sk8r run --dry-run --json` previews preset identification, doctor findings and
T3 scripts. An existing configuration with profiles is used unchanged. With no
profiles, select a detected preset or pass `--preset NAME` or `--preset NUMBER` and repeatable
`--set key=value` options. The existing init renderer appends profiles and setup.
Numbers come from `sk8r presets list` in the same repository.

Use `--yes` after reviewing the plan when running without a terminal.
JSON output is one object on stdout; plans and prompts go to stderr.

To include the briefing and team in the same approval, preview
`sk8r run --pack --master NAME --model NAME --dry-run` and use the same choices when approving.
Pass `--master` once and repeat `--model` for each other model. Both flags require an explicit `--pack`.
The preview shows which models will be recorded, and `sk8r team` shows them after approval.

`--t3 auto|file|settings|tool|both|off` overrides `[t3] register`:

| Mode | Output |
|---|---|
| `auto` (default) | `settings` for a known T3 project, otherwise `file` |
| `file` | Atomically replaces only `sk8r-` scripts in `t3.json`, preserving other keys, scripts and order |
| `settings` | Writes visible buttons, or falls back to `t3.json` without a known project ID |
| `tool` | Prints scripts for the model to apply via T3 and warns they are not visible yet |
| `both` | Writes the repository file and the visible buttons |
| `off` | Skips registration |

`--t3-project <id>` is remembered per repository, including its worktrees. sk8r makes no T3 calls and reads no T3 database.

A profile that doctor blocks is left out of the buttons, setup and checks, with a warning,
and its buttons follow once doctor is clear. Button ids follow T3's rule (1 to 24 of `a-z`,
`0-9`, `-`); a longer id keeps its start and ends in a 6-character hash.

JSON includes `t3_import_needed` for the file fallback, `t3_reload_needed` after
a direct write, `t3_settings` with path, project, status and backup path,
`t3_project_source` (`given`, `remembered` or null) and `skipped_profiles`.
Other settings content is never printed.

Each tab becomes a script running `sk8r start PROFILE [VARIANT] --tab REF --here`.
REF is a safe title or a one-based number; numeric references select by position.
Commands run in order in that tab's folder with inherited stdio, stopping on the
first failure and returning its code. Ctrl+C returns 130 when interrupted.
`--here` requires `--tab`; `--no-check` skips profile readiness checks.

Optional tab `preview_url` accepts HTTP or HTTPS URLs. A profile's
`setup_on_worktree = true` opts its setup script into worktree creation;
the default is false. Tab scripts never run automatically on worktree creation.
Lifecycle settle flags remain unset.

Doctor warns with `t3-file-stale` when the file's owned scripts differ from the
configuration; its fix is `sk8r run --t3 file`. `t3-file-invalid` warns about an
invalid JSON object, scripts array, unsafe file or unreadable file. A missing
`t3.json` produces neither finding. Correct invalid files before file registration.

Doctor reports a missing records branch as a warning. See [the records branch](briefing.md#project-status).

### `sk8r guide`

`sk8r guide` prints setup instructions for T3 Code, standalone Codex, and Claude Code.
In T3 Code it looks up the project for registration. `--t3 off` skips registration, including `t3.json`.
`sk8r guide --json` returns template-derived `guide_version`, `sk8r_version`, `steps`, `rules` and Markdown `text`.
The command prints instructions only and works outside a repository.

### `sk8r setup` and profile repair

`sk8r setup <profile>` shows the commands and folders in `[[run.<profile>.setup]]` and asks once.
In a noninteractive terminal, run with `--yes` after approving the plan. Use `--dry-run` to preview it.
Each entry takes `description`, `dir` and `commands`, and can declare `ready` paths and `inputs`.

Both `sk8r run` and `sk8r setup` flag PowerShell module installs scoped to the current user beside the
setup command. `sk8r undo` leaves those modules installed. In the JSON run plan, `command_notes` maps
zero-based command indexes to these notes within the setup action.

Preset previews infer Python and Node choices from manifests, with the evidence
shown in comments and `sk8r run --json` under `identified.choices`. Explicit
`--set` values always win. Python precedence is poetry.lock, uv.lock,
requirements.txt, then pyproject.toml; Node precedence is pnpm-lock.yaml,
yarn.lock, then package-lock.json. A bare pyproject.toml does not override a
requirements file. `plain` uses global Python and leaves dependencies unmanaged;
`python-deps-unmanaged` is doctor's warning for bare Python with manifests and no
covering Python setup. Its fix suggests a reviewable replacement.

For an unchanged generated profile, preview and approve its repair:

```text
sk8r init --preset django-vite --replace dev --dry-run
sk8r init --preset django-vite --replace dev --yes
sk8r run --t3 file --yes
```

Replacement prints a unified diff, preserves surrounding bytes and line endings, and refuses edited generated
blocks with a diff for manual repair. Confirm interactively or pass `--yes`. Unchanged scripts need no settings write.
See [how to reload or import the buttons](#say-yes-and-see-what-worked).

Successful entries store declaration and repository-relative `inputs` hashes under Git's per-worktree `sk8r/setup`.
uv and Poetry presets watch lock files. Editing `pyproject.toml` settings alone does not invalidate setup.
Missing `ready` paths or a missing or mismatched record trigger `setup-needed`. Doctor and registration warn.
Start blocks affected tabs and reports the action and command. A Python entry does not block a frontend tab
outside its directory. `--no-check` bypasses checks. `start --tab TITLE --dry-run` selects one tab, with or without `--here`.

A failed command stops its entry without a completion record. Later entries still run. The summary names
completed and failed entries and failed commands. Exit 1 if an entry fails or the profile remains blocked.

The Django preset's `sqlite_database` migration runs after dependencies and app settings. Failed dependency
setup defers it. Its completion record tracks database identity, detected settings, dependency inputs and Git-visible
Python files in the Django `migrations/` directory. Changes to any evidence make the migration due again.
For a server database or unknown settings, doctor gives the manual command. Approved migrations can change
the local SQLite schema and data.

### Direct T3 buttons and undo

`sk8r run --t3-project <id>` requests a direct settings write. See [T3 registration modes](#sk8r-run)
and [where the buttons appear](#say-yes-and-see-what-worked).

What sk8r may write in T3's settings, and nothing else: its own buttons (ids starting with
`sk8r-`, or commands starting with `sk8r start`, `sk8r setup` or `sk8r verify`) for the one
project it was given, in the two lists where T3 keeps project buttons
(`projectScriptOverrides` and `projectSettingsOverrides.<id>.defaultProjectScripts`), and your
model and thread defaults for that project only with `--t3-defaults`. Use `sk8r run --t3-defaults-override` to replace existing T3 defaults. Every other project,
button and setting is kept as it was.

Use `--t3-settings PATH` or `SK8R_T3_SETTINGS` to override
`~/.t3/userdata/settings.json`. Each change first saves the previous file in sk8r's own
folder (`t3-backups/` beside `defaults.toml`), keeping the newest 3; nothing is written beside
T3's file. Concurrent edits or malformed JSON refuse the write.

Doctor's `t3-leftovers` identifies sk8r buttons with replaced IDs or missing repositories or configs, and
old `settings.json.bak-sk8r-*` files. Preview with `sk8r t3 clean --dry-run`; apply with `sk8r t3 clean --yes`.
`sk8r t3 clean --json` gives the script output. `--t3-settings PATH` selects the file. `--project <id>` can remove
buttons from an unrecorded project you removed from T3. Clean cannot see T3's list, so it keeps unrecorded projects
by default. It backs up the file and creates no project journal.

sk8r checks the folders holding its private Git records before using them and refuses symbolic links and Windows junctions.
Changes are recorded under `git rev-parse --git-path sk8r/journal.json`, with
previous bytes in `sk8r/journal/`. `sk8r undo --dry-run` shows the newest-first
plan; `sk8r undo --yes` reverses it. Supply the same `--t3-settings PATH` when
using a custom settings file. Edited files and unsafe dependency folders are
left alone, with exit 1 and their journal evidence retained. Existing dependency
folders are never removed. Backups remain available after undo.

Undo restores the previous owned T3 scripts at their original positions, including
import-renamed scripts. Both current owned lists must still match what sk8r wrote;
otherwise settings are reported as "changed since; left alone". An unchanged
settings round trip restores the original bytes exactly. Unrelated later edits
are retained, which may require JSON formatting and key-order changes.

Before each setup entry, sk8r inventories its folder's top level and the declared
repository-relative `ready` and `inputs` paths. Newly created files are journaled
with their final SHA-256 hash and removed only if unchanged. New folders are removed only
if they pass the path safety checks and still match the saved fingerprint. Older records
without that fingerprint remove only empty folders. Setup records newly created artifacts
from failed commands too.


#### Local application settings

`[run.<profile>.env]` supports `file` (repository-relative, default `.env`),
`example` (default `.env.example` when present), and `required` (extra key names).
Setup considers the union of example keys and `required`; duplicate dotenv keys
use the last occurrence. Example keys alone are advisory unless they have a default. `[run.<profile>.env.defaults]` maps key names to local
values. A value can contain `{generate:secret}`; setup generates a fresh
`secrets.token_urlsafe(50)` when writing it, never in the configuration.

After dependency setup, approved `sk8r setup` fills empty last occurrences and
appends missing keys with defaults. It never overwrites non-empty values. Other
required keys are reported for manual entry. Plans and diagnostics show names
only. Env changes are atomic and undoable if the file has not changed since.
Doctor warns with `env-missing` for missing or empty keys that setup would fill
with a default, and for keys explicitly listed in `required`. Start blocks all
profile tabs for these cases (unless `--no-check` skips checks). Missing or empty
example-only keys without defaults produce `env-unset`, a warning in both doctor
and start: set them in `.env` if the app needs them. They never block start.

Django presets put the env file beside `manage.py` (`{backend_dir}/.env`, with
`{backend_dir}/.env.example`) and give defaults for SECRET_KEY, DEBUG and ALLOWED_HOSTS.
The example file decides which keys matter: a default fills only a key it lists, so a
project that names its keys differently (`DJANGO_SECRET_KEY`, say) gets nothing generic.
Without an example file and with nothing `required`, setup writes nothing, because sk8r
cannot know what the app reads. There is no database default: database settings are the
project's to set. FastAPI has no assumed application-settings convention.


### `sk8r verify` and one-approval setup

Preview with `sk8r run --dry-run --json --t3-project <id>`, then approve with
`sk8r run --yes --t3-project <id>`. Action order is configuration, `t3.json`, T3 settings, dependency setup,
app settings and HTTP checks (backend first). Setup failure skips verification. `--no-setup`, `--no-env`
and `--no-verify` omit those actions. `sk8r undo` reverses recorded writes.

`sk8r verify <profile> [<variant>] --tab <title-or-number> [--project PATH] [--json]`
runs the same readiness checks as start and refuses occupied ports. It launches
commands sequentially in the background, polls with GET, counts any HTTP status
(including errors and redirects) as an answer, stops its entire process tree and
confirms the port is free. It never reuses or stops an existing server.

Tabs can declare `check_url` (HTTP or HTTPS) and `check_timeout` (positive seconds,
default 60). The URL defaults to `preview_url`; without either verification is
unavailable. Django presets check `/admin/login/` via loopback, including LAN
commands; Vite presets check loopback port 5173 (Vite's default). The `python-server`
preset checks `/` on `127.0.0.1` at its configured port, including in the `lan` variant.

Results distinguish configured (the profile exists on disk), dependencies installed
(setup records current), dry-run verified (doctor paths and programs passed),
and launched per tab (an HTTP response observed). A preview labels a new profile `would create`.
JSON adds `plan`, `states` and
`verify`. Verification exits 0 on an HTTP answer and successful cleanup, otherwise
1. Failure output includes the last 20 app log lines on human stderr only;
JSON contains `log_path` instead. Logs persist under Git's `sk8r/verify/` directory;
verification writes no journal or other project files. App output may contain
secrets printed by the app itself.

Start checks only fetch loopback URLs: `localhost` (case-insensitive, optional trailing dot),
`127.0.0.0/8`, or `[::1]`, with optional ports. Other `check_url` hosts are configuration
errors. `preview_url` may name any host and is passed to the editor; it is used as a
check fallback only when loopback. External-only previews get no check button or start-check step.

See [repository trust](#repository-trust-sk8r-trust) for how the single approval covers new or changed
commands, including automatic worktree setup and generated buttons.

### Launching: `sk8r start` and presets

```text
sk8r config check                      validate sk8r.toml without running anything
sk8r start                             list profiles and variants (same as --list)
sk8r start dev [variant] --dry-run     print the exact plan: tabs, folders, commands
sk8r start dev [variant]               check the profile, then launch it
sk8r start dev --no-check             launch without the readiness checks
sk8r doctor [profile [variant]]        check readiness without changing anything
sk8r start dev --launcher print        auto (default), wt, tmux, terminal or print
sk8r setup dev [--dry-run] [--yes]     show, confirm and run the profile's declared setup
sk8r shortcut powershell|bash|zsh      print a `start` function to add to your shell
sk8r presets list                      the numbered catalogue, with this project's own (.sk8r/presets)
sk8r presets show <name-or-number> [--set k=v]
                                       the exact profiles a preset would add
sk8r presets detect                    which presets match this repository (read-only)
sk8r init --preset <name-or-number> [--set k=v] [--rename old=new] [--dry-run]
                                       add a preset's profiles to sk8r.toml
```

Every printed plan names the program each command runs (`program: <full path>`, or `not found`).
A bare name such as `git` is looked up only in the absolute folders on `PATH`, never in the
current or project folder; a path such as `.venv/bin/python` must stay inside the repository.

Presets are data files that `init` copies into your `sk8r.toml`, appending without rewriting
anything; the committed file stays the only thing that runs. See
[docs/presets.md](presets.md) for the catalogue and
[docs/contributing-presets.md](contributing-presets.md) to add one.

Launchers: Windows Terminal with a PowerShell 7 tab per process (your profile loads);
and a detached tmux session on Linux when tmux is installed. Attach with the printed
`tmux attach-session` or use `switch-client` inside tmux. An existing session with the same name
is left in place. The `terminal` setting selects the experimental Terminal.app launcher. macOS testing is
limited to GitHub Actions. sk8r has yet to be tested on a real Mac. With `auto`, a missing terminal makes sk8r
print the commands to run by hand. An explicitly requested launcher that is missing is an error.
sk8r never kills processes or frees ports.

On Windows, npm-style `.cmd` shims such as `pnpm.cmd` go through batch-file parsing.
Quotes and `%` inside arguments to these shims cannot be passed reliably.
`sk8r shortcut` only prints; nothing edits your shell profile. In PowerShell the `start`
function replaces the standard `start` alias of `Start-Process` (use `Start-Process` itself to
open other programs); a custom `start` alias is kept and the snippet stops with an error.

The old `sk8r run PROFILE [VARIANT]` launch form exits 2 and suggests `sk8r start PROFILE [VARIANT]`.
For example, `sk8r run dev --dry-run --no-verify` suggests `sk8r start dev --dry-run`.
The suggestion also carries `--project` and the global `--defaults` option when supplied.

### `sk8r doctor`: readiness check

Doctor's only subprocess is `git --version`. Check order is Python (3.11+), installed sk8r versus `PATH`,
Git (2.15+), repository records (commit, `sk8r.toml`, records branch, plan and pack), `auto` launcher, then
profile tab directories, `requires` paths and program resolution. On Windows, `.venv/Scripts/python` finds
`python.exe`.

On Linux, sk8r uses `python3` for a command that starts with `python` if `python` is absent from
`PATH`. Plans show the chosen program, including for `python -m venv`. `{venv_python}` still
points to the project's virtual environment. If neither command is available, doctor reports both
names and gives installation guidance. On Debian and Ubuntu, `sudo apt install python3` supplies
`python3`, `python-is-python3` supplies the `python` name, and creating virtual environments with
`python -m venv` needs the matching `venv` package for `ensurepip` (for example `python3.14-venv`
on Ubuntu with Python 3.14). Any package installation is up to you.

```text
sk8r doctor                 every check, with a summary and problems first
sk8r doctor dev [variant]   general checks and checks for the selected profile or variant
sk8r doctor --json          one object: doctor_version 1, ready, findings
```

Text opens with counts such as `8 ok, 1 warning`, then blocks, warnings and passing checks. Problems are
grouped by subject and have a `Fix:` line.

In JSON, each finding has a stable `code` (for example `program-missing`, `requires-missing`,
`launcher-fallback`), a `level` (`ok`, `warn`, `block`), a subject, a message and a fix; the
codes are listed in `src/sk8r/doctor.py`. A missing plan or pack, a terminal fallback and a
reftable repository it cannot read are warnings. Exit 0 when nothing blocks, 1 when
something does, 2 on usage errors.

`sk8r start` runs the selected profile's checks first and starts nothing while one blocks,
printing the findings with `Fix:` lines for blocks and warnings. `--dry-run` shows the checks
with the plan, with one line per passing check. `--no-check` skips the checks.
A declared setup whose `ready` paths are missing gives a `setup-needed` warning with
`sk8r setup <profile>` as its fix. A ready check cannot promise an application starts: configuration, credentials and
application bugs can still stop it.

### Your defaults

`sk8r defaults` (or `--json`) shows user preferences and their sources; `defaults path`
prints the location. Windows uses `%APPDATA%\sk8r\defaults.toml`; other platforms use
`$XDG_CONFIG_HOME/sk8r/defaults.toml` or `~/.config/sk8r/defaults.toml`.
`SK8R_DEFAULTS` or global `--defaults PATH` selects another file.

`defaults init --yes` creates a commented template, refusing an existing file.
`defaults set run.launcher tmux` and `defaults unset run.launcher` edit one setting
atomically, preserving comments and line endings. These writes have no project journal.

Schema version 1 supports `[choices]`, `[run]` (`launcher`, `check_timeout`), `[t3]`
(`register`, `settings`), `[t3.project]` (`model = { instance = "claudeAgent", model =
"claude-opus-5-5" }`, `thread_env_mode = "local"` or `"worktree"`) and `[env.defaults]`.
Flags win over project settings, file inference, user defaults and preset defaults.
Environment defaults merge under the profile's defaults; existing application values
are preserved and diagnostics show names only.

See [direct T3 writes](#direct-t3-buttons-and-undo) for `run --t3-defaults` and `run --t3-defaults-override`.
`--t3-settings` wins over `SK8R_T3_SETTINGS`, user defaults and the built-in path.

Set a T3 model with `sk8r defaults set t3.project.model claudeAgent/claude-opus-5-5`
(the first slash separates instance from model), or a TOML inline table with `instance`
and `model`. Once configured, `defaults set t3.project.model.instance otherAgent` and
`defaults set t3.project.model.model other-model` update one field and preserve the other.
Both fields are required; unset the whole model with `defaults unset t3.project.model`.
Choice defaults are checked against the union of each parameter's choices in the shipped
presets when set. Settings replace commented template lines in place, and unset restores
the template in files created by `defaults init`.

### Repository trust: `sk8r trust`

`sk8r start`, `sk8r setup` and `sk8r verify` require approval of the repository's commands on this machine.
A changed command needs renewed approval.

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
  shows the state without asking. `sk8r status`, `sk8r pack` and `sk8r doctor` need no approval
  to read or refresh project records.

Trust covers what sk8r runs, not what the project's own code does once it runs: approving
`python manage.py runserver` trusts that project's code, as running it by hand would.

sk8r disables Git's `core.fsmonitor` for Git commands it starts. A copy of a repository's `.git`
folder can still hold other local Git settings. Clone a repository you do not trust before opening it.
