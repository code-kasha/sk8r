"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import ast
import io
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
        "LICENSE",
        "README.md",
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
        actual = {p.name for p in REPO_ROOT.iterdir()}
        unexpected = sorted(actual - ALLOWED_ROOT_ENTRIES)
        self.assertEqual(unexpected, [], f"Unexpected root entries: {unexpected}")

    def test_files_stay_under_line_limit_without_comments_or_inner_docstrings(self) -> None:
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

                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        self.assertIsNone(ast.get_docstring(node), f"Inner docstring on {node.name} in {rel}")


if __name__ == "__main__":
    unittest.main()
