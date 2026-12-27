"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-27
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
from unittest.mock import patch

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from sk8r.core.project import Project
from sk8r.core.setup.models import PlannedAction, SetupContext, SetupStep


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _parse_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


def _init_git_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)


def _failing_step(_ctx: SetupContext) -> list[PlannedAction]:
    raise RuntimeError("simulated truck planning failure")


class CliGuardTests(unittest.TestCase):
    def test_cli_setup_confirmation_and_failure_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            _init_git_repo(root)
            common = ["--project", str(root), "--state-dir", str(state), "--json"]

            for bad_argv in (
                [*common, "setup", "apply", "--y"],
                [*common, "setup", "apply", "--a"],
                [*common, "undo", "restore", "--y"],
            ):
                self.assertEqual(_run_cli(bad_argv)[0], EXIT_USAGE)
            self.assertFalse((root / "sk8r.toml").exists())

            code, _, err = _run_cli([*common, "setup", "apply", "--mode", "project"])
            self.assertEqual(code, EXIT_USAGE)
            self.assertEqual(_parse_json(err)["error"], "ConfirmationRequiredError")
            self.assertEqual(_parse_json(err)["message_id"], "core.08b")

            code, _, err = _run_cli([*common, "setup", "apply", "--mode", "project", "--yes", "--expect-digest", "bad"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "SetupDriftError")
            self.assertFalse((root / "sk8r.toml").exists())

            project = Project(root, state_dir=state)
            project.setup.register_step(
                SetupStep(
                    step_id="truck.fail",
                    owner="truck",
                    title="Failing truck step",
                    plan_fn=_failing_step,
                )
            )
            with patch("sk8r.cli.app.build_project", return_value=project):
                code, out, err = _run_cli([*common, "setup", "apply", "--mode", "project", "--yes"])
            self.assertEqual(code, EXIT_ERROR, err)
            res = _parse_json(out)
            self.assertFalse(res["ok"])
            self.assertEqual(len(res["failures"]), 1)
            self.assertEqual(res["failures"][0]["step_id"], "truck.fail")

    def test_cli_undo_confirmation_and_plan_digest_pinning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            _init_git_repo(root)
            common = ["--project", str(root), "--state-dir", str(state), "--json"]

            code, out, err = _run_cli([*common, "undo", "restore", "--yes"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(_parse_json(out)["undone_count"], 0)

            self.assertEqual(_run_cli([*common, "setup", "apply", "--mode", "project", "--yes"])[0], EXIT_OK)
            self.assertEqual(_run_cli([*common, "log", "append", "Undo me"])[0], EXIT_OK)
            original_todo = (root / "TODO.md").read_bytes()

            code, out, err = _run_cli([*common, "undo", "restore"])
            self.assertEqual(code, EXIT_USAGE)
            self.assertEqual(out, "")
            self.assertEqual(_parse_json(err)["error"], "ConfirmationRequiredError")

            code, _, err = _run_cli([*common, "undo", "restore", "--yes", "--expect-digest", "bad"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "UndoError")

            code, out, err = _run_cli([*common, "undo", "restore", "--dry-run"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(_parse_json(out)["dry_run"])

            code, out, err = _run_cli([*common, "undo", "restore", "--yes"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(_parse_json(out)["undone_count"], 1)
            self.assertEqual((root / "TODO.md").read_bytes(), original_todo)
            self.assertNotIn("Undo me", (root / "log.md").read_text(encoding="utf-8"))
            code, out, _ = _run_cli([*common[:-1], "undo", "preview"])
            self.assertEqual(code, EXIT_OK)
            self.assertIn("Add `--all` to include them.", out)

            (root / "TODO.md").write_text("# Human edit\n", encoding="utf-8")
            code, out, err = _run_cli([*common, "undo", "preview", "--all"])
            self.assertEqual(code, EXIT_OK, err)
            skipped_preview = _parse_json(out)
            self.assertTrue(skipped_preview["plan_digest"])
            self.assertTrue(skipped_preview["history_digest"])
            todo_item = next(
                item
                for item in skipped_preview["items"]
                if item["record"]["relative_path"] == "TODO.md"
            )
            self.assertFalse(todo_item["will_undo"])

            (root / "TODO.md").write_bytes(original_todo)
            code, _, err = _run_cli(
                [
                    *common,
                    "undo",
                    "restore",
                    "--yes",
                    "--all",
                    "--expect-digest",
                    skipped_preview["plan_digest"],
                ]
            )
            self.assertEqual(code, EXIT_ERROR)
            err_data = _parse_json(err)
            self.assertEqual(err_data["error"], "UndoError")
            self.assertEqual(err_data["message_id"], "core.20k")
            self.assertTrue((root / "TODO.md").exists())
            self.assertTrue((root / "sk8r.toml").exists())
            self.assertTrue((root / "log.md").exists())

            (root / "TODO.md").write_text("# Human edit\n", encoding="utf-8")
            code, out, err = _run_cli(
                [
                    *common,
                    "undo",
                    "restore",
                    "--yes",
                    "--all",
                    "--expect-digest",
                    skipped_preview["plan_digest"],
                ]
            )
            self.assertEqual(code, EXIT_OK, err)
            res = _parse_json(out)
            self.assertGreater(res["undone_count"], 0)
            self.assertGreater(res["left_count"], 0)
            self.assertEqual((root / "TODO.md").read_text(encoding="utf-8"), "# Human edit\n")
            self.assertFalse((root / "log.md").exists())

    def test_cli_undo_never_slides_to_an_older_change_unreviewed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            _init_git_repo(root)
            common = ["--project", str(root), "--state-dir", str(state), "--json"]
            self.assertEqual(_run_cli([*common, "setup", "apply", "--mode", "project", "--yes"])[0], EXIT_OK)
            self.assertEqual(_run_cli([*common, "handoff", "write", "--from", "a", "--summary", "Only copy"])[0], EXIT_OK)
            self.assertEqual(_run_cli([*common, "log", "append", "Newest"])[0], EXIT_OK)
            with (root / "log.md").open("ab") as handle:
                handle.write(b"human\n")

            code, _, err = _run_cli([*common, "undo", "restore", "--yes"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertIn("log.md", _parse_json(err)["message"])
            handoffs = root / ".sk8r" / "handoffs"
            self.assertEqual(len(list(handoffs.glob("2*.md"))), 1)

            digest = _parse_json(_run_cli([*common, "undo", "preview"])[1])["plan_digest"]
            self.assertIn(digest, _run_cli([*common[:-1], "undo", "preview"])[1])
            code, out, err = _run_cli([*common, "undo", "restore", "--yes", "--expect-digest", digest])
            self.assertEqual((code, _parse_json(out)["undone_count"]), (EXIT_OK, 1), err)
            self.assertEqual(list(handoffs.glob("2*.md")), [])

            self.assertEqual(_run_cli([*common, "handoff", "write", "--from", "a", "--summary", "Only copy"])[0], EXIT_OK)
            self.assertEqual(_run_cli([*common, "pulse", "set", "--next", "Newest"])[0], EXIT_OK)
            for name in ("history.jsonl", "history.last_good.jsonl"):
                path = state / "undo" / name
                *older, newest = path.read_text(encoding="utf-8").splitlines()
                broken = {**json.loads(newest), "after_sha256": None}
                path.write_text("\n".join([*older, json.dumps(broken)]) + "\n", encoding="utf-8")
            code, _, err = _run_cli([*common, "undo", "restore", "--yes"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertIn("damaged", _parse_json(err)["message"])
            self.assertEqual(len(list(handoffs.glob("2*.md"))), 1)


if __name__ == "__main__":
    unittest.main()
