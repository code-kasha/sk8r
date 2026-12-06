"""Step 11.5: `sk8r ask` and `sk8r answer`, in temporary repositories."""

import json
from pathlib import Path

from support import run_cli, symlink_or_skip
from test_brief import CONFIG, RepoCase
from test_taskcheck import LOCAL

from sk8r.questions import OWNER, Question, QuestionError, parse_question, read_questions

PLAN = (
    "# Plan\n\n"
    "## Phase 1: party\n\n"
    "- [ ] **1.1 Work out what to buy** · `assigned_to: bonsai-2:27b` · `branch: phase-1-buy`\n"
    "  Write results/shopping.csv.\n"
    "  check: results/shopping.csv exists\n"
    "- [ ] Cloud task · `assigned_to: gpt-6.1-sol` · `branch: phase-1-cloud`\n"
    "- [x] Finished · `assigned_to: bonsai-2:27b`\n"
    "- [ ] Twice · `assigned_to: bonsai-2:27b`\n"
    "- [ ] Twice · `assigned_to: bonsai-2:27b`\n"
    "- [ ] Another · `assigned_to: bonsai-2:27b`\n"
)
BUY, CLOUD, FINISHED, TWICE, TWICE_2, ANOTHER = "TODO.md:5", "TODO.md:8", "TODO.md:9", "10", "11", "12"


class QuestionCase(RepoCase):
    def setUp(self):
        super().setUp()
        (self.root / "sk8r.toml").write_text(CONFIG + LOCAL, encoding="utf-8")
        self.write("TODO.md", PLAN)
        self.write("notes/signup.md", "# Sign-up\n\n42 guests signed up.\n")
        self.commit("party")

    def cli(self, *args):
        return run_cli(*args, "--project", str(self.root))

    def ask(self, *args):
        return self.cli("ask", *args)

    def answer(self, *args):
        return self.cli("answer", *args)

    def file(self, number):
        return self.root / f".team/questions/{number:04}.md"

    def status(self):
        return json.loads(self.cli("status", "--json")[1])

    def codes(self):
        return {warning["code"] for warning in self.status()["warnings"]}


class AskTests(QuestionCase):
    def test_question_is_saved_and_the_plan_is_not_touched(self):
        plan = (self.root / "TODO.md").read_bytes()
        code, out, err = self.ask(BUY, "How many guests\nsigned up?  And is\tthe soup\x1b[31m vegan?")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out, "Saved as question 1. The answer comes in a new session. The session is over. Stop now.\n"
        )
        item = parse_question(self.file(1).read_bytes())
        self.assertEqual(item.question, "How many guests signed up? And is the soup [31m vegan?")
        self.assertEqual(
            (item.title, item.plan, item.line, item.model), ("1.1 Work out what to buy", "TODO.md", 5, "bonsai-2:27b")
        )
        self.assertNotIn(b"\r", self.file(1).read_bytes())
        self.assertEqual((self.root / "TODO.md").read_bytes(), plan)
        self.assertEqual(self.git("status", "--porcelain", "-uall"), "?? .team/questions/0001.md")

    def test_one_open_question_per_task(self):
        self.assertEqual(self.ask(BUY, "How many guests?")[0], 0)
        code, out, _ = self.ask("phase-1-buy", "Which soup?")
        self.assertEqual(code, 1)
        self.assertIn("Question 1 is still waiting for its answer, so this one was not saved.", out)
        self.assertIn("Stop now.", out)
        self.assertEqual(self.ask(BUY, "How many guests?")[0], 0)  # the same question again is saved already
        self.assertFalse(self.file(2).exists())
        self.assertEqual(self.ask(ANOTHER, "Another task?")[0], 0)
        self.assertEqual(self.answer("1", "42", "--from-owner")[0], 0)
        self.assertEqual(self.ask(BUY, "Which soup?")[0], 0)
        self.assertEqual([q.number for q in read_questions(self.root).items], [1, 2, 3])

    def test_refusals_write_nothing(self):
        for args, message in (
            ((CLOUD, "Why?"), "questions are for local models, and gpt-6.1-sol is assigned"),
            ((FINISHED, "Why?"), "already ticked off"),
            (("TODO.md:99", "Why?"), "no task at TODO.md:99"),
            ((BUY, "  \n "), "the question is empty"),
            ((BUY, "your question"), "replace the example words"),
            ((BUY, "x" * 2001), "has 2001 characters"),
        ):
            with self.subTest(message):
                code, _, err = self.ask(*args)
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                self.assertIn("not saved", err)
        self.assertFalse((self.root / ".team").exists())

    def test_linked_folder_is_refused(self):
        (self.tmp / "elsewhere").mkdir()
        symlink_or_skip(self, self.root / ".team", self.tmp / "elsewhere", directory=True)
        code, _, err = self.ask(BUY, "How many guests?")
        self.assertEqual(code, 1)
        self.assertIn("is a link", err)
        self.assertEqual(list((self.tmp / "elsewhere").iterdir()), [])


class AnswerTests(QuestionCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.ask(BUY, "How many guests signed up?")[0], 0)

    def test_answer_from_a_file(self):
        code, out, err = self.answer("1", "42", "guests", "--source", "notes/signup.md:3")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Answer: 42 guests (from notes/signup.md:3)", out)
        item = parse_question(self.file(1).read_bytes())
        self.assertEqual((item.answer, item.source), ("42 guests", "notes/signup.md:3"))
        self.assertEqual(item.question, "How many guests signed up?")

    def test_answer_from_the_owner_is_final(self):
        self.assertEqual(self.answer("1", "42", "--from-owner")[0], 0)
        raw = self.file(1).read_bytes()
        self.assertEqual(parse_question(raw).source, OWNER)
        code, _, err = self.answer("1", "43", "--from-owner")
        self.assertEqual(code, 1)
        self.assertIn("already has an answer: 42", err)
        self.assertEqual(self.file(1).read_bytes(), raw)

    def test_refusals_write_nothing(self):
        self.write("notes/new.md", "42\n")
        raw = self.file(1).read_bytes()
        for args, message in (
            (("1", "42", "--source", "notes/new.md"), "not a committed file"),
            (("1", "42", "--source", "notes"), "not a committed file"),
            (("1", "42", "--source", "../x.md"), "the source '../x.md'"),
            (("1", "42", "--source", "notes/signup.md:4"), "has 3 lines, so there is no line 4"),
            (("1", "42", "--source", "notes/signup.md:0"), "there is no line 0"),
            (("1", "42", "--source", ".team/questions/0001.md"), "cannot be the source"),
            (("7", "42", "--from-owner"), "no question 7 (waiting for an answer: 1)"),
            (("1", " ", "--from-owner"), "the answer is empty"),
        ):
            with self.subTest(message):
                code, _, err = self.answer(*args)
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                self.assertEqual(self.file(1).read_bytes(), raw)

    def test_a_committed_link_is_no_source(self):
        symlink_or_skip(self, self.root / "evidence.md", Path("nowhere.md"), directory=False)
        self.commit("a link")
        code, _, err = self.answer("1", "42", "--source", "evidence.md:1")
        self.assertEqual(code, 1)
        self.assertIn("or it is a link", err)

    def test_one_source_is_required(self):
        self.assertEqual(self.answer("1", "42")[0], 2)
        self.assertEqual(self.answer("1", "42", "--from-owner", "--source", "notes/signup.md")[0], 2)


class ShowTests(QuestionCase):
    def test_status_shows_open_questions_only_when_there_are_any(self):
        self.assertNotIn("questions", self.status())
        self.ask(BUY, "How many guests?")
        out = self.cli("status")[1]
        self.assertIn("Waiting for an answer:\n  Question 1: TODO.md:5 1.1 Work out what to buy | bonsai-2:27b | ", out)
        self.assertIn("\n    How many guests?\n", out)
        self.assertEqual(self.status()["questions"]["open"][0]["number"], 1)
        self.answer("1", "42", "--from-owner")
        self.assertNotIn("Waiting for an answer", self.cli("status")[1])
        self.assertEqual(self.status()["questions"], {"open": [], "answered": 1})

    def test_a_question_follows_its_task_when_lines_move(self):
        self.ask(BUY, "How many guests?")
        self.write("TODO.md", PLAN.replace("# Plan\n", "# Plan\n\nMore.\n"))
        self.commit("move")
        self.assertEqual(self.status()["questions"]["open"][0]["line"], 7)
        self.assertNotIn("question-lost", self.codes())
        self.write("TODO.md", PLAN.replace("what to buy", "the shopping"))
        self.commit("rename")
        self.assertIn("question-lost", self.codes())
        self.assertEqual(self.status()["questions"]["open"], [])

    def test_two_tasks_with_one_title_are_refused(self):
        self.assertIn("title-twice", self.codes())
        for task in (TWICE, TWICE_2):
            self.assertIn("has the same title as the one at line", self.ask(task, "How many?")[2])
            self.assertFalse(self.file(1).exists())
            self.assertEqual(self.cli("brief", task)[0], 1)

    def test_a_question_loses_its_task_when_another_gets_its_title(self):
        self.ask(BUY, "How many guests?")
        self.assertNotIn("question-lost", self.codes())
        twin = "- [ ] 1.1 Work out what to buy · `assigned_to: gpt-6.1-sol`\n"
        self.write("TODO.md", PLAN.replace("- [ ] **1.1", twin + "- [ ] **1.1"))
        self.commit("a second one")
        self.assertIn("question-lost", self.codes())
        self.assertEqual(self.status()["questions"]["open"], [])
        self.assertNotIn("How many guests?", self.cli("brief", BUY)[1])

    def test_a_brief_for_another_model_does_not_need_the_questions(self):
        folder = self.root / ".team/questions"
        folder.parent.mkdir(exist_ok=True)
        symlink_or_skip(self, folder, self.root / "gone", directory=True)
        code, out, err = self.cli("brief", CLOUD)
        self.assertEqual(code, 0)
        self.assertIn("gpt-6.1-sol", out)
        self.assertIn("warning [question-invalid]: the questions cannot be read", err)
        self.assertEqual(self.cli("brief", BUY)[0], 1)

    def test_unreadable_files_are_named_and_their_numbers_kept(self):
        self.write(".team/questions/0004.md", "my own notes\n")
        self.write(".team/questions/README.md", "not a question\n")
        self.assertIn("question-invalid", self.codes())
        self.assertIn("question 4 cannot be read", self.answer("4", "42", "--from-owner")[2])
        self.assertEqual(self.ask(BUY, "How many guests?")[0], 1)
        self.assertFalse(self.file(5).exists())
        self.assertIn("0004.md", self.cli("brief", BUY)[2])

    def test_brief_says_how_to_ask_and_shows_answers(self):
        out = self.cli("brief", BUY)[1]
        self.assertIn('`sk8r ask TODO.md:5 "your question"`', out)
        self.assertIn("`sk8r` is an installed command", out)
        self.assertNotIn("sk8r ask", self.cli("brief", CLOUD)[1])
        self.ask(BUY, "How many guests? {scope}")
        code, out, err = self.cli("brief", BUY)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Question 1 about this task has no answer yet: How many guests? {scope}\n"))
        self.assertIn("question-open", err)
        self.answer("1", "42", "--source", "notes/signup.md")
        code, out, err = self.cli("brief", BUY)
        self.assertTrue(out.startswith("You're Bonsai 2 27B"))
        self.assertIn("- How many guests? {scope}\n  Answer: 42 (from notes/signup.md)\n", out)
        self.assertNotIn("question-open", err)
        # Reassignment starts a different job.
        self.write("TODO.md", PLAN.replace("bonsai-2:27b", "gpt-6.1-sol", 1))
        self.commit("reassign")
        out = self.cli("brief", BUY)[1]
        self.assertNotIn("Answer: 42 (from notes/signup.md)", out)
        self.assertNotIn("sk8r ask", out)

    def test_step_check_accepts_a_local_models_question_files(self):
        self.git("checkout", "-q", "-b", "phase-1-buy")
        self.ask(BUY, "How many guests?")
        self.commit("ask", "Co-Authored-By: Bonsai 2 27B (bonsai-2:27b) <noreply@example.com>")
        code, out, _ = self.cli("step", "check", "phase-1-buy", "--from", "main")
        self.assertEqual(code, 0, out)

    def test_file_format(self):
        item = Question(3, "Buy `it`", "TODO.md", 5, "qwen3:8b", "2026-12-04", "## Answer")
        done = Question(*[*item.__dict__.values()][:7], answer="- Source: x", source="a b.md:2", answered="2026-12-05")
        for question in (item, done):
            raw = question.render()
            self.assertEqual(parse_question(raw), question)
            self.assertEqual(parse_question(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n")), question)
        for raw in (b"", b"\xff", done.render() + b"more\n", item.render().replace(b"Place", b"Line")):
            with self.assertRaises(QuestionError):
                parse_question(raw)
