"""Records branch inference in isolated repositories."""

import json
import subprocess

from support import TempDirTestCase, git_hook_env, init_repo, run_cli, write_config

from sk8r.config import load_config
from sk8r.records import resolve_records_branch
from sk8r.status import gather_status


class RecordsTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/master")
        write_config(
            self.root, 'schema_version=1\n[project]\nname="test"\nplan="TODO.md"\npack="docs/context-pack.md"\n'
        )
        (self.root / "TODO.md").write_text("## Phase 1\n- [ ] original\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")

    def git(self, *args, env=None):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=self.root,
            env=env,
            capture_output=True,
            check=True,
        )

    def test_master_status_pack_doctor_and_description(self):
        result = run_cli("pack", "init", "--hook", "--yes", "--project", str(self.root))
        self.assertEqual(result[0], 0, result)
        # Adoption writes a branch; remove it to exercise inference in a real hook.
        target = self.root / "sk8r.toml"
        target.write_text(
            "\n".join(line for line in target.read_text().splitlines() if not line.startswith("records_branch")) + "\n",
            encoding="utf-8",
        )
        plan = self.root / "TODO.md"
        plan.write_bytes(plan.read_bytes().replace(b"- [ ] original", b"- [x] original"))
        self.git("add", ".")
        self.git("commit", "-qm", "hook refresh", env=git_hook_env(self.tmp / "hook bin"))
        self.assertIn(b"1/1", self.git("show", "HEAD:docs/context-pack.md").stdout)
        self.assertEqual(gather_status(self.root)["source"]["branch"], "master")
        result = run_cli("pack", "--dry-run", "--project", str(self.root))
        self.assertEqual(result[0], 0, result)
        result = run_cli("doctor", "--json", "--project", str(self.root))
        self.assertNotIn("records-branch-missing", [f["code"] for f in json.loads(result[1])["findings"]])
        self.assertIn("master (inferred)", run_cli("config", "check", "--project", str(self.root))[1])

    def test_main_wins(self):
        self.git("branch", "main")
        self.assertEqual(resolve_records_branch(self.root, load_config(self.root).project), "main")
        self.assertEqual(gather_status(self.root)["source"]["branch"], "main")

    def test_feature_reads_committed_master(self):
        # Inferred, not configured: a feature branch off master must not become the records branch.
        self.git("checkout", "-b", "feature")
        (self.root / "TODO.md").write_text("## Phase 1\n- [x] changed\n", encoding="utf-8")
        self.assertEqual(resolve_records_branch(self.root, load_config(self.root).project), "master")
        data = gather_status(self.root)
        self.assertEqual(data["source"]["branch"], "master")
        self.assertEqual(data["progress"]["completed"], 0)
        self.assertEqual(run_cli("pack", "--dry-run", "--project", str(self.root))[0], 0)

    def test_explicit_feature_branch_is_kept(self):
        target = self.root / "sk8r.toml"
        target.write_text(target.read_text() + 'records_branch="records"\n', encoding="utf-8")
        self.git("branch", "records")
        self.assertEqual(resolve_records_branch(self.root, load_config(self.root).project), "records")

    def test_other_branch_name_without_main_or_master(self):
        self.git("branch", "-m", "trunk")
        self.assertEqual(resolve_records_branch(self.root, load_config(self.root).project), "trunk")
        self.assertEqual(run_cli("status", "--project", str(self.root))[0], 0)

    def test_explicit_missing(self):
        target = self.root / "sk8r.toml"
        target.write_text(target.read_text() + 'records_branch="missing"\n', encoding="utf-8")
        self.assertIn("records branch 'missing'", run_cli("status", "--project", str(self.root))[2])
        result = run_cli("doctor", "--json", "--project", str(self.root))
        self.assertIn("records-branch-missing", [f["code"] for f in json.loads(result[1])["findings"]])

    def test_detached_with_master_uses_master(self):
        self.git("checkout", "--detach")
        self.assertEqual(resolve_records_branch(self.root, load_config(self.root).project), "master")
        self.assertEqual(run_cli("status", "--project", str(self.root))[0], 0)

    def test_detached(self):
        # Neither main nor master: a detached HEAD has nothing to infer from.
        self.git("branch", "-m", "trunk")
        self.git("checkout", "--detach")
        for args in (("status",), ("pack", "--dry-run"), ("pack", "--hook"), ("config", "check")):
            result = run_cli(*args, "--project", str(self.root))
            self.assertIn("detached HEAD", result[1] + result[2], result)
            self.assertIn("[project] records_branch", result[1] + result[2])
            self.assertNotIn("Traceback", result[2])
