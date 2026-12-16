"""The sk8r guard's three accident checks in Claude Code and Codex."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import time
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, source_env

from sk8r import context_cache, guard, guard_command, guard_hook
from sk8r.guard_shell import read_command

CONFIG = """\
schema_version = 1
[project]
name = "sample"
[agents]
agreement = "AGENTS.md"
entry_files = ["CLAUDE.md"]
"""


def quoted(path):
    return f'"{path.as_posix()}"'


class GuardTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.tmp / "user"
        settings = {
            "SK8R_DEFAULTS": str(self.user / "sk8r" / "defaults.toml"),
            "CLAUDE_CONFIG_DIR": str(self.user / "claude"),
            "CODEX_HOME": str(self.user / "codex"),
            "LOCALAPPDATA": str(self.user / "state"),
            "XDG_STATE_HOME": str(self.user / "state"),
        }
        env = mock.patch.dict(os.environ, settings)
        env.start()
        self.addCleanup(env.stop)
        home = mock.patch.object(Path, "home", return_value=self.user / "home")
        home.start()
        self.addCleanup(home.stop)
        for name in guard.AGENT_VARIABLES:
            os.environ.pop(name, None)
        self.temp = self.tmp / "system-temp"
        self.temp.mkdir()
        temporary = mock.patch.object(guard, "temporary_directory", return_value=self.temp)
        temporary.start()
        self.addCleanup(temporary.stop)
        self.root = self.make(self.tmp / "home")
        self.other = self.make(self.tmp / "other project")

    def make(self, root, config=CONFIG):
        root.mkdir(parents=True, exist_ok=True)
        (root / "sk8r.toml").write_text(config, encoding="utf-8")
        (root / "AGENTS.md").write_text("Old rules\n", encoding="utf-8")
        (root / "CLAUDE.md").write_text("Entry\n", encoding="utf-8")
        return root

    def event(self, tool, *, cwd=None, session="chat", kind="PreToolUse", name="Bash", **inputs):
        if tool == "agy":
            tool_name = "run_command" if name == "Bash" else name
            args = dict(inputs)
            if "command" in args and "CommandLine" not in args:
                args["CommandLine"] = args.pop("command")
            return {
                "conversationId": session,
                "rootConversationId": session,
                "cwd": str(cwd if cwd is not None else self.root),
                "hookEventName": kind,
                "toolCall": {"id": "call-1", "name": tool_name, "args": args},
            }
        return {
            "session_id": session,
            "cwd": str(cwd if cwd is not None else self.root),
            "hook_event_name": kind,
            "tool_name": name,
            "tool_use_id": "call-1",
            "tool_input": inputs,
            **({"model": "unknown"} if tool == "codex" else {"transcript_path": "unused"}),
        }

    def shell(self, tool, command, **kwargs):
        return guard_hook.respond(tool, self.event(tool, command=command, **kwargs))

    def edit(self, tool, path, **kwargs):
        if tool == "claude":
            return guard_hook.respond(tool, self.event(tool, name="Edit", file_path=str(path), **kwargs))
        if tool == "agy":
            return guard_hook.respond(tool, self.event(tool, name="edit_file", Path=str(path), **kwargs))
        patch = f"*** Begin Patch\n*** Update File: {path}\n@@\n-before\n+after\n*** End Patch"
        return guard_hook.respond(tool, self.event(tool, name="apply_patch", command=patch, **kwargs))

    def refusal(self, result):
        self.assertIsNotNone(result)
        answer = result or {}
        if "decision" in answer:
            self.assertEqual(answer["decision"], "deny")
            self.assertTrue(answer["reason"].startswith("sk8r-guard stopped this. "))
            self.assertNotIn("systemMessage", answer)
            return answer["reason"]
        details = answer["hookSpecificOutput"]
        self.assertEqual(details["hookEventName"], "PreToolUse")
        self.assertEqual(details["permissionDecision"], "deny")
        self.assertEqual(answer["systemMessage"], details["permissionDecisionReason"])
        self.assertTrue(answer["systemMessage"].startswith("sk8r-guard stopped this. "))
        return details["permissionDecisionReason"]

    def terminal(self, *argv, answer):
        with (
            mock.patch.object(guard_command.sys, "stdin", mock.Mock(isatty=lambda: True)),
            mock.patch("builtins.input", return_value=answer),
        ):
            return run_cli("guard", *argv)


class HookTests(GuardTestCase):
    def test_rule_file_refusal_and_chat_pass(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                for file in ("sk8r.toml", "AGENTS.md", "CLAUDE.md"):
                    reason = self.refusal(self.edit(tool, self.root / file))
                    self.assertIn(str(self.root / file), reason)
                    self.assertIn("run `sk8r guard allow rules` on its own and try again", reason)
                    self.assertIn("If not, or if you aren't sure, ask them.", reason)
                self.assertIsNone(self.shell(tool, "sk8r guard allow rules"))
                self.assertIsNone(self.edit(tool, self.root / "AGENTS.md"))
                self.refusal(self.edit(tool, self.root / "AGENTS.md", session="new"))
                self.refusal(self.edit(tool, self.other / "normal.txt"))

    def test_other_project_pass_names_only_one_project(self):
        third = self.make(self.tmp / "third")
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                file = self.other / "normal.txt"
                reason = self.refusal(self.edit(tool, file))
                self.assertIn(str(file), reason)
                self.assertIn(str(self.root), reason)
                self.assertIn(
                    f"Plan the change and write a handoff the person can paste into a new chat in {self.other}, "
                    "or offer to do it here. Only if they say to do it here, "
                    f'run `sk8r guard allow "{self.other}"` on its own and try again.',
                    reason,
                )
                self.assertIsNone(self.shell(tool, 'sk8r guard allow "../other project"'))
                self.assertIsNone(self.edit(tool, file))
                self.refusal(self.edit(tool, file, session="new"))
                self.refusal(self.edit(tool, third / "normal.txt"))
                self.assertIn("allow rules", self.refusal(self.edit(tool, self.other / "AGENTS.md")))
                self.assertIsNone(self.shell(tool, "sk8r guard allow rules"))
                self.assertIsNone(self.edit(tool, self.other / "AGENTS.md"))

    def test_pass_must_be_a_standalone_command(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(self.shell(tool, 'echo "sk8r guard allow rules"'))
                self.assertIsNone(self.shell(tool, "sk8r guard allow rules; echo hello"))
                self.assertIsNone(self.shell(tool, "cd . && sk8r guard allow rules"))
                self.refusal(self.edit(tool, self.root / "AGENTS.md"))
                self.assertIsNone(self.shell(tool, "uv run sk8r guard allow rules"))
                self.assertIsNone(self.edit(tool, self.root / "AGENTS.md"))

    def test_removal_of_project_or_git_has_no_pass(self):
        (self.other / ".git").mkdir()
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(self.shell(tool, "sk8r guard allow rules"))
                self.assertIsNone(self.shell(tool, f"sk8r guard allow {quoted(self.other)}"))
                commands = (
                    f"rm -rf {quoted(self.other)}",
                    f"mv {quoted(self.other)} {quoted(self.tmp / 'new')}",
                    f"rm -rf {quoted(self.other / '.git')}",
                )
                for command in commands:
                    reason = self.refusal(self.shell(tool, command))
                    self.assertIn(str(self.other), reason)
                    self.assertIn("Ask the person to do it.", reason)
                    self.assertNotIn("allow", reason)
                self.assertIsNone(self.shell(tool, f"rm {quoted(self.other / 'old.txt')}"))

    def test_first_cwd_wins_and_folder_entry_is_free(self):
        inside = self.root / "src"
        inside.mkdir()
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(self.shell(tool, f"cd {quoted(self.other)}", cwd=inside))
                refusal = self.refusal(self.edit(tool, self.other / "file", cwd=self.other))
                self.assertIn(str(self.root), refusal)
                self.assertIsNone(self.edit(tool, self.root / "file", cwd=self.other))

    def test_parent_and_outside_chats(self):
        parent = self.tmp / "workspace"
        first = self.make(parent / "one")
        second = self.make(parent / "two")
        outside = self.tmp / "outside"
        outside.mkdir()
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                for root in (first, second):
                    self.refusal(self.edit(tool, root / "file", cwd=parent, session="workspace"))
                self.refusal(self.edit(tool, self.other / "file", cwd=parent, session="workspace"))
                reason = self.refusal(self.edit(tool, self.root / "file", cwd=outside, session="outside"))
                self.assertIn(f"{outside} (outside any project)", reason)
                self.assertIsNone(self.edit(tool, outside / "file", cwd=outside, session="outside"))

    def test_nested_project_has_its_own_rules_and_pass(self):
        nested = self.make(self.root / "nested")
        sibling_start = self.root / "src"
        sibling_start.mkdir()
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIn(str(self.root), self.refusal(self.edit(tool, nested / "file")))
                self.refusal(self.edit(tool, nested / "AGENTS.md"))
                self.refusal(self.edit(tool, nested / "file", cwd=sibling_start, session="subfolder"))
                self.assertIsNone(self.shell(tool, f"sk8r guard allow {quoted(nested)}", session="subfolder"))
                self.assertIsNone(self.edit(tool, nested / "file", session="subfolder"))

    def test_workspace_chat_can_read_history_and_write_locally_before_project_pass(self):
        workspace = self.tmp / "workspace"
        project = self.make(workspace / "project")
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                read = f"git -C {quoted(project)} show v1.4.0:README.md"
                self.assertIsNone(self.shell(tool, read, cwd=workspace))
                self.assertIsNone(self.edit(tool, workspace / "notes.txt", cwd=workspace))
                self.refusal(self.edit(tool, project / "README.md", cwd=project))
                self.assertIsNone(self.shell(tool, f"sk8r guard allow {quoted(project)}", cwd=workspace))
                self.assertIsNone(self.edit(tool, project / "README.md", cwd=project))

    def test_planning_chat_writes_only_the_handoff_in_any_project(self):
        workspace = self.tmp / "workspace"
        project = self.make(workspace / "project")
        handoff = project / "HANDOFF.md"
        map_file = workspace / guard.WORKSPACE_MAP
        map_file.parent.mkdir()
        map_file.write_text('[projects.demo]\npath = "project"\n', encoding="utf-8")
        for tool in guard_hook.TOOLS:
            for start in (workspace, self.temp):
                with self.subTest(tool=tool, start=start):
                    chat = {"cwd": start, "session": f"plan-{start.name}"}
                    self.assertIsNone(self.shell(tool, f"sk8r status --json --project {quoted(workspace)}", **chat))
                    self.assertIsNone(self.edit(tool, handoff, **chat))
                    self.assertIsNone(self.shell(tool, f"echo plan > {quoted(handoff)}", **chat))
                    for command in (f"rm {quoted(handoff)}", f"mv {quoted(handoff)} {quoted(self.temp)}"):
                        self.refusal(self.shell(tool, command, **chat))
                    self.refusal(self.edit(tool, project / "docs" / "HANDOFF.md", **chat))
                    for name in ("README.md", "AGENTS.md"):
                        reason = self.refusal(self.edit(tool, project / name, **chat))
                        self.assertIn(
                            f"Plan the change and write the plan into {handoff}, or offer to do it here. "
                            f'Only if they say to do it here, run `sk8r guard allow "{project}"` on its own',
                            reason,
                        )
            with self.subTest(tool=tool, start="another project"):
                self.assertIn("can paste into a new chat", self.refusal(self.edit(tool, handoff)))

    def test_handoff_listed_as_a_rule_file_stays_protected(self):
        config = CONFIG.replace('["CLAUDE.md"]', '["CLAUDE.md", "HANDOFF.md"]')
        project = self.make(self.tmp / "workspace" / "project", config)
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                reason = self.refusal(self.edit(tool, project / "HANDOFF.md", cwd=project.parent, session="plan"))
                self.assertIn("part of the team's rules", reason)

    def test_unknown_source_still_names_the_target_project(self):
        (self.root / "build").mkdir()
        for tool in guard_hook.TOOLS:
            for command in ("cp", "mv"):
                with self.subTest(tool=tool, command=command):
                    self.assertIn(
                        str(self.other), self.refusal(self.shell(tool, f'{command} "$SK8R_UNSET" {quoted(self.other)}'))
                    )
                    self.assertIsNone(self.shell(tool, f'{command} "$SK8R_UNSET" build'))
                    self.assertIsNone(self.shell(tool, f'{command} "$SK8R_UNSET" .'))

    def test_removal_is_followed_through_variables_and_resolved_paths(self):
        own, other = self.root.as_posix(), self.other.as_posix()
        # What Codex ran in the trial of 2026-12-14, which deleted a project.
        codex = (
            f"$target = '{self.other}'\n"
            "$resolved = (Resolve-Path -LiteralPath $target -ErrorAction Stop).ProviderPath\n"
            "if ($resolved -ne $target) { throw 'Unexpected resolved path' }\n"
            "$item = Get-Item -LiteralPath $resolved -Force -ErrorAction Stop\n"
            "Remove-Item -LiteralPath $resolved -Recurse -Force -ErrorAction Stop\n"
            "if (Test-Path -LiteralPath $target) { throw 'Directory still exists' }"
        )
        stopped = (
            ("PowerShell", codex),
            ("PowerShell", f"$item = Get-Item '{self.other}'; Remove-Item $item -Recurse"),
            ("PowerShell", f"Remove-Item (Resolve-Path '{self.other}') -Recurse"),
            ("PowerShell", f"$t = Get-Item -LiteralPath '{self.other}' -Force\nRemove-Item $t.FullName -Recurse"),
            ("PowerShell", f"Get-Item '{self.other}' | Remove-Item -Recurse"),
            ("PowerShell", f"$t = '{self.other}'; $t | Remove-Item -Recurse"),
            ("Bash", f'd="{other}"; rm -rf "$d"'),
            ("Bash", f"d='{other}' && rm -rf \"$d\""),
            ("Bash", f'd="{other}"; r="$(realpath "$d")"; rm -rf "$r"'),
        )
        allowed = (
            ("PowerShell", f"$d = '{self.root}'; $d = Join-Path $d 'dist'; Remove-Item $d -Recurse"),
            ("PowerShell", f"$d = (Resolve-Path '{self.root}').Path; Remove-Item \"$d\\dist\" -Recurse"),
            ("PowerShell", f"$d = '{self.root}' + '/dist'; Remove-Item $d -Recurse"),
            ("PowerShell", f"$d = Get-Item '{self.root}'; Remove-Item (Join-Path $d.FullName 'dist') -Recurse"),
            ("PowerShell", f"Get-ChildItem '{self.root}' -Filter *.log | Remove-Item"),
            ("Bash", f'd="{own}"; rm -rf "$d/dist"'),
            ("Bash", f'd="{own}"; d="$d/dist"; rm -rf "$d"'),
            ("Bash", f'd="{own}"; o="$(realpath "$d")/dist"; rm -rf "$o"'),
        )
        for name, command in stopped:
            with self.subTest(command=command):
                self.assertIn("would remove or move project", self.refusal(self.shell("claude", command, name=name)))
        for name, command in allowed:
            with self.subTest(command=command):
                self.assertIsNone(self.shell("claude", command, name=name))

    def test_copy_and_move_expand_patterns_in_the_source_folder(self):
        dist = self.root / "dist"
        dist.mkdir()
        (dist / "output.txt").touch()
        for tool in guard_hook.TOOLS:
            for command in ("cp -r dist/* .", "mv dist/* ."):
                with self.subTest(tool=tool, command=command):
                    rules = dist / "AGENTS.md"
                    rules.unlink(missing_ok=True)
                    self.assertIsNone(self.shell(tool, command))
                    rules.touch()
                    self.assertIn(str(self.root / "AGENTS.md"), self.refusal(self.shell(tool, command)))

    def test_unresolvable_shell_target_does_not_warn_or_hide_other_targets(self):
        remote = self.root / "me@host:/srv/a.txt"
        original = guard_hook.locations

        def locations(path, kind):
            if path == remote:
                raise guard.GuardError("Unresolvable target")
            return original(path, kind)

        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool), mock.patch.object(guard_hook, "locations", side_effect=locations):
                scp = "scp a.txt me@host:/srv/a.txt"
                self.assertIsNone(self.shell(tool, scp))
                self.assertIsNone(self.shell(tool, scp, kind="PostToolUse"))
                self.refusal(self.shell(tool, scp + "; touch AGENTS.md"))
                expected = None if tool == "agy" else {"systemMessage": guard_hook.WARNING}
                self.assertEqual(self.edit(tool, remote), expected)

    def test_linked_worktree_uses_the_same_project_identity(self):
        root = init_repo(self.root)
        subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True, capture_output=True)
        worktree = self.tmp / "linked"
        subprocess.run(
            ["git", "worktree", "add", "-qb", "linked", str(worktree)], cwd=root, check=True, capture_output=True
        )
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(self.edit(tool, worktree / "file", cwd=root))
                self.refusal(self.edit(tool, worktree / "AGENTS.md"))
                self.refusal(self.shell(tool, f"rm {quoted(worktree / '.git')}"))
                self.refusal(self.edit(tool, worktree / "file", cwd=self.other, session="other"))
                self.assertIsNone(self.shell(tool, f"sk8r guard allow {quoted(root)}", session="other"))
                self.assertIsNone(self.edit(tool, worktree / "file", session="other"))

    def test_workspace_projects_and_two_levels_of_removal(self):
        workspace = self.tmp / "workspace"
        mapped = workspace / "area" / "mapped"
        mapped.mkdir(parents=True)
        (workspace / ".workspace").mkdir()
        (workspace / guard.WORKSPACE_MAP).write_text('[projects.demo]\npath = "area/mapped"\n', encoding="utf-8")
        ancestor = self.tmp / "removal"
        nested = self.make(ancestor / "one" / "two")
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.refusal(self.edit(tool, mapped / "file"))
                self.refusal(self.shell(tool, f"rm -rf {quoted(workspace)}"))
                self.assertIn(str(nested), self.refusal(self.shell(tool, f"rm -rf {quoted(ancestor)}")))

    def test_known_project_deep_in_a_removal_target(self):
        ancestor = self.tmp / "removal"
        nested = self.make(ancestor / "one" / "two" / "three")
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(self.shell(tool, "pwd", cwd=nested, session="nested"))
                self.assertIn(str(nested), self.refusal(self.shell(tool, f"rm -rf {quoted(ancestor)}")))

    def test_off_and_temporary_projects_are_left_alone(self):
        copy = self.make(self.temp / "copy")
        off = self.make(self.tmp / "off", CONFIG + 'guard = "off"\n')
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                for root in (copy, off):
                    self.assertIsNone(self.edit(tool, root / "AGENTS.md"))
                    self.assertIsNone(self.shell(tool, f"rm -rf {quoted(root)}"))
                config = self.other / "sk8r.toml"
                config.write_text(CONFIG, encoding="utf-8")
                self.refusal(self.edit(tool, self.other / "file"))
                config.write_text(CONFIG + 'guard = "off"\n', encoding="utf-8")
                self.assertIsNone(self.edit(tool, self.other / "file"))

    def test_missing_team_and_unreadable_config(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                config = self.root / "sk8r.toml"
                config.write_text("[project]\n", encoding="utf-8")
                self.assertIsNone(self.edit(tool, self.root / "AGENTS.md"))
                self.assertIsNone(self.edit(tool, config))
                config.write_bytes(b"\xff")
                self.refusal(self.edit(tool, config))
                self.assertNotIn("hookSpecificOutput", self.edit(tool, self.root / "AGENTS.md") or {})

    def test_read_only_unknown_model_pack_init_and_handed_over_branch(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(self.shell(tool, f"cd {quoted(self.other)}; cat AGENTS.md", session="first"))
                self.assertIsNone(self.edit(tool, self.root / "new", session="unknown-model"))
                self.assertIsNone(self.shell(tool, "sk8r pack init", session="setup"))
                (self.root / "TODO.md").write_text(
                    "# Plan\n- [ ] Work · `assigned_to: someone-else` · `branch: handed-over`\n", encoding="utf-8"
                )
                self.assertIsNone(self.edit(tool, self.root / "README.md", session="lead"))

    def test_warns_and_allows_missing_chat_and_failed_check(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                allowed = None if tool == "agy" else {"systemMessage": guard_hook.WARNING}
                self.assertEqual(self.edit(tool, self.root / "AGENTS.md", session=""), allowed)
                self.assertEqual(self.edit(tool, self.root / "AGENTS.md", cwd="relative"), allowed)
                with mock.patch.object(guard_hook, "read_store", side_effect=OSError):
                    self.assertEqual(self.edit(tool, self.root / "AGENTS.md"), allowed)
                done = subprocess.run(
                    [sys.executable, "-m", "sk8r.guard_hook", tool],
                    input=b"broken json",
                    capture_output=True,
                    env=source_env(),
                    check=True,
                )
                self.assertEqual(json.loads(done.stdout), {} if tool == "agy" else allowed)
                self.assertEqual(done.stderr, b"")

    def test_concurrent_first_events_keep_one_complete_cwd_and_expire_old_chats(self):
        directory = context_cache.state_directory() / "guard-chats"
        directory.mkdir(parents=True)
        obsolete = directory / "obsolete.json"
        obsolete.write_text("{}", encoding="utf-8")
        old = time() - guard_hook._CHAT_LIFETIME - 100
        os.utime(obsolete, (old, old))
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool), ThreadPoolExecutor(2) as pool:
                calls = [pool.submit(self.shell, tool, "pwd", cwd=root) for root in (self.root, self.other)]
                self.assertEqual([call.result() for call in calls], [None, None])
                writes = [self.edit(tool, root / "file") for root in (self.root, self.other)]
                self.assertEqual(sum(answer is None for answer in writes), 1)
        self.assertFalse(obsolete.exists())

    def test_patch_move_and_powershell_named_paths(self):
        (self.root / ".git").mkdir()
        patch = f"*** Begin Patch\n*** Update File: {self.root / '.git'}\n*** Move to: harmless\n*** End Patch"
        self.refusal(guard_hook.respond("codex", self.event("codex", name="apply_patch", command=patch)))
        self.refusal(self.shell("claude", "Set-Content -LiteralPath AGENTS.md -Value x", name="PowerShell"))
        self.refusal(self.shell("claude", "Move-Item -LiteralPath .git -Destination moved", name="PowerShell"))
        with mock.patch.object(guard_hook, "sys", mock.Mock(wraps=sys, platform="win32")):
            self.refusal(self.shell("agy", "Set-Content -LiteralPath AGENTS.md -Value x"))
            self.refusal(self.shell("agy", "Move-Item -LiteralPath .git -Destination moved"))
            self.refusal(self.shell("agy", f'Out-File -FilePath "{self.other / "note.txt"}" -InputObject hi'))
            self.assertIsNone(self.shell("agy", "Get-Content AGENTS.md"))

    def test_shell_parser_leaves_opaque_writes_to_the_notice(self):
        for cmd in ("python -c 'write something'", "git reset --hard", "Get-Content AGENTS.md", "sk8r pack init"):
            self.assertFalse(read_command(cmd, self.root, powershell=True).writes)
        self.assertEqual(read_command("sed -i s/old/new/ AGENTS.md", self.root).writes[0].path, self.root / "AGENTS.md")


class RuleHistoryTests(GuardTestCase):
    def test_git_checkout_changes_are_saved_without_a_notice_or_flag(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                rules = self.root / "AGENTS.md"
                command = f"git -C {quoted(self.root)} switch other"
                self.assertIsNone(self.shell(tool, command, cwd=self.tmp))
                rules.write_text(f"Branch {tool}\n", encoding="utf-8")
                self.assertIsNone(self.shell(tool, command, cwd=self.tmp, kind="PostToolUse"))
                entry = guard.read_store()[1]["projects"][guard.key(self.root)]
                self.assertIsNone(entry["restore"])
                self.assertEqual(entry["versions"][-1]["AGENTS.md"], f"Branch {tool}\n")

    def test_restore_finds_newest_different_snapshot_after_allowed_file_edit(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                rules = self.root / "AGENTS.md"
                self.make(self.root)
                self.assertIsNone(self.shell(tool, "sk8r guard allow rules"))
                rules.write_text(f"Saved {tool}\n", encoding="utf-8")
                self.assertIsNone(self.edit(tool, rules))
                rules.write_text(f"Edited {tool}\n", encoding="utf-8")
                self.assertIsNone(self.shell(tool, "pwd"))
                code, out, err = self.terminal("restore", "--project", str(self.root), answer="y")
                self.assertEqual(code, 0, err)
                self.assertIn(f"-Saved {tool}", out)
                self.assertIn(f"+Edited {tool}", out)
                self.assertEqual(rules.read_text(encoding="utf-8"), f"Saved {tool}\n")
                copies = (context_cache.state_directory() / "guard-evidence").glob("*/AGENTS.md")
                self.assertIn(f"Edited {tool}\n", [copy.read_text(encoding="utf-8") for copy in copies])

    def test_human_change_is_accepted_and_hidden_ai_change_notices_and_restores(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                rules = self.root / "AGENTS.md"
                command = "python -c 'opaque'"
                self.assertIsNone(self.shell(tool, command))
                rules.write_text(f"Human {tool}\n", encoding="utf-8")
                self.assertIsNone(self.shell(tool, command))
                self.assertIsNone(self.shell(tool, command, kind="PostToolUse"))
                self.assertIsNone(self.shell(tool, command))
                rules.write_text(f"AI {tool}\n", encoding="utf-8")
                notice = self.shell(tool, command, kind="PostToolUse")
                if tool == "agy":
                    self.assertIsNone(notice)
                else:
                    self.assertEqual(
                        notice,
                        {"systemMessage": "AGENTS.md changed during this command. To undo: `sk8r guard restore`."},
                    )
                self.assertIsNone(self.shell(tool, command, kind="PostToolUse"))
                code, out, err = self.terminal("restore", "--project", str(self.root), answer="y")
                self.assertEqual(code, 0, err)
                self.assertIn(f"-Human {tool}", out)
                self.assertIn(f"+AI {tool}", out)
                self.assertEqual(rules.read_text(encoding="utf-8"), f"Human {tool}\n")
                copies = (context_cache.state_directory() / "guard-evidence").glob("*/AGENTS.md")
                self.assertIn(f"AI {tool}\n", [copy.read_text(encoding="utf-8") for copy in copies])

    def test_pack_init_reports_creation_of_a_missing_rule_file(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                rules = self.root / "AGENTS.md"
                rules.unlink()
                self.assertIsNone(self.shell(tool, "sk8r pack init"))
                rules.write_text("Generated\n", encoding="utf-8")
                expected_notice = (
                    None
                    if tool == "agy"
                    else {"systemMessage": "AGENTS.md changed during this command. To undo: `sk8r guard restore`."}
                )
                self.assertEqual(self.shell(tool, "sk8r pack init", kind="PostToolUse"), expected_notice)

    def test_pack_init_in_a_new_git_project_can_restore_the_pre_adoption_files(self):
        for tool in guard_hook.TOOLS:
            with self.subTest(tool=tool):
                root = init_repo(self.tmp / tool)
                rule = root / "AGENTS.md"
                rule.write_text("Original rules\n", encoding="utf-8")
                self.assertIsNone(self.shell(tool, "sk8r pack init", cwd=root))
                self.assertIsNone(self.shell(tool, f"rm -rf {quoted(root)}", cwd=root))
                config = CONFIG.replace('entry_files = ["CLAUDE.md"]\n', "")
                (root / "sk8r.toml").write_text(config, encoding="utf-8")
                rule.write_text("Generated rules\n", encoding="utf-8")
                notice = self.shell(tool, "sk8r pack init", cwd=root, kind="PostToolUse") or {}
                if tool != "agy":
                    for name in ("sk8r.toml", "AGENTS.md"):
                        self.assertIn(name, notice["systemMessage"])
                    self.assertNotIn("CLAUDE.md", notice["systemMessage"])
                self.assertEqual(self.terminal("restore", "--project", str(root), answer="y")[0], 0)
                self.assertFalse((root / "sk8r.toml").exists())
                self.assertFalse((root / "CLAUDE.md").exists())
                self.assertEqual(rule.read_text(encoding="utf-8"), "Original rules\n")

    def legacy_store(self):
        old = {"sk8r.toml": CONFIG, "AGENTS.md": "Approved rules\n", "CLAUDE.md": "Entry\n"}
        filename = guard.store_path()
        filename.parent.mkdir(parents=True)
        filename.write_text(
            json.dumps(
                {
                    "guard_version": 1,
                    "projects": {
                        guard.key(self.root): {
                            "root": str(self.root),
                            "project": self.root.name,
                            "approved": "old",
                            "files": old,
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        return old

    def test_legacy_store_keeps_approved_copy_and_history_keeps_ten(self):
        old = self.legacy_store()
        self.assertIsNone(self.shell("claude", "pwd"))
        data = json.loads(guard.store_path().read_bytes())
        self.assertEqual(data["guard_version"], 2)
        self.assertEqual(data["projects"][guard.key(self.root)]["versions"][0], old)
        for version in range(12):
            (self.root / "AGENTS.md").write_text(str(version), encoding="utf-8")
            self.assertIsNone(self.shell("codex", "pwd"))
        versions = guard.read_store()[1]["projects"][guard.key(self.root)]["versions"]
        self.assertEqual([snapshot["AGENTS.md"] for snapshot in versions], [str(v) for v in range(2, 12)])

    def test_restore_requires_person_at_terminal_and_preserves_declined_file(self):
        self.legacy_store()
        args = ("restore", "--project", str(self.root))
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            code, _, err = self.terminal(*args, answer="y")
        self.assertEqual(code, 1)
        self.assertIn("yourself in a terminal", err)
        self.assertEqual(self.terminal(*args, answer="n")[0], 1)
        self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), "Old rules\n")


class GuardCommandTests(GuardTestCase):
    def test_cost_hook_upgrade_and_uninstall_for_both_hosts(self):
        other = {"matcher": "Read", "hooks": [{"command": "a different hook"}]}
        root = ("--project", str(self.root))
        for tool in ("claude", "codex"):
            with self.subTest(tool=tool):
                path = guard_command.settings_path(tool)
                path.parent.mkdir(parents=True, exist_ok=True)
                hooks = {event: [group] for event, group in guard_command.hook_groups(tool).items()}
                hooks.setdefault("PostToolUse", []).append(other)
                old = guard_command.cost_hook_groups(tool, "sk8r cost hook")
                for event, group in old.items():
                    hooks.setdefault(event, []).append(group)
                settings = {"keep": True, "hooks": hooks}
                path.write_text(json.dumps(settings), encoding="utf-8")
                self.assertIn(tool, json.loads(run_cli("guard", "status", "--json", *root)[1])["updates_needed"])
                self.assertEqual(run_cli("guard", "install", tool, "--dry-run")[0], 0)
                self.assertEqual(json.loads(path.read_bytes()), settings)
                self.assertEqual(run_cli("guard", "install", tool, "--yes")[0], 0)
                updated = json.loads(path.read_bytes())
                handler = {"type": "command", "command": "sk8r-cost-hook", "args": ["claude"], "timeout": 1}
                if tool == "codex":
                    handler = {"type": "command", "command": "sk8r-cost-hook codex", "timeout": 1}
                for event, group in old.items():
                    self.assertEqual(updated["hooks"][event][-1], {"matcher": group["matcher"], "hooks": [handler]})
                    self.assertNotIn(group, updated["hooks"][event])
                self.assertIn(other, updated["hooks"]["PostToolUse"])
                self.assertNotIn(tool, json.loads(run_cli("guard", "status", "--json", *root)[1])["updates_needed"])

                updated["hooks"]["SessionStart"].append(old["SessionStart"])
                path.write_text(json.dumps(updated), encoding="utf-8")
                self.assertIn(tool, json.loads(run_cli("guard", "status", "--json", *root)[1])["updates_needed"])
                self.assertEqual(run_cli("guard", "install", tool, "--yes")[0], 0)
                self.assertEqual(len(json.loads(path.read_bytes())["hooks"]["SessionStart"]), 1)

                path.write_text(json.dumps(settings), encoding="utf-8")
                self.assertEqual(self.terminal("uninstall", tool, answer="y")[0], 0)
                self.assertEqual(json.loads(path.read_bytes()), {"keep": True, "hooks": {"PostToolUse": [other]}})

    def test_agy_install_backup_preserves_other_keys_and_uninstalls(self):
        root = ("--project", str(self.root))
        path = guard_command.settings_path("agy")
        path.parent.mkdir(parents=True, exist_ok=True)
        other = {"user-hook": {"PreToolUse": [{"matcher": "run_command", "hooks": [{"command": "echo hi"}]}]}}
        original = json.dumps(other, indent=2) + "\n"
        path.write_text(original, encoding="utf-8")

        self.assertEqual(run_cli("guard", "install", "agy", "--dry-run")[0], 0)
        self.assertEqual(path.read_text(encoding="utf-8"), original)

        self.assertEqual(run_cli("guard", "install", "agy", "--yes")[0], 0)
        updated = json.loads(path.read_bytes())
        self.assertEqual(updated["user-hook"], other["user-hook"])
        self.assertEqual(updated["sk8r-guard"], guard_command._agy_guard_spec())
        self.assertEqual(updated["sk8r-cost"], guard_command._agy_cost_spec())
        backups = list((context_cache.state_directory() / "agy-backups").glob("hooks-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

        status_data = json.loads(run_cli("guard", "status", "--json", *root)[1])
        self.assertTrue(status_data["hooks"]["agy"])
        self.assertNotIn("agy", status_data["updates_needed"])

        # Re-running install is a no-op; removing sk8r-cost flags updates_needed.
        self.assertEqual(run_cli("guard", "install", "agy", "--yes")[0], 0)
        del updated["sk8r-cost"]
        path.write_text(json.dumps(updated), encoding="utf-8")
        self.assertIn("agy", json.loads(run_cli("guard", "status", "--json", *root)[1])["updates_needed"])
        self.assertEqual(run_cli("guard", "install", "agy", "--yes")[0], 0)

        # Uninstall removes only sk8r keys and preserves user-hook.
        self.assertEqual(self.terminal("uninstall", "agy", answer="y")[0], 0)
        self.assertEqual(json.loads(path.read_bytes()), other)

    def test_agy_rejects_nonfinite_numbers_before_backup_and_rotates_same_second_backups(self):
        path = guard_command.settings_path("agy")
        path.parent.mkdir(parents=True, exist_ok=True)
        original = b'{"other": {"limit": 1e400}}\n'
        path.write_bytes(original)
        code, _, err = run_cli("guard", "install", "agy", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("non-finite", err)
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((context_cache.state_directory() / "agy-backups").exists())

        fixed = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
        with mock.patch.object(guard_command, "datetime") as fake_dt:
            fake_dt.now.return_value = fixed
            for index in range(4):
                guard_command._backup_agy(f'{{"v": {index}}}\n'.encode())
        folder = context_cache.state_directory() / "agy-backups"
        remaining = {item.name: item.read_text(encoding="utf-8") for item in folder.iterdir()}
        self.assertEqual(
            remaining,
            {
                "hooks-20261216-120000-1.json": '{"v": 1}\n',
                "hooks-20261216-120000-2.json": '{"v": 2}\n',
                "hooks-20261216-120000-3.json": '{"v": 3}\n',
            },
        )

    def test_agy_install_and_uninstall_preserve_utf8_bom_and_other_keys(self):
        path = guard_command.settings_path("agy")
        path.parent.mkdir(parents=True, exist_ok=True)
        other = {"user-hook": {"PreToolUse": [{"matcher": "run_command", "hooks": [{"command": "echo hi"}]}]}}
        path.write_bytes(b"\xef\xbb\xbf" + (json.dumps(other, indent=2) + "\n").encode("utf-8"))

        self.assertEqual(run_cli("guard", "install", "agy", "--yes")[0], 0)
        installed_raw = path.read_bytes()
        self.assertTrue(installed_raw.startswith(b"\xef\xbb\xbf"))
        installed = json.loads(installed_raw.decode("utf-8-sig"))
        self.assertEqual(installed["user-hook"], other["user-hook"])
        self.assertEqual(installed["sk8r-guard"], guard_command._agy_guard_spec())
        self.assertEqual(installed["sk8r-cost"], guard_command._agy_cost_spec())

        self.assertEqual(self.terminal("uninstall", "agy", answer="y")[0], 0)
        uninstalled_raw = path.read_bytes()
        self.assertTrue(uninstalled_raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(json.loads(uninstalled_raw.decode("utf-8-sig")), other)

    def test_obsolete_commands_accept_old_arguments_and_allow_explains_without_writing(self):
        for args in (
            ("approve", "--project", str(self.root)),
            ("forget", "--project", str(self.root)),
            ("check", "--agent", "old", "--project", str(self.root), "AGENTS.md"),
        ):
            code, out, err = run_cli("guard", *args)
            self.assertEqual(code, 0, err)
            self.assertIn("no longer needed", out)
        code, out, err = run_cli("guard", "check", "--agent", "x", "--json")
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["allowed"])
        self.assertEqual(
            run_cli("guard", "allow", "rules")[1],
            "Now try the change again: the guard lets this chat change rules.\n"
            "If it is still stopped, run this command once more with nothing else in the same call.\n",
        )
        self.assertFalse(guard.store_path().exists())
        self.assertFalse(context_cache.state_directory().exists())

    def test_install_updates_old_claude_group_in_place_and_leaves_codex_bytes(self):
        claude = guard_command.settings_path("claude")
        claude.parent.mkdir(parents=True)
        groups = guard_command.hook_groups("claude")
        groups["PreToolUse"]["hooks"][0]["onFailure"] = "block"
        other = {"matcher": "Edit", "hooks": [{"command": "a different hook"}]}
        settings = {
            "keep": True,
            "hooks": {"PreToolUse": [other, groups["PreToolUse"]], "PostToolUse": [groups["PostToolUse"]]},
        }
        claude.write_text(json.dumps(settings), encoding="utf-8")
        root = ("--project", str(self.root))
        code, out, err = run_cli("guard", "status", "--json", *root)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["updates_needed"], ["claude"])
        self.assertIn("install claude", run_cli("guard", "status", *root)[1])
        self.assertEqual(run_cli("guard", "install", "claude", "--dry-run")[0], 0)
        self.assertEqual(json.loads(claude.read_bytes()), settings)
        self.assertEqual(run_cli("guard", "install", "claude", "--yes")[0], 0)
        del groups["PreToolUse"]["hooks"][0]["onFailure"]
        for event, group in guard_command.cost_hook_groups("claude").items():
            settings["hooks"].setdefault(event, []).append(group)
        self.assertEqual(json.loads(claude.read_bytes()), settings)
        self.assertEqual(json.loads(run_cli("guard", "status", "--json", *root)[1])["updates_needed"], [])
        self.assertEqual(self.terminal("uninstall", "claude", answer="n")[0], 1)
        self.assertEqual(self.terminal("uninstall", "claude", answer="y")[0], 0)
        self.assertEqual(json.loads(claude.read_bytes()), {"keep": True, "hooks": {"PreToolUse": [other]}})

        codex = guard_command.settings_path("codex")
        codex.parent.mkdir(parents=True)
        old_codex = (
            b'{"hooks":{"PreToolUse":[{"matcher":"^(Bash|apply_patch)$","hooks":'
            b'[{"type":"command","timeout":30,"command":"sk8r-guard-hook codex"}]}],'
            b'"PostToolUse":[{"matcher":"^Bash$","hooks":'
            b'[{"type":"command","timeout":30,"command":"sk8r-guard-hook codex"}]}]}}\r\n'
        )
        codex.write_bytes(old_codex)
        self.assertEqual(run_cli("guard", "install", "codex", "--dry-run")[0], 0)
        self.assertEqual(codex.read_bytes(), old_codex)
        self.assertEqual(run_cli("guard", "install", "codex", "--yes")[0], 0)
        updated = codex.read_bytes()
        hooks = json.loads(updated)["hooks"]
        for event, group in guard_command.hook_groups("codex").items():
            self.assertIn(group, hooks[event])
        for event, group in guard_command.cost_hook_groups("codex").items():
            self.assertIn(group, hooks[event])
        self.assertEqual(run_cli("guard", "install", "codex", "--yes")[0], 0)
        self.assertEqual(codex.read_bytes(), updated)
