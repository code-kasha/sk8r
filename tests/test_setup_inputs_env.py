"""Setup re-runs only for dependency changes (G8); app settings follow the project (G5)."""

import contextlib
import io
import itertools
import tomllib
from pathlib import Path, PurePosixPath

from support import TempDirTestCase, init_repo

from sk8r.appenv import apply, inspect
from sk8r.config import Setup, parse_config
from sk8r.presets import load_preset, load_presets
from sk8r.setup import describe_env_step, setup_profile
from sk8r.setup_records import needed, record
from sk8r.tomlwriter import dump_profiles


def every_rendering():
    for preset in load_presets():
        prefixes = [param for param in preset.params.values() if param.kind == "prefix"]
        for combination in itertools.product(*(param.choices for param in prefixes)):
            overrides = dict(zip((param.name for param in prefixes), combination))
            yield preset.name, overrides, tomllib.loads(dump_profiles(preset.render(overrides)))["run"]


class LockInputTests(TempDirTestCase):
    def test_lock_file_tools_watch_only_the_lock_file(self):
        seen = set()
        for name, overrides, run in every_rendering():
            for entry in (e for profile in run.values() for e in profile.get("setup", [])):
                command = entry["commands"][0][:2]
                if command in (["uv", "sync"], ["poetry", "install"]):
                    with self.subTest(preset=name, **overrides):
                        lock = "uv.lock" if command[0] == "uv" else "poetry.lock"
                        self.assertEqual([PurePosixPath(p).name for p in entry["inputs"]], [lock])
                        seen.add(command[0])
        self.assertEqual(seen, {"uv", "poetry"})

    def test_tool_settings_in_pyproject_do_not_ask_for_setup(self):
        root = init_repo(self.tmp / "repo")
        backend = root / "backend"
        backend.mkdir()
        (backend / "pyproject.toml").write_text('[tool.poetry]\nname = "x"\n', encoding="utf-8")
        (backend / "poetry.lock").write_text("# lock v1\n", encoding="utf-8")
        entry = Setup(
            "Python dependencies",
            PurePosixPath("backend"),
            (("poetry", "install"),),
            inputs=(PurePosixPath("backend/poetry.lock"),),
        )
        record(root, "dev", 0, entry)
        self.assertIsNone(needed(root, "dev", 0, entry))
        with (backend / "pyproject.toml").open("a", encoding="utf-8") as handle:
            handle.write('[tool.importlinter]\nroot_package = "x"\n')
        self.assertIsNone(needed(root, "dev", 0, entry))
        (backend / "poetry.lock").write_text("# lock v2\n", encoding="utf-8")
        self.assertIn("changed input", needed(root, "dev", 0, entry) or "")


class AppSettingsTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        (self.root / "backend").mkdir()

    def env(self, preset="django-expo"):
        return load_preset(preset).render()["dev"]["env"]

    def test_django_presets_put_settings_beside_manage_py_with_no_database_default(self):
        for name, folder in (("django", ""), ("django-vite", "backend/"), ("django-expo", "backend/")):
            with self.subTest(preset=name):
                env = self.env(name)
                self.assertEqual(env["file"], f"{folder}.env")
                self.assertEqual(env["example"], f"{folder}.env.example")
                self.assertNotIn("required", env)
                self.assertEqual(sorted(env["defaults"]), ["ALLOWED_HOSTS", "DEBUG", "SECRET_KEY"])
        for name, _, run in every_rendering():
            self.assertNotIn("DATABASE_URL", str(run), name)

    def test_crono_layout_writes_nothing_generic(self):
        example = b"DJANGO_SECRET_KEY=\nDJANGO_DEBUG=\nDJANGO_DB_NAME=\nDJANGO_DB_PASSWORD=\n"
        (self.root / "backend" / ".env.example").write_bytes(example)
        env = self.env()
        _, _, missing, keys = inspect(self.root, env)
        self.assertEqual(keys, [])
        self.assertEqual(missing, ["DJANGO_SECRET_KEY", "DJANGO_DEBUG", "DJANGO_DB_NAME", "DJANGO_DB_PASSWORD"])
        with contextlib.redirect_stdout(io.StringIO()):
            apply(self.root, env)
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / "backend" / ".env").exists())

    def test_defaults_fill_only_keys_the_example_lists(self):
        (self.root / "backend" / ".env.example").write_bytes(b"SECRET_KEY=\nDEBUG=\nDATABASE_URL=\n")
        env = self.env()
        target, raw, _, keys = inspect(self.root, env)
        self.assertEqual(keys, ["SECRET_KEY", "DEBUG"])
        self.assertEqual(
            describe_env_step(self.root, env, target, raw, keys),
            "App settings: create backend/.env: SECRET_KEY, DEBUG (keys listed in backend/.env.example; names only).",
        )
        with contextlib.redirect_stdout(io.StringIO()):
            apply(self.root, env)
        written = (self.root / "backend" / ".env").read_text(encoding="utf-8")
        self.assertIn("SECRET_KEY=", written)
        self.assertIn('DEBUG="True"', written)
        self.assertNotIn("DATABASE_URL", written)
        self.assertNotIn("ALLOWED_HOSTS", written)
        self.assertFalse((self.root / ".env").exists())
        self.assertEqual(inspect(self.root, env)[2], ["DATABASE_URL"])

    def test_no_example_means_nothing_to_write(self):
        env = self.env()
        target, raw, missing, keys = inspect(self.root, env)
        self.assertEqual((missing, keys), ([], []))
        self.assertEqual(
            describe_env_step(self.root, env, target, raw, keys),
            "App settings: nothing to add; there is no backend/.env.example saying which keys the app reads.",
        )

    def test_setup_plan_names_the_file_before_writing(self):
        (self.root / "backend" / ".env.example").write_bytes(b"SECRET_KEY=\n")
        config = parse_config(
            {
                "schema_version": 1,
                "project": {"name": "t"},
                "run": {"dev": {"tabs": [{"title": "app", "commands": [["python"]]}], "env": self.env()}},
            },
            source=self.root / "sk8r.toml",
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(setup_profile(config, "dev", dry_run=True), 0)
        text = out.getvalue()
        self.assertIn("App settings: create backend/.env: SECRET_KEY (keys listed in backend/.env.example", text)
        self.assertLess(text.index("App settings:"), text.index("Dry run: nothing executed."))
        self.assertFalse(Path(self.root / "backend" / ".env").exists())
