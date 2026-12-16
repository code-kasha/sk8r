"""The project's master model, its other models and the CLAUDE.md pointer (Step 8.9)."""

import json
import subprocess
import tomllib
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, symlink_or_skip, write_config

from sk8r.config import load_config
from sk8r.instructions import imports_file
from sk8r.master import COMMON, model
from sk8r.packinit import block
from sk8r.plan import parse_plan
from sk8r.safewrite import replace_file


class MasterTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "trip")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("commit", "-q", "--allow-empty", "-m", "start")  # doctor checks the team only after a commit

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

    def cli(self, *args):
        return run_cli("pack", "init", "--general", "--project", str(self.root), *args)

    def text(self, name):
        return (self.root / name).read_bytes().decode("utf-8")

    def lead(self):
        agents = load_config(self.root).agents
        return agents.lead if agents else None

    def codes(self):
        _, out, _ = run_cli("doctor", "--json", "--project", str(self.root))
        return {f["code"] for f in json.loads(out)["findings"]}

    def answer(self, *answers, flags=()):
        """Run `pack init` in a pretend terminal; any question beyond ``answers`` fails the test."""
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("builtins.input", side_effect=answers) as asked,
        ):
            result = self.cli(*flags)
        self.assertEqual(asked.call_count, len(answers))
        return result

    def test_questions_pick_one_master_then_the_others(self):
        code, out, err = self.answer("1", "5, 8", "qwen3:8b", "y")
        self.assertEqual(code, 0, err)
        self.assertLess(out.index("Which model is the master"), out.index("Which other models"))
        for item in COMMON:
            self.assertIn(item.name, out)
        config = load_config(self.root)
        self.assertEqual(self.lead(), "claude-opus-5-5")
        self.assertEqual(
            [m.identifier(k) for k, m in config.teammates.items()], ["claude-opus-5-5", "gpt-6.2-sol", "qwen3:8b"]
        )
        agents = self.text("AGENTS.md")
        self.assertIn("Master: Claude Opus 5.5 (`claude-opus-5-5`).", agents)
        self.assertIn("Other models: GPT-6.2 Sol (`gpt-6.2-sol`), qwen3:8b (`qwen3:8b`).", agents)

    def test_the_master_question_takes_one_answer_only(self):
        code, out, _ = self.answer("1, 5", "0", "9", "gpt-6.2-sol", "", "y")
        self.assertEqual(code, 0)
        self.assertIn("'1, 5' is not in the list", out)
        config = load_config(self.root)
        self.assertEqual(self.lead(), "gpt-6.2-sol")
        self.assertEqual(len(config.teammates), 1)
        self.assertNotIn("Other models:", self.text("AGENTS.md"))

    def test_repeated_unusable_answers_stop(self):
        code, _, err = self.answer(*["yes"] * 5)
        self.assertEqual(code, 1)
        self.assertIn("No usable answer", err)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_a_local_model_can_be_the_master(self):
        self.assertEqual(self.answer("8", "my, model", "8", "lmstudio/google/gemma-4", "", "y")[0], 0)
        config = load_config(self.root)
        self.assertEqual(self.lead(), "lmstudio/google/gemma-4")
        plan = parse_plan("## Phase 1: A\n\n- [ ] Book · `assigned_to: lmstudio/google/gemma-4`\n", config)
        self.assertEqual(plan.tasks[0].assignee, "lmstudio/google/gemma-4")
        self.assertIn("lmstudio/google/gemma-4", run_cli("team", "--project", str(self.root))[1])

    def test_skipping_and_end_of_input(self):
        self.assertEqual(self.answer(EOFError())[0], 1)
        self.assertFalse((self.root / "sk8r.toml").exists())
        self.assertEqual(self.answer("", "y")[0], 0)
        config = load_config(self.root)
        self.assertIsNone(config.agents)
        self.assertNotIn("Master:", self.text("AGENTS.md"))

    def test_flags_never_ask_and_undo_reverses(self):
        with mock.patch("builtins.input", side_effect=AssertionError("asked")):
            for args in (
                ("--dry-run",),
                ("--json", "--yes", "--claude-md", "--master", "Claude Opus 5.5", "--model", "qwen3:8b"),
            ):
                code, out, err = self.cli(*args)
                self.assertEqual(code, 0, err)
                if args == ("--dry-run",):
                    self.assertIn("set one with --master NAME", out)
                    self.assertFalse((self.root / "sk8r.toml").exists())
        plan = "\n".join(json.loads(out)["plan"])
        self.assertIn("record master Claude Opus 5.5 (claude-opus-5-5) and other models qwen3:8b", plan)
        self.assertIn("Create CLAUDE.md, which imports AGENTS.md for Claude", plan)
        self.assertFalse({"agents-block-stale", "entry-file-missing", "master-stale"} & self.codes())
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        for name in ("sk8r.toml", "AGENTS.md", "CLAUDE.md"):
            self.assertFalse((self.root / name).exists(), name)

    def test_refusals_write_nothing(self):
        for args, message in (
            (("--model", "gpt-6.2-sol"), "choose the one master"),
            (("--master", 'say "hi"'), "not a usable model name"),
            (("--master", "two  spaces"), "not a usable model name"),
            (("--master", "a|b"), "not a usable model name"),
            (("--master", "a\nb"), "not a usable model name"),
            (("--master", "a, b"), "not a usable model name"),
            (("--master=",), "not a usable model name"),
            (("--master", "a", "--master", "b"), "one master"),
            (("--master", "a", "--model="), "not a usable model name"),
            (("--master", "bad`name"), "not a usable model name"),
        ):
            with self.subTest(args):
                code, _, err = self.cli("--yes", *args)
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                self.assertFalse((self.root / "sk8r.toml").exists())
        self.assertEqual(run_cli("pack", "--master", "x", "--project", str(self.root))[0], 2)

    def test_rerun_keeps_the_master_adds_models_and_follows_the_settings(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        code, out, _ = self.cli("--yes", "--master", "gpt-6.2-sol", "--model", "gpt-6.2-sol")
        self.assertEqual(code, 0)
        self.assertIn("Keeping the configured master: claude-opus-5-5", out)
        self.assertIn("review its proposed update to [agents] lead in sk8r.toml", out)
        self.assertEqual(self.lead(), "claude-opus-5-5")
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes().replace(b'lead = "claude-opus-5-5"', b'lead = "gpt-6.2-sol"'))
        self.assertIn("master-stale", self.codes())
        # Without --general: a general project keeps its own instructions.
        self.assertEqual(run_cli("pack", "init", "--yes", "--project", str(self.root))[0], 0)
        self.assertIn("Master: GPT-6.2 Sol", self.text("AGENTS.md"))
        self.assertIn("latest entries of `log.md`", self.text("AGENTS.md"))
        self.assertNotIn("master-stale", self.codes())

    def test_existing_settings_are_kept(self):
        before = (
            '# mine\r\nschema_version = 1\r\n[project]\r\nname = "x"\r\n\r\n[teammates.gpt-6-2-sol]\r\n'
            'display_name = "Other"\r\nmaker = "M"\r\nmodel = "other"'
        )
        write_config(self.root, before)
        self.assertEqual(self.cli("--yes", "--master", "gpt-6.2-sol", "--model", "other")[0], 0)
        raw = (self.root / "sk8r.toml").read_bytes()
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertTrue(raw.startswith(b"# mine\r\n"))
        mates = tomllib.loads(raw.decode())["teammates"]
        self.assertEqual(
            {k: v["model"] for k, v in mates.items()}, {"gpt-6-2-sol": "other", "gpt-6-2-sol-2": "gpt-6.2-sol"}
        )

    def test_team_init_takes_over_the_master_lines(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5", "--model", "gpt-6.2-sol")[0], 0)
        self.assertEqual(run_cli("team", "init", "--yes", "--project", str(self.root))[0], 0)
        self.assertNotIn("Master: Claude", self.text("AGENTS.md"))
        self.assertIn("**Lead:** Claude Opus 5.5", self.text("AGENTS.md"))
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertNotIn("Master: Claude", self.text("AGENTS.md"))
        self.assertFalse({"agents-block-stale", "entry-file-missing", "master-stale"} & self.codes())

    def test_existing_claude_file_gets_the_import_once(self):
        path = self.root / "CLAUDE.md"
        path.write_bytes(b"Mine.\xff\r\n")
        for _ in range(2):
            self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
            self.assertTrue(path.read_bytes().startswith(b"Mine.\xff\r\n"))
            self.assertEqual(path.read_bytes().count(b"@AGENTS.md"), 1)

    def test_claude_file_that_needs_no_change(self):
        path = self.root / "CLAUDE.md"
        path.write_bytes(b"@AGENTS.md\n")
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.assertEqual(path.read_bytes(), b"@AGENTS.md\n")
        self.assertNotIn("entry-file-missing", self.codes())

    def test_project_without_entry_files(self):
        write_config(self.root, 'schema_version = 1\n[project]\nname = "x"\n[agents]\nentry_files = []\n')
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertFalse((self.root / "CLAUDE.md").exists())

    def test_explicit_empty_entry_files_leaves_existing_claude_file_alone(self):
        write_config(self.root, 'schema_version = 1\n[project]\nname = "x"\n[agents]\nentry_files = []\n')
        path = self.root / "CLAUDE.md"
        original = b"My own Claude notes.\r\n"
        path.write_bytes(original)

        code, _, err = run_cli("team", "init", "--yes", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertEqual(path.read_bytes(), original)
        code, _, err = self.cli("--yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(path.read_bytes(), original)
        self.assertNotIn("entry-file-missing", self.codes())

    def test_linked_claude_file_is_left_alone(self):
        (self.root / "AGENTS.md").write_bytes(b"Mine.\n")
        symlink_or_skip(self, self.root / "CLAUDE.md", self.root / "AGENTS.md", directory=False)
        code, out, err = self.cli("--yes", "--master", "claude-opus-5-5")
        self.assertEqual(code, 0, err)
        self.assertNotIn("is a link", out)
        self.assertTrue((self.root / "CLAUDE.md").is_symlink())
        self.assertNotIn("entry-file-missing", self.codes())

    def test_import_detection(self):
        for raw, expected in (
            (b"@AGENTS.md", True),
            (b"See @./AGENTS.md first", True),
            (b"Read `@AGENTS.md`", False),
            (b"@docs/AGENTS.md", False),
            (b"Read AGENTS.md", False),
            (b"\xef\xbb\xbf@AGENTS.md\r\n", True),
            (b"- @AGENTS.md\n", True),
            (b"@AGENTS.md.example", False),
            (b"@AGENTS.md/x", False),
            (b"me@AGENTS.md", False),
            (b"```text\n@AGENTS.md\n```\n", False),
            (b"~~~\n```\n@AGENTS.md\n~~~\n", False),
            (b"````\n```\n@AGENTS.md\n````\n", False),
            (b"- ```\n  @AGENTS.md\n  ```\n", False),
            (b"```\nx\n```\n@AGENTS.md\n", True),
            (b"```\n@AGENTS.md\n", False),
            (b"```\n    ```\n@AGENTS.md\n```\n", False),
            (b"```\n> ```\n@AGENTS.md\n```\n", False),
            (b"```\n- ```\n@AGENTS.md\n```\n", False),
            (b"10. ```\n    x\n    ```\n\n@AGENTS.md\n", True),
            (b"1. - ```\n     @AGENTS.md\n     ```\n", False),
            (b"> ```\n> x\n> ```\n\n@AGENTS.md\n", True),
            (b"Example:\n\n    @AGENTS.md\n", False),
            (b"`one\n@AGENTS.md two`", False),
            (b"A stray ` here.\n\n@AGENTS.md\n\nAnother `.", True),
            (b"<!-- @AGENTS.md -->", False),
            (b"Text <!-- ` --> `@AGENTS.md literal`.", False),
            (b"Text <!-- ` --> ` @AGENTS.md literal`.", False),
            (b"# One `\n` @AGENTS.md `", False),  # a heading ends at its line
            (b"One `\n    two\n @AGENTS.md `", False),  # an indented line goes on with the text
            (b"-     @AGENTS.md\n", False),  # indented text in a list
            (b'<a title="x > y\n@AGENTS.md ">', False),
            (b"We use `uv` here. See @AGENTS.md for `more`.", True),
            (b"- `uv`\n- `git`\n- @AGENTS.md\n", True),
            (b"<!--\n@AGENTS.md\n-->\n", False),
            (b"Text <!-- @AGENTS.md --> text", False),
            (b"The `<!--` sign.\n\n@AGENTS.md\n", True),
            (b"<!-- sk8r:entry -->\n@AGENTS.md\n<!-- /sk8r:entry -->\n", True),
        ):
            with self.subTest(raw):
                self.assertEqual(imports_file(raw, "AGENTS.md"), expected)

    def test_mentions_that_import_nothing_get_the_import(self):
        path = self.root / "CLAUDE.md"
        for before in (b"@AGENTS.md.example\n", b"```\n@AGENTS.md\n```\n"):
            with self.subTest(before):
                path.write_bytes(before)
                self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
                self.assertTrue(path.read_bytes().startswith(before))
                self.assertTrue(imports_file(path.read_bytes(), "AGENTS.md"))
                path.write_bytes(before)
                self.assertIn("entry-file-missing", self.codes())

    def test_markers_in_an_example_are_left_alone(self):
        path = self.root / "CLAUDE.md"
        for inner in (b"Mine.", b"@AGENTS.md"):
            with self.subTest(inner):
                before = b"```\n    ```\n<!-- sk8r:entry -->\n" + inner + b"\n<!-- /sk8r:entry -->\n```\n"
                path.write_bytes(before)
                self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
                self.assertTrue(path.read_bytes().startswith(before))
                self.assertNotIn("entry-file-missing", self.codes())
                path.write_bytes(before)
                self.assertIn("entry-file-missing", self.codes())

    def test_markers_that_may_be_in_an_example_are_refused(self):
        sample = b"<!-- sk8r:entry -->\nMine.\n<!-- /sk8r:entry -->\n"
        path = self.root / "CLAUDE.md"
        for before in (
            b"- Example:\n\n  ```\n  x\n```\n" + sample + b"```\n",  # the list item ends, and a new code block opens
            b"  <div>\n```\n\n" + sample + b"```\n",  # the first signs are HTML text, or a list item ends before them
        ):
            with self.subTest(before):
                path.write_bytes(before)
                code, _, err = self.cli("--yes", "--master", "bonsai-2:27b")
                self.assertEqual(code, 1)
                self.assertIn("not clear whether", err)
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse((self.root / "sk8r.toml").exists())

    def test_markers_after_ordinary_examples_are_found(self):
        sample = b"<!-- sk8r:entry -->\nOld.\n<!-- /sk8r:entry -->\n"
        for before in (
            b"> ```\n> x\n\nText.\n\n",  # the code block ends with its quote
            b"> ```\nText.\n",
            b"- ```\n  x\n  ```\n",
            b"- ```\n  x\nText.\n\n",  # and with its list item
            b"1. Do this:\n\n   ```sh\n   x\n\n   y\n   ```\n\n2. Then that.\n\n",
            b"1.  Do this:\n\n    ```sh\n    x\n\n    y\n    ```\n\n2.  Then that.\n\n",
            b"- a\n  - b\n\n    ```\n    x\n    ```\n\n",
            b"Text.\n\n    indented\n    ```\n    more\n    ```\n\n",
            b"<pre>\n```\n</pre>\n",
            b"<details>\n<summary>More</summary>\n\n```\nx\n\ny\n```\n\n</details>\n\n",
            b"<https://example.org>\n```\nx\n\ny\n```\n",
            b"<details>\n<summary>More</summary>\n```sh\nx\n```\n</details>\n\nText.\n\n",  # the signs are HTML text
            b"<b>Text\n```\nx\n```\n\n",  # not an element that hides them
            b"~~~\n```\n~~~\n",
            b"<!-- one\n```\ntwo -->\n",
            b"\xef\xbb\xbf",
        ):
            with self.subTest(before):
                raw = before + sample
                self.assertEqual(
                    block(raw, b"<!-- sk8r:entry -->", b"<!-- /sk8r:entry -->", b"New.\n"),
                    raw.replace(b"Old.", b"New."),
                )
                self.assertEqual(block(before, b"<!-- a -->", b"<!-- b -->", b"")[: len(before)], before)

    def test_markers_inside_an_example_are_no_markers(self):
        sample = b"<!-- sk8r:entry -->\nMine.\n<!-- /sk8r:entry -->\n"
        for before, after in (
            (b"```\n", b"```\n"),
            (b"<pre>\n", b"</pre>\n"),
            (b"~~~ md\n```\n", b"~~~\n"),
            (b"    ```\n```\n", b"```\n"),  # indented text, then a real code block
            (b"1. Example:\n\n    ```\n    x\n```\n", b"```\n"),  # the list item ends, and a new code block opens
            (b"- ```\n  x\n```\n", b"```\n"),
            (b"> ```\n> x\n```\n", b"```\n"),
        ):
            with self.subTest(before):
                raw = before + sample + after
                new = block(raw, b"<!-- sk8r:entry -->", b"<!-- /sk8r:entry -->", b"New.\n")
                self.assertEqual(new, raw + sample.replace(b"Mine.", b"New."))

    def test_the_byte_order_mark_stays_before_a_replaced_block(self):
        path = self.root / "AGENTS.md"
        path.write_bytes(b"\xef\xbb\xbf<!-- sk8r:start-here -->\nOld.\n<!-- /sk8r:start-here -->\nMine.\n")
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf<!-- sk8r:start-here -->\nRead "))
        self.assertEqual(path.read_bytes().count(b"\xef\xbb\xbf"), 1)
        self.assertTrue(path.read_bytes().endswith(b"<!-- /sk8r:start-here -->\nMine.\n"))

    def test_an_example_of_the_other_blocks_is_left_alone(self):
        example = (
            b"```\n<!-- sk8r:start-here -->\nMaster: Example\n<!-- /sk8r:start-here -->\n"
            b"<!-- sk8r:agents:start -->\nOld\n<!-- sk8r:agents:end -->\n```\n"
        )
        path = self.root / "AGENTS.md"
        path.write_bytes(example)
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.assertIn("Master: Claude Opus 5.5", self.text("AGENTS.md"))
        self.assertEqual(run_cli("team", "init", "--yes", "--project", str(self.root))[0], 0)
        self.assertTrue(path.read_bytes().startswith(example))
        self.assertNotIn("Master: Claude Opus 5.5", self.text("AGENTS.md"))
        self.assertFalse({"agents-block-stale", "entry-file-missing", "master-stale"} & self.codes())
        path.write_bytes(b"```\nnever closed\n")
        self.assertIn("never closed", self.cli("--yes")[2])
        self.assertEqual(path.read_bytes(), b"```\nnever closed\n")

    def test_imports_from_other_folders_and_with_spaces(self):
        write_config(
            self.root,
            'schema_version = 1\n[project]\nname = "x"\n[agents]\nagreement = "docs/team rules.md"\n'
            'entry_files = ["CLAUDE.md", "docs/CLAUDE.md", "app/CLAUDE.md"]\n',
        )
        self.assertEqual(run_cli("team", "init", "--yes", "--project", str(self.root))[0], 0)
        for name, line in (
            ("CLAUDE.md", "@docs/team\\ rules.md\n"),
            ("docs/CLAUDE.md", "@team\\ rules.md\n"),
            ("app/CLAUDE.md", "@../docs/team\\ rules.md\n"),
        ):
            self.assertIn("\n" + line, self.text(name))
        self.assertNotIn("entry-file-missing", self.codes())
        (self.root / "app/CLAUDE.md").write_bytes(b"@docs/team\\ rules.md\n")
        self.assertIn("entry-file-missing", self.codes())

    def test_broken_claude_files_are_refused_and_reported(self):
        path = self.root / "CLAUDE.md"
        for before, message in (
            (b"<!-- sk8r:entry -->\n", "Ambiguous adoption markers"),
            (b"```\nnever closed\n", "never closed"),
        ):
            with self.subTest(before):
                path.write_bytes(before)
                code, _, err = self.cli("--yes", "--master", "claude-opus-5-5")
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse((self.root / "sk8r.toml").exists())
        path.unlink()
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        path.write_bytes(b"<!-- sk8r:entry -->\n")
        self.assertIn("entry-file-missing", self.codes())

    def test_an_agreement_elsewhere_keeps_its_import(self):
        write_config(self.root, 'schema_version = 1\n[project]\nname = "x"\n[agents]\nagreement = "docs/team.md"\n')
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5", "--model", "other")[0], 0)
        self.assertEqual(run_cli("team", "init", "--yes", "--claude-md", "--project", str(self.root))[0], 0)
        claude = self.text("CLAUDE.md")
        self.assertIn("@docs/team.md", claude)
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes().replace(b'lead = "claude-opus-5-5"', b'lead = "other"'))
        code, out, _ = self.cli("--yes")
        self.assertEqual(code, 0)
        self.assertIn("Update the team agreement in docs/team.md", out)
        self.assertIn("**Lead:** other", self.text("docs/team.md"))
        self.assertEqual(self.text("CLAUDE.md"), claude)
        self.assertFalse({"agents-block-stale", "entry-file-missing"} & self.codes())

    def test_rerun_updates_the_team_agreement(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5", "--model", "gpt-6.2-sol")[0], 0)
        self.assertEqual(run_cli("team", "init", "--yes", "--project", str(self.root))[0], 0)
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes().replace(b'lead = "claude-opus-5-5"', b'lead = "gpt-6.2-sol"'))
        code, out, _ = self.cli("--yes")
        self.assertEqual(code, 0)
        self.assertIn("update its team agreement", out)
        self.assertIn("**Lead:** GPT-6.2 Sol", self.text("AGENTS.md"))
        self.assertNotIn("agents-block-stale", self.codes())

    def test_hard_linked_instructions_are_refused_before_any_write(self):
        other = self.tmp / "other.md"
        other.write_bytes(b"Mine.\n")
        for name in ("CLAUDE.md", "AGENTS.md"):
            with self.subTest(name):
                path = self.root / name
                path.hardlink_to(other)
                code, _, err = self.cli("--yes", "--master", "claude-opus-5-5")
                self.assertEqual(code, 1)
                self.assertIn("hard-linked", err)
                self.assertTrue(path.samefile(other))
                self.assertFalse((self.root / "sk8r.toml").exists())
                path.unlink()
        # A hard-linked file that needs no change is fine.
        other.write_bytes(b"@AGENTS.md\n")
        (self.root / "CLAUDE.md").hardlink_to(other)
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.assertTrue((self.root / "CLAUDE.md").samefile(other))

    def test_a_hard_linked_pack_is_refused(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        pack, other = self.root / "docs/context-pack.md", self.tmp / "other.md"
        other.hardlink_to(pack)
        with (self.root / "TODO.md").open("a", encoding="utf-8") as handle:
            handle.write("- [ ] One more\n")
        code, out, _ = self.cli("--yes")  # it has nothing else to change, and says why the pack stays as it is
        self.assertEqual(code, 0)
        self.assertIn("Refresh skipped: docs/context-pack.md is out of date, and it is hard-linked", out)
        self.assertTrue(pack.samefile(other))
        code, _, err = run_cli("pack", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("hard-linked", err)
        self.assertTrue(pack.samefile(other))

    def test_a_plan_edit_during_adoption_does_not_split_a_hard_linked_pack(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.git("add", "-A")
        self.git("commit", "-qm", "adopt")
        self.assertEqual(run_cli("pack", "--project", str(self.root))[0], 0)
        pack, other = self.root / "docs/context-pack.md", self.tmp / "other.md"
        other.hardlink_to(pack)
        before = pack.read_bytes()
        (self.root / "CLAUDE.md").write_bytes(b"Mine.\n")

        def replace(target, old, new):
            replace_file(target, old, new)
            if target.name == "CLAUDE.md":
                with (self.root / "TODO.md").open("a", encoding="utf-8") as handle:
                    handle.write("- [ ] Added in between\n")

        with mock.patch("sk8r.packinit.replace_file", side_effect=replace):
            code, out, _ = self.cli("--yes")
        self.assertEqual(code, 0)
        self.assertIn("Refresh skipped", out)
        self.assertTrue(pack.samefile(other))
        self.assertEqual(pack.read_bytes(), before)

    def test_a_hard_linked_pack_does_not_matter_where_it_is_not_refreshed(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.git("add", "-A")
        self.git("commit", "-qm", "adopt")
        self.git("switch", "-qc", "feature")
        pack, other = self.root / "docs/context-pack.md", self.tmp / "other.md"
        other.hardlink_to(pack)
        code, out, err = self.cli("--yes", "--model", "other")
        self.assertEqual(code, 0, err)
        self.assertIn("Commit the adoption files on 'main', or merge them into it", out)
        self.assertTrue(pack.samefile(other))

    def test_a_hard_linked_pack_before_the_first_commit(self):
        self.git("update-ref", "-d", "HEAD")
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        pack, other = self.root / "docs/context-pack.md", self.tmp / "other.md"
        other.hardlink_to(pack)
        for option in ("--dry-run", "--yes"):
            code, _, err = self.cli(option)
            self.assertEqual(code, 0, err)
            self.assertTrue(pack.samefile(other))

    def test_a_hard_linked_pack_that_is_current_is_fine(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        self.git("add", "-A")
        self.git("commit", "-qm", "adopt")
        self.assertEqual(run_cli("pack", "--project", str(self.root))[0], 0)
        self.git("commit", "-q", "--allow-empty", "-am", "pack")
        self.assertEqual(run_cli("pack", "--check", "--project", str(self.root))[0], 0)
        pack, other = self.root / "docs/context-pack.md", self.tmp / "other.md"
        other.hardlink_to(pack)
        for option in ("--dry-run", "--yes"):
            code, _, err = self.cli(option)
            self.assertEqual(code, 0, err)
        (self.root / "CLAUDE.md").write_bytes(b"Mine.\n")  # another file needs a change, the pack does not
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertTrue(pack.samefile(other))

    def test_a_link_made_while_the_question_is_open_is_refused(self):
        path, other = self.root / "CLAUDE.md", self.tmp / "other.md"
        path.write_bytes(b"Mine.\n")

        def yes(_):
            other.hardlink_to(path)
            return "y"

        with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", side_effect=yes):
            code, _, err = self.cli("--master", "claude-opus-5-5", "--model", "other")
        self.assertEqual(code, 1)
        self.assertIn("hard-linked", err)
        self.assertTrue(path.samefile(other))
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_team_commands_refuse_hard_linked_instructions(self):
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
        path, other = self.root / "AGENTS.md", self.tmp / "other.md"
        other.hardlink_to(path)
        code, _, err = run_cli("team", "init", "--yes", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("hard-linked", err)
        other.unlink()
        self.assertEqual(run_cli("team", "init", "--yes", "--project", str(self.root))[0], 0)
        other.hardlink_to(path)
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes().replace(b'maker = "Anthropic"', b'maker = "Someone"'))
        code, _, err = run_cli("team", "refresh", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("hard-linked", err)
        self.assertTrue(path.samefile(other))

    def test_names_with_spaces_and_letters_of_any_language(self):
        names = ["two words", "modèle", "मॉडल", "模型", "模型_local", "模型_2"]
        args = [part for name in names[1:] for part in ("--model", name)]
        self.assertEqual(self.cli("--yes", "--master", names[0], *args)[0], 0)
        config = load_config(self.root)
        self.assertEqual(self.lead(), "two words")
        self.assertEqual([m.identifier(k) for k, m in config.teammates.items()], ["two words", *names[1:]])
        self.assertIn("Master: two words (`two words`).", self.text("AGENTS.md"))
        for name in names:
            plan = parse_plan(f"## Phase 1: A\n\n- [ ] Book · `assigned_to: {name}`\n", config)
            self.assertEqual((plan.tasks[0].assignee, plan.warnings), (name, ()))

    def test_settings_in_other_forms(self):
        start = 'schema_version = 1\n{}\n[project]\nname = "x"\n'
        path = self.root / "sk8r.toml"
        for line, message in (
            ("agents = { entry_files = [] }", "Write it as a [agents] table"),
            ("agents.entry_files = []", "Write it as a [agents] table"),
            ("teammates = {}", "Write it as a [teammates] table"),
            ('agents = "bad"', "agents must be a table"),
            ("teammates = 3", "teammates must be a table"),
        ):
            with self.subTest(line):
                path.write_text(start.format(line), encoding="utf-8")
                code, _, err = self.cli("--yes", "--master", "qwen3:8b")
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                self.assertEqual(path.read_text(encoding="utf-8"), start.format(line))
                self.assertFalse((self.root / "AGENTS.md").exists())
        path.write_text(start.format("") + "  [agents] # mine\n  entry_files = []\n", encoding="utf-8")
        code, _, err = self.cli("--yes", "--master", "qwen3:8b")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.lead(), "qwen3:8b")

    def test_json_never_asks_in_a_terminal(self):
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("builtins.input", side_effect=AssertionError("asked")),
        ):
            code, out, err = self.cli("--json", "--master", "claude-opus-5-5")
            self.assertEqual(code, 1)
            self.assertIn("--yes", err)
            self.assertTrue(json.loads(out)["plan"])
            self.assertFalse((self.root / "sk8r.toml").exists())
            self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5")[0], 0)
            code, out, err = run_cli("team", "init", "--json", "--project", str(self.root))
            self.assertEqual(code, 1)
            self.assertTrue(json.loads(out)["plan"])

    def test_a_terminal_asks_only_for_the_missing_answer(self):
        code, out, _ = self.answer("5", "n", flags=("--master", "claude-opus-5-5"))
        self.assertEqual(code, 1)
        self.assertNotIn("Which model is the master", out)
        self.assertIn("other models gpt-6.2-sol", out)
        code, out, _ = self.answer("1", "y", flags=("--model", "gpt-6.2-sol"))
        self.assertEqual(code, 0)
        self.assertNotIn("Which other models", out)
        self.assertEqual(self.lead(), "claude-opus-5-5")
        self.assertEqual(len(load_config(self.root).teammates), 2)

    def test_windows_line_endings_are_kept(self):
        names = ("AGENTS.md", "CLAUDE.md")
        for name in names:
            (self.root / name).write_bytes(b"# Mine\r\n\r\nText.")
        self.assertEqual(self.cli("--yes", "--master", "claude-opus-5-5", "--model", "gpt-6.2-sol")[0], 0)
        self.assertEqual(run_cli("team", "init", "--yes", "--project", str(self.root))[0], 0)
        before = [(self.root / name).read_bytes() for name in names]
        for raw in before:
            self.assertTrue(raw.startswith(b"# Mine\r\n\r\nText.\r\n"))
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertEqual([(self.root / name).read_bytes() for name in names], before)
        self.assertFalse({"agents-block-stale", "entry-file-missing", "master-stale"} & self.codes())

    def test_common_models_are_unique(self):
        self.assertEqual(len({item.identifier for item in COMMON}), len(COMMON))
        for item in COMMON:
            self.assertIs(model(item.identifier), item)
            self.assertIs(model(item.name.upper()), item)
