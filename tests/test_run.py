"""Compatibility for positional launch invocations."""

import unittest

from support import run_cli


class RunNoticeTests(unittest.TestCase):
    def test_positional_launch_moved(self):
        for args in (("dev",), ("dev", "phone")):
            code, out, err = run_cli("run", *args)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("launching moved to sk8r start " + " ".join(args), err)
