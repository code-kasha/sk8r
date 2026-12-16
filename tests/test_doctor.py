import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from support import SAMPLE_CONFIG, TempDirTestCase, init_repo, run_cli, write_config

from sk8r import context_install
from sk8r.config import load_config
from sk8r.doctor import Finding, Fix, Report, diagnose, path_program_available, profile_findings, repository
from sk8r.requirements import uwsgi_requirements


class DoctorTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo with spaces é")
        write_config(self.root, SAMPLE_CONFIG)

    def test_only_version_process_and_no_writes(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with mock.patch(
            "sk8r.doctor.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "git version 2.53.0", "")
        ) as run:
            report = diagnose(self.root)
        self.assertFalse(report.ready)
        self.assertEqual(len(run.call_args_list), 2)
        self.assertEqual(run.call_args_list[0].args[0][1:], ["-c", "core.fsmonitor=false", "--version"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertIn("repository-no-commit", [f.code for f in report.findings])

    def test_parent_claude_file_can_hide_project_agents(self):
        (self.root / "AGENTS.md").write_bytes(b"Project rules.\n")
        code = "claude-parent-entry"
        self.assertNotIn(code, {finding.code for finding in diagnose(self.root).findings})

        parent = self.tmp / "CLAUDE.md"
        original = b"Workspace rules.\n"
        parent.write_bytes(original)
        (warning,) = (finding for finding in diagnose(self.root).findings if finding.code == code)
        self.assertEqual(warning.level, "warn")
        self.assertIn(str(parent), warning.message)
        self.assertIn("@AGENTS.md", warning.fix.text)
        self.assertEqual(parent.read_bytes(), original)

        (self.root / "CLAUDE.md").write_bytes(b"@AGENTS.md\n")
        self.assertNotIn(code, {finding.code for finding in diagnose(self.root).findings})

    def test_chat_length_hook_findings_are_read_only(self):
        target = self.root / ".claude" / "settings.local.json"
        self.assertFalse(target.parent.exists())
        current = context_install._group("claude", "SessionStart")
        for matcher, code, level in (
            (None, "context-hook-missing", "info"),
            ("^startup$", "context-hook-outdated", "warn"),
            (current["matcher"], "context-hook-ready", "ok"),
        ):
            with self.subTest(code=code):
                before = None
                if matcher:
                    target.parent.mkdir(exist_ok=True)
                    hooks = {
                        "UserPromptSubmit": [context_install._group("claude")],
                        "SessionStart": [{**current, "matcher": matcher}],
                    }
                    before = json.dumps({"hooks": hooks}).encode()
                    target.write_bytes(before)
                report = diagnose(self.root)
                (finding,) = [item for item in report.findings if item.subject == "Claude Code"]
                self.assertEqual((finding.code, finding.level), (code, level))
                output = report.describe(summary=True)
                self.assertIn(f"{level} [{code}]", output)
                if level in ("info", "warn"):
                    self.assertIn("sk8r context install claude --dry-run", output)
                self.assertEqual(target.read_bytes() if target.exists() else None, before)
        target.write_bytes(b"{")
        (finding,) = [item for item in diagnose(self.root).findings if item.subject == "Claude Code"]
        self.assertEqual((finding.code, finding.level), ("context-hook-unverified", "warn"))
        self.assertEqual(target.read_bytes(), b"{")

    def test_json_and_invalid_config(self):
        write_config(self.root, "bad = true")
        code, out, err = run_cli("doctor", "--json", "--project", str(self.root))
        self.assertEqual((code, err), (1, ""))
        data = json.loads(out)
        self.assertEqual(data["doctor_version"], 1)
        finding = next(f for f in data["findings"] if f["code"] == "config-invalid")
        self.assertEqual(set(finding), {"code", "level", "subject", "message", "fix"})
        self.assertTrue(finding["fix"]["text"])
        passing = next(f for f in data["findings"] if f["code"] == "python-ready")
        self.assertEqual(passing["fix"], {"text": "Use Python 3.11 or later.", "command": None, "dir": None})

    def test_uwsgi_scan_follows_only_local_unconditional_requirements(self):
        (self.tmp / "outside.txt").write_text("uwsgi\n", encoding="utf-8")
        selected = self.root / "requirements.txt"
        selected.write_text(
            '--requirement="local settings.txt"\n-r ../outside.txt\n-r https://example.invalid/requirements.txt\n',
            encoding="utf-8",
        )
        local = self.root / "local settings.txt"
        local.write_text(
            '-r requirements.txt\n# uwsgi\nuwsgi-extra\nuwsgi; sys_platform != "win32"\n', encoding="utf-8"
        )
        commands = (("python", "-m", "pip", "install", "--requirement=requirements.txt"),)
        self.assertEqual(uwsgi_requirements(self.root, self.root, commands), [])
        local.write_text("uWSGI==2.0.31  # deployment\n", encoding="utf-8")
        matches = uwsgi_requirements(self.root, self.root, commands)
        self.assertEqual(
            [(name, file.as_posix()) for name, file in matches], [("requirements.txt", "local settings.txt")]
        )

    def test_selected_variant_and_missing_program(self):
        config = load_config(self.root)
        with mock.patch("sk8r.doctor.which", return_value=None):
            findings = profile_findings(config, "web")
        self.assertEqual([f.code for f in findings], ["program-missing"])
        self.assertEqual(findings[0].subject, "profile:web")

    def test_relative_program_and_escape(self):
        text = (
            'schema_version = 1\n[project]\nname="p"\n[run.dev]\n[[run.dev.tabs]]\ntitle="app"\ncommands=[["./tool"]]\n'
        )
        write_config(self.root, text)
        tool = self.root / "tool"
        tool.write_text("unused", encoding="utf-8")
        tool.chmod(0o755)
        self.assertEqual(profile_findings(load_config(self.root), "dev")[0].code, "profile-ready")
        write_config(self.root, text.replace("./tool", "../tool"))
        self.assertEqual(profile_findings(load_config(self.root), "dev")[0].code, "program-missing")

    def test_windows_path_extensions_and_containment(self):
        candidate = self.root / "Scripts" / "python"
        candidate.parent.mkdir()
        tool = candidate.with_suffix(".EXE")
        tool.write_bytes(b"unused")
        tool.chmod(0o755)
        self.assertTrue(path_program_available(self.root, candidate, "win32", None))
        self.assertTrue(path_program_available(self.root, candidate, "win32", ".OTHER;.EXE"))
        self.assertFalse(path_program_available(self.root, candidate, "win32", ".OTHER"))
        self.assertFalse(path_program_available(self.root, candidate, "linux", ".EXE"))
        self.assertFalse(path_program_available(candidate.parent, self.root / "../outside", "win32", None))
        outside = self.tmp / "outside.EXE"
        outside.write_bytes(b"unused")
        outside.chmod(0o755)
        self.assertFalse(path_program_available(self.root, self.root / "../outside", "win32", None))

    @unittest.skipUnless(sys.platform == "win32", "Windows executable resolution")
    def test_windows_relative_python_exe_profile_and_run(self):
        tool = self.root / ".venv" / "Scripts" / "python.exe"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(b"unused; never executed")
        write_config(
            self.root,
            'schema_version=1\n[project]\nname="p"\n[run.dev]\n[[run.dev.tabs]]\ntitle="python"'
            '\ncommands=[[".venv/Scripts/python", "-V"]]\n',
        )
        with mock.patch.dict("os.environ", {"PATHEXT": ".COM;.EXE;.BAT;.CMD"}):
            self.assertEqual(profile_findings(load_config(self.root), "dev")[0].code, "profile-ready")
            with mock.patch("sk8r.launchers.launch", return_value="mock launch") as launch:
                code, _, err = run_cli("start", "dev", "--project", str(self.root))
                self.assertEqual((code, err), (0, ""))
                launch.assert_called_once()

    def test_reftable_warns_for_unverified_head_and_records_branch(self):
        gitdir = self.root / ".git"
        (gitdir / "reftable").mkdir()
        (gitdir / "HEAD").write_text("ref: refs/heads/.invalid\n", encoding="utf-8")
        with (
            mock.patch("sk8r.doctor.which", return_value="/tools/program"),
            mock.patch(
                "sk8r.doctor.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "git version 2.53.0", "")
            ),
        ):
            report = diagnose(self.root, "web")
        self.assertTrue(report.ready)
        codes = [f.code for f in report.findings]
        self.assertNotIn("repository-no-commit", codes)
        self.assertNotIn("records-branch-missing", codes)
        warning = next(f for f in report.findings if f.code == "repository-unverified")
        self.assertEqual(warning.level, "warn")
        self.assertIn("HEAD and the records branch", warning.message)

    def test_launch_blocks_and_override(self):
        with mock.patch("sk8r.launchers.launch", return_value="mock launch") as launch:
            code, _, err = run_cli("start", "dev", "--project", str(self.root))
            self.assertEqual(code, 1)
            self.assertIn("requires-missing", err)
            launch.assert_not_called()
            code, _, _ = run_cli("start", "dev", "--project", str(self.root), "--no-check")
            self.assertEqual(code, 0)
            launch.assert_called_once()

    def test_packed_refs_commit_and_warning_documents(self):
        gitdir = self.root / ".git"
        (gitdir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (gitdir / "packed-refs").write_text("a" * 40 + " refs/heads/main\n", encoding="utf-8")
        with (
            mock.patch("sk8r.doctor.which", return_value="/tools/program"),
            mock.patch(
                "sk8r.doctor.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "git version 2.53.0", "")
            ),
        ):
            report = diagnose(self.root, "web")
        self.assertTrue(report.ready)
        self.assertIn("pack-not-adopted", [f.code for f in report.findings])

    def test_missing_repository_and_git(self):
        with mock.patch("sk8r.doctor.which", return_value=None):
            report = diagnose(self.tmp)
        self.assertFalse(report.ready)
        self.assertIn("git-missing", [f.code for f in report.findings])
        self.assertIn("repository-invalid", [f.code for f in report.findings])

    def test_usage(self):
        self.assertEqual(run_cli("doctor", "missing", "--project", str(self.root))[0], 2)

    def test_group_sorting_and_warning_readiness(self):
        report = Report(
            (Finding("a", "warn", "sk8r", "warning", Fix("fix")), Finding("b", "block", "sk8r", "bad", Fix("fix")))
        )
        self.assertLess(report.describe().index("[b]"), report.describe().index("[a]"))
        self.assertTrue(Report(report.findings[:1]).ready)

    def test_all_ok_summary_and_one_line_per_check(self):
        report = Report(
            (
                Finding("python-ready", "ok", "sk8r", "3.11.16", Fix("Use Python 3.11 or later.")),
                Finding("git-ready", "ok", "sk8r", "Git is available.", Fix("Use Git 2.15 or later.")),
            )
        )
        self.assertEqual(
            report.describe(summary=True),
            "2 ok\n\nsk8r:\n  ok [python-ready] 3.11.16\n  ok [git-ready] Git is available.",
        )

    def test_warning_only_summary_and_success_exit(self):
        report = Report((Finding("config-missing", "warn", "repository", "Config is missing.", Fix("Run sk8r run.")),))
        with mock.patch("sk8r.doctor.diagnose", return_value=report):
            code, out, err = run_cli("doctor", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out, "0 ok, 1 warning\n\nrepository:\n  warn [config-missing] Config is missing.\n    Fix: Run sk8r run.\n"
        )

    def test_text_groups_blocks_then_warnings_then_passes_across_subjects(self):
        report = Report(
            (
                Finding("python-ready", "ok", "sk8r", "Python is ready.", Fix("Use Python 3.11 or later.")),
                Finding("sk8r-not-on-path", "warn", "sk8r", "sk8r is absent from PATH.", Fix("Update PATH.")),
                Finding("repository-no-commit", "block", "repository", "No commit.", Fix("Create the first commit.")),
                Finding("trust-needed", "warn", "trust", "Approval needed.", Fix("Review commands.")),
                Finding("git-missing", "block", "sk8r", "Git is absent from PATH.", Fix("Install Git.")),
                Finding("config-invalid", "block", "repository", "Config is invalid.", Fix("Correct sk8r.toml.")),
            )
        )
        with mock.patch("sk8r.doctor.diagnose", return_value=report):
            code, out, err = run_cli("doctor", "--project", str(self.root))
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(
            out,
            "1 ok, 2 warnings, 3 blocks\n\n"
            "repository:\n"
            "  block [repository-no-commit] No commit.\n"
            "    Fix: Create the first commit.\n"
            "  block [config-invalid] Config is invalid.\n"
            "    Fix: Correct sk8r.toml.\n"
            "sk8r:\n"
            "  block [git-missing] Git is absent from PATH.\n"
            "    Fix: Install Git.\n\n"
            "sk8r:\n"
            "  warn [sk8r-not-on-path] sk8r is absent from PATH.\n"
            "    Fix: Update PATH.\n"
            "trust:\n"
            "  warn [trust-needed] Approval needed.\n"
            "    Fix: Review commands.\n\n"
            "sk8r:\n"
            "  ok [python-ready] Python is ready.\n",
        )

    def test_gitdir_indirection(self):
        actual = self.root / "metadata"
        (self.root / ".git").rename(actual)
        (self.root / ".git").write_text("gitdir: metadata\n", encoding="utf-8")
        self.assertEqual(repository(self.root), (self.root, actual, actual))

    def test_doctor_reports_antigravity_context_hook_states(self):
        with mock.patch.object(Path, "home", return_value=self.tmp / "home"):
            report = diagnose(self.root)
            agy = [f for f in report.findings if f.subject == "Antigravity"]
            self.assertEqual([(f.code, f.level) for f in agy], [("context-hook-missing", "info")])

            hooks = self.root / ".agents" / "hooks.json"
            hooks.parent.mkdir()
            hooks.write_text(
                json.dumps(
                    {
                        "sk8r-context": {
                            "SessionStart": [{"type": "command", "command": "sk8r-context-hook agy", "timeout": 1}]
                        }
                    }
                ),
                encoding="utf-8",
            )
            agy = [f for f in diagnose(self.root).findings if f.subject == "Antigravity"]
            self.assertEqual([(f.code, f.level) for f in agy], [("context-hook-ready", "ok")])

            hooks.write_text("{broken", encoding="utf-8")
            agy = [f for f in diagnose(self.root).findings if f.subject == "Antigravity"]
            self.assertEqual([(f.code, f.level) for f in agy], [("context-hook-unverified", "warn")])
