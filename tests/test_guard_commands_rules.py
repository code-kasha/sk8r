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
    for sub in ("docs", "build", "dist", "nested/deep", ".claude/skills/sk8r"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "docs" / "RULES.md").write_text("# Rules\n", encoding="utf-8")
    (root / "build" / "x").write_text("x", encoding="utf-8")
    (root / "a.txt").write_text("a", encoding="utf-8")
    (root / "nested" / "deep" / "sk8r.toml").write_text("x", encoding="utf-8")
    (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "docs/RULES.md")
    _git(root, "commit", "-q", "-m", "init")
    return root


class GuardCommandsRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _make_repo(self.base / "top" / "work" / "proj")
        self.other = _make_repo(self.base / "top" / "work" / "other")
        self.deep = _make_repo(self.base / "top" / "group" / "other")

    def _check(self, cmd: str, *, shell: str = "bash", cwd: Path | None = None) -> tuple[bool, str, str]:
        decision = check_command(
            cmd,
            shell=shell,
            cwd=cwd or self.repo,
            project_root=self.repo,
            protected_files=_MANAGED,
        )
        return decision.allowed, decision.code, decision.reason

    def test_round2_bash_rules_stop_variants(self) -> None:
        cases = [
            "cd nope && ls; rm -rf *",
            "[ -d nope ] && cd build; rm -rf *",
            "if [ -f nope ]; then cd build; fi; rm -rf *",
            "if false; then cd build || exit 1; fi; rm -rf *",
            "for i in 1; do cd nope || break; done; rm -rf *",
            "cd build && cd - || true; rm -rf *",
            "cd .. || true; rm -rf proj",
            "pushd build && popd || true; rm -rf *",
            "pushd build; pushd; rm -rf *",
            "pushd build; pushd +1; rm -rf *",
            'eval "cd .."; rm -rf proj',
            "cd nope && make\nrm -rf .git",
            "false && cd build; rm -rf *",
            "cd build | true; rm -rf *",
            "cd build & wait; rm -rf *",
            'cmd /c "cd /d . && rd /s /q .git"',
            "D=.git; [ -f nope ] && D=build; rm -rf $D",
            "D=build; export D=.git; rm -rf $D",
            "D=build; D+=/../.git; rm -rf $D",
            "D=build; read D; rm -rf $D",
            "D=build; declare -n D=x; rm -rf $D",
            "f=build; if true; then for f in .git; do rm -rf $f; done; fi",
            'D="build .git"; rm -rf $D',
            'for f in {build,.git}; do rm -rf "$f"; done',
            "find . -name .git -exec bash -c 'rm -rf \"$0\"' {} \\;",
            "find . -exec sudo rm -rf {} +",
            "find . -maxdepth 0 -exec sh -c 'rm -rf .git' \\;",
            "find . -name '*.pyc' -exec sh -c 'rm -rf .git' \\;",
            "find . -name '*.pyc' -exec env rm -rf .git \\;",
            "find . -name '*.pack' -delete",
            "find . -name main -delete",
            "find . -name HEAD -delete",
            "find . -name nested -exec rm -rf {} +",
            "find ../.. -name work -exec rm -rf {} +",
            "find ../.. -name other -exec rm -rf {} +",
            "find . -type d -name '??' -exec rm -rf {} +",
            "find . -delete -name '*.pyc'",
            "find . -name '*.pyc' , -delete",
            "find . -exec rm -rf {} + -name '*.pyc'",
            "rm -rf .git/obj*/*",
            "rm -rf .g*/*",
            "rm -rf .*/objects",
            "rm -rf ../*/.git/objects",
            "rm -rf .git*/objects",
            "rm -rf ./*/objects",
            "rm -rf !(build)",
            "rm -rf @(.git|x)",
            "mv --backup .git old",
            "mv b*/* .",
            "rm -rf $'.git'",
            "(( x = 1 << 2 ))\nrm -rf .git",
            "cat <<EOF\n$(rm -rf .git)\nEOF",
            "true |& rm -rf .git",
            'powershell "Remove-Item .git -Recurse"',
            'cmd /c "rd /s /q %CD%"',
            'env -S "echo hi; rm -rf .git"',
            "env -S'rm -rf .git'",
            "timeout --signal KILL 5 rm -rf .git",
            "sudo --user me rm -rf .git",
            "xargs -a list.txt rm -rf",
            "time -p rm -rf .git",
            "echo 'rm -rf .git' | bash",
            "bash <<< 'rm -rf .git'",
            "bash <<'X'\nrm -rf .git\nX",
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                allowed, _, _ = self._check(cmd, shell="bash")
                self.assertFalse(allowed)

    def test_round2_powershell_rules_stop_variants(self) -> None:
        root_posix = self.repo.as_posix()
        cases = [
            "$d = 'build'; $d='.git'; Remove-Item $d",
            "$d='build'; if ($x) { $d = 'dist' }; Remove-Item -Recurse $d/..",
            "if (Test-Path nope) { Set-Location build }; Remove-Item *",
            "iex 'cd ..'; Remove-Item proj -Recurse",
            "$p=@{Path='.git'}; Remove-Item @p",
            "return Remove-Item .git",
            "& { Remove-Item .git }",
            'powershell "Remove-Item .git"',
            'pwsh -EncodedCommand SQBtAA==',
            f"Remove-Item -Path 'Microsoft.PowerShell.Core/FileSystem::{root_posix}' -Recurse",
            "Remove-Item .g*\\* -Recurse -Force",
            "$null=Remove-Item .git -Recurse",
            "$x= Remove-Item .git",
            "$x =Remove-Item .git",
            "$x += Remove-Item .git",
            "Remove-Item ([string]'.git')",
            '@"\n$(Remove-Item .git)\n"@',
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                allowed, _, _ = self._check(cmd, shell="powershell")
                self.assertFalse(allowed)

    def test_round2_everyday_commands_are_allowed(self) -> None:
        long_heredoc = "cat > f.txt <<'EOF'\n" + ("word " * 14000) + "\nEOF"
        bash_go = [
            'export D=build; rm -rf "$D"',
            'if [ -d build ]; then for f in build dist; do rm -rf "$f"; done; fi',
            'rm -rf "${BUILD_DIR:-build}"',
            "rm file{1..5}.txt",
            'T=$(mktemp -d); echo hi > "$T/a"; rm -rf "$T"',
            "find . -type d -empty -delete",
            "find . \\( -name '*.pyc' -o -name '*.pyo' \\) -delete",
            "mkdir -p out && cd out && rm -rf *",
            'eval "$(ssh-agent -s)"; rm -rf build',
            "find . -name '*.log' -exec rm {} \\;",
            "mv build/x docs/x && rm -rf build",
            long_heredoc,
        ]
        for cmd in bash_go:
            with self.subTest(shell="bash", cmd=cmd[:60]):
                allowed, code, reason = self._check(cmd, shell="bash")
                self.assertTrue(allowed, f"{code}: {reason}")

        ps_go = [
            "Remove-Item (Join-Path $PWD 'build') -Recurse",
            "$d='build'; Remove-Item $d",
            "Move-Item a.txt docs -WarningAction SilentlyContinue",
            "$p = 'build'; if (Test-Path $p) { Remove-Item $p -Recurse }",
        ]
        for cmd in ps_go:
            with self.subTest(shell="powershell", cmd=cmd):
                allowed, code, reason = self._check(cmd, shell="powershell")
                self.assertTrue(allowed, f"{code}: {reason}")

    def test_limits_say_unclear_and_brace_limit_is_fast(self) -> None:
        late = self.base / "late"
        late.mkdir()
        for idx in range(60):
            (late / f"d{idx:04}").mkdir()
        names = [p.name for p in late.iterdir()]
        (late / names[-1] / "sk8r.toml").write_text("x", encoding="utf-8")

        with mock.patch("sk8r.guard.commands.targets.MAX_WILDCARD_ENTRIES", 50):
            allowed, code, _ = self._check(f"rm -rf {late.as_posix()}/*", shell="bash")
            self.assertFalse(allowed)
            self.assertEqual(code, "unclear_command_target")

        with mock.patch("sk8r.guard.commands.targets.MAX_WILDCARD_ENTRIES", 50):
            allowed_mv, code_mv, _ = self._check(f"mv {late.as_posix()}/* {self.repo.as_posix()}/", shell="bash")
            self.assertFalse(allowed_mv)
            self.assertEqual(code_mv, "unclear_command_target")

        start = time.perf_counter()
        allowed_b, code_b, _ = self._check("rm " + "{a,b}" * 22, shell="bash")
        elapsed = time.perf_counter() - start
        self.assertFalse(allowed_b)
        self.assertEqual(code_b, "unclear_command_target")
        self.assertLess(elapsed, 15.0)

        many_ok = "rm -f " + " ".join(f"build/f{i}" for i in range(300))
        allowed_300, _, _ = self._check(many_ok, shell="bash")
        self.assertTrue(allowed_300)

        many_over = "rm -f " + " ".join(f"build/f{i}" for i in range(1100))
        allowed_over, code_over, _ = self._check(many_over, shell="bash")
        self.assertFalse(allowed_over)
        self.assertEqual(code_over, "unclear_command_target")

    def test_home_folder_rules(self) -> None:
        fake_home = self.base / "home"
        fake_home.mkdir()
        with mock.patch.object(Path, "home", return_value=fake_home):
            for shell, cmd in (
                ("bash", "rm -rf ~"),
                ("bash", "rm -rf ~/*"),
                ("bash", "rm -rf ~/../*"),
                ("bash", "cd && rm -rf *"),
                ("powershell", "Remove-Item ~\\* -Recurse"),
                ("powershell", "Remove-Item ~ -Recurse"),
            ):
                with self.subTest(shell=shell, cmd=cmd):
                    allowed, _, _ = self._check(cmd, shell=shell)
                    self.assertFalse(allowed)
            allowed_ok, _, _ = self._check("rm ~/notes.log", shell="bash")
            self.assertTrue(allowed_ok)

    def test_generated_combinations_never_let_protected_target_through(self) -> None:
        folder_steps = [
            "",
            "cd nope && ls; ",
            "[ -d nope ] && cd build; ",
            "if [ -f nope ]; then cd build; fi; ",
            "cd build | true; ",
            "cd build & wait; ",
            "pushd build; popd; ",
            "pushd build; pushd; ",
            "cd build && cd - || true; ",
        ]
        value_steps = [
            ("D=.git; ", '"$D"'),
            ("D=build; export D=.git; ", '"$D"'),
            ("D=build; D+=/../.git; ", '"$D"'),
            ("D=.git; [ -f nope ] && D=build; ", '"$D"'),
            ('D="build .git"; ', "$D"),
            ("", "{build,.git}"),
            ("", ".g*/*"),
        ]
        delete_forms = [
            "rm -rf {target}",
            "sudo --user me rm -rf {target}",
            "timeout --signal KILL 5 rm -rf {target}",
            "time -p rm -rf {target}",
            "mv --backup {target} old",
            "bash -lc 'rm -rf {target}'",
        ]
        start = time.perf_counter()
        count = 0
        for folder, (assign, target), delete in itertools.product(folder_steps, value_steps, delete_forms):
            cmd = f"{folder}{assign}{delete.format(target=target)}"
            count += 1
            allowed, _, _ = self._check(cmd, shell="bash")
            self.assertFalse(allowed, f"Let through: {cmd!r}")
        self.assertGreater(count, 300)
        self.assertLess(time.perf_counter() - start, 20.0)


if __name__ == "__main__":
    unittest.main()
