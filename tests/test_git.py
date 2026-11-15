import os
import unittest
from unittest import mock

from support import TempDirTestCase, init_repo

from sk8r import git
from sk8r.git import GitError, find_root


class FindRootTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        # Stop Git from discovering a repository above the temporary folder.
        patcher = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_finds_root_from_root_and_subfolder(self):
        root = init_repo(self.tmp / "repo")
        nested = root / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(find_root(root), root)
        self.assertEqual(find_root(nested), root)

    def test_handles_spaces_and_unicode_in_paths(self):
        root = init_repo(self.tmp / "my répo with spaces")
        self.assertEqual(find_root(root), root)

    def test_outside_a_repository_is_an_error(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        with self.assertRaises(GitError) as caught:
            find_root(plain)
        self.assertIn("not inside a Git repository", str(caught.exception))

    def test_missing_folder_and_file_are_errors(self):
        with self.assertRaises(GitError) as caught:
            find_root(self.tmp / "missing")
        self.assertIn("does not exist", str(caught.exception))
        a_file = self.tmp / "file.txt"
        a_file.write_text("x", encoding="utf-8")
        with self.assertRaises(GitError) as caught:
            find_root(a_file)
        self.assertIn("not a folder", str(caught.exception))

    def test_missing_git_is_an_error_not_empty_output(self):
        with (
            mock.patch.object(git.subprocess, "run", side_effect=FileNotFoundError("git")),
            self.assertRaises(GitError) as caught,
        ):
            find_root(self.tmp)
        self.assertIn("not installed", str(caught.exception))

    def test_failed_command_is_an_error(self):
        root = init_repo(self.tmp / "repo")
        with self.assertRaises(GitError) as caught:
            git.run_git(["rev-parse", "--verify", "HEAD"], root)  # no commits yet
        self.assertIn("failed", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
