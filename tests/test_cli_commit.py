"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from sk8r.core.git.runner import sanitized_git_env


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _parse_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        env=sanitized_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def _init_git_repo(root: Path) -> None:
    _git(root, "init", "-q", "-b", "sample")
    _git(root, "config", "user.name", "Repo User")
    _git(root, "config", "user.email", "repo@example.com")


class CliCommitTests(unittest.TestCase):
    def test_cli_commit_guards_merge_nested_and_path_scoped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain, repo_dir, state = Path(tmp) / "plain", Path(tmp) / "repo", Path(tmp) / "state"
            plain.mkdir()
            repo_dir.mkdir()
            _init_git_repo(repo_dir)
            nested = repo_dir / "nested"
            nested.mkdir()

            code, _, err = _run_cli(
                ["--project", str(plain), "--json", "commit", "-m", "hi", "--dry-run"]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "NotAGitRepositoryError")

            common = ["--project", str(repo_dir), "--state-dir", str(state), "--json"]
            code, _, err = _run_cli([*common, "--local", "commit", "-m", "hi", "--yes"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "UnsafePathError")
            self.assertEqual(_parse_json(err)["message_id"], "core.09d")

            code, _, err = _run_cli(
                ["--project", str(nested), "--state-dir", str(state), "--json", "commit", "-m", "hi", "--yes"]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "UnsafePathError")
            self.assertEqual(_parse_json(err)["message_id"], "core.09d")

            for bad_args in (
                [*common, "commit", "-m", "   ", "--dry-run"],
                [*common, "commit", "-m", "bad\x00msg", "--dry-run"],
                [*common, "commit", "-m", "ok", "--author-name", " ", "--dry-run"],
                [*common, "commit", "-m", "ok", "--author-name", "bad\x1bname", "--dry-run"],
                [*common, "commit", "-m", "ok", "--author-email", "a\tb@x.com", "--dry-run"],
                [*common, "commit", "-m", "ok", "--author-email", "a\u2028b@x.com", "--dry-run"],
                [*common, "commit", "-m", "ok", "--y"],
            ):
                self.assertEqual(_run_cli(bad_args)[0], EXIT_USAGE)

            code, _, err = _run_cli(
                [*common, "commit", "-m", "ok", "--path", "../escape", "--dry-run"]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "UnsafePathError")

            code, out, err = _run_cli(
                ["--project", str(repo_dir), "--state-dir", str(state), "commit", "-m", "empty", "--dry-run"]
            )
            self.assertEqual(code, EXIT_OK, err)
            self.assertIn("nothing is currently staged", out)

            code, _, err = _run_cli([*common, "commit", "-m", "empty", "--yes"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "GitError")

            (repo_dir / "note.txt").write_text("note\n", encoding="utf-8")
            (repo_dir / "staged.txt").write_text("staged\n", encoding="utf-8")
            (repo_dir / "other.txt").write_text("other\n", encoding="utf-8")
            (repo_dir / ".gitignore").write_text("*.log\n", encoding="utf-8")
            (repo_dir / "skip.log").write_text("ignored\n", encoding="utf-8")
            notes_dir = repo_dir / "notes"
            notes_dir.mkdir()
            (notes_dir / "a.txt").write_text("nested\n", encoding="utf-8")
            _git(repo_dir, "add", "staged.txt")

            for dir_argv in (
                [*common, "commit", "-m", "dir", "--path", "notes", "--dry-run"],
                [*common, "commit", "-m", "dir", "--path", "notes", "--yes"],
            ):
                code, _, err = _run_cli(dir_argv)
                self.assertEqual(code, EXIT_USAGE)
                self.assertEqual(_parse_json(err)["error"], "CliUsageError")
            code, _, err = _run_cli(
                [*common, "commit", "-m", "mix", "--path", "note.txt", "--path", "skip.log", "--yes"]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "GitError")
            porcelain = _git(repo_dir, "status", "--porcelain").stdout
            self.assertNotIn("A  notes/a.txt", porcelain)
            self.assertNotIn(" A notes/a.txt", porcelain)
            self.assertNotIn(" A note.txt", porcelain)

            merge_head = repo_dir / ".git" / "MERGE_HEAD"
            merge_head.write_text("0" * 40 + "\n", encoding="utf-8")
            for merge_argv in (
                [*common, "commit", "-m", "merge", "--dry-run"],
                [*common, "commit", "-m", "merge", "--yes"],
            ):
                code, _, err = _run_cli(merge_argv)
                self.assertEqual(code, EXIT_ERROR)
                self.assertEqual(_parse_json(err)["error"], "GitOperationForbiddenError")
                self.assertEqual(_parse_json(err)["message_id"], "core.10f")
            merge_head.unlink()

            code, _, err = _run_cli([*common, "commit", "-m", "unconfirmed", "--path", "note.txt"])
            self.assertEqual(code, EXIT_USAGE)
            self.assertEqual(_parse_json(err)["error"], "ConfirmationRequiredError")
            self.assertEqual(_parse_json(err)["message_id"], "core.08b")

            code, out, err = _run_cli(
                [*common, "commit", "-m", "preview", "--path", "note.txt", "--dry-run", "--yes"]
            )
            self.assertEqual(code, EXIT_OK, err)
            preview = _parse_json(out)
            self.assertTrue(preview["dry_run"])
            self.assertFalse(preview["committed"])
            self.assertIsNone(preview["sha"])
            self.assertEqual(preview["branch"], "sample")

            code, out, err = _run_cli([
                *common, "commit", "-m", "Add note",
                "--path", "note.txt", "--path", "note.txt",
                "--author-name", "Skater", "--author-email", "sk8r@example.com", "--yes",
            ])
            self.assertEqual(code, EXIT_OK, err)
            committed = _parse_json(out)
            self.assertTrue(committed["committed"])
            self.assertEqual(committed["branch"], "sample")
            self.assertEqual(len(committed["sha"]), 40)
            self.assertEqual(committed["paths"], ["note.txt"])
            self.assertEqual(committed["staged"], ["staged.txt"])
            self.assertEqual(
                _git(repo_dir, "log", "-1", "--format=%an <%ae>").stdout.strip(),
                "Skater <sk8r@example.com>",
            )

            code, out, err = _run_cli([
                "--project", str(repo_dir), "--state-dir", str(state),
                "commit", "-m", "\x1b[31mAdd staged\x1b[0m", "--yes",
            ])
            self.assertEqual(code, EXIT_OK, err)
            self.assertNotIn("\x1b", out)
            self.assertIn("Add staged", out)
            code, _, err = _run_cli([*common, "commit", "-m", "Add notes/a", "--path", "notes/a.txt", "--yes"])
            self.assertEqual(code, EXIT_OK, err)
            (notes_dir / "a.txt").unlink()
            notes_dir.rmdir()
            for del_dir_argv in (
                [*common, "commit", "-m", "del dir", "--path", "notes", "--dry-run"],
                [*common, "commit", "-m", "del dir", "--path", "notes", "--yes"],
            ):
                code, _, err = _run_cli(del_dir_argv)
                self.assertEqual(code, EXIT_USAGE)
                self.assertEqual(_parse_json(err)["error"], "CliUsageError")
            self.assertEqual(
                _git(repo_dir, "status", "--porcelain").stdout.splitlines(),
                [" D notes/a.txt", "?? .gitignore", "?? other.txt"],
            )


if __name__ == "__main__":
    unittest.main()
