"""The signs of a session that has gone wrong (Step 11.6a). The sequences are shortened from saved sessions."""

from __future__ import annotations

import unittest

from sk8r.questions import STOP
from sk8r.signs import MANY_COMMANDS, Session, Sign, outside_path

WINDOWS = r"C:\Users\ada\club"
POSIX = "/home/ada/club"
ASK = 'sk8r ask TODO.md:5 "How many guests signed up?"'
SAVED = f"Saved as question 1. The answer comes in a new session. {STOP}\n"
FINISH = 'sk8r finish TODO.md:5 --as bonsai-2:27b "Wrote the list"'
COMPLETE = "The task is recorded. The session is complete.\n"


def codes(signs: list[Sign]) -> list[str]:
    return [sign.code for sign in signs]


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = Session(WINDOWS)

    def run_ok(self, count: int) -> None:
        for number in range(count):
            self.session.command(f"python step{number}.py", 0, "ok")

    def test_a_good_session_has_no_sign(self) -> None:
        self.session.reply("I read the numbers first.")
        self.run_ok(3)
        self.session.command("python work.py", 1, "SyntaxError")
        self.session.command("sk8r check TODO.md:5", 0, "pass")
        self.session.command(FINISH, 0, COMPLETE)
        self.assertEqual(self.session.end(checks_pass=True), [])
        self.assertEqual((self.session.signs, self.session.commands, self.session.failures), ([], 6, 1))

    def test_a_question_is_a_good_ending(self) -> None:
        self.assertEqual(self.session.command(ASK, 0, SAVED), [])
        self.assertEqual(self.session.end(), [])

    def test_going_on_after_a_question(self) -> None:
        self.session.command(ASK, 0, SAVED)
        new = self.session.command("Get-ChildItem -Recurse", 0, "")
        self.assertEqual(new, [Sign("went-on", "it asked a question and then went on working", 2)])
        self.assertEqual(self.session.command("Get-ChildItem data", 0, ""), [], "every sign is given once")

    def test_a_question_that_was_not_saved_is_no_question(self) -> None:
        self.session.command(ASK, 1, "sk8r: the question is empty. The question was not saved.")
        self.assertEqual(self.session.command("Get-Content data/soup.csv", 0, ""), [])
        self.assertEqual(codes(self.session.end()), ["no-ending"])

    def test_reading_the_words_is_not_asking_or_finishing(self) -> None:
        self.session.command("Get-Content docs/questions.md", 0, SAVED + COMPLETE)
        self.assertEqual(self.session.command("Get-Content data/soup.csv", 0, ""), [])
        self.assertEqual(codes(self.session.end()), ["no-ending"])

    def test_ending_without_a_result(self) -> None:
        self.run_ok(2)
        self.assertEqual(codes(self.session.end()), ["no-ending"])
        self.assertEqual(codes(Session(WINDOWS).end()), ["no-ending"], "also without any command")

    def test_the_same_command_fails_three_times(self) -> None:
        for expected in ([], [], ["same-failure"], []):
            new = self.session.command("python  .team/tmp/work.py\n", 1, "Traceback")
            self.session.command("Set-Content .team/tmp/work.py", 0, "")
            self.assertEqual(codes(new), expected)

    def test_different_commands_fail_in_a_row(self) -> None:
        found = [codes(self.session.command(f"python try{n}.py", 1, "Traceback")) for n in range(5)]
        self.assertEqual(found, [[], [], [], ["failures"], []])

    def test_a_success_ends_the_row_and_an_unknown_result_is_no_failure(self) -> None:
        for number in range(8):
            self.session.command(f"python try{number}.py", None if number % 3 == 2 else 1, "")
        self.assertEqual(self.session.signs, [])

    def test_many_commands(self) -> None:
        self.run_ok(MANY_COMMANDS - 1)
        self.assertEqual(self.session.signs, [])
        self.run_ok(2)
        self.assertEqual([(s.code, s.command) for s in self.session.signs], [("many-commands", MANY_COMMANDS)])

    def test_done_while_the_checks_fail(self) -> None:
        self.session.command(FINISH, 0, COMPLETE)
        self.assertEqual(self.session.end(), [], "a task without checks")
        self.assertEqual(codes(self.session.end(checks_pass=False)), ["checks-fail"])

    def test_long_and_repeated_thoughts_are_counted_and_are_no_sign(self) -> None:
        self.session.reply("Wait, I have to look at the dates again.\n" * 600 + "}\n" * 900)
        self.session.reply("Done.")
        self.assertEqual((self.session.longest_reply, self.session.repeated_line), (6300, 600))
        self.assertEqual(self.session.signs, [])
        self.session.reply("")
        self.assertEqual(self.session.repeated_line, 600)


class OutsideTests(unittest.TestCase):
    def test_outside_on_windows(self) -> None:
        for command, path in (
            (r"Get-ChildItem -Path C:\Users\ada -Recurse", r"C:\Users\ada"),
            (r'Get-Content "C:\\Users\\ada\\club-2\\plan.md"', r"C:\\Users\\ada\\club-2\\plan.md"),
            ("python -c \"open('D:/private/list.csv')\"", "D:/private/list.csv"),
            ("cd ..; ls", "cd .."),
            (r"Get-ChildItem ..\..", r"..\.."),
            (r"Get-Content ~\notes.txt", r"~\notes.txt"),
            (r"ls $env:USERPROFILE\Documents", r"$env:USERPROFILE\Documents"),
        ):
            with self.subTest(command):
                self.assertEqual(outside_path(command, WINDOWS), path)

    def test_outside_elsewhere(self) -> None:
        for command, path in (
            ("cat /etc/passwd", "/etc/passwd"),
            ("ls /home/ada", "/home/ada"),
            ("cat '/home/ada/club2/plan.md'", "/home/ada/club2/plan.md"),
            ("ls ~/Documents", "~/Documents"),
            ("ls $HOME", "$HOME"),
        ):
            with self.subTest(command):
                self.assertEqual(outside_path(command, POSIX), path)

    def test_inside(self) -> None:
        for command, root in (
            (r"Get-Content c:\users\ADA\club\data\soup.csv", WINDOWS),
            (r'cd "C:\\Users\\ada\\club\\"', WINDOWS),
            (r"Get-Content .\data\soup.csv", WINDOWS),
            (r"& 'C:\Python314\python.exe' .team\tmp\work.py", WINDOWS),
            ("1..5 | ForEach-Object { $_ }", WINDOWS),
            ("ls results/../data", WINDOWS),
            ("python -c \"for x in y:\\n print('a...')\"", WINDOWS),
            ("curl http://localhost/home/page", POSIX),
            ("cat /home/ada/club/data/soup.csv > /dev/null", POSIX),
            ("grep -r data/home/etc .", POSIX),
        ):
            with self.subTest(command):
                self.assertIsNone(outside_path(command, root))

    def test_quotes_spaces_and_two_dots_in_the_middle(self) -> None:
        for command, root, path in (
            ("cat /home/ada/club/../other/list.csv", POSIX, "/home/ada/club/../other/list.csv"),
            ("cat /home/ada/club/data/../list.csv", POSIX, None),
            (r"type C:\Users\ada\club\..\list.csv", WINDOWS, r"C:\Users\ada\club\..\list.csv"),
            ("cat '/home/ada/My Club/list.csv'", "/home/ada/My Club", None),
            ("cat /home/ada/Club/list.csv", POSIX, "/home/ada/Club/list.csv"),
            ("cat /Users/ada/Club/list.csv", "/Users/ada/club", None),
            ("cat /mnt/c/Ada/club/list.csv", "/mnt/c/ada/club", None),
            (r"cat /home/ada/My\ Club/list.csv", "/home/ada/My Club", None),
            (r'type "C:\My Club\list.csv"', r"C:\My Club", None),
            (r'cmd /c "C:\Python314\python.exe .team	mp\work.py"', WINDOWS, None),
            ("cat '/home/ada/My Club/../list.csv'", "/home/ada/My Club", "/home/ada/My Club/../list.csv"),
            ("cat '/home/ada/My Other/list.csv'", "/home/ada/My Club", "/home/ada/My Other/list.csv"),
        ):
            with self.subTest(command):
                self.assertEqual(outside_path(command, root), path)

    def test_two_dots_in_a_script_start_from_the_script(self) -> None:
        here = "@'\nopen(r'..\\data\\soup.csv')\n'@ | Set-Content .team/tmp/work.py"
        shell = "cat > .team/tmp/work.py <<'EOF'\nopen('../data/soup.csv')\nEOF\npython .team/tmp/work.py"
        self.assertIsNone(outside_path(here, WINDOWS))
        self.assertIsNone(outside_path(shell, POSIX))
        self.assertEqual(outside_path(here + "\ncd ..", WINDOWS), "cd ..")
        self.assertEqual(outside_path(here.replace("..\\data", "C:\\data"), WINDOWS), "C:\\data\\soup.csv")

    def test_a_session_reports_it_with_the_path(self) -> None:
        new = Session(WINDOWS).command(r"Get-ChildItem D:\photos", 0, "")
        self.assertEqual(
            [(s.code, s.message) for s in new],
            [("outside", r"a command names a path outside the project: D:\photos")],
        )


if __name__ == "__main__":
    unittest.main()
