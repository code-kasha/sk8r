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

    def test_unadopted_task_list(self):
        self.plan.unlink()
        data = gather_status(self.root)
        self.assertFalse(data["task_list"]["available"])
        self.assertIn("pack init", data["task_list"]["suggestion"])
        for args in (("status",), ("status", "--json"), ("pack", "--dry-run")):
            code, out, _ = run_cli(*args, "--project", str(self.root))
            self.assertEqual(code, 0, out)
            self.assertIn("pack init", out)
        self.assertEqual(run_cli("pack", "--project", str(self.root))[1].count("Nothing written."), 1)

    def test_unadopted_committed_task_list(self):
        self.plan.unlink()
        self.commit()
        self.git("checkout", "-qb", "feature")
        self.assertFalse(gather_status(self.root)["task_list"]["available"])

    def test_explicit_missing_documents_doctor(self):
        config = self.root / "sk8r.toml"
        config.write_text(
            config.read_text().replace('name="test"', 'name="test"\nplan="absent.md"\npack="absent-pack.md"'),
            encoding="utf-8",
        )
        code, out, _ = run_cli("doctor", "--json", "--project", str(self.root))
        self.assertIn(code, (0, 1))
        self.assertIn("plan-missing", out)
        self.assertIn("pack-missing", out)
        self.assertIn("Restore the configured document", out)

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
        self.assertEqual(data["source"]["behind"], 0)
        self.assertEqual(next(w for w in data["warnings"] if w["code"] == "records-differ")["paths"], ["TODO.md"])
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

    def test_plain_plan_omits_empty_sections_in_text_and_json(self):
        self.plan.write_text("## Notes\nSome background.\n\n## Next\n- [ ] Pick a date\n", encoding="utf-8")
        args = ("--project", str(self.root))
        code, out, err = run_cli("status", *args)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("  Next: 0/1\n", out)
        self.assertNotIn("Notes", out)
        code, out, err = run_cli("status", *args, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["phases"], [{"title": "Next", "line": 4, "completed": 0, "total": 1}])

    def test_custom_phase_prefix_still_omits_tasks_in_other_sections(self):
        self.plan.write_text(
            "# Plan\n\n## Phase 1\n- [ ] Pick a date\n## Bookings\n- [ ] Call the guesthouse\n## Phase empty\n",
            encoding="utf-8",
        )
        args = ("--project", str(self.root))
        code, out, err = run_cli("status", *args)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("  Phase 1: 0/1\n", out)
        self.assertNotIn("Phase empty", out)
        code, out, err = run_cli("status", *args, "--json")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertEqual(data["status_version"], 1)
        self.assertEqual(data["progress"], {"completed": 0, "total": 1})
        self.assertEqual([phase["title"] for phase in data["phases"]], ["Phase 1", "Phase empty"])
        self.assertEqual(data["phases"][1]["total"], 0)
        self.assertIn("Pick a date", out)
        self.assertNotIn("Call the guesthouse", out)
        (warning,) = data["warnings"]
        self.assertEqual((warning["code"], warning["line"]), ("uncounted-tasks", 5))
        self.assertIn("## Bookings", warning["message"])
        self.assertIn("## heading", warning["message"])
        self.assertIn("'Phase '", warning["message"])
        self.assertIn("pack.phase_prefixes", warning["message"])

        with (self.root / "sk8r.toml").open("a", encoding="utf-8") as out:
            out.write('\n[pack]\nphase_prefixes = ["Bookings"]\n')
        data = gather_status(self.root)
        self.assertEqual(data["progress"]["total"], 1)
        self.assertEqual(data["current_phase"], "Bookings")
        self.assertIn("Call the guesthouse", str(data["next_tasks"]))
        (warning,) = data["warnings"]
        self.assertEqual((warning["code"], warning["line"]), ("uncounted-tasks", 3))
        self.assertIn("'Bookings'", warning["message"])

    def test_errors(self):
        config = self.root / "sk8r.toml"
        config.write_text(config.read_text().replace('name="test"', 'name="test"\nplan="TODO.md"'), encoding="utf-8")
        self.plan.unlink()
        self.assertEqual(run_cli("status", "--project", str(self.root))[0], 1)
        self.plan.write_bytes(b"\xff")
        self.assertIn("UTF-8", run_cli("status", "--project", str(self.root))[2])
        write_config(self.root, "bad [")
        self.assertEqual(run_cli("status", "--project", str(self.root))[0], 1)

    def test_missing_records_and_empty(self):
        write_config(
            self.root,
            (self.root / "sk8r.toml").read_text().replace('name="test"', 'name="test"\nrecords_branch="main"'),
        )
        self.git("branch", "-m", "other")
        for command in ("status", "pulse"):
            with self.subTest(command=command):
                code, out, err = run_cli(command, "--project", str(self.root))
                self.assertEqual((code, out), (1, ""))
                self.assertIn("records branch 'main' missing or unreadable", err)
        empty = init_repo(self.tmp / "empty")
        write_config(empty, 'schema_version = 1\n[project]\nname = "empty"\n')
        self.assertIn("no commits", run_cli("status", "--project", str(empty))[2])

    def test_runner_failure(self):
        with patch("sk8r.status.run_git_bytes", side_effect=GitError("broken")):
            self.assertIn("broken", run_cli("status", "--project", str(self.root))[2])

    def test_unreadable_head_reports_context_even_if_status_probe_fails(self):
        for probe in ("# branch.oid abc123", GitError("status also failed")):
            with self.subTest(probe=probe), patch("sk8r.status.run_git", side_effect=[GitError("broken ref"), probe]):
                code, out, err = run_cli("status", "--project", str(self.root))
                self.assertEqual((code, out), (1, ""))
                self.assertIn("Cannot read this repository's HEAD", err)
                self.assertIn("`git status`", err)
                self.assertIn("broken ref", err)

    def test_missing_config_suggests_setup_previews_only_for_setup(self):
        (self.root / "sk8r.toml").unlink()
        self.commit()
        code, out, err = run_cli("status", "--project", str(self.root))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("You haven't sk8'd this project", err)
        self.assertNotIn("init", err)
        code, out, err = run_cli("setup", "dev", "--dry-run", "--project", str(self.root))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("`sk8r pack init --dry-run`", err)
        self.assertIn("`sk8r run --dry-run`", err)

    def test_cli(self):
        code, out, err = run_cli("status", "--json", "--project", str(self.root))
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertEqual(data["status_version"], 1)
        self.assertEqual(
            set(data),
            {
                "status_version",
                "task_list",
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
        config = self.root / "sk8r.toml"
        config.write_text(config.read_text().replace('name="test"', 'name="test"\nplan="TODO.md"'), encoding="utf-8")
        self.commit()
        for path, content, expected in (
            ("TODO.md", None, "plan TODO.md is missing"),
            ("sk8r.toml", None, "sk8r.toml exists in the working tree but is missing from records branch 'main'"),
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
                if path != "sk8r.toml" or content is not None:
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
