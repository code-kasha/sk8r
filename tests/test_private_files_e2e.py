"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/using/privacy.md
"""

from __future__ import annotations

import io
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from sk8r.cli import EXIT_ERROR, EXIT_OK, main
from sk8r.core.doctor import Doctor
from sk8r.core.git.runner import sanitized_git_env

MARKER = "MADE-UP-PRIVATE-DATA"


def _git(root: Path, *args: str) -> bytes:
    proc = subprocess.run(["git", *args], cwd=root, env=sanitized_git_env(), capture_output=True, check=True)
    return proc.stdout


def _write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


class PrivateDataLeakTests(unittest.TestCase):
    def _cli(self, root: Path, *args: str, expect: int = EXIT_OK) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--project", str(root), *args])
        self.assertEqual(code, expect, f"{args}: {out.getvalue()}{err.getvalue()}")
        return out.getvalue() + err.getvalue()

    def _assert_nothing_private_since(self, root: Path, base: str) -> None:
        self.assertNotIn(MARKER.encode(), _git(root, "log", "-p", "-m", "--binary", "--format=%B", f"{base}..HEAD"))
        with tarfile.open(fileobj=io.BytesIO(_git(root, "archive", "--format=tar", "HEAD"))) as export:
            for member in export.getmembers():
                handle = export.extractfile(member)
                self.assertNotIn(MARKER.encode(), handle.read() if handle is not None else b"", member.name)

    def test_broad_add_commit_merge_and_export_leak_no_private_data(self) -> None:
        for state_name in (None, "tools/sk8r-state"):
            with self.subTest(state=state_name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / "proj"
                root.mkdir()
                state = ("--state-dir", str(root / state_name)) if state_name else ()
                _git(root, "init", "-q", "-b", "main")
                _git(root, "config", "user.name", "Test User")
                _git(root, "config", "user.email", "test@example.com")
                _write(root, ".gitignore", ".env\n*.local.*\n")
                _write(root, ".env.example", "TOKEN=replace-me\n")
                _write(root, "settings.local.json", f'{{"token": "{MARKER}-tracked"}}\n')
                _git(root, "add", "-A", "-f")
                _git(root, "commit", "-q", "-m", "before sk8r, with a private file by mistake")

                self._cli(root, *state, "setup", "apply", "--mode", "project", "--name", "demo", "--yes")
                self.assertIn("private.tracked", self._cli(root, *state, "doctor", expect=EXIT_ERROR))
                _git(root, "rm", "-q", "--cached", "settings.local.json")
                self._cli(root, *state, "commit", "-m", "stop tracking a private file", "--yes")
                base = _git(root, "rev-parse", "HEAD").decode().strip()

                _git(root, "checkout", "-q", "-b", "feature")
                _write(root, ".env", f"TOKEN={MARKER}\n")
                _write(root, "CLAUDE.local.md", f"{MARKER}\n")
                _write(root, "draft.txt", f"{MARKER}\n")
                self._cli(root, *state, "handoff", "write", "--from", "a", "--summary", MARKER)
                self._cli(root, *state, "log", "append", f"{MARKER} removed before sharing")
                _write(root, "log.md", "# Log\n\n")
                (root / "draft.txt").unlink()
                self._cli(root, *state, "pulse", "set", "--next", "Book the museum")
                _git(root, "add", "-A")
                self._cli(root, *state, "commit", "-m", "feature work", "--yes")
                _git(root, "checkout", "-q", "main")
                _write(root, "notes.txt", "public\n")
                _git(root, "add", "-A")
                self._cli(root, *state, "commit", "-m", "main work", "--yes")
                _git(root, "merge", "-q", "--no-edit", "feature")

                self._assert_nothing_private_since(root, base)
                tracked = set(_git(root, "ls-files").decode().split())
                self.assertEqual(
                    tracked, {".env.example", ".gitignore", "TODO.md", "log.md", "notes.txt", "sk8r.toml"}
                )
                self.assertIn(b'name = "demo"', _git(root, "show", "HEAD:sk8r.toml"))
                state_dir = root / state_name if state_name else None
                codes = {f.code for f in Doctor(root, state_dir=state_dir).run().findings if "private" in f.code}
                self.assertEqual(codes, {"private.history"})

    def test_local_setup_beside_a_shared_policy_leaks_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "proj"
            root.mkdir()
            _git(root, "init", "-q", "-b", "main")
            _git(root, "config", "user.name", "Test User")
            _git(root, "config", "user.email", "test@example.com")
            _write(root, "sk8r.toml", '[project]\nname = "team"\n\n[agents]\nleads = ["example-model"]\n')
            _git(root, "add", "-A")
            _git(root, "commit", "-q", "-m", "shared policy")
            self._cli(root, "setup", "apply", "--mode", "local", "--name", MARKER, "--yes")
            self._cli(root, "log", "append", MARKER)
            self._cli(root, "pulse", "set", "--next", MARKER)
            self._cli(root, "handoff", "write", "--from", "a", "--summary", MARKER)
            _write(root, "work.txt", "public\n")
            _git(root, "add", "-A")
            self._cli(root, "commit", "-m", "work", "--yes")
            self.assertNotIn(MARKER.encode(), _git(root, "log", "-p", "--format=%B"))
            self.assertEqual(_git(root, "ls-files").decode().split(), ["sk8r.toml", "work.txt"])


if __name__ == "__main__":
    unittest.main()
