"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from sk8r.guard.commands import check_command
from sk8r.trucks.shared.protected_files import GUARD_FILES, is_guard_path

_POLICY = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"

[teammates.lead]
model = "test-model"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _repo(root: Path, *, real_git: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if real_git:
        _git(root, "init", "-q")
    else:
        (root / ".git" / "objects").mkdir(parents=True, exist_ok=True)
        (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "build").mkdir()
    (root / "build" / "a.txt").write_text("a\n", encoding="utf-8")
    (root / "sub").mkdir()
    (root / "sub" / "note.txt").write_text("n\n", encoding="utf-8")
    (root / ".claude").mkdir()
    (root / ".claude" / "settings.json").write_text("{}\n", encoding="utf-8")
    (root / "packages" / "app").mkdir(parents=True)
    (root / "packages" / "app" / "opencode.json").write_text("{}\n", encoding="utf-8")
    if real_git:
        _git(root, "add", "sk8r.toml", "AGENTS.md")
        _git(root, "commit", "-q", "-m", "init")
    return root


class GuardGitCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _repo(self.base / "repo")
        self.other = _repo(self.base / "other")

    def _check(self, command: str, *, shell: str = "bash", cwd: Path | None = None) -> bool:
        return check_command(
            command,
            shell=shell,
            cwd=self.repo if cwd is None else cwd,
            project_root=self.repo,
            protected_files=GUARD_FILES,
            is_guard_path=is_guard_path,
        ).allowed

    def test_git_rm_stops_protected_and_unclear_targets_without_calling_git(self) -> None:
        denied = [
            "git rm sk8r.toml",
            "git rm -f sk8r.toml",
            "git rm --cached sk8r.toml",
            "git rm --cached AGENTS.md",
            "git rm -rf .",
            "git rm -r .claude",
            "git rm .claude/settings.json",
            "git rm packages/app/opencode.json",
            "git rm -r .git",
            "git.exe rm -f sk8r.toml",
            "git -c user.name=Test rm sk8r.toml",
            "git -C sub rm ../sk8r.toml",
            "git -Csub rm ../AGENTS.md",
            "git -C ../other rm sk8r.toml",
            "git -C ../other rm AGENTS.md",
            "git --git-dir=.git --work-tree=. rm sk8r.toml",
            "git --git-dir=../other/.git rm --cached sk8r.toml",
            "git --git-dir /tmp/unknown-gitdir rm build/a.txt",
            "git rm -- -n sk8r.toml",
            "git rm -n --no-dry-run sk8r.toml",
            "git rm -n --no-d sk8r.toml",
            "git rm --pathspec-fr=paths.txt",
            "git rm --pathspec-from-f paths.txt",
            "git --config-env=core.worktree=PLACE rm build/a.txt",
            "git --config-env core.worktree=PLACE rm build/a.txt",
            "git rm '[[:lower:]]k8r.toml'",
            "git rm ':(icase)[[:lower:]]K8R.toml'",
            "git rm '[s-a]k8r.toml'",
            "git rm '[[:digit:][:lower:]]k8r.toml'",
            f"git rm 'build/{'?' * 2000}'",
            "git rm ':(icase)BUILD/../SK8R.TOML'",
            "git rm 'build/../*.toml'",
            "git -C sub rm '../*/settings.json'",
            f"git rm '{self.repo.as_posix()}/*.json'",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.worktree GIT_CONFIG_VALUE_0=../x git rm build/a.txt",
            "GIT_CONFIG_PARAMETERS=\"'core.worktree=../x'\" git rm build/a.txt",
            "export GIT_CONFIG_KEY_0=core.worktree; git mv build/a.txt build/b.txt",
            "env GIT_CONFIG_GLOBAL=other.cfg git rm build/a.txt",
            "GIT_CONFIG_PARAMETERS=\"'core.worktree'='../x'\" git rm build/a.txt",
            "git -c include.path=other.cfg rm build/a.txt",
            "git config alias.x '!rm -rf .git'",
            "git config --global alias.x 'rm -f sk8r.toml'",
            "git config set Alias.x '! find . -delete'",
            "git -c alias.x='!rm -rf .git' x",
            "git rm --pathspec-from-file=paths.txt",
            "git rm --pathspec-from-file -",
            "git rm ':(top)sk8r.toml'",
            "git rm ':/sk8r.toml'",
            "git -C sub rm ':(top)AGENTS.md'",
            "git rm ':(icase)SK8R.TOML'",
            "git --icase-pathspecs rm AGENTS.MD",
            "git rm '*.toml'",
            "git rm '*.json'",
            "git rm 'packages/*.json'",
            "git rm '*'",
            "git rm -r . ':!sk8r.toml'",
            "git rm ':!build'",
            "git rm ':(attr:text)build/a.txt'",
            "git rm $unknown",
            "xargs git rm",
            "find . -exec git rm {} +",
        ]
        allowed = [
            "git rm build/a.txt",
            "git rm --cached build/a.txt",
            "git rm -n sk8r.toml",
            "git rm --dry-run -f sk8r.toml",
            "git rm -rfn .",
            "git rm -n --pathspec-from-file=paths.txt",
            "git -C build rm a.txt",
            "git rm -r build ':!build/keep.txt'",
            "git rm 'build/*.txt'",
            "git rm 'build/[z-a].txt'",
            "git rm 'build/[[:digit:][:lower:]].txt'",
            "git --config-env=user.name=WHO rm build/a.txt",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=me git rm build/a.txt",
            "GIT_CONFIG_GLOBAL=/dev/null git rm build/a.txt",
            "GIT_CONFIG_PARAMETERS=\"'user.name'='Include Team'\" git rm build/a.txt",
            "GIT_CONFIG_COUNT=0 GIT_CONFIG_KEY_0=core.worktree git rm build/a.txt",
            "git -c core.worktree=. worktree list",
            "git -c core.worktree=. rm -n build/a.txt",
            "git config alias.co checkout",
            "git config --get alias.rm",
            "git config --unset alias.rm",
            "git config user.name 'rm -rf'",
            "GIT_CONFIG_KEY_0=core.worktree git status",
            "git status",
            "git commit -m 'rm -rf .git'",
            "git reset --hard",
            "git clean -fdx",
        ]
        with mock.patch("subprocess.run") as sub_run:
            for cmd in denied:
                with self.subTest(denied=cmd):
                    self.assertFalse(self._check(cmd))
            for cmd in allowed:
                with self.subTest(allowed=cmd):
                    self.assertTrue(self._check(cmd))
            for shell in ("powershell", "cmd"):
                with self.subTest(shell=shell):
                    self.assertFalse(self._check("git.exe rm -f sk8r.toml", shell=shell))
                    self.assertTrue(self._check("git.exe rm -n sk8r.toml", shell=shell))
                    self.assertTrue(self._check("git rm build/a.txt", shell=shell))
            for command in ("set GIT_CONFIG_GLOBAL=x&& git rm build/a.txt", 'set "GIT_WORK_TREE=../other" & git rm sk8r.toml'):
                with self.subTest(cmd_env=command):
                    self.assertFalse(self._check(command, shell="cmd"))
            self.assertTrue(self._check("set GIT_CONFIG_GLOBAL=NUL&& git rm build/a.txt", shell="cmd"))
            for name, value in (("GIT_CONFIG_KEY_0", "core.worktree"), ("GIT_WORK_TREE", "$unknown")):
                with self.subTest(powershell_env=name):
                    command = f'$env:{name}="{value}"; git rm build/a.txt'
                    self.assertFalse(self._check(command, shell="powershell"))
            sub_run.assert_not_called()

    def test_git_mv_and_worktree_remove_protect_files_and_projects(self) -> None:
        self.repo = _repo(self.base / "real-repo", real_git=True)
        wt_sk8r = self.base / "wt-sk8r"
        _git(self.repo, "worktree", "add", "-q", "-b", "wt-a", str(wt_sk8r))
        wt_plain = self.base / "wt-plain"
        wt_plain.mkdir()

        denied = [
            "git mv AGENTS.md old.md",
            "git mv -f build/a.txt sk8r.toml",
            "git mv .claude/settings.json build/",
            "git mv -- -n sk8r.toml",
            "git mv -n --no-dry-run sk8r.toml old.toml",
            "git mv -n --no-dry sk8r.toml old.toml",
            "git -C sub mv ../sk8r.toml old.toml",
            "git.exe mv AGENTS.md old.md",
            "git mv $unknown build/x.txt",
            "git worktree remove .",
            "git worktree remove --force .",
            f"git worktree remove '{self.other.as_posix()}'",
            f"git worktree remove --force '{wt_sk8r.as_posix()}'",
            "git worktree remove wt-sk8r",
            "git.exe worktree remove -f wt-sk8r",
            "git worktree remove $unknown",
        ]
        allowed = [
            "git mv build/a.txt build/b.txt",
            "git mv -n AGENTS.md old.md",
            "git mv --dry-run sk8r.toml old.toml",
            "git mv -fn sk8r.toml old.toml",
            "git -C build mv a.txt b.txt",
            f"git worktree remove '{wt_plain.as_posix()}'",
            "git worktree list",
        ]
        with mock.patch("subprocess.run") as sub_run:
            for cmd in denied:
                with self.subTest(denied=cmd):
                    self.assertFalse(self._check(cmd))
            for cmd in allowed:
                with self.subTest(allowed=cmd):
                    self.assertTrue(self._check(cmd))
            sub_run.assert_not_called()

    def test_git_submodule_foreach_and_rebase_exec_check_nested_commands(self) -> None:
        denied = [
            "git submodule foreach 'rm -rf .git'",
            "git submodule foreach --recursive 'rm -f ../sk8r.toml'",
            "git submodule foreach -- 'git rm sk8r.toml'",
            "git submodule foreach rm -rf .git",
            "git.exe submodule foreach 'rm -rf .git'",
            "git submodule foreach \"$unknown\"",
            "git rebase -x 'rm -rf .git' main",
            "git rebase --exec 'rm -f sk8r.toml' main",
            "git rebase --exec='git rm sk8r.toml' main",
            "git rebase -ix 'rm -rf .git' main",
            "git rebase -x 'pytest' -x 'rm -rf .git' main",
            "git rebase --ex 'rm -rf .git' main",
            "git rebase --exe='rm -rf .git' main",
            "if test -f x; then c='pytest'; else c='rm -rf .git'; fi; git rebase -ix \"$c\" main",
            "if test -f x; then c='pytest'; else c='rm -rf .git'; fi; git rebase --ex=\"$c\" main",
            "git -C build rebase -x 'rm -rf *' main",
            "git rebase -x \"$unknown\" main",
            "git rebase -x",
            "if test -f x; then c='git status'; else c='rm -rf .git'; fi; git submodule foreach \"$c\"",
            "if test -f x; then c='pytest'; else c='rm -rf .git'; fi; git rebase -x \"$c\" main",
            "d=build; git rebase -x 'rm -rf \"$d\"/*' main",
        ]
        allowed = [
            "git submodule foreach 'git status'",
            "git submodule foreach --recursive 'echo $name'",
            "git submodule status",
            "git rebase -x 'pytest' main",
            "git rebase --exec='rm -rf build' main",
            "git rebase --ex 'pytest' main",
            "git rebase main",
        ]
        with mock.patch("subprocess.run") as sub_run:
            for cmd in denied:
                with self.subTest(denied=cmd):
                    self.assertFalse(self._check(cmd))
            for cmd in allowed:
                with self.subTest(allowed=cmd):
                    self.assertTrue(self._check(cmd))
            for shell in ("powershell", "cmd"):
                with self.subTest(shell=shell):
                    self.assertFalse(self._check('git.exe submodule foreach "rm -rf .git"', shell=shell))
                    self.assertFalse(self._check('git rebase -x "rm -rf .git" main', shell=shell))
                    self.assertTrue(self._check('git submodule foreach "git status"', shell=shell))
            sub_run.assert_not_called()

    def test_long_git_patterns_are_answered_quickly(self) -> None:
        for pattern in ("*" * 200 + "x", "*?" * 200 + "x", "*s" * 200 + "x"):
            with self.subTest(pattern=pattern[:4]):
                started = time.perf_counter()
                self._check(f"git rm '{pattern}'")
                self.assertLess(time.perf_counter() - started, 15.0)


if __name__ == "__main__":
    unittest.main()
