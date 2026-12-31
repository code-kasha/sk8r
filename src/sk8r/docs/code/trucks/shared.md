# Truck blueprint and shared check (`sk8r.trucks.shared`)

## Summary

`sk8r.trucks.shared` holds the file-edit check that every client truck uses. A truck reads its own tool's hook payload and hands over the target paths and the model name. The shared code finds the project that owns each file, checks that project's committed agreement, and returns a refusal or nothing. The truck then answers in its tool's own format.

Around that check sits the blueprint: classes to build a truck from. You fill in how your AI tool talks, and sk8r does the rest. Import them from `sk8r.trucks`.

**The names may still change in a later release.** The release notes will say so.

| Class | You fill in | You get |
| --- | --- | --- |
| `BaseTruck` | `name`, `title`, `blocks_without_hook`, `read_event()`, `allow()`, `deny()` | The hook program, `--check`, and blocking when something goes wrong |
| `EditGuard` | `edit_tools`, `edited_files()`, `model_names()` | The file-edit check |
| `CommandGuard` | `command_tools`, `command_text()` | The delete and move check |
| `RuleWatch` | `add_note()` | A notice when a command changes the project's rules |
| `SessionNotes` | `add_note()` | A note in every new chat that the guard ran, with the Pulse and open handoffs |
| `ProjectFiles` | `files` | Setup, updates, repair and Doctor |
| `StandardTruck` | All of the above | Everything put together |

**Layout:** `targets.py` (which project and path a write belongs to), `patches.py` (file paths in a patch), `protected_files.py` (the guard files of every tool), `writes.py` (the decision), `session_summary.py` (the note at the start of a chat), `coverage.py` (what sk8r tells the person about the guard), `workflow.toml` and `workflow.py` (the workflow skill for every tool).

**Blueprint:** `events.py` (what a truck reads and answers), `base.py`, one file for each interface (`edit_guard.py`, `command_guard.py`, `rule_watch.py`, `session_notes.py`, `project_files.py`), `installed_files.py` (the files setup writes), `hook_settings.py` (adding hooks to a person's JSON settings), `standard.py`.

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `WriteTarget` | `targets.py` | TRUCK-D1 |
| `find_session_root` | `targets.py` | TRUCK-D1 |
| `resolve_write_target` | `targets.py` | TRUCK-D1, TRUCK-D2 |
| `assert_single_regular_file` | `targets.py` | TRUCK-D3 |
| `extract_patch_paths` | `patches.py` | TRUCK-D4 |
| `ModelClaim` | `writes.py` | TRUCK-D5 |
| `Refusal` | `explanations.py` | TRUCK-D14 |
| `canonical_summary` | `explanations.py` | TRUCK-D14 |
| `safe_target` | `explanations.py` | TRUCK-D14 |
| `from_decision` | `explanations.py` | TRUCK-D14 |
| `from_blocked` | `explanations.py` | TRUCK-D14 |
| `unsafe_target` | `explanations.py` | TRUCK-D14 |
| `unavailable` | `explanations.py` | TRUCK-D14 |
| `BaseTruck.failure_reason` | `base.py` | TRUCK-D14 |
| `refuse_writes` | `writes.py` | TRUCK-D3, TRUCK-D5 |
| `GUARD_FILES` | `protected_files.py` | TRUCK-D5 |
| `is_same_file` | `protected_files.py` | TRUCK-D3 |
| `is_guard_path` | `protected_files.py` | TRUCK-D5 |
| `is_guard_file` | `protected_files.py` | TRUCK-D5 |
| `session_summary` | `session_summary.py` | TRUCK-D6 |
| `wrap_up_config` | `session_summary.py` | TRUCK-D6 |
| `WorkflowConfig` | `workflow.py` | TRUCK-D15 |
| `parse_workflow_config` | `workflow.py` | TRUCK-D15 |
| `load_workflow_config` | `workflow.py` | TRUCK-D15 |
| `render_workflow_skill` | `workflow.py` | TRUCK-D15 |
| `workflow_previous_hashes` | `workflow.py` | TRUCK-D15 |
| `workflow_skill_file` | `workflow.py` | TRUCK-D15 |
| `Moment` | `events.py` | TRUCK-D8 |
| `Event` | `events.py` | TRUCK-D8 |
| `Reply` | `events.py` | TRUCK-D8 |
| `Blocked` | `events.py` | TRUCK-D8 |
| `find_moment` | `events.py` | TRUCK-D10 |
| `is_list_of` | `events.py` | TRUCK-D9 |
| `BaseTruck` | `base.py` | TRUCK-D8, TRUCK-D9 |
| `BaseTruck.hook_command` | `base.py` | TRUCK-D8 |
| `BaseTruck.read_event` | `base.py` | TRUCK-D8 |
| `BaseTruck.allow` | `base.py` | TRUCK-D8 |
| `BaseTruck.deny` | `base.py` | TRUCK-D8 |
| `BaseTruck.ask` | `base.py` | TRUCK-D8 |
| `BaseTruck.add_note` | `base.py` | TRUCK-D8 |
| `BaseTruck.failed` | `base.py` | TRUCK-D10 |
| `BaseTruck.clean_reason` | `base.py` | TRUCK-D10 |
| `BaseTruck.session_root` | `base.py` | TRUCK-D1 |
| `BaseTruck.also_refuse` | `base.py` | TRUCK-D9 |
| `BaseTruck.is_command` | `base.py` | TRUCK-D9 |
| `BaseTruck.is_edit` | `base.py` | TRUCK-D9 |
| `BaseTruck.main` | `base.py` | TRUCK-D10 |
| `EditGuard` | `edit_guard.py` | TRUCK-D8, TRUCK-D9 |
| `EditGuard.edited_files` | `edit_guard.py` | TRUCK-D9 |
| `EditGuard.model_names` | `edit_guard.py` | TRUCK-D5 |
| `EditGuard.is_auto_model` | `edit_guard.py` | TRUCK-D5 |
| `EditGuard.is_edit` | `edit_guard.py` | TRUCK-D9 |
| `CommandGuard` | `command_guard.py` | TRUCK-D8 |
| `CommandGuard.command_text` | `command_guard.py` | TRUCK-D8 |
| `CommandGuard.command_shell` | `command_guard.py` | TRUCK-D8 |
| `CommandGuard.command_shells` | `command_guard.py` | TRUCK-D8 |
| `CommandGuard.is_command` | `command_guard.py` | TRUCK-D9 |
| `RuleWatch` | `rule_watch.py` | TRUCK-D8 |
| `RuleWatch.add_note` | `rule_watch.py` | TRUCK-D8 |
| `SessionNotes` | `session_notes.py` | TRUCK-D6 |
| `SessionNotes.add_note` | `session_notes.py` | TRUCK-D6 |
| `StandardTruck` | `standard.py` | TRUCK-D8 |
| `StandardTruck.add_note` | `standard.py` | TRUCK-D8 |
| `promise_lines` | `coverage.py` | TRUCK-D7 |
| `missing_checks` | `coverage.py` | TRUCK-D7 |
| `ProjectFiles` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.find_problem` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.doctor_notes` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.broken` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.tidy` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.installed_hook_command` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.plan_setup` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.check_setup` | `project_files.py` | TRUCK-D11 |
| `ProjectFiles.extension` | `project_files.py` | TRUCK-D11 |
| `HookFile` | `installed_files.py` | TRUCK-D11 |
| `SkillFile` | `installed_files.py` | TRUCK-D11 |
| `SettingsFile` | `installed_files.py` | TRUCK-D11 |
| `read_installed` | `installed_files.py` | TRUCK-D11 |
| `parse_json_file` | `hook_settings.py` | TRUCK-D12 |
| `own_groups` | `hook_settings.py` | TRUCK-D12 |
| `merge_hook_groups` | `hook_settings.py` | TRUCK-D12 |
| `MAX_FILE_BYTES` | `installed_files.py` | TRUCK-D11 |
| `READY` | `installed_files.py` | TRUCK-D11 |
| `MISSING` | `installed_files.py` | TRUCK-D11 |
| `OUTDATED` | `installed_files.py` | TRUCK-D11 |
| `CHANGED` | `installed_files.py` | TRUCK-D11 |

## Conscious decisions

### TRUCK-D1: The target file decides which project's agreement applies

- **Where:** `targets.py` (`find_session_root`, `resolve_write_target`).
- **Problem:** An AI tool can edit files outside the folder it started in: a nested project, another project, a worktree, or its own notes. Up to 0.5.0, the Codex and Antigravity trucks applied the session's agreement to every file, so a nested project's `sk8r.toml`, agreement and guard files could be edited.
- **Chosen design:** The nearest parent folder with a `sk8r.toml` governs the write. The session root is the Git root above the session's folder. If `sk8r.toml` is gone from that root, writes inside it are denied, so deleting the policy doesn't switch the guard off or hand control to an outer project. Folders are compared by file identity, not spelling. `[Tested: test_every_truck_follows_the_rules_of_a_nested_project]` `[Tested: test_claude_hook_uses_the_project_that_owns_the_target]`
- **Ruled out:** Always using the session's project.
- **Limits & failure modes:** A nested repository with its own valid, committed `sk8r.toml` governs itself. If a nested repository other than the session's loses its `sk8r.toml`, the outer project's agreement applies to it. A folder with a `sk8r.toml` but no Git repository of its own can't be edited, because its rules have no commit to compare with. Antigravity uses an open workspace, one with a `sk8r.toml` first, only when it reports no working folder (AGY-D6). Without any folder, Antigravity and Codex refuse every edit.

### TRUCK-D2: Refuse targets that can't be pinned down

- **Where:** `targets.py` (`resolve_write_target`).
- **Chosen design:** Links between the session root and the target are denied, even when they lead to another valid project. So are `..` in an absolute path or after a folder name, home-relative paths, every device path except `\\?\C:\...` and `\\?\UNC\...`, control characters, a linked `.git`, and Windows names that resolve ambiguously (`.env.`, `file::$DATA`, `CON`). A relative path may start with `..` when the working folder isn't a link. A link to one of the session's own rule or guard files is denied from anywhere. `[Tested: test_every_truck_refuses_another_name_for_the_drive]` `[Tested: test_claude_hook_denies_unverifiable_targets]` `[Tested: test_opencode_hook_denies_links_and_unverifiable_targets]` `[Tested: test_patch_refuses_file_aliases]`
- **Files outside the session's project:** A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to the tool's own permissions, because tools keep their plans and memory there. This is the same in every truck (Akash, 2026-12-25: "every truck has same features, and will work the same"). `stays_in_project` stays True for new trucks, so a truck has to choose this on purpose. `[Tested: test_outside_the_project_its_own_rules_or_the_tool_decide]`

### TRUCK-D3: Refuse files with hard links

- **Where:** `targets.py` (`assert_single_regular_file`), `writes.py` (`refuse_writes`).
- **Problem:** A hard link gives a protected file a second name. For `sk8r.toml`, the agreement and the guard files, the guard can compare the two. For a `never_create` pattern there is no single file to compare with.
- **Chosen design:** Every truck refuses a target with more than one name, and anything that isn't a regular file. The clearer reasons (owner-managed, guard file, `never_create`) come first. `[Tested: test_every_truck_refuses_hard_links_inside_a_project]`
- **Ruled out:** Searching the project for the file's other names, which is slow and can miss names outside it. Allowing hard links to ordinary files, as Claude Code and Antigravity did up to 0.5.0.
- **Limits & failure modes:** An agent can't edit an ordinary hard-linked file either. The person replaces it with a separate copy first. The command guard doesn't use this rule.

### TRUCK-D4: One strict patch reader

- **Where:** `patches.py` (`extract_patch_paths`), used by Codex and OpenCode.
- **Chosen design:** It recognizes add, update, delete and move, and returns both ends of a move. A line that starts with a space inside an `Update File` section is text, and an indented directive after `Add File` or `Delete File` is a real one. Unknown directives, and spaces, byte-order marks or control characters around a path are denied, because the tool might read the path differently. `[Tested: test_patch_checks_all_files_and_both_sides_of_moves]` `[Tested: test_opencode_hook_checks_patch_and_multiedit_targets]`
- **Limits & failure modes:** Up to 0.5.0, the Codex truck accepted a space after a path. It is now denied, and the reason says why.

### TRUCK-D5: One decision, with each tool's model names

- **Where:** `writes.py` (`ModelClaim`, `refuse_writes`).
- **Chosen design:** For each target: a valid committed agreement, then an active teammate, then the path, then guard files and links. `agents.md` counts as `AGENTS.md` on every system, because the two collide when the project is checked out on Windows or macOS. Each project's agreement is loaded once per call. The list of guard files is explained in GUARD-D7 in [guard.md](../guard.md). A truck describes its model in a `ModelClaim`: the names to try, an ignored legacy hint, and `is_auto` when the tool chooses the model (Antigravity, which then asks the user). `[Tested: test_every_truck_gives_the_same_basic_answers]` `[Tested: test_every_truck_refuses_another_project_and_unknown_events]`
- **Adding a truck:** Add its hook to `_TRUCKS` in `tests/test_truck_standard.py`. It has to give the same answers as the others.

### TRUCK-D6: One read-only session summary

The optional project file `.sk8r/routines.toml` maps a direct request to
a saved and verified handoff, then to [T3 settlement](t3.md#wrap-up)
when T3 hosts the session. Keeping the mapping separate from the committed
guard policy leaves edit permissions unchanged. This checkout uses

```toml
[wrap_up]
trigger = "wrap up"
handoff = "write_and_read"
t3 = "settle"
```

The trigger may also be `wrap-up`. Remove the old `checks` key when
updating a local mapping. No commands, tool names or thread IDs
are accepted. Without a mapping the summary stays unchanged. A malformed
rule produces a warning. The summary mentions T3 only when
`T3CODE_THREAD_ID` is present. Reading the rule on startup or compaction
never writes a handoff or settles a thread.

- **Where:** `session_summary.py` (`session_summary`), `session_notes.py` (`SessionNotes`).
- **The first line:** With a truck that has a guard, and a `sk8r.toml` in the project, every new chat starts with `The sk8r guard ran at chat startup.`, also when the plan is empty or the agreement is missing. If it's missing, the hook didn't run. It says only what the hook can know: it ran once. It doesn't promise that every later edit is checked. `[Tested: test_startup_note_confirms_invocation_without_promising_agreement]`
- **Chosen design:** The current Pulse and the number of open handoffs, shortened and cleaned. It reads the project's normal state folder and writes nothing. When something can't be read, that part is left out. Each truck puts the text in its tool's own format. `[Tested: test_antigravity_session_start_injects_readonly_pulse_and_handoff_summary]` `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]`

### TRUCK-D7: Setup says what the guard does, and asks the person to try it first

- **Where:** `coverage.py` (`promise_lines`, `missing_checks`), shown in every truck's setup preview and guide. Doctor shows what isn't covered.
- **Problem:** Only Claude Code's setup explained the guard. In the others, people had to find its limits in the docs.
- **Chosen design:** Before anything is written, the preview says what the guard checks in this tool, what happens if it can't start, and what stays the person's responsibility. It ends with a suggestion to try sk8r in a practice project first. The words follow from the interfaces in the truck's class, so a truck can't promise more than it checks. `[Tested: test_every_setup_preview_tells_the_person_what_to_expect]`

### TRUCK-D8: Trucks are classes, built from interfaces you pick

- **Where:** `events.py`, `base.py`, the interface files, `standard.py`.
- **Problem:** Each truck had its own copy of the same steps, and a new one started from a blank page.
- **Chosen design:** The model is Django's user classes: `BaseTruck` is the bare minimum, the interfaces add one ability each, and `StandardTruck` has everything. A truck turns its tool's input into an `Event`, and an answer into a `Reply`. Required methods are abstract, so an editor shows what is missing, and Python names all of it in one message. Leaving out an interface is allowed. There is one level of inheritance below `StandardTruck`, and no truck inherits from another. `CommandGuard.command_shells()` lets a truck check more than one shell language when the tool doesn't say which one runs, and refuses relative delete or move commands when the working folder isn't an existing absolute path. In a multi-shell check, a definite refusal (`protected_command_target`) from any reading counts, an unclear decision from the first (likely) reading counts, and an unclear decision from a secondary reading counts only when `has_risky_command()` finds a delete, move, or hidden-text command in that shell's own lists. `[Tested: test_an_unfinished_truck_names_everything_that_is_missing]` `[Tested: test_a_new_truck_gets_the_whole_check]` `[Tested: test_command_shells_unclear_cwd_and_previous_hook_hash]` `[Tested: test_codex_windows_dual_shell_allows_harmless_powershell_and_stops_bash_deletes]`
- **Functions or classes:** Start with the problem, then pick the tool that fits it. The core uses functions, because a path goes in and an answer comes out. Trucks use classes, because they are many things of the same kind.
- **Guide:** [Write a truck](../../using/new-truck.md) has a complete example. `[Tested: test_the_example_in_the_guide_works]`

### TRUCK-D9: A truck can change how a tool talks, not the decision

- **Where:** `base.py` (`BaseTruck.__init_subclass__`, `BaseTruck._check`, `BaseTruck.also_refuse`), `edit_guard.py`, `command_guard.py`.
- **Custom refusals.** Only `None` means the truck has no objection. Any string blocks the action.
  If the message is empty after display filtering, use the default `guard.denied` explanation.
  An empty explanation must never cancel a refusal. A truck cannot overturn a shared refusal.
  `[Tested: test_only_none_means_no_objection_from_also_refuse]`
- **Chosen design:** The parts that decide are `@final`. Type checkers report a class that replaces one, and Python refuses to create it, also when the replacement comes from a second parent class. To be stricter, a truck returns a reason from `also_refuse()`, which runs after the shared check. The optional settings start strict. A forgotten comma, as in `("write")`, is an error when the truck is made, and blocks the edit when a method returns it. Settings can't change on a finished truck. `[Tested: test_a_forgotten_comma_in_an_answer_blocks_the_edit]` `[Tested: test_a_forgotten_comma_in_a_setting_is_refused_with_an_example]` `[Tested: test_settings_cannot_change_after_the_truck_is_made]` A truck's own files count as guard files in its own session, even when sk8r doesn't know the tool. `[Tested: test_a_truck_cannot_replace_the_shared_check]` `[Tested: test_a_new_truck_gets_the_whole_check]`
- **Limits & failure modes:** This stops accidents, not intent. Code that changes the class itself afterwards isn't caught. A truck that reports the wrong file in `edited_files()` gets an answer about the wrong file, so add every truck to the shared tests. Other trucks protect a tool's files only when they are in `GUARD_FILES`.

### TRUCK-D10: Block when the check goes wrong

- **Where:** `base.py` (`BaseTruck.main`, `BaseTruck.failed`).
- **Limits & failure modes:** For a tool that lets edits through on an error code, nothing helps once `failed()` and `deny()` both fail.
- **Chosen design:** Any error before a tool runs, or before the event is known, blocks the action. Errors at the start of a chat or after a tool stay silent. The usual way to block is exit code 2. A tool that lets edits through on an error code replaces `failed()` and answers with a denial instead. If `failed()` goes wrong too, the truck's own `deny()` is used, and exit code 2 after that. Characters the console can't show are written as codes. `[Tested: test_nothing_crashes_after_an_error]` `[Tested: test_the_last_resort_still_blocks]` `[Tested: test_anything_that_goes_wrong_blocks_the_action_but_not_the_chat]` `[Tested: test_every_truck_blocks_an_edit_when_its_check_crashes]`

### TRUCK-D11: One setup and one Doctor check for every truck

- **Where:** `installed_files.py`, `project_files.py`.
- **Legacy templates.** `ProjectFiles.check_setup()` checks the class and its bases for
  `missing_model`, `failure_note` and `unsafe_target` by name. Doctor gives one migration note per
  attribute without reading its value, even before project hooks are installed.
  These notes preserve the setup status and appear alongside the truck's own notes.
  [Tested: test_doctor_reports_legacy_templates_without_changing_setup_status]
- **Chosen design:** A `HookFile` or `SkillFile` belongs to sk8r and is written whole. A `SettingsFile` belongs to the person, and sk8r merges its part. Windows line endings count as current. `HookFile.previous_hashes` lets Doctor call an untouched earlier hook file out of date (`"from an older version"`) instead of broken, so setup updates it cleanly. Doctor reports a missing hook file as tidy (not installed), and a changed one as broken. It then runs the hook program with `--check` and checks the committed agreement. An old or missing skill is tidy, because the guard works without it. `find_problem()` is the place for settings that switch hooks off, and `doctor_notes()` for what sk8r can't see. `[Tested: test_setup_doctor_and_guide_say_what_the_class_leaves_out]` `[Tested: test_command_shells_unclear_cwd_and_previous_hook_hash]`

### TRUCK-D12: Add hooks to a person's settings without disturbing them

- **Where:** `hook_settings.py`, used by Claude Code and Codex, which share the same hook format.
- **Chosen design:** Only handlers whose whole command is the truck's hook program belong to sk8r. They are replaced when they differ. Everything else stays, with its indentation, line endings and accents. Settings that already match are left byte for byte as they are. Repeated keys, malformed groups, numbers that can't be rewritten exactly, and a handler that starts both sk8r and another program stop the plan. `[Tested: test_claude_settings_merge_keeps_user_settings]` `[Tested: test_setup_updates_its_own_hooks_and_keeps_the_persons_formatting]`
- **Limits & failure modes:** A merge rewrites the JSON, so a compact array becomes one item per line.

### TRUCK-D13: Judge what the input says, not how it's packed

- **Where:** `base.py` (`BaseTruck._read_payload`).
- **Decision (Akash, 2026-12-25):** If sk8r can read the input, it runs the full check. If it can't, it blocks. A byte-order mark, an invisible marker that some programs put at the start of text, doesn't change the content, so every truck reads past it. `[Tested: test_every_truck_fully_checks_input_with_a_byte_order_mark]`
- **Why:** Up to 0.5.0, the OpenCode truck refused such input, as a side effect of how it read text. The other trucks already read it. The rule for changes is that no edit may skip a check it had before.
- **Ruled out:** Refusing the mark only in OpenCode, a special case that makes nothing safer. Refusing it everywhere, which could block good edits if a tool ever adds the mark.

### TRUCK-D14: Explain a refusal inside the client's reason field

For ambiguous command text, rebuild the reason from the fixed command vocabulary. Never copy the
program, argument, path or raw decision into the message.

A hook reason starts with `sk8r: [guard.<identifier>]`. Read the bracketed identifier, since the wording can change.
The shared `Refusal` keeps its positional reason and next step. Its keyword fields carry the message ID,
category, rule, safe target and agent guidance. Existing `from sk8r.trucks.shared.writes import Refusal`
imports still work (internal `format_leads` lives in `sk8r.guard.baseline`).

| Category | Stable identifiers after `guard.` | Recovery |
| --- | --- | --- |
| Policy denial | `never_create`, `protected_path`, `protected_guard_file`, `unlisted_model`, `missing_model`, `unsafe_target` | Leave the file alone. Check the identity or path, or offer the owner a proposal. |
| Policy denial | `missing_policy`, `missing_agreement`, `tampered_policy`, `tampered_agreement`, `invalid_policy`, `no_git_baseline` | Ask the owner to check the policy and its commit. For an unverifiable baseline, also check Git access with Doctor. |
| Policy denial | `protected_command_target`, `unclear_command_target`, `denied` | Stop and review the proposed action with the owner. |
| Guard unavailable | `unavailable` | Check installation and run the truck's Doctor. |
| Invalid reply | `invalid_reply` | Check the OpenCode plugin and hook versions. |

Built-in trucks read canonical `guard.*` default summaries from `messages.toml` (never user overrides) and render
trusted descriptions and short verified project-relative file names. `safe_target()` NFC-normalizes names and allows
single interior ASCII spaces (such as `release notes.txt`) while rejecting leading/trailing/double spaces, non-ASCII
whitespace, control or bidi characters, backticks, brackets, traversal, and drive prefixes. Built-in trucks omit
ambiguous names, raw shell targets, tool content, arbitrary exception details and subprocess output. Shortening
keeps the identifier, recovery step, and agent guidance intact within `max_reason_chars` (500 for Codex, 600 for
the other trucks), including in `_block_after()` and `failure_reason()`.

Older trucks can still declare `failure_note` and `unsafe_target` directly or through a mixin.
Rejecting the class could prevent the hook from starting. The shared hook ignores both
templates and uses its safe failure and path explanations. Doctor provides
[migration guidance](../../using/new-truck.md#upgrade-an-existing-truck).
Revisit removal of this compatibility behavior at a future major release.
[Tested: test_legacy_templates_never_render_in_hook_replies]

EG1 and EG2 (30 December 2026). Hooks separate the owner's recovery step from
the agent's instruction to stop, report and avoid workarounds. A never_create
refusal shows only a verified root filename. Nested names and patterns stay
private even when a model refusal comes first. Without a verified policy,
all nested targets are hidden. The old positional `ModelClaim.missing_hint`
is ignored so existing callers cannot accidentally select automatic mode. Agreement aliases do not reveal the configured filename. Unknown and
inactive models get the same guidance without roster details. Check the index
and working tree separately for policy drift because one can mask the other.
Built-in path diagnostics select recovery for patches, missing working folders
or ambiguous paths. Emergency Python and OpenCode messages work without the
catalogue. [Tested: test_private_targets_and_model_names_stay_out_of_chat]
[Tested: test_catalogue_failure_keeps_agent_guidance]

EG3 (30 December 2026). The shared renderer defaults to catalogue text for
`also_refuse()` and `Blocked`. It omits truck-supplied targets because a valid
filename can be private. Only a literal `allow_custom_refusal_text = True` on the
concrete class enables custom text and targets. A subclass can introduce new
data sources, so it must opt in independently. Internal Guard diagnostics keep
their fixed guidance. Unavailable and invalid replies always use fixed text.
[Tested: test_custom_refusal_text_requires_concrete_truck_opt_in]

Authors who opt in must supply display-safe text in `Blocked` and `also_refuse`. An optional
`Blocked.details["target"]` must already be verified project-relative. Only the OpenCode plugin decodes a child
reply. An unreadable incoming hook request is a failed check. A missing executable cannot produce a Python explanation.

[Tested: test_only_verified_fields_reach_the_reason] [Tested: test_catalogue_parity_and_override_isolation]
[Tested: test_shortening_and_block_after_preserve_guidance] [Tested: test_safe_target_allows_verified_spaces_and_nfd]
[Tested: test_every_truck_gives_the_same_basic_answers] [Tested: test_private_command_is_not_echoed]
[Tested: test_every_truck_blocks_an_edit_when_its_check_crashes]

### TRUCK-D15: One file for the workflow text of all four tools

- **Where:** `workflow.toml` (the text), `workflow.py` (`load_workflow_config`, `render_workflow_skill`, `workflow_skill_file`), `installed_files.py` (`SkillFile`).
- **Problem:** The same instructions stood in four Python files. Changing one command took four edits, and a forgotten one would have given one AI tool different advice.
- **Chosen design:** `workflow.toml` holds the commands, the guidance and two layouts, and names what differs for each tool. `render_workflow_skill()` builds the skill from it. It's checked strictly: unknown keys, missing commands and unknown placeholders are errors. The file comes from the installed package, never from the project, so a project can't change what sk8r tells the AI. `[Tested: test_single_config_change_flows_to_all_four_clients]` `[Tested: test_trust_boundary_immutability_and_strict_validation]` `[Tested: test_zip_and_wheel_packaging_include_and_load_workflow_config]`
- **The guard doesn't depend on it.** A `SkillFile` reads its text only when setup or Doctor asks for it. With a missing or damaged `workflow.toml`, all four hooks still check edits and commands. If a hook needed the file to start, Codex and Antigravity would let everything through without it. `[Tested: test_guard_runs_without_valid_skill_configuration]`
- **To change the text:** Edit `workflow.toml`. If the current text was in a release, first add the SHA-256 of each rendered skill, with LF line endings, to that tool's `legacy_hashes`. Doctor then calls an untouched copy "from an older version". Without the hash, setup still replaces it, but Doctor can't tell it from an edited one. `[Tested: test_pinned_legacy_hashes_cover_crlf_and_local_edits]`
- **Ruled out:** Working out earlier texts from a list of changes: one forgotten or misplaced entry, and older copies were no longer recognised. Letting projects change the text: a repository could then give instructions in sk8r's name.
- **Limits:** The two layouts have their own wording for starting, handing off and recovering, so such a change may need two edits in the same file.
