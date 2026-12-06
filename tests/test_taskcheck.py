"""Step 11.4: `check:` lines in a task and `sk8r check`, in temporary repositories."""

import json
from pathlib import Path

from support import TempDirTestCase, run_cli, symlink_or_skip
from test_brief import CONFIG, RepoCase

from sk8r.taskcheck import CheckError, mentions, parse_check, reader, run_check, split_notes

LOCAL = """
[teammates.bonsai]
display_name = "Bonsai 2 27B"
model = "bonsai-2:27b"
maker = "Local"
email = "noreply@example.com"
may_create = ["results/**"]
local = true
"""
PLAN = (
    "# Plan\n\n"
    "## Phase 1: berries\n\n"
    "- [ ] Sort the notes · `assigned_to: bonsai-2:27b` · `branch: phase-1-berries`\n"
    "  Read notes.txt and write results/berries.csv.\n"
    "  check: results/berries.csv header item,pounds\n"
    "  check: results/berries.csv rows 2\n"
    '  check: results/summary.md mentions "284", "6 weeks"\n'
    "- [ ] No checks · `assigned_to: bonsai-2:27b`\n"
    "- [ ] Cloud task · `assigned_to: gpt-6.1-sol`\n"
    "  check: results/a.csv rows 2\n"
    "- [ ] Prose · `assigned_to: gpt-6.1-sol`\n"
    "  check: ask the lead whether this is enough\n"
    "- [ ] Broken · `assigned_to: bonsai-2:27b`\n"
    "  check: results/a.csv rows two\n"
    "  check: ../outside.txt exists\n"
)


class FormatTests(TempDirTestCase):
    def test_valid_lines(self):
        self.assertEqual(parse_check("a.csv header item,  pounds").header, "item,  pounds")
        self.assertEqual(parse_check('"my notes/a b.csv" rows 0').path.as_posix(), "my notes/a b.csv")
        self.assertEqual(parse_check('a.md mentions 284, "1,200", "6 weeks"').words, ("284", "1,200", "6 weeks"))
        self.assertEqual(parse_check("a.md exists").wanted, "a.md: exists and is not empty")
        for line, wanted in (
            ("a.csv rows 1", "has 1 row below the first line"),
            ("a.csv header a,b", "the first line is exactly a,b, and every row has as many columns"),
            ("a.md header # Title", "the first line is exactly # Title"),
            ("a.csv filled", "no empty cells"),
            ("a.csv filled name, hours", "no empty cells in name, hours"),
            ("a.csv decimals 2 euros", "numbers with exactly 2 decimals in euros, such as 0.00"),
            ("a.csv decimals 0 litres", "whole numbers in litres"),
            ("a.csv dates out, back", "dates written as YYYY-MM-DD in out, back"),
            ('a.csv one-of "my status" here, "gone, sold"', "only here or gone, sold in my status"),
            ("a.csv sorted -score,name", "rows sorted by score (highest or last first), then by name"),
            ("a.csv unique name,date", "no two rows with the same name and date"),
            (
                'a.csv same-as "in/my list.csv" name "full name"',
                "name has the same entries in the same order as full name in in/my list.csv",
            ),
            ('a.md without TODO, "100"', 'does not mention "TODO", "100"'),
            ("a.md max-words 150", "has at most 150 words"),
            ("a.PY valid", "can be read as py, without mistakes in its form"),
        ):
            with self.subTest(line):
                self.assertEqual(parse_check(line).wanted.split(": ", 1)[1], wanted)

    def test_invalid_lines_say_what_is_wrong(self):
        for text, message in (
            ("", "needs a file and one of"),
            ("a.csv", "needs a file and one of"),
            ("my notes.csv exists", "unknown kind 'notes.csv'"),
            ("a.csv run", "unknown kind 'run'"),
            ("a.csv header", "header needs a value"),
            ("a.csv rows -1", "whole number"),
            ("a.csv rows ٣", "whole number"),
            ("a.csv exists now", "takes nothing after it"),
            ('a.md mentions "284', "without its partner"),
            ("a.md mentions , ,", "at least one word"),
            ("a.md mentions 9|", "without a word on both sides"),
            ("../a.md exists", "must not contain '..'"),
            ("/a.md exists", "relative"),
            ("C:/a.md exists", "drive path"),
            (". exists", "not the project folder"),
            ("a.csv decimals 2", "a number of decimals and then the columns"),
            ("a.csv decimals two price", "whole number, not 'two'"),
            ("a.csv decimals 10 price", "at most 9"),
            ("a.csv one-of status", "a column and then the allowed entries"),
            ("a.csv sorted date,-", "a - without a column"),
            ("a.csv unique , ,", "at least one column"),
            ("a.csv same-as b.csv", "a file and then a column"),
            ("a.csv same-as ../b.csv name", "must not contain '..'"),
            ("a.csv same-as b.csv name person extra", "at most one more column"),
            ('a.csv same-as b.csv "name', "without its partner"),
            ("a.md max-words few", "whole number"),
            ("a.md without", "without needs a value"),
            ("a.md valid", "works for .json, .toml, .py"),
            ("a.py valid now", "takes nothing after it"),
        ):
            with self.subTest(text), self.assertRaises(CheckError) as caught:
                parse_check(text)
            self.assertIn(message, str(caught.exception))

    def test_notes_are_split(self):
        plain, checks, problems = split_notes(("Write it.", "Check: a.md exists", "check: a.md", "checks are nice"))
        self.assertEqual(plain, ("Write it.", "checks are nice"))
        self.assertEqual([check.kind for check in checks], ["exists"])
        self.assertEqual(len(problems), 1)

    def test_mentions_whole_words_and_numbers(self):
        for text, word, found in (
            ("It cost 284.", "284", True),
            ("It cost $284, paid.", "$284", True),
            ("1284", "284", False),
            ("1,284", "284", False),
            ("284.5", "284", False),
            ("2840", "284", False),
            ("six\n  WEEKS", "Six weeks", True),
            ("6\u00a0weeks", "6 weeks", True),
            ("weeks", "week", False),
            ("Nine volunteers", "9|nine", True),
            ("Ninety volunteers", "9 | nine", False),
            ("Das Café", "café", True),
            ("会議は六週間です", "六週間", True),
        ):
            with self.subTest(text=text, word=word):
                self.assertEqual(mentions(text, word), found)


class FileTests(TempDirTestCase):
    def result(self, content: bytes | None, line: str) -> str:
        target = self.tmp / "a.csv"
        if content is not None:
            target.write_bytes(content)
        return run_check(reader(self.tmp), parse_check(line))

    def test_each_kind(self):
        good = b'\xef\xbb\xbfitem,pounds\r\nblue,3\r\n\r\n"red,\nripe",4\r\n'
        for content, line, problem in (
            (None, "a.csv exists", "does not exist"),
            (b" \r\n", "a.csv exists", "is empty"),
            (b"\xef\xbb\xbf", "a.csv rows 0", "is empty"),
            (b"\x89PNG\xff", "a.csv exists", ""),
            (good, "a.csv header item,pounds", ""),
            (good, "a.csv header item,Pounds", "the first line is 'item,pounds'"),
            (good, "a.csv rows 2", ""),
            (good, "a.csv rows 3", "found 2"),
            (b"only\n", "a.csv rows 0", ""),
            (good, "a.csv mentions blue, 4", ""),
            (good, 'a.csv mentions blue, 5|five, "green"', 'missing "5" or "five", "green"'),
            ("item".encode("utf-16"), "a.csv header item", "not UTF-8"),
        ):
            with self.subTest(line=line, content=content):
                found = self.result(content, line)
                self.assertIn(problem, found)
                self.assertEqual(bool(found), bool(problem))

    def test_tables(self):
        hours = "name,date,hours\nTim,2027-03-01,5\nSara,2027-03-01,6\nSara,2027-03-02,\n"
        for content, line, problem in (
            ("a,b\n1,2\n3\n", "a.csv header a,b", "the first line has 2, but row 2 (3) has 1 column;"),
            ("a,b\n1,2\n3\n", "a.csv rows 2", ""),
            ("a,b\n1,2,3\n", "a.csv filled a", "row 1 (1) has 3 columns"),
            (hours, "a.csv filled name,date", ""),
            (hours, "a.csv filled", "row 3 (Sara) has nothing in hours; if a value is not known, ask"),
            (hours, "a.csv filled Name", "has no column Name; it has name, date, hours"),
            ("a,a\n1,2\n", "a.csv filled a", "more than once"),
            (hours, "a.csv decimals 0 hours", ""),
            ("d,e\nx,189.00\ny,-0.50\n", "a.csv decimals 2 e", ""),
            ("d,e\nx,462.6\ny,1.00\n", "a.csv decimals 2 e", "row 1 (x) has '462.6' in e"),
            ("d,e\nx,9.0\n", "a.csv decimals 0 e", "has '9.0' in e"),
            ('d,e\nx,"1,200.00"\n', "a.csv decimals 2 e", "has '1,200.00'"),
            (hours, "a.csv dates date", ""),
            ("d\n2027-02-30\n", "a.csv dates d", "has '2027-02-30'"),
            ("d\n20270201\n", "a.csv dates d", "has '20270201'"),
            ("s\nhere\n\ngone\n", "a.csv one-of s here,gone", ""),
            ("s\nHere\n", "a.csv one-of s here,gone", "has 'Here' in s"),
            (hours, "a.csv sorted date", ""),
            (hours, "a.csv sorted date,name", "row 2 (Sara) must come before row 1 (Tim)"),
            (hours, "a.csv sorted hours", "row 3 (Sara) has nothing in hours to sort by"),
            ("n\n2\n10\n10.0\n", "a.csv sorted n", ""),
            ("n\n10\n2\n", "a.csv sorted -n", ""),
            ("n\n2\n10\n", "a.csv sorted -n", "row 2 (10) must come before row 1 (2)"),
            ("n\nEda\n\u00c9mile\neva\nZo\u00eb\n", "a.csv sorted n", ""),
            ("n\n", "a.csv sorted n", ""),
            (hours, "a.csv unique name,date", ""),
            (hours, "a.csv unique name", "rows 2 and 3 both have Sara"),
            ("n,m\n,\n", "a.csv filled", "row 1 has nothing in n"),
            ("n,m\nx,1\n,\n", "a.csv rows 1", "found 2"),
            ("n,m\nx,1\n\n  \n", "a.csv rows 1", "found 2"),
            ("n,m\nx,1\n\n", "a.csv rows 1", ""),
            ('n\n" "\n', "a.csv rows 1", ""),
            ('n\n" "\n', "a.csv filled", "row 1 has nothing in n"),
            ("n\n  \n", "a.csv rows 1", ""),
            ("n\n  \n", "a.csv filled", "row 1 has nothing in n"),
            ('n\n""\n', "a.csv filled", "row 1 has nothing in n"),
            ("n,m\nx," + "y" * 140_000 + "\n", "a.csv filled", ""),
            ('n,m\nx,"two, ""or"" three\nlines"\n', "a.csv filled", ""),
            ('n,m\nx,5" pipe\n', "a.csv filled", ""),
            ('n,m\nx,"never closed\ny,2\n', "a.csv header n,m", "opened and never closed"),
            ('n,m\nx,"never closed\ny,2\n', "a.csv rows 1", "opened and never closed"),
            ('n,m\nx,"never closed\ny,2\n', "a.csv filled", "opened and never closed"),
            (
                'n,m\nx,1\ny,"The "big" one"\n',
                "a.csv rows 2",
                "near line 3, there is text after a closing double quote",
            ),
            ("n,\n" + "".join(f"{n},\n" for n in range(5)), "a.csv filled", "and 2 more"),
        ):
            with self.subTest(line=line, content=content):
                found = self.result(content.encode(), line)
                self.assertIn(problem, found)
                self.assertEqual(bool(found), bool(problem), found)

    def test_same_as_another_file(self):
        line = "a.csv same-as in.csv name person"
        self.assertIn("compared with in.csv: the file does not exist", self.result(b"name\nAna\n", line))
        (self.tmp / "in.csv").write_text("id,person\n1,Ana\n2,Ben\n3,Cy\n", encoding="utf-8")
        for names, problem in (
            (("Ana", "Ben", "Cy"), ""),
            (("Ana", "Cy"), "missing 'Ben'"),
            (("Ana", "Ben", "Cy", "Dora"), "not in in.csv: 'Dora'"),
            (("Ana", "ben", "Cy"), "missing 'Ben'; not in in.csv: 'ben'"),
            (("Ana", "Ben", "Cy", "Cy"), "it has 4 rows and in.csv has 3"),
            (("Ana", "Cy", "Ben"), "the order is different: row 2 has 'Cy' and should have 'Ben'"),
        ):
            with self.subTest(names):
                found = self.result("\n".join(("name", *names)).encode(), line)
                self.assertEqual(problem in found and bool(found), bool(problem), found)

    def test_texts_and_programs(self):
        for name, content, line, problem in (
            ("a.md", "# Plan\n\nThe boat - 3 seats.\n", "max-words 5", ""),
            ("a.md", "one two three", "max-words 2", "it has 3"),
            ("a.md", "The boat", "without car, TODO", ""),
            ("a.md", "The boat, todo", 'without "car", TODO', 'it mentions "TODO"'),
            ("a.json", '{"a": 1}', "valid", ""),
            ("a.json", '{"a": 1,}', "valid", "line 1"),
            ("a.json", "[" * 200_000, "valid", "deep"),
            ("a.json", '{"total": NaN}', "valid", "NaN is not allowed in JSON"),
            ("a.json", "[1, -Infinity]", "valid", "-Infinity is not allowed"),
            ("a.toml", "a = 1", "valid", ""),
            ("a.toml", "a = ", "valid", "Invalid value"),
            ("a.py", "raise SystemExit('never run')\n", "valid", ""),
            ("a.py", "x = '\\d'\n", "valid", ""),
            ("a.py", "def f(:\n", "valid", "line 1: "),
            ("a.py", "x = 1\nreturn x\n", "valid", "line 2: 'return' outside function"),
            ("a.py", "for x in []:\n    pass\nbreak\n", "valid", "line 3: 'break' outside loop"),
        ):
            with self.subTest(name=name, line=line, content=content[:40]):
                (self.tmp / name).write_text(content, encoding="utf-8")
                found = run_check(reader(self.tmp), parse_check(f"{name} {line}"))
                self.assertIn(problem, found)
                self.assertEqual(bool(found), bool(problem), found)

    def test_folders_and_links_out_of_the_project(self):
        (self.tmp / "folder").mkdir()
        self.assertIn("not a file", run_check(reader(self.tmp), parse_check("folder exists")))
        project = self.tmp / "project"
        project.mkdir()
        (self.tmp / "folder" / "secret.txt").write_text("secret", encoding="utf-8")
        symlink_or_skip(self, project / "out", self.tmp / "folder")
        self.assertIn("outside the repository", run_check(reader(project), parse_check("out/secret.txt exists")))


class CommandTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.write("sk8r.toml", CONFIG + LOCAL)
        self.write("TODO.md", PLAN)
        self.commit("local model")

    def check(self, *args):
        return run_cli("check", *args, "--project", str(self.root))

    def results(self, csv="item,pounds\nblue,3\nred,4\n", summary="284 pounds in 6 weeks.\n"):
        self.write("results/berries.csv", csv)
        self.write("results/summary.md", summary)

    def test_pass_and_fail(self):
        self.results()
        code, out, err = self.check("phase-1-berries")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("TODO.md:5 Sort the notes", out)
        self.assertIn("All 3 checks passed. They test the form", out)
        self.results(csv="blue,3\nred,4\n")
        code, out, _ = self.check("5")
        self.assertEqual(code, 1)
        self.assertIn("FAIL  results/berries.csv: the first line is exactly item,pounds", out)
        self.assertIn("the first line is 'blue,3'", out)
        self.assertIn("2 of 3 checks failed", out)

    def test_json(self):
        self.results(summary="284 pounds.\n")
        code, out, _ = self.check("TODO.md:5", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["check_version"], data["passed"]), (1, 1, False))
        self.assertEqual([result["passed"] for result in data["results"]], [True, True, False])
        self.assertEqual(data["results"][2]["problem"], 'missing "6 weeks"')

    def test_the_committed_plan_counts(self):
        self.results(csv="nothing useful\n")
        self.write("TODO.md", PLAN.replace("header item,pounds", "exists").replace("rows 2", "exists"))
        self.assertEqual(self.check("5")[0], 1)
        self.git("switch", "-qc", "phase-1-berries")
        self.commit("weaken the plan on the step branch")
        self.assertEqual(self.check("5")[0], 1)

    def test_nothing_to_check_is_never_a_pass(self):
        for ref, message in (
            ("10", "the task has no checks"),
            ("11", "checks are for local models, and gpt-6.1-sol is assigned"),
            ("15", "cannot be used"),
            ("99", "no task at TODO.md:99"),
        ):
            with self.subTest(ref):
                code, out, err = self.check(ref)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(message, err)

    def test_brief_shows_checks_only_to_local_models(self):
        code, out, err = run_cli("brief", "5", "--from", "main", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertIn(
            "Task (TODO.md:5): Sort the notes\nRead notes.txt and write results/berries.csv.\nYour result must pass",
            out,
        )
        self.assertIn("- results/berries.csv: has 2 rows below the first line\n", out)
        self.assertIn("`sk8r finish TODO.md:5 ", out)  # it runs the checks
        _, out, _ = run_cli("brief", "11", "--project", str(self.root))
        self.assertIn("Scope: Cloud task check: results/a.csv rows 2\nMay create", out)
        _, _, err = run_cli("brief", "15", "--project", str(self.root))
        self.assertIn("'two'", err)
        self.assertIn("must not contain '..'", err)

    def test_plan_warnings_and_team(self):
        _, out, _ = run_cli("status", "--json", "--project", str(self.root))
        found = [(w["code"], w["line"]) for w in json.loads(out)["warnings"] if w["code"].startswith("check-")]
        self.assertEqual(found, [("check-ignored", 11), ("check-invalid", 15), ("check-invalid", 15)])
        _, out, _ = run_cli("team", "--project", str(self.root))
        self.assertIn("Bonsai 2 27B (bonsai-2:27b, Local) [local]", out)

    def test_local_must_be_true_or_false(self):
        self.write("sk8r.toml", CONFIG + LOCAL.replace("local = true", "local = 'yes'"))
        code, _, err = run_cli("status", "--project", str(self.root))
        self.assertNotEqual(code, 0)
        self.assertIn("teammates.bonsai.local: must be true or false, not a string", err)

    def test_nothing_is_written(self):
        self.results()
        before = {p: p.read_bytes() for p in Path(self.root).rglob("*") if p.is_file() and ".git" not in p.parts}
        self.check("5")
        after = {p: p.read_bytes() for p in Path(self.root).rglob("*") if p.is_file() and ".git" not in p.parts}
        self.assertEqual(before, after)
