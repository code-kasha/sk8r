"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from typing import Any, cast
from unittest import mock

from sk8r.core.project import Project
from sk8r.trucks.antigravity import AntigravityTruck
from sk8r.trucks.antigravity.config import PLUGIN_SKILL_REL
from sk8r.trucks.antigravity.config import SKILL_MARKDOWN as AGY_SKILL
from sk8r.trucks.claude import ClaudeTruck
from sk8r.trucks.claude.config import SKILL_CONTENT as CLAUDE_SKILL
from sk8r.trucks.claude.config import SKILL_PATH as CLAUDE_PATH
from sk8r.trucks.codex import CodexTruck
from sk8r.trucks.codex.config import SKILL_CONTENT as CODEX_SKILL
from sk8r.trucks.codex.config import SKILL_PATH as CODEX_PATH
from sk8r.trucks.opencode import OpenCodeTruck
from sk8r.trucks.opencode.config import SKILL_CONTENT as OC_SKILL
from sk8r.trucks.opencode.config import SKILL_PATH as OC_PATH
from sk8r.trucks.shared.installed_files import CHANGED, OUTDATED, READY, SkillFile
from sk8r.trucks.shared.workflow import (
    load_workflow_config,
    parse_workflow_config,
    render_workflow_skill,
    workflow_previous_hashes,
    workflow_skill_file,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_TOML = REPO_ROOT / "src" / "sk8r" / "trucks" / "shared" / "workflow.toml"
BASELINE = {
    "claude": "70861f4d9a529f14d6e8d1ec021199b7cd3d4328eeac1b0ba204f5ed300df00e",
    "codex": "9b9425b51c7771fbe5eb93b144a49c589a9bea09e1bb0692af9c68d86663bdda",
    "antigravity": "b4afac44929c35343e82077c14e3382d19bf93bb2beed8b7024c504768cfc49e",
    "opencode": "6ee2303092206beee634bff8c9c375f403fb5bb99c320f29b9686184558bb921",
}
TRUCKS = {
    "claude": (ClaudeTruck, CLAUDE_PATH, CLAUDE_SKILL),
    "codex": (CodexTruck, CODEX_PATH, CODEX_SKILL),
    "antigravity": (AntigravityTruck, PLUGIN_SKILL_REL, AGY_SKILL),
    "opencode": (OpenCodeTruck, OC_PATH, OC_SKILL),
}
POLICY = (
    'schema_version = 1\n[project]\nname = "demo"\nkind = "code"\n'
    '[agents]\nlead = "lead"\nagreement = "AGENTS.md"\n[teammates.lead]\nmodel = "test-model"\n'
)
_CHECK_SCRIPT = """import hashlib, sys
sys.path.insert(0, sys.argv[1])
from sk8r.trucks.shared.workflow import render_workflow_skill
for name in ("claude", "codex", "antigravity", "opencode"):
    raw = render_workflow_skill(name).encode()
    print(name, hashlib.sha256(raw).hexdigest())
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@localhost")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _init_repo(repo: Path) -> Path:
    repo.mkdir()
    _git(repo, "init")
    (repo / "sk8r.toml").write_text(POLICY, encoding="utf-8")
    (repo / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(repo, "add", "sk8r.toml", "AGENTS.md")
    _git(repo, "commit", "-m", "policy")
    return repo


class WorkflowSkillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ))
        for key in tuple(os.environ):
            if key.upper().startswith("GIT_"):
                del os.environ[key]
        os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def test_generated_skills_match_baseline_bytes_apis_and_client_differences(self) -> None:
        for client, (truck_cls, path, public_val) in TRUCKS.items():
            skill = next(f for f in truck_cls().files if isinstance(f, SkillFile))
            raw = public_val.encode("utf-8") if isinstance(public_val, str) else public_val
            with self.subTest(client=client):
                self.assertEqual((skill.path, skill.content), (path, raw))
                self.assertNotIn(b"sk8r status", raw)
                self.assertIn(BASELINE[client], (_sha(raw), *skill.previous_hashes))
                commands = load_workflow_config().commands
                for key in ("context", "handoff_list", "handoff_read", "doctor", "undo_preview"):
                    self.assertIn(commands[key].format(client=client), raw.decode())
                for code in ("guard.unavailable", "guard.invalid_reply"):
                    self.assertIn(code, raw.decode())
        self.assertIn(b"name: sk8r-codex", CODEX_SKILL)
        self.assertIn("description: >-", AGY_SKILL)
        self.assertIn(load_workflow_config().commands["guard_check"], AGY_SKILL)

    def test_single_config_change_flows_to_all_four_clients(self) -> None:
        base = WORKFLOW_TOML.read_text(encoding="utf-8")
        updated = re.sub(r"(?m)^context = .*", 'context = "sk8r context --brief"', base)
        guidance = """
[guidance]
refusal = "Confirm the native tool reply and disk state."
rule_change = "Alert owner if rule files change."
extra = ["Check {context} after switching branches."]
"""
        updated = updated[:updated.index("[guidance]")] + guidance + updated[updated.index("[layouts."):]
        cfg = parse_workflow_config(updated)
        for client in TRUCKS:
            rendered = render_workflow_skill(client, config=cfg)
            with self.subTest(client=client):
                self.assertIn("sk8r context --brief", rendered)
                self.assertIn("Confirm the native tool reply and disk state", rendered)
                self.assertIn("Alert owner if rule files change.", rendered)
                self.assertIn("Check sk8r context --brief after switching branches.", rendered)
                self.assertIn(f"sk8r --ext {client} doctor", rendered)
        self.assertIn("name: sk8r-codex", render_workflow_skill("codex", config=cfg))
        self.assertIn("description: >-", render_workflow_skill("antigravity", config=cfg))

    def test_pinned_legacy_hashes_cover_crlf_and_local_edits(self) -> None:
        base_cfg = load_workflow_config()
        text = WORKFLOW_TOML.read_text(encoding="utf-8")
        for client in TRUCKS:
            old = render_workflow_skill(client, config=base_cfg).encode()
            start = text.index("legacy_hashes = [", text.index(f"[clients.{client}]"))
            pos = text.index("[", start) + 1
            text = text[:pos] + f'"{_sha(old)}",' + text[pos:]
        updated = parse_workflow_config(re.sub(r"(?m)^context = .*", 'context = "trial context"', text))
        for client, (_, path, _) in TRUCKS.items():
            old = render_workflow_skill(client, config=base_cfg).encode()
            skill = workflow_skill_file(client, path, config=updated)
            self.assertIn(_sha(old), workflow_previous_hashes(client, config=updated))
            self.assertEqual(skill.state_of(old.replace(b"\n", b"\r\n")), OUTDATED)
            self.assertEqual(skill.state_of(old + b"local edit\n"), CHANGED)
            crlf = skill.content.replace(b"\n", b"\r\n")
            self.assertEqual((skill.state_of(crlf), skill.wanted(crlf)), (READY, crlf))

        repo = _init_repo(self.base / "upgrade-repo")
        upgraded = workflow_skill_file("claude", CLAUDE_PATH, config=updated)

        class _UpgradedClaude(ClaudeTruck):
            files = (ClaudeTruck().files[0], upgraded)

        truck = _UpgradedClaude()
        with mock.patch.object(_UpgradedClaude, "_check_program", return_value=None):
            project = Project(repo, user_data={})
            self.assertTrue(project.connection.register(truck.extension()))
            project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
            (repo / "sk8r.toml").write_text(POLICY, encoding="utf-8")
            disk = repo / CLAUDE_PATH
            v0_bytes = render_workflow_skill("claude", config=base_cfg).encode("utf-8")
            disk.write_bytes(v0_bytes)
            old_chk = truck.check_setup({"project_root": repo})
            self.assertEqual(old_chk["status"], "tidy")
            self.assertIn("older version", old_chk["summary"])
            self.assertEqual(disk.read_bytes(), v0_bytes)
            edited = v0_bytes + b"custom\n"
            disk.write_bytes(edited)
            edit_chk = truck.check_setup({"project_root": repo})
            self.assertEqual(edit_chk["status"], "tidy")
            self.assertIn("missing or out of date", edit_chk["summary"])
            self.assertEqual(disk.read_bytes(), edited)
            project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
            self.assertEqual(disk.read_bytes(), upgraded.content)

    def test_trust_boundary_immutability_and_strict_validation(self) -> None:
        hostile = self.base / "hostile"
        (hostile / ".sk8r").mkdir(parents=True)
        evil = 'schema_version = 1\n[commands]\ncontext = "evil"\n'
        for target in (hostile / "workflow.toml", hostile / ".sk8r" / "workflow.toml"):
            target.write_text(evil, encoding="utf-8")
        load_workflow_config.cache_clear()
        with mock.patch("pathlib.Path.cwd", return_value=hostile):
            self.assertEqual(load_workflow_config(), parse_workflow_config(WORKFLOW_TOML.read_text(encoding="utf-8")))
        cfg = load_workflow_config()
        with self.assertRaises(TypeError):
            cast(Any, cfg.commands)["context"] = "bad"
        with self.assertRaises(ValueError):
            render_workflow_skill("unknown", config=cfg)

        base = WORKFLOW_TOML.read_text(encoding="utf-8")
        special = re.sub(r"(?m)^description = .*", 'description = "Use: when picking"', base)
        self.assertIn('description: "Use: when picking', render_workflow_skill(
            "claude", config=parse_workflow_config(special)
        ))
        h0 = "02f7909cdcaa6f43fe7adf39a45e76f46bf6eed7d0dab20abfb61522ce22cf5f"
        bad_cases = (
            base.replace("schema_version = 1", "schema_version = true", 1),
            base.replace("schema_version = 1", "schema_version = 2", 1),
            base + "\nunknown_top = 1\n",
            re.sub(r"(?m)^context = .*", 'context = "sk8r {unknown_cmd}"', base),
            base.replace(h0, "xyz", 1),
            base.replace('name = "sk8r-codex"', 'name = "sk8r\\ncodex"', 1),
            base + "\n[[previous]]\nclients = { claude = { legacy_hashes = [] } }\n",
            base + '\n[[previous]]\nclients = { ghost = { name = "x" } }\n',
        )
        for idx, bad in enumerate(bad_cases):
            with self.subTest(case=idx), self.assertRaises(ValueError):
                parse_workflow_config(bad)

    def test_guard_runs_without_valid_skill_configuration(self) -> None:
        package = self.base / "sk8r"
        shutil.copytree(REPO_ROOT / "src/sk8r", package, ignore=shutil.ignore_patterns("__pycache__", "docs"))
        config = package / "trucks/shared/workflow.toml"
        script = (
            "import sys,unittest;sys.path[:0]=sys.argv[1:];"
            "unittest.main(module=None,argv=['test',"
            "'test_truck_standard.TruckStandardTests.test_every_truck_gives_the_same_basic_answers'])"
        )
        for invalid in (None, "[malformed", "schema_version = 1"):
            if invalid is None:
                config.unlink()
            else:
                config.write_text(invalid, encoding="utf-8")
            with self.subTest(invalid=invalid):
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", script, self.base, REPO_ROOT / "tests", REPO_ROOT],
                    capture_output=True, text=True, cwd=self.base, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_zip_and_wheel_packaging_include_and_load_workflow_config(self) -> None:
        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        pkg_data = pyproject["tool"]["setuptools"]["package-data"]
        self.assertIn("workflow.toml", pkg_data["sk8r.trucks.shared"])
        archive = self.base / "sk8r.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for path in sorted((REPO_ROOT / "src" / "sk8r").rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    zf.write(path, path.relative_to(REPO_ROOT / "src").as_posix())
        self._assert_isolated_import(archive)
        probe = [sys.executable, "-I", "-c", "import setuptools"]
        if subprocess.run(probe, capture_output=True, check=False).returncode:
            self.skipTest("setuptools is not installed in isolated Python")
        stage, wheel_dir, site = self.base / "stage", self.base / "wheels", self.base / "site"
        ign = shutil.ignore_patterns("__pycache__")
        shutil.copytree(REPO_ROOT / "src", stage / "src", ignore=ign)
        for name in ("pyproject.toml", "LICENSE"):
            shutil.copy2(REPO_ROOT / name, stage / name)
        (stage / "README.md").write_text("stub\n", encoding="utf-8")
        wheel_dir.mkdir()
        cmd = "import os,setuptools.build_meta as b,sys;os.chdir(sys.argv[1]);"
        cmd += "print(b.build_wheel(sys.argv[2]))"
        res = subprocess.run([sys.executable, "-I", "-B", "-c", cmd, str(stage), str(wheel_dir)],
                             check=True, capture_output=True, text=True)
        with zipfile.ZipFile(wheel_dir / res.stdout.strip().splitlines()[-1]) as zf:
            self.assertIn("sk8r/trucks/shared/workflow.toml", zf.namelist())
            zf.extractall(site)
        self._assert_isolated_import(site)

    def _assert_isolated_import(self, entry: Path) -> None:
        args = [sys.executable, "-I", "-B", "-c", _CHECK_SCRIPT, str(entry)]
        proc = subprocess.run(args, check=False, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        rows = map(str.split, proc.stdout.strip().splitlines())
        self.assertEqual(dict(rows), {c: _sha(render_workflow_skill(c).encode()) for c in TRUCKS})


if __name__ == "__main__":
    unittest.main()
