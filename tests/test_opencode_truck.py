"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/opencode.md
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
from sk8r.trucks.opencode.config import PLUGIN_PATH, SKILL_PATH
from sk8r.trucks.opencode.hook import main as hook_main

_PROVIDER = "opencode"
_MODEL_ID = "deepseek-v4.1-flash-free"
_MODEL_SLUG = f"{_PROVIDER}/{_MODEL_ID}"
_MODEL_OBJ = {"providerID": _PROVIDER, "id": _MODEL_ID, "variant": "default"}
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "{_MODEL_SLUG}"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.deepseek]
model = "{_MODEL_SLUG}"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _policy_repo(root: Path, policy: str = _POLICY) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    (root / "sk8r.toml").write_text(policy, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-m", "policy")
    return root


def _run_hook(payload: Any) -> tuple[int, dict[str, Any], str]:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
    out, err = io.StringIO(), io.StringIO()
    code = hook_main(stdin=io.BytesIO(raw), stdout=out, stderr=err, argv=[])
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


def _write_event(
    cwd: Path,
    target: Path | str,
    *,
    tool: str = "write",
    model: Any = _MODEL_OBJ,
    key: str = "path",
    permission: str | None = "edit",
) -> dict[str, Any]:
    return {
        "event": "tool.execute.before",
        "tool": tool,
        "permission": permission,
        "input": {key: str(target)},
        "cwd": str(cwd),
        "worktree": str(cwd),
        "model": model,
    }


def _link_dir(link: Path, destination: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(destination)], check=True, capture_output=True)
    else:
        link.symlink_to(destination, target_is_directory=True)


class OpenCodeTruckTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def assert_allowed(self, payload: dict[str, Any]) -> None:
        self.assertEqual(_run_hook(payload), (0, {"decision": "allow"}, ""))

    def assert_denied(self, payload: dict[str, Any], text: str) -> None:
        code, response, _ = _run_hook(payload)
        self.assertEqual((code, response.get("decision")), (0, "deny"))
        self.assertIn(text, response["reason"])

    def test_opencode_hook_checks_tools_models_and_protected_paths(self) -> None:
        root = _policy_repo(self.base / "naïve-项目")
        self.assert_allowed(_write_event(root, "src/new.py"))
        self.assert_allowed(_write_event(root, root / "src" / "new.py", tool="edit", key="filePath"))
        self.assert_allowed(_write_event(root, "src/a.py", model=_MODEL_SLUG))
        self.assert_allowed(
            {
                "event": "tool.execute.before",
                "tool": "read",
                "permission": "read",
                "input": {"path": "sk8r.toml"},
                "cwd": str(root),
                "model": None,
            }
        )
        self.assert_denied(_write_event(root, "a.py", model={"providerID": "opencode", "id": "other"}), "Only the owner can add it")
        self.assert_denied(_write_event(root, "a.py", model={"providerID": "opencode", "id": "deepseek"}), "Only the owner can add it")
        broken = tuple({"providerID": value, "id": _MODEL_SLUG} for value in ("", "  ", 5))
        for model in (None, "", {}, *broken):
            self.assert_denied(_write_event(root, "a.py", model=model), "which model is running")
        for name in ("sk8r.toml", "AGENTS.md", ".env", "certs/dev.pem", ".git/config"):
            with self.subTest(name=name):
                self.assert_denied(_write_event(root, name), "sk8r:")
        protected_names = (
            PLUGIN_PATH,
            SKILL_PATH,
            "opencode.json",
            "opencode.jsonc",
            ".opencode/plugin/x.js",
            ".opencode/plugins/extra.js",
            "web/.opencode/plugins/x.js",
            "web/.opencode/opencode.json",
            "web/opencode.json",
            "web/opencode.jsonc",
        )
        for name in protected_names:
            with self.subTest(name=name):
                self.assert_denied(_write_event(root, name), "switch off")
        smuggled = _write_event(root, "src/safe.py")
        smuggled["input"]["filePath"] = ".env"
        self.assert_denied(smuggled, ".env")

    def test_a_short_name_never_lets_in_another_provider(self) -> None:
        wanted, elsewhere = {"providerID": "opencode", "id": "flash"}, {"providerID": "elsewhere", "id": "flash"}
        for number, (model, from_wanted, from_elsewhere) in enumerate(
            (("opencode/flash", True, False), ("flash", True, True), ("Flash, the fast one", True, True))
        ):
            entry = f'[teammates.flash]\nmodel = "{model}"\n'
            root = _policy_repo(self.base / str(number), f"{_POLICY}\n{entry}")
            nested = {"providerID": "elsewhere", "id": "opencode/flash"}
            for active, is_allowed in ((wanted, from_wanted), (elsewhere, from_elsewhere), (nested, False)):
                with self.subTest(model=model, active=active):
                    answer = _run_hook(_write_event(root, "a.py", model=active))[1]["decision"]
                    self.assertEqual(answer, "allow" if is_allowed else "deny")

    def test_opencode_hook_checks_patch_and_multiedit_targets(self) -> None:
        root = _policy_repo(self.base / "repo")
        good_patch = (
            "*** Begin Patch\n"
            "*** Add File: src/hello.py\n"
            "+print('hi')\n"
            "*** Update File: src/app.py\n"
            "*** Move to: src/main.py\n"
            "@@\n"
            " *** Add File: .env\n"
            "-old\n"
            "+new\n"
            "*** End of File\n"
            "*** End Patch\n"
        )
        self.assert_allowed(_write_event(root, good_patch, tool="patch", key="patchText"))
        bad_patches = (
            "*** Begin Patch\n*** Add File:  .env\n+x\n*** End Patch\n",
            "*** Begin Patch\n*** Add File: src/a.py \n+x\n*** End Patch\n",
            "*** Begin Patch\n*** Add File: .env\ufeff\n+x\n*** End Patch\n",
            "*** Begin Patch\n*** Update File: src/app.py\n*** Move to:  .env\n@@\n-a\n+b\n*** End Patch\n",
            "*** Begin Patch\n*** Update File: src/app.py\n*** Move to: src/b.py\t\n@@\n-a\n+b\n*** End Patch\n",
            "*** Begin Patch\n*** Add File: x\r+/../.env\n+SECRET=1\n*** End Patch\n",
            "*** Begin Patch\n*** Update File: x\r+/../sk8r.toml\n@@\n-a\n+b\n*** End Patch\n",
            "*** Begin Patch\n*** Update File: src/a.py\n*** Move to: x\r+/../.opencode/plugins/sk8r.js\n@@\n-a\n+b\n*** End Patch\n",
        )
        for bad in bad_patches:
            with self.subTest(bad=bad):
                self.assert_denied(_write_event(root, bad, tool="patch", key="patchText"), "sk8r:")
        bad_move = (
            "*** Begin Patch\n"
            "*** Update File: src/app.py\n"
            "*** Move to: .opencode/plugins/sk8r.js\n"
            "@@\n"
            "-old\n"
            "+new\n"
            "*** End Patch\n"
        )
        self.assert_denied(_write_event(root, bad_move, tool="patch", key="patchText"), "switch off")
        self.assert_denied(_write_event(root, "not a patch", tool="patch", key="patchText"), "begin and end")
        self.assert_allowed(
            {
                "event": "tool.execute.before",
                "tool": "multiedit",
                "permission": "edit",
                "input": {"filePath": "src/a.py", "edits": [{"oldString": "a", "newString": "b"}]},
                "cwd": str(root),
                "worktree": str(root),
                "model": _MODEL_OBJ,
            }
        )
        for bad_input in (
            {"edits": [{"path": "src/a.py"}, {"path": ".env"}]},
            {"path": "src/a.py", "edits": [{"path": ".env"}]},
            {"edits": [{"path": "src/a.py"}, {"old": "x"}]},
            {"edits": ["bad"]},
            {"edits": "not-a-list"},
        ):
            payload = {
                "event": "tool.execute.before",
                "tool": "multiedit",
                "permission": "edit",
                "input": bad_input,
                "cwd": str(root),
                "worktree": str(root),
                "model": _MODEL_OBJ,
            }
            with self.subTest(bad_input=bad_input):
                self.assert_denied(payload, "sk8r:")

    def test_opencode_hook_denies_links_and_unverifiable_targets(self) -> None:
        root = _policy_repo(self.base / "repo")
        other = _policy_repo(self.base / "other")
        (root / PLUGIN_PATH).parent.mkdir(parents=True)
        (root / PLUGIN_PATH).write_text("export default {}", encoding="utf-8")
        os.link(root / "AGENTS.md", root / "notes.md")
        os.link(root / "AGENTS.md", self.base / "outside-agents.md")
        os.link(root / PLUGIN_PATH, other / "alias.js")
        os.link(root / PLUGIN_PATH, self.base / "outside.js")
        self.assert_denied(_write_event(root, "notes.md"), "Only the owner edits")
        self.assert_denied(_write_event(root, self.base / "outside-agents.md"), "hard links")
        self.assert_denied(_write_event(root, other / "alias.js"), "is a link to")
        self.assert_denied(_write_event(root, self.base / "outside.js"), "is a link to")
        self.assert_denied(_write_event(root, f"{root}{os.sep}src{os.sep}..{os.sep}a.py"), "..")
        self.assert_denied(_write_event(root, "~/secret.txt"), "home-relative")
        self.assert_allowed(_write_event(root, self.base / "scratch" / "plan.md"))
        outside = self.base / "outside"
        outside.mkdir()
        _link_dir(root / "link", outside)
        self.assert_denied(_write_event(root, "link/a.py"), "is a link")
        if os.name == "nt":
            for name in (".env.", ".env ", "AGENTS.md::$DATA", "CON"):
                self.assert_denied(_write_event(root, name), "ambiguous on Windows")
            self.assert_denied(_write_event(root, f"\\\\.\\{root}\\a.py"), "device path")
            self.assert_allowed(_write_event(root, f"\\\\?\\{root}\\a.py"))

    def test_opencode_hook_fails_closed_for_writes_and_silent_for_session(self) -> None:
        for raw in (b"", b"{not json", b"[]", b'{"event": "unknown"}'):
            with self.subTest(raw=raw):
                code, _, error = _run_hook(raw)
                self.assertEqual(code, 2)
                self.assertIn("blocked", error)
        root = _policy_repo(self.base / "repo")
        with mock.patch("sk8r.trucks.shared.writes.load_agent_policy", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(_write_event(root, "a.py"))[0], 2)

        context_event = {"event": "session.context", "cwd": str(root), "session_id": "s1"}
        self.assertEqual(_run_hook(context_event), (0, {"context": "The sk8r guard ran at chat startup."}, ""))
        (root / "TODO.md").write_text(
            "# Plan\n\n## Pulse\n- In progress: Build OpenCode truck\n- Next: Run checks\n",
            encoding="utf-8",
        )
        open_handoff_service(Project(root)).create(
            from_actor=_MODEL_SLUG, summary="Review it", next_steps=("Run tests",)
        )
        context = _run_hook(context_event)[1]["context"]
        self.assertIn("Build OpenCode truck", context)
        self.assertIn("1 open handoff", context)
        with mock.patch("sk8r.trucks.shared.session_notes.session_summary", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(context_event), (0, {}, ""))


if __name__ == "__main__":
    unittest.main()
