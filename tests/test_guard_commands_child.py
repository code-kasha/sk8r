"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sk8r.guard.commands import check_command

_CHILD = {
    ("bash", False): (
        "d=build; bash -c 'rm -rf \"$d\"/*'",
        "d=build; sh -c 'rm -rf $d/*'",
        "d=build; bash -c 'rm -rf \"${d:-/}\"'",
        "d=build; env d=.git bash -c 'rm -rf \"$d\"'",
        "export d=build; env d=.git bash -c 'rm -rf \"$d\"'",
        "export d=build; env -u d bash -c 'rm -rf \"$d\"/*'",
        "export d=build; env --unset=d bash -c 'rm -rf \"$d\"/*'",
        "export d=build; env -i bash -c 'rm -rf \"$d\"/*'",
        "export d=build; sudo bash -c 'rm -rf \"$d\"/*'",
        "d=.git bash -c 'rm -rf \"$d\"'",
        "cd src && export d=build; bash -c 'rm -rf \"$d\"/*'",
        "cd src && d=build; rm -rf \"$d\"/*",
        "rm -rf \"$d\"/*; d=build",
        "d=build env -i bash -c 'rm -rf \"$d\"/*'",
        "d=build env -u d bash -c 'rm -rf \"$d\"/*'",
        "d=build sudo bash -c 'rm -rf \"$d\"/*'",
        "export d=build; env -ud bash -c 'rm -rf \"$d\"/*'",
        "export d=build; env -vi bash -c 'rm -rf \"$d\"/*'",
        "export d=build; declare +x d; bash -c 'rm -rf \"$d\"/*'",
        "d=build; bash -c 'rm -rf \"$d\"/*'; export d",
        "export d=build; env -iS \"bash -c 'rm -rf \\\"\\$d\\\"/*'\"",
        "export d=build; env -S \"d=.git bash -c 'rm -rf \\\"\\$d\\\"'\"",
        "export d=build; env -u d -S \"bash -c 'rm -rf \\\"\\$d\\\"/*'\"",
        "if a; then d=build; else rm -rf \"$d\"/*; fi",
        "if a; then d=build; fi; rm -rf \"$d\"/*",
        "if a; then d=build; if b; then :; fi else rm -rf \"$d\"/*; fi",
        "if a; then d=build; if b; then :; fi fi; rm -rf \"$d\"/*",
        "d=build && sleep 1 & rm -rf \"$d\"/*",
        "for d in build; do true; done && sleep 1 & rm -rf \"$d\"/*",
        "d=build && if a; then b; fi & rm -rf \"$d\"/*",
        "d=build && (a; b) & rm -rf \"$d\"/*",
        "d=build && { a; b; } & rm -rf \"$d\"/*",
        "a || d=build && rm -rf \"$d\"/* & b",
        "for d in build dist; do set -a; bash -c 'rm -rf \"$d\"/*'; done",
        "a && d=build && set -a && bash -c 'rm -rf \"$d\"/*'",
        "d=build; a && set -o allexport && bash -c 'rm -rf \"$d\"/*'",
        "d=build; if true; then set -a; bash -c 'rm -rf \"$d\"/*'; fi",
        "d=build; set -a; bash -c 'rm -rf \"$d\"/*'",
        "set -a; d=build; set +a; e=tmp; bash -c 'rm -rf \"$e\"/*'",
        "set -o allexport; d=build; set +o allexport; e=tmp; bash -c 'rm -rf \"$e\"/*'",
        "set -- -a; d=build; bash -c 'rm -rf \"$d\"/*'",
        "d=build; f() { a; }; set -a; bash -c 'rm -rf \"$d\"/*'",
        "export d=build e=dist; env -iu d bash -c 'rm -rf \"$e\"/*'",
        "export d=build; sudo -p -E bash -c 'rm -rf \"$d\"/*'",
        "export d=build && sleep 1 & bash -c 'rm -rf \"$d\"/*'",
        "case x in a) d=build;; *) rm -rf \"$d\"/*;; esac",
        "while a; do rm -rf \"$d\"/*; d=build; done",
        "t=\"$d/\"; d=build; rm -rf \"$t\"*",
        "a && d=build || rm -rf \"$d\"/*",
        "d=build; if a; then export d; fi; bash -c 'rm -rf \"$d\"/*'",
        "export d=build; export -n d; bash -c 'rm -rf \"$d\"/*'",
        "export d=build; if a; then export -n d; fi; bash -c 'rm -rf \"$d\"/*'",
        "export d=build; if a; then d=.git; fi; bash -c 'rm -rf \"$d\"'",
        "bash -c 'rm -rf \"$HOME\"'",
        "d=build; pwsh -c 'Remove-Item \"$d/*\" -Recurse'",
        "d=build; find src -exec env d=.git sh -c 'rm -rf \"$d\"' \\;",
    ),
    ("bash", True): (
        "export d=build; bash -c 'rm -rf \"$d\"/*'",
        "d=build; export d; bash -c 'rm -rf \"$d\"/*'",
        "declare -x d=build; bash -c 'rm -rf \"$d\"/*'",
        "set -a; d=build; bash -c 'rm -rf \"$d\"/*'",
        "d=build && export d && bash -c 'rm -rf \"$d\"/*'",
        "cd src && export d=build && bash -c 'rm -rf \"$d\"/*'",
        "cd src && d=build && rm -rf \"$d\"/*",
        "d=build && rm -rf \"$d\"/* && sleep 1 & wait",
        "(d=build && rm -rf \"$d\"/*) & wait",
        "set -a; for d in build dist; do bash -c 'rm -rf \"$d\"/*'; done",
        "set -euo pipefail; set -a; d=build; bash -c 'rm -rf \"$d\"/*'",
        "set -ea; d=build; bash -c 'rm -rf \"$d\"/*'",
        "set -o allexport; d=build; set +o allexport; bash -c 'rm -rf \"$d\"/*'",
        "set -a; (d=build; bash -c 'rm -rf \"$d\"/*')",
        "set -a; f() { a; }; d=build; bash -c 'rm -rf \"$d\"/*'",
        "a && set -a && d=build && bash -c 'rm -rf \"$d\"/*'",
        "export d=build; sudo -u me -E bash -c 'rm -rf \"$d\"/*'",
        "sleep 1 & d=build && rm -rf \"$d\"/*",
        "d=build && make && sleep 1; rm -rf \"$d\"/*",
        "if a; then if b; then :; fi fi; d=build; rm -rf \"$d\"/*",
        "if [ -d build ]; then d=build; rm -rf \"$d\"/*; fi",
        "for d in build dist; do export d; bash -c 'rm -rf \"$d\"/*'; done",
        "export d=build; bash -c 'rm -rf \"$d\"/*'; declare +x d",
        "export d=build; declare +x d; export d; bash -c 'rm -rf \"$d\"/*'",
        "export d=build; env -vS \"bash -c 'rm -rf \\\"\\$d\\\"/*'\"",
        "clean() { local d=build; rm -rf \"$d\"/*; }; clean",
        "sudo d=build bash -c 'rm -rf \"$d\"/*'",
        "set -a; d=build; set +a; bash -c 'rm -rf \"$d\"/*'",
        "if a; then d=src; fi; d=build; rm -rf \"$d\"/*",
        "clean() { rm -rf \"$d\"; }; d=build; clean",
        "trap 'rm -rf \"$d\"' EXIT; d=$(mktemp -d)",
        "sudo true && export d=build && sudo -nE bash -c 'rm -rf \"$d\"/*'",
        "export d=build; sudo --preserve-env=d bash -c 'rm -rf \"$d\"/*'",
        "d=build bash -c 'rm -rf \"$d\"/*'",
        "env d=build bash -c 'rm -rf \"$d\"/*'",
        "export d=build; sudo -E bash -c 'rm -rf \"$d\"/*'",
        "export d=build; bash -c \"sh -c 'rm -rf \\$d/*'\"",
        "d=build; bash -c \"rm -rf $d/*\"",
        "d=build; (rm -rf \"$d\"/*)",
        "bash -c 'd=build; rm -rf \"$d\"/*'",
        "bash -c 'rm -rf \"$PWD/build\"'",
    ),
    ("powershell", False): (
        "$d = 'build'; pwsh -c 'Remove-Item \"$d/*\" -Recurse'",
        "$d = 'build'; bash -c 'rm -rf \"$d\"/*'",
        "$env:d = '.git'; bash -c 'rm -rf \"$d\"'",
        "$env:HOME = '.git'; bash -c 'rm -rf \"$HOME/objects\"'",
        "$env:TEMP = '.git'; bash -c 'rm -rf \"$TEMP/objects\"'",
        "$env:d = '.git'; pwsh -c 'Remove-Item $env:d -Recurse'",
    ),
    ("powershell", True): (
        "$env:d = 'build'; bash -c 'rm -rf \"$d\"/*'",
        "$env:BUILD_DIR = 'build'; bash -c 'rm -rf \"$BUILD_DIR\"/*'",
        "if ($a) { $d = 'build'; Remove-Item \"$d/*\" -Recurse }",
        "$env:d = 'build'; pwsh -c 'Remove-Item \"$env:d/*\" -Recurse'",
        "$d = 'build'; & { Remove-Item \"$d/*\" -Recurse }",
        "$d = 'build'; pwsh -c \"Remove-Item $d/* -Recurse\"",
    ),
}
_MEMBERS = {
    ("powershell", False): (
        "Remove-Item $PWD.Path -Recurse",
        "Remove-Item $pwd.ProviderPath -Recurse",
        "Remove-Item ${PWD}.Path -Recurse",
        "Remove-Item (Join-Path $PWD.Path '.git') -Recurse",
        "$p = $PWD.Path; Remove-Item \"$p\\.git\" -Recurse",
        "$ErrorActionPreference='Stop';$root=$PWD.Path;Remove-Item \"$root\\.git\" -Recurse -Force",
        "$p=${PWD}.Path; Remove-Item $p -Recurse",
        "$p =$PWD.ProviderPath; Remove-Item $p -Recurse",
        "$p=[string]$PWD.Path; Remove-Item $p -Recurse",
        "$p=''+$PWD.Path; Remove-Item $p -Recurse",
        "$d='.git'; $e=$d.ToLower(); Remove-Item $e -Recurse",
        "Remove-Item build,$PWD.Path -Recurse",
        "Remove-Item -Path:$PWD.Path -Recurse",
        "Move-Item $PWD.Path old",
        "Remove-Item (Get-Location).Path -Recurse",
        "Remove-Item (Get-Item .git).FullName -Recurse",
        "$d = '.git'; Remove-Item $d.ToLower() -Recurse",
        "$d = '.GIT'; Remove-Item $d.Trim().ToLower() -Recurse",
        "$d = 'build', '.git'; Remove-Item $d[1] -Recurse",
        "$d = '.git'; Remove-Item $d.'ToLower'() -Recurse",
        "$c = 'ri'; & $c .git -Recurse",
        "$c = 'ri'; if ($a) { & $c .git -Recurse }",
        "$c = 'ri'; & { & $c .git -Recurse }",
        "$c = $x.Command; pwsh -c \"$c .git -Recurse\"",
    ),
    ("powershell", True): (
        "$d = 'build'; Write-Host $d.Length; Remove-Item $d -Recurse",
        "$p = Join-Path $PWD.Path 'build'; Remove-Item $p -Recurse",
        "$p=$PWD.Path; Remove-Item \"$p\\build\" -Recurse",
        "$n='a'; $z=\"$n.zip\"; Remove-Item $z",
        "$d = 'build'; Remove-Item \"$d.log\"",
        "$o.Name = 'x'; Remove-Item build -Recurse",
        "$n = 'a'; Remove-Item $env:TEMP\\$n.zip -Force",
        "foreach ($n in 'a', 'b') { Remove-Item $env:TEMP\\$n.log }",
        "$n = 'a'; Remove-Item .\\$n.log",
        "$d = 'build'; if ($d.StartsWith('b')) { Remove-Item $d -Recurse }",
        "$d = 'build'; if ($PWD.Path.EndsWith('proj')) { Remove-Item $d -Recurse }",
        "$d = 'build'; if (-not $d.Contains('x')) { Remove-Item $d -Recurse }",
        "$n = 'a'; Move-Item build\\x.log $PWD\\$n.log",
    ),
}
_FORMS = {
    ("bash", False): (
        'env --split-string "rm -rf .git"',
        'env -u FOO --split-string "rm -rf .git"',
        'env -iS "rm -rf .git"',
        'env -vS"rm -rf .git"',
        'd=build; if a; then d=.git; fi; env --split-string "rm -rf $d"',
        'bash -o pipefail <(echo "rm -rf .git")',
        'bash +e <(echo "rm -rf .git")',
        'env FOO=1 bash <(echo "rm -rf .git")',
        'bash -c "source /dev/stdin" < <(echo "rm -rf .git")',
        'echo "rm -rf .git" | bash /dev/stdin',
        "exec -a git rm -rf .git",
        "bash -c --rcfile /dev/null 'rm -rf .git'",
        "bash --rcfile /dev/null <(echo 'rm -rf .git')",
        'cmd /c "rm -rf /"',
        'cmd /v:on /c "set d=.git & rd /s /q !d!"',
        "rm -rf $'\\x2egit'",
        "rm -rf $'\\056git'",
        "rm -rf $'\\u002egit'",
    ),
    ("bash", True): (
        'env -i PATH=/bin ls build',
        'env -u FOO rm -rf build',
        'cmd /c "rd /s /q build"',
        "bash -o pipefail -c 'rm -rf build'",
        "rm -rf $'build\\x2ftmp'",
        "source ./env.sh",
    ),
}


class GuardCommandsChildTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "proj"
        for name in (".git", "build", "src"):
            (self.root / name).mkdir(parents=True)
        (self.root / "sk8r.toml").write_text("[agents]\n", encoding="utf-8")

    def _compare(self, table: dict[tuple[str, bool], tuple[str, ...]]) -> None:
        for (shell, expected), commands in table.items():
            for command in commands:
                with self.subTest(shell=shell, command=command):
                    decision = check_command(command, shell=shell, cwd=self.root, project_root=self.root)
                    self.assertEqual(decision.allowed, expected, decision.reason)

    def test_an_inner_shell_only_knows_exported_values(self) -> None:
        self._compare(_CHILD)

    def test_a_value_that_may_be_empty_is_named(self) -> None:
        for shell, command, advice in (
            ("bash", 'if a; then d=build; fi; rm -rf "$d"/*', "${d:?}"),
            ("bash", "d=build; bash -c 'rm -rf $d/*'", "${d:?}"),
            ("powershell", "if ($a) { $d = 'build' }; Remove-Item \"$d/*\" -Recurse", "name the folder"),
        ):
            with self.subTest(command=command):
                decision = check_command(command, shell=shell, cwd=self.root, project_root=self.root)
                self.assertFalse(decision.allowed)
                self.assertIn("may be empty", decision.reason)
                self.assertIn(advice, decision.next_step or "")

    def test_powershell_members_are_not_part_of_the_path(self) -> None:
        self._compare(_MEMBERS)

    def test_less_common_spellings_do_not_hide_a_command(self) -> None:
        self._compare(_FORMS)


if __name__ == "__main__":
    unittest.main()
