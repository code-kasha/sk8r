# Identify and register a project

`sk8r run --dry-run --json` previews preset identification, doctor findings and
T3 scripts. An existing configuration with profiles is used unchanged. With no
profiles, select a detected preset or pass `--preset NAME` and repeatable
`--set key=value` options. The existing init renderer appends profiles and setup.

The whole plan is shown before one confirmation. Use an interactive yes or
`--yes`; without a terminal, confirmation is required. `--dry-run` never writes.
JSON output is one object on stdout; plans and prompts go to stderr.

`--t3 auto|file|settings|tool|both|off` overrides `[t3] register` (default `auto`:
`settings` when the T3 project is known, `file` otherwise). File mode
atomically replaces only scripts whose ids start with `sk8r-` in `t3.json`.
Other keys and scripts retain their order. Tool mode prints the generated list
for the model to apply through T3's supported interface; sk8r makes no T3 calls.
Off mode skips button registration. T3 has no import for the file.

`both` writes the repository file plus T3 settings. Settings mode alone writes only the
visible buttons. Buttons appear in T3; if they don’t, press Ctrl+R. The T3 project id comes
from `--t3-project <id>` once; sk8r then remembers it for the repository (its worktrees
included) in its own folder, so later runs need no id. sk8r reads no T3 database. Without a
project id, settings are skipped and `t3.json` holds the buttons to add by hand in T3's
project settings. Tool-only mode warns that its stored scripts will not be visible.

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

Doctor reports a missing records branch as a warning: it is needed by `sk8r status`
and `sk8r pack`, while running and registering work in repositories without it.

## Agent guide

`sk8r guide` prints the packaged Markdown instructions for a model in a T3 Code
thread. `sk8r guide --json` returns `guide_version`, `sk8r_version`, `steps`,
`rules` and the same Markdown in `text`. Steps and rules are derived from the
template so the two outputs agree. The command works outside a repository and
only prints; the model must obtain the approvals described in the guide.


## Retry-safe setup and repair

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

Replacement prints a unified diff, preserves surrounding bytes and newline style,
and refuses modified generated blocks with a diff for manual editing. Interactive
replacement asks for confirmation; automation requires `--yes`. With the file
fallback, add changed buttons by hand in T3's project settings. With settings mode, buttons appear in T3; if they don’t, press Ctrl+R.
Unchanged script commands require no settings write.

Setup entries can declare repository-relative `inputs`, such as requirements and
lock files. Successful entries are recorded atomically under Git's per-worktree
`sk8r/setup` directory with declaration and input hashes. Missing ready paths,
a missing record, a changed declaration or changed inputs produce `setup-needed`.
Failed entries leave no completion record. Doctor and registration warn; start
blocks the affected tabs and names the setup action and command. A Python setup
does not block a frontend tab outside its directory. `--no-check` skips checks.
`start --tab TITLE --dry-run`, with or without `--here`, prints only that tab.

Report four states separately: **configured** means sk8r.toml was written;
**dependencies installed** means approved setup completed and was recorded;
**dry-run verified** means paths and programs were checked; **launched** means
the application actually started. Doctor and dry runs establish no application
startup or dependency-installation guarantee.

Setup entries run independently: commands stop at the first failure within an entry,
then later entries still run. Only successful entries receive completion records.
The summary lists completed entries and failed entries with their failed command;
setup exits 1 if any entry fails or the profile remains blocked.

## Direct T3 buttons and undo

`sk8r run --t3-project <id>` writes the visible buttons in T3 settings (`--t3 both`
adds `t3.json`); `tool` remains available separately. Without a project id, given or
remembered, settings are skipped. After a settings write, buttons appear in T3; if they
don’t, press Ctrl+R.

What sk8r may write in T3's settings, and nothing else: its own buttons (ids starting with
`sk8r-`, or commands starting with `sk8r start`, `sk8r setup` or `sk8r verify`) for the one
project it was given, in the two lists where T3 keeps project buttons
(`projectScriptOverrides` and `projectSettingsOverrides.<id>.defaultProjectScripts`), and your
model and thread defaults for that project only with `--t3-defaults`. Every other project,
button and setting is kept as it was.

Use `--t3-settings PATH` or `SK8R_T3_SETTINGS` to override
`~/.t3/userdata/settings.json`. Each change first saves the previous file in sk8r's own
folder (`t3-backups/` beside `defaults.toml`), keeping the newest 3; nothing is written beside
T3's file. Concurrent edits or malformed JSON refuse the write.

**Leftovers.** Doctor's `t3-leftovers` reports sk8r buttons for T3 projects whose
repository (or its `sk8r.toml`) is gone, or whose id was replaced by a newer one, and old
`settings.json.bak-sk8r-*` files that earlier versions left beside T3's settings.
`sk8r t3 clean --dry-run` lists them; `sk8r t3 clean --yes` removes them, with a backup first.
Buttons in projects sk8r has no record of are listed and kept; `--project <id>` removes
them when that project is gone from T3. sk8r cannot see T3's project list, so it never
removes those on its own. `sk8r t3 clean` keeps no project journal; its backup is the way
back.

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
with their final SHA-256 hash and removed only if unchanged; new folders are
journaled for recursive removal after path safety checks. Existing files and
folders are never claimed. This also covers artifacts left by failed commands.


### Local application settings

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


## One approval and start verification

`sk8r run --dry-run --json --t3-project <id>` shows the complete plan. After one
approval, `sk8r run --yes --t3-project <id>` carries it out in order: configuration,
`t3.json`, T3 settings, dependency setup, app settings, then HTTP start checks
(backend tabs first). Setup failure stops before verification. `--no-setup`,
`--no-env` and `--no-verify` omit their respective actions. `--dry-run` writes and
runs nothing. Buttons appear in T3; if they don’t, press Ctrl+R. `sk8r undo` reverses recorded writes.

`sk8r verify <profile> [<variant>] --tab <title-or-number> [--project PATH] [--json]`
runs the same readiness checks as start and refuses occupied ports. It launches
commands sequentially in the background, polls with GET, counts any HTTP status
(including errors and redirects) as an answer, stops its entire process tree and
confirms the port is free. It never reuses or stops an existing server.

Tabs can declare `check_url` (HTTP or HTTPS) and `check_timeout` (positive seconds,
default 60). The URL defaults to `preview_url`; without either verification is
unavailable. Django presets check `/admin/login/` via loopback, including LAN
commands; Vite presets check loopback port 5173 (Vite's default).

Results distinguish configured (configuration exists), dependencies installed
(setup records current), dry-run verified (doctor paths and programs passed),
and launched per tab (an HTTP response observed). JSON adds `plan`, `states` and
`verify`. Verification exits 0 on an HTTP answer and successful cleanup, otherwise
1. Failure output includes the last 20 app log lines on human stderr only;
JSON contains `log_path` instead. Logs persist under Git's `sk8r/verify/` directory;
verification writes no journal or other project files. App output may contain
secrets printed by the app itself.

Start checks only fetch loopback URLs: `localhost` (case-insensitive, optional trailing dot),
`127.0.0.0/8`, or `[::1]`, with optional ports. Other `check_url` hosts are configuration
errors. `preview_url` may name any host and is passed to the editor; it is used as a
check fallback only when loopback. External-only previews get no check button or start-check step.

When a project's commands are new or changed on this machine, the plan also lists them, each with
the program it runs, under "Approve the commands this project runs"; approving the plan approves
them (see `sk8r trust` in the reference). Configuration `sk8r run` writes itself is approved
automatically.

Automatic worktree setup waits for command approval (`sk8r trust`). The single
`sk8r run` plan approval covers this surface too; generated buttons reflect the
approval that run records, including when sk8r writes the configuration itself.
