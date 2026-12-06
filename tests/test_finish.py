"""Step 11.1a: `sk8r finish`, the message for local models and what `sk8r status` shows, in temporary repositories."""

import json
import os
import threading
import time
import tomllib
import tracemalloc
from pathlib import Path
from unittest import mock, skipUnless

from support import run_cli, symlink_or_skip
from test_brief import CONFIG, RepoCase
from test_taskcheck import LOCAL

from sk8r import finish as module
from sk8r.config import ConfigError, parse_config
from sk8r.finish import COMPLETE, digest
from sk8r.jobs import read_notes, read_reports
from sk8r.plan import parse_plan
from sk8r.questions import answer, ask, read_questions
from sk8r.safewrite import LOCK, SafeWriteError, locked
from sk8r.signs import FINISHED

PLAN = (
    "# Plan\n\n"
    "## Phase 1: water\n\n"
    "- [ ] **1.1 Work out the water** · `assigned_to: bonsai-2:27b` · `branch: phase-1-water`\n"
    "  Write results/water.csv.\n"
    "  check: results/water.csv header flat,used\n"
    "  check: results/water.csv rows 2\n"
    "- [ ] No checks · `assigned_to: bonsai-2:27b` · `may_create: notes/**`\n"
    "- [ ] Cloud task · `assigned_to: gpt-6.1-sol`\n"
    "- [x] Ticked · `assigned_to: bonsai-2:27b`\n"
    "- [ ] Broken · `assigned_to: bonsai-2:27b`\n"
    "  check: results/a.csv rows two\n"
)
WATER, OPEN, CLOUD, TICKED, BROKEN = "TODO.md:5", "TODO.md:9", "TODO.md:10", "TODO.md:11", "TODO.md:12"
LOG = ".team/logs/builder-bonsai.md"
GOOD = "flat,used\nA,12\nB,9\n"


def config(text):
    return parse_config(tomllib.loads(text), source=Path("sk8r.toml"))


class FinishCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.write("sk8r.toml", CONFIG + LOCAL)
        self.write("TODO.md", PLAN)
        self.write("readings.txt", "A 12\nB 9\n")
        self.commit("water")

    def cli(self, *args):
        return run_cli(*args, "--project", str(self.root))

    def finish(self, task=WATER, *text):
        return self.cli("finish", task, *(text or ("Worked out the water.",)))

    def refused(self, *args):
        before = self.log()
        code, out, err = self.finish(*args)
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("Not finished"), err)
        self.assertNotIn("session is complete", err)
        self.assertEqual(self.log(), before)
        return err

    def reports(self):
        return read_reports(self.root, config(CONFIG + LOCAL))[0]

    def log(self):
        path = self.root / LOG
        return path.read_bytes() if path.exists() else None

    def brief(self, task=WATER):
        code, out, _ = self.cli("brief", task)
        self.assertEqual(code, 0)
        return out

    def status(self):
        return json.loads(self.cli("status", "--json")[1])


class FinishTests(FinishCase):
    def test_result_is_shown_and_logged_and_nothing_else_changes(self):
        self.write("results/water.csv", GOOD)
        code, out, err = self.finish(WATER, "Worked out", "the\nwater.\x1b[31m")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out,
            "results/water.csv is saved (3 lines):\n  flat,used\n  A,12\n  B,9\n"
            f"All 2 checks passed. The task is reported as done. {COMPLETE}\n",
        )
        log = (self.log() or b"").decode()
        self.assertRegex(
            log,
            r"\A# Work log: Bonsai 2 27B \(bonsai-2:27b\)\n\nEntries are added and never changed\.\n\n"
            r"## 1\. \d{4}-\d\d-\d\d \d\d:\d\d:\d\d: 1\.1 Work out the water\n\n- Reported as: done\n- Model: bonsai-2:27b\n- Task: TODO\.md:5\n- Job: [0-9a-f]{12}\n- Sequence: 1\n"
            r"- Result: results/water\.csv \(sha256 [0-9a-f]{12}\)\n- What was done: Worked out the water\. \[31m\n\Z",
        )
        self.assertEqual(self.git("status", "--porcelain", "-uall").splitlines(), [f"?? {LOG}", "?? results/water.csv"])
        self.assertRegex(out, FINISHED.output)

    def test_second_run_says_so_and_a_new_result_is_a_new_entry(self):
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        first = self.log() or b""
        code, out, _ = self.finish(WATER, "Again.")
        self.assertEqual((code, out), (0, f"This result is already reported as done. {COMPLETE}\n"))
        self.assertEqual(self.log(), first)
        self.write("results/water.csv", GOOD.replace("9", "8"))
        self.assertEqual(self.finish(WATER, "Corrected B.")[0], 0)
        self.assertTrue((self.log() or b"").startswith(first))
        self.assertIn(b"\n\n## 2. ", self.log() or b"")

    def test_failed_checks_and_missing_results(self):
        err = self.refused()
        self.assertIn("2 of 2 checks failed", err)
        self.assertIn('sk8r ask TODO.md:5 "your question"', err)
        self.write("results/water.csv", "flat,used\nA,12\n")
        self.assertIn("1 of 2 checks failed", self.refused())
        self.assertIn("Only the lead can correct that", self.refused(BROKEN))

    def test_task_without_checks(self):
        self.brief(OPEN)
        self.assertIn("no result is saved", self.refused(OPEN))
        self.write("elsewhere.txt", "x")
        self.assertIn("New files belong in results/**, notes/**", self.refused(OPEN))
        self.write("notes/a.md", "\n".join(f"line {n}" for n in range(14)) + "\n")
        self.write("readings.txt", "A 13\n")
        code, out, _ = self.finish(OPEN)
        self.assertEqual(code, 0)
        self.assertIn("notes/a.md is saved (14 lines)", out)
        self.assertIn("  line 9\n  ... and 4 more", out)
        self.assertIn("readings.txt is saved", out)
        self.assertNotIn("checks passed", out)
        self.assertIn(b"- Also new or changed: elsewhere.txt\n", self.log() or b"")

    def test_result_of_an_earlier_session_counts_and_an_older_file_does_not(self):
        self.write("notes/older.md", "from before\n")
        self.brief(OPEN)
        self.assertIn("no result is saved", self.refused(OPEN))
        self.write("notes/a.md", "done\n")
        self.write("readings.txt", "A 13\n")
        self.brief(OPEN)
        self.assertEqual(self.finish(OPEN)[0], 0)
        self.assertEqual({name for name, _ in self.reports()[0].results}, {"notes/a.md", "readings.txt"})

    def test_a_file_that_is_as_before_the_first_session_is_no_result(self):
        self.write("notes/older.md", "from before\n")
        self.brief(OPEN)
        self.write("notes/older.md", "changed\n")
        self.brief(OPEN)
        self.write("notes/older.md", "from before\n")
        self.assertIn("no result is saved", self.refused(OPEN))

    def test_without_a_note_only_checks_can_tell_the_result(self):
        self.write("notes/older.md", "from before\n")
        with mock.patch.object(module, "replace_file", side_effect=SafeWriteError("not allowed here")):
            code, _, err = self.cli("brief", OPEN)
            self.assertEqual(code, 0)
            self.assertIn("warning [note-not-saved]", err)
            self.assertIn("not allowed here", err)
            codes = [w["code"] for w in json.loads(self.cli("brief", OPEN, "--json")[1])["warnings"]]
            self.assertIn("note-not-saved", codes)
        self.assertIn("no note of when this task was given out", self.refused(OPEN))
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish(WATER)[0], 0)

    def test_content_after_a_lot_of_space_counts(self):
        self.brief(OPEN)
        self.write("notes/a.md", " " * 70_000 + "content\n")
        self.assertEqual(self.finish(OPEN)[0], 0)

    def test_empty_files_and_links_are_no_result(self):
        self.brief(OPEN)
        self.write("notes/a.md", " \n")
        self.assertIn("no file with content", self.refused(OPEN))
        (self.tmp / "private.txt").write_text("private", encoding="utf-8")
        symlink_or_skip(self, self.root / "notes/link.md", self.tmp / "private.txt", directory=False)
        self.assertIn("no file with content", self.refused(OPEN))
        self.write("notes/water.csv", GOOD)
        (self.root / "results").mkdir()
        symlink_or_skip(self, self.root / "results/water.csv", self.root / "notes/water.csv", directory=False)
        self.assertIn("results/water.csv cannot be the result", self.refused())

    @skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_a_pipe_is_not_opened(self):
        (self.root / "readings.txt").unlink()
        os.mkfifo(self.root / "readings.txt")  # pyright: ignore[reportAttributeAccessIssue]  # not on Windows
        self.assertEqual(digest(self.root / "readings.txt"), "")
        self.brief(OPEN)
        self.refused(OPEN)

    def test_open_question_ticked_task_other_models_and_empty_words(self):
        self.write("results/water.csv", GOOD)
        self.assertIn("for local models", self.refused(CLOUD))
        self.assertIn("already ticked off", self.refused(TICKED))
        self.assertIn("is empty", self.refused(WATER, "  "))
        self.assertIn("example words", self.refused(WATER, "what you did, in one or two sentences"))
        self.assertIn("no task at TODO.md:99", self.refused("99"))
        self.assertEqual(self.cli("ask", WATER, "Which month?")[0], 0)
        self.assertIn("question 1 about this task has no answer yet", self.refused())
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.assertEqual(self.finish()[0], 0)

    def test_changed_records_are_refused_and_left_alone(self):
        self.write("results/water.csv", GOOD)
        self.write("TODO.md", PLAN.replace("- [ ] **1.1", "- [x] **1.1"))
        self.write(".team/logs/builder-sol.md", "x\n")
        err = self.refused()
        self.assertIn(".team/logs/builder-sol.md", err)
        self.assertIn("TODO.md", err)
        self.assertIn("undo only your own changes", err)
        self.assertNotIn("git restore", err)
        self.assertIn("- [x] **1.1", (self.root / "TODO.md").read_text(encoding="utf-8"))

    def test_changes_from_before_the_brief_are_not_blamed(self):
        self.write("TODO.md", PLAN + "\nA note of the lead.\n")
        self.brief()
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.write("TODO.md", PLAN + "\nAnother one.\n")
        self.write("results/water.csv", GOOD.replace("9", "8"))
        self.assertIn("TODO.md", self.refused())

    def test_a_record_stays_protected_when_a_check_names_it(self):
        self.write("TODO.md", PLAN.replace("header flat,used\n", "header flat,used\n  check: TODO.md exists\n"))
        self.commit("check the plan too")
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.write("results/water.csv", GOOD.replace("9", "8"))
        self.write("TODO.md", (self.root / "TODO.md").read_text(encoding="utf-8") + "\nMine.\n")
        self.assertIn("these files belong to the lead and are not as they were: TODO.md", self.refused())

    def test_a_removed_draft_is_noticed_and_a_committed_one_is_not_blamed(self):
        self.write("TODO.md", PLAN + "\nA draft of the lead.\n")
        self.brief()
        self.write("results/water.csv", GOOD)
        self.write("TODO.md", PLAN)
        self.assertEqual(self.git("status", "--porcelain", "TODO.md"), "")
        self.assertIn("TODO.md", self.refused())
        self.write("TODO.md", PLAN + "\nA draft of the lead, corrected.\n")
        self.git("add", "TODO.md")
        self.git("commit", "-qm", "the lead's plan")
        self.assertEqual(self.finish()[0], 0)

    def test_a_result_that_changes_during_the_check_is_refused(self):
        self.write("results/water.csv", GOOD)
        real = module.check_task

        def swap(*args):
            tested = real(*args)
            self.write("results/water.csv", "wrong\n")
            return tested

        with mock.patch.object(module, "check_task", swap):
            self.assertIn("results/water.csv changed while sk8r was looking at it", self.refused())

    def test_a_compared_file_that_changes_during_the_check_is_refused(self):
        same = "  check: results/water.csv same-as flats.csv flat\n"
        self.write("TODO.md", PLAN.replace("  check: results/water.csv rows 2\n", same))
        self.write("flats.csv", "flat\nA\nB\n")
        self.commit("compare the flats")
        self.write("results/water.csv", GOOD)
        real = module.check_task

        def swap(*args):
            tested = real(*args)
            self.write("flats.csv", "flat\nA\nC\n")
            return tested

        with mock.patch.object(module, "check_task", swap):
            self.assertIn("flats.csv changed while sk8r was looking at it", self.refused())

    def test_an_unreadable_question_stops_the_session(self):
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.cli("ask", WATER, "Which month?")[0], 0)
        with (self.root / ".team/questions/0001.md").open("a", encoding="utf-8") as handle:
            handle.write("One more line.\n")
        err = self.refused()
        self.assertIn(".team/questions/0001.md cannot be read", err)
        self.assertIn("Stop now", err)

    def test_commands_at_the_same_time_lose_nothing(self):
        self.brief(OPEN)
        self.write("results/water.csv", GOOD)
        self.write("notes/a.md", "done\n")
        settings = config(CONFIG + LOCAL)
        plan = parse_plan(PLAN, settings)
        water, open_task = (next(t for t in plan.tasks if t.line == line) for line in (5, 9))

        def together(*calls):
            results = []

            def run(call):
                try:
                    results.append(call())
                except ValueError as exc:
                    results.append(exc)

            def slow(*args):
                time.sleep(0.3)  # long enough for the other one to read the old state, if nothing stops it
                return real(*args)

            with mock.patch("sk8r.finish.replace_file", slow), mock.patch("sk8r.questions.replace_file", slow):
                threads = [threading.Thread(target=run, args=(call,)) for call in calls]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
            return results

        real = module.replace_file
        together(
            *(lambda t=t: module.finish(self.root, settings, plan, "TODO.md", t, "Done.") for t in (water, open_task))
        )
        self.assertEqual({r.title for r in self.reports()}, {"1.1 Work out the water", "No checks"})
        asked = together(
            *(lambda t=t: ask(self.root, settings, plan, "TODO.md", t, "Which?") for t in (water, open_task))
        )
        self.assertEqual(sorted(item.number for item, _ in asked), [1, 2])
        self.assertEqual(len(read_questions(self.root).items), 2)
        answers = together(*(lambda a=a: answer(self.root, 1, a, None) for a in ("May", "June")))
        self.assertEqual(sum(isinstance(a, ValueError) for a in answers), 1)
        self.assertFalse((self.root / LOCK).exists())

    def test_the_lock_is_given_back(self):
        busy = self.assertRaisesRegex(SafeWriteError, "another sk8r command")
        with locked(self.root), busy, locked(self.root, wait=0):
            pass
        with locked(self.root, wait=0):
            pass
        self.assertEqual(self.git("status", "--porcelain"), "")

    @skipUnless(os.name == "nt", "the part for Windows")
    def test_windows_waits_for_the_folder_from_wsl(self):
        path = self.root / LOCK
        path.mkdir()
        with self.assertRaises(SafeWriteError), locked(self.root, wait=0):
            pass
        self.assertTrue(path.is_dir())

    @skipUnless(os.name == "posix", "the part for WSL")
    def test_wsl_and_windows_use_one_file(self):
        with mock.patch("sk8r.safewrite._WSL", True):
            path = self.root / LOCK
            with locked(self.root, wait=0):
                self.assertTrue(path.is_dir())  # Windows cannot create its file then
            self.assertFalse(path.exists())
            path.write_bytes(b"")  # Windows has the lock
            with self.assertRaises(SafeWriteError), locked(self.root, wait=0):
                pass
            self.assertTrue(path.is_file())
            path.unlink()
            path.mkdir()  # left by a command that was killed
            with locked(self.root, wait=0):
                pass
            self.assertFalse(path.exists())

    def test_long_result_is_shown_without_loading_it(self):
        self.write("notes/a.md", "x\n" * 1_000_000 + "end")
        tracemalloc.start()
        try:
            shown = module._shown(self.root, "notes/a.md")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertTrue(shown.startswith("notes/a.md is saved (1000001 lines):\n  x\n"))
        self.assertTrue(shown.endswith("  x\n  ... and 999991 more"))
        self.assertLess(peak, 8_000_000)

    @skipUnless(os.name == "posix", "Windows does not allow such names")
    def test_a_name_with_a_line_break_stays_one_entry(self):
        self.brief(OPEN)
        name = "notes/two\nlines.md"
        self.write(name, "done\n")
        self.assertEqual(self.finish(OPEN)[0], 0)
        self.assertEqual([found for found, _ in self.reports()[0].results], [name])
        self.assertIn('"notes/two\\nlines.md"', self.cli("status")[1])
        self.assertNotIn("changed since", self.cli("status")[1])

    def test_log_that_cannot_be_used(self):
        self.write("results/water.csv", GOOD)
        path = self.root / LOG
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xff\xfe")
        self.assertIn("cannot be read", str(read_reports(self.root, config(CONFIG + LOCAL))[1]))
        self.assertIn("is not UTF-8 text", self.refused())
        self.assertIn("log-invalid", {w["code"] for w in self.status()["warnings"]})

    def test_linked_folder_is_refused(self):
        self.write("results/water.csv", GOOD)
        outside = self.root / "other"
        outside.mkdir()
        (self.root / ".team").mkdir()
        symlink_or_skip(self, self.root / LOG.rsplit("/", 1)[0], outside, directory=True)
        self.assertIn("is a link", self.finish()[2])
        self.assertEqual(list(outside.iterdir()), [])

    def test_windows_line_endings_stay(self):
        self.write("results/water.csv", GOOD)
        path = self.root / LOG
        path.parent.mkdir(parents=True)
        path.write_bytes(b"# My log\r\n\r\n## 4. earlier\r\n")
        self.assertEqual(self.finish()[0], 0)
        log = self.log() or b""
        self.assertTrue(log.startswith(b"# My log\r\n\r\n## 4. earlier\r\n\r\n## 5. "))
        self.assertEqual(log.count(b"\n"), log.count(b"\r\n"))
        self.assertEqual(len(read_reports(self.root, config(CONFIG + LOCAL))[0]), 1)


class BriefTests(FinishCase):
    def test_message_has_no_git_steps_and_ends_with_the_command(self):
        code, out, err = self.cli("brief", OPEN)
        self.assertEqual((code, err), (0, ""))  # nothing is missing: no claim, base, checks or email is needed
        for text in ("Co-Authored-By", "[HANDOFF]", "<to fill", "Branch:", "Merge main", "Checks before every commit"):
            self.assertNotIn(text, out)
        self.assertIn("Don't use Git to commit", out)
        self.assertIn('`sk8r finish TODO.md:9 "what you did, in one or two sentences"`', out)
        self.assertIn("Create files only in: results/**, notes/**.", out)
        cloud = self.brief(CLOUD)
        self.assertIn("Co-Authored-By", cloud)
        self.assertNotIn("sk8r finish", cloud)

    def test_commands_for_a_plan_with_a_space_in_its_name(self):
        self.git("mv", "TODO.md", "My plan.md")
        self.write("sk8r.toml", (CONFIG + LOCAL).replace("[project]\n", '[project]\nplan = "My plan.md"\n', 1))
        self.commit("move the plan")
        out = self.brief("5")
        self.assertIn('`sk8r finish 5 "', out)
        self.assertIn('`sk8r ask 5 "your question"`', out)
        self.assertIn('`sk8r ask 5 "your question"`', self.refused("5"))
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish("5")[0], 0)

    def test_a_linked_folder_in_git_is_not_written_through(self):
        outside = self.tmp / "other"
        outside.mkdir()
        (outside / "briefs.json").write_text("[]", encoding="utf-8")
        symlink_or_skip(self, self.root / ".git/sk8r", outside)
        code, out, err = self.cli("brief", WATER)
        self.assertEqual(code, 0, err)
        self.assertIn("Work out the water", out)
        self.assertIn("note-not-saved", err)
        self.assertIn("sk8r does not write through links", err)
        self.assertEqual((outside / "briefs.json").read_text(encoding="utf-8"), "[]")
        self.assertEqual(list(outside.iterdir()), [outside / "briefs.json"])
        for team_exists in (False, True):
            if team_exists:
                (self.root / ".team").mkdir()
            status = self.status()
            self.assertIn("progress", status)
            self.assertTrue(
                any(
                    w["code"] == "notes-unread"
                    and str(outside) not in w["message"]
                    and "sk8r does not write through links" in w["message"]
                    for w in status["warnings"]
                )
            )

    def test_status_shows_given_out_reported_and_changed_tasks(self):
        self.assertNotIn("no_result", self.status())
        self.brief(CLOUD)
        self.assertEqual(read_notes(self.root), [])
        self.brief()
        self.assertEqual([item["line"] for item in self.status()["no_result"]], [5])
        self.assertIn("Given out, no result yet", self.cli("status")[1])
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        data = self.status()
        self.assertNotIn("no_result", data)
        self.assertEqual(data["reported_done"][0]["results"], ["results/water.csv"])
        self.assertEqual(data["reported_done"][0]["changed_since"], [])
        self.write("results/water.csv", "gone wrong\n")
        out = self.cli("status")[1]
        self.assertIn("Reported done, waiting for the lead:\n  L5: 1.1 Work out the water | bonsai-2:27b", out)
        self.assertIn("changed since then: results/water.csv", out)
        self.brief()  # the lead sends it back
        data = self.status()
        self.assertEqual([item["line"] for item in data["no_result"]], [5])
        self.assertNotIn("reported_done", data)

    def reassign(self, model):
        """The lead gives both of Bonsai's open tasks to another model."""
        self.write("sk8r.toml", CONFIG + LOCAL + LOCAL.replace("bonsai", "cedar").replace("Bonsai 2 27B", "Cedar"))
        self.write("TODO.md", "".join(PLAN.replace("bonsai-2:27b", model, 3)))
        self.git("add", "sk8r.toml", "TODO.md")
        self.git("commit", "-qm", "reassigned")

    def test_a_report_does_not_count_for_the_next_model(self):
        self.brief()
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.reassign("cedar-2:27b")
        self.assertFalse({"no_result", "reported_done"} & set(self.status()))
        self.brief()
        self.assertEqual([item["model"] for item in self.status()["no_result"]], ["cedar-2:27b"])
        code, out, _ = self.finish(WATER, "Looked at it again.")
        self.assertEqual(code, 0)
        self.assertNotIn("already reported", out)
        self.assertIn("Looked at it again.", (self.root / ".team/logs/builder-cedar.md").read_text(encoding="utf-8"))
        self.assertEqual([item["model"] for item in self.status()["reported_done"]], ["cedar-2:27b"])
        self.reassign("gpt-6.1-sol")
        self.assertFalse({"no_result", "reported_done"} & set(self.status()))

    def test_the_same_result_after_a_new_brief_ends_that_session(self):
        for task, name in ((WATER, "results/water.csv"), (OPEN, "notes/a.md")):
            with self.subTest(task=task):
                self.brief(task)
                self.write(name, GOOD)
                self.assertEqual(self.finish(task)[0], 0)
                self.assertFalse(self.status()["reported_done"][-1]["same_as_before"])
                self.brief(task)
                code, out, _ = self.finish(task, "It was right.")
                self.assertEqual(code, 0)
                self.assertIn("The task is reported as done.", out)
                data = self.status()
                self.assertNotIn("no_result", data)
                self.assertEqual(data["reported_done"][-1]["summary"], "It was right.")
                self.assertTrue(data["reported_done"][-1]["same_as_before"])
                self.assertIn("the same result as in an earlier report", self.cli("status")[1])
                self.assertIn("already reported", self.finish(task, "Again.")[1])
                self.assertEqual(len([r for r in self.reports() if r.results[0][0] == name]), 2)

    def test_a_discarded_log_does_not_hide_the_next_report(self):
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.brief()
        (self.root / LOG).unlink()
        self.assertIn("no_result", self.status())
        self.assertEqual(self.finish(WATER, "Once more.")[0], 0)
        data = self.status()
        self.assertNotIn("no_result", data)
        self.assertEqual([item["summary"] for item in data["reported_done"]], ["Once more."])

    def test_a_task_that_comes_back_to_its_first_model(self):
        self.brief()
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        for model in ("cedar-2:27b", "gpt-6.1-sol", "bonsai-2:27b"):
            self.reassign(model)
        self.brief()
        self.assertIn("no_result", self.status())
        self.assertIn("The task is reported as done.", self.finish()[1])
        self.assertNotIn("no_result", self.status())

    def test_a_log_names_the_model_of_each_report(self):
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.write("sk8r.toml", (CONFIG + LOCAL).replace("bonsai-2:27b", "cedar-2:27b"))  # the same table and log
        self.write("TODO.md", PLAN.replace("bonsai-2:27b", "cedar-2:27b"))
        self.git("add", "sk8r.toml", "TODO.md")
        self.git("commit", "-qm", "another model")
        self.assertNotIn("reported_done", self.status())
        self.assertEqual(self.finish()[0], 0)
        self.assertEqual([r.model for r in self.reports()], ["bonsai-2:27b", "cedar-2:27b"])
        self.assertEqual([item["model"] for item in self.status()["reported_done"]], ["cedar-2:27b"])

    def test_two_tasks_with_one_title_are_not_mixed_up(self):
        self.brief()
        self.brief(OPEN)
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.brief()
        twin = "- [ ] 1.1 Work out the water · `assigned_to: bonsai-2:27b`\n"
        self.write("TODO.md", PLAN.replace("- [ ] **1.1", twin + "- [ ] **1.1"))
        self.git("commit", "-qam", "a second one")
        data = self.status()
        self.assertNotIn("reported_done", data)
        self.assertEqual([w["line"] for w in data["warnings"] if w["code"] == "title-twice"], [5, 6])
        for line in ("TODO.md:5", "TODO.md:6"):
            self.assertIn("same title as the one at line", self.refused(line))
            self.assertIn("same title as the one at line", self.cli("ask", line, "Which?")[2])
            self.assertIn("same title as the one at line", self.cli("brief", line)[2])
        self.brief("TODO.md:10")
        self.write("TODO.md", PLAN.replace("- [ ] **1.1", twin.replace("1.1", "1.2") + "- [ ] **1.1"))
        self.git("commit", "-qam", "renamed")
        self.assertEqual([item["line"] for item in self.status()["no_result"]], [6, 10])  # the notes are still there
        self.assertEqual(self.finish("TODO.md:6")[0], 0)
        self.assertEqual([item["line"] for item in self.status()["reported_done"]], [6])

    def test_a_task_given_out_to_the_previous_model_is_not_given_out(self):
        self.brief()
        self.reassign("cedar-2:27b")
        self.assertNotIn("no_result", self.status())

    def test_the_previous_models_file_is_not_the_next_models_result(self):
        self.brief(OPEN)
        self.write("notes/a.md", "by Bonsai\n")
        self.reassign("cedar-2:27b")
        self.assertIn("no note of when this task was given out", self.refused(OPEN))
        self.brief(OPEN)
        self.assertIn("no result is saved", self.refused(OPEN))
        self.write("notes/a.md", "by Cedar\n")
        self.brief(OPEN)
        self.assertEqual(self.finish(OPEN)[0], 0)

    def test_question_ends_a_session_and_ticking_ends_both_lists(self):
        self.brief()
        self.assertEqual(self.cli("ask", WATER, "Which month?")[0], 0)
        self.assertNotIn("no_result", self.status())
        self.brief()  # the message says to wait, so the task is not given out
        self.assertNotIn("no_result", self.status())
        self.assertEqual(self.cli("answer", "1", "May", "--from-owner")[0], 0)
        self.brief()
        self.assertIn("no_result", self.status())
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.write("TODO.md", PLAN.replace("- [ ] **1.1", "- [x] **1.1"))
        self.commit("ticked")
        self.assertFalse({"no_result", "reported_done"} & set(self.status()))

    def test_damaged_note_is_ignored_and_nothing_is_left_in_the_project(self):
        self.brief()
        self.assertEqual(self.git("status", "--porcelain", "-uall"), "")
        (self.root / ".git/sk8r/briefs.json").write_text('[{"title": 3}]', encoding="utf-8")
        self.assertNotIn("no_result", self.status())
        self.brief()
        self.assertEqual(len(read_notes(self.root)), 1)


class StepAndConfigTests(FinishCase):
    def test_step_check_accepts_only_the_own_log(self):
        self.git("checkout", "-q", "-b", "phase-1-water")
        self.write("results/water.csv", GOOD)
        self.assertEqual(self.finish()[0], 0)
        self.write(".team/logs/builder-sol.md", "x\n")
        self.commit("result")
        out = self.cli("step", "check", "phase-1-water", "--from", "main")[1]
        self.assertIn("builder-sol.md was added outside", out)
        self.assertNotIn("builder-bonsai.md was added outside", out)
        self.assertNotIn("water.csv was added outside", out)

    def test_name_of_the_log(self):
        self.assertEqual(config(CONFIG + LOCAL + 'log = "water.md"\n').teammates["bonsai"].log, "water.md")
        for bad in ("../x.md", "a/b.md", "x.txt", ""):
            with self.subTest(bad), self.assertRaises(ConfigError):
                config(CONFIG + LOCAL + f'log = "{bad}"\n')
        second = LOCAL.replace("teammates.bonsai", "teammates.other").replace("bonsai-2:27b", "other:1b")
        with self.assertRaises(ConfigError):
            config(CONFIG + LOCAL + second + 'log = "Builder-Bonsai.md"\n')
