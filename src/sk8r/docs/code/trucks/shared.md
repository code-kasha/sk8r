# Shared truck base (`sk8r.trucks.shared`)

## Summary

`sk8r.trucks.shared` holds the file-edit check that every client truck uses. A truck reads its own tool's hook payload and hands over the target paths and the model name. The shared code finds the project that owns each file, checks that project's committed agreement, and returns a refusal or nothing. The truck then answers in its tool's own format.

**Layout:** `targets.py` (which project and path a write belongs to), `patches.py` (file paths in a patch), `protected_files.py` (the guard files of every tool), `writes.py` (the decision), `session_summary.py` (the note at the start of a chat), `promise.py` (what setup tells the person).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `WriteTarget` | `targets.py` | TRUCK-D1 |
| `find_session_root` | `targets.py` | TRUCK-D1 |
| `resolve_write_target` | `targets.py` | TRUCK-D1, TRUCK-D2 |
| `assert_single_regular_file` | `targets.py` | TRUCK-D3 |
| `extract_patch_paths` | `patches.py` | TRUCK-D4 |
| `ModelClaim` | `writes.py` | TRUCK-D5 |
| `Refusal` | `writes.py` | TRUCK-D5 |
| `refuse_writes` | `writes.py` | TRUCK-D3, TRUCK-D5 |
| `GUARD_FILES` | `protected_files.py` | TRUCK-D5 |
| `is_same_file` | `protected_files.py` | TRUCK-D3 |
| `is_guard_path` | `protected_files.py` | TRUCK-D5 |
| `is_guard_file` | `protected_files.py` | TRUCK-D5 |
| `session_summary` | `session_summary.py` | TRUCK-D6 |
| `promise_lines` | `promise.py` | TRUCK-D7 |

## Conscious decisions

### TRUCK-D1: The target file decides which project's agreement applies

- **Where:** `targets.py` (`find_session_root`, `resolve_write_target`).
- **Problem:** An AI tool can edit files outside the folder it started in: a nested project, another project, a worktree, or its own notes. Up to 0.5.0, the Codex and Antigravity trucks applied the session's agreement to every file, so a nested project's `sk8r.toml`, agreement and guard files could be edited.
- **Chosen design:** The nearest parent folder with a `sk8r.toml` governs the write. The session root is the Git root above the session's folder. If `sk8r.toml` is gone from that root, writes inside it are denied, so deleting the policy doesn't switch the guard off or hand control to an outer project. Folders are compared by file identity, not spelling. `[Tested: test_every_truck_follows_the_rules_of_a_nested_project]` `[Tested: test_claude_hook_uses_the_project_that_owns_the_target]`
- **Ruled out:** Always using the session's project.
- **Limits & failure modes:** A nested repository with its own valid, committed `sk8r.toml` governs itself. If a nested repository other than the session's loses its `sk8r.toml`, the outer project's agreement applies to it. A folder with a `sk8r.toml` but no Git repository of its own can't be edited, because its rules have no commit to compare with. Antigravity finds its session folder from `workspacePaths` and `cwd`, and stops at a `sk8r.toml` as well.

### TRUCK-D2: Refuse targets that can't be pinned down

- **Where:** `targets.py` (`resolve_write_target`).
- **Chosen design:** Links between the session root and the target are denied, even when they lead to another valid project. So are `..` in an absolute path or after a folder name, home-relative and device paths, control characters, a linked `.git`, and Windows names that resolve ambiguously (`.env.`, `file::$DATA`, `CON`). A relative path may start with `..` when the working folder isn't a link. A link to one of the session's own rule or guard files is denied from anywhere. `[Tested: test_claude_hook_denies_unverifiable_targets]` `[Tested: test_opencode_hook_denies_links_and_unverifiable_targets]` `[Tested: test_patch_refuses_file_aliases]`
- **Files outside the session's project:** Codex and Antigravity pass `stay_inside=True`, which denies them. Claude Code and OpenCode leave files outside every sk8r project to the tool's own permissions, because Claude Code keeps its plans and memory there.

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

- **Where:** `writes.py` (`ModelClaim`, `Refusal`, `refuse_writes`).
- **Chosen design:** For each target: a valid committed agreement, then an active teammate, then the path, then guard files and links. `agents.md` counts as `AGENTS.md` on every system, because the two collide when the project is checked out on Windows or macOS. Each project's agreement is loaded once per call. The list of guard files is explained in GUARD-D7 in [guard.md](../guard.md). A truck describes its model in a `ModelClaim`: the names to try, what to say when the name is missing, `values_only` when a teammate's key doesn't count (OpenCode), and `is_auto` when the tool chooses the model (Antigravity, which then asks the user). `[Tested: test_every_truck_gives_the_same_basic_answers]` `[Tested: test_every_truck_refuses_another_project_and_unknown_events]`
- **Adding a truck:** Add its hook to `_TRUCKS` in `tests/test_truck_standard.py`. It has to give the same answers as the others.

### TRUCK-D6: One read-only session summary

- **Where:** `session_summary.py` (`session_summary`).
- **Chosen design:** The current Pulse and the number of open handoffs, shortened and cleaned. It reads the project's normal state folder and writes nothing. When something can't be read, that part is left out. Each truck puts the text in its tool's own format. `[Tested: test_antigravity_session_start_injects_readonly_pulse_and_handoff_summary]` `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]`

### TRUCK-D7: Setup says what the guard does, and asks the person to try it first

- **Where:** `promise.py` (`promise_lines`), shown in every truck's setup preview.
- **Problem:** Only Claude Code's setup explained the guard. In the others, people had to find its limits in the docs.
- **Chosen design:** Before anything is written, the preview says what the guard checks in this tool, what happens if it can't start, and what stays the person's responsibility. It ends with a suggestion to try sk8r in a practice project first. The words follow from what the truck can do, so a truck can't promise more than it checks. `[Tested: test_every_setup_preview_tells_the_person_what_to_expect]`
