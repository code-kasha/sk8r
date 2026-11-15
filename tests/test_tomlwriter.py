import tomllib
import unittest
from typing import Any

from sk8r.tomlwriter import dump_profiles, toml_key, toml_string

AWKWARD = [
    "",
    "plain",
    "double \"quotes\" and 'single'",
    "back\\slash C:\\Users\\name\\",
    "tab\there, newline\nhere, return\rhere",
    "controls \x00 \x01 \x08 \x0c \x1f \x7f \x85 \x9f",
    "separators \u2028 and \u2029",
    "ünïcode, 日本語, emoji 🎉",
    "{braces} {{doubled}} # not a comment",
    '"""',
    "'''",
    "\\u0041 stays literal",
    "  leading and trailing spaces  ",
    "--flag=value",
]


class StringTests(unittest.TestCase):
    def test_strings_round_trip(self):
        for value in AWKWARD:
            with self.subTest(value=value):
                written = toml_string(value)
                self.assertEqual(tomllib.loads(f"key = {written}")["key"], value)

    def test_strings_stay_on_one_line_and_keep_readable_text(self):
        for value in AWKWARD:
            written = toml_string(value)
            self.assertEqual(len(written.splitlines()), 1, written)
            self.assertFalse(any(ord(char) < 0x20 or ord(char) == 0x7F for char in written), written)
        self.assertEqual(toml_string("ünï 日本"), '"ünï 日本"')
        self.assertEqual(toml_string('a"b\\c\n'), '"a\\"b\\\\c\\n"')
        self.assertEqual(toml_string("\x00\x7f"), '"\\u0000\\u007F"')

    def test_keys(self):
        self.assertEqual(toml_key("dev-2_x"), "dev-2_x")
        for key in ["has space", "dotted.key", 'quote"d', "ünï", ""]:
            with self.subTest(key=key):
                self.assertEqual(tomllib.loads(f"{toml_key(key)} = 1"), {key: 1})

    def test_rejects_values_that_are_not_strings(self):
        with self.assertRaises(TypeError):
            not_a_string: Any = 8000
            toml_string(not_a_string)


class ProfileTests(unittest.TestCase):
    def test_round_trip_of_every_shape(self):
        run = {
            "dev": {
                "description": AWKWARD[2],
                "requires": ["frontend/package.json", "dir with spaces/ünï"],
                "hint": AWKWARD[4],
                "tabs": [
                    {"title": "backend", "dir": "backend", "commands": [["a", "b"], ["c", AWKWARD[3], ""]]},
                    {"title": "app", "commands": [["pnpm", "web"]]},
                ],
                "variants": {
                    "phone": {
                        "description": AWKWARD[7],
                        "replace": {"backend": [["x"], ["y", AWKWARD[5]]], "app": [["z"]]},
                    },
                    "bare": {"replace": {"app": [[AWKWARD[8]]]}},
                },
            },
            "empty-lists": {"requires": [], "tabs": [{"title": "t", "commands": [["only"]]}], "variants": {}},
            "minimal": {"tabs": [{"title": "t", "commands": [["one"], ["two"], ["three"]]}]},
        }
        text = dump_profiles(run)
        self.assertEqual(tomllib.loads(text), {"run": run})
        self.assertTrue(text.endswith('"three"],\n]\n'))
        self.assertNotIn("\r", text)

    def test_every_awkward_string_as_an_argument(self):
        run = {"p": {"tabs": [{"title": "t", "commands": [[value] for value in AWKWARD]}]}}
        self.assertEqual(tomllib.loads(dump_profiles(run)), {"run": run})

    def test_canonical_layout(self):
        run = {
            "dev": {
                "description": "Two tabs",
                "requires": ["app/package.json"],
                "tabs": [
                    {"title": "api", "dir": "api", "commands": [["uv", "run", "migrate"], ["uv", "run", "serve"]]},
                    {"title": "app", "dir": "app", "commands": [["pnpm", "dev"]]},
                ],
                "variants": {"lan": {"description": "On the network", "replace": {"app": [["pnpm", "dev", "--host"]]}}},
            }
        }
        self.assertEqual(
            dump_profiles(run),
            """\
[run.dev]
description = "Two tabs"
requires = ["app/package.json"]

[[run.dev.tabs]]
title = "api"
dir = "api"
commands = [
  ["uv", "run", "migrate"],
  ["uv", "run", "serve"],
]

[[run.dev.tabs]]
title = "app"
dir = "app"
commands = [["pnpm", "dev"]]

[run.dev.variants.lan]
description = "On the network"

[run.dev.variants.lan.replace]
app = [["pnpm", "dev", "--host"]]
""",
        )

    def test_unexpected_data_is_a_programming_error(self):
        for run in [
            {"p": {"tabs": [{"title": "t", "commands": [["a"]], "extra": 1}]}},
            {"p": {"port": "8000"}},
            {"p": {"requires": "not-a-list"}},
            {"p": "not-a-table"},
        ]:
            with self.subTest(run=run), self.assertRaises(TypeError):
                dump_profiles(run)


if __name__ == "__main__":
    unittest.main()
