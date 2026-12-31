"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Gemini Helium (Medium), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.handoff import open_handoff_service
from sk8r.trucks.codex.config import HOOKS_PATH, expected_groups
from sk8r.trucks.codex.hook import main

_POLICY = """schema_version = 1

[project]
name = "codec"
kind = "code"

[agents]
lead = "owner"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.owner]
model = "owner"

[teammates.codex]
model = "gpt-codex-test"
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=root,
        capture_output=True,
        check=True,
    )


def _init_policy(root: Path) -> None:
    _git(root, "init")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "--no-gpg-sign", "-m", "Commit policy")


def _patch(cwd: Path, *hunks: str, model: str | None = "gpt-codex-test") -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "apply_patch",
        "model": model,
        "cwd": str(cwd),
        "tool_input": {"command": "\n".join(("*** Begin Patch", *hunks, "*** End Patch"))},
    }


def _ask(payload: dict[str, object]) -> dict[str, Any]:
    output = io.StringIO()
    assert main(io.StringIO(json.dumps(payload)), output, io.StringIO(), []) == 0
    return json.loads(output.getvalue())


def _unlink_dir(link: Path) -> None:
    if os.name == "nt":
        link.rmdir()
    else:
        link.unlink()


def _link_dir(link: Path, destination: Path) -> None:
    if os.name == "nt":
        command = ["cmd", "/c", "mklink", "/J", str(link), str(destination)]
        subprocess.run(command, check=True, capture_output=True)
    else:
        link.symlink_to(destination, target_is_directory=True)


class CodexTruckTests(unittest.TestCase):
    def assert_patch(self, payload: dict[str, object], expected: str | None) -> None:
        result = _ask(payload)
        if expected is None:
            self.assertEqual(result, {})
            return
        deny = result["hookSpecificOutput"]
        self.assertEqual(deny["permissionDecision"], "deny")
        self.assertIn(expected, deny["permissionDecisionReason"])

    def test_patch_checks_all_files_and_both_sides_of_moves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            subdir = root / "src"
            subdir.mkdir()
            context = (" ***bold***", " *** Delete File: AGENTS.md", " *** End of File")
            cases = (
                (_patch(subdir, "*** Add File: app.py", "+hello"), None),
                (_patch(root, "*** Delete File: old.py"), None),
                (_patch(root, "*** Update File: old.py", "*** Move to: new.py"), None),
                (_patch(root, "*** Add File: ok.py", "+ok", "  *** Delete File: AGENTS.md"), "AGENTS.md"),
                (_patch(root, "*** Update File: app.py", "*** Move to: .env"), "never_create"),
                (_patch(root, "*** Update File: sk8r.toml", "*** Move to: old.toml"), "Only the owner edits"),
                (_patch(root, f"*** Delete File: {HOOKS_PATH}"), "switch off"),
                (_patch(root, "*** Add File: app.py", "+x", model=None), "which model is running"),
                (_patch(root, "*** Add File: app.py", "+x", model="unknown"), "active teammate"),
                (_patch(root, "*** Environment ID: remote", "*** Add File: app.py", "+x"), "directive"),
                (_patch(root, "*** Add File: ../elsewhere.py", "+x"), None),
                (_patch(root, "*** Add File: ../elsewhere.py", "+x", "*** Delete File: AGENTS.md"), "AGENTS.md"),
                (_patch(subdir, "*** Add File: ../top.py", "+x"), None),
                (_patch(subdir, "*** Add File: ../AGENTS.md", "+x"), "AGENTS.md"),
                (_patch(subdir, "*** Add File: ../../elsewhere.py", "+x"), None),
                (_patch(root, "*** Add File: src/../top.py", "+x"), ".."),
                (_patch(root, "*** Update File: a.md", "@@", *context, "-old", "+new"), None),
                (_patch(root, "*** Update File: a.md", *context, "*** Delete File: AGENTS.md"), "AGENTS.md"),
                (_patch(root, "*** Delete File: a.md", " *** Delete File: AGENTS.md"), "AGENTS.md"),
            )
            for payload, expected in cases:
                with self.subTest(payload=payload):
                    self.assert_patch(payload, expected)

            (root / "AGENTS.md").write_text("Uncommitted changes", encoding="utf-8")
            result = _ask(_patch(root, "*** Add File: app.py", "+hello"))
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_patch_refuses_file_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            alias = root / "alias.md"
            os.link(root / "AGENTS.md", alias)
            result = _ask(_patch(root, "*** Delete File: alias.md"))
            self.assertIn("Only the owner edits", result["hookSpecificOutput"]["permissionDecisionReason"])
            outside = Path(tmp).resolve().with_name(f"{Path(tmp).name}-alias")
            (root / "src" / "deep").mkdir(parents=True)
            for link, destination in ((outside, root), (root / "loop", root), (root / "near", root / "src" / "deep")):
                _link_dir(link, destination)
                self.addCleanup(lambda path=link: os.path.lexists(path) and _unlink_dir(path))
            self.assert_patch(_patch(root, f"*** Add File: {outside / 'ok.py'}", "+x"), None)
            self.assert_patch(_patch(root, f"*** Add File: {outside / 'sk8r.toml'}", "+x"), "Only the owner edits")
            self.assert_patch(_patch(root, f"*** Add File: {root / 'loop' / 'ok.py'}", "+x"), "link")
            self.assert_patch(_patch(root / "near", "*** Add File: ../ok.py", "+x"), "linked folder")
            self.assert_patch(_patch(root / "near", "*** Add File: ok.py", "+x"), None)
            for link in (outside, root / "loop", root / "near"):
                _unlink_dir(link)
            with mock.patch("sk8r.core.paths.inspect_link_state", return_value=True):
                result = _ask(_patch(root, "*** Add File: linked/file.md", "+hello"))
            self.assertIn("link", result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_session_context_is_read_only_and_main_blocks_malformed_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            (root / "TODO.md").write_text("# Plan\n\n## Pulse\n- Next: Check the build\n", encoding="utf-8")
            project = Project(root, user_data={})
            open_handoff_service(project).create(
                from_actor="owner", summary="The build is ready", next_steps=("Check the build",)
            )
            state_before = sorted(project.state_dir.rglob("*"))
            output = io.StringIO()
            payload = {"hook_event_name": "SessionStart", "cwd": str(root)}
            self.assertEqual(main(io.StringIO(json.dumps(payload)), output, argv=[]), 0)
            context = json.loads(output.getvalue())["hookSpecificOutput"]["additionalContext"]
            self.assertIn("Check the build", context)
            self.assertIn("1 open handoff", context)
            after_compaction = _ask({**payload, "source": "compact"})
            self.assertIn("Check the build", after_compaction["hookSpecificOutput"]["additionalContext"])
            self.assertRegex("compact", expected_groups()["SessionStart"][0]["matcher"])
            state_after = sorted(project.state_dir.rglob("*"))
            self.assertEqual([p for p in state_after if p.name != "guard-watch.json"], state_before)
            self.assertTrue((project.state_dir / "guard-watch.json").is_file())

        errors = io.StringIO()
        self.assertEqual(main(io.StringIO("{"), io.StringIO(), errors, []), 2)
        self.assertIn("could not check", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
