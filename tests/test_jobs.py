"""Job identity and ordering through the CLI, using real records in temporary repositories."""

import hashlib
import json
import re
from datetime import datetime
from subprocess import CalledProcessError
from unittest import mock

from support import symlink_or_skip
from test_brief import CONFIG
from test_finish import GOOD, LOG, OPEN, PLAN, WATER, FinishCase
from test_taskcheck import LOCAL

STAMP = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d"
QUESTION = ".team/questions/0001.md"
NOTES = ".git/sk8r/briefs.json"


class JobTests(FinishCase):
    def state(self, done=(), given=(), waiting=()):
        data = self.status()
        actual = (
            [i["line"] for i in data.get("reported_done", [])],
            [i["line"] for i in data.get("no_result", [])],
            [i["line"] for i in data.get("questions", {}).get("open", [])],
        )
        self.assertEqual(actual, (list(done), list(given), list(waiting)))
        return data

    def report(self, task=WATER, *, again=False):
        code, out, err = self.finish(task)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("already reported" if again else "The task is reported as done.", out)

    def water(self):
        self.write("results/water.csv", GOOD)
        self.report()
        return (self.log() or b"").decode()

    def plan(self, text):
        self.write("TODO.md", text)
        self.git("commit", "-qm", "change the job", "--", "TODO.md")

    def question(self):
        code, out, err = self.cli("ask", WATER, "Which month?")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Saved as question", out)
        return (self.root / QUESTION).read_text(encoding="utf-8")

    def test_sequence_in_all_records_and_end_of_each_session(self):
        log = self.water()
        data = self.state(done=[5])
        job = hashlib.sha256(
            b'["1.1 Work out the water","bonsai-2:27b",["Write results/water.csv.",'
            b'"check: results/water.csv header flat,used","check: results/water.csv rows 2"],[]]'
        ).hexdigest()[:12]
        self.assertIn(f"- Job: {job}\n- Sequence: 1\n", log)
        self.assertRegex(data["reported_done"][0]["time"], STAMP)
        self.report(again=True)
        self.assertEqual(self.log(), log.encode())
        self.brief()
        self.state(given=[5])
        (note,) = json.loads((self.root / NOTES).read_text(encoding="utf-8"))
        self.assertEqual((note["job"], note["sequence"]), (job, 2))
        self.assertRegex(note["time"], STAMP)
        q = self.question()
        self.assertIn(f"- Job: {job}\n- Sequence: 3\n", q)
        self.assertRegex(q, "- Asked on: " + STAMP)
        self.state(waiting=[5])
        self.assertIn("no answer yet", self.refused())
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.state()
        q = (self.root / QUESTION).read_text(encoding="utf-8")
        self.assertIn("- Answer sequence: 4", q)
        self.assertRegex(q, "- Answered on: " + STAMP)
        self.report()
        self.state(done=[5])
        self.assertIn(b"- Sequence: 5\n", self.log() or b"")
        self.report(again=True)

    def test_sent_back_and_deleted_jobs(self):
        original = self.water()
        revised = PLAN.replace("Write results", "Correct the totals in results")
        self.plan(revised)
        self.state()
        self.brief()
        self.state(given=[5])
        self.report()
        self.state(done=[5])
        self.assertEqual(len(set(re.findall(rb"- Job: (.+)", self.log() or b""))), 2)
        self.plan("# Plan\n")
        self.state()
        self.plan(PLAN.replace("Work out the water", "Water again"))
        self.state()
        self.plan(PLAN)
        self.state(done=[5])
        self.report(again=True)
        self.assertTrue((self.log() or b"").startswith(original.encode()))

    def test_uncommitted_edits_do_not_start_a_job(self):
        self.water()
        self.write("TODO.md", PLAN.replace("Write results", "Correct results"))
        self.state(done=[5])

    def test_changing_task_permissions_starts_a_new_job(self):
        initial = PLAN.replace("`branch: phase-1-water`", "`branch: phase-1-water` · `may_create: one/**, two/**`")
        self.plan(initial)
        before = self.water()

        same_rights = initial.replace("one/**, two/**", "two/**, one/**, two/**").replace(
            "branch: phase-1-water", "branch: water"
        )
        self.plan(same_rights)
        self.state(done=[5])
        self.report(again=True)
        self.assertEqual(self.log(), before.encode())

        different_rights = same_rights.replace("one/**", "new/**")
        self.write("TODO.md", different_rights)
        self.state(done=[5])
        self.plan(different_rights)
        self.state()
        self.report()
        self.state(done=[5])
        self.assertEqual(len(set(re.findall(rb"- Job: (.+)", self.log() or b""))), 2)

    def test_status_warns_when_a_report_no_longer_passes_a_comparison(self):
        self.plan(
            PLAN.replace(
                "  check: results/water.csv rows 2\n",
                "  check: results/water.csv rows 2\n  check: results/water.csv same-as readings.csv flat\n",
            )
        )
        self.write("readings.csv", "flat,day\nA,1\nB,1\n")
        report = self.water()
        self.write("readings.csv", "flat,day\nA,2\nB,2\n")
        self.assertNotIn("comparison-failed", [w["code"] for w in self.state(done=[5])["warnings"]])

        self.write("readings.csv", "flat,day\nA,2\nC,2\n")
        data = self.state(done=[5])
        self.assertFalse(data["reported_done"][0]["changed_since"])
        (warning,) = [w for w in data["warnings"] if w["code"] == "comparison-failed"]
        self.assertEqual(warning["line"], 5)
        self.assertIn("readings.csv", warning["message"])
        self.assertIn("missing 'C'", warning["message"])
        self.assertIn("no longer passes its comparison", self.cli("status")[1])
        self.assertEqual(self.cli("check", WATER)[0], 1)

        (self.root / "readings.csv").unlink()
        (warning,) = [w for w in self.state(done=[5])["warnings"] if w["code"] == "comparison-failed"]
        self.assertIn("does not exist", warning["message"])
        self.assertEqual(self.log(), report.encode())

    def test_replacement_question_hides_old_report(self):
        self.water()
        self.plan(PLAN.replace("Write results", "Double-check results"))
        self.brief()
        self.state(given=[5])
        self.question()
        self.state(waiting=[5])
        self.assertIn("no answer yet", self.refused())
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.state()
        self.report()
        self.state(done=[5])

    def test_restoring_an_assignment_keeps_its_newer_brief_ahead_of_its_report(self):
        before = self.water()
        self.brief()
        self.plan(PLAN.replace("Work out the water", "Make a different table"))
        self.brief()
        self.state(given=[5])
        self.plan(PLAN)
        self.state(given=[5])
        self.assertEqual(self.log(), before.encode())

    def test_withdrawing_a_question_keeps_the_old_report_hidden(self):
        old_log = self.water()
        self.question()
        self.state(waiting=[5])
        code, _, err = self.cli("answer", "1", "Withdrawn. Start a fresh session.", "--from-owner")
        self.assertEqual((code, err), (0, ""))
        self.commit("withdraw question")
        self.assertIn("Withdrawn. Start a fresh session.", self.git("show", f"HEAD:{QUESTION}"))
        self.assertEqual(self.log(), old_log.encode())
        self.state()

    def test_renumbered_questions_from_a_merge_can_both_be_answered(self):
        self.water()
        self.commit("report")
        self.git("branch", "other")
        self.question()
        self.commit("ask about the month")
        self.git("switch", "other")
        self.assertEqual(self.cli("ask", WATER, "Which year?")[0], 0)
        self.commit("ask about the year")
        incoming = self.git("show", f"other:{QUESTION}")
        self.git("switch", "main")
        with self.assertRaises(CalledProcessError) as conflict:
            self.git("merge", "other")
        self.assertEqual(conflict.exception.returncode, 1)
        self.assertEqual(self.git("status", "--porcelain"), f"AA {QUESTION}")
        self.git("checkout", "--ours", "--", QUESTION)
        second = ".team/questions/0002.md"
        self.write(second, incoming.replace("# Question 1\n", "# Question 2\n", 1) + "\n")
        self.commit("keep both questions with distinct question numbers")
        self.assertIn("- Sequence: 2", self.git("show", f"HEAD:{second}"))

        self.assertEqual(self.state(waiting=[5])["questions"]["open"][0]["number"], 1)
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.assertEqual(self.state(waiting=[5])["questions"]["open"][0]["number"], 2)
        self.assertEqual(self.cli("answer", "2", "2026", "--from-owner")[0], 0)
        self.state()
        path = self.root / second
        answered = path.read_text(encoding="utf-8")
        self.assertIn("- Answer sequence: 4", answered)
        self.write(second, answered.replace("- Answer sequence: 4", "- Answer sequence: 3"))
        self.assertIn("job-sequence-tie", [w["code"] for w in self.state()["warnings"]])
        self.refused()

    def test_uncommitted_registry_does_not_hide_a_brief(self):
        self.brief()
        self.write("sk8r.toml", CONFIG)
        self.state(given=[5])

    def test_same_second_discard_and_reused_number(self):
        with mock.patch("sk8r.finish.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 5, 10, 22, 1)
            original = self.water()
            self.brief()
            (self.root / LOG).unlink()
            self.report()
        self.state(done=[5])
        self.assertIn("2026-12-05 10:22:01", original)
        self.assertIn(b"2026-12-05 10:22:01", self.log() or b"")
        self.assertIn(b"- Sequence: 3\n", self.log() or b"")
        self.question()
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.brief()
        (self.root / QUESTION).unlink()
        self.assertIn("- Sequence: 7", self.question())
        self.state(waiting=[5])

    def test_clock_goes_back(self):
        with mock.patch("sk8r.finish.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 5)
            self.water()
            clock.now.return_value = datetime(2026, 12, 4)
            self.brief()
            self.state(given=[5])
            clock.now.return_value = datetime(2026, 12, 3)
            self.report()
        self.assertIn(b"2026-12-03 00:00:00", self.log() or b"")
        self.state(done=[5])

    def test_no_note_and_legacy_files(self):
        self.water()
        self.state(done=[5])
        self.question()
        self.state(waiting=[5])
        self.assertFalse((self.root / NOTES).exists())
        for name in (QUESTION, LOG):
            path = self.root / name
            raw = path.read_text(encoding="utf-8")
            if name == QUESTION:
                raw = raw.replace("- Model: ", "- Asked by: ")
            path.write_text(re.sub(r"^- (?:Job|Sequence): .*\n", "", raw, flags=re.MULTILINE), encoding="utf-8")
        self.state()
        self.report()
        self.state(done=[5])
        self.assertIn(b"- Sequence: 1", (self.log() or b"").splitlines())

    def test_new_job_without_checks_needs_its_own_first_snapshot(self):
        self.brief(OPEN)
        self.write("notes/a.md", "first\n")
        self.report(OPEN)
        self.plan(PLAN.replace("- [ ] Cloud task", "  Redo this.\n- [ ] Cloud task"))
        self.state()
        self.assertIn("no note", self.refused(OPEN))
        self.brief(OPEN)
        self.state(given=[9])
        self.assertIn("no result is saved", self.refused(OPEN))
        self.write("notes/b.md", "second\n")
        self.report(OPEN)
        self.assertEqual(self.state(done=[9])["reported_done"][0]["results"], ["notes/b.md"])

    def test_reassignment_and_return_with_and_without_checks(self):
        self.write("sk8r.toml", CONFIG + LOCAL + LOCAL.replace("bonsai", "cedar"))
        self.git("commit", "-qm", "second local model", "--", "sk8r.toml")
        self.brief(OPEN)
        self.write("notes/a.md", "original\n")
        self.report(OPEN)
        self.water()
        self.plan(PLAN.replace("bonsai-2:27b", "cedar-2:27b"))
        self.state()
        self.assertIn("no note", self.refused(OPEN))
        self.brief()
        self.brief(OPEN)
        self.state(given=[5, 9])
        self.assertIn("no result is saved", self.refused(OPEN))
        self.report()
        self.state(done=[5], given=[9])
        self.plan(PLAN.replace("bonsai-2:27b", "gpt-6.1-sol"))
        self.brief()
        self.state()
        self.assertIn("for local models", self.refused())
        self.plan(PLAN)
        self.state(done=[5, 9])
        self.brief()
        self.report()
        self.state(done=[5, 9])

    def test_duplicate_title_hides_open_question_and_all_outcomes(self):
        self.water()
        self.question()
        self.plan(PLAN + "- [ ] 1.1 Work out the water · `assigned_to: bonsai-2:27b`\n")
        data = self.state()
        self.assertEqual(len([w for w in data["warnings"] if w["code"] == "title-twice"]), 2)
        self.assertIn("same title", self.refused())

    def test_job_and_recorded_model_are_independent_conditions(self):
        self.water()
        path = self.root / LOG
        self.write(LOG, path.read_text(encoding="utf-8").replace("- Model: bonsai-2:27b", "- Model: cedar"))
        self.state()
        self.report()
        self.assertIn(b"- Sequence: 2", self.log() or b"")
        self.state(done=[5])

    def test_tied_sequence_warns_and_hides_all_three(self):
        self.water()
        q = self.question()
        self.write(QUESTION, q.replace("- Sequence: 2", "- Sequence: 1"))
        data = self.state()
        self.assertIn(("job-sequence-tie", 5), [(w["code"], w["line"]) for w in data["warnings"]])
        self.refused()

    def test_answer_uses_highest_sequence_in_another_local_log(self):
        self.write("sk8r.toml", CONFIG + LOCAL + LOCAL.replace("bonsai", "cedar"))
        self.git("commit", "-qm", "second local log", "--", "sk8r.toml")
        original = self.water()
        self.question()
        # A log from another checkout arrives after the question. Its model field names the original writer.
        self.write(".team/logs/builder-cedar.md", original.replace("- Sequence: 1", "- Sequence: 12"))
        self.commit("bring in a later report")
        self.state(waiting=[5])  # an open question of the job outranks whatever came after it
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.assertIn("- Answer sequence: 13", (self.root / QUESTION).read_text(encoding="utf-8"))
        self.state()
        self.report()
        self.assertIn(b"- Sequence: 14", self.log() or b"")
        self.state(done=[5])

    def test_answer_with_unreadable_registry_preserves_the_question(self):
        self.water()
        original = self.question()
        self.write("sk8r.toml", "[project")
        code, _, err = self.cli("answer", "1", "May", "--from-owner")
        self.assertEqual(code, 1)
        self.assertIn("sk8r.toml", err)
        self.assertEqual((self.root / QUESTION).read_text(encoding="utf-8"), original)
        self.write("sk8r.toml", CONFIG + LOCAL)
        self.state(waiting=[5])

    def test_filled_refuses_each_space_only_row(self):
        self.plan(PLAN.replace("header flat,used", "filled").replace("rows 2", "rows 1"))
        for content in ('n\n" "\n', "n\n  \n"):
            with self.subTest(content=content):
                self.write("results/water.csv", content)
                err = self.refused()
                self.assertIn("1 of 2 checks failed", err)
                self.assertIn("row 1 has nothing in n", err)
                self.state()
                self.assertIsNone(self.log())

    def test_open_question_outranks_a_brief_given_on_another_branch(self):
        self.water()
        self.question()
        self.commit("an open question")
        self.git("switch", "-qc", "elsewhere")
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.commit("answered here")
        self.brief()
        self.state(given=[5])
        self.git("switch", "-q", "main")
        self.state(waiting=[5])
        self.assertIn("no answer yet", self.refused())

    def test_a_question_or_report_missing_a_line_is_damaged(self):
        cases = (
            (QUESTION, r"- Job: .*\n", "question-invalid"),
            (QUESTION, r"- Sequence: .*\n", "question-invalid"),
            (LOG, r"- Job: .*\n", "log-invalid"),
            (LOG, r"(- Sequence: )1", "log-invalid"),
        )
        for name, line, warning in cases:
            with self.subTest(name=name, line=line):
                self.setUp()
                self.water()
                self.question()
                path = self.root / name
                path.write_text(
                    re.sub(line, r"\1typo" if "(" in line else "", path.read_text(encoding="utf-8")), encoding="utf-8"
                )
                self.unreadable(warning)

    def test_status_with_a_broken_committed_registry_prints_as_in_1_3_0(self):
        self.water()
        self.write("sk8r.toml", "[project")
        self.git("commit", "-qm", "broken registry", "--", "sk8r.toml")
        self.write("sk8r.toml", CONFIG + LOCAL)
        code, out, err = self.cli("status", "--json")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertIn("jobs-unread", [w["code"] for w in data["warnings"]])
        self.assertNotIn("reported_done", data)
        self.assertEqual(self.cli("status")[0], 0)

    def test_oversized_sequences_are_damaged_records(self):
        log = self.water()
        question = self.question()
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        answered = (self.root / QUESTION).read_text(encoding="utf-8")
        cases = (
            (LOG, log, "Sequence", "log-invalid"),
            (QUESTION, question, "Sequence", "question-invalid"),
            (QUESTION, answered, "Answer sequence", "question-invalid"),
        )
        for name, original, field, warning in cases:
            with self.subTest(name=name, field=field):
                self.write(LOG, log)
                self.write(QUESTION, question)
                self.write(name, re.sub(rf"- {field}: [0-9]+", f"- {field}: " + "9" * 5000, original))
                code, out, err = self.cli("status", "--json")
                self.assertEqual((code, err), (0, ""))
                self.assertIn(warning, [w["code"] for w in json.loads(out)["warnings"]])
                code, out, err = self.cli("status")
                self.assertEqual((code, err), (0, ""))
                self.assertIn(f"{warning} L5: ", out)
                self.assertIn("cannot be read", self.refused())
                for args in (("brief", WATER), ("ask", WATER, "Which month?"), ("answer", "1", "May", "--from-owner")):
                    code, _, err = self.cli(*args)
                    self.assertEqual(code, 1)
                    self.assertIn("cannot be read", err)

    def test_oversized_entry_numbers_and_question_lines_are_damaged_records(self):
        log = self.water()
        question = self.question()
        legacy_log = "# Work log\n\n## 1. Earlier work\n"
        cases = (
            (QUESTION, question, "# Question 1", "# Question ", "question-invalid"),
            (QUESTION, question, "- Place: TODO.md:5", "- Place: TODO.md:", "question-invalid"),
            (LOG, log, "## 1.", "## ", "log-invalid"),
            (LOG, legacy_log, "## 1.", "## ", "log-invalid"),
        )
        for name, original, field, prefix, warning in cases:
            with self.subTest(name=name, field=field, legacy=original == legacy_log):
                self.write(LOG, log)
                self.write(QUESTION, question)
                suffix = "." if name == LOG else ""
                self.write(name, original.replace(field, prefix + "9" * 5000 + suffix))
                code, out, err = self.cli("status", "--json")
                self.assertEqual((code, err), (0, ""))
                self.assertIn(warning, [w["code"] for w in json.loads(out)["warnings"]])
                code, out, err = self.cli("status")
                self.assertEqual((code, err), (0, ""))
                self.assertIn(f"{warning} L5: ", out)
                self.assertIn("cannot be read", self.refused())

    def test_nine_digit_sequences_are_readable_and_writers_stop_at_the_limit(self):
        log = self.water()
        self.write(LOG, log.replace("- Sequence: 1\n", "- Sequence: 999999999\n"))
        self.state(done=[5])
        self.report(again=True)
        self.write(LOG, log.replace("- Sequence: 1\n", "- Sequence: 999999998\n"))
        question = self.question()
        self.assertIn("- Sequence: 999999999\n", question)
        self.state(waiting=[5])
        code, _, err = self.cli("answer", "1", "May", "--from-owner")
        self.assertEqual(code, 1)
        self.assertIn("sequence limit", err)
        self.assertEqual((self.root / QUESTION).read_text(encoding="utf-8"), question)

    def unreadable(self, warning):
        data = self.state()
        self.assertIn((warning, 5), [(w["code"], w["line"]) for w in data["warnings"]])
        self.refused()
        self.assertEqual(self.cli("ask", WATER, "Which month?")[0], 1)

    def test_unreadable_log(self):
        self.water()
        self.question()
        (self.root / LOG).write_bytes(b"\xff")
        self.unreadable("log-invalid")

    def test_unreadable_questions(self):
        self.water()
        self.brief()
        symlink_or_skip(self, self.root / ".team/questions", self.root / "missing", directory=True)
        self.unreadable("question-invalid")
