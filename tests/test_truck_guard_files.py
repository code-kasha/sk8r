"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.trucks.agy.hook import handle_pre_tool_use as agy_check

_MODEL = "test-model"
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"

[teammates.lead]
display_name = "Lead"
model = "{_MODEL}"
role = "Lead"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


class TruckGuardFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "proj"
        self.root.mkdir()
        _git(self.root, "init")
        (self.root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
        (self.root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-m", "init")
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    def _agy(self, relative: str, model: str = _MODEL) -> str:
        call = {"name": "write_to_file", "args": {"TargetFile": str(self.root / relative)}}
        root = str(self.root)
        return agy_check({"workspacePaths": [root], "cwd": root, "modelName": model, "toolCall": call})["decision"]

    def test_antigravity_denies_hard_links_to_protected_files(self) -> None:
        (self.root / "plain.txt").write_text("x\n", encoding="utf-8")
        for number, name in enumerate(("sk8r.toml", "AGENTS.md")):
            link = f"link-{number}.txt"
            os.link(self.root / name, self.root / link)
            for model in (_MODEL, "auto"):
                with self.subTest(name=name, model=model):
                    self.assertEqual(self._agy(link, model), "deny")
        os.link(self.root / "plain.txt", self.root / "plain-link.txt")
        self.assertEqual(self._agy("plain-link.txt"), "allow")
        self.assertEqual(self._agy("plain.txt", "auto"), "ask")


if __name__ == "__main__":
    unittest.main()
