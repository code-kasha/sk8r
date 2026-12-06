# User defaults reference

## Your defaults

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

T3 project defaults share the buttons' backed-up atomic write and project undo, and are
written only with `run --t3-defaults`. Existing different T3 values are kept unless
`run --t3-defaults-override` is supplied.
`--t3-settings` wins over `SK8R_T3_SETTINGS`, user defaults and the built-in path.

Set a T3 model with `sk8r defaults set t3.project.model claudeAgent/claude-opus-5-5`
(the first slash separates instance from model), or a TOML inline table with `instance`
and `model`. Once configured, `defaults set t3.project.model.instance otherAgent` and
`defaults set t3.project.model.model other-model` update one field and preserve the other.
Both fields are required; unset the whole model with `defaults unset t3.project.model`.
Choice defaults are checked against the union of each parameter's choices in the shipped
presets when set. Settings replace commented template lines in place, and unset restores
the template in files created by `defaults init`.
