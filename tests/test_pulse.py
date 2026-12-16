"""Pulse state, CLI edits and undo in temporary Git repositories."""

from __future__ import annotations

import json
import os
import subprocess
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r import pulse
from sk8r.status import gather_snapshot, gather_status

CONFIG = """\
schema_version = 1

[project]
name = "sample"

[plan]
pulse = "Pulse"

[teammates.lead]
display_name = "Lead Model"
maker = "Example"
"""

TASKS = """\
## Phase 1: build

- [x] **M0 Old work:** · `assigned_to: lead`
- [ ] **M1 Fix it:** · `assigned_to: lead` · `branch: fixes-1.0-m1`
- [ ] Plain task without a code
"""

LINE = "- M1 Fix it · Lead Model · `fixes-1.0-m1` · {state} (`TODO.md:{line}`)"


class PulseTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("config", "core.autocrlf", "false")
        write_config(self.root, CONFIG)
        self.write(pulse_lines=None)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "first")

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        return done.stdout.decode("utf-8").strip()

    def write(self, pulse_lines: list[str] | None, tasks: str = TASKS) -> int:
        """Write TODO.md with an optional Pulse; return the line of the M1 task."""
        head = ["# Plan", ""]
        if pulse_lines is not None:
            head += ["## Pulse", *pulse_lines]
        text = "\n".join(head) + "\n" + tasks
        (self.root / "TODO.md").write_text(text, encoding="utf-8")
        return text.split("\n").index(next(line for line in text.split("\n") if line.startswith("- [ ] **M1"))) + 1

    def with_pulse(self, in_progress: tuple[str, ...], nxt: str = "ship M1", one_offs=()) -> int:
        """Write a sk8r-made Pulse; the M1 line number is fixed by the Pulse's own length, so compute it twice."""
        line = self.write(pulse.render_section(in_progress, nxt, one_offs))
        fixed = tuple(item.format(line=line) for item in in_progress)
        return self.write(pulse.render_section(fixed, nxt, one_offs))

    def facts(self) -> dict:
        return gather_status(self.root)["pulse"]

    def test_off_without_the_setting(self):
        write_config(self.root, CONFIG.replace('[plan]\npulse = "Pulse"\n', ""))
        self.assertNotIn("pulse", gather_status(self.root))

    def test_a_missing_section_is_flatlined(self):
        facts = self.facts()
        self.assertEqual(facts["state"], "flatlined")
        self.assertIn("has no ## Pulse section", facts["reasons"][0]["message"])

    def test_current_pulse_beats_and_status_opens_with_it(self):
        self.with_pulse((LINE.replace("{state}", "not started"),))
        self.assertEqual(self.facts()["state"], "beating")
        code, out, err = run_cli("status", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("Pulse: beating  1 in progress · Next: ship M1\n"), out)
        self.assertNotIn("💓", out)

    def test_step_and_detached_read_the_configured_records_branch(self):
        self.git("branch", "-m", "records")
        write_config(
            self.root,
            CONFIG.replace('name = "sample"', 'name = "sample"\nrecords_branch = "records"')
            + '\n[agents]\nlead = "lead"\nlog = "log.md"\nrecords = ["notes/**"]\n',
        )
        (self.root / "AGENTS.md").write_text("Old instructions", encoding="utf-8")
        (self.root / "log.md").write_text("Old log", encoding="utf-8")
        self.with_pulse((), nxt="old next")
        self.git("add", ".")
        self.git("commit", "-qm", "records setup")
        self.git("branch", "step")
        self.with_pulse((LINE.replace("{state}", "not started"),), nxt="recorded next")
        (self.root / "AGENTS.md").write_text("Current instructions", encoding="utf-8")
        self.git("commit", "-qam", "update plan and instructions")
        revision = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "step")
        (self.root / "implementation.py").touch()
        self.git("add", "implementation.py")
        self.git("commit", "-qm", "step work")
        (self.root / "log.md").unlink()
        (self.root / "notes").mkdir()
        (self.root / "notes" / "new.md").touch()
        expected = ["AGENTS.md", "TODO.md", "log.md", "notes/new.md"]
        for checkout in ("step", "detached"):
            if checkout == "detached":
                self.git("checkout", "-q", "--detach")
            for command in ("status", "pulse"):
                with self.subTest(checkout=checkout, command=command):
                    args = (command, "--project", str(self.root))
                    code, out, err = run_cli(*args)
                    self.assertEqual((code, err), (0, ""))
                    self.assertIn("recorded next", out)
                    self.assertNotIn("old next", out)
                    self.assertIn(f"Source: records@{revision[:7]} (committed) · checkout 1 commit behind", out)
                    self.assertIn("Working tree records differ", out)
                    code, out, err = run_cli(*args, "--json")
                    self.assertEqual((code, err), (0, ""))
                    data = json.loads(out)
                    self.assertEqual(data["source"]["revision"], revision)
                    self.assertEqual(data["source"]["behind"], 1)
                    self.assertEqual(
                        next(w for w in data["warnings"] if w["code"] == "records-differ")["paths"], expected
                    )

    def test_off_branch_without_pulse_preserves_json_null(self):
        write_config(self.root, CONFIG.replace('[plan]\npulse = "Pulse"\n', ""))
        self.git("commit", "-qam", "turn off Pulse")
        self.git("checkout", "-qb", "step")
        code, out, err = self.cli("--json")
        self.assertEqual((code, out), (0, "null\n"))
        self.assertIn("checkout 0 commits behind", err)
        self.assertNotIn("Working tree records differ", err)

    def test_one_offs_are_not_plan_tasks(self):
        self.with_pulse((LINE.replace("{state}", "not started"),), one_offs=(("o1", "Release 1.0", False),))
        data = gather_status(self.root)
        self.assertEqual(data["progress"], {"completed": 1, "total": 3})
        self.assertNotIn("uncounted-tasks", [w["code"] for w in data["warnings"]])

    def test_nothing_claimed_rests(self):
        self.with_pulse(())
        self.write(pulse.render_section((), "pick the next fix"), TASKS.replace(" · `branch: fixes-1.0-m1`", ""))
        self.assertEqual(self.facts()["state"], "resting")

    def test_a_new_claim_not_yet_listed_skips_a_beat(self):
        self.with_pulse(())
        facts = self.facts()
        self.assertEqual(facts["state"], "skipped")
        self.assertEqual(facts["reasons"][0]["code"], "pulse-skipped")

    def test_finished_work_ticked_one_offs_and_no_next_flatline(self):
        finished = "- M0 Old work · Lead Model · `fixes-1.0-m0` · ready to merge (`TODO.md:3`)"
        tasks = TASKS.replace(
            "**M0 Old work:** · `assigned_to: lead`", "**M0 Old work:** · `assigned_to: lead` · `branch: fixes-1.0-m0`"
        )
        self.write(pulse.render_section((finished,), ""), tasks)
        facts = self.facts()
        self.assertEqual(facts["state"], "flatlined")
        messages = [reason["message"] for reason in facts["reasons"]]
        self.assertTrue(any("M0 is finished but still listed in the Pulse (TODO.md:3)" in m for m in messages))
        self.assertTrue(any("no Next line" in m for m in messages))
        self.with_pulse((LINE.replace("{state}", "not started"),), one_offs=(("o1", "Release 1.0", True),))
        self.assertIn("one-off o1 (Release 1.0) is ticked", self.facts()["reasons"][0]["message"])

    def test_a_hand_edit_is_reported(self):
        self.with_pulse((LINE.replace("{state}", "not started"),))
        path = self.root / "TODO.md"
        path.write_text(path.read_text(encoding="utf-8").replace("ship M1", "ship M1 today"), encoding="utf-8")
        codes = [reason["code"] for reason in self.facts()["reasons"]]
        self.assertEqual(codes, ["pulse-edited"])
        _, out, _ = run_cli("status", "--json", "--project", str(self.root))
        self.assertEqual(json.loads(out)["pulse"]["next"], "ship M1 today")

    def test_branch_states_follow_git(self):
        main = gather_snapshot(self.root).data["source"]["branch"]
        self.assertEqual(pulse.branch_state(self.root, "fixes-1.0-m1", main), "not started")
        self.git("branch", "fixes-1.0")
        self.git("checkout", "-q", "-b", "fixes-1.0-m1", "fixes-1.0")
        self.assertEqual(pulse.branch_state(self.root, "fixes-1.0-m1", main), "not started")
        (self.root / "work.txt").write_text("x", encoding="utf-8")
        self.git("add", "work.txt")
        self.git("commit", "-q", "-m", "work")
        self.assertEqual(pulse.branch_state(self.root, "fixes-1.0-m1", main), "in progress")
        self.git("checkout", "-q", "fixes-1.0")
        self.git("merge", "-q", "--no-ff", "-m", "merge m1", "fixes-1.0-m1")
        self.assertEqual(pulse.branch_state(self.root, "fixes-1.0-m1", main), "ready to merge")
        self.assertEqual(pulse.phase_branch("fixes-1.6.0-p3"), "fixes-1.6.0")

    def test_pack_revives_a_skipped_beat_and_journals_it(self):
        from sk8r import journal

        self.with_pulse(())
        code, out, err = run_cli("pack", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn("Revived the Pulse in TODO.md", out)
        self.assertEqual(self.facts()["state"], "beating")
        self.assertIn("Next:** ship M1", (self.root / "TODO.md").read_text(encoding="utf-8"))
        self.assertIn(f"{pulse.END}\n\n## Phase 1", (self.root / "TODO.md").read_text(encoding="utf-8"))
        entries = journal.read(self.root)[1]
        self.assertEqual([e["command"] for e in entries if e["kind"] == "modified"], ["sk8r pack"])

    def test_pack_revives_a_legacy_entry_with_a_duplicate_location(self):
        write_config(self.root, CONFIG.replace('name = "sample"', 'name = "sample"\nplan = ["TODO.md", "topic.md"]'))
        (self.root / "topic.md").write_bytes(
            "## Phase 1\n\n- [ ] Write the playbook · `assigned_to: lead` · `branch: fixes-1.0-playbook`\n".encode()
        )
        prefix = "# Plan\n\n## Pulse\n"
        suffix = "\n\n\nHandwritten intro with two blank lines above.  \n"
        entry = "- topic.md:3 Write the playbook · Lead Model · `fixes-1.0-playbook` · not started"
        old_entry = f"{entry} (`topic.md:3`)"
        rendered = pulse.render_section((old_entry,), "Choose a release date")
        path = self.root / "TODO.md"
        path.write_bytes((prefix + "\n".join(rendered[:-1]) + suffix).encode())

        self.assertEqual(self.facts()["state"], "skipped")
        self.assertEqual([reason["code"] for reason in self.facts()["reasons"]], ["pulse-skipped"])
        code, out, err = run_cli("pack", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn("Revived the Pulse", out)
        code, out, err = self.cli("--json")
        self.assertEqual(code, 0, err)
        facts = json.loads(out)
        self.assertEqual(facts["state"], "beating")
        self.assertEqual(facts["in_progress_entries"], [entry])
        self.assertEqual(facts["next"], "Choose a release date")
        self.assertTrue(path.read_bytes().endswith(pulse.END.encode() + suffix.encode()))

    def test_pack_leaves_a_hand_edited_pulse_alone(self):
        self.with_pulse(())
        path = self.root / "TODO.md"
        edited = path.read_text(encoding="utf-8").replace("ship M1", "ship M1 now")
        path.write_text(edited, encoding="utf-8")
        _, out, _ = run_cli("pack", "--project", str(self.root))
        self.assertIn("edited by hand, so it was not revived", out)
        self.assertEqual(path.read_text(encoding="utf-8"), edited)

    def test_step_new_refuses_while_flatlined(self):
        self.with_pulse((LINE.replace("{state}", "not started"),), nxt="")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a Pulse without Next")
        code, out, err = run_cli("step", "new", "fixes-1.0-m1", "--from", "main", "--project", str(self.root))
        self.assertNotEqual(code, 0, out)
        self.assertIn("Pulse check failed: flatlined. The Pulse has no Next line", out + err)
        self.assertNotIn("fixes-1.0-m1", self.git("branch", "--list"))

    def cli(self, *args: str) -> tuple[int, str, str]:
        return run_cli("pulse", "--project", str(self.root), *args)

    def test_cli_display_is_standalone_and_emoji_is_terminal_only(self):
        from sk8r.cli import main

        class Terminal(StringIO):
            def isatty(self) -> bool:
                return True

        def terminal_output(*args: str) -> str:
            out = Terminal()
            with redirect_stdout(out):
                self.assertEqual(main(["pulse", "--project", str(self.root), *args]), 0)
            return out.getvalue()

        self.with_pulse((LINE.replace("{state}", "not started"),))
        with mock.patch.dict(os.environ, {"TERM": "xterm"}):
            os.environ.pop("NO_COLOR", None)
            out = terminal_output()
            self.assertIn("💓", out)
            self.assertIn("M1 Fix it", out)
            self.assertNotIn("Progress:", out)
            self.assertNotIn("💓", terminal_output("--json"))
            os.environ["NO_COLOR"] = ""
            self.assertNotIn("💓", terminal_output())
            os.environ.pop("NO_COLOR")
            os.environ["TERM"] = "dumb"
            self.assertNotIn("💓", terminal_output())
        self.assertNotIn("💓", self.cli()[1])

    def test_next_initializes_the_configured_section_and_refuses_finished_work(self):
        path = self.root / "TODO.md"
        before = path.read_bytes()
        finished_line = next(i for i, line in enumerate(before.splitlines(), 1) if line.startswith(b"- [x]"))
        for text in ("Ship M0 now", "Finish Old work", f"Check TODO.md:{finished_line}", "", "new\nline"):
            with self.subTest(text=text):
                code, _, err = self.cli("next", text)
                self.assertEqual(code, 1, err)
                self.assertEqual(path.read_bytes(), before)
        code, _, err = run_cli("pulse", "next", "Ship M1", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn(b"## Pulse", path.read_bytes())
        self.assertEqual((self.facts()["state"], self.facts()["next"]), ("beating", "Ship M1"))

    def test_pulse_actions_keep_one_separator_and_preserve_the_plan_bytes(self):
        path = self.root / "TODO.md"
        title = b"\xef\xbb\xbf# Plan  \r\n"
        body = b"Intro with trailing spaces.  \r\n\r\n" + TASKS.encode().replace(b"\n", b"\r\n")
        end = pulse.END.encode()
        for separator in (b"", b"\r\n"):
            with self.subTest(separator=separator):
                path.write_bytes(title + separator + body)
                for args in (("next", "Ship M1"), ("next", "Try M1"), ("add", "Back up"), ("done", "o1"), ("adopt",)):
                    if args == ("adopt",):
                        path.write_bytes(path.read_bytes().replace(b"Try M1", b"Review M1"))
                    code, _, err = self.cli(*args)
                    self.assertEqual(code, 0, err)
                    written = path.read_bytes()
                    self.assertTrue(written.startswith(title))
                    self.assertEqual(written.partition(end)[2], b"\r\n\r\n" + body)
                    self.assertNotIn(b"\n", written.replace(b"\r\n", b""))
                for args in ((), ("--json",)):
                    before = path.read_bytes()
                    code, _, err = self.cli(*args)
                    self.assertEqual(code, 0, err)
                    self.assertEqual(path.read_bytes(), before)

    def test_one_offs_are_assigned_archived_and_reversible(self):
        from sk8r import journal

        path = self.root / "TODO.md"
        self.with_pulse((LINE.replace("{state}", "not started"),))
        before = path.read_bytes()
        self.assertEqual(self.cli("add", "Ship release", "--to", "unknown")[0], 1)
        self.assertEqual(self.cli("done", "o1")[0], 1)
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("o1", self.cli("add", "Ship release", "--to", "lead")[1])
        facts = json.loads(self.cli("--json")[1])
        self.assertEqual(
            facts["one_offs"], [{"id": "o1", "text": "Ship release", "assigned_to": "lead", "done": False}]
        )
        self.assertEqual(facts["state"], "beating")
        self.assertEqual(self.cli("done", "o1")[0], 0)
        self.assertEqual(json.loads(self.cli("--json")[1])["one_offs"], [])
        self.assertIn(b"**Completed one-offs**", path.read_bytes())
        self.assertIn(b"- [x] o1 Ship release", path.read_bytes())
        self.assertIn("o2", self.cli("add", "Check the website")[1])
        self.assertEqual(self.facts()["state"], "beating")
        self.git("branch", "fixes-1.0")
        self.git("branch", "fixes-1.0-m1")
        self.git(
            "update-ref", "refs/heads/fixes-1.0-m1", self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "M1")
        )
        self.assertEqual(self.facts()["state"], "skipped")
        self.assertEqual(run_cli("pack", "--project", str(self.root))[0], 0)
        self.assertIn(b"- [x] o1 Ship release", path.read_bytes())
        self.assertEqual(self.facts()["state"], "beating")
        self.assertEqual(
            [entry["command"] for entry in journal.read(self.root)[1]],
            ["sk8r pulse add", "sk8r pulse done", "sk8r pulse add", "sk8r pack"],
        )
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        self.assertEqual(path.read_bytes(), before)

    def test_adopt_refreshes_only_the_fingerprint_and_can_be_undone(self):
        path = self.root / "TODO.md"
        self.with_pulse((LINE.replace("{state}", "not started"),))
        before = path.read_bytes()
        original_marker = next(line for line in before.splitlines() if line.startswith(pulse.START.encode()))
        edited = before.replace(b"ship M1", b"ship M1 next week")
        path.write_bytes(edited)
        for args in (("next", "Review M1"), ("add", "Back up"), ("done", "o1")):
            with self.subTest(args=args):
                code, _, err = self.cli(*args)
                self.assertEqual(code, 1)
                self.assertIn("sk8r pulse adopt", err)
                self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(self.cli("adopt")[0], 0)
        adopted = path.read_bytes()
        new_marker = next(line for line in adopted.splitlines() if line.startswith(pulse.START.encode()))
        self.assertNotEqual(new_marker, original_marker)
        self.assertEqual(adopted, edited.replace(original_marker, new_marker))
        self.assertEqual(self.facts()["reasons"], [])
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        self.assertEqual(path.read_bytes(), edited)

    def test_adopt_refuses_invalid_edits_without_refreshing_the_fingerprint(self):
        path = self.root / "TODO.md"
        self.with_pulse((), one_offs=(("o1", "Ship release", False),))
        before = path.read_bytes()
        cases = (
            (b"ship M1", b"ship M0", "finished task M0"),
            (b"- [ ] o1 Ship release", b"- [ ] o1 Ship release\n- [ ] o1 Repeat", "unique"),
            (b"- [ ] o1 Ship release", b"- [x] o1 Ship release", "is ticked"),
            (b"- [ ] o1 Ship release", b"- [ ] invalid Ship release", "generated layout"),
        )
        for old, new, reason in cases:
            with self.subTest(reason=reason):
                edited = before.replace(old, new)
                path.write_bytes(edited)
                code, _, err = self.cli("adopt")
                self.assertEqual(code, 1)
                self.assertIn(reason, err)
                self.assertEqual(path.read_bytes(), edited)

    def test_edits_preserve_crlf_and_prose_outside_the_markers(self):
        path = self.root / "TODO.md"
        self.with_pulse(())
        text = path.read_text(encoding="utf-8").replace(pulse.END, f"{pulse.END}\n\nProject note.")
        path.write_bytes(text.replace("\n", "\r\n").encode())
        code, _, err = self.cli("next", "Review M1")
        self.assertEqual(code, 0, err)
        raw = path.read_bytes()
        self.assertIn(b"\r\nProject note.\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertEqual(self.facts()["state"], "beating")

    def test_disabled_project_and_step_branch_are_read_only(self):
        write_config(self.root, CONFIG.replace('[plan]\npulse = "Pulse"\n', ""))
        path = self.root / "TODO.md"
        before = path.read_bytes()
        self.assertEqual(self.cli("--json"), (0, "null\n", ""))
        self.assertIn("no Pulse", self.cli("next", "Review M1")[2])
        self.assertEqual(path.read_bytes(), before)
        self.git("switch", "-c", "step")
        self.assertEqual(json.loads(self.cli("--json")[1])["state"], "flatlined")
        self.assertIn("Switch to the records branch", self.cli("next", "Review M1")[2])
        self.assertEqual(path.read_bytes(), before)

    def test_failed_journal_write_restores_the_plan_and_allows_retry(self):
        path = self.root / "TODO.md"
        self.with_pulse(())
        before = path.read_bytes()
        with mock.patch("sk8r.journal.record", side_effect=OSError("journal unavailable")):
            code, _, err = self.cli("add", "Ship release")
        self.assertEqual(code, 1)
        self.assertIn("journal unavailable", err)
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("o1", self.cli("add", "Ship release")[1])
