"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.guard.commands import check_command

_MANAGED = (".claude/settings.json", ".claude/settings.local.json", ".claude/skills/sk8r/SKILL.md")
_POLICY = """schema_version = 1
[agents]
lead = "lead-model"
agreement = "AGENTS.md"
[teammates.lead-model]
model = "lead-model"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _make_repo(root: Path, policy: str = _POLICY, *, real_git: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if real_git:
        _git(root, "init", "-q")
    else:
        (root / ".git" / "objects").mkdir(parents=True, exist_ok=True)
        (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (root / "sk8r.toml").write_text(policy, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    (root / "build").mkdir(exist_ok=True)
    (root / "docs").mkdir(exist_ok=True)
    (root / ".claude" / "skills" / "sk8r").mkdir(parents=True, exist_ok=True)
    (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    if real_git:
        _git(root, "add", "sk8r.toml", "AGENTS.md")
        _git(root, "commit", "-q", "-m", "init")
    return root


def _link_dir(link: Path, destination: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(destination)], check=True, capture_output=True)
    else:
        link.symlink_to(destination, target_is_directory=True)


class GuardCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _make_repo(self.base / "repo")
        self.other = _make_repo(self.base / "other")

    def _check(self, cmd: str, *, shell: str = "bash", cwd: Path | None = None, root: Path | None = None) -> str:
        decision = check_command(
            cmd,
            shell=shell,
            cwd=cwd or self.repo,
            project_root=root or self.repo,
            protected_files=_MANAGED,
        )
        return "allow" if decision.allowed else decision.code

    def test_bash_command_table(self) -> None:
        cases = [
            ("rm -rf build", "allow"),
            ("rm -rf node_modules dist", "allow"),
            ("mv a.txt docs/", "allow"),
            ("mv a.txt renamed.txt", "allow"),
            ("mv x .", "allow"),
            ("rm *.log", "allow"),
            ("cd build && rm -rf *", "allow"),
            ("rm .git/index.lock", "allow"),
            ("D=build/tmp; rm \"$D\"", "allow"),
            ("for f in a.log b.log; do rm \"$f\"; done", "allow"),
            ("rm \"build/$name\"", "allow"),
            ("rm -rf \"$TMPDIR/scratch\"", "allow"),
            ("echo rm -rf .git", "allow"),
            ("git rm x", "allow"),
            ("git commit -m 'rm -rf .git'", "allow"),
            ("# rm -rf .git\nls", "allow"),
            ("cat <<EOF\nrm -rf .git\nEOF", "allow"),
            ("find build -delete", "allow"),
            ("mv -t docs a.txt", "allow"),
            ("rm -rf .", "protected_command_target"),
            ("rm -rf ..", "protected_command_target"),
            ("rm -rf .git", "protected_command_target"),
            ("rm -rf .git/objects", "protected_command_target"),
            ("rm .git/HEAD", "protected_command_target"),
            ("rm .git/packed-refs", "protected_command_target"),
            ("rm sk8r.toml", "protected_command_target"),
            ("rm AGENTS.md", "protected_command_target"),
            ("rm .claude/settings.json", "protected_command_target"),
            ("rm -rf .claude", "protected_command_target"),
            ("mv a.txt sk8r.toml", "protected_command_target"),
            ("mv sk8r.toml docs/", "protected_command_target"),
            ("mv -t docs sk8r.toml", "protected_command_target"),
            ("rm -rf *", "protected_command_target"),
            ("rm -rf ../*", "protected_command_target"),
            ("rm -rf ../other", "protected_command_target"),
            ("rm -rf ../other/.git", "protected_command_target"),
            ("sudo rm -rf .git", "protected_command_target"),
            ("timeout 5 rm -rf .git", "protected_command_target"),
            ("FOO=1 rm -rf .git", "protected_command_target"),
            ("command rm -rf .git", "protected_command_target"),
            ("env -i rm -rf .git", "protected_command_target"),
            ("nohup rm -rf .git", "protected_command_target"),
            ("time rm -rf .git", "protected_command_target"),
            ("\\rm -rf .git", "protected_command_target"),
            ("(rm -rf .git)", "protected_command_target"),
            ("echo $(rm -rf .git)", "protected_command_target"),
            ("echo `rm -rf .git`", "protected_command_target"),
            ("bash -c 'rm -rf .git'", "protected_command_target"),
            ("sh -c 'rm -rf sk8r.toml'", "protected_command_target"),
            ("find . -delete", "protected_command_target"),
            ("find . -name '*.md' -exec rm -f {} +", "protected_command_target"),
            ("cd missing; rm -rf *", "unclear_command_target"),
            ("for f in a.log sk8r.toml; do rm \"$f\"; done", "protected_command_target"),
            ("rm \"$UNKNOWN\"", "unclear_command_target"),
            ("rm \"$name/build\"", "unclear_command_target"),
            ("rm $(cat list.txt)", "unclear_command_target"),
            ("ls | xargs rm -f", "unclear_command_target"),
            ("cd \"$UNKNOWN\" && rm -rf build", "unclear_command_target"),
            ("bash -c \"$CMD\"", "unclear_command_target"),
        ]
        for cmd, expected in cases:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._check(cmd, shell="bash"), expected)

    def test_powershell_command_table(self) -> None:
        cases = [
            ("Remove-Item -Recurse -Force build", "allow"),
            ("Remove-Item a.log, b.log", "allow"),
            ("Remove-Item Env:TEMP_VAR", "allow"),
            ("Move-Item a.txt docs/", "allow"),
            ("Move-Item x .", "allow"),
            ("$f = 'build/x'; Remove-Item $f", "allow"),
            ("foreach ($f in 'a.log','b.log') { Remove-Item $f }", "allow"),
            ("Remove-Item \"build/$name\"", "allow"),
            ("Remove-Item .git/index.lock", "allow"),
            ("Write-Output 'Remove-Item .git'", "allow"),
            ("<# Remove-Item .git #> Get-ChildItem", "allow"),
            ("Remove-Item .git -Recurse -Force", "protected_command_target"),
            ("ri .git", "protected_command_target"),
            ("del sk8r.toml", "protected_command_target"),
            ("rm AGENTS.md", "protected_command_target"),
            ("Microsoft.PowerShell.Management\\Remove-Item .git", "protected_command_target"),
            ("Remove-Item a.log, sk8r.toml", "protected_command_target"),
            ("Move-Item sk8r.toml docs/", "protected_command_target"),
            ("Move-Item -Path a.txt -Destination sk8r.toml", "protected_command_target"),
            ("mi .git ../backup", "protected_command_target"),
            ("Rename-Item sk8r.toml old.toml", "protected_command_target"),
            ("ren AGENTS.md old.md", "protected_command_target"),
            ("Remove-Item *", "protected_command_target"),
            ("cmd /c del sk8r.toml", "protected_command_target"),
            ("foreach ($f in 'a.log','sk8r.toml') { Remove-Item $f }", "protected_command_target"),
            ("Remove-Item $unknown", "unclear_command_target"),
            ("Get-ChildItem | Remove-Item", "unclear_command_target"),
        ]
        for cmd, expected in cases:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._check(cmd, shell="powershell"), expected)

    def test_worktree_shared_git_dir_is_protected(self) -> None:
        real_repo = _make_repo(self.base / "real-repo", real_git=True)
        wt = self.base / "wt"
        _git(real_repo, "worktree", "add", "-q", "-b", "side", str(wt))
        shared_git = real_repo / ".git"
        self.assertEqual(self._check(f"rm -rf '{shared_git.as_posix()}'", cwd=wt, root=wt), "protected_command_target")
        self.assertEqual(
            self._check(f"rm -rf '{(shared_git / 'objects').as_posix()}'", cwd=wt, root=wt),
            "protected_command_target",
        )
        self.assertEqual(self._check("rm .git/index.lock", cwd=wt, root=wt), "allow")

    def test_links_and_windows_paths(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        link = outside / "proj-link"
        _link_dir(link, self.repo)
        self.assertEqual(
            self._check(f"rm -rf '{(link / 'sk8r.toml').as_posix()}'", cwd=outside, root=self.repo),
            "protected_command_target",
        )
        self.assertEqual(
            self._check(f"rm -rf '{link.as_posix()}'", cwd=outside, root=self.repo),
            "protected_command_target",
        )
        if os.name == "nt":
            self.assertEqual(self._check("Remove-Item SK8R.TOML", shell="powershell"), "protected_command_target")
            drive = self.repo.drive[0].lower()
            rel = self.repo.as_posix()[2:]
            bash_path = f"/{drive}{rel}/sk8r.toml"
            self.assertEqual(self._check(f"rm '{bash_path}'", shell="bash"), "protected_command_target")
            self.assertEqual(
                self._check(f"Remove-Item '\\\\?\\{self.repo}\\sk8r.toml'", shell="powershell"),
                "protected_command_target",
            )

    @unittest.skipUnless(os.name == "nt", "Windows device paths")
    def test_another_name_for_the_drive_is_never_clear(self) -> None:
        drive, rest = str(self.repo)[:3], str(self.repo)[3:]
        volume = subprocess.run(["mountvol", drive, "/L"], check=True, capture_output=True, text=True).stdout.strip()
        for start in (volume, f"\\\\.\\{drive}", "\\\\?\\GLOBALROOT\\Device\\"):
            for command in (
                f"Remove-Item -Recurse '{start}{rest}'",
                f"Remove-Item '{start}{rest}\\sk8r.toml'",
                f"Set-Location '{start}{rest}' && Remove-Item *",
            ):
                with self.subTest(command=command):
                    self.assertNotEqual(self._check(command, shell="powershell"), "allow")
        share = f"\\\\localhost\\{drive[0]}$\\"
        for provider in ("", "FileSystem::", "filesystem::", "Microsoft.PowerShell.Core\\FileSystem::"):
            for start in (drive, f"\\\\?\\{drive}", share, f"\\\\?\\UNC\\{share[2:]}", volume):
                for path in (f"{start}{rest}\\sk8r.toml", f"{start}{rest}", f"{start}{rest}\\*"):
                    for named in (f"{provider}{path}", f"{provider}{path}".replace("\\", "/")):
                        with self.subTest(named=named):
                            self.assertNotEqual(self._check(f"Remove-Item -Recurse '{named}'", shell="powershell"), "allow")
            fine = f"Remove-Item -Recurse '{provider}\\\\?\\{self.repo}\\build'"
            self.assertEqual(self._check(fine, shell="powershell"), "allow")
        for start in (volume, f"\\\\.\\{drive}"):
            slashes = f"{start}{rest}".replace("\\", "/")
            self.assertNotEqual(self._check(f"rm -rf '{slashes}'", shell="bash"), "allow")

    def test_custom_agreement_folder_and_temp_project_rule(self) -> None:
        custom = _make_repo(self.base / "custom", _POLICY.replace("AGENTS.md", "docs/our rules.md"))
        (custom / "docs" / "our rules.md").write_text("# Custom\n", encoding="utf-8")
        self.assertEqual(self._check("rm -rf docs", cwd=custom, root=custom), "protected_command_target")
        self.assertEqual(self._check("rm -rf build", cwd=custom, root=custom), "allow")
        outside_root = Path.cwd().resolve()
        self.assertEqual(
            self._check(f"rm -rf '{self.other.as_posix()}'", cwd=outside_root, root=outside_root),
            "allow",
        )


if __name__ == "__main__":
    unittest.main()
