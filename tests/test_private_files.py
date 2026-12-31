"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra
Date: 2026-12-27
Docs: src/sk8r/docs/using/privacy.md
"""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.cli import EXIT_ERROR, EXIT_OK, main
from sk8r.core.doctor import Doctor
from sk8r.core.doctor.private_names import HANDOFF_FILE_RE, is_private_file_path
from sk8r.core.errors import GitError
from sk8r.core.git import CoreGit
from sk8r.core.git.runner import sanitized_git_env
from sk8r.core.project import Project
from sk8r.core.safewrite import SafeFileWriter
from sk8r.handoff import MarkdownHandoffStorage, open_handoff_service, register_storage_backend
from sk8r.handoff.adapters.markdown.storage import HANDOFFS_IGNORE_CONTENT
from sk8r.handoff.models import HANDOFF_ID_RE
from tests.support import copy_repo


def _cli(root: Path, *args: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["--project", str(root), "--json", *args])
    data = json.loads(out.getvalue() or err.getvalue())
    assert isinstance(data, dict)
    return code, data


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=root, env=sanitized_git_env(), capture_output=True, text=True, check=True)
    return proc.stdout


def _repo(root: Path) -> Path:
    return copy_repo(root, branch="main", commit=False, configure_user=True)


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A", "-f")
    _git(root, "commit", "-q", "-m", message)


def _untracked(root: Path) -> set[str]:
    return set(_git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")) - {""}


class PrivateFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def test_state_folder_is_ignored_unless_it_may_hold_user_files(self) -> None:
        root = _repo(self.base / "proj")
        for name in (".sk8r-state", "tools/custom"):
            SafeFileWriter(root, state_dir=root / name).write_text("plan.txt", name)
        self.assertEqual(_untracked(root), {"plan.txt"})

        interrupted = root / "interrupted"
        (interrupted / "locks").mkdir(parents=True)
        SafeFileWriter(root, state_dir=interrupted).write_text("plan.txt", "again")
        self.assertTrue((interrupted / ".gitignore").exists())

        mixed = root / "mixed"
        mixed.mkdir()
        (mixed / "mine.txt").write_text("mine", encoding="utf-8")
        for state in (mixed, root, self.base):
            SafeFileWriter(root, state_dir=state).write_text("plan.txt", str(state))
            self.assertFalse((state / ".gitignore").exists())
        self.assertIn("mixed/mine.txt", _untracked(root))
        renamed = root / "sub" / ".SK8R-State"
        renamed.mkdir(parents=True)
        (renamed / "old.txt").write_text("private", encoding="utf-8")
        SafeFileWriter(root, state_dir=renamed).write_text("plan.txt", "other case")
        self.assertNotIn("sub/.SK8R-State/old.txt", _untracked(root))

        SafeFileWriter(root).write_text("plan.txt", "in git folder")
        self.assertFalse((root / ".git" / "sk8r" / ".gitignore").exists())

        parent_state = self.base / ".sk8r-state"
        nested_project = parent_state / "child"
        nested_project.mkdir(parents=True)
        SafeFileWriter(nested_project, state_dir=parent_state).write_text("plan.txt", "nested")
        self.assertFalse((parent_state / ".gitignore").exists())

    def test_handoffs_stay_out_of_git_until_shared_and_user_files_are_untouched(self) -> None:
        root = _repo(self.base / "proj")
        config = '[project]\nhandoffs = "docs/notes"\n'
        (root / "sk8r.toml").write_text(config, encoding="utf-8")
        notes = root / "docs" / "notes"
        notes.mkdir(parents=True)
        (notes / "20260101-meeting.md").write_text("mine", encoding="utf-8")
        for hid in ("20260101T000000Z-abcdef", "20260101T000000Z-0123456789abcdef"):
            self.assertTrue(HANDOFF_ID_RE.fullmatch(hid) and HANDOFF_FILE_RE.fullmatch(f"{hid}.md"))
            (notes / f"{hid}.md").write_text("private", encoding="utf-8")

        code, written = _cli(root, "handoff", "write", "--from", "a", "--summary", "private")
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(_untracked(root), {"sk8r.toml", "docs/notes/20260101-meeting.md"})

        (root / "sk8r.toml").write_text(config + "share_handoffs = true\n", encoding="utf-8")
        self.assertEqual(_cli(root, "handoff", "close", written["handoff_id"])[0], EXIT_OK)
        self.assertFalse((notes / ".gitignore").exists())
        self.assertIn(f"docs/notes/{written['handoff_id']}.md", _untracked(root))

        edited = HANDOFFS_IGNORE_CONTENT + b"/mine\n"
        (notes / ".gitignore").write_bytes(edited)
        for share in ("true", "false"):
            (root / "sk8r.toml").write_text(config + f"share_handoffs = {share}\n", encoding="utf-8")
            self.assertEqual(_cli(root, "handoff", "write", "--from", "a", "--summary", "x")[0], EXIT_OK)
            self.assertEqual((notes / ".gitignore").read_bytes(), edited)

    def test_simultaneous_handoffs_and_backends_without_sharing_support(self) -> None:
        root = _repo(self.base / "proj")

        def write(index: int) -> str:
            project = Project(root, lock_timeout_seconds=30.0)
            return open_handoff_service(project).create(from_actor="a", summary=f"note {index}").handoff_id

        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(write, range(8)))
        self.assertEqual(len(set(ids)), 8)
        self.assertEqual((root / ".sk8r" / "handoffs" / ".gitignore").read_bytes(), HANDOFFS_IGNORE_CONTENT)
        self.assertEqual(_untracked(root), set())

        class ReadOnlyBackend:
            def __init__(self, inner: MarkdownHandoffStorage) -> None:
                self.count_open = inner.count_open

        def strict_factory(
            project_root: Path, *, handoffs_rel: str, state_dir: Path, writer: SafeFileWriter, local_mode: bool
        ) -> Any:
            return ReadOnlyBackend(
                MarkdownHandoffStorage(
                    project_root, handoffs_rel=handoffs_rel, state_dir=state_dir, writer=writer, local_mode=local_mode
                )
            )

        register_storage_backend("strict-test", strict_factory)
        self.assertEqual(open_handoff_service(Project(root), backend="strict-test").count_open(), 8)

    def test_saved_local_setup_wins_until_project_setup_switches_it_off(self) -> None:
        root = _repo(self.base / "proj")
        policy = '[project]\nname = "team"\n\n[agents]\nleads = ["example"]\n'
        (root / "sk8r.toml").write_text(policy, encoding="utf-8")
        _commit_all(root, "team policy")
        self.assertEqual(_cli(root, "setup", "apply", "--mode", "local", "--yes")[0], EXIT_OK)

        for args in (
            ("log", "append", "private note"),
            ("pulse", "set", "--next", "private step"),
            ("handoff", "write", "--from", "a", "--summary", "private"),
        ):
            self.assertEqual(_cli(root, *args)[0], EXIT_OK, args)
        self.assertEqual(_git(root, "status", "--porcelain", "-uall", "--ignored"), "")
        self.assertEqual(_cli(root, "log", "read")[1]["entries"][0]["message"], "private note")
        self.assertEqual(_cli(root, "setup", "plan")[1]["mode"], "local")

        saved = root / ".git" / "sk8r" / "sk8r.toml"
        good = saved.read_bytes()
        saved.write_text("not = [valid", encoding="utf-8")
        self.assertEqual(_cli(root, "log", "append", "must not land")[0], EXIT_ERROR)
        self.assertFalse((root / "log.md").exists())
        saved.write_bytes(good)

        preview = _cli(root, "setup", "plan", "--mode", "project")[1]
        self.assertIn("core.local_off", [action["step_id"] for action in preview["actions"]])
        self.assertEqual(
            _cli(root, "setup", "apply", "--mode", "project", "--yes", "--expect-digest", preview["plan_digest"])[0],
            EXIT_OK,
        )
        self.assertEqual(_cli(root, "log", "append", "shared note")[0], EXIT_OK)
        shared_log = (root / "log.md").read_text(encoding="utf-8")
        self.assertIn("shared note", shared_log)
        self.assertNotIn("private note", shared_log)
        self.assertEqual(_cli(root, "setup", "check")[1]["mode"], "project")

    def test_doctor_reports_missed_names_unignored_files_and_earlier_commits(self) -> None:
        record = "wr-1700000000000000000-42-0123456789ab"
        private = (
            "CLAUDE.local.md", ".codex/auth.json", "sub/.claude/agent-memory-local/a/MEMORY.md",
            "x/undo/history.jsonl", f"x/backups/{record}.bak", f"x/backups/{record}.append", f"x/backups/{record}.0123456789ab.undone", f"x/backups/.{record}.bak.01234567.tmp",
            f"x/unfinished/{record}.part", f"x/unfinished/recovery-{record}.json", "x/locks/write.lock",
            f"docs/.sk8r-stage-{record}.tmp", "a/20260101t000000z-ABCDEF.MD", ".sk8r/handoffs/20260101T000000Z-abcdef.md",
        )
        public = (
            "CLAUDE.md", ".codex/hooks.json", ".claude/agent-memory/a/MEMORY.md", "locks/poetry.lock", "backups/db.bak",
            "src/undo/history.py", "docs/local.md", "20260101-notes.md", ".claude/settings.json",
        )
        self.assertEqual([p for p in private if not is_private_file_path(p)], [])
        self.assertEqual([p for p in public if is_private_file_path(p)], [])
        self.assertFalse(is_private_file_path(private[-1], share_handoffs=True))
        self.assertTrue(is_private_file_path("TOOLS/mystate/note.txt", state_dir_rel="tools/MyState"))
        self.assertFalse(is_private_file_path("tools/mystate-notes/note.txt", state_dir_rel="tools/MyState"))

        repo = _repo(self.base / "mono")
        root = repo / "app"
        root.mkdir()
        (repo / "same.txt").write_text("same", encoding="utf-8")
        (repo / "secrets.json").write_text("same", encoding="utf-8")
        _commit_all(repo, "root")
        _git(repo, "rm", "-q", "secrets.json")
        _git(repo, "commit", "-q", "-m", "remove")
        _git(repo, "checkout", "-q", "-b", "side")
        (repo / "side.pem").write_text("k", encoding="utf-8")
        _commit_all(repo, "side")
        _git(repo, "checkout", "-q", "main")
        (repo / "main.txt").write_text("m", encoding="utf-8")
        _commit_all(repo, "main")
        _git(repo, "merge", "-q", "--no-commit", "side")
        (repo / "merge.key").write_text("k", encoding="utf-8")
        _commit_all(repo, "merge")
        _git(repo, "rm", "-q", "merge.key")
        _git(repo, "commit", "-q", "-m", "clean")
        state = root / "state"
        state.mkdir()
        (state / "note.txt").write_text("x", encoding="utf-8")

        report = Doctor(root, state_dir=state).run()
        found = {f.code: f for f in report.findings if f.code.startswith("private.")}
        self.assertEqual(set(found), {"private.unignored", "private.tracked", "private.history"})
        self.assertEqual(found["private.unignored"].path, "app/state/note.txt")
        self.assertEqual(found["private.tracked"].path, "side.pem")
        self.assertIn("2 private files: `merge.key`, `secrets.json`", found["private.history"].summary)
        self.assertNotIn("private.history", Doctor(root, state_dir=state).run(quick=True).checks_run)

        with mock.patch.object(CoreGit, "history_paths", side_effect=GitError("timed out")):
            late = Doctor(root, state_dir=state).run()
        self.assertIn("private.history_unchecked", {f.code for f in late.tidy})

    def test_commit_refuses_private_files_and_allows_removing_them(self) -> None:
        root = _repo(self.base / "proj")
        (root / ".env").write_text("TOKEN=example\n", encoding="utf-8")
        (root / "ok.txt").write_text("ok\n", encoding="utf-8")
        _git(root, "add", "-A")
        for extra in (("--dry-run",), ("--yes",), ("--path", "ok.txt", "--path", ".env", "--yes")):
            code, data = _cli(root, "commit", "-m", "try", *extra)
            self.assertEqual((code, data["error"]), (EXIT_ERROR, "GitOperationForbiddenError"), extra)
            self.assertIn("`.env`", data["message"])
        self.assertFalse(CoreGit.discover(root).has_commits())

        self.assertEqual(_cli(root, "commit", "-m", "only ok", "--path", "ok.txt", "--yes")[0], EXIT_OK)
        self.assertEqual(_git(root, "ls-tree", "--name-only", "HEAD").split(), ["ok.txt"])
        _git(root, "commit", "-q", "-m", "shared on purpose")
        _git(root, "rm", "-q", "--cached", ".env")
        self.assertEqual(_cli(root, "commit", "-m", "stop tracking", "--yes")[0], EXIT_OK)
        self.assertEqual(_git(root, "ls-files").split(), ["ok.txt"])

    def test_setup_plan_shows_exact_contents_of_shared_files(self) -> None:
        root = _repo(self.base / "proj")
        fresh = {f["path"]: f for f in _cli(root, "setup", "plan", "--mode", "project")[1]["shared_files"]}
        self.assertEqual({f["state"] for f in fresh.values()}, {"new"})
        self.assertEqual(_cli(root, "setup", "apply", "--mode", "project", "--yes")[0], EXIT_OK)
        for rel, item in fresh.items():
            self.assertEqual((root / rel).read_bytes().decode(), item["content"])

        policy = (root / "sk8r.toml").read_text(encoding="utf-8") + '\n[agents]\nleads = ["example"]\n'
        (root / "sk8r.toml").write_text(policy, encoding="utf-8", newline="\n")
        (root / "TODO.md").write_text("my own plan\n", encoding="utf-8")
        again = {f["path"]: f for f in _cli(root, "setup", "plan")[1]["shared_files"]}
        self.assertEqual(again["sk8r.toml"], {"path": "sk8r.toml", "state": "unchanged", "content": policy})
        self.assertIsNone(again["TODO.md"]["content"])

        out = io.StringIO()
        with redirect_stdout(out):
            main(["--project", str(root), "setup", "plan"])
        self.assertIn('  | leads = ["example"]\n', out.getvalue())
        self.assertIn("[shared] TODO.md (unchanged; contents not shown", out.getvalue())
        self.assertEqual(_cli(root, "setup", "plan", "--mode", "local")[1]["shared_files"], [])


if __name__ == "__main__":
    unittest.main()
