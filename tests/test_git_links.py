"""Private Git records are per worktree and all command side effects wait for link checks."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli, symlink_or_skip

from sk8r.config import load_config
from sk8r.git import PrivateLinkError, private_path, run_git
from sk8r.journal import write_file
from sk8r.verify import verify_tab


class GitStorageTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "project")
        self.storage = self.root / ".git/sk8r"
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        self.sentinel = self.outside / "keep"
        self.sentinel.write_bytes(b"original")

    def link(self, relative):
        path = self.storage / relative
        path.parent.mkdir(exist_ok=True)
        symlink_or_skip(self, path, self.outside)
        return path

    def refused(self, path, *args):
        code, out, err = run_cli(*args, "--project", str(self.root))
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"{path} is a link; sk8r does not write through links", err, out)
        self.assertEqual(list(self.outside.iterdir()), [self.sentinel])
        self.assertEqual(self.sentinel.read_bytes(), b"original")

    def configure(self):
        cmd = [sys.executable, "-c", "from pathlib import Path; Path('ran').touch()"]
        config = self.root / "sk8r.toml"
        config.write_text(
            'schema_version=1\n[project]\nname="test"\n[[run.dev.tabs]]\ntitle="app"\n'
            f'commands={json.dumps([cmd])}\ncheck_url="http://127.0.0.1:49177/"\n'
            f'[[run.dev.setup]]\ndescription="setup"\ncommands={json.dumps([cmd])}\n',
            encoding="utf-8",
        )

    def test_pack_init_and_undo_refuse_before_any_changes(self):
        for relative in ("", "journal"):
            with self.subTest(relative=relative):
                link = self.link(relative)
                self.refused(link, "pack", "init", "--yes", "--hook")
                self.refused(link, "undo", "--yes")
                self.assertEqual(list(self.root.iterdir()), [self.root / ".git"])
                self.assertFalse((self.root / ".git/hooks/pre-commit").exists())
                self.assertFalse((self.storage / "journal.json").exists())
                link.unlink()

    def test_setup_refuses_before_trust_or_commands(self):
        self.configure()
        for relative in ("", "journal", "setup"):
            with self.subTest(relative=relative):
                link = self.link(relative)
                with patch("sk8r.trust.ensure") as approve:
                    self.refused(link, "setup", "dev", "--yes")
                approve.assert_not_called()
                self.assertFalse((self.root / "ran").exists())
                self.assertFalse((self.storage / "journal.json").exists())
                link.unlink()

    def test_verify_refuses_before_trust_or_probe(self):
        self.configure()
        for relative in ("", "setup", "verify"):
            with self.subTest(relative=relative):
                link = self.link(relative)
                with patch("sk8r.trust.ensure") as approve, patch("sk8r.verify.listening") as listening:
                    self.refused(link, "verify", "dev", "--tab", "app")
                approve.assert_not_called()
                listening.assert_not_called()
                link.unlink()

    def test_verify_writer_checks_log_folder_before_creating_log(self):
        self.configure()
        config = load_config(self.root)
        self.link("verify")
        with (
            patch("sk8r.verify.start_findings", return_value=[]),
            patch("sk8r.verify.listening", return_value=False),
            self.assertRaises(PrivateLinkError),
        ):
            verify_tab(config, "dev", None, "app")
        self.assertEqual(list(self.outside.iterdir()), [self.sentinel])
        self.assertFalse((self.root / "ran").exists())

    def test_run_checks_later_setup_and_verify_before_writing_buttons(self):
        self.configure()
        self.commit_base()
        for relative in ("setup", "verify"):
            with self.subTest(relative=relative):
                link = self.link(relative)
                self.refused(link, "run", "--yes", "--t3", "file")
                self.assertFalse((self.root / "t3.json").exists())
                self.assertFalse((self.root / "ran").exists())
                self.assertFalse((self.storage / "journal.json").exists())
                link.unlink()

    def test_undo_checks_older_private_destination_before_removing_newer_file(self):
        setup = self.storage / "setup"
        setup.mkdir(parents=True)
        write_file(self.root, setup / "dev-0.json", None, b"{}", command="sk8r setup")
        project_file = self.root / "newer"
        write_file(self.root, project_file, None, b"keep", command="sk8r setup")
        index = self.storage / "journal.json"
        before = index.read_bytes()
        setup.rename(self.tmp / "saved setup")
        link = self.link("setup")
        self.refused(link, "undo", "--yes")
        self.assertEqual(index.read_bytes(), before)
        self.assertEqual(project_file.read_bytes(), b"keep")

    def commit_base(self):
        run_git(
            ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "base"],
            self.root,
        )

    def junction(self, path, target):
        subprocess.run(["cmd", "/d", "/c", "mklink", "/j", str(path), str(target)], check=True, capture_output=True)
        self.addCleanup(path.rmdir)

    def check_linked_git_dir(self, make_link):
        self.commit_base()
        git_dir = self.root / ".git"
        relocated = git_dir.rename(self.tmp / "git-data")
        make_link(git_dir, relocated)

        project = ("--project", str(self.root))
        code, out, err = run_cli("pack", "init", "--yes", *project)
        self.assertEqual(code, 0, out + err)
        self.assertTrue((relocated / "sk8r/journal.json").is_file())
        self.assertTrue((self.root / "TODO.md").is_file())
        code, out, err = run_cli("status", "--json", *project)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("notes-unread", [warning["code"] for warning in json.loads(out)["warnings"]])
        code, out, err = run_cli("undo", "--yes", *project)
        self.assertEqual(code, 0, out + err)
        self.assertFalse((self.root / "TODO.md").exists())

        self.storage.rename(self.tmp / "saved-records")
        make_link(self.storage, self.outside)
        self.refused(self.storage, "pack", "init", "--yes")
        self.assertFalse((self.root / "TODO.md").exists())

    def test_linked_git_directory_accepts_only_unlinked_private_storage(self):
        self.check_linked_git_dir(lambda path, target: symlink_or_skip(self, path, target))

    @skipUnless(os.name == "nt", "Windows junction")
    def test_junction_git_directory_accepts_only_unlinked_private_storage(self):
        self.check_linked_git_dir(self.junction)

    def test_gitfile_in_linked_worktree_keeps_its_own_evidence(self):
        self.commit_base()
        worktree = self.tmp / "second"
        run_git(["worktree", "add", "--detach", str(worktree)], self.root)
        self.assertTrue((worktree / ".git").is_file())
        expected = Path(run_git(["rev-parse", "--absolute-git-dir"], worktree).strip()) / "sk8r"
        for name in ("journal.json", "journal", "setup", "verify", "briefs.json"):
            self.assertEqual(private_path(worktree, name), expected / name)
        target = worktree / "hello"
        target.write_bytes(b"before")
        write_file(worktree, target, b"before", b"after", command="test")
        self.assertTrue((expected / "journal.json").is_file())
        self.assertEqual(run_cli("undo", "--yes", "--project", str(worktree))[0], 0)
        self.assertEqual(target.read_bytes(), b"before")
        self.assertFalse(self.storage.exists())

    @skipUnless(os.name == "nt", "Windows junction")
    def test_junction_refused_even_without_symlink_privilege(self):
        self.storage.mkdir()
        junction = self.storage / "journal"
        self.junction(junction, self.outside)
        with self.assertRaisesRegex(PrivateLinkError, "sk8r does not write through links"):
            private_path(self.root, "journal/saved")
        self.refused(junction, "pack", "init", "--yes")
