import json
import subprocess
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r.git import GitError
from sk8r.status import dirty_counts, gather_status


class StatusTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        write_config(
            self.root, 'schema_version=1\n[project]\nname="test"\n[teammates.sol]\ndisplay_name="Sol"\nmaker="OpenAI"\n'
        )
        self.plan = self.root / "TODO.md"
        self.plan.write_bytes(
            "## Phase 1\r\n- [ ] build · `assigned_to: sol` · `branch: work`\r\n- [ ] other\r\n".encode()
        )
        self.commit()

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
        )

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def test_working_and_dirty(self):
        data = gather_status(self.root)
        self.assertEqual(data["source"]["label"], "working tree (main)")
        self.assertEqual(data["checkout"]["dirty"], {"staged": 0, "unstaged": 0, "untracked": 0, "conflicted": 0})
        self.assertEqual(data["next_tasks"][0]["display_name"], "Sol")
        self.assertEqual(data["progress"]["total"], 2)
        self.plan.write_text("changed", encoding="utf-8")
        self.git("add", "TODO.md")
        self.plan.write_text("changed again", encoding="utf-8")
        (self.root / "new").write_text("x", encoding="utf-8")
        self.assertEqual(
            gather_status(self.root)["checkout"]["dirty"], {"staged": 1, "unstaged": 1, "untracked": 1, "conflicted": 0}
        )

    def test_feature_and_detached(self):
        self.git("checkout", "-qb", "feature")
        self.plan.write_text("different", encoding="utf-8")
        self.commit()
        revision = self.git("rev-parse", "main").stdout.decode().strip()
        data = gather_status(self.root)
        self.assertEqual(data["progress"]["total"], 2)
        self.assertEqual(data["source"]["label"], f"main@{revision[:7]} (committed)")
        self.git("checkout", "--detach")
        self.assertTrue(gather_status(self.root)["checkout"]["detached"])
        head = self.git("rev-parse", "HEAD").stdout.decode().strip()[:7]
        self.assertEqual(
            run_cli("status", "--project", str(self.root))[1].splitlines()[0], f"Checkout: detached HEAD at {head}"
        )

    def test_disagreement(self):
        self.git("checkout", "-qb", "feature")
        with (self.root / "sk8r.toml").open("a", encoding="utf-8") as out:
            out.write("\n[pack]\nnext_tasks=1\n")
        data = gather_status(self.root)
        self.assertEqual(len(data["next_tasks"]), 2)
        self.assertIn("pack.next_tasks", data["warnings"][0]["message"])

    def test_errors(self):
        self.plan.unlink()
        self.assertEqual(run_cli("status", "--project", str(self.root))[0], 1)
        self.plan.write_bytes(b"\xff")
        self.assertIn("UTF-8", run_cli("status", "--project", str(self.root))[2])
        write_config(self.root, "bad [")
        self.assertEqual(run_cli("status", "--project", str(self.root))[0], 1)

    def test_missing_records_and_empty(self):
        self.git("branch", "-m", "other")
        self.assertIn("records branch", run_cli("status", "--project", str(self.root))[2])
        empty = init_repo(self.tmp / "empty")
        self.assertIn("no commits", run_cli("status", "--project", str(empty))[2])

    def test_runner_failure(self):
        with patch("sk8r.status.run_git_bytes", side_effect=GitError("broken")):
            self.assertIn("broken", run_cli("status", "--project", str(self.root))[2])

    def test_cli(self):
        code, out, err = run_cli("status", "--json", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertEqual(data["status_version"], 1)
        self.assertEqual(
            set(data),
            {
                "status_version",
                "checkout",
                "source",
                "progress",
                "phases",
                "current_phase",
                "next_tasks",
                "locks",
                "warnings",
            },
        )
        out = run_cli("status", "--project", str(self.root))[1]
        for text in ("Checkout: main", "Progress: 0/2", "Sol:", "unassigned:", "Locks:", "Warnings:"):
            self.assertIn(text, out)

    def test_conflicts_and_rename(self):
        self.assertEqual(
            dirty_counts(b"UU file\0R  new\0old\0?? x\0"), {"staged": 1, "unstaged": 0, "untracked": 1, "conflicted": 1}
        )

    def test_committed_errors(self):
        for path, content, expected in (
            ("TODO.md", None, "plan TODO.md is missing"),
            ("sk8r.toml", None, "sk8r.toml is missing"),
            ("sk8r.toml", b"bad [", "not valid TOML"),
            ("TODO.md", b"\xff", "not valid UTF-8"),
        ):
            with self.subTest(path=path, expected=expected):
                original = (self.root / path).read_bytes()
                if content is None:
                    (self.root / path).unlink()
                else:
                    (self.root / path).write_bytes(content)
                self.commit()
                revision = self.git("rev-parse", "HEAD").stdout.decode().strip()[:7]
                self.git("checkout", "-qb", "feature-error")
                (self.root / path).write_bytes(original)
                code, out, err = run_cli("status", "--project", str(self.root))
                self.assertEqual((code, out), (1, ""))
                self.assertIn(expected, err)
                self.assertIn(f"main@{revision} (committed)", err)
                self.git("checkout", "main")
                self.git("branch", "-D", "feature-error")
                (self.root / path).write_bytes(original)
                self.commit()

    def test_no_local_config_and_invalid_local(self):
        self.git("checkout", "-qb", "early")
        (self.root / "sk8r.toml").unlink()
        self.commit()
        data = gather_status(self.root)
        self.assertEqual(data["progress"]["total"], 2)
        self.assertEqual(data["warnings"][0]["code"], "no-local-config")
        self.assertIn("assumed", data["warnings"][0]["message"])
        write_config(self.root, "bad [")
        code, out, err = run_cli("status", "--project", str(self.root))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("not valid TOML", err)

    def test_status_help(self):
        code, out, err = run_cli("status", "--help")
        self.assertEqual((code, err), (0, ""))
        for text in (
            "without changing",
            "--project PATH",
            "print status as JSON",
            "a folder inside the repository (default: the current folder)",
        ):
            self.assertIn(text, out)
