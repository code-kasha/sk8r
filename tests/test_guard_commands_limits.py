"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from sk8r.guard.commands import (
    check_command,
    evaluate,
    expand,
    handlers,
    nested,
    targets,
    tokens,
)

_MANAGED = (".claude/settings.json", ".claude/settings.local.json", ".claude/skills/sk8r/SKILL.md")
_POLICY = """schema_version = 1
[agents]
lead = "lead-model"
agreement = "docs/RULES.md"
[teammates.lead-model]
model = "lead-model"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _make_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    for sub in ("docs", "build", "dist", ".claude/skills/sk8r"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "docs" / "RULES.md").write_text("# Rules\n", encoding="utf-8")
    (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "docs/RULES.md")
    _git(root, "commit", "-q", "-m", "init")
    return root


class GuardCommandsLimitsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _make_repo(self.base / "work" / "proj")

    def _check(self, cmd: str, *, shell: str = "bash", cwd: Path | None = None) -> tuple[bool, str, str]:
        decision = check_command(
            cmd,
            shell=shell,
            cwd=cwd or self.repo,
            project_root=self.repo,
            protected_files=_MANAGED,
        )
        return decision.allowed, decision.code, decision.next_step

    def test_pwd_variables_and_powershell_join_path_assignment(self) -> None:
        allow_cases = [
            ("bash", 'D="$PWD/build"; rm -rf "$D"'),
            ("powershell", "$d = Join-Path $PWD 'dist'; Remove-Item $d -Recurse"),
            ("powershell", "$d = (Join-Path $PWD 'dist'); Remove-Item $d -Recurse"),
            ("powershell", "$d = Join-Path -Path $PWD -ChildPath 'dist'; Remove-Item $d -Recurse"),
        ]
        for shell, cmd in allow_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, code, _ = self._check(cmd, shell=shell)
                self.assertTrue(allowed, f"{code}: {cmd}")

        stop_cases = [
            ("bash", 'D="$PWD/sk8r.toml"; rm -rf "$D"'),
            ("bash", 'D="$PWD/sk8r.toml"; cd build && rm -rf "$D"'),
            ("bash", 'cd ..; D="$PWD/proj"; rm -rf "$D"'),
            ("bash", 'A=$B; B=$A; rm -rf "$A"'),
            ("bash", 'A=$B; B=$C; C=$D; D=$E; E=$F; F=.git; rm -rf "$A"'),
            ("powershell", "$d = Join-Path $PWD '.git'; Remove-Item $d -Recurse"),
            ("powershell", "$d = Join-Path $PWD 'sk8r.toml'; Remove-Item $d"),
            ("powershell", "$d = Join-Path $PWD 'dist'; $d = '.git'; Remove-Item $d -Recurse"),
            ("powershell", "$d = Join-Path $PWD 'sk8r.toml'; Set-Location build && Remove-Item $d"),
            ("powershell", "Set-Location ..; $d = Join-Path $PWD 'proj'; Remove-Item $d -Recurse"),
            ("powershell", "Set-Location build; $d = Join-Path $PWD '..'; Remove-Item $d -Recurse"),
            ("powershell", '$d = "$PWD/sk8r.toml"; Set-Location build && Remove-Item $d'),
        ]
        for shell, cmd in stop_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, _, _ = self._check(cmd, shell=shell)
                self.assertFalse(allowed, f"Let through: {cmd}")

    def test_uncertain_folder_guidance_for_bash_and_powershell(self) -> None:
        bash_cases = [
            "cd build; rm -rf *",
            "cd build; mv a.txt sk8r.toml",
            'cd "$UNKNOWN" && rm -rf build',
        ]
        for cmd in bash_cases:
            with self.subTest(shell="bash", cmd=cmd):
                allowed, code, step = self._check(cmd, shell="bash")
                self.assertFalse(allowed)
                self.assertEqual(code, "unclear_command_target")
                self.assertIn("cd build && rm -rf *", step)
                self.assertIn("rm -rf build/*", step)

        ps_cases = [
            "Set-Location build; Remove-Item *",
            "Set-Location build; Move-Item a.txt sk8r.toml",
            "Set-Location build; Rename-Item a.txt sk8r.toml",
            "Set-Location $unknown; Remove-Item *",
        ]
        for cmd in ps_cases:
            with self.subTest(shell="powershell", cmd=cmd):
                allowed, code, step = self._check(cmd, shell="powershell")
                self.assertFalse(allowed)
                self.assertEqual(code, "unclear_command_target")
                self.assertIn("Set-Location build && Remove-Item *", step)
                self.assertIn("Remove-Item build/*", step)

    def test_every_guard_limit_fails_closed(self) -> None:
        self.assertEqual(evaluate.MAX_COMMAND_CHARS, 1_000_000)
        self.assertEqual(tokens.MAX_TOKENS, 4_000)
        self.assertEqual(tokens.MAX_TOKEN_CHARS, 16_384)
        self.assertEqual(expand.MAX_EXPANSIONS, 64)
        self.assertEqual(handlers.MAX_TARGET_CHECKS, 1_000)
        self.assertEqual(handlers.MAX_CWDS, 16)
        self.assertEqual(targets.MAX_WILDCARD_ENTRIES, 10_000)

        var_blowup = "; ".join(f"D=build/f{i}" for i in range(expand.MAX_EXPANSIONS + 2)) + '; rm -rf "$D"'
        many_cwds = "; ".join(f"cd {(self.repo / f'd{i}').as_posix()}" for i in range(handlers.MAX_CWDS + 1))
        limit_cases = [
            ("max_command_chars", "rm -rf " + "a" * (evaluate.MAX_COMMAND_CHARS + 1)),
            ("max_tokens", "rm -f " + " ".join("build/a" for _ in range(tokens.MAX_TOKENS + 5))),
            ("max_token_chars", "rm -rf " + "a" * (tokens.MAX_TOKEN_CHARS + 5)),
            ("max_brace_expansions", "rm -f " + "{a,b}" * 7),
            ("max_var_expansions", var_blowup),
            ("max_target_checks", "rm -f " + " ".join(f"build/f{i}" for i in range(handlers.MAX_TARGET_CHECKS + 5))),
            ("max_cwds", f"{many_cwds}; rm -rf build"),
            ("max_nested_depth", 'eval "eval \\"eval \\\\\\"eval \\\\\\\\\\\\\\"eval rm\\\\\\\\\\\\\\"\\\\\\"\\""'),
        ]
        for label, cmd in limit_cases:
            with self.subTest(limit=label):
                start = time.perf_counter()
                allowed, code, _ = self._check(cmd, shell="bash")
                self.assertFalse(allowed, f"Limit {label} allowed command")
                self.assertEqual(code, "unclear_command_target")
                self.assertLess(time.perf_counter() - start, 15.0)

        scan_dir = self.repo / "build" / "tree"
        for i in range(25):
            (scan_dir / f"sub{i}").mkdir(parents=True, exist_ok=True)
        with mock.patch.object(nested, "MAX_NESTED_ENTRIES", 10):
            allowed, _, _ = self._check("find . -name '__pycache__' -delete", shell="bash")
            self.assertFalse(allowed)

    def test_thousands_of_entries_folder_fast_and_bounded(self) -> None:
        many = self.repo / "build" / "many"
        many.mkdir(parents=True, exist_ok=True)
        for i in range(2_500):
            (many / f"item_{i:04}.txt").write_text("", encoding="utf-8")

        start = time.perf_counter()
        allowed, code, _ = self._check("rm -rf build/many/*", shell="bash")
        elapsed = time.perf_counter() - start
        self.assertTrue(allowed, code)
        self.assertLess(elapsed, 15.0)

        with mock.patch.object(targets, "MAX_WILDCARD_ENTRIES", 500):
            allowed_over, code_over, _ = self._check("rm -rf build/many/*", shell="bash")
            self.assertFalse(allowed_over)
            self.assertEqual(code_over, "unclear_command_target")


if __name__ == "__main__":
    unittest.main()
