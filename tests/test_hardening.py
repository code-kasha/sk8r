"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/project.md
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core import (
    Extension,
    MessageCatalogue,
    Project,
    RecordsStore,
    SafeFileWriter,
    SetupEngine,
    SetupStep,
    UndoStore,
    WorkspaceLock,
)
from sk8r.core.errors import RecordsError, SetupError, Sk8rError, UndoError, UnsafePathError
from sk8r.core.paths import resolve_state_dir, validate_relative_path
from sk8r.core.records.pulse_format import parse_pulse_block
from sk8r.core.setup import PlannedAction

REPO_ROOT = Path(__file__).resolve().parents[1]
MESSAGE_ID_RE = re.compile(r'message_id\s*=\s*"([^"]+)"')


class CoreHardeningTests(unittest.TestCase):
    def test_every_message_id_in_src_exists_in_catalogue_and_render_guards_attr_error(self) -> None:
        cat = MessageCatalogue()
        found_ids: set[str] = set()
        for py_file in sorted((REPO_ROOT / "src" / "sk8r").rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            found_ids.update(MESSAGE_ID_RE.findall(text))
        self.assertGreater(len(found_ids), 0)
        missing = sorted(mid for mid in found_ids if not cat.has(mid))
        self.assertEqual(missing, [], f"Missing message IDs in messages.toml: {missing}")

        cat.apply_user_overrides({"core.04": "{missing.attr}"})
        self.assertIn("sk8r.toml", cat.render("core.04"))

    def test_safewrite_lock_permission_retry_newline_and_multi_callbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            lock = WorkspaceLock(state / "locks" / "w.lock", timeout_seconds=10.0, poll_interval=0.001)
            calls = 0
            real_open = os.open

            def flaky_open(
                path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
                flags: int,
                mode: int = 0o777,
            ) -> int:
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise PermissionError("busy")
                return real_open(path, flags, mode)

            with mock.patch("os.open", side_effect=flaky_open):
                if os.name == "nt":
                    with lock:
                        self.assertGreater(calls, 1)
                else:
                    with self.assertRaises(Sk8rError):
                        lock.acquire()

            writer = SafeFileWriter(root, state_dir=state)
            seen: list[str] = []
            writer.add_commit_callback(lambda r: seen.append(f"a:{r.relative_path}"))
            writer.add_commit_callback(lambda r: seen.append(f"b:{r.relative_path}"))
            writer.write_bytes("log.md", b"no-newline")
            writer.append_bytes("log.md", b"second\n", ensure_leading_newline=True)
            self.assertEqual((root / "log.md").read_bytes(), b"no-newline\nsecond\n")
            self.assertEqual(seen, ["a:log.md", "b:log.md", "a:log.md", "b:log.md"])

    def test_paths_case_insensitive_git_and_local_mode_gitdir_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            for bad in (".GIT/config", "sub/.Git/hooks"):
                with self.assertRaises(UnsafePathError):
                    validate_relative_path(bad)
            (root / ".git").write_text("gitdir: ./inside-worktree\n", encoding="utf-8")
            with self.assertRaises(UnsafePathError):
                resolve_state_dir(root, local_mode=True)

    def test_setup_configured_plan_log_local_external_and_writer_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, other, state = Path(tmp) / "proj", Path(tmp) / "other", Path(tmp) / "state"
            root.mkdir()
            other.mkdir()
            wrong_writer = SafeFileWriter(other, state_dir=state)
            with self.assertRaises(SetupError):
                SetupEngine(root, state_dir=state, writer=wrong_writer)

            mismatched_state_writer = SafeFileWriter(root, state_dir=root / "visible")
            with self.assertRaises(SetupError):
                SetupEngine(root, writer=mismatched_state_writer)

            (root / "sk8r.toml").write_text(
                'schema_version = 1\n[project]\nname = "demo"\nplan = "docs/PLAN.md"\nlog = "docs/LOG.md"\n',
                encoding="utf-8",
            )
            engine = SetupEngine(root, state_dir=state)
            plan = engine.plan_setup(mode="project", guard_choice="strict")
            engine.apply_setup(plan, confirmed=True)
            self.assertTrue((root / "docs" / "PLAN.md").is_file())
            self.assertTrue((root / "docs" / "LOG.md").is_file())

            ext_file = Path(tmp) / "ext-override.json"
            ext_step = SetupStep(
                "ext.cfg",
                "ext",
                "External",
                lambda _: [
                    PlannedAction(
                        "ext.cfg", "ext", "Write ext", "external_write", external_path=ext_file, content=b"{}\n"
                    )
                ],
            )
            allow_engine = SetupEngine(root, state_dir=state, user_data={"safety": {"allow_external_writes": True}})
            allow_engine.register_step(ext_step)
            deny_plan = allow_engine.plan_setup(
                mode="local", guard_choice="strict", user_data={"safety": {"allow_external_writes": False}}
            )
            with self.assertRaises(SetupError):
                allow_engine.apply_setup(deny_plan, confirmed=True, allow_external=True)
            self.assertFalse(ext_file.exists())

            deny_engine = SetupEngine(root, state_dir=state)
            deny_engine.register_step(ext_step)
            allow_plan = deny_engine.plan_setup(
                mode="local", guard_choice="strict", user_data={"safety": {"allow_external_writes": True}}
            )
            deny_engine.apply_setup(allow_plan, confirmed=True, allow_external=True)
            self.assertEqual(ext_file.read_bytes(), b"{}\n")

            local_engine = SetupEngine(root, state_dir=state)
            local_engine.register_step(
                SetupStep(
                    "bad.ext",
                    "ext",
                    "Inside project",
                    lambda _: [
                        PlannedAction(
                            "bad.ext", "ext", "Leak", "external_write", external_path=root / "leak.txt", content=b"x"
                        )
                    ],
                )
            )
            with self.assertRaises(UnsafePathError):
                local_engine.plan_setup(mode="local", guard_choice="strict")

    def test_undo_create_append_modify_chain_binding_and_non_string_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            writer = SafeFileWriter(root, state_dir=state)
            undo = UndoStore(root, state_dir=state, writer=writer)
            writer.add_commit_callback(undo.record_receipt)

            writer.write_bytes("chain.txt", b"v1\n")
            writer.append_bytes("chain.txt", b"v2\n")
            writer.write_bytes("chain.txt", b"v3-modified\n")

            plan = undo.plan_undo()
            self.assertEqual(plan.actionable_count, 3)

            other_undo = UndoStore(Path(tmp) / "other", state_dir=Path(tmp) / "other-state")
            with self.assertRaises(UndoError):
                other_undo.apply_undo(plan, confirmed=True)

            result = undo.apply_undo(plan, confirmed=True)
            self.assertEqual(result.undone_count, 3)
            self.assertFalse((root / "chain.txt").exists())

            hist = state / "undo" / "history.jsonl"
            hist.write_bytes(b'{"type":"change","record_id":"r1","relative_path":"a.txt","kind":["bad"],"committed":true,"sequence_ns":1}')
            active, damaged = undo.load_active_records()
            self.assertEqual(active, ())
            self.assertEqual(len(damaged), 1)

    def test_records_fenced_pulse_bom_crlf_comments_and_notice_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            fenced = "# Doc\n\n```md\n## Pulse\n\n- Next: fake\n```\n\n## Pulse\n\n- In progress:\n  - real\n- Next: real-next\n"
            found, in_prog, nxt, _ = parse_pulse_block(fenced)
            self.assertTrue(found)
            self.assertEqual(in_prog, ("real",))
            self.assertEqual(nxt, "real-next")

            bom_crlf = b"\xef\xbb\xbf# Plan\r\n\r\n## Pulse\r\n\r\n- In progress:\r\n  - old\r\n- Next: old\r\n<!-- keep me -->\r\n\r\n## Tasks\r\n"
            (root / "TODO.md").write_bytes(bom_crlf)
            records = RecordsStore(root, state_dir=state)
            records.update_pulse(in_progress=("new",), next_step="next-task")
            updated = (root / "TODO.md").read_bytes()
            self.assertTrue(updated.startswith(b"\xef\xbb\xbf"))
            self.assertIn(b"\r\n", updated)
            self.assertIn(b"<!-- keep me -->\r\n", updated)

            (root / "log.md").write_bytes(b"first-without-newline")
            records.append_log("second entry")
            self.assertIn(b"first-without-newline\n- ", (root / "log.md").read_bytes())

            (root / "TODO.md").write_bytes(b"\xff\xfeinvalid")
            with self.assertRaises(RecordsError):
                records.update_pulse(next_step="x")

            (root / "TODO.md").write_text("# Plan\n", encoding="utf-8")
            with records.writer.lock("write"):
                pulse = records.read_pulse(chat_id="c1")
                self.assertEqual(len(pulse.visible_warnings), 1)

    def test_project_facade_and_doctor_custom_state_dir_and_extension_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
            subprocess.run(["git", "init", "-b", "main"], cwd=root, env=env, check=True, capture_output=True)

            custom_state = root / ".custom-state"
            proj = Project(root, state_dir=custom_state)
            self.assertTrue(proj.connection.register(Extension(name="ext", messages={"ext.01": "Ext {x}"})))
            plan = proj.setup.plan_setup(mode="project", guard_choice="strict", project_name="demo")
            proj.setup.apply_setup(plan, confirmed=True)
            proj.records().append_log("started")

            (custom_state / "secret.txt").write_text("private\n", encoding="utf-8")
            subprocess.run(["git", "add", "-f", ".custom-state/secret.txt"], cwd=root, env=env, check=True, capture_output=True)
            report = proj.doctor.run(quick=True)
            self.assertIn(".custom-state/secret.txt", {f.path for f in report.broken if f.code == "private.staged"})
            self.assertEqual(proj.catalogue.render("ext.01", x="ok"), "Ext ok")


if __name__ == "__main__":
    unittest.main()
