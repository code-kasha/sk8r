"""Workspace status, project routing and read-only guarantees in temporary repositories."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, symlink_or_skip, write_config

from sk8r import pulse
from sk8r.workspace_map import WORKSPACE_MAP

CONFIG = 'schema_version = 1\n[project]\nname = "example"\n[plan]\npulse = "Pulse"\n'
MESSAGE = "You haven't sk8'd this project, so this doesn't make sense here."


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True).stdout


def project(root, next_line="Add the search page", *, config=CONFIG):
    root = init_repo(root)
    git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    write_config(root, config)
    (root / "TODO.md").write_bytes(pulse.seed_section("# Plan\n", "Pulse", next_line).encode())
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Start the plan")
    return root


def workspace(root, body):
    path = root / WORKSPACE_MAP
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body.encode())
    return path


class OverviewRoutingTests(TempDirTestCase):
    def status(self, folder, *args):
        return run_cli("status", "--project", str(folder), *args)

    def test_single_project_text_json_and_errors_with_an_enclosing_map(self):
        root = project(self.tmp / "recipes")
        child = root / "src"
        child.mkdir()
        baseline = {args: self.status(root, *args) for args in ((), ("--json",))}
        workspace(self.tmp, "[projects]\n")
        for args, expected in baseline.items():
            self.assertEqual(self.status(child, *args), expected)
        code, out, err = baseline[("--json",)]
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertEqual(data["status_version"], 1)
        self.assertEqual(data["pulse"]["next"], "Add the search page")
        self.assertNotIn("overview_version", data)
        git(root, "switch", "-qc", "feature")
        git(root, "rm", "-q", "sk8r.toml")
        git(root, "commit", "-qm", "Remove working config from the step")
        code, out, err = self.status(child, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["source"]["kind"], "committed")
        self.assertEqual(json.loads(out)["pulse"], data["pulse"])
        write_config(root, "broken = [")
        code, out, err = self.status(child)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("is not valid TOML", err)

    def test_workspace_list_is_the_same_from_below_and_through_project_argument(self):
        project(self.tmp / "recipes")
        path = workspace(self.tmp, '[projects.food]\npath = "recipes"\n')
        child = self.tmp / "area" / "subfolder"
        child.mkdir(parents=True)
        with mock.patch.object(Path, "cwd", return_value=child):
            self.assertEqual(run_cli("status", "--json"), self.status(self.tmp, "--json"))
        code, out, err = self.status(child, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["map"], str(path))
        plain = init_repo(self.tmp / "plain")
        code, out, err = self.status(plain)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(MESSAGE, err)
        self.assertIn(f"Run from: {plain}", err)
        self.assertIn(f"Nearest workspace: {self.tmp}", err)
        self.assertNotIn("init", err)

    def test_workspace_can_be_a_git_repository(self):
        root = init_repo(self.tmp / "workspace")
        project(root / "recipes")
        workspace(root, '[projects.food]\npath = "recipes"\n')
        child = root / "subfolder"
        child.mkdir()
        expected = self.status(root)
        self.assertEqual(expected, self.status(child))
        self.assertEqual((expected[0], expected[2]), (0, ""))
        self.assertIn("food  1 item  · Next: Add the search page", expected[1])

    def test_unadopted_folder_and_unadopted_nested_repo(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        code, out, err = self.status(empty, "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(MESSAGE, err)
        self.assertIn(str(empty), err)
        self.assertNotIn("init", err)
        outer = project(self.tmp / "outer")
        nested = init_repo(outer / "other")
        code, out, err = self.status(nested)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(f"Nearest project: {outer}", err)
        self.assertNotIn("init", err)

    def test_missing_folder_and_other_git_failures_keep_their_diagnostics(self):
        code, out, err = self.status(self.tmp / "absent")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("folder does not exist", err)
        bare = self.tmp / "bare"
        git(self.tmp, "init", "--bare", str(bare))
        code, out, err = self.status(bare)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("must be run in a work tree", err)

    def test_empty_and_invalid_maps(self):
        path = workspace(self.tmp, "[projects]\n")
        self.assertEqual(self.status(self.tmp), (0, f"What's next? No projects with a Pulse in {self.tmp}\n", ""))
        for invalid in (b"[broken", b"projects = []", b"[projects.example]\npath = true", b"\xff"):
            with self.subTest(invalid=invalid):
                path.write_bytes(invalid)
                code, out, err = self.status(self.tmp)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(str(path), err)

    def test_without_map_direct_repositories_are_sorted_and_worktrees_are_skipped(self):
        first = project(self.tmp / "alpha")
        project(self.tmp / "Zebra")
        project(first / "nested")
        project(self.tmp / "off", config=CONFIG.split("[plan]")[0])
        git(first, "worktree", "add", "-qb", "linked", str(self.tmp / "linked"))
        code, out, err = self.status(self.tmp, "--json")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertIsNone(data["map"])
        self.assertEqual([entry["name"] for entry in data["projects"]], ["alpha", "Zebra"])
        self.assertEqual(data["not_in_map"], [])

    def test_discovery_does_not_follow_directory_links(self):
        outer = project(self.tmp / "outer")
        child = self.tmp / "discovery"
        child.mkdir()
        project(child / "real")
        symlink_or_skip(self, child / "link", outer)
        code, out, err = self.status(child, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([entry["name"] for entry in json.loads(out)["projects"]], ["real"])


class OverviewProjectTests(TempDirTestCase):
    def overview(self, *args):
        code, out, err = run_cli("status", "--project", str(self.tmp), *args)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_map_order_unreadable_entries_private_entries_and_unlisted_siblings(self):
        area = self.tmp / "area"
        parent = project(area / "parent")
        project(parent / "nested", "Nested project task")
        imposter = parent / "imposter"
        imposter.mkdir()
        write_config(imposter, CONFIG)
        project(area / "working-private-path", "SECRET NEXT")
        (area / "working-private-path" / "HANDOFF.md").write_text("SECRET HANDOFF", encoding="utf-8")
        project(area / "garden")
        project(area / "parked")
        project(area / "archived")
        project(area / "no-pulse", config=CONFIG.split("[plan]")[0])
        project(area / "no-pulse-private", config=CONFIG.split("[plan]")[0])
        project(self.tmp / "elsewhere" / "unused")
        broken = project(area / "broken")
        write_config(broken, 'schema_version = "bad"')
        plan_missing = project(area / "plan-missing")
        (plan_missing / "TODO.md").unlink()
        workspace(
            self.tmp,
            """
[projects.nested]
path = "area/parent/nested"
[projects.parent]
path = "area/parent"
[projects.parked]
path = "area/parked"
state = "parked"
[projects.archived]
path = "area/archived"
state = "archived"
[projects.confidential]
path = "area/working-private-path"
note = "  pRiVaTe: SECRET NOTE"
[projects.alias]
path = "area/../area/working-private-path"
[projects.unavailable]
path = "area/missing-private-path"
note = "private: SECRET IF MISSING"
[projects.gone]
path = "area/missing"
[projects.broken]
path = "area/broken"
[projects.plan-missing]
path = "area/plan-missing"
[projects.imposter]
path = "area/parent/imposter"
[projects.off]
path = "area/no-pulse"
[projects.off-private]
path = "area/no-pulse-private"
note = "private: SECRET IF OFF"
""",
        )
        raw = self.overview("--json")
        data = json.loads(raw)
        self.assertEqual(data["overview_version"], 1)
        self.assertEqual(data["folder"], str(self.tmp))
        lines = data["projects"]
        self.assertEqual(
            [line["name"] for line in lines],
            ["nested", "parent", "confidential", "alias", "unavailable", "gone", "broken", "plan-missing", "imposter"],
        )
        self.assertEqual(lines[0]["next"], "Nested project task")
        self.assertEqual(lines[2], {"name": "confidential", "private": True})
        self.assertEqual(lines[3], {"name": "alias", "private": True})
        self.assertEqual(lines[4], {"name": "unavailable", "private": True})
        self.assertEqual(
            [line["error"] for line in lines[5:]],
            [
                "project folder is missing",
                "invalid sk8r.toml",
                "missing plan file: TODO.md",
                "no Git repository at this folder",
            ],
        )
        self.assertEqual(data["not_in_map"], ["garden"])
        text = self.overview()
        self.assertTrue(text.endswith("Not in your map: garden\n"))
        self.assertIn("\nconfidential\nalias\nunavailable\n", text)
        for forbidden in ("SECRET", "working-private-path", "missing-private-path", "parked", "archived", "unused"):
            self.assertNotIn(forbidden, raw + text)

    def test_map_omits_existing_unadopted_folders_regardless_of_privacy(self):
        (self.tmp / "plain").mkdir()
        (self.tmp / "private-plain").mkdir()
        workspace(
            self.tmp,
            '[projects.plain]\npath = "plain"\n'
            '[projects.private-plain]\npath = "private-plain"\nnote = "private: no project here"\n',
        )
        self.assertEqual(json.loads(self.overview("--json"))["projects"], [])

    def test_unusable_git_without_config_is_omitted_with_or_without_a_map(self):
        (self.tmp / "broken" / ".git").mkdir(parents=True)
        code, out, err = run_cli("status", "--project", str(self.tmp))
        self.assertEqual((code, out), (1, ""))
        self.assertIn(MESSAGE, err)
        workspace(self.tmp, '[projects.broken]\npath = "broken"\n')
        self.assertEqual(json.loads(self.overview("--json"))["projects"], [])

    def test_overview_finds_config_that_exists_only_on_the_records_branch(self):
        root = project(self.tmp / "recipes", "Recorded next")
        git(root, "switch", "-qc", "feature")
        git(root, "rm", "-q", "sk8r.toml")
        git(root, "commit", "-qm", "Remove config from the working branch")
        (root / "TODO.md").write_bytes(pulse.seed_section("# Plan\n", "Pulse", "Working next").encode())
        discovered = json.loads(self.overview("--json"))["projects"]
        self.assertEqual([(row["name"], row["next"]) for row in discovered], [("recipes", "Recorded next")])
        workspace(self.tmp, '[projects.recipes]\npath = "recipes"\n')
        self.assertEqual(json.loads(self.overview("--json"))["projects"], discovered)

    def test_counts_use_claims_open_one_offs_and_the_correct_records_source(self):
        root = project(self.tmp / "recipes")
        plan = root / "TODO.md"
        in_progress = ("- stale entry that should be ignored", "- another stale entry")

        def write_plan(next_line, claims, one_offs):
            text = "\n".join(pulse.render_section(in_progress, next_line, one_offs))
            plan.write_bytes(f"# Plan\n\n## Pulse\n{text}\n## Phase 1: Work\n{claims}".encode())

        claim = "- [ ] M1 Add filters · `assigned_to: sol` · `branch: phase-1-filters`\n"
        write_plan("Committed next", claim, (("o1", "Write notes", False), ("o2", "Done", True)))
        git(root, "add", "TODO.md")
        git(root, "commit", "-qm", "Record the claim and one-offs")
        write_plan("Working next", claim, ())
        handoff = root / "HANDOFF.md"
        handoff.write_text("## Issue 1: Open issue\n## Issue 2: Also open\n", encoding="utf-8")
        working = json.loads(self.overview("--json"))["projects"][0]
        self.assertEqual((working["items"], working["next"], working["handoff"]), (2, "Working next", "2 left"))
        git(root, "switch", "-qc", "feature")
        handoff.write_text("Read these ideas", encoding="utf-8")
        committed = json.loads(self.overview("--json"))["projects"][0]
        self.assertEqual(
            (committed["items"], committed["next"], committed["handoff"]), (3, "Committed next", "read it")
        )
        handoff.write_text("## Issue 1: Settled\n- **Status:** Done\n- **Result:** Saved\n", encoding="utf-8")
        self.assertIsNone(json.loads(self.overview("--json"))["projects"][0]["handoff"])
        handoff.write_bytes(b"\xff")
        self.assertIsNone(json.loads(self.overview("--json"))["projects"][0]["handoff"])

    def test_names_and_next_are_printable_bounded_lines(self):
        project(self.tmp / "recipes", "next\u2028line\x1b" + "Y" * 120)
        name = json.dumps("name\n\x1b" + "X" * 50)
        workspace(self.tmp, f'[projects.recipes]\npath = "recipes"\nname = {name}\n')
        data = json.loads(self.overview("--json"))["projects"][0]
        self.assertEqual(data["name"], "name" + "X" * 35 + "…")
        self.assertEqual(data["next"], "nextline" + "Y" * 91 + "…")
        self.assertTrue(data["name"].isprintable() and data["next"].isprintable())
        self.assertEqual(len(self.overview().splitlines()), 3)

    def test_timeout_is_a_row_and_does_not_prevent_other_projects_from_showing(self):
        project(self.tmp / "slow")
        project(self.tmp / "quick")
        workspace(self.tmp, '[projects.slow]\npath = "slow"\n[projects.quick]\npath = "quick"\n')
        from sk8r.overview import read_pulse

        def read(root, deadline, **options):
            if root.name == "slow":
                raise TimeoutError
            return read_pulse(root, deadline, **options)

        with mock.patch("sk8r.overview.read_pulse", side_effect=read):
            rows = json.loads(self.overview("--json"))["projects"]
        self.assertEqual([row["name"] for row in rows], ["slow", "quick"])
        self.assertEqual(rows[0]["error"], "reading timed out")
        self.assertEqual(rows[1]["items"], 1)

    def test_projects_of_another_account_are_read_on_windows_only(self):
        project(self.tmp / "recipes")
        blog = project(self.tmp / "travel blog", "Choose the photos")
        git(blog, "switch", "-qc", "feature")  # Its plan is then read from the records branch.
        git(blog, "rm", "-q", "TODO.md", "sk8r.toml")
        git(blog, "commit", "-qm", "Remove the plan from the step")
        # GitHub's machines trust every folder in Git's system settings. An empty value clears that list.
        settings = self.tmp / "gitconfig"
        original = Path(os.environ["GIT_CONFIG_GLOBAL"]).read_bytes() + b"\n[safe]\n\tdirectory =\n"
        settings.write_bytes(original)
        mapped = '[projects.recipes]\npath = "recipes"\n[projects.blog]\npath = "travel blog"\n'
        # Git's own test switch: every repository counts as owned by someone else.
        with mock.patch.dict(os.environ, GIT_TEST_ASSUME_DIFFERENT_OWNER="1", GIT_CONFIG_GLOBAL=str(settings)):
            for with_map in (False, True):
                if with_map:
                    workspace(self.tmp, mapped)
                with self.subTest(with_map=with_map):
                    if sys.platform == "win32":
                        rows = json.loads(self.overview("--json"))["projects"]
                        self.assertEqual(
                            [row.get("next") for row in rows], ["Add the search page", "Choose the photos"]
                        )
                    else:
                        self.assertNotIn("Choose the photos", run_cli("status", "--project", str(self.tmp))[1])
            code, out, err = run_cli("status", "--project", str(self.tmp / "recipes"))
            self.assertEqual((code, out), (1, ""))
            self.assertIn("safe.directory", err)
        self.assertEqual(settings.read_bytes(), original)
        self.assertNotIn(b"safe", (blog / ".git" / "config").read_bytes())

    def test_other_git_failures_never_lead_to_trust(self):
        root = project(self.tmp / "recipes")
        (root / ".git" / "HEAD").write_text("broken", encoding="utf-8")
        from sk8r.overview import read_git

        with mock.patch("sk8r.overview.read_git", side_effect=read_git) as reads:
            row = json.loads(self.overview("--json"))["projects"][0]
        self.assertEqual(row["error"], "Git could not read the project")
        self.assertEqual([call.kwargs for call in reads.call_args_list], [{}])

    def test_files_git_index_and_refs_are_unchanged(self):
        root = project(self.tmp / "recipes")
        workspace(self.tmp, '[projects.recipes]\npath = "recipes"\n')
        (root / "TODO.md").write_text("# Staged plan\n", encoding="utf-8")
        git(root, "add", "TODO.md")
        (root / "TODO.md").write_text("# Working plan\n", encoding="utf-8")

        def files():
            return {path.relative_to(self.tmp): path.read_bytes() for path in self.tmp.rglob("*") if path.is_file()}

        before = files()
        row = json.loads(self.overview("--json"))["projects"][0]
        self.assertIsNone(row["next"])
        self.assertIn("Next: (none)", self.overview())
        self.assertEqual(files(), before)
