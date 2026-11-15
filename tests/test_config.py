import tomllib
import unittest
from pathlib import Path, PurePosixPath

from support import SAMPLE_CONFIG, TempDirTestCase, symlink_or_skip, write_config

from sk8r.config import ConfigError, load_config, parse_config

HEADER = 'schema_version = 1\n[project]\nname = "p"\n'
ONE_TAB = '[[run.dev.tabs]]\ntitle = "app"\ncommands = [["pnpm", "web"]]\n'


def issues_for(text: str, root: Path | None = None) -> list[str]:
    """Parse TOML text and return the validation issues as strings."""
    with unittest.TestCase().assertRaises(ConfigError) as caught:
        parse_config(tomllib.loads(text), source=Path("sk8r.toml"), root=root)
    return [str(issue) for issue in caught.exception.issues]


class ValidConfigTests(unittest.TestCase):
    def test_sample_config_parses_completely(self):
        config = parse_config(tomllib.loads(SAMPLE_CONFIG), source=Path("sk8r.toml"))
        self.assertEqual(config.schema_version, 1)
        self.assertEqual(config.project.name, "sample")
        self.assertEqual(config.project.records_branch, "main")
        self.assertEqual(list(config.run), ["dev", "web"])

        dev = config.run["dev"]
        self.assertEqual(dev.description, "Backend, worker and the app")
        self.assertEqual(dev.requires, (PurePosixPath("frontend/package.json"),))
        self.assertTrue(dev.hint.startswith("This branch has no app"))
        self.assertEqual([tab.title for tab in dev.tabs], ["backend", "worker", "app"])
        self.assertEqual(dev.tabs[0].dir, PurePosixPath("backend"))
        self.assertEqual(
            dev.tabs[0].commands,
            (
                ("poetry", "run", "python", "manage.py", "migrate"),
                ("poetry", "run", "python", "manage.py", "runserver_plus"),
            ),
        )
        phone = dev.variants["phone"]
        self.assertEqual(phone.description, "Served on the network")
        self.assertEqual(list(phone.replace), ["backend", "app"])
        self.assertEqual(phone.replace["app"], (("pnpm", "app"),))

    def test_defaults(self):
        config = parse_config(tomllib.loads(SAMPLE_CONFIG), source=Path("sk8r.toml"))
        web = config.run["web"]
        self.assertEqual(web.description, "")
        self.assertEqual(web.hint, "")
        self.assertEqual(web.requires, ())
        self.assertEqual(web.variants, {})
        self.assertEqual(web.tabs[0].dir, PurePosixPath("."))

    def test_run_section_is_optional(self):
        config = parse_config(tomllib.loads(HEADER + 'records_branch = "trunk"\n'), source=Path("sk8r.toml"))
        self.assertEqual(config.run, {})
        self.assertEqual(config.project.records_branch, "trunk")

    def test_empty_argument_after_the_program_is_allowed(self):
        config = parse_config(
            tomllib.loads(HEADER + '[[run.dev.tabs]]\ntitle = "a"\ncommands = [["echo", ""]]\n'),
            source=Path("sk8r.toml"),
        )
        self.assertEqual(config.run["dev"].tabs[0].commands, (("echo", ""),))


class SchemaErrorTests(unittest.TestCase):
    def assertIssue(self, text: str, expected: str) -> None:
        issues = issues_for(text)
        self.assertTrue(any(expected in issue for issue in issues), f"{expected!r} not in {issues}")

    def test_top_level(self):
        self.assertIssue('[project]\nname = "p"\n', "schema_version: is required")
        self.assertIssue("schema_version = 1\n", "project: is required")
        self.assertIssue("runz = 1\n" + HEADER, "runz: unknown key; did you mean 'run'?")
        self.assertIssue(
            'schema_version = "1"\n[project]\nname = "p"\n', "schema_version: must be an integer, not a string"
        )
        self.assertIssue('schema_version = true\n[project]\nname = "p"\n', "must be an integer, not a boolean")

    def test_unsupported_version_stops_further_checks(self):
        issues = issues_for("schema_version = 2\nbogus = 1\n")
        self.assertEqual(issues, ["schema_version: unsupported version 2; this sk8r reads version 1"])

    def test_project(self):
        self.assertIssue("schema_version = 1\n[project]\n", "project.name: is required")
        self.assertIssue('schema_version = 1\n[project]\nname = ""\n', "project.name: must not be empty")
        self.assertIssue('schema_version = 1\nproject = "p"\n', "project: must be a table, not a string")
        self.assertIssue(HEADER + "records_branch = 3\n", "project.records_branch: must be a string, not an integer")
        self.assertIssue(HEADER + 'nmae = "x"\n', "project.nmae: unknown key; did you mean 'name'?")

    def test_profiles(self):
        self.assertIssue("run = 1\n" + HEADER, "run: must be a table")
        self.assertIssue(HEADER + '[run.dev]\ndescription = "x"\n', "run.dev.tabs: is required")
        self.assertIssue(HEADER + "[run.dev]\ntabs = []\n", "run.dev.tabs: must contain at least one")
        self.assertIssue(
            HEADER + '[run."dev server"]\n' + ONE_TAB.replace("run.dev", 'run."dev server"'), "not a valid profile name"
        )
        self.assertIssue(
            HEADER + ONE_TAB + '[run.dev]\nrequires = "frontend"\n', "run.dev.requires: must be an array of paths"
        )
        self.assertIssue(HEADER + ONE_TAB + "[run.dev]\nhint = 5\n", "run.dev.hint: must be a string")
        self.assertIssue(
            HEADER + ONE_TAB + '[run.dev]\ndescripton = "x"\n',
            "run.dev.descripton: unknown key; did you mean 'description'?",
        )

    def test_tabs(self):
        two_tabs = HEADER + ONE_TAB + '[[run.dev.tabs]]\ntitle = "worker"\ndirr = "backend"\ncommands = [["w"]]\n'
        self.assertIssue(two_tabs, "run.dev.tabs[2].dirr: unknown key; did you mean 'dir'?")
        self.assertIssue(HEADER + "[[run.dev.tabs]]\ncommands = [['x']]\n", "run.dev.tabs[1].title: is required")
        self.assertIssue(HEADER + '[[run.dev.tabs]]\ntitle = "a"\n', "run.dev.tabs[1].commands: is required")
        self.assertIssue(HEADER + ONE_TAB + ONE_TAB, "run.dev.tabs[2].title: duplicate tab title 'app'")
        config = parse_config(tomllib.loads(HEADER + ONE_TAB.replace('"app"', '"my app"')), source=Path("sk8r.toml"))
        self.assertEqual(config.run["dev"].tabs[0].title, "my app")

    def test_commands(self):
        def tab(commands: str) -> str:
            return HEADER + f'[[run.dev.tabs]]\ntitle = "a"\ncommands = {commands}\n'

        self.assertIssue(tab('["pnpm", "web"]'), "each an array of arguments")
        self.assertIssue(tab("[]"), "must be a non-empty array of commands")
        self.assertIssue(tab('"pnpm web"'), "must be a non-empty array of commands")
        self.assertIssue(tab("[[]]"), "run.dev.tabs[1].commands[1]: must be a non-empty array of arguments")
        self.assertIssue(tab('[["ok"], ["pnpm", 3]]'), "run.dev.tabs[1].commands[2]: every argument must be a string")
        self.assertIssue(tab('[["", "x"]]'), "the program name must not be empty")

    def test_paths(self):
        for raw, fragment in {
            "/abs": "not absolute",
            "C:/x": "drive",
            "a/../b": "'..'",
            "back\\\\end": "forward slashes",
        }.items():
            with self.subTest(raw=raw):
                text = HEADER + f'[[run.dev.tabs]]\ntitle = "a"\ndir = "{raw}"\ncommands = [["x"]]\n'
                self.assertIssue(text, f"run.dev.tabs[1].dir: '{raw.replace(chr(92) * 2, chr(92))}'")
                self.assertIssue(text, fragment)
        self.assertIssue(
            HEADER + ONE_TAB + '[run.dev]\nrequires = ["ok", "../up"]\n',
            "run.dev.requires[2]: '../up' must not contain '..'",
        )

    def test_variants(self):
        base = HEADER + ONE_TAB
        self.assertIssue(base + "[run.dev.variants.phone]\n", "run.dev.variants.phone.replace: is required")
        self.assertIssue(
            base + "[run.dev.variants.phone]\nreplace = {}\n", "must replace the commands of at least one tab"
        )
        self.assertIssue(
            base + '[run.dev.variants.phone]\nreplace = { backend = [["x"]] }\n',
            "run.dev.variants.phone.replace.backend: no tab titled 'backend' in this profile (tabs: app)",
        )
        self.assertIssue(base + '[run.dev.variants.phone]\nreplace = { app = ["x"] }\n', "each an array of arguments")
        self.assertIssue(
            base + '[run.dev.variants."on phone"]\nreplace = { app = [["x"]] }\n', "not a valid variant name"
        )
        self.assertIssue(
            base + '[run.dev.variants.phone]\nreplace = { app = [["x"]] }\nextra = 1\n',
            "run.dev.variants.phone.extra: unknown key",
        )
        self.assertIssue(base + "[run.dev]\nvariants = 3\n", "run.dev.variants: must be a table")

    def test_all_problems_are_reported_together(self):
        text = (
            'schema_version = 1\n[project]\nnmae = "p"\n[[run.dev.tabs]]\ntitle = "a"\ndir = "/abs"\ncommands = ["x"]\n'
        )
        issues = issues_for(text)
        self.assertEqual(len(issues), 4, issues)  # unknown nmae, missing name, dir, commands


class LoadConfigTests(TempDirTestCase):
    def test_loads_from_repository_root(self):
        write_config(self.tmp, SAMPLE_CONFIG)
        config = load_config(self.tmp)
        self.assertEqual(config.source, self.tmp / "sk8r.toml")
        self.assertEqual(config.project.name, "sample")

    def test_missing_file(self):
        with self.assertRaises(ConfigError) as caught:
            load_config(self.tmp)
        self.assertIn("no sk8r.toml found", str(caught.exception))

    def test_invalid_toml(self):
        write_config(self.tmp, "schema_version = \n")
        with self.assertRaises(ConfigError) as caught:
            load_config(self.tmp)
        self.assertIn("is not valid TOML", str(caught.exception))

    def test_not_utf8(self):
        (self.tmp / "sk8r.toml").write_bytes(b'schema_version = 1\n[project]\nname = "caf\xe9"\n')
        with self.assertRaises(ConfigError) as caught:
            load_config(self.tmp)
        self.assertIn("is not valid UTF-8", str(caught.exception))

    def test_multiple_problems_are_listed(self):
        write_config(self.tmp, 'schema_version = 1\n[project]\nnmae = "p"\n')
        with self.assertRaises(ConfigError) as caught:
            load_config(self.tmp)
        message = str(caught.exception)
        self.assertIn("has 2 problems:", message)
        self.assertIn("  project.nmae: unknown key", message)

    def test_link_escaping_through_dir_is_rejected(self):
        root = self.tmp / "repo"
        root.mkdir()
        symlink_or_skip(self, root / "elsewhere", self.tmp)
        write_config(root, HEADER + '[[run.dev.tabs]]\ntitle = "a"\ndir = "elsewhere"\ncommands = [["x"]]\n')
        with self.assertRaises(ConfigError) as caught:
            load_config(root)
        self.assertIn("run.dev.tabs[1].dir: 'elsewhere' points outside the repository", str(caught.exception))

    def test_settings_file_linked_from_outside_is_rejected(self):
        root = self.tmp / "repo"
        root.mkdir()
        outside = write_config(self.tmp, SAMPLE_CONFIG)
        symlink_or_skip(self, root / "sk8r.toml", outside, directory=False)
        with self.assertRaises(ConfigError) as caught:
            load_config(root)
        self.assertIn("points outside the repository", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
