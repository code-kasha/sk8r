"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon
Reviewed by:
Date: 2026-12-24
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
from sk8r.trucks.opencode import build_opencode_extension
from sk8r.trucks.opencode.config import (
    HOOK_COMMAND,
    PLUGIN_PATH,
    SKILL_PATH,
)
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
        self.assert_denied(_write_event(root, "a.py", model={"providerID": "opencode", "id": "other"}), _MODEL_SLUG)
        for model in (None, "", {}):
            self.assert_denied(_write_event(root, "a.py", model=model), "did not report the active model")
        for name in ("sk8r.toml", "AGENTS.md", ".env", "certs/dev.pem", ".git/config"):
            with self.subTest(name=name):
                self.assert_denied(_write_event(root, name), "sk8r:")
        for name in (PLUGIN_PATH, SKILL_PATH, "opencode.json", "opencode.jsonc", ".opencode/plugins/extra.js"):
            with self.subTest(name=name):
                self.assert_denied(_write_event(root, name), "switch off")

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
        multiedit = {
            "event": "tool.execute.before",
            "tool": "multiedit",
            "permission": "edit",
            "input": {"edits": [{"path": "src/a.py"}, {"path": ".env"}]},
            "cwd": str(root),
            "worktree": str(root),
            "model": _MODEL_OBJ,
        }
        self.assert_denied(multiedit, ".env")

    def test_opencode_hook_denies_links_and_unverifiable_targets(self) -> None:
        root = _policy_repo(self.base / "repo")
        other = _policy_repo(self.base / "other")
        (root / PLUGIN_PATH).parent.mkdir(parents=True)
        (root / PLUGIN_PATH).write_text("export default {}", encoding="utf-8")
        os.link(root / "AGENTS.md", root / "notes.md")
        os.link(root / PLUGIN_PATH, other / "alias.js")
        os.link(root / PLUGIN_PATH, self.base / "outside.js")
        self.assert_denied(_write_event(root, "notes.md"), "owner-managed AGENTS.md")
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
        with mock.patch("sk8r.trucks.opencode.hook.load_agent_policy", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(_write_event(root, "a.py"))[0], 2)

        context_event = {"event": "session.context", "cwd": str(root), "session_id": "s1"}
        self.assertEqual(_run_hook(context_event), (0, {}, ""))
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
        with mock.patch("sk8r.trucks.opencode.hook.session_summary", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(context_event), (0, {}, ""))

    def test_opencode_setup_and_doctor_verify_plugin_and_policy(self) -> None:
        root = _policy_repo(self.base / "repo")
        (root / "opencode.json").write_text('{"model": "opencode/deepseek-v4.1-flash-free"}\n', encoding="utf-8")
        original_config = (root / "opencode.json").read_bytes()
        project = Project(root)
        self.assertTrue(project.connection.register(build_opencode_extension()))
        self.assertEqual([a for a in project.setup.plan_setup(mode="local").actions if a.owner == "opencode"], [])

        plan = project.setup.plan_setup(mode="project")
        project.setup.apply_setup(plan, confirmed=True)
        self.assertEqual((root / "opencode.json").read_bytes(), original_config)
        for name in (PLUGIN_PATH, SKILL_PATH):
            (root / name).write_bytes((root / name).read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual([a for a in project.setup.plan_setup(mode="project").actions if a.owner == "opencode"], [])
        _git(root, "add", "sk8r.toml")
        _git(root, "commit", "--allow-empty", "-m", "setup")

        def doctor(executable: str | None = "git") -> list[tuple[str, str]]:
            with mock.patch("sk8r.trucks.opencode.setup.shutil.which", return_value=executable):
                findings = project.doctor.run(quick=False).findings
            return [(f.group, f.summary) for f in findings if f.code == "opencode.plugin"]

        with mock.patch("sk8r.trucks.opencode.setup._check_hook_command", return_value=None):
            self.assertEqual(doctor(), [])
        self.assertIn("not on PATH", doctor(None)[0][1])
        self.assertIn("exit code", doctor("git")[0][1])

        installed = (root / PLUGIN_PATH).read_bytes()
        (root / PLUGIN_PATH).write_text("export default { id: 'sk8r', setup() {} }\n", encoding="utf-8")
        self.assertEqual(doctor()[0][0], "broken")
        (root / PLUGIN_PATH).write_bytes(installed)
        (root / SKILL_PATH).unlink()
        with mock.patch("sk8r.trucks.opencode.setup._check_hook_command", return_value=None):
            self.assertEqual(doctor()[0][0], "tidy")
        (root / PLUGIN_PATH).unlink()
        self.assertEqual(doctor()[0][0], "tidy")

        out = io.StringIO()
        self.assertEqual(hook_main(stdin=io.BytesIO(b""), stdout=out, stderr=io.StringIO(), argv=["--check"]), 0)
        self.assertEqual(out.getvalue(), "ok\n")
        info = project.connection.run_command("opencode-info", ())
        self.assertEqual(info["hook_command"], HOOK_COMMAND)


if __name__ == "__main__":
    unittest.main()
