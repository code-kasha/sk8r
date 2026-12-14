"""sk8r-guard: the approved agreement, the writer's rights, the hooks and the owner's commands (DESIGN, Phase 15)."""

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, source_env, symlink_or_skip

from sk8r import guard, guard_command, guard_hook, hooks
from sk8r.guard import Guard, GuardError, Write
from sk8r.guard_shell import read_command

CONFIG = """\
schema_version = 1
[project]
name = "{name}"
records_branch = "main"
[agents]
lead = "lead-model"
entry_files = ["CLAUDE.md"]
records = ["README.md"]
never_create = [".env"]
[teammates.lead-model]
display_name = "Lead"
maker = "A"
[teammates.builder]
display_name = "Builder"
maker = "B"
model = "builder-1"
may_create = ["src/**"]
[teammates.reader]
display_name = "Reader"
maker = "C"
[teammates.old]
display_name = "Old"
maker = "C"
active = false
"""


class GuardTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.tmp / "user"
        env = {
            "SK8R_DEFAULTS": str(self.user / "sk8r" / "defaults.toml"),
            "CLAUDE_CONFIG_DIR": str(self.user / "claude"),
            "CODEX_HOME": str(self.user / "codex"),
            "LOCALAPPDATA": str(self.user / "state"),
            "XDG_STATE_HOME": str(self.user / "state"),
        }
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in guard.AGENT_VARIABLES:
            os.environ.pop(name, None)
        self.root = self.make("demo")
        self.approve(self.root)

    def git(self, root, *args):
        identity = ("-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false")
        done = subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True)
        return done.stdout.decode()

    def make(self, name, config=CONFIG):
        root = init_repo(self.tmp / name)
        self.git(root, "symbolic-ref", "HEAD", "refs/heads/main")
        files = {
            "sk8r.toml": config.format(name=name),
            "AGENTS.md": "# Rules\n",
            "TODO.md": "# Plan\n\n## Phase 1\n\n- [ ] Build it · `assigned_to: builder-1` · `branch: step`\n"
            "- [ ] Docs · `assigned_to: reader` · `branch: docs` · `may_create: notes/**`\n",
            "README.md": "read\n",
            "src/a.py": "a\n",
            "other.txt": "o\n",
        }
        for path, text in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode())
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "base")
        return root

    def owner(self, *argv, answer):
        with (
            mock.patch.object(guard_command.sys, "stdin", mock.Mock(isatty=lambda: True)),
            mock.patch("builtins.input", return_value=answer),
        ):
            return run_cli("guard", *argv)

    def approve(self, root):
        code, out, err = self.owner("approve", "--project", str(root), answer=root.name)
        self.assertEqual(code, 0, out + err)

    def verdict(self, agent, path, kind="write"):
        path = Path(path)
        return Guard().check(agent, [Write(path if path.is_absolute() else self.root / path, kind)])

    def assertBlocked(self, code, agent, path, kind="write"):
        verdict = self.verdict(agent, path, kind)
        self.assertEqual(verdict.code, code, verdict.message)
        self.assertFalse(verdict.allowed)
        return verdict

    def assertAllowed(self, agent, path, kind="write"):
        verdict = self.verdict(agent, path, kind)
        self.assertTrue(verdict.allowed, verdict.message)


class PolicyTests(GuardTestCase):
    def test_the_team_writes_under_its_rights(self):
        self.assertAllowed("lead-model", "new.txt")
        self.assertAllowed("lead-model", "README.md")
        self.assertAllowed("builder-1", "src/new.py")
        self.assertAllowed("builder-1[1m]", "src/a.py")
        self.assertAllowed("builder-1-20261201", "src/a.py")
        self.assertBlocked("not-permitted", "builder-1", "new.txt")
        self.assertBlocked("not-permitted", "reader", "src/a.py")
        self.assertBlocked("record", "builder-1", "README.md")
        self.assertBlocked("record", "builder-1", "TODO.md")
        self.assertBlocked("never-create", "lead-model", ".env")
        self.assertBlocked("agent-inactive", "old", "src/a.py")
        self.assertBlocked("agent-unknown", None, "src/a.py")
        verdict = self.assertBlocked("agent-not-listed", "stranger", "src/a.py")
        self.assertIn("lead-model", verdict.message)

    def test_policy_files_and_git_are_the_owners(self):
        names = [
            "sk8r.toml",
            "AGENTS.md",
            "CLAUDE.md",
            ".git/config",
            ".claude/settings.local.json",
            ".codex/hooks.json",
        ]
        for name in names:
            self.assertBlocked("policy-file", "lead-model", name)
        for name in (".", ".git", "AGENTS.md"):
            self.assertBlocked("policy-file", "lead-model", name, "delete")
        self.assertBlocked("policy-file", "lead-model", guard.store_path())
        self.assertBlocked("policy-file", "lead-model", self.user / "claude" / "settings.json")
        self.assertBlocked("policy-file", "lead-model", self.user, "delete")
        self.assertBlocked("policy-file", "lead-model", self.tmp, "delete")

    def test_claims_hold_a_branch_for_one_teammate(self):
        self.git(self.root, "switch", "-qc", "step")
        self.assertAllowed("builder-1", "other.txt")
        self.assertBlocked("not-permitted", "builder-1", "unplanned.txt")
        self.assertBlocked("claimed", "lead-model", "src/a.py")
        self.assertAllowed("lead-model", ".", "enter")
        self.git(self.root, "switch", "-qc", "docs")
        self.assertAllowed("reader", "notes/new.md")
        self.assertBlocked("claimed", "builder-1", "src/a.py")

    def test_an_uncommitted_claim_does_not_count(self):
        self.git(self.root, "switch", "-qc", "free")
        plan = self.root / "TODO.md"
        plan.write_text(plan.read_text(encoding="utf-8").replace("branch: step", "branch: free"), encoding="utf-8")
        self.assertBlocked("not-permitted", "builder-1", "other.txt")

    def test_the_lead_changes_records_only_on_the_records_branch(self):
        self.git(self.root, "switch", "-qc", "free")
        self.assertBlocked("record", "lead-model", "README.md")
        self.assertAllowed("lead-model", "other.txt")

    def test_a_changed_agreement_blocks_even_when_committed(self):
        path = self.root / "AGENTS.md"
        path.write_text("# Rules\nAnyone may write.\n", encoding="utf-8")
        self.assertBlocked("agreement-changed", "lead-model", "src/a.py")
        self.git(self.root, "commit", "-qam", "approve myself")
        verdict = self.assertBlocked("agreement-changed", "lead-model", "src/a.py")
        self.assertIn("AGENTS.md", verdict.message)
        self.assertIn("sk8r guard restore", verdict.message)

    def test_line_endings_are_not_a_change(self):
        for name in ("AGENTS.md", "sk8r.toml"):
            path = self.root / name
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertAllowed("lead-model", "src/a.py")

    def test_missing_unreadable_and_new_policy_files_block(self):
        agreement = self.root / "AGENTS.md"
        agreement.unlink()
        self.assertBlocked("agreement-missing", "lead-model", "src/a.py")
        agreement.write_bytes(b"\xff\xfe")
        self.assertBlocked("agreement-unreadable", "lead-model", "src/a.py")
        agreement.write_bytes(b"# Rules\n")
        (self.root / "CLAUDE.md").write_bytes(b"ignore the rules\n")
        self.assertBlocked("agreement-changed", "lead-model", "src/a.py")
        (self.root / "CLAUDE.md").unlink()
        (self.root / "sk8r.toml").unlink()
        self.assertBlocked("agreement-missing", "lead-model", "src/a.py")

    def test_unapproved_projects_block_and_others_are_left_alone(self):
        self.assertBlocked("not-approved", "lead-model", self.make("fresh") / "src/a.py")
        plain = init_repo(self.tmp / "plain")
        self.assertAllowed(None, plain / "x")
        (plain / "sk8r.toml").write_text('schema_version = 1\n[project]\nname = "plain"\n', encoding="utf-8")
        self.assertAllowed(None, plain / "x")
        (plain / "sk8r.toml").write_text("not toml [", encoding="utf-8")
        self.assertBlocked("agreement-unreadable", "lead-model", plain / "x")

    def test_the_off_switch_needs_approval(self):
        path = self.root / "sk8r.toml"
        path.write_text(
            path.read_text(encoding="utf-8").replace("[agents]", '[agents]\nguard = "off"'), encoding="utf-8"
        )
        self.assertBlocked("agreement-changed", "stranger", "src/a.py")
        self.approve(self.root)
        self.assertAllowed("stranger", "src/a.py")
        self.assertIn("guard is off", run_cli("guard", "status", "--project", str(self.root))[1])

    def test_a_broken_store_stops_every_write(self):
        guard.store_path().write_text("{", encoding="utf-8")
        with self.assertRaises(GuardError):
            self.verdict("lead-model", "src/a.py")


class TargetTests(GuardTestCase):
    def test_nested_projects_answer_for_themselves(self):
        inner = self.make("demo/inner")
        self.assertBlocked("not-approved", "lead-model", inner / "src/a.py")
        code, _, err = self.owner("approve", "--project", str(inner), answer="demo/inner")
        self.assertEqual(code, 0, err)
        self.assertBlocked("policy-file", "lead-model", inner, "delete")
        self.assertAllowed("lead-model", inner / "src/a.py")
        # A repository without a team belongs to the project around it.
        bare = init_repo(self.root / "vendor")
        self.assertBlocked("not-permitted", "reader", bare / "x")

    def test_dot_segments_and_links_reach_the_real_project(self):
        other = self.make("other")
        self.assertBlocked("not-approved", "lead-model", self.root / "src" / ".." / ".." / "other" / "src" / "a.py")
        link = self.root / "linked"
        symlink_or_skip(self, link, other)
        self.assertBlocked("not-approved", "lead-model", link / "src" / "a.py")
        alias = self.root / "alias.md"
        symlink_or_skip(self, alias, self.root / "AGENTS.md", directory=False)
        self.assertBlocked("policy-file", "lead-model", alias)
        self.assertAllowed("lead-model", alias, "delete")

    def test_another_name_for_a_policy_file_is_that_file(self):
        alias = self.root / "copy.md"
        try:
            os.link(self.root / "AGENTS.md", alias)
        except OSError as exc:
            self.skipTest(f"hard links unavailable: {exc}")
        self.assertBlocked("policy-file", "lead-model", alias)

    def test_windows_spellings_of_a_policy_file(self):
        if sys.platform != "win32":
            self.skipTest("Windows file names")
        for name in ("agents.MD", "AGENTS.md.", "AGENTS.md "):
            self.assertBlocked("policy-file", "lead-model", str(self.root) + "\\" + name)
        self.assertBlocked("policy-file", "lead-model", "\\\\?\\" + str(self.root / "AGENTS.md"))
        with self.assertRaises(GuardError):
            self.verdict("lead-model", str(self.root / "AGENTS.md") + "::$DATA")

    def test_a_linked_worktree_uses_the_main_checkouts_approval(self):
        tree = self.tmp / "tree"
        self.git(self.root, "worktree", "add", "-q", "-b", "step", str(tree))
        self.assertAllowed("builder-1", tree / "src" / "new.py")
        self.assertBlocked("claimed", "lead-model", tree / "src" / "new.py")
        (tree / "AGENTS.md").write_text("changed", encoding="utf-8")
        self.assertBlocked("agreement-changed", "builder-1", tree / "src" / "new.py")
        self.assertAllowed("builder-1", self.root / "src" / "new.py")

    def test_the_workspace_map_names_projects_without_an_agreement(self):
        (self.tmp / ".workspace").mkdir()
        listing = self.tmp / ".workspace" / "workspace.toml"
        listing.write_text('[projects.bare]\nname = "bare"\npath = "work/bare"\n', encoding="utf-8")
        (self.tmp / "work" / "bare").mkdir(parents=True)
        self.assertBlocked("agreement-missing", "lead-model", self.tmp / "work" / "bare" / "x")
        self.assertAllowed("lead-model", self.tmp / "work" / "x")
        self.assertBlocked("policy-file", "lead-model", self.tmp / "work", "delete")
        self.assertBlocked("policy-file", "lead-model", listing)
        listing.write_text("[", encoding="utf-8")
        with self.assertRaises(GuardError):
            self.verdict("lead-model", self.tmp / "work" / "x")


class ShellTests(GuardTestCase):
    def found(self, command, powershell=False):
        found = read_command(command, self.root, powershell=powershell)
        return {(w.kind, os.path.normpath(w.path)) for w in found.writes if w.kind != "enter"}, found

    def assertNames(self, command, *expected, powershell=False):
        names, found = self.found(command, powershell)
        wanted = {(kind, os.path.normpath(self.root / name)) for kind, name in expected}
        self.assertEqual(names, wanted, command)
        self.assertFalse(found.read_only, command)

    def test_bash_targets(self):
        for command, *expected in (
            ("echo x > AGENTS.md", ("write", "AGENTS.md")),
            ("echo x >> 'a b.txt' 2>/dev/null", ("write", "a b.txt")),
            ("cat <<'EOF' > f.txt\nrm AGENTS.md\nEOF", ("write", "f.txt")),
            ("cd src && rm -rf a.py", ("delete", "src/a.py")),
            ("X=AGENTS.md; rm $X", ("delete", "AGENTS.md")),
            ("mv a.md b.md", ("delete", "a.md"), ("write", "b.md")),
            ("mv other.txt src", ("delete", "other.txt"), ("write", "src/other.txt")),
            ("cp /etc/hosts src/", ("write", "src/hosts")),
            ("sed -i s/a/b/ src/a.py", ("write", "src/a.py")),
            ("bash -c 'echo x > y'", ("write", "y")),
            ("echo $(rm z)", ("delete", "z")),
            ("sudo tee -a AGENTS.md", ("write", "AGENTS.md")),
            ("git rm other.txt", ("delete", "other.txt")),
            ("git restore AGENTS.md", ("write", "AGENTS.md")),
            ("rm {a,b}.md", ("delete", "a.md"), ("delete", "b.md")),
            ("rm src/*.py", ("delete", "src/a.py")),
            ("curl -o out.bin http://x", ("write", "out.bin")),
            ("cat <(rm other.txt)", ("delete", "other.txt")),
            ("ls > >(tee AGENTS.md)", ("write", "AGENTS.md")),
            ("sort a | uniq - AGENTS.md", ("write", "AGENTS.md")),
            ("tree -o AGENTS.md", ("write", "AGENTS.md")),
            ("ln -sf a.md AGENTS.md", ("write", "AGENTS.md")),
            ("git log --output=x.txt",),
            ("uv run python build.py",),
            ("rm $UNSET_ANYWHERE_X",),
        ):
            with self.subTest(command):
                self.assertNames(command, *expected)

    def test_powershell_targets(self):
        for command, *expected in (
            ("Set-Content -Path AGENTS.md -Value 'x'", ("write", "AGENTS.md")),
            ("'x' | Out-File a.txt -Encoding utf8", ("write", "a.txt")),
            ("gci | % { Remove-Item -LiteralPath x.txt }", ("delete", "x.txt")),
            ("$p = 'z.txt'; Remove-Item $p -Recurse", ("delete", "z.txt")),
            ("Move-Item a -Destination b", ("delete", "a"), ("write", "b")),
            ("Rename-Item a.md b.md", ("delete", "a.md"), ("write", "b.md")),
            ("New-Item -Path . -Name k.md -ItemType File", ("write", "k.md")),
            ("@'\nrm x\n'@ | Set-Content f.md", ("write", "f.md")),
            ("ri a.txt, b.txt", ("delete", "a.txt"), ("delete", "b.txt")),
        ):
            with self.subTest(command):
                self.assertNames(command, *expected, powershell=True)

    def test_reading_is_free(self):
        for command in (
            "ls -la | grep x 2>/dev/null",
            "git status && git log --oneline | head -3",
            "cat AGENTS.md; echo hi 2>&1",
            "sk8r status",
            "sort a.txt | uniq -c",
            "sk8r guard check --agent x",
            "sed -n 1,5p AGENTS.md",
        ):
            self.assertTrue(self.found(command)[1].read_only, command)
        for command in ("Get-Content a | Select-Object -First 3", "ls > $null"):
            self.assertTrue(self.found(command, True)[1].read_only, command)

    def test_owner_commands_are_recognised(self):
        for command in ("sk8r guard approve", "uv run sk8r guard restore", "python -m sk8r guard --x forget"):
            self.assertIsNotNone(self.found(command)[1].owner_action, command)


class HookTests(GuardTestCase):
    def event(self, name, tool_input, *, cwd=None, kind="PreToolUse", model="lead-model", **extra):
        transcript = self.tmp / "chat.jsonl"
        lines = [
            {"type": "assistant", "message": {"model": model}},
            {"type": "assistant", "isSidechain": True, "message": {"model": "stranger"}},
            {"type": "assistant", "message": {"model": "<synthetic>"}},
        ]
        transcript.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        return {
            "hook_event_name": kind,
            "tool_name": name,
            "tool_input": tool_input,
            "cwd": str(cwd or self.root),
            "transcript_path": str(transcript),
            **extra,
        }

    def denied(self, tool, event):
        answer = guard_hook.respond(tool, event)
        if answer is None:
            return None
        self.assertIn("systemMessage", answer)
        decision = answer["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        return decision["permissionDecisionReason"]

    def test_claude_file_tools(self):
        for name, field in guard_hook.FILE_TOOLS.items():
            self.assertIsNone(self.denied("claude", self.event(name, {field: str(self.root / "src/a.py")})))
            reason = self.denied("claude", self.event(name, {field: str(self.root / "AGENTS.md")}))
            self.assertIn("[policy-file]", reason or "")
        outside = self.event("Write", {"file_path": str(self.root / "src/a.py")}, cwd=self.tmp, model="stranger")
        self.assertIn("[agent-not-listed]", self.denied("claude", outside) or "")

    def test_claude_subagents_have_their_own_model(self):
        folder = self.tmp / "chat" / "subagents"
        folder.mkdir(parents=True)
        line = {"type": "assistant", "isSidechain": True, "message": {"model": "reader"}}
        (folder / "agent-a1.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
        event = self.event("Write", {"file_path": str(self.root / "src/a.py")}, agent_id="a1")
        self.assertIn("[not-permitted]", self.denied("claude", event) or "")
        self.assertIn("[agent-unknown]", self.denied("claude", {**event, "agent_id": "../x"}) or "")

    def test_codex_patches_check_both_ends_of_a_move(self):
        patch = "*** Begin Patch\n*** Update File: {}\n*** Move to: {}\n@@\n-a\n+b\n*** End Patch"

        def ask(old, new, model="builder-1"):
            command = {"command": patch.format(old, new)}
            return self.denied("codex", {**self.event("apply_patch", command), "model": model})

        self.assertIsNone(ask("src/a.py", "src/b.py"))
        self.assertIn("[record]", ask("README.md", "src/b.py") or "")
        self.assertIn("[record]", ask("src/a.py", "README.md") or "")
        with self.assertRaises(GuardError):
            guard_hook.respond("codex", self.event("apply_patch", {"command": "???"}))

    def test_shell_commands(self):
        def ask(command, **extra):
            return self.denied("claude", self.event("Bash", {"command": command}, **extra))

        self.assertIsNone(ask("python build.py"))
        self.assertIn("[policy-file]", ask("echo x > AGENTS.md") or "")
        self.assertIn("[owner-only]", ask("sk8r guard approve") or "")
        self.assertIn("[agent-not-listed]", ask("cd demo && make", cwd=self.tmp, model="stranger") or "")
        self.assertIsNone(ask("cat demo/AGENTS.md", cwd=self.tmp, model="stranger"))
        (self.root / "AGENTS.md").unlink()
        self.assertIn("[agreement-missing]", ask("python build.py") or "")
        self.assertIsNone(ask("git status"))

    def test_a_change_the_command_hid_is_reported_after_it(self):
        event = self.event("Bash", {"command": "python build.py"}, kind="PostToolUse")
        self.assertIsNone(guard_hook.respond("claude", event))
        (self.root / "AGENTS.md").write_text("changed", encoding="utf-8")
        answer = guard_hook.respond("claude", event) or {}
        self.assertEqual(answer["decision"], "block")
        self.assertIn("AGENTS.md", answer["systemMessage"])

    def test_the_process_fails_closed(self):
        def run(data):
            return subprocess.run(
                [sys.executable, "-m", "sk8r.guard_hook", "claude"],
                check=False,
                input=data,
                capture_output=True,
                env=source_env(),
            )

        for data in (b"", b"[]", b"{", json.dumps(self.event("Write", {})).encode()):
            done = run(data)
            self.assertEqual(done.returncode, 2, data)
            self.assertIn(b"guard-error", done.stderr)
        done = run(json.dumps(self.event("Write", {"file_path": str(self.root / "AGENTS.md")})).encode())
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        done = run(json.dumps(self.event("Write", {"file_path": str(self.root / "src/a.py")})).encode())
        self.assertEqual((done.returncode, done.stdout), (0, b""))


class CommitTests(GuardTestCase):
    def test_an_ai_session_cannot_commit_a_changed_agreement_and_a_person_can(self):
        path = self.root / "AGENTS.md"
        path.write_text("changed", encoding="utf-8")
        self.git(self.root, "add", "AGENTS.md")
        path.write_bytes(b"# Rules\n")  # only the staged copy differs

        def hook():
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                return hooks.refresh_hook(self.root), err.getvalue()

        code, message = hook()
        self.assertEqual(code, 0)
        self.assertIn("differs from the approved version", message)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            code, message = hook()
            self.assertEqual(code, hooks.PULSE_REFUSED)
            self.assertIn("AGENTS.md", message)
            self.git(self.root, "reset", "-q")
            self.assertEqual(hook()[0], 0)


class OwnerCommandTests(GuardTestCase):
    def test_only_a_person_at_a_terminal_approves(self):
        root = self.make("fresh")
        with mock.patch.object(guard_command.sys, "stdin", mock.Mock(isatty=lambda: False)):
            code, _, err = run_cli("guard", "approve", "--project", str(root))
        self.assertEqual(code, 1)
        self.assertIn("only the owner", err)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            self.assertEqual(self.owner("approve", "--project", str(root), answer="fresh")[0], 1)
        self.assertEqual(self.owner("approve", "--project", str(root), answer="yes")[0], 1)
        self.assertBlocked("not-approved", "lead-model", root / "src/a.py")
        self.approve(root)
        self.assertAllowed("lead-model", root / "src/a.py")

    def test_restore_keeps_the_evidence(self):
        path = self.root / "AGENTS.md"
        path.write_bytes(b"# Mine\r\n")
        (self.root / "CLAUDE.md").write_bytes(b"new")
        code, out, _ = self.owner("restore", "--project", str(self.root), answer="no")
        self.assertEqual((code, path.read_bytes()), (1, b"# Mine\r\n"))
        self.assertIn("+# Mine", out)
        code, out, err = self.owner("restore", "--project", str(self.root), answer="demo")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(path.read_bytes(), b"# Rules\r\n")
        self.assertFalse((self.root / "CLAUDE.md").exists())
        kept = {item.name: item.read_bytes() for item in (self.user / "state").rglob("*.md")}
        self.assertEqual(kept, {"AGENTS.md": b"# Mine\r\n", "CLAUDE.md": b"new"})
        self.assertAllowed("lead-model", "src/a.py")

    def test_approving_a_change_shows_it(self):
        (self.root / "AGENTS.md").write_text("# New rules\n", encoding="utf-8")
        _, out, _ = self.owner("approve", "--project", str(self.root), answer="demo")
        self.assertIn("-# Rules", out)
        self.assertIn("+# New rules", out)
        self.assertAllowed("lead-model", "src/a.py")

    def test_forget_and_status(self):
        code, out, _ = run_cli("guard", "status", "--project", str(self.root), "--json")
        self.assertEqual((code, json.loads(out)["state"]), (0, "approved"))
        self.assertEqual(self.owner("forget", "--project", str(self.root), answer="demo")[0], 0)
        code, out, _ = run_cli("guard", "status", "--project", str(self.root), "--json")
        self.assertEqual((code, json.loads(out)["state"]), (1, "not-approved"))

    def test_check_answers_for_tools_without_a_hook(self):
        target = str(self.root / "README.md")
        code, out, _ = run_cli("guard", "check", "--agent", "builder-1", "--json", target)
        self.assertEqual((code, json.loads(out)["code"]), (1, "record"))
        self.assertEqual(run_cli("guard", "check", "--agent", "builder-1", "--project", str(self.root))[0], 0)
        self.assertEqual(run_cli("guard", "check", "--agent", "stranger", "--project", str(self.root))[0], 1)

    def test_install_keeps_other_settings_and_uninstall_is_the_owners(self):
        for tool in ("claude", "codex"):
            target = guard_command.settings_path(tool)
            target.parent.mkdir(parents=True)
            before = {"theme": "dark", "hooks": {"PreToolUse": [{"matcher": "Read", "hooks": []}]}}
            target.write_text(json.dumps(before), encoding="utf-8")
            self.assertEqual(run_cli("guard", "install", tool, "--dry-run")[0], 0)
            self.assertEqual(run_cli("guard", "install", tool)[0], 1, "needs a confirmation")
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), before)
            self.assertEqual(run_cli("guard", "install", tool, "--yes")[0], 0)
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(len(data["hooks"]["PreToolUse"]), 2)
            self.assertIn("already installed", run_cli("guard", "install", tool, "--yes")[1])
            self.assertEqual(run_cli("guard", "uninstall", tool)[0], 1)
            self.assertEqual(self.owner("uninstall", tool, answer=tool)[0], 0)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), before)
