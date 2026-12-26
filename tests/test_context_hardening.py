"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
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
from unittest import mock

from sk8r.cli import EXIT_USAGE, main
from sk8r.context import (
    MAX_IDENTIFIER_CHARS,
    ContextOptions,
    build_project_context,
    context_to_dict,
    validate_context_options,
)
from sk8r.core.project import Project
from sk8r.handoff import open_handoff_service


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class ContextHardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_doctor_never_exposes_shared_handoff_or_allowed_private_plan_or_dir(self) -> None:
        root, state = self.base / "shared-handoff", self.base / "shared-state"
        root.mkdir()
        project = Project(root, state_dir=state)
        created = open_handoff_service(project, share_handoffs=True).create(
            from_actor="lead",
            summary="Summary ok",
            notes="## Pulse\n- [x] HANDOFF_BODY_SECRET\n",
        )
        handoff_rel = f".sk8r/handoffs/{created.handoff_id}.md"
        (root / "sk8r.toml").write_text(
            f'schema_version = 1\n[project]\nname = "sh"\nshare_handoffs = true\nplan = "{handoff_rel}"\n',
            encoding="utf-8",
        )
        brief = build_project_context(Project(root, state_dir=state))
        dumped = json.dumps(context_to_dict(brief))
        self.assertEqual((brief.pulse.available, brief.pulse.state), (False, "redacted"))
        self.assertNotIn("HANDOFF_BODY_SECRET", dumped)
        self.assertFalse(brief.health.is_healthy)

        (root / ".env").write_text("## Pulse\n- [x] ALLOWED_ENV_SECRET\n", encoding="utf-8")
        (root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "sh"\nplan = ".env"\n',
            encoding="utf-8",
        )
        allowed_proj = Project(root, state_dir=state, allow_shared_patterns=(".env",))
        brief_env = build_project_context(allowed_proj)
        dumped_env = json.dumps(context_to_dict(brief_env))
        self.assertNotIn("ALLOWED_ENV_SECRET", dumped_env)
        self.assertNotIn(".env", dumped_env)

        (root / "plan_dir").mkdir()
        (root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "dirplan"\nplan = "plan_dir"\n',
            encoding="utf-8",
        )
        real_open = Path.open
        opened_dir = False

        def guard_open(path_self: Path, *args: Any, **kwargs: Any) -> Any:
            nonlocal opened_dir
            if path_self.name == "plan_dir":
                opened_dir = True
            return real_open(path_self, *args, **kwargs)

        with mock.patch.object(Path, "open", guard_open):
            dir_brief = build_project_context(Project(root, state_dir=state))
        self.assertFalse(opened_dir)
        self.assertFalse(dir_brief.health.is_healthy)
        self.assertIn("records.non_regular", {f.code for f in dir_brief.health.findings})

    def test_external_state_paths_and_invalid_config_errors_stay_redacted(self) -> None:
        root = self.base / "proj-ext"
        ext_state = self.base / "secret-external-state-dir"
        root.mkdir()
        (ext_state / "unfinished").mkdir(parents=True)
        (ext_state / "unfinished" / "test.part").write_text("partial", encoding="utf-8")
        marker_payload = {
            "type": "unrecorded_mutation",
            "record_id": "rec-1",
            "relative_path": "TODO.md",
            "kind": "modified",
            "backup_path": str(ext_state / "backups" / "private-backup-customer.bak"),
        }
        (ext_state / "unfinished" / "recovery-rec-1.json").write_text(json.dumps(marker_payload), encoding="utf-8")
        (ext_state / "locks").mkdir(parents=True)
        (ext_state / "locks" / "private-customer-name.lock").write_text("{}", encoding="utf-8")

        brief_default = build_project_context(Project(root, state_dir=ext_state))
        dumped_default = json.dumps(context_to_dict(brief_default))
        self.assertFalse(brief_default.health.is_healthy)
        self.assertIn("undo.unresolved_recovery", {f.code for f in brief_default.health.findings})
        self.assertNotIn("private-backup-customer", dumped_default)
        self.assertNotIn("private-customer-name", dumped_default)
        self.assertNotIn("secret-external-state-dir", dumped_default)

        brief = build_project_context(Project(root, state_dir=ext_state), options=ContextOptions(max_line_chars=32))
        payload = context_to_dict(brief)
        dumped = json.dumps(payload)
        self.assertNotIn("secret-external-state-dir", dumped)
        self.assertNotIn("private-customer-name", dumped)
        self.assertNotIn("private-backup-customer", dumped)
        for finding in payload["health"]["findings"]:
            self.assertLessEqual(len(finding["summary"]), 32)
            if finding["code"] in ("state.unfinished_writes", "state.lock_present", "undo.unresolved_recovery"):
                self.assertIsNone(finding["path"])
        self.assertIn(("health", "redacted"), {(o["section"], o["reason"]) for o in payload["omissions"]})

        (root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "bad"\nplan = ".env//client-secrets.json"\n',
            encoding="utf-8",
        )
        bad_brief = build_project_context(Project(root, state_dir=ext_state))
        bad_dumped = json.dumps(context_to_dict(bad_brief))
        self.assertNotIn("client-secrets.json", bad_dumped)
        self.assertNotIn(".env", bad_dumped)

    def test_team_agreement_privacy_and_colliding_teammate_identifiers(self) -> None:
        root, state = self.base / "team-priv", self.base / "team-state"
        root.mkdir()
        _git(root, "init")
        _git(root, "config", "user.name", "Tester")
        _git(root, "config", "user.email", "tester@example.com")
        (root / ".env").write_text("SECRET_ENV_AGREEMENT=1\n", encoding="utf-8")
        (root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "tp"\n\n'
            '[agents]\nleads = ["lead"]\nagreement = ".env"\n\n'
            '[teammates.lead]\ndisplay_name = "Lead"\nmodel = "lead"\n',
            encoding="utf-8",
        )
        _git(root, "add", ".env", "sk8r.toml")
        _git(root, "commit", "-m", "bad agreement")

        real_open = Path.open
        opened_env = False

        def watch_open(path_self: Path, *args: Any, **kwargs: Any) -> Any:
            nonlocal opened_env
            if path_self.name == ".env":
                opened_env = True
            return real_open(path_self, *args, **kwargs)

        with mock.patch.object(Path, "open", watch_open):
            brief = build_project_context(Project(root, state_dir=state))
        self.assertFalse(opened_env)
        self.assertFalse(brief.team.verified)
        self.assertIsNone(brief.team.agreement_path)
        self.assertIn(("team", "redacted"), {(o.section, o.reason) for o in brief.omissions})

        for variant_name, raw_toml in (
            ("cr-only", 'schema_version = 1\r[project]\rname = "tp"\r[agents]\rleads = ["lead"]\ragreement = ".env"\r[teammates.lead]\rdisplay_name = "Lead"\rmodel = "lead"\r'),
            ("oversized", ('# ' + ('x' * 70000) + '\nschema_version = 1\n[project]\nname = "tp"\n[agents]\nleads = ["lead"]\nagreement = ".env"\n[teammates.lead]\ndisplay_name = "Lead"\nmodel = "lead"\n')),
        ):
            with self.subTest(variant=variant_name):
                (root / "sk8r.toml").write_bytes(raw_toml.encode("utf-8"))
                _git(root, "add", "sk8r.toml")
                _git(root, "commit", "-m", f"commit {variant_name}")
                opened_env = False
                with mock.patch.object(Path, "open", watch_open):
                    v_brief = build_project_context(Project(root, state_dir=state))
                self.assertFalse(opened_env)
                self.assertFalse(v_brief.team.verified)

        (root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "tp"\n\n'
            '[agents]\nleads = ["lead"]\nagreement = "/etc/passwd"\n\n'
            '[teammates."lead"]\ndisplay_name = "Real Lead"\nmodel = "lead"\n'
            '[teammates."lead "]\ndisplay_name = "Spoof"\nmodel = "other"\n'
            '[teammates.ok]\ndisplay_name = "Ok"\nmodel = "ok"\n',
            encoding="utf-8",
        )
        collide_brief = build_project_context(Project(root, state_dir=state))
        dumped_collide = json.dumps(context_to_dict(collide_brief))
        self.assertIsNone(collide_brief.team.agreement_path)
        self.assertNotIn("/etc/passwd", dumped_collide)
        self.assertEqual([m.identifier for m in collide_brief.team.teammates], ["ok"])
        self.assertIn(("team", "omitted"), {(o.section, o.reason) for o in collide_brief.omissions})

    def test_to_actor_bound_local_mode_early_bypass_and_user_defaults_without_config(self) -> None:
        with self.assertRaises(ValueError):
            validate_context_options(ContextOptions(to_actor="a" * (MAX_IDENTIFIER_CHARS + 1)))

        root, state = self.base / "early-local", self.base / "early-state"
        root.mkdir()
        code_bad, _, _ = _run_cli(
            ["--project", str(root), "--state-dir", str(state), "context", "--to", "a" * 500]
        )
        self.assertEqual(code_bad, EXIT_USAGE)

        local_proj = Project(root, state_dir=state, local_mode=True)
        plan = local_proj.setup.plan_setup(mode="local", project_name="early")
        local_proj.setup.apply_setup(plan, confirmed=True)
        local_proj.records().append_log("Local entry", actor="tester")
        (root / "sk8r.toml").write_text("this is invalid toml = [\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            build_project_context(Project(root, state_dir=state))
        opened = Project.open(root, state_dir=state)
        self.assertEqual(len(build_project_context(opened).log.entries), 1)

        proj_decl = self.base / "decl-local"
        proj_decl.mkdir()
        (proj_decl / ".env").write_text("## Pulse\n- [x] DECL_ENV_SECRET\n", encoding="utf-8")
        (proj_decl / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "dl"\nmode = "local"\nplan = ".env"\n',
            encoding="utf-8",
        )
        decl_brief = build_project_context(Project(proj_decl, state_dir=self.base / "dl-state"))
        self.assertEqual(decl_brief.project.mode, "project")
        self.assertFalse(decl_brief.health.is_healthy)
        self.assertNotIn("DECL_ENV_SECRET", json.dumps(context_to_dict(decl_brief)))

        loc_proj_dir, loc_state_dir = self.base / "exp-loc", self.base / "exp-loc-state"
        loc_proj_dir.mkdir()
        (loc_proj_dir / "TODO.md").write_text("## Pulse\n- [x] WORKTREE_ONLY_SECRET\n", encoding="utf-8")
        (loc_proj_dir / "sk8r.toml").write_text('schema_version = 1\n[project]\nname = "el"\nmode = "project"\n', encoding="utf-8")
        exp_loc_brief = build_project_context(Project(loc_proj_dir, state_dir=loc_state_dir, local_mode=True))
        self.assertEqual(exp_loc_brief.project.mode, "local")
        self.assertNotIn("WORKTREE_ONLY_SECRET", json.dumps(context_to_dict(exp_loc_brief)))

        no_cfg = self.base / "no-cfg-user-defaults"
        no_cfg.mkdir()
        (no_cfg / "different.md").write_text("- 2026-12-26T00:00:00Z | r1 | u | From user default\n", encoding="utf-8")
        user_proj = Project(no_cfg, state_dir=self.base / "nc-state", user_data={"project": {"log": "different.md"}})
        user_brief = build_project_context(user_proj)
        self.assertEqual(user_brief.project.config_source, "default")
        self.assertEqual(user_brief.project.log_path, "different.md")
        self.assertEqual(len(user_brief.log.entries), 1)
        self.assertIn(("project", "missing"), {(o.section, o.reason) for o in user_brief.omissions})


if __name__ == "__main__":
    unittest.main()
