import json
import os
import stat
import subprocess
import sys
import tomllib
import unittest
from importlib import resources
from pathlib import Path
from unittest import mock

from support import (
    SAMPLE_CONFIG,
    TempDirTestCase,
    build_sample_tree,
    init_repo,
    symlink_or_skip,
    write_config,
)
from support import (
    run_cli as _original_run_cli,
)

from sk8r.config import load_config
from sk8r.init import InitError, plan_init, write_plan
from sk8r.presets import PresetError, load_preset
from sk8r.tomlwriter import dump_profiles

MINIMAL = 'schema_version = 1\n\n[project]\nname = "p"\n'
DASHES = "-" * 60 + "\n"


def listing(root: Path) -> list[str]:
    return sorted(entry.name for entry in root.iterdir() if entry.name != ".git")


def run_cli(*args: str) -> tuple[int, str, str]:
    code, out, err = _original_run_cli(*args)
    # Choice provenance is independently covered by retry tests; these tests
    # continue to compare the exact generated TOML and surrounding CLI text.
    out = "\n".join(
        line
        for line in out.split("\n")
        if not (
            line.startswith("# ") and any(marker in line for marker in ("(default)", "(explicit)", "(inferred from"))
        )
    )
    return code, out, err


class InitTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = init_repo(self.tmp / "répo with spaces")
        self.target = self.root / "sk8r.toml"

    def init(self, *args: str) -> tuple[int, str, str]:
        return run_cli("init", "--project", str(self.root), *args)


class PlanAndWriteTests(InitTestCase):
    def test_setup_appends_preserving_existing_bytes(self):
        for newline in ("\n", "\r\n"):
            old = (MINIMAL + "# preserved ü").replace("\n", newline).encode("utf-8")
            self.target.write_bytes(old)
            plan = plan_init(self.root, load_preset("django-vite"), {"python": "plain", "node": "npm"}, {"dev": "web"})
            write_plan(plan)
            self.assertTrue(self.target.read_bytes().startswith(old))
            config = load_config(self.root)
            self.assertEqual(config.run["web"].setup[0].commands, (("npm", "install"),))
            self.assertEqual(len(config.run["web"].setup), 1)
            self.assertNotIn(b"when =", self.target.read_bytes())

    def test_creates_a_minimal_file_named_after_the_folder(self):
        preset = load_preset("django-vite")
        plan = plan_init(self.root, preset)
        self.assertFalse(self.target.exists())
        self.assertTrue(plan.creating)
        self.assertEqual(plan.profiles, ("dev",))
        write_plan(plan)
        data = self.target.read_bytes()
        self.assertEqual(data, plan.new_bytes)
        self.assertNotIn(b"\r", data)
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        text = data.decode("utf-8")
        self.assertTrue(
            text.startswith(
                'schema_version = 1\n\n[project]\nname = "répo with spaces"\n\n# Added by sk8r init --preset django-vite\n[run.dev]\n'
            )
        )
        self.assertEqual(tomllib.loads(text)["run"], preset.render())
        config = load_config(self.root)
        self.assertEqual(config.project.name, "répo with spaces")
        self.assertEqual(listing(self.root), ["sk8r.toml"])

    def test_appends_without_rewriting_existing_text(self):
        old = SAMPLE_CONFIG.replace("[run.web]", "# a comment that must survive\n[run.web]").encode("utf-8")
        self.target.write_bytes(old)
        preset = load_preset("python-server")
        plan = plan_init(self.root, preset, {"port": "8123", "dir": "my site"})
        self.assertFalse(plan.creating)
        self.assertEqual(self.target.read_bytes(), old)
        write_plan(plan)
        new = self.target.read_bytes()
        self.assertTrue(new.startswith(old))
        added = new[len(old) :].decode("utf-8")
        self.assertEqual(added, plan.addition)
        self.assertTrue(
            added.startswith(
                '\n# Added by sk8r init --preset python-server --set port=8123 --set dir="my site"\n[run.serve]\n'
            )
        )
        config = load_config(self.root)
        self.assertEqual(list(config.run), ["dev", "web", "serve"])
        tab = config.run["serve"].tabs[0]
        self.assertEqual(tab.commands, (("python", "-m", "http.server", "8123", "--bind", "127.0.0.1"),))
        self.assertEqual(tab.check_url, "http://127.0.0.1:8123/")
        self.assertEqual(str(tab.dir), "my site")
        self.assertEqual(listing(self.root), ["sk8r.toml"])

    def test_keeps_crlf_newlines(self):
        old = MINIMAL.replace("\n", "\r\n").encode("utf-8")
        self.target.write_bytes(old)
        write_plan(plan_init(self.root, load_preset("django-vite")))
        new = self.target.read_bytes()
        self.assertTrue(new.startswith(old + b"\r\n# Added by sk8r init --preset django-vite\r\n[run.dev]\r\n"))
        self.assertEqual(new.replace(b"\r\n", b"").count(b"\n"), 0)
        self.assertEqual(new.replace(b"\r\n", b"").count(b"\r"), 0)
        self.assertTrue(new.endswith(b"]\r\n"))
        self.assertEqual(list(load_config(self.root).run), ["dev"])

    def test_keeps_lf_newlines_even_with_a_stray_crlf(self):
        old = (MINIMAL + "# one windows line\r\n").encode("utf-8")
        self.target.write_bytes(old)
        write_plan(plan_init(self.root, load_preset("python-server")))
        new = self.target.read_bytes()
        self.assertTrue(new.startswith(old))
        self.assertNotIn(b"\r", new[len(old) :])

    def test_adds_the_missing_final_newline_first(self):
        for style, newline in (("lf", "\n"), ("crlf", "\r\n")):
            with self.subTest(style=style):
                old = MINIMAL.replace("\n", newline).encode("utf-8").rstrip()
                self.target.write_bytes(old)
                write_plan(plan_init(self.root, load_preset("python-server")))
                new = self.target.read_bytes()
                nl = newline.encode()
                self.assertTrue(new.startswith(old + nl + nl + b"# Added by sk8r init --preset python-server" + nl))
                load_config(self.root)

    def test_one_blank_line_separates_the_addition(self):
        for ending, separator in ((b"", b"\n"), (b"\n", b""), (b"\n\n", b"")):
            with self.subTest(ending=ending):
                old = MINIMAL.encode("utf-8") + ending
                self.target.write_bytes(old)
                write_plan(plan_init(self.root, load_preset("python-server")))
                self.assertTrue(self.target.read_bytes().startswith(old + separator + b"# Added by"))

    def test_conflicts_list_every_name_and_write_nothing(self):
        write_config(self.root, SAMPLE_CONFIG)
        before = self.target.read_bytes()
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        message = str(caught.exception)
        self.assertIn("already has a profile named: dev", message)
        self.assertIn("--rename dev=<new-name>", message)
        self.assertIn("Nothing written.", message)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(listing(self.root), ["sk8r.toml"])

    def test_rename_avoids_a_conflict_but_not_onto_another_existing_name(self):
        write_config(self.root, SAMPLE_CONFIG)
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"), renames={"dev": "web"})
        self.assertIn("already has a profile named: web", str(caught.exception))
        plan = plan_init(self.root, load_preset("django-vite"), renames={"dev": "vite"})
        write_plan(plan)
        self.assertIn(
            b"# Added by sk8r init --preset django-vite --rename dev=vite\n[run.vite]\n", self.target.read_bytes()
        )
        config = load_config(self.root)
        self.assertEqual(list(config.run), ["dev", "web", "vite"])
        self.assertEqual(list(config.run["vite"].variants), ["lan"])

    def test_bad_values_and_renames_write_nothing(self):
        with self.assertRaises(PresetError):
            plan_init(self.root, load_preset("django-vite"), {"port": "0"})
        with self.assertRaises(PresetError):
            plan_init(self.root, load_preset("django-vite"), renames={"nope": "x"})
        self.assertEqual(listing(self.root), [])

    def test_invalid_existing_file_stops_and_points_at_config_check(self):
        cases = {
            "invalid settings": (b'schema_version = 1\n[project]\nnmae = "p"\n', "project.nmae: unknown key"),
            "invalid TOML": (b"schema_version = \n", "is not valid TOML"),
            "not UTF-8": (b'schema_version = 1\n[project]\nname = "\xff"\n', "is not valid UTF-8"),
            "byte order mark": (b"\xef\xbb\xbf" + MINIMAL.encode(), "is not valid TOML"),
            "empty": (b"", "schema_version: is required"),
        }
        for label, (content, fragment) in cases.items():
            with self.subTest(label):
                self.target.write_bytes(content)
                with self.assertRaises(InitError) as caught:
                    plan_init(self.root, load_preset("django-vite"))
                self.assertIn(fragment, str(caught.exception))
                self.assertIn("`sk8r config check`", str(caught.exception))
                self.assertEqual(self.target.read_bytes(), content)
                self.assertEqual(listing(self.root), ["sk8r.toml"])

    def test_result_that_would_not_parse_writes_nothing(self):
        content = b'schema_version = 1\nrun = {}\n\n[project]\nname = "p"\n'
        self.target.write_bytes(content)
        load_config(self.root)  # valid on its own
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        self.assertIn("would make", str(caught.exception))
        self.assertIn("Nothing written.", str(caught.exception))
        self.assertEqual(self.target.read_bytes(), content)
        self.assertEqual(listing(self.root), ["sk8r.toml"])

    def test_result_that_fails_validation_writes_nothing(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        if sys.platform == "win32":  # junctions need no privilege, unlike symbolic links
            made = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(self.root / "backend"), str(outside)],
                capture_output=True,
                check=False,
            )
            if made.returncode != 0:
                self.skipTest("could not create a directory junction")
        else:
            symlink_or_skip(self, self.root / "backend", outside)
        write_config(self.root, MINIMAL)
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        self.assertIn("the result would not be valid; nothing written.", str(caught.exception))
        self.assertIn("points outside the repository", str(caught.exception))
        self.assertEqual(self.target.read_bytes(), MINIMAL.encode())
        self.assertEqual(listing(self.root), ["backend", "sk8r.toml"])

    def test_refuses_a_symlinked_settings_file(self):
        real = self.tmp / "real.toml"
        real.write_bytes(MINIMAL.encode())
        symlink_or_skip(self, self.target, real, directory=False)
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        self.assertIn("is a link", str(caught.exception))
        self.assertEqual(real.read_bytes(), MINIMAL.encode())
        self.assertTrue(self.target.is_symlink())

    def test_refuses_a_dangling_symlink(self):
        symlink_or_skip(self, self.target, self.tmp / "missing.toml", directory=False)
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        self.assertIn("is a link", str(caught.exception))
        self.assertFalse((self.tmp / "missing.toml").exists())

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows-only")
    def test_refuses_a_windows_junction(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(self.target), str(elsewhere)], capture_output=True, check=False
        )
        if made.returncode != 0:
            self.skipTest("could not create a directory junction")
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        self.assertIn("is a link", str(caught.exception))
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_refuses_a_folder_named_like_the_settings_file(self):
        self.target.mkdir()
        with self.assertRaises(InitError) as caught:
            plan_init(self.root, load_preset("django-vite"))
        self.assertIn("is not a regular file", str(caught.exception))

    def test_a_link_that_appears_before_writing_is_refused(self):
        plan = plan_init(self.root, load_preset("django-vite"))
        real = self.tmp / "real.toml"
        real.write_bytes(MINIMAL.encode())
        symlink_or_skip(self, self.target, real, directory=False)
        with self.assertRaises(InitError):
            write_plan(plan)
        self.assertEqual(real.read_bytes(), MINIMAL.encode())
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(listing(self.root), ["sk8r.toml"])

    def test_failed_replace_cleans_up_and_leaves_the_file_alone(self):
        write_config(self.root, MINIMAL)
        plan = plan_init(self.root, load_preset("django-vite"))
        seen: list[str] = []

        def fail(source, destination):
            seen.extend(listing(self.root))
            raise PermissionError("replace refused")

        with mock.patch("sk8r.safewrite.os.replace", side_effect=fail), self.assertRaises(InitError) as caught:
            write_plan(plan)
        self.assertIn("could not be written: replace refused", str(caught.exception))
        self.assertEqual(len(seen), 2)  # the temporary file sat beside the target
        self.assertTrue(any(name.startswith(".sk8r.toml.") and name.endswith(".tmp") for name in seen))
        self.assertEqual(listing(self.root), ["sk8r.toml"])
        self.assertEqual(self.target.read_bytes(), MINIMAL.encode())

    def test_failed_write_when_creating_leaves_nothing_behind(self):
        plan = plan_init(self.root, load_preset("django-vite"))
        with (
            mock.patch("sk8r.safewrite.os.fsync", side_effect=OSError("disk full")),
            self.assertRaises(InitError),
        ):
            write_plan(plan)
        self.assertEqual(listing(self.root), [])

    def test_a_file_changed_since_planning_is_not_overwritten(self):
        write_config(self.root, MINIMAL)
        plan = plan_init(self.root, load_preset("django-vite"))
        edited = (MINIMAL + "# edited meanwhile\n").encode()
        self.target.write_bytes(edited)
        with self.assertRaises(InitError) as caught:
            write_plan(plan)
        self.assertIn("changed while sk8r was working", str(caught.exception))
        self.assertEqual(self.target.read_bytes(), edited)
        self.assertEqual(listing(self.root), ["sk8r.toml"])

        self.target.unlink()
        with self.assertRaises(InitError):
            write_plan(plan)
        self.assertEqual(listing(self.root), [])

    def test_the_replacement_goes_through_a_temporary_file_in_the_same_folder(self):
        write_config(self.root, MINIMAL)
        plan = plan_init(self.root, load_preset("django-vite"))
        with mock.patch("sk8r.safewrite.os.replace", wraps=os.replace) as replace:
            write_plan(plan)
        calls = [call for call in replace.call_args_list if Path(call.args[1]) == self.target]
        self.assertEqual(len(calls), 1)
        (source, destination), _ = calls[0]
        self.assertEqual(Path(source).parent, self.root)
        self.assertEqual(Path(destination), self.target)
        self.assertEqual(listing(self.root), ["sk8r.toml"])

    @unittest.skipIf(sys.platform == "win32", "POSIX permission bits")
    def test_keeps_the_permissions_of_an_existing_file(self):
        write_config(self.root, MINIMAL)
        os.chmod(self.target, 0o640)
        write_plan(plan_init(self.root, load_preset("django-vite")))
        self.assertEqual(stat.S_IMODE(os.stat(self.target).st_mode), 0o640)


class InitCommandTests(InitTestCase):
    def test_plain_python_omits_unmatched_setup_in_show_and_init(self):
        cases = [("python-server", None), *(("django-vite", node) for node in ("pnpm", "npm", "yarn"))]
        for preset, node in cases:
            with self.subTest(preset=preset, node=node):
                args = ["--set", "python=plain"]
                if node:
                    args.extend(["--set", f"node={node}"])
                code, shown, err = run_cli("presets", "show", preset, *args)
                self.assertEqual((code, err), (0, ""))
                code, preview, err = self.init("--preset", preset, *args, "--dry-run")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.init("--preset", preset, *args)[0], 0)
                written = self.target.read_text(encoding="utf-8")
                for text in (shown, preview, written):
                    self.assertNotIn("setup = []", text)
                for text in (shown, written):
                    profiles = tomllib.loads(text)["run"]
                    if node:
                        self.assertEqual(len(profiles["dev"]["setup"]), 1)
                        self.assertEqual(profiles["dev"]["setup"][0]["commands"], [[node, "install"]])
                    else:
                        self.assertNotIn("setup", profiles["serve"])
                self.target.unlink()

    def test_presets_show_includes_only_selected_setup(self):
        code, out, err = run_cli("presets", "show", "django-vite", "--set", "python=plain", "--set", "node=npm")
        self.assertEqual((code, err), (0, ""))
        self.assertIn('commands = [["npm", "install"]]', out)
        self.assertNotIn('"sync"', out)
        self.assertNotIn("when =", out)

    def test_create_reports_and_suggests_a_dry_run(self):
        code, out, err = self.init("--preset", "django-vite", "--set", "python=poetry")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out,
            f"Created {self.target}: added profile dev from preset django-vite.\nCheck it: sk8r start dev --dry-run\n",
        )
        self.assertIn(b"# Added by sk8r init --preset django-vite --set python=poetry\n", self.target.read_bytes())
        self.assertIn(b'["poetry", "run", "python", "manage.py", "migrate"]', self.target.read_bytes())

    def test_dry_run_prints_the_exact_text_and_writes_nothing(self):
        code, out, err = self.init("--preset", "django-vite", "--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(listing(self.root), [])
        head, text, tail = out.split(DASHES)
        self.assertEqual(head, f"{self.target} would be created with this text:\n")
        self.assertEqual(tail, "Dry run: nothing written.\n")
        self.assertEqual(self.init("--preset", "django-vite")[0], 0)
        self.assertEqual(self.target.read_bytes().decode("utf-8"), text)

    def test_dry_run_on_an_existing_file_shows_only_the_addition(self):
        write_config(self.root, MINIMAL)
        code, out, err = self.init("--preset", "node-next", "--rename", "dev=web", "--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.target.read_bytes(), MINIMAL.encode())
        head, text, _ = out.split(DASHES)
        self.assertEqual(head, f"{self.target} would have this text appended:\n")
        self.assertTrue(text.startswith("\n# Added by sk8r init --preset node-next --rename dev=web\n[run.web]\n"))
        self.assertNotIn("schema_version", text)
        self.assertEqual(self.init("--preset", "node-next", "--rename", "dev=web")[0], 0)
        self.assertEqual(self.target.read_bytes().decode("utf-8"), MINIMAL + text)

    def test_second_init_reports_the_conflict(self):
        self.assertEqual(self.init("--preset", "django-vite")[0], 0)
        before = self.target.read_bytes()
        code, out, err = self.init("--preset", "node-next")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("sk8r: "))
        self.assertIn("already has a profile named: dev", err)
        self.assertIn("--rename dev=<new-name>", err)
        self.assertEqual(self.target.read_bytes(), before)
        code, out, err = self.init("--preset", "node-next", "--rename", "dev=web")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Updated", out)
        self.assertIn("Check it: sk8r start web --dry-run", out)

    def test_end_to_end_with_config_check_and_run_dry_run(self):
        self.assertEqual(self.init("--preset", "django-expo")[0], 0)
        code, out, err = run_cli("start", "dev", "--dry-run", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("profile: dev", out)
        self.assertIn("requires-missing", err)
        self.assertIn("frontend/package.json", err)
        self.assertIn("The Expo app is missing: no frontend/package.json on this branch.", err)

        build_sample_tree(self.root, load_config(self.root))
        code, out, err = run_cli("config", "check", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("variants: phone", out)
        with mock.patch("sk8r.doctor.which", return_value="/mock/program"):
            code, out, err = run_cli("start", "dev", "phone", "--dry-run", "--no-check", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertIn('command 2: ["poetry", "run", "python", "manage.py", "runserver_plus", "0.0.0.0:8000"]', out)
        self.assertIn('command 1: ["pnpm", "app"]', out)

    def test_problems_exit_1_with_a_prefixed_message(self):
        cases = [
            (("--preset", "nope"), "sk8r: presets: no preset named 'nope'"),
            (
                ("--preset", "django-vite", "--set", "port=abc"),
                "sk8r: preset django-vite: --set port: 'abc' is not a port",
            ),
            (("--preset", "django-vite", "--set", "pyton=uv"), "unknown parameter 'pyton' (did you mean 'python'?)"),
            (("--preset", "django-vite", "--rename", "dev=bad name"), "'bad name' is not a valid profile name"),
        ]
        for arguments, fragment in cases:
            with self.subTest(arguments=arguments):
                code, out, err = self.init(*arguments)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(fragment, err)
        self.assertEqual(listing(self.root), [])

    def test_invalid_existing_file_exits_1(self):
        write_config(self.root, 'schema_version = 1\n[project]\nnmae = "p"\n')
        code, out, err = self.init("--preset", "django-vite")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("project.nmae: unknown key; did you mean 'name'?", err)
        self.assertIn("`sk8r config check`", err)

    def test_outside_a_repository_exits_1(self):
        code, _, err = run_cli("init", "--preset", "django-vite", "--project", str(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn("not inside a Git repository", err)
        self.assertFalse((self.tmp / "sk8r.toml").exists())

    def test_usage_errors_exit_2(self):
        for arguments in [
            (),
            ("--preset",),
            ("--preset", "django-vite", "--set", "port"),
            ("--preset", "django-vite", "--set", "=1"),
            ("--preset", "django-vite", "--set", "port=1", "--set", "port=2"),
            ("--preset", "django-vite", "--rename", "dev=a", "--rename", "dev=b"),
            ("--preset", "django-vite", "extra"),
        ]:
            with self.subTest(arguments=arguments):
                self.assertEqual(self.init(*arguments)[0], 2)
        self.assertEqual(listing(self.root), [])

    def test_uses_the_current_folder_by_default(self):
        (self.root / "sub").mkdir()
        previous = os.getcwd()
        os.chdir(self.root / "sub")
        self.addCleanup(os.chdir, previous)
        self.assertEqual(run_cli("init", "--preset", "python-server")[0], 0)
        self.assertTrue(self.target.is_file())
        self.assertEqual(listing(self.root / "sub"), [])


class PresetsCommandTests(InitTestCase):
    def test_list(self):
        with mock.patch("sk8r.cli.get_terminal_size", return_value=os.terminal_size((80, 24))):
            code, out, err = run_cli("presets", "list")
        self.assertEqual((code, err), (0, ""))
        for number, name in enumerate(
            ["django", "django-expo", "django-vite", "fastapi-vite", "node-next", "powershell-gui", "python-server"], 1
        ):
            self.assertIn(f"\n\n{number:>2}. {name:<16}", "\n\n" + out)
        self.assertIn(
            " 3. django-vite     Django backend and a Vite frontend, each in its own tab.\n"
            "                    tags        python, django, vite, node\n",
            out,
        )
        self.assertIn(
            "\n" + " " * 32 + "python=uv (venv | uv | poetry | plain)\n" + " " * 32 + "node=pnpm (pnpm | npm | yarn)\n",
            out,
        )

    def test_list_wraps_on_a_narrow_terminal_and_labels_project_presets(self):
        folder = self.root / ".sk8r" / "presets"
        folder.mkdir(parents=True)
        source = resources.files("sk8r").joinpath("presets", "node-next.toml").read_text(encoding="utf-8")
        (folder / "ledger.toml").write_text(source.replace('name = "node-next"', 'name = "ledger"'), encoding="utf-8")
        with (
            mock.patch("sk8r.cli.find_root", return_value=self.root),
            mock.patch("sk8r.cli.get_terminal_size", return_value=os.terminal_size((60, 24))) as size,
        ):
            code, out, err = run_cli("presets", "list")
        self.assertEqual((code, err), (0, ""))
        size.assert_called_once_with(fallback=(80, 24))
        self.assertTrue(all(len(line) <= 60 for line in out.splitlines()), out)
        self.assertIn(
            " 5. ledger          Next.js app through its package.json\n"
            "                    scripts: dev, or build then start.\n"
            "                    (project preset,\n"
            "                    .sk8r/presets/ledger.toml)\n"
            "                    tags        node, next, react\n"
            "                    parameters  dir=.\n",
            out,
        )
        # The shipped presets after the project's own one move down by one.
        self.assertIn("\n\n 6. node-next ", out)
        self.assertIn("\n\n 8. python-server ", out)
        self.assertTrue(
            out.endswith(
                "\n\nShow one:  sk8r presets show <name or number>\nAdd one:   sk8r init --preset <name or number> --dry-run\n"
            )
        )

    def test_a_number_selects_the_listed_preset_and_records_its_name(self):
        code, out, err = run_cli("presets", "show", "3")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("# Preset: django-vite\n"), out)
        self.assertEqual(
            out.removeprefix("# Preset: django-vite\n"), dump_profiles(load_preset("django-vite").render())
        )
        code, out, err = self.init("--preset", "7", "--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("# Preset: python-server\n"), out)
        self.assertIn("# Added by sk8r init --preset python-server", out)
        self.assertEqual(self.init("--preset", "7")[0], 0)
        written = self.target.read_text(encoding="utf-8")
        self.assertIn("# Added by sk8r init --preset python-server", written)
        self.assertNotIn("--preset 7", written)

    def test_run_resolves_a_number_to_the_preset_name(self):
        code, out, err = run_cli(
            "run", "--project", str(self.root), "--preset", "7", "--dry-run", "--t3", "off", "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["identified"]["preset"], "python-server")

    def test_numbers_out_of_range_and_digit_names(self):
        for selection in ("0", "8", "99999999999999999999999"):
            with self.subTest(selection=selection):
                code, out, err = run_cli("presets", "show", selection)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(f"no preset number {selection}; choose 1-7 or a name (sk8r presets list)", err)
        folder = self.root / ".sk8r" / "presets"
        folder.mkdir(parents=True)
        source = resources.files("sk8r").joinpath("presets", "node-next.toml").read_text(encoding="utf-8")
        (folder / "2.toml").write_text(source.replace('name = "node-next"', 'name = "2"'), encoding="utf-8")
        with mock.patch("sk8r.cli.find_root", return_value=self.root):
            code, out, err = run_cli("presets", "show", "2")
        # An exact name wins over a number, so a project preset named "2" stays reachable.
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("# Preset:", out)
        self.assertIn('["pnpm"', out)

    def test_show_prints_exactly_the_rendered_toml(self):
        preset = load_preset("django-vite")
        code, out, err = run_cli("presets", "show", "django-vite")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, dump_profiles(preset.render()))
        code, out, _ = run_cli(
            "presets", "show", "django-vite", "--set", "python=poetry", "--set", "port=8001", "--rename", "dev=web"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            tomllib.loads(out), {"run": preset.render({"python": "poetry", "port": "8001"}, {"dev": "web"})}
        )
        self.assertIn('["poetry", "run", "python", "manage.py", "runserver", "8001"]', out)

    def test_show_is_what_init_adds(self):
        _, shown, _ = run_cli("presets", "show", "fastapi-vite", "--set", "app=api:app")
        self.assertEqual(self.init("--preset", "fastapi-vite", "--set", "app=api:app")[0], 0)
        self.assertTrue(self.target.read_bytes().decode("utf-8").endswith("--set app=api:app\n" + shown))

    def test_show_problems(self):
        code, out, err = run_cli("presets", "show", "django-vit")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("sk8r: presets: no preset named 'django-vit' (did you mean 'django-vite'?)", err)
        code, out, err = run_cli("presets", "show", "django-vite", "--set", "node=bun", "--set", "port=99999")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("sk8r: preset django-vite has 2 problems:", err)
        self.assertIn("--set node: 'bun' is not a choice; choices: pnpm, npm, yarn", err)

    def test_usage_errors_exit_2(self):
        for arguments in [
            ("presets",),
            ("presets", "bogus"),
            ("presets", "show"),
            ("presets", "show", "django-vite", "--set", "x"),
        ]:
            with self.subTest(arguments=arguments):
                self.assertEqual(run_cli(*arguments)[0], 2)

    def test_detect_reports_full_then_partial_matches_and_writes_nothing(self):
        for relative in ["backend/manage.py", "frontend/package.json", "frontend/vite.config.ts"]:
            path = self.root / relative
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"")
        before = listing(self.root)
        code, out, err = run_cli("presets", "detect", "--project", str(self.root / "backend"))
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], f"Presets matching {self.root}:")
        self.assertTrue(lines[1].startswith("  django-vite: match; "))
        self.assertEqual(lines[2], "    found: backend/manage.py, frontend/package.json, frontend/vite.config.*")
        self.assertTrue(lines[3].startswith("  django-expo: partial (2 of 3); "))
        self.assertEqual(lines[5], "    missing: frontend/app.* | frontend/apps/*/app.*")
        self.assertIn("Nothing was written.", lines[-1])
        self.assertEqual(listing(self.root), before)
        self.assertFalse(self.target.exists())

    def test_detect_without_matches_and_outside_a_repository(self):
        code, out, err = run_cli("presets", "detect", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No preset matches the files in", out)
        code, _, err = run_cli("presets", "detect", "--project", str(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn("not inside a Git repository", err)


if __name__ == "__main__":
    unittest.main()
