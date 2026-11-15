"""H4 trust gating and real Git configuration regression checks."""

import json
import subprocess
from unittest import mock

from support import TrustTestCase, init_repo, run_cli, write_config

from sk8r import trust
from sk8r.config import load_config
from sk8r.doctor import diagnose
from sk8r.git import run_git, run_git_bytes
from sk8r.t3 import build_scripts


class HardeningTests(TrustTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        write_config(
            self.root,
            'schema_version=1\n[project]\nname="demo"\n[run.dev]\nsetup_on_worktree=true\ntabs=[{title="app", commands=[["python", "-V"]]}]\nsetup=[{description="install", commands=[["python", "-V"]]}]\n',
        )
        self.git("add", ".")
        self.git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "base")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

    def test_buttons_and_doctor_follow_approval(self):
        config = load_config(self.root)
        disabled = build_scripts(config)
        enabled = build_scripts(config, trusted=True)
        self.assertFalse(disabled[-1]["runOnWorktreeCreate"])
        self.assertTrue(enabled[-1]["runOnWorktreeCreate"])
        (self.root / "t3.json").write_text(json.dumps({"scripts": enabled}), encoding="utf-8")
        codes = lambda: {f.code for f in diagnose(self.root).findings}
        self.assertIn("t3-worktree-untrusted", codes())
        self.assertIn("t3-file-stale", codes())
        trust.record(config, "test")
        self.assertNotIn("t3-file-stale", codes())
        self.assertNotIn("t3-worktree-untrusted", codes())
        trust.revoke(self.root)
        self.assertIn("t3-worktree-untrusted", codes())

    def test_git_helpers_disable_fsmonitor(self):
        with mock.patch("sk8r.git.subprocess.run") as call:
            call.return_value.returncode = 0
            call.return_value.stdout = ""
            run_git(["status"], self.root)
            run_git_bytes(["status"], self.root)
            for invocation in call.call_args_list:
                self.assertEqual(invocation.args[0][1:3], ["-c", "core.fsmonitor=false"])

    def test_real_fsmonitor_read_only_commands(self):
        marker = self.root / "fsmonitor-ran"
        script = self.root / "monitor.sh"
        script.write_text('#!/bin/sh\ntouch "fsmonitor-ran"\nprintf "token\\0"\n', encoding="utf-8", newline="\n")
        script.chmod(0o755)
        self.git("config", "core.fsmonitor", "./monitor.sh")
        self.git("status", "--porcelain")
        if not marker.exists():
            self.skipTest("plain Git status did not invoke configured fsmonitor")
        marker.unlink()
        for args in (("status",), ("doctor",), ("pack", "--dry-run"), ("config", "check")):
            run_cli(*args, "--project", str(self.root))
            self.assertFalse(marker.exists(), args)
