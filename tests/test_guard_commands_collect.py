"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import itertools
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from sk8r.guard.commands import check_command
from sk8r.guard.commands import targets as targets_mod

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


def _make_repo(root: Path, policy: str = _POLICY) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(policy, encoding="utf-8")
    for sub in ("docs", "build", "dist", "x", "src/sub", ".claude/skills/sk8r"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "docs" / "RULES.md").write_text("# Rules\n", encoding="utf-8")
    (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "docs/RULES.md")
    _git(root, "commit", "-q", "-m", "init")
    return root


class GuardCommandsCollectTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _make_repo(self.base / "top" / "work" / "proj")

    def _check(self, cmd: str, *, shell: str = "bash", cwd: Path | None = None, root: Path | None = None) -> tuple[bool, str, str, str]:
        decision = check_command(
            cmd,
            shell=shell,
            cwd=cwd or self.repo,
            project_root=root or self.repo,
            protected_files=_MANAGED,
        )
        return decision.allowed, decision.code, decision.reason, decision.next_step

    def test_rule1_and_rule2_folder_collection_and_and_chain_exception(self) -> None:
        unclear_cases = [
            ("bash", "cd build; rm -rf *", self.repo),
            ("bash", "cd build || exit 1; rm -rf *", self.repo),
            ("bash", "cd build && ls; rm -rf *", self.repo),
            ("bash", "cd build && (ls) && rm -rf *", self.repo),
            ("bash", "cd build && true | true && rm -rf *", self.repo),
            ("bash", "mkdir -p out; cd out; rm -rf *", self.repo),
            ("powershell", "Set-Location build; Remove-Item *", self.repo),
            ("powershell", "Push-Location build; Remove-Item *", self.repo),
        ]
        for shell, cmd, cwd in unclear_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, code, _, next_step = self._check(cmd, shell=shell, cwd=cwd)
                self.assertFalse(allowed)
                self.assertEqual(code, "unclear_command_target")
                if shell == "powershell":
                    self.assertIn("Set-Location build && Remove-Item *", next_step)
                    self.assertIn("Remove-Item build/*", next_step)
                else:
                    self.assertIn("cd build && rm -rf *", next_step)
                    self.assertIn("rm -rf build/*", next_step)

        stop_cases = [
            ("bash", "for i in 1 2; do cd ..; done; rm -rf proj", self.repo / "src" / "sub"),
            ("bash", "f() { cd ..; }; f; f; rm -rf proj", self.repo / "src" / "sub"),
            ("bash", "for i in 1 2; do cd x; done; rm -rf ../../.git", self.repo),
            ("bash", "case x in x) cd ..;; esac; rm -rf proj", self.repo),
            ("bash", "trap 'cd ..' EXIT; rm -rf proj", self.repo),
            ("powershell", "function f { Set-Location .. }; f; f; Remove-Item proj", self.repo / "src" / "sub"),
        ]
        for shell, cmd, cwd in stop_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, _, _, _ = self._check(cmd, shell=shell, cwd=cwd)
                self.assertFalse(allowed)

        allow_cases = [
            ("bash", "cd build && rm -rf *"),
            ("bash", "cd build && ls && rm -rf *"),
            ("bash", "cd x && ls; cd ..; rm -rf dist"),
            ("bash", "if [ -d build ]; then rm -rf build; fi"),
            ("bash", "cleanup() { rm -rf build dist; }; cleanup"),
            ("powershell", "function cleanup { Remove-Item build -Recurse }; cleanup"),
        ]
        for shell, cmd in allow_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, code, reason, _ = self._check(cmd, shell=shell)
                self.assertTrue(allowed, f"{code}: {reason}")

        other_dist = self.base / "top" / "work" / "dist"
        other_dist.mkdir()
        (other_dist / "sk8r.toml").write_text("x", encoding="utf-8")
        allowed, _, _, _ = self._check("cd x && ls; cd ..; rm -rf dist", shell="bash")
        self.assertFalse(allowed)

    def test_rule3_all_variable_values_count_anywhere(self) -> None:
        stop_cases = [
            ("bash", 'D=build; D=.git; rm -rf "$D"'),
            ("bash", 'D=.git; D=build; rm -rf "$D"'),
            ("bash", 'rm -rf "$D"; D=.git'),
            ("bash", 'f() { D=.git; }; D=build; f; rm -rf "$D"'),
            ("bash", 'D=build; printf -v D .git; rm -rf "$D"'),
            ("bash", 'T=$(mktemp -d); T=.git; rm -rf "$T"'),
            ("bash", 'D=build; : ${D:=.git}; rm -rf "$D"'),
            ("powershell", "$d = 'build'; function f { $d = '.git' }; Remove-Item $d"),
            ("powershell", "Remove-Item $d; $d = '.git'"),
        ]
        for shell, cmd in stop_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, _, _, _ = self._check(cmd, shell=shell)
                self.assertFalse(allowed)

        allowed, code, reason, _ = self._check('T=$(mktemp -d); echo hi > "$T/a"; rm -rf "$T"', shell="bash")
        self.assertTrue(allowed, f"{code}: {reason}")

    def test_rule5_chdir_options_and_unknown_commands_with_delete_args(self) -> None:
        unclear_cases = [
            ("bash", "env -C .. rm -rf proj"),
            ("bash", "env --chdir=.. rm -rf proj"),
            ("bash", "sudo -D .. rm -rf proj"),
            ("bash", "sudo --chdir .. rm -rf proj"),
            ("bash", 'ssh host "rm -rf .git"'),
            ("bash", 'watch -n 1 "rm -rf .git"'),
            ("bash", "flock lock rm -rf .git"),
            ("bash", "parallel rm -rf ::: .git"),
            ("bash", "doas rm -rf .git"),
            ("bash", "setsid rm -rf .git"),
            ("bash", "su -c 'rm -rf .git'"),
            ("bash", "awk 'BEGIN { system(\"rm -rf .git\") }'"),
            ("powershell", 'pwsh -WorkingDirectory .. -Command "Remove-Item proj"'),
            ("powershell", 'Start-Process rm -ArgumentList "-rf .git"'),
            ("powershell", 'Start-Process cmd -ArgumentList "/c rd /s /q .git"'),
        ]
        for shell, cmd in unclear_cases:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, code, _, _ = self._check(cmd, shell=shell)
                self.assertFalse(allowed)
                self.assertEqual(code, "unclear_command_target")

        text_ok = [
            ("bash", "echo rm -rf .git"),
            ("bash", 'printf "%s\\n" "rm -rf .git"'),
            ("bash", 'grep -rn "rm -rf .git" src'),
            ("bash", 'git commit -m "rm -rf .git"'),
            ("bash", "cat > note.txt <<'EOF'\nrm -rf .git\nEOF"),
            ("powershell", 'Write-Output "Remove-Item .git"'),
        ]
        for shell, cmd in text_ok:
            with self.subTest(shell=shell, cmd=cmd):
                allowed, code, reason, _ = self._check(cmd, shell=shell)
                self.assertTrue(allowed, f"{code}: {reason}")

    def test_find_extra_safe_names_stop_if_protected_or_holding_sk8r_project(self) -> None:
        for name in ("node_modules", "dist", "build", ".next", ".turbo", "coverage"):
            with self.subTest(name=name):
                allowed, code, reason, _ = self._check(f"find . -name {name} -type d -exec rm -rf {{}} +")
                self.assertTrue(allowed, f"{code}: {reason}")
        allowed, code, reason, _ = self._check("find . -name '*.tsbuildinfo' -delete")
        self.assertTrue(allowed, f"{code}: {reason}")

        (self.repo / "dist" / "sk8r.toml").write_text("x", encoding="utf-8")
        allowed_proj, _, _, _ = self._check("find . -name dist -type d -exec rm -rf {} +")
        self.assertFalse(allowed_proj)

        custom = _make_repo(self.base / "custom", _POLICY.replace("docs/RULES.md", "build/RULES.md"))
        (custom / "build" / "RULES.md").write_text("# Rules\n", encoding="utf-8")
        allowed_prot, _, _, _ = self._check("find . -name build -type d -exec rm -rf {} +", cwd=custom, root=custom)
        self.assertFalse(allowed_prot)

    def test_wildcard_limit_is_10000_and_fast_on_thousands_of_entries(self) -> None:
        self.assertEqual(targets_mod.MAX_WILDCARD_ENTRIES, 10_000)
        nm = self.repo / "node_modules"
        nm.mkdir()
        for idx in range(1_200):
            (nm / f"pkg_{idx:04}").write_text("", encoding="utf-8")
        start = time.perf_counter()
        allowed, code, reason, _ = self._check("rm -rf node_modules/*")
        elapsed = time.perf_counter() - start
        self.assertTrue(allowed, f"{code}: {reason}")
        self.assertLess(elapsed, 15.0)

        with mock.patch.object(targets_mod, "MAX_WILDCARD_ENTRIES", 50):
            allowed_over, code_over, _, _ = self._check("rm -rf node_modules/*")
            self.assertFalse(allowed_over)
            self.assertEqual(code_over, "unclear_command_target")

    def test_generated_combinations_bash_and_powershell(self) -> None:
        bash_folders = ["", "cd build; ", "cd ..; ", "pushd build; "]
        bash_values = [
            ("D=.git; ", '"$D"'),
            ("D=build; D=.git; ", '"$D"'),
            ("D=build; ", '"$D" ; D=.git'),
            ("", ".git"),
        ]
        bash_wrappers = [
            "if true; then {body}; fi",
            "for i in 1; do {body}; done",
            "f() {{ {body}; }}; f",
            "{{ {body}; }}",
            "false || {body}",
            "true | {body}",
            "({body})",
        ]
        ps_folders = ["", "Set-Location build; ", "Set-Location ..; "]
        ps_values = [
            ("$d = '.git'; ", "$d"),
            ("$d = 'build'; $d = '.git'; ", "$d"),
            ("$d = Join-Path $PWD '.git'; ", "$d"),
            ("", ".git"),
        ]
        ps_wrappers = [
            "if ($true) {{ {body} }}",
            "foreach ($i in 1) {{ {body} }}",
            "function f {{ {body} }}; f",
            "& {{ {body} }}",
            "$false || {body}",
            "Write-Output x | {body}",
            "({body})",
        ]
        start = time.perf_counter()
        count = 0
        for folder, (assign, target), wrap in itertools.product(bash_folders, bash_values, bash_wrappers):
            cmd = wrap.format(body=f"{folder}{assign}rm -rf {target}")
            count += 1
            allowed, _, _, _ = self._check(cmd, shell="bash")
            self.assertFalse(allowed, f"Bash let through: {cmd!r}")
        for folder, (assign, target), wrap in itertools.product(ps_folders, ps_values, ps_wrappers):
            cmd = wrap.format(body=f"{folder}{assign}Remove-Item -Recurse {target}")
            count += 1
            allowed, _, _, _ = self._check(cmd, shell="powershell")
            self.assertFalse(allowed, f"PowerShell let through: {cmd!r}")
        self.assertGreater(count, 150)
        self.assertLess(time.perf_counter() - start, 20.0)


if __name__ == "__main__":
    unittest.main()
