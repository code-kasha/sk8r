# Contributing a preset

A preset is one TOML file, `src/sk8r/presets/<name>.toml`. It contains no code and needs none:
sk8r has no plugin loader. The same requirements apply to every preset in the catalogue. See [presets.md](presets.md) for the catalogue.

## The file

```toml
preset_version = 1

[preset]
name = "django-vite"                 # must equal the file name without .toml
description = "Django backend and a Vite frontend, each in its own tab."
tags = ["python", "django", "vite"]
maintainers = ["your-github-handle"] # handles only, never an email address
detect = ["{backend_dir}/manage.py", "{frontend_dir}/vite.config.*"]

[preset.written_for]                 # tool = "version" the commands were written for
django = "5.2"
vite = "7"

[params.backend_dir]
kind = "path"                        # path, port, text or prefix
default = "backend"
description = "Folder that holds manage.py"

[params.python]
kind = "prefix"
default = "uv"                       # a choice name
description = "How Python commands are started"
choices = { uv = ["uv", "run"], poetry = ["poetry", "run"], plain = [] }

[run.dev]                            # exactly the sk8r.toml [run] format
description = "Django backend and the Vite frontend"
requires = ["{backend_dir}/manage.py"]

[[run.dev.tabs]]
title = "backend"
dir = "{backend_dir}"
commands = [["{python}", "python", "manage.py", "runserver", "{port}"]]
```

Rules the loader enforces, reporting every problem with its location:

- Unknown keys are errors. Every `[preset]` key above is required; every parameter needs
  `kind`, `default` and `description`, and every declared parameter must be used.
- `{name}` is replaced inside any string of `[run]` and `detect`. Write `{{` and `}}` for
  literal braces. Undeclared or malformed placeholders are errors.
- A `prefix` parameter must be a whole argument of a command (`"{python}"`), where it becomes
  zero or more arguments. It cannot sit inside a longer string, a folder, a description or
  `detect`.
- Defaults are checked by kind, exactly as `--set` values are.
- `detect` entries are repository-relative; `*` matches within one name, in the last part
  (`frontend/vite.config.*`) and in at most one folder (`frontend/apps/*/app.json`). An entry
  can list alternatives, any of which counts: `"{frontend_dir}/app.* | {frontend_dir}/apps/*/app.*"`.
- The preset must render with its defaults and with every combination of its prefix choices,
  and each result must pass the `sk8r.toml` validator. A command that would be empty for
  `plain = []` is rejected.

`written_for` names the tool versions the commands were written for. It is a statement of
intent, not a test record: it does not claim that anyone started those commands. `tested_with`
is not a valid key. It is reserved for a later format that records real launches, and will be
added only when there is a recorded launch to put in it.

Comments in the file are for maintainers and stay in the preset. Ask your AI to put what users need into
descriptions and hints, then review the rendered TOML.

## The bar

Tell your AI what stack the preset should cover and ask it to prepare the preset, tests and catalogue entries.
Review the changes against this checklist.

1. One TOML file, with no code, hooks, network access or shell strings. Commands are argument
   lists.
2. `maintainers` names at least one GitHub handle, and `written_for` the tool versions the
   commands were written for.
3. `detect` names marker files that identify the stack in the default layout.
4. Sensible defaults: `uv` and `pnpm` unless the stack has its own convention; every profile and
   parameter has a description; `requires` and `hint` say what is missing when a folder is not
   there.
5. Script arguments must work for every `node` choice. npm drops arguments unless `--` comes
   before the script name, so a preset that passes script arguments uses
   `npm = ["npm", "run", "--"]`.
6. The test suite passes on Windows and Linux. macOS testing is limited to GitHub Actions. sk8r has yet to be
   tested on a real Mac. The suite renders every catalogue preset for every prefix choice, validates it and builds
   a plan from a sample tree, so a new file is covered as soon as it is added. Add the name to `STARTERS` in
   `tests/test_presets.py` and include a short test of the commands you expect.
7. Add a row to the catalogue and the verification table in [presets.md](presets.md). A new
   preset starts as "plan-tested" on the platforms where the suite ran. Do not call it
   launch-tested.

## Checks

```text
uv run python -m unittest discover -s tests       the whole suite
uv run python -m unittest discover -s tests -p "test_presets.py"   presets only
uv run sk8r presets show <name>                   read the rendered profiles
uv run sk8r presets show <name> --set node=npm    one choice at a time
```

In a scratch Git repository, not in a project you care about:

```text
sk8r init --preset <name> --dry-run
sk8r init --preset <name>
sk8r config check
sk8r start <profile> --dry-run
```

## Plan-tested and launch-tested

- **Plan-tested** is what the suite proves: the preset renders for every prefix choice, the
  result validates, and a plan builds from a sample tree. No command is started.
- **Launch-tested** needs a recorded real launch: the profile started with `sk8r start` against a
  real project of that stack, with the platform, the tool versions, the date and who ran it
  written down. Until such a record exists, a preset stays plan-tested, however sure its
  author is. No catalogue preset is launch-tested yet, and the format has no field for it yet.

## Conditional setup entries

```toml
[[run.dev.setup]]
when = { python = "uv" }
description = "Python dependencies"
dir = "{backend_dir}"
commands = [["uv", "sync"]]
ready = ["{backend_dir}/.venv"]
```

`when` is optional and preset-only. Each key must name an existing `prefix` parameter and
each value must be one of its choice names. Multiple keys mean AND; an empty table matches
all choices, as does omitting `when`. Other setup keys are `description` and `commands`
(required), `dir` (defaults to the repository root) and `ready` (optional repository-relative
paths). Unknown keys are rejected. Setup strings accept the same placeholders as tabs;
prefix expansion is allowed only as a whole command argument. Conditions use literal choice
names, never placeholders. Conditions count as parameter uses.

All entries have their placeholders checked, including entries excluded by default choices.
Every combination of prefix choices must render valid settings. `presets show` and `init`
keep matching entries in order, substitute parameters and remove `when` before emitting TOML.
No matching entries means no setup commands. Installation commands must be explicit argument
lists: a run prefix such as `npm run` is usually unsuitable for installation. Declare `ready`
only where the tool reliably creates that path; omit it for Poetry's configurable environment
location and Yarn's optional Plug'n'Play layout. Tests inspect commands without running them.
