"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.core.connection import CheckSpec, CoreConnection, Extension
from sk8r.core.doctor import Doctor, HookSpec
from sk8r.core.doctor.checks import MAX_DOCTOR_PLAN_BYTES
from sk8r.core.doctor.hooks import classify_hook
from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.setup import SetupEngine
from sk8r.core.undo import UndoStore


def _git(root: Path, *args: str) -> None:
    env = os.environ.copy()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR"):
        env.pop(key, None)
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


def _init_repo(root: Path) -> None:
    _git(root, "init", "--quiet")
    _git(root, "config", "user.name", "Test User")
    _git(root, "config", "user.email", "test@example.com")


def _tree_snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    if not folder.exists():
        return {}
    return {
        str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def _make_dir_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
    else:
        os.symlink(target, link)


class DoctorTests(unittest.TestCase):
    def test_doctor_is_strictly_read_only_and_separates_broken_from_tidy_and_quick_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            _init_repo(root)

            engine = SetupEngine(root, state_dir=state)
            engine.apply_setup(engine.plan_setup(mode="project", project_name="demo", guard_choice="strict"), confirmed=True)
            tracked = root / "readme.txt"
            tracked.write_text("hello\n", encoding="utf-8")
            _git(root, "add", "readme.txt")
            _git(root, "commit", "-m", "initial")
            st = tracked.stat()
            os.utime(tracked, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
            (root / "TODO.md").write_text(
                "# demo\n\n## Pulse\n\n- In progress:\n  - T1: done task\n- Next: T2\n\n## Tasks\n\n- [x] T1: done task\n",
                encoding="utf-8",
            )

            before_root, before_state = _tree_snapshot(root), _tree_snapshot(state)
            quick_report = Doctor(root, state_dir=state).run(quick=True)
            full_report = Doctor(root, state_dir=state).run(quick=False)

            self.assertEqual(_tree_snapshot(root), before_root)
            self.assertEqual(_tree_snapshot(state), before_state)
            self.assertFalse((state / "pulse_notices.json").exists())
            self.assertTrue(quick_report.is_healthy and full_report.is_healthy)
            self.assertTrue(any(f.group == "tidy" and f.code.startswith("records.") for f in quick_report.findings))
            self.assertNotIn("private.tracked", quick_report.checks_run)
            self.assertIn("private.tracked", full_report.checks_run)

            (root / "sk8r.toml").write_text("schema_version = 99\n", encoding="utf-8")
            broken_report = Doctor(root, state_dir=state).run(quick=True)
            self.assertFalse(broken_report.is_healthy)
            self.assertTrue(any(f.group == "broken" and f.code == "config.invalid" for f in broken_report.broken))

    def test_all_six_hook_states_classified_and_grouped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state, hooks_dir = Path(tmp) / "proj", Path(tmp) / "state", Path(tmp) / "hooks"
            root.mkdir()
            hooks_dir.mkdir()
            _init_repo(root)

            working = hooks_dir / "pre-commit"
            disabled = hooks_dir / "post-commit.disabled"
            failed = hooks_dir / "commit-msg"
            stale = hooks_dir / "pre-push"
            for p in (working, disabled, failed, stale):
                p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            dir_hook = hooks_dir / "hook-dir"
            dir_hook.mkdir()
            gone = Path(tmp) / "gone"
            gone.mkdir()
            dangling = hooks_dir / "dangling-hook"
            _make_dir_link(dangling, gone)
            gone.rmdir()

            specs = (
                HookSpec("h-working", working, expected_version="2.0", installed_version="2.0"),
                HookSpec("h-absent", hooks_dir / "missing-hook"),
                HookSpec("h-disabled", disabled, enabled=True),
                HookSpec("h-untrusted", working, trusted=False),
                HookSpec("h-failed", failed, last_failed=True),
                HookSpec("h-stale", stale, expected_version="2.0", installed_version="1.0"),
            )
            report = Doctor(root, state_dir=state).run(quick=True, hook_specs=specs)
            self.assertEqual(
                {h.name: h.state for h in report.hook_states},
                {
                    "h-working": "working",
                    "h-absent": "absent",
                    "h-disabled": "disabled",
                    "h-untrusted": "untrusted",
                    "h-failed": "failed",
                    "h-stale": "stale",
                },
            )
            self.assertEqual(classify_hook(HookSpec("h-dir", dir_hook)).state, "untrusted")
            self.assertEqual(classify_hook(HookSpec("h-dangling", dangling)).state, "untrusted")
            unknown_ver = classify_hook(HookSpec("h-unknown", stale, expected_version="2.0", installed_version=None))
            self.assertEqual(unknown_ver.state, "stale")
            self.assertIn("does not match expected", unknown_ver.detail)

            broken_codes, tidy_codes = {f.code for f in report.broken}, {f.code for f in report.tidy}
            self.assertTrue({"hook.untrusted", "hook.failed"} <= broken_codes)
            self.assertTrue({"hook.absent", "hook.disabled", "hook.stale"} <= tidy_codes)
            self.assertNotIn("hook.working", broken_codes | tidy_codes)

    def test_staged_and_tracked_private_files_detected_with_zero_false_positives_on_sanitized_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            _init_repo(root)

            safe_files = (
                ".env.example", ".env.sample", ".env.template", "secrets.example.json",
                "config.sample.toml", "sk8r.toml", "pyproject.toml", "AGENTS.md",
                "secrets.py", "docs/secrets.md", "local.py", "foo.local.py",
            )
            for name in safe_files:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('[project]\nname = "demo"\n' if name == "sk8r.toml" else "safe\n", encoding="utf-8")
            _git(root, "add", *safe_files)
            _git(root, "commit", "-m", "shared sanitized configs")

            clean_report = Doctor(root, state_dir=state).run(quick=False)
            self.assertEqual([f for f in clean_report.findings if f.code.startswith("private.")], [])

            (root / "secrets.json").write_text('{"token":"real"}\n', encoding="utf-8")
            (root / "default.key").write_text("PRIVATE\n", encoding="utf-8")
            (root / "sub" / ".sk8r-state").mkdir(parents=True, exist_ok=True)
            (root / "sub" / ".sk8r-state" / "a.jsonl").write_text("{}\n", encoding="utf-8")
            _git(root, "add", "secrets.json", "default.key", "sub/.sk8r-state/a.jsonl")
            _git(root, "commit", "-m", "accidental tracked secrets")

            (root / ".env").write_text("API_KEY=secret\n", encoding="utf-8")
            (root / "settings.local.json").write_text('{"private":true}\n', encoding="utf-8")
            _git(root, "add", ".env", "settings.local.json")

            full_report = Doctor(root, state_dir=state).run(quick=False)
            self.assertEqual({f.path for f in full_report.broken if f.code == "private.staged"}, {".env", "settings.local.json"})
            self.assertEqual(
                {f.path for f in full_report.broken if f.code == "private.tracked"},
                {".env", "settings.local.json", "secrets.json", "default.key", "sub/.sk8r-state/a.jsonl"},
            )

            _git(root, "commit", "-m", "commit env")
            _git(root, "rm", "--cached", "--", ".env")
            after_rm = Doctor(root, state_dir=state).run(quick=True)
            self.assertNotIn(".env", {f.path for f in after_rm.broken if f.code == "private.staged"})

            allowed_report = Doctor(root, state_dir=state, allow_shared_patterns=("secrets.json", "*.jsonl")).run(quick=False)
            allowed_tracked = {f.path for f in allowed_report.broken if f.code == "private.tracked"}
            self.assertNotIn("secrets.json", allowed_tracked)
            self.assertIn("sub/.sk8r-state/a.jsonl", allowed_tracked)

    def test_undo_corruption_state_artifacts_and_extension_check_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            _init_repo(root)

            writer = SafeFileWriter(root, state_dir=state)
            undo = UndoStore(root, state_dir=state, writer=writer)
            writer.set_commit_callback(undo.record_receipt)
            writer.write_text("note.txt", "v1")
            saved = writer.write_text("note.txt", "v2")
            assert saved.backup_path is not None
            saved.backup_path.write_bytes(b"corrupted")
            (state / "undo" / "history.jsonl").write_text(
                (state / "undo" / "history.jsonl").read_text(encoding="utf-8") + "{not-json\n", encoding="utf-8"
            )
            (state / "locks").mkdir(parents=True, exist_ok=True)
            (state / "locks" / "write.lock").write_text("pid=999999\n", encoding="utf-8")
            (state / "unfinished").mkdir(parents=True, exist_ok=True)
            (state / "unfinished" / "leftover.part").write_bytes(b"draft")

            conn = CoreConnection()
            conn.register(
                Extension(
                    name="diag",
                    checks=(
                        CheckSpec("diag.tidy", "Custom tidy", lambda ctx: {"status": "tidy", "summary": "Cleanup."}),
                        CheckSpec("diag.empty", "Empty status", lambda ctx: {"status": ""}),
                        CheckSpec("diag.crash", "Crashing", lambda ctx: (_ for _ in ()).throw(RuntimeError("boom"))),
                    ),
                )
            )
            conn.load_factory("broken-ext", lambda: (_ for _ in ()).throw(ValueError("bad factory")))

            report = Doctor(root, state_dir=state, connection=conn).run(quick=False)
            broken_codes, tidy_codes = {f.code for f in report.broken}, {f.code for f in report.tidy}
            self.assertTrue(
                {"undo.damaged_history", "undo.backup_invalid", "diag.empty", "diag.crash", "extension.failure"}
                <= broken_codes
            )
            self.assertTrue({"state.lock_present", "state.unfinished_writes", "diag.tidy"} <= tidy_codes)
            self.assertTrue(any("[broken]" in line for line in report.format_lines()))

    def test_doctor_edge_cases_symlinks_truncation_sanitization_and_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state, target_dir = Path(tmp) / "proj", Path(tmp) / "state", Path(tmp) / "target"
            for d in (root, state, target_dir):
                d.mkdir()
            _init_repo(root)

            _make_dir_link(state / "sk8r.toml", target_dir)
            sym_report = Doctor(root, state_dir=state).run(quick=True)
            self.assertIn("config.symlink", {f.code for f in sym_report.broken})
            (state / "sk8r.toml").rmdir() if os.name == "nt" else (state / "sk8r.toml").unlink()

            (root / "sk8r.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
            (root / "log.md").write_text("# log\n", encoding="utf-8")
            prefix = "# demo\n\n## Pulse\n\n- In progress:\n  - \x1b[31mT1\x1b[0m\u202e\n- Next: T2\n\n## Tasks\n\n- [x] T1: done\n"
            pad = "a" * (MAX_DOCTOR_PLAN_BYTES - len(prefix.encode("utf-8")) - 1)
            (root / "TODO.md").write_bytes((prefix + pad + "\u00e9tail\n").encode("utf-8"))

            conn = CoreConnection()
            before_msg = conn.catalogue.render("core.05b", file="a", count=2)
            report = Doctor(
                root, state_dir=state, connection=conn, user_data={"messages": {"core.05b": "custom {file} ({count})"}}
            ).run(quick=True)
            self.assertEqual(conn.catalogue.render("core.05b", file="a", count=2), before_msg)
            self.assertNotIn("records.plan_unreadable", {f.code for f in report.findings})
            rendered = "\n".join(report.format_lines())
            self.assertNotIn("\x1b", rendered)
            self.assertNotIn("\u202e", rendered)

            (state / "undo").mkdir(parents=True, exist_ok=True)
            (state / "undo" / "history.last_good.jsonl").write_text("{}\n", encoding="utf-8")
            missing_hist = Doctor(root, state_dir=state).run(quick=False)
            self.assertIn("undo.missing_history", {f.code for f in missing_hist.broken})


if __name__ == "__main__":
    unittest.main()
