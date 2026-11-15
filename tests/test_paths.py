import subprocess
import sys
import unittest
from pathlib import PurePosixPath

from support import TempDirTestCase, symlink_or_skip

from sk8r.paths import PathError, resolve_inside, validate_relative


class ValidateRelativeTests(unittest.TestCase):
    def test_accepts_and_normalizes_relative_paths(self):
        cases = {
            "backend": PurePosixPath("backend"),
            "frontend/package.json": PurePosixPath("frontend/package.json"),
            "./frontend//src/": PurePosixPath("frontend/src"),
            ".": PurePosixPath("."),
            "./": PurePosixPath("."),
            "dir with spaces/ünïcode": PurePosixPath("dir with spaces/ünïcode"),
            "..hidden/file..": PurePosixPath("..hidden/file.."),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(validate_relative(raw), expected)

    def test_rejects_unsafe_paths(self):
        cases = {
            "": "empty",
            "   ": "empty",
            "/etc": "absolute",
            "//server/share": "absolute",
            "C:/Windows": "drive",
            "c:relative": "drive",
            "back\\end": "forward slashes",
            "\\\\server\\share": "forward slashes",
            "..": "'..'",
            "a/../b": "'..'",
            "a/..": "'..'",
            "a\0b": "NUL",
        }
        for raw, fragment in cases.items():
            with self.subTest(raw=raw):
                with self.assertRaises(PathError) as caught:
                    validate_relative(raw)
                self.assertIn(fragment, str(caught.exception))


class ResolveInsideTests(TempDirTestCase):
    def test_resolves_existing_and_missing_paths_inside(self):
        (self.tmp / "backend").mkdir()
        self.assertEqual(resolve_inside(self.tmp, PurePosixPath("backend")), self.tmp / "backend")
        self.assertEqual(resolve_inside(self.tmp, PurePosixPath("missing/file")), self.tmp / "missing" / "file")
        self.assertEqual(resolve_inside(self.tmp, PurePosixPath(".")), self.tmp)

    def test_rejects_link_leading_outside(self):
        root = self.tmp / "repo"
        outside = self.tmp / "outside"
        root.mkdir()
        outside.mkdir()
        symlink_or_skip(self, root / "escape", outside)
        with self.assertRaises(PathError):
            resolve_inside(root, PurePosixPath("escape"))
        with self.assertRaises(PathError):
            resolve_inside(root, PurePosixPath("escape/deeper"))

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows-only")
    def test_rejects_windows_junction_leading_outside(self):
        root = self.tmp / "repo"
        outside = self.tmp / "outside"
        root.mkdir()
        outside.mkdir()
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(root / "escape"), str(outside)],
            capture_output=True,
            check=False,
        )
        if made.returncode != 0:
            self.skipTest("could not create a directory junction")
        with self.assertRaises(PathError):
            resolve_inside(root, PurePosixPath("escape/deeper"))

    def test_accepts_link_staying_inside(self):
        (self.tmp / "real").mkdir()
        symlink_or_skip(self, self.tmp / "alias", self.tmp / "real")
        self.assertEqual(resolve_inside(self.tmp, PurePosixPath("alias")), self.tmp / "real")


if __name__ == "__main__":
    unittest.main()
