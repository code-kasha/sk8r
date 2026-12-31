"""
Written by: Gemini 4 Neon, GPT-6.3 Astra, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import ast
import io
import os
import subprocess
import sys
import tempfile
import tokenize
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 300
ALLOWED_ROOT_ENTRIES = frozenset(
    {
        ".git",
        ".gitattributes",
        ".github",
        ".gitignore",
        ".pytest_cache",
        ".ruff_cache",
        ".sk8r",
        ".venv",
        "AGENTS.md",
        "CHANGELOG.md",
        "CITATION.cff",
        "CODE_OF_CONDUCT.md",
        "CONTRIBUTING.md",
        "CONTRIBUTORS.md",
        "LICENSE",
        "README.md",
        "TODO.md",
        "__pycache__",
        "pyproject.toml",
        "sk8r.toml",
        "src",
        "tests",
    }
)


def _python_files() -> list[Path]:
    files: list[Path] = []
    for base in (REPO_ROOT / "src", REPO_ROOT / "tests"):
        if base.exists():
            files.extend(sorted(base.rglob("*.py")))
    return files


class RepoRulesTests(unittest.TestCase):
    def test_only_approved_entries_exist_in_repo_root(self) -> None:
        plan = REPO_ROOT / "TODO.md"
        self.assertTrue(plan.is_file() and not plan.is_symlink(), "Expected a regular project plan")
        actual = {p.name for p in REPO_ROOT.iterdir()}
        unexpected = sorted(actual - ALLOWED_ROOT_ENTRIES)
        self.assertEqual(unexpected, [], f"Unexpected root entries: {unexpected}")

    def test_files_stay_under_line_limit_without_comments_or_function_docstrings(self) -> None:
        files = _python_files()
        self.assertGreater(len(files), 0)
        for path in files:
            source = path.read_text(encoding="utf-8")
            rel = str(path.relative_to(REPO_ROOT))
            with self.subTest(file=rel):
                line_count = len(source.splitlines())
                self.assertLessEqual(line_count, MAX_LINES, f"{rel} has {line_count} lines (limit {MAX_LINES})")

                tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
                comments = [tok for tok in tokens if tok.type == tokenize.COMMENT]
                self.assertEqual(comments, [], f"Comments found in {rel}: {comments}")

                tree = ast.parse(source, filename=str(path))
                module_doc = ast.get_docstring(tree)
                self.assertIsNotNone(module_doc, f"Missing opening docstring in {rel}")
                assert module_doc is not None
                for required in ("Written by:", "Reviewed by:", "Date:", "Docs:"):
                    self.assertIn(required, module_doc)
                header_map = {
                    line.split(":", 1)[0].strip(): line.split(":", 1)[1].strip()
                    for line in module_doc.splitlines()
                    if ":" in line
                }
                author = header_map.get("Written by", "").lower()
                reviewers = [r.strip() for r in header_map.get("Reviewed by", "").split(",") if r.strip()]
                self.assertTrue(reviewers, f"Empty Reviewed by header in {rel}")
                independent = {r.lower() for r in reviewers} - {author}
                self.assertTrue(
                    independent,
                    f"Self-only Reviewed by header in {rel}; needs an independent reviewer",
                )

                functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
                methods = {id(item) for node in classes for item in node.body}
                for node in functions:
                    if id(node) not in methods:
                        self.assertIsNone(ast.get_docstring(node), f"Docstring on function {node.name} in {rel}")

    def test_core_does_not_import_sibling_application_packages(self) -> None:
        forbidden = (
            "sk8r.cli",
            "sk8r.context",
            "sk8r.guard",
            "sk8r.handoff",
            "sk8r.mcp",
            "sk8r.workspace",
            "sk8r.trucks",
        )
        core_dir = REPO_ROOT / "src" / "sk8r" / "core"
        for path in sorted(core_dir.rglob("*.py")):
            rel = str(path.relative_to(REPO_ROOT))
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        for prefix in forbidden:
                            self.assertFalse(
                                alias.name == prefix or alias.name.startswith(f"{prefix}."),
                                f"{rel} imports forbidden sibling package `{alias.name}`",
                            )
                elif isinstance(node, ast.ImportFrom):
                    target = node.module or ""
                    if node.level > 0:
                        pkg_parts = path.relative_to(REPO_ROOT / "src").with_suffix("").parts[:-1]
                        up = pkg_parts[: max(0, len(pkg_parts) - node.level + 1)]
                        target = ".".join((*up, target)) if target else ".".join(up)
                    candidates = [target] if target else []
                    for alias in node.names:
                        if alias.name != "*":
                            candidates.append(f"{target}.{alias.name}" if target else alias.name)
                    for imported in candidates:
                        for prefix in forbidden:
                            self.assertFalse(
                                imported == prefix or imported.startswith(f"{prefix}."),
                                f"{rel} imports forbidden sibling package `{imported}`",
                            )

    def test_parallel_runner_fails_closed_on_broken_test_files(self) -> None:
        runner = REPO_ROOT / ".github" / "scripts" / "run-tests.py"
        cases = (
            ("system_exit_zero", "raise SystemExit(0)\n", False),
            ("os_exit_zero", "import os\nos._exit(0)\n", False),
            ("syntax_error", "def broken(\n", False),
            ("empty_file", "", False),
            (
                "failing_test",
                "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('boom')\n",
                False,
            ),
            (
                "passing_test",
                "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
                True,
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            for label, code, expect_ok in cases:
                with self.subTest(case=label):
                    case_dir = Path(tmp) / label
                    case_dir.mkdir()
                    (case_dir / "test_case.py").write_text(code, encoding="utf-8")
                    proc = subprocess.run(
                        [sys.executable, "-B", str(runner), "--tests-dir", str(case_dir)],
                        cwd=REPO_ROOT,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode == 0, expect_ok, proc.stdout + proc.stderr)
                    if expect_ok:
                        self.assertIn("1 test", proc.stdout)
                        self.assertIn("1 file", proc.stdout)
                        self.assertIn("1 worker", proc.stdout)
            bad = subprocess.run(
                [sys.executable, "-B", str(runner), "pyproject.toml"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertNotIn("Traceback", bad.stderr)
            outside = subprocess.run(
                [sys.executable, "-B", str(runner), "src/sk8r/__init__.py"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(outside.returncode, 0)
            self.assertNotIn("Traceback", outside.stderr)
            from_other_cwd = subprocess.run(
                [sys.executable, "-B", str(runner), "tests/test_programs.py"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(from_other_cwd.returncode, 0, from_other_cwd.stdout + from_other_cwd.stderr)

    def test_parallel_runner_always_tests_this_checkout(self) -> None:
        runner = REPO_ROOT / ".github" / "scripts" / "run-tests.py"
        probe = (
            "import subprocess, sys, unittest\n"
            "import sk8r\n"
            "import tests.support\n"
            "class T(unittest.TestCase):\n"
            "    def test_origin(self):\n"
            "        child = subprocess.run([sys.executable, '-c', 'import sk8r; print(sk8r.__file__)'],\n"
            "                               capture_output=True, text=True, check=True).stdout.strip()\n"
            f"        self.assertEqual([sk8r.__file__, child], [{str(REPO_ROOT / 'src' / 'sk8r' / '__init__.py')!r}] * 2)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            foreign, cases = Path(tmp) / "foreign", Path(tmp) / "cases"
            for package in ("sk8r", "tests"):
                (foreign / package).mkdir(parents=True)
                (foreign / package / "__init__.py").write_text("raise RuntimeError('foreign')\n", encoding="utf-8")
            cases.mkdir()
            (cases / "test_origin.py").write_text(probe, encoding="utf-8")
            env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (foreign, REPO_ROOT / "src", REPO_ROOT)))}
            for arguments, expected in (((), 0), ((str(cases / "test_programs.py"),), 2)):
                with self.subTest(arguments=arguments):
                    proc = subprocess.run(
                        [sys.executable, "-B", str(runner), "--tests-dir", str(cases), *arguments],
                        cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
