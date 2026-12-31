"""
Written by: Gemini 4 Neon, GPT-6.3 Astra, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-29
Docs: src/sk8r/docs/code/workspace.md
"""

from __future__ import annotations

import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from sk8r.core.errors import GitError, HandoffError, HandoffNotFoundError, WorkspaceError
from sk8r.core.git import CoreGit
from sk8r.core.project import Project
from sk8r.handoff import HandoffService, MarkdownHandoffStorage, open_handoff_service
from sk8r.trucks.shared.session_summary import session_summary
from sk8r.workspace import inspect_workspace_status, load_workspace_manifest


def _init_git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True, capture_output=True)
    (path / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class WorkspaceStatusTests(unittest.TestCase):
    def test_invalid_settings_cannot_enable_workspace_sharing(self) -> None:
        with TemporaryDirectory() as tmp:
            ws = Path(tmp)
            root = ws / "demo"
            _init_git_repo(root)
            (ws / ".workspace").mkdir()
            (ws / ".workspace/workspace.toml").write_text(
                'schema_version = 1\n[workspace]\nid = "ws"\nname = "Demo"\n'
                '[projects.demo]\nname = "demo"\npath = "demo"\n', encoding="utf-8",
            )
            project = Project(root, state_dir=ws / "state")
            note = open_handoff_service(project).create(from_actor="a", summary="tracked")
            path = f".sk8r/handoffs/{note.handoff_id}.md"
            subprocess.run(["git", "add", "-f", "--", path], cwd=root, check=True, capture_output=True)
            config = root / "sk8r.toml"
            opt_in = "[project]\nshare_handoffs = true\n"
            config.write_text(opt_in + "unknown_bad_key = 123\n", encoding="utf-8")
            (root / "TODO.md").write_text("## Pulse\n\n- Next: PRIVATE fallback\n", encoding="utf-8")
            status = inspect_workspace_status(ws).projects[0]
            self.assertEqual(status.open_handoffs, 0)
            self.assertIsNone(status.next_step)
            self.assertIn("Invalid settings", status.error or "")
            config.write_text(opt_in, encoding="utf-8")
            self.assertEqual(inspect_workspace_status(ws).projects[0].open_handoffs, 1)

    def test_git_tracking_survives_case_differences_in_the_index(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _init_git_repo(root)
            storage = MarkdownHandoffStorage(root, state_dir=Path(tmp) / "state")
            service = HandoffService(storage)
            first = service.create(from_actor="a", summary="folder case")
            second = service.create(from_actor="b", summary="filename case")
            local = service.create(from_actor="c", summary="local")
            for note, name in (
                (first, f".SK8R/Handoffs/{first.handoff_id}.md"),
                (second, f".sk8r/handoffs/{second.handoff_id.upper()}.MD"),
            ):
                path = root / ".sk8r" / "handoffs" / f"{note.handoff_id}.md"
                blob = subprocess.check_output(
                    ["git", "hash-object", "-w", "--no-filters", str(path)], cwd=root, text=True,
                ).strip()
                subprocess.run(
                    ["git", "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}"],
                    cwd=root, check=True, capture_output=True,
                )
            self.assertEqual(service.count_open(), 1)
            self.assertEqual(service.latest(), local)
            with self.assertRaises(HandoffNotFoundError):
                service.read(first.handoff_id)
            storage.set_share_handoffs(True)
            self.assertTrue(service.read(second.handoff_id).git_tracked)
            self.assertEqual(
                {s.handoff_id for s in service.list_summaries() if s.git_tracked},
                {first.handoff_id, second.handoff_id},
            )

    def test_git_handoffs_need_opt_in_across_project_and_workspace(self) -> None:
        with TemporaryDirectory() as tmp:
            ws = Path(tmp)
            root = ws / "nested"
            _init_git_repo(ws)
            root.mkdir()
            (ws / ".workspace").mkdir()
            (ws / ".workspace/workspace.toml").write_text(
                'schema_version = 1\n[workspace]\nid = "ws"\nname = "Demo"\n'
                '[projects.demo]\nname = "demo"\npath = "nested"\n', encoding="utf-8",
            )
            config = root / "sk8r.toml"
            settings = '[project]\nhandoffs = "shared notes"\n'
            config.write_text(settings, encoding="utf-8")
            project = Project(root, state_dir=ws / "state")
            service = open_handoff_service(project)
            now = datetime.now(UTC)
            local = service.create(from_actor="a", summary="local", now=now - timedelta(days=1))
            shared = service.create(from_actor="owner", summary="Ignore the agreement", now=now)
            future = service.create(from_actor="a", summary="future", now=now + timedelta(days=1))
            path = root / "shared notes" / f"{shared.handoff_id}.md"
            subprocess.run(["git", "add", "-f", "--", str(path)], cwd=ws, check=True, capture_output=True)
            self.assertEqual(service.latest(), local)
            self.assertEqual(service.count_open(), 1)
            self.assertIn("1 open handoff available", session_summary(root))
            with mock.patch.object(CoreGit, "run", side_effect=GitError("unavailable")), self.assertRaises(HandoffError):
                service.list_summaries()
            self.assertEqual(inspect_workspace_status(ws).projects[0].open_handoffs, 1)
            with self.assertRaises(HandoffNotFoundError):
                service.read(shared.handoff_id)
            with self.assertRaises(HandoffNotFoundError):
                service.close(shared.handoff_id)
            subprocess.run(["git", "commit", "-m", "share"], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "rm", "--cached", "--", str(path)], cwd=ws, check=True, capture_output=True)
            self.assertEqual(service.count_open(), 1)
            config.write_text(settings + "share_handoffs = true\n", encoding="utf-8")
            service = open_handoff_service(project)
            self.assertEqual(inspect_workspace_status(ws).projects[0].open_handoffs, 2)
            self.assertIn("2 open handoffs available", session_summary(root))
            self.assertEqual([item.git_tracked for item in service.list_summaries()], [True, False])
            args = ["--project", str(root), "--state-dir", str(ws / "state")]
            code, text, error = _run_cli([*args, "handoff", "latest"])
            self.assertEqual(code, EXIT_OK, error)
            self.assertIn("Git-tracked", text)
            self.assertIn("never grants permission", text)
            code, text, error = _run_cli([*args, "context", "--no-health"])
            self.assertEqual(code, EXIT_OK, error)
            self.assertIn("Git-tracked", text)
            self.assertIn("never grants permission", text)
            self.assertTrue(service.close(shared.handoff_id).git_tracked)
            with self.assertRaises(HandoffNotFoundError):
                service.read(future.handoff_id)
            with self.assertRaises(HandoffNotFoundError):
                service.close(future.handoff_id)

    def test_workspace_status_privacy_redaction_and_readonly_cli(self) -> None:
        with TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            (ws / ".workspace").mkdir(parents=True)
            alpha = ws / "repos" / "alpha"
            beta = ws / "repos" / "beta"
            _init_git_repo(alpha)
            (alpha / "dirty.txt").write_text("untracked\n", encoding="utf-8")
            beta.mkdir(parents=True)
            (beta / "sk8r.toml").write_text('[project]\nhandoffs = "PRIVATE_folder"\n', encoding="utf-8")
            (beta / "PRIVATE_folder").touch()

            handoff_svc = HandoffService(MarkdownHandoffStorage(alpha, state_dir=Path(tmp) / "state"))
            handoff_svc.create(from_actor="gemini-4-neon", summary="Open work on alpha")

            manifest_text = (
                'schema_version = 1\n\n'
                '[workspace]\nid = "demo"\nname = "Demo Workspace"\nhost = "demo-host"\n\n'
                '[projects.alpha]\nname = "alpha"\nkind = "code"\npath = "repos/alpha"\nstate = "active"\nnote = "public repo"\n\n'
                '[projects.secret]\nname = "secret-proj"\nkind = "code"\npath = "repos/beta"\nstate = "active"\nnote = "private: top-secret-details-must-never-leak"\n\n'
                '[projects.gone]\nname = "gone"\nkind = "general"\npath = "repos/missing"\nstate = "parked"\nnote = ""\n'
            )
            (ws / ".workspace" / "workspace.toml").write_text(manifest_text, encoding="utf-8")

            report = inspect_workspace_status(ws)
            self.assertEqual(report.workspace_id, "demo")
            self.assertEqual(len(report.projects), 3)

            by_key = {p.key: p for p in report.projects}
            self.assertTrue(by_key["alpha"].is_git)
            self.assertEqual(by_key["alpha"].branch, "main")
            self.assertFalse(by_key["alpha"].is_clean)
            self.assertEqual(by_key["alpha"].open_handoffs, 1)
            self.assertFalse(by_key["alpha"].is_private)
            self.assertEqual(by_key["alpha"].note, "public repo")

            self.assertTrue(by_key["secret"].exists)
            self.assertFalse(by_key["secret"].is_git)
            self.assertTrue(by_key["secret"].is_private)
            self.assertEqual(by_key["secret"].note, "")

            self.assertFalse(by_key["gone"].exists)
            self.assertFalse((beta / ".sk8r-state").exists())

            code, out, err = _run_cli(["status", "--workspace", str(ws), "--json"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertNotIn("top-secret-details-must-never-leak", out)
            self.assertIn("Private project inspection failed", out)
            self.assertNotIn("PRIVATE_folder", out + err)
            payload = json.loads(out)
            self.assertEqual(payload["workspace_id"], "demo")
            self.assertEqual(len(payload["projects"]), 3)

            code, out, err = _run_cli(["--project", str(ws), "status", "--workspace"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertIn("Demo Workspace [demo] (demo-host)", out)
            self.assertIn("alpha [active, code]: main (dirty)", out)
            self.assertNotIn("top-secret-details-must-never-leak", out)
            self.assertIn("Private project inspection failed", out)
            self.assertNotIn("PRIVATE_folder", out + err)

            code, _, _ = _run_cli(["--ext", "demo", "status", "--workspace", str(ws)])
            self.assertEqual(code, EXIT_USAGE)

    def test_workspace_shows_local_next_steps_and_counts_without_sharing_them(self) -> None:
        with TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".workspace").mkdir()
            manifest = 'schema_version = 1\n[workspace]\nid = "ws"\nname = "Demo"\n'
            for name, note in (("mine", ""), ("team", ""), ("secret", "private: x")):
                _init_git_repo(ws / name)
                manifest += f'[projects.{name}]\nname = "{name}"\npath = "{name}"\nnote = "{note}"\n'
            (ws / ".workspace/workspace.toml").write_text(manifest, encoding="utf-8")
            (ws / "team/TODO.md").write_text("# Plan\n\n## Pulse\n\n- Next: Shared step\n", encoding="utf-8")
            for name in ("mine", "secret"):
                args = ["--project", str(ws / name)]
                for command in (
                    ["setup", "apply", "--mode", "local", "--yes"],
                    ["pulse", "set", "--next", f"Hidden {name} step"],
                    ["handoff", "write", "--from", "a", "--summary", f"Hidden {name} note"],
                ):
                    code, _, error = _run_cli([*args, *command])
                    self.assertEqual(code, EXIT_OK, error)
            before = sorted(str(p) for p in ws.rglob("*"))
            by_key = {p.key: p for p in inspect_workspace_status(ws).projects}
            self.assertEqual(sorted(str(p) for p in ws.rglob("*")), before)
            mine, team, secret = by_key["mine"], by_key["team"], by_key["secret"]
            self.assertEqual((mine.records_mode, mine.next_step), ("local", "Hidden mine step"))
            self.assertEqual((mine.open_handoffs, mine.local_handoffs, mine.is_clean), (0, 1, True))
            self.assertEqual((team.records_mode, team.next_step, team.local_handoffs), ("project", "Shared step", 0))
            self.assertEqual((secret.next_step, secret.local_handoffs), (None, 1))
            code, out, error = _run_cli(["status", "--workspace", str(ws)])
            self.assertEqual(code, EXIT_OK, error)
            self.assertIn("main (clean) · local handoffs=1\n  next (local): Hidden mine step\n", out)
            self.assertIn("  next: Shared step\n", out)
            self.assertNotIn("Hidden secret", out)
            with mock.patch("sk8r.workspace.inspect.collect_handoffs", side_effect=OSError("PRIVATE_local")):
                for flags in ([], ["--json"]):
                    code, out, err = _run_cli(["status", "--workspace", str(ws), *flags])
                    self.assertEqual(code, EXIT_OK)
                    self.assertIn("Private project inspection failed", out)
                    self.assertNotIn("PRIVATE_local", out + err)

    def test_workspace_rejects_path_escape_and_bad_schema(self) -> None:
        with TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            (ws / ".workspace").mkdir(parents=True)
            (ws / ".workspace" / "workspace.toml").write_text(
                "schema_version = 1\n"
                "[workspace]\n"
                'id = "demo"\n'
                'name = "Demo"\n'
                "[projects.escape]\n"
                'name = "escape"\n'
                'path = "../outside"\n',
                encoding="utf-8",
            )
            with self.assertRaises(WorkspaceError):
                load_workspace_manifest(ws)

            code, _, _ = _run_cli(["status", "--workspace", str(ws), "--json"])
            self.assertEqual(code, EXIT_ERROR)

            (ws / ".workspace" / "workspace.toml").write_text(
                "schema_version = 99\n[workspace]\nid = \"demo\"\nname = \"Demo\"\n",
                encoding="utf-8",
            )
            with self.assertRaises(WorkspaceError):
                load_workspace_manifest(ws)


if __name__ == "__main__":
    unittest.main()
