import json
import sys

from support import TempDirTestCase, fake_programs, init_repo, run_cli

from sk8r.config import load_config
from sk8r.init import InitError, plan_init, plan_replace, write_plan
from sk8r.presets import load_preset
from sk8r.setup_records import needed, record_path
from sk8r.start import build_plan, start_findings


class RetryTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.preset = load_preset("django-vite")
        for f in (
            "backend/manage.py",
            "backend/requirements.txt",
            "frontend/package.json",
            "frontend/pnpm-lock.yaml",
            "frontend/vite.config.ts",
        ):
            self.marker(f)

    def marker(self, name):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()

    def test_inference_precedence_and_evidence(self):
        def choice():
            return self.preset.identify(self.root)["python"]["value"]

        self.assertEqual(choice(), "venv")
        self.marker("backend/pyproject.toml")
        self.assertEqual(choice(), "venv")
        self.marker("backend/uv.lock")
        self.assertEqual(choice(), "uv")
        self.marker("backend/poetry.lock")
        self.assertEqual(choice(), "poetry")
        explicit = self.preset.identify(self.root, {"python": "plain"})["python"]
        self.assertEqual(explicit, {"value": "plain", "source": "explicit", "evidence": []})
        for f in ("poetry.lock", "uv.lock", "requirements.txt"):
            (self.root / "backend" / f).unlink()
        self.assertEqual(choice(), "uv")
        self.assertEqual(self.preset.identify(self.root)["python"]["evidence"], ["backend/pyproject.toml"])
        for f, expected in [("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("package-lock.json", "npm")]:
            self.marker("frontend/" + f)
            self.assertEqual(self.preset.identify(self.root)["node"]["value"], expected)
            (self.root / "frontend" / f).unlink()

        self.marker("backend/requirements.txt")
        from unittest.mock import patch

        with patch("sk8r.cli.Path.cwd", return_value=self.root):
            code, out, err = run_cli("presets", "show", "django-vite")
        self.assertEqual(code, 0, err)
        self.assertIn("python=venv (inferred from backend/requirements.txt)", out)
        self.assertIn("venv_python", plan_init(self.root, self.preset).addition)
        code, out, err = run_cli(
            "run",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--dry-run",
            "--json",
            "--preset",
            "django-vite",
            "--project",
            str(self.root),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out)["identified"]["choices"]["python"],
            {"value": "venv", "source": "inferred", "evidence": ["backend/requirements.txt"]},
        )
        self.assertEqual(self.preset.identify(self.root, {"node": "npm"})["node"]["source"], "explicit")

    def test_plain_repair_preserves_bytes_and_refuses_modified(self):
        plan = plan_init(self.root, self.preset, {"python": "plain"})
        write_plan(plan)
        target = plan.target
        # Legacy command provenance recorded only explicit overrides.
        raw = target.read_bytes()
        line = next(x for x in raw.splitlines() if x.startswith(b"# Added by"))
        raw = raw.replace(line, b"# Added by sk8r init --preset django-vite --set python=plain")
        raw = b"\n".join(line for line in raw.split(b"\n") if not line.startswith(b"inputs = "))
        raw = raw.replace(b"\n", b"\r\n") + b"\r\n# unrelated comment\r\n"
        target.write_bytes(raw)
        repaired = plan_replace(self.root, self.preset, {}, {}, "dev")
        self.assertIn("+commands", repaired.addition)
        self.assertIn("venv_python", repaired.addition)
        self.assertTrue(repaired.new_bytes.endswith(b"\r\n# unrelated comment\r\n"))
        target.write_bytes(raw.replace(b"migrate", b"check"))
        with self.assertRaisesRegex(InitError, "Generated block was modified") as caught:
            plan_replace(self.root, self.preset, {}, {}, "dev")
        self.assertIn("Ask your AI to propose a repair from the diff for your review.", str(caught.exception))
        self.assertIn("Nothing written.", str(caught.exception))

    def test_plain_warning(self):
        self.assertIn("WARNING", self.preset.preview(self.root, {"python": "plain"}))
        write_plan(plan_init(self.root, self.preset, {"python": "plain"}))
        from sk8r.doctor import profile_findings

        f = next(f for f in profile_findings(load_config(self.root), "dev") if f.code == "python-deps-unmanaged")
        self.assertEqual(f.level, "warn")
        self.assertIn("--replace", f.fix.command or ())

    def test_records_failure_success_and_input_change(self):
        target = self.root / "sk8r.toml"

        def config(code):
            target.write_text(
                'schema_version=1\n[project]\nname="retry"\n[[run.dev.tabs]]\ntitle="backend"\ndir="backend"\n'
                'commands=[["git", "--version"]]\n[[run.dev.tabs]]\ntitle="frontend"\ndir="frontend"\n'
                'commands=[["git", "--version"]]\n[[run.dev.setup]]\ndescription="Python dependencies"\n'
                'dir="backend"\nready=["backend/.venv"]\ninputs=["backend/requirements.txt"]\ncommands='
                + json.dumps([[sys.executable, "-c", code]])
                + "\n",
                encoding="utf-8",
            )
            return load_config(self.root)

        c = config("raise SystemExit(1)")
        self.marker("backend/.venv/marker")
        self.assertIn("never recorded", needed(self.root, "dev", 0, c.run["dev"].setup[0]) or "")
        self.assertEqual(run_cli("setup", "dev", "--yes", "--project", str(self.root))[0], 1)
        self.assertFalse(record_path(self.root, "dev", 0).exists())
        self.assertTrue(any(f.level == "block" for f in start_findings(c, build_plan(c, "dev"))))
        from dataclasses import replace

        plan = build_plan(c, "dev")
        self.assertFalse(any(f.level == "block" for f in start_findings(c, replace(plan, tabs=(plan.tabs[1],)))))
        c = config("pass")
        self.assertEqual(run_cli("setup", "dev", "--yes", "--project", str(self.root))[0], 0)
        self.assertIsNone(needed(self.root, "dev", 0, c.run["dev"].setup[0]))
        (self.root / "backend/requirements.txt").write_text("# changed", encoding="utf-8")
        self.assertIn("changed input", needed(self.root, "dev", 0, c.run["dev"].setup[0]) or "")

    def test_failed_node_entry_does_not_prevent_python_setup(self):
        from unittest.mock import patch

        write_plan(plan_init(self.root, self.preset))
        target = self.root / "sk8r.toml"
        config = load_config(self.root)
        node_index, node = next((i, e) for i, e in enumerate(config.run["dev"].setup) if str(e.dir) == "frontend")
        python_index, python = next((i, e) for i, e in enumerate(config.run["dev"].setup) if str(e.dir) == "backend")
        self.assertLess(node_index, python_index)
        text = target.read_text(encoding="utf-8")
        for entry, commands in (
            (
                node,
                [
                    [sys.executable, "-c", "raise SystemExit(7)"],
                    [sys.executable, "-c", "from pathlib import Path; Path('never').touch()"],
                ],
            ),
            (python, [[sys.executable, "-c", "from pathlib import Path; Path('.venv').mkdir()"]]),
        ):
            # Replace only the generated commands, retaining input and readiness declarations.
            import re

            section = text.index(f'description = "{entry.description}"')
            match = re.search(r"^commands = .*?(?=^ready =|^inputs =|^\[|\Z)", text[section:], re.MULTILINE | re.DOTALL)
            self.assertIsNotNone(match)
            assert match is not None
            start, end = section + match.start(), section + match.end()
            text = text[:start] + "commands = " + json.dumps(commands) + "\n" + text[end:]
        target.write_text(text, encoding="utf-8")
        code, out, err = run_cli("setup", "dev", "--yes", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("exit 7", err)
        self.assertIn(f"Failed: {node.description}", out)
        self.assertIn("raise SystemExit(7)", out)
        self.assertIn(f"Completed: {python.description}", out)
        self.assertFalse((self.root / "frontend/never").exists())
        self.assertFalse(record_path(self.root, "dev", node_index).exists())
        self.assertTrue(record_path(self.root, "dev", python_index).is_file())
        config = load_config(self.root)
        self.assertIsNone(needed(self.root, "dev", python_index, config.run["dev"].setup[python_index]))
        with patch("sk8r.doctor.resolve_program", return_value=self.root / "tool"):
            for tab, expected in (("backend", 0), ("frontend", 1)):
                code, out, err = run_cli("start", "dev", "--tab", tab, "--dry-run", "--project", str(self.root))
                self.assertEqual(code, expected, err)

    def test_plans_and_single_tab_dry_run(self):
        from unittest.mock import patch

        write_plan(plan_init(self.root, self.preset))
        config = load_config(self.root)
        for platform, executable in [("win32", ".venv/Scripts/python.exe"), ("linux", ".venv/bin/python")]:
            with patch("sk8r.programs.sys.platform", platform):
                for variant in (None, "lan"):
                    tab = build_plan(config, "dev", variant).tabs[0]
                    self.assertEqual([c[0] for c in tab.commands], [str(tab.folder / executable)] * 2)
                    self.assertEqual(tab.commands[0][1:], ("manage.py", "migrate"))
        for here in ([], ["--here"]):
            code, out, err = run_cli(
                "start", "dev", "--tab", "frontend", "--dry-run", "--no-check", "--project", str(self.root), *here
            )
            self.assertEqual(code, 0, err)
            self.assertIn("tab: frontend", out)
            self.assertNotIn("tab: backend", out)

    def test_replace_confirmation_and_t3_preservation(self):
        from unittest.mock import patch

        from sk8r.t3 import build_scripts

        fake_programs(self, "pnpm")
        write_plan(plan_init(self.root, self.preset, {"python": "plain"}))
        target = self.root / "sk8r.toml"
        old = target.read_bytes()
        scripts = build_scripts(load_config(self.root))
        own = {"id": "mine", "command": "echo kept"}
        t3 = self.root / "t3.json"
        t3.write_text(json.dumps({"scripts": [*scripts, own], "custom": {"keep": True}}), encoding="utf-8")
        args = ("init", "--preset", "django-vite", "--replace", "dev", "--project", str(self.root))
        with patch("sys.stdin.isatty", return_value=False):
            code, out, err = run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("--- sk8r.toml", out)
        self.assertIn("confirmation required", err)
        self.assertEqual(target.read_bytes(), old)
        code, out, err = run_cli(*args, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("--- sk8r.toml"), 1)
        self.assertNotIn("appended", out)
        self.assertIn("Dry run: nothing written.", out)
        self.assertEqual(target.read_bytes(), old)
        self.assertEqual(run_cli(*args, "--yes")[0], 0)
        from sk8r.git import run_git

        run_git(
            [
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
                "commit",
                "--allow-empty",
                "-m",
                "fixture",
            ],
            self.root,
        )
        from sk8r.doctor import diagnose

        report = diagnose(self.root)
        with patch("sk8r.run.diagnose", return_value=report):
            code, out, err = run_cli(
                "run",
                "--no-setup",
                "--no-env",
                "--no-verify",
                "--yes",
                "--json",
                "--t3",
                "file",
                "--project",
                str(self.root),
            )
        self.assertEqual(code, 0, err)
        self.assertFalse(json.loads(out)["t3_import_needed"])
        saved = json.loads(t3.read_text(encoding="utf-8"))
        self.assertIn(own, saved["scripts"])
        self.assertEqual(saved["custom"], {"keep": True})

    def test_empty_environment_and_program_without_record(self):
        write_plan(plan_init(self.root, self.preset))
        config = load_config(self.root)
        index, entry = next((i, e) for i, e in enumerate(config.run["dev"].setup) if str(e.dir) == "backend")
        (self.root / "backend/.venv").mkdir()
        self.assertEqual(needed(self.root, "dev", index, entry), "never recorded")
        self.marker("backend/.venv/Scripts/python.exe")
        self.marker("backend/.venv/bin/python")
        self.assertEqual(needed(self.root, "dev", index, entry), "never recorded")
        from dataclasses import replace

        from sk8r.setup_records import record

        record(self.root, "dev", index, entry)
        self.assertIn(
            "changed setup entry", needed(self.root, "dev", index, replace(entry, description="changed")) or ""
        )

    def test_infer_schema_rejects_invalid_rules(self):
        import tomllib
        from importlib import resources

        from sk8r.presets import PresetError, parse_preset

        original = resources.files("sk8r").joinpath("presets/django-vite.toml").read_text(encoding="utf-8")
        for rule in ([{"choice": "unknown", "exists": ["file"]}], [{"choice": "uv", "exists": ["../outside"]}], "bad"):
            data = tomllib.loads(original)
            data["params"]["python"]["infer"] = rule
            with self.assertRaises(PresetError):
                parse_preset(data, stem="django-vite", source="fixture")

    def test_frontend_checks_do_not_block_on_python_setup(self):
        from unittest.mock import patch

        from sk8r.setup_records import record

        write_plan(plan_init(self.root, self.preset))
        config = load_config(self.root)
        from sk8r.appenv import apply

        assert config.run["dev"].env is not None
        apply(self.root, config.run["dev"].env)
        (self.root / "frontend/node_modules").mkdir()
        index, entry = next((i, e) for i, e in enumerate(config.run["dev"].setup) if str(e.dir) == "frontend")
        record(self.root, "dev", index, entry)
        with patch("sk8r.doctor.resolve_program", return_value=self.root / "tool"):
            code, out, err = run_cli("start", "dev", "--tab", "frontend", "--dry-run", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertNotIn("tab: backend", out)
        code, out, err = run_cli("start", "dev", "--tab", "backend", "--dry-run", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("setup-needed", err)
        self.assertIn("sk8r setup dev", err)
