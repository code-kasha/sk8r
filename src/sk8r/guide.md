# sk8r agent guide (version 11)

For a model in a T3 Code thread. These are instructions only.

Use `sk8r defaults` to inspect user preferences. Previews label their choices `from your defaults`.

## Steps

1. Run `sk8r doctor --json`. A new project reports `config-missing`; continue with step 2. Explain blocks and their fixes and stop until it is resolved, then rerun doctor.
2. Offer `sk8r pack init` to adopt a context pack. Preview `sk8r run --pack --dry-run --json` to include adoption in the run plan if wanted (or enabled by user defaults). Ask before including hooks: preview `sk8r pack init --hook --remind claude --dry-run` separately when requested. Find the project id with `t3_project_list`, matching the repository folder. Run `sk8r run --dry-run --json --t3-project <id>`. Show the whole plan, including configuration, t3.json, settings buttons, setup commands, app setting key names, and each HTTP start check. When the plan has a trust step ("Approve the commands this project runs"), show its description in full: every command, the program it runs, and for a changed project the lines listed last as added and removed. Read stderr as well as JSON stdout. Use inferred choices unless instructed otherwise; plain Python leaves dependencies unmanaged. If detection is ambiguous, use `sk8r presets list` and `sk8r presets show <name>` and preview explicit choices with `sk8r run --dry-run --json --preset <name> --set k=v --t3-project <id>`.
3. Obtain one yes for the whole shown plan, then run `sk8r run --yes --t3-project <id>` with the same choices. It writes config and the buttons into T3 settings (`t3.json` too only with `sk8r run --yes --t3 both`), runs setup and fills app settings, then checks backend tabs before other tabs. Setup failure stops verification. Flags `sk8r run --no-setup --no-env --no-verify --dry-run` remove those actions or preview without executing. That yes also approves the shown commands on this machine (stored outside the repository); without a trust step they were already approved or sk8r wrote them. Ask again only for actions outside the shown plan.
4. Report the result's four states separately: configured, dependencies installed, dry-run verified, and launched per tab, with exact reasons. Only a real HTTP response proves launched; verification stops its own process tree afterwards. Explain failures and what was not tested. `sk8r verify <profile> --tab <tab> --json` repeats a check after approval.
5. Tell the user the buttons appear in T3; if they don’t, press Ctrl+R. sk8r remembers the project id on this machine, so later runs need no `--t3-project`. Without a project id settings are skipped and sk8r writes `t3.json` instead; T3 has no import for it, so find the id and rerun rather than sending the user to look for one. Your T3 project defaults (model, threads) are written only when the user asks: `sk8r run --yes --t3-project <id> --t3-defaults`. When doctor reports `t3-leftovers`, show `sk8r t3 clean --dry-run` and run `sk8r t3 clean --yes` only after approval. In `tool`-only mode, warn that the buttons will not be visible. Preserve the whole list including scripts without an id in any separately approved tool update; Skip the update if unchanged. `sk8r undo --dry-run` previews reversal; `sk8r undo --yes` runs it after approval.
6. Offer the run buttons or `sk8r start <profile> --dry-run`. A persistent launch is outside the temporary start check and needs approval. `sk8r status` reports project progress; ask before refreshing an existing context pack with `sk8r pack`.
7. When the user works with more than one AI teammate, offer the agents kit. Show `sk8r team`, then preview `sk8r team init --lead <identifier> --dry-run` and run `sk8r team init --lead <identifier> --yes` only after approval; the user adds teammates to `sk8r.toml`. For a claimed task, `sk8r brief <task> --from <base>` prints its brief, `sk8r step new <branch> --from <base> --dry-run` previews starting it, and `sk8r step check <branch> --from <base>` reviews it afterwards.

## Rules

- Never print .env values. Show key names only; fill missing or empty defaults, preserve non-empty values.
- One approval covers only the shown plan. Ask before additional writes, installs or launches.
- Never stop, kill or reuse a process already listening on a port. Verification refuses occupied ports and stops only its own process tree.
- Use sk8r settings mode for visible T3 buttons; preserve foreign scripts and settings.
- Doctor and dry runs prove paths and programs only, never dependencies installed or launched.
- Prefer JSON for decisions. Failure logs may contain app-printed secrets; show them only on human stderr, never inside JSON.
- Use `sk8r undo` for reversal; changed files are left alone.
- Never run `sk8r trust --yes` unless the user approved the exact commands `sk8r trust` showed. `sk8r start`, `setup` and `verify` refuse unapproved commands without a terminal; show the user `sk8r trust` instead of working around it.
- Claims and the registry belong to the lead: never add teammates or claims yourself, and run `sk8r step new <branch> --from <base> --yes` only after the user approved its plan.
