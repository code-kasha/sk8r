"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/workspace.md
"""

from __future__ import annotations

import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from sk8r.core.errors import WorkspaceError
from sk8r.handoff import HandoffService, MarkdownHandoffStorage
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
    def test_workspace_status_privacy_redaction_and_readonly_cli(self) -> None:
        with TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            (ws / ".workspace").mkdir(parents=True)
            alpha = ws / "repos" / "alpha"
            beta = ws / "repos" / "beta"
            _init_git_repo(alpha)
            (alpha / "dirty.txt").write_text("untracked\n", encoding="utf-8")
            beta.mkdir(parents=True)

            handoff_svc = HandoffService(MarkdownHandoffStorage(alpha, state_dir=Path(tmp) / "state"))
            handoff_svc.create(from_actor="gemini-4-neon", summary="Open work on alpha")

            manifest_text = (
                "schema_version = 1\n\n"
                "[workspace]\n"
                'id = "demo"\n'
                'name = "Demo Workspace"\n'
                'host = "demo-host"\n\n'
                "[projects.alpha]\n"
                'name = "alpha"\n'
                'kind = "code"\n'
                'path = "repos/alpha"\n'
                'state = "active"\n'
                'note = "public repo"\n\n'
                "[projects.secret]\n"
                'name = "secret-proj"\n'
                'kind = "code"\n'
                'path = "repos/beta"\n'
                'state = "active"\n'
                'note = "private: top-secret-details-must-never-leak"\n\n'
                "[projects.gone]\n"
                'name = "gone"\n'
                'kind = "general"\n'
                'path = "repos/missing"\n'
                'state = "parked"\n'
                'note = ""\n'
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
            payload = json.loads(out)
            self.assertEqual(payload["workspace_id"], "demo")
            self.assertEqual(len(payload["projects"]), 3)

            code, out, err = _run_cli(["--project", str(ws), "status", "--workspace"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertIn("Demo Workspace [demo] (demo-host)", out)
            self.assertIn("alpha [active, code]: main (dirty)", out)
            self.assertNotIn("top-secret-details-must-never-leak", out)

            code, _, _ = _run_cli(["--ext", "demo", "status", "--workspace", str(ws)])
            self.assertEqual(code, EXIT_USAGE)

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
