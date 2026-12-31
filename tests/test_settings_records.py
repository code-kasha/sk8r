"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-29
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core.doctor import Doctor
from sk8r.core.errors import RecordsError, SafetyLooseningError, SettingsError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.records import RecordsStore, sanitize_display_text
from sk8r.core.safewrite import SafeFileWriter, read_tail_digest
from sk8r.core.settings import SettingSpec, SettingsStore


class SettingsAndRecordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()
        self.state = Path(self._tmp.name) / "state"
        self.catalogue = MessageCatalogue()
        self.store = SettingsStore(catalogue=self.catalogue)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_workspace_policy_is_separate_from_runtime_settings(self) -> None:
        policy = {"agents": {"leads": ["a"]}, "teammates": {"a": {"role": "Lead"}}}
        loaded = self.store.load(project_data={**policy, "project": {"name": "demo"}})
        self.assertEqual(loaded.get("project", "name"), "demo")
        self.assertTrue(policy.keys().isdisjoint(loaded.values))
        with self.assertRaises(SettingsError):
            self.store.load(user_data=policy)
        for invalid in ({"agent": {}}, {"agents": 1}, {"teammates": []}):
            with self.assertRaises(SettingsError):
                self.store.load(project_data=invalid)
        with self.assertRaises(SafetyLooseningError):
            self.store.load(
                user_data={"safety": {"guard_level": "strict"}},
                project_data={**policy, "safety": {"guard_level": "soft"}},
            )

    def test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages(self) -> None:
        user_file = self.root / "defaults.toml"
        user_file.write_text(
            '[project]\nkind = "general"\n[safety]\nguard_level = "strict"\n[messages]\n"core.20j" = "All clean."\n',
            encoding="utf-8",
        )
        project_file = self.root / "sk8r.toml"
        project_file.write_text('[project]\nname = "demo"\n', encoding="utf-8")

        loaded = self.store.load(user_defaults_path=user_file, project_config_path=project_file)
        self.assertEqual(loaded.get("project", "name"), "demo")
        self.assertEqual(loaded.get("project", "kind"), "general")
        self.assertEqual(self.catalogue.render("core.20j"), "All clean.")
        self.assertEqual(self.catalogue.render_for_log("core.20j"), "Nothing to undo.")

        with self.assertRaises(SafetyLooseningError):
            self.store.load(user_defaults_path=user_file, project_data={"safety": {"guard_level": "soft"}})
        with self.assertRaises(SettingsError):
            self.store.load(project_data={"messages": {"core.20j": "hijacked"}})

    def test_validation_catches_typos_bad_types_and_bad_toml_without_guessing(self) -> None:
        self.store.register(SettingSpec("sample", "limit", "int", 5, "Limit", owner="sample"))
        bad = self.root / "bad.toml"
        bad.write_text('schema_version = 99\n[project]\nplna = "x"\nplan = "../up.md"\n[sample]\nlimit = true\n', encoding="utf-8")
        with self.assertRaises(SettingsError) as ctx:
            self.store.load(project_config_path=bad)
        text = str(ctx.exception)
        self.assertIn("did you mean `plan`", text)
        self.assertIn("whole number", text)
        self.assertGreaterEqual(len(ctx.exception.problems), 4)

        bad.write_bytes(b"\xff\xfe\x00")
        with self.assertRaises(SettingsError):
            self.store.load(project_config_path=bad)

    def test_hand_edited_pulse_warns_once_sanitizes_and_never_blocks_commits(self) -> None:
        records = RecordsStore(self.root, state_dir=self.state, catalogue=self.catalogue)
        dirty = "T2: \x1b[31mRed\x1b[0m\u202eSpoof"
        self.assertEqual(sanitize_display_text(dirty), "T2: RedSpoof")

        (self.root / "TODO.md").write_text(
            f"# Plan\n\n## Pulse\n\n- In progress:\n  - T1: active\n- Next: {dirty}\n\n## Tasks\n\n- [ ] T1: active\n- [x] T2: done\n",
            encoding="utf-8",
        )
        first = records.read_pulse(chat_id="c1")
        self.assertTrue(first.can_commit)
        self.assertEqual(first.state, "beating")
        self.assertNotIn("\x1b", first.format_line())
        self.assertEqual(len(first.visible_warnings), 1)

        second = records.read_pulse(chat_id="c1")
        self.assertEqual(second.visible_warnings, ())

        restarted = records.read_pulse(chat_id="c1", new_chat=True)
        self.assertEqual(len(restarted.visible_warnings), 1)

    def test_bold_labels_and_the_older_pulse_layout_are_read_and_replaced(self) -> None:
        plan = self.root / "TODO.md"
        records = RecordsStore(self.root, state_dir=self.state)
        for body, items, step in (
            ("**In progress**\n\n- nothing claimed\n\n**Next:** Pick a name\n", (), "Pick a name"),
            ("- **In progress:**\n  - A1: Draft\n- **Next**: Send: it\n", ("A1: Draft",), "Send: it"),
            ("- In progress: A1\n- __next:__ Send it\n", ("A1",), "Send it"),
            ("- **Next** week's draft\n- Next:\n", ("**Next** week's draft",), None),
        ):
            with self.subTest(body=body):
                plan.write_text(f"# Plan\n\n## Pulse\n\n{body}\n## Tasks\n", encoding="utf-8")
                pulse = records.read_pulse()
                self.assertEqual((pulse.in_progress, pulse.next_step), (items, step))
                records.update_pulse(next_step="Done differently")
                self.assertEqual(records.read_pulse().next_step, "Done differently")
                self.assertEqual(records.read_pulse().in_progress, items)
                self.assertEqual(plan.read_text(encoding="utf-8").lower().count("next:"), 1)

    def test_unreadable_plan_is_not_called_a_missing_pulse(self) -> None:
        records = RecordsStore(self.root, state_dir=self.state, catalogue=self.catalogue)
        plan = self.root / "TODO.md"
        pulse = "# Plan\n\n## Pulse\n\n- In progress:\n  - T1\n- Next: T2\n"
        for raw, code in (
            (("\ufeff" + pulse).encode("utf-16-le"), "unreadable"),
            (b"# Plan\n\xff\n", "unreadable"),
            (b"# Plan\n\nNothing here\n", "missing"),
            (("é" * 200_000).encode(), "missing"),
            (("a" + "é" * 200_000).encode(), "missing"),
        ):
            with self.subTest(raw=raw[:12], size=len(raw)):
                plan.write_bytes(raw)
                found = {f.code: f for f in Doctor(self.root, state_dir=self.state).run(quick=True).findings}
                warnings = {w.code for w in records.read_pulse().warnings}
                if code == "unreadable":
                    self.assertIn("isn't UTF-8 text", found["records.plan_unreadable"].summary)
                    self.assertNotIn("records.pulse_missing", found)
                    self.assertEqual(warnings, {"unreadable_plan"})
                else:
                    self.assertIn("records.pulse_missing", found)
                    self.assertNotIn("records.plan_unreadable", found)
                    self.assertEqual(warnings, {"missing_pulse"})

    def test_pulse_with_unreadable_text_below_it_is_reported(self) -> None:
        records = RecordsStore(self.root, state_dir=self.state, catalogue=self.catalogue)
        text = b"# Plan\n\n## Pulse\n\n- In progress:\n  - T1\n- Next: T2\n\nA \x97 dash\n"
        (self.root / "TODO.md").write_bytes(text)
        pulse = records.read_pulse()
        self.assertEqual((pulse.found, pulse.next_step), (True, "T2"))
        self.assertIn("unreadable_plan", {w.code for w in pulse.warnings})

    def test_log_entry_with_several_lines_keeps_the_words_apart(self) -> None:
        records = RecordsStore(self.root, state_dir=self.state, catalogue=self.catalogue)
        for text in ("one\ntwo", "one\r\ntwo", " one \n\n\t two \n", "one\u2028two", "\x1b[31mone\x1b[0m\n\x1b[1mtwo", "one\n\x1b[31m\ntwo"):
            with self.subTest(text=text):
                entry, _ = records.append_log(text, actor="opus")
                self.assertEqual(entry.message, "one two")
                self.assertEqual(records.read_log_tail(limit=1)[0].message, "one two")
        with self.assertRaises(RecordsError):
            records.append_log("\n \r\n")

    def test_log_tail_is_bounded_and_append_scales_linearly(self) -> None:
        self.catalogue.apply_user_overrides({"core.20j": "Custom!"})
        records = RecordsStore(self.root, state_dir=self.state, catalogue=self.catalogue)
        entry, _ = records.append_log(message_id="core.20j", actor="neon")
        self.assertEqual(entry.message, "Nothing to undo.")

        log_file = self.root / "log.md"
        with log_file.open("wb") as handle:
            for i in range(2000):
                handle.write(f"- 2026-12-21T00:00:00Z | log-{i} | sk8r | entry {i} {'x' * 50}\n".encode())
        tail = records.read_log_tail(limit=3, max_bytes=2048)
        self.assertEqual([e.record_id for e in tail], ["log-1997", "log-1998", "log-1999"])

        def measure(n: int) -> tuple[int, int, int]:
            with tempfile.TemporaryDirectory() as td:
                proj, st = Path(td) / "p", Path(td) / "s"
                proj.mkdir()
                bytes_read = 0

                def counting_tail(path: Path, size: int, *, window: int = 1024) -> str:
                    nonlocal bytes_read
                    bytes_read += min(size, window)
                    return read_tail_digest(path, size, window=window)

                rec = RecordsStore(proj, state_dir=st, writer=SafeFileWriter(proj, state_dir=st))
                payload = "m" * 1024
                with (
                    mock.patch(
                        "sk8r.core.safewrite.append.read_tail_digest",
                        side_effect=counting_tail,
                    ),
                    mock.patch("os.fsync"),
                ):
                    for i in range(n):
                        rec.append_log(f"{i:04d}-{payload}", actor="neon")
                log_size = (proj / "log.md").stat().st_size
                bak_size = sum(f.stat().st_size for f in (st / "backups").glob("*") if f.is_file())
                return log_size, bak_size, bytes_read

        _log8, bak8, _read8 = measure(8)
        _log16, bak16, read16 = measure(16)
        log32, bak32, read32 = measure(32)
        self.assertLessEqual(bak32, log32)
        self.assertLess(bak16 / bak8, 2.3)
        self.assertLess(bak32 / bak16, 2.3)
        self.assertLess(read32 / read16, 2.3)

    def test_lazy_package_exports_expose_dir_and_cache_loaded_names(self) -> None:
        for mod_name, attr in (
            ("sk8r.core.records", "RecordsStore"),
            ("sk8r.guard.commands", "has_risky_command"),
        ):
            mod = importlib.import_module(mod_name)
            mod.__dict__.pop(attr, None)
            with self.subTest(module=mod_name, attr=attr):
                self.assertIn(attr, dir(mod))
                value = getattr(mod, attr)
                self.assertIs(mod.__dict__.get(attr), value)


if __name__ == "__main__":
    unittest.main()
