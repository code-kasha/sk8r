"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.handoff import open_handoff_service
from sk8r.trucks.antigravity import AntigravityTruck, build_antigravity_extension
from sk8r.trucks.antigravity.config import PLUGIN_HOOKS_REL, PLUGIN_MANIFEST_REL, PLUGIN_SKILL_REL
from sk8r.trucks.antigravity.hook import main as hook_main

_POLICY_TOML = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "claude-opus-5-5"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.claude-opus-5-5]
display_name = "Claude Opus 5.5"
model = "claude-opus-5-5"
role = "Lead"

[teammates.gemini-4-neon]
display_name = "Gemini 4 Neon"
model = "gemini-4-neon"
role = "Implementation"
"""


def _git(cwd: Path, *args: str) -> None:
    env = dict(os.environ)
    env["GIT_AUTHOR_NAME"] = "Test"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    subprocess.run(["git", *args], cwd=str(cwd), env=env, check=True, capture_output=True)


def _init_policy_repo(root: Path) -> None:
    _git(root, "init")
    (root / "sk8r.toml").write_text(_POLICY_TOML, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-m", "init policy")


def _pre_tool(root: Path, model: Any, args: dict[str, Any] | None, *, cwd: Path | None = None) -> dict[str, Any]:
    tool_call: dict[str, Any] = {"name": "write_file"}
    if args is not None:
        tool_call["args"] = args
    return {
        "hookEventName": "PreToolUse",
        "cwd": str(cwd or root),
        "workspacePaths": [str(root)],
        "modelName": model,
        "toolCall": tool_call,
    }


def _ask(payload: dict[str, Any]) -> dict[str, Any]:
    output = io.StringIO()
    assert hook_main(stdin=io.StringIO(json.dumps(payload)), stdout=output, argv=[]) == 0
    return json.loads(output.getvalue())


class AntigravityTruckTests(unittest.TestCase):
    def test_antigravity_setup_installs_native_plugin_and_doctor_verifies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy_repo(root)
            project = Project(root)
            self.assertTrue(project.connection.register(build_antigravity_extension()))

            info = project.connection.run_command("antigravity-info", ())
            self.assertEqual(info["truck"], "antigravity")
            self.assertEqual(info["events"], ["PreToolUse", "PostInvocation", "SessionStart"])

            local_plan = project.setup.plan_setup(mode="local")
            self.assertEqual([a for a in local_plan.actions if a.owner == "antigravity"], [])

            plan = project.setup.plan_setup(mode="project")
            self.assertFalse(project.setup.apply_setup(plan, confirmed=True).cancelled)

            hooks_file = root / PLUGIN_HOOKS_REL
            for rel in (PLUGIN_MANIFEST_REL, PLUGIN_HOOKS_REL, PLUGIN_SKILL_REL):
                self.assertTrue((root / rel).is_file())

            hooks = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertIn("PreToolUse", hooks["sk8r"])
            self.assertIn("SessionStart", hooks["sk8r"])

            real_run = subprocess.run

            def _fake_probe(cmd: Any, *a: Any, **kw: Any) -> Any:
                if isinstance(cmd, list) and cmd and cmd[0] == "sk8r-antigravity-hook":
                    return subprocess.CompletedProcess(args=cmd, returncode=probe_rc, stdout="ok\n", stderr="")
                return real_run(cmd, *a, **kw)

            probe_rc = 0
            p_which = mock.patch("sk8r.trucks.shared.project_files.find_program", return_value="sk8r-antigravity-hook")
            p_run = mock.patch("sk8r.trucks.shared.project_files.subprocess.run", side_effect=_fake_probe)
            with p_which, p_run:
                uncommitted_antigravity = [f for f in project.doctor.run(quick=False).broken if f.code == "antigravity.plugin"]
            self.assertEqual(len(uncommitted_antigravity), 1)
            self.assertIn("policy", uncommitted_antigravity[0].summary.lower())

            _git(root, "add", "sk8r.toml")
            _git(root, "commit", "-m", "commit updated sk8r.toml")

            for rel in (PLUGIN_MANIFEST_REL, PLUGIN_HOOKS_REL, PLUGIN_SKILL_REL):
                (root / rel).write_bytes((root / rel).read_bytes().replace(b"\n", b"\r\n"))
            second_plan = project.setup.plan_setup(mode="project")
            self.assertEqual([a for a in second_plan.actions if a.owner == "antigravity"], [])
            with p_which, p_run:
                self.assertEqual([f for f in project.doctor.run(quick=False).findings if f.code == "antigravity.plugin"], [])

            hooks["sk8r"]["enabled"] = False
            hooks_file.write_text(json.dumps(hooks), encoding="utf-8")
            broken_antigravity = [f for f in project.doctor.run(quick=False).broken if f.code == "antigravity.plugin"]
            self.assertEqual(len(broken_antigravity), 1)
            self.assertIn("setup plan", broken_antigravity[0].fix_hint or "")

            with mock.patch("sk8r.core.paths.inspect_link_state", return_value=True):
                linked = AntigravityTruck().check_setup({"project_root": root})
            self.assertEqual(linked["status"], "broken")
            self.assertIn("is a link", linked["summary"])

            project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
            probe_rc = 1
            with p_which, p_run:
                py_antigravity = [f for f in project.doctor.run(quick=False).broken if f.code == "antigravity.plugin"]
            self.assertEqual(len(py_antigravity), 1)
            self.assertIn("--check", py_antigravity[0].summary)

    def test_antigravity_pre_tool_use_enforces_listed_unlisted_and_forbidden_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy_repo(root)
            subdir = root / "src" / "nested"
            subdir.mkdir(parents=True)

            self.assertEqual(
                _ask(_pre_tool(root, "gemini-4-neon", {"Path": "app.py"}, cwd=subdir)),
                {"decision": "allow"},
            )
            self.assertEqual(
                _ask(_pre_tool(root, "gemini-4-neon", {"Path": str(root / "src" / "app.py")})),
                {"decision": "allow"},
            )
            unlisted = _ask(_pre_tool(root, "unknown-model", {"Path": "src/app.py"}))
            self.assertEqual(unlisted["decision"], "deny")
            self.assertNotIn("claude-opus-5-5", unlisted["reason"])

            for blocked in ("sk8r.toml", "AGENTS.md", ".env", "certs/dev.pem"):
                with self.subTest(blocked=blocked):
                    res = _ask(_pre_tool(root, "gemini-4-neon", {"Path": blocked}))
                    self.assertEqual(res["decision"], "deny")

    def test_antigravity_pre_tool_use_denies_unknown_ambiguous_symlink_and_self_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy_repo(root)

            cases = (
                ("unknown_arg_key", _pre_tool(root, "gemini-4-neon", {"File": "sk8r.toml"})),
                ("missing_args", _pre_tool(root, "gemini-4-neon", None)),
                ("conflicting_paths", _pre_tool(root, "gemini-4-neon", {"Path": "src/a.py", "TargetFile": "sk8r.toml"})),
                ("self_plugin_write", _pre_tool(root, "gemini-4-neon", {"Path": PLUGIN_HOOKS_REL})),
                ("non_string_model", _pre_tool(root, 123, {"Path": "src/a.py"})),
                ("null_model", _pre_tool(root, None, {"Path": "src/a.py"})),
                ("empty_model", _pre_tool(root, "", {"Path": "src/a.py"})),
            )
            for label, payload in cases:
                with self.subTest(case=label):
                    self.assertEqual(_ask(payload)["decision"], "deny")

            with tempfile.TemporaryDirectory() as outside_tmp:
                outside_res = _ask(
                    _pre_tool(root, "gemini-4-neon", {"Path": "src/a.py"}, cwd=Path(outside_tmp))
                )
            self.assertEqual(outside_res["decision"], "deny")
            for second in ("src/b.py", "../b.py"):
                res = _ask(_pre_tool(root, "gemini-4-neon", {"Path": "../a.py", "TargetFile": second}))
                self.assertEqual(res["decision"], "deny")

            with mock.patch("sk8r.core.paths.inspect_link_state", return_value=True):
                res = _ask(_pre_tool(root, "gemini-4-neon", {"Path": "linkdir/x.py"}))
            self.assertEqual(res["decision"], "deny")

    def test_antigravity_pre_tool_use_auto_model_asks_on_normal_and_denies_protected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy_repo(root)

            for path in ("src/app.py", "../outside.py"):
                asked = _ask(_pre_tool(root, "auto", {"Path": path}))
                self.assertEqual(asked["decision"], "ask")
                self.assertIn("modelName='auto'", asked["reason"])

            for blocked in ("sk8r.toml", "AGENTS.md", ".env", PLUGIN_HOOKS_REL):
                with self.subTest(blocked=blocked):
                    res = _ask(_pre_tool(root, "auto", {"Path": blocked}))
                    self.assertEqual(res["decision"], "deny")

    def test_antigravity_session_start_injects_readonly_pulse_and_handoff_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy_repo(root)
            (root / "TODO.md").write_text(
                "# Plan\n\n## Pulse\n- In progress: Build antigravity truck\n- Next: Run verification\n",
                encoding="utf-8",
            )
            project = Project(root)
            open_handoff_service(project).create(
                from_actor="gemini-4-neon",
                summary="Review antigravity truck PR",
                next_steps=("Run tests",),
            )
            state_before = sorted(p.relative_to(project.state_dir).as_posix() for p in project.state_dir.rglob("*"))

            result = _ask({"hookEventName": "SessionStart", "cwd": str(root)})
            msg = result["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("Build antigravity truck", msg)
            self.assertIn("1 open handoff", msg)

            state_after = sorted(p.relative_to(project.state_dir).as_posix() for p in project.state_dir.rglob("*"))
            self.assertEqual([name for name in state_after if name != "guard-watch.json"], state_before)
            self.assertIn("guard-watch.json", state_after)

            with mock.patch("sk8r.trucks.shared.session_summary.open_handoff_service", side_effect=OSError("bad handoffs")):
                partial = _ask({"hookEventName": "SessionStart", "cwd": str(root)})
            self.assertIn("Build antigravity truck", partial["injectSteps"][0]["systemMessage"]["systemMessage"])

        with tempfile.TemporaryDirectory() as empty_tmp:
            self.assertEqual(_ask({"hookEventName": "SessionStart", "cwd": empty_tmp}), {})

    def test_antigravity_hook_cli_main_roundtrip_and_fail_closed_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy_repo(root)

            check_out = io.StringIO()
            self.assertEqual(hook_main(stdin=io.StringIO(""), stdout=check_out, argv=["--check"]), 0)
            self.assertEqual(check_out.getvalue().strip(), "ok")

            payload = json.dumps(_pre_tool(root, "gemini-4-neon", {"TargetFile": "src/ok.py"}))
            out_buf = io.StringIO()
            self.assertEqual(hook_main(stdin=io.StringIO(payload), stdout=out_buf, argv=[]), 0)
            self.assertEqual(json.loads(out_buf.getvalue()), {"decision": "allow"})

            bad_out = io.StringIO()
            self.assertEqual(hook_main(stdin=io.StringIO("{not-json"), stdout=bad_out, argv=[]), 0)
            self.assertEqual(json.loads(bad_out.getvalue())["decision"], "deny")

            crash_out = io.StringIO()
            with mock.patch("sk8r.trucks.shared.edit_guard.refuse_writes", side_effect=RuntimeError("boom")):
                self.assertEqual(hook_main(stdin=io.StringIO(payload), stdout=crash_out, argv=[]), 0)
            self.assertEqual(json.loads(crash_out.getvalue())["decision"], "deny")

            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
            proc = subprocess.run(
                [sys.executable, "-P", "-B", "-m", "sk8r.trucks.antigravity.hook"],
                input=payload,
                text=True,
                env=env,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(json.loads(proc.stdout), {"decision": "allow"})
            self.assertEqual(_ask({"hookEventName": "Stop"})["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
