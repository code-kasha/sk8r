import codecs
import json
from pathlib import Path
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli

from sk8r import share
from sk8r.tomlwriter import toml_string


class ShareTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "project")
        self.config = self.root / "sk8r.toml"
        self.defaults = self.tmp / "user" / "defaults.toml"
        self.destination = self.tmp / "export"
        self.home = self.tmp / "LocalPerson"
        for patch in (
            mock.patch("sk8r.share.Path.home", return_value=self.home),
            mock.patch("sk8r.share.getpass.getuser", return_value="localaccount"),
            mock.patch("sk8r.share.socket.gethostname", return_value="Local-Machine"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def declare(self, *files, extra=""):
        include = ", ".join(toml_string(name) for name in files)
        self.config.write_text(
            f'schema_version = 1\n[project]\nname = "lists"\nkind = "general"\n[share]\ninclude = [{include}]\n{extra}',
            encoding="utf-8",
        )

    def source(self, name: str, content: str | bytes) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    def cli(self, *args, json_result=True):
        argv = ["--defaults", str(self.defaults), "share", "--project", str(self.root)]
        if json_result:
            argv.append("--json")
        return run_cli(*argv, *map(str, args))

    def test_previews_and_writes_only_declared_scrubbed_files(self):
        self.declare("inventory/mods.csv")
        raw = (
            codecs.BOM_UTF8
            + (
                f"Mod,café\r\nProfile,{self.home.as_posix()}/mods\r\n"
                "Owner,LOCALACCOUNT\r\nHost,local-machine\r\nName,localaccounting\r\n"
            ).encode()
        )
        source = self.source("inventory/mods.csv", raw)
        self.source("unlisted.txt", "leave this alone")
        code, out, err = self.cli("--to", self.destination, "--dry-run")
        self.assertEqual((code, err), (0, ""))
        plan = json.loads(out)
        self.assertFalse(plan["done"])
        self.assertEqual(
            plan["files"], [{"path": "inventory/mods.csv", "replacements": {"home": 1, "user": 1, "machine": 1}}]
        )
        self.assertFalse(self.destination.exists())

        code, out, err = self.cli("--to", self.destination, "--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(json.loads(out)["done"])
        expected = (
            codecs.BOM_UTF8
            + ("Mod,café\r\nProfile,<home>/mods\r\nOwner,<user>\r\nHost,<machine>\r\nName,localaccounting\r\n").encode()
        )
        self.assertEqual((self.destination / "inventory/mods.csv").read_bytes(), expected)
        self.assertEqual(source.read_bytes(), raw)
        self.assertFalse((self.destination / "unlisted.txt").exists())
        report = (self.destination / "README.md").read_text(encoding="utf-8")
        self.assertIn("1 <home>, 1 <machine>, 1 <user>", report)
        self.assertNotIn(str(self.home), report)

    def test_confirmation_and_default_user_folder(self):
        self.declare("list.txt")
        self.source("list.txt", "hello")
        code, out, _ = self.cli()
        self.assertEqual(code, 1)
        self.assertIn("confirmation required", json.loads(out)["error"])
        self.assertFalse(self.defaults.parent.exists())
        code, out, _ = self.cli("--yes")
        self.assertEqual(code, 0)
        path = Path(json.loads(out)["path"])
        self.assertEqual(path.parent, self.defaults.parent / "share" / "lists")
        self.assertEqual((path / "list.txt").read_bytes(), b"hello")

    def test_rejects_secret_names_and_literal_secrets_without_printing_values(self):
        self.declare("list.txt", ".env.example", "note.json", "key.txt", "cloud.txt")
        self.source("list.txt", "safe")
        self.source(".env.example", "")
        self.source("note.json", '{"clientSecret": "test-opaque-value"}')
        self.source("key.txt", "-----BEGIN OPENSSH PRIVATE KEY-----")
        self.source("cloud.txt", "AKIA" + "A" * 16)
        code, out, err = self.cli("--yes", "--to", self.destination)
        self.assertEqual((code, err), (1, ""))
        message = json.loads(out)["error"]
        for match in (".env.example", "note.json", "literal password", "private key block", "cloud access key"):
            self.assertIn(match, message)
        self.assertNotIn("test-opaque-value", out)
        self.assertFalse(self.destination.exists())

    def test_allows_environment_references_but_rejects_binary(self):
        self.declare("list.txt")
        source = self.source("list.txt", 'password = ${PASSWORD}\ntoken = process.env.TOKEN\nsecret = ""\n')
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 0, out)
        source.write_bytes(b"before\0after")
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("must be text", json.loads(out)["error"])

    def test_scrubs_decoded_json_strings_and_preserves_other_bytes(self):
        self.declare("inventory.JSON")
        account = "RenéLocal"
        machine = "Tést-Machine"
        owner = json.dumps(account)
        host = json.dumps(machine)
        path = json.dumps(str(self.home / "mods"))
        source = f'{{\r\n  "owner": {owner}, "machine": {host}, "path": {path},\r\n  "weight": 2.00, "public": "\u00e9"\r\n}}\r\n'
        raw = codecs.BOM_UTF8 + source.encode("utf-8")
        original = self.source("inventory.JSON", raw)
        with (
            mock.patch("sk8r.share.getpass.getuser", return_value=account),
            mock.patch("sk8r.share.socket.gethostname", return_value=machine),
        ):
            code, out, err = self.cli("--yes", "--to", self.destination)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(json.loads(out)["files"][0]["replacements"], {"home": 1, "user": 1, "machine": 1})
        exported = (self.destination / "inventory.JSON").read_bytes()
        expected = source.replace(owner, '"<user>"').replace(host, '"<machine>"')
        expected = expected.replace(path, json.dumps(str(self.home / "mods").replace(str(self.home), "<home>")))
        self.assertEqual(exported, codecs.BOM_UTF8 + expected.encode("utf-8"))
        self.assertEqual(json.loads(exported)["owner"], "<user>")
        self.assertEqual(original.read_bytes(), raw)

    def test_refuses_escaped_json_secrets_without_echoing_them(self):
        self.declare("inventory.json", "notes.json")
        self.source("inventory.json", r'{"client\u0053ecret": "test-opaque-value"}')
        self.source("notes.json", json.dumps({"notes": "listed:\n" + "AKIA" + "A" * 16}))
        code, out, _ = self.cli("--yes", "--to", self.destination)
        self.assertEqual(code, 1)
        self.assertIn("literal password, secret or token assignment", out)
        self.assertIn("cloud access key", out)
        self.assertNotIn("test-opaque-value", out)
        self.assertFalse(self.destination.exists())

    def test_json_refuses_invalid_input_and_key_collisions(self):
        self.declare("inventory.json")
        for source, problem in (
            ('{"owner":', "must be valid JSON"),
            ('{"weight": NaN}', "must be valid JSON"),
            ('{"maximum": Infinity}', "must be valid JSON"),
            ('{"minimum": -Infinity}', "must be valid JSON"),
            ('{"localaccount": 1, "<user>": 2}', "distinct JSON keys"),
        ):
            with self.subTest(problem=problem):
                self.source("inventory.json", source)
                code, out, _ = self.cli("--yes", "--to", self.destination)
                self.assertEqual(code, 1)
                self.assertIn(problem, out)
                self.assertFalse(self.destination.exists())

    def test_refuses_private_directory_even_if_its_declaration_overlaps_project(self):
        private = self.root / "private"
        self.declare(
            "private/list.txt", extra=f"[folders.hidden]\npath = {toml_string(str(private))}\nprivate = true\n"
        )
        self.source("private/list.txt", "personal")
        code, out, _ = self.cli("--yes", "--to", self.destination)
        self.assertEqual(code, 1)
        self.assertIn("inside a private folder", json.loads(out)["error"])
        self.assertFalse(self.destination.exists())

    def test_refuses_link_inside_project(self):
        self.declare("link.txt")
        original = self.source("list.txt", "safe")
        try:
            (self.root / "link.txt").symlink_to(original)
        except OSError:
            self.skipTest("creating symlinks requires additional permissions")
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("symbolic links", json.loads(out)["error"])

    def test_refuses_unsafe_destination_and_keeps_existing_export(self):
        self.declare("list.txt")
        self.source("list.txt", "hello")
        self.destination.mkdir()
        (self.destination / "existing").write_bytes(b"keep")
        for target in (self.root / "export", self.destination):
            code, out, _ = self.cli("--yes", "--to", target)
            self.assertEqual(code, 1, out)
        self.assertFalse((self.root / "export").exists())
        self.assertEqual((self.destination / "existing").read_bytes(), b"keep")

    def test_revalidates_input_after_confirmation(self):
        self.declare("list.txt")
        file = self.source("list.txt", "version one")

        def approve(_args):
            file.write_bytes(b"version two")
            return True

        with mock.patch.object(share, "_approve", side_effect=approve):
            code, _, err = self.cli("--to", self.destination, json_result=False)
        self.assertEqual(code, 1)
        self.assertIn("plan changed during approval", err)
        self.assertFalse(self.destination.exists())

    def test_refuses_names_that_leak_identifiers(self):
        self.declare("localaccount_notes.txt")
        self.source("localaccount_notes.txt", "safe")
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("local identifier", out)
        self.assertNotIn("localaccount", out)

    def test_retains_declared_readme_and_names_report_separately(self):
        self.declare("Readme.md", "README.share-1.md/list.txt")
        self.source("Readme.md", "original")
        self.source("README.share-1.md/list.txt", "safe")
        code, out, _ = self.cli("--yes", "--to", self.destination)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.destination / "Readme.md").read_bytes(), b"original")
        self.assertEqual(json.loads(out)["readme"], "README.share-2.md")
        self.assertTrue((self.destination / "README.share-2.md").is_file())

    def test_default_destination_refuses_path_like_project_names(self):
        self.declare("list.txt")
        self.source("list.txt", "safe")
        config = self.config.read_text(encoding="utf-8").replace('name = "lists"', 'name = "../../elsewhere"')
        self.config.write_text(config, encoding="utf-8")
        code, out, _ = self.cli("--yes")
        self.assertEqual(code, 1)
        self.assertIn("specify a destination with --to", out)
        self.assertFalse(self.defaults.parent.exists())
        self.assertEqual(self.cli("--yes", "--to", self.destination)[0], 0)

    def test_config_rejects_non_relative_and_empty_selection(self):
        for name in ("../outside.txt", "C:/outside.txt", ""):
            with self.subTest(name=name):
                self.declare(name)
                code, out, _ = self.cli("--dry-run")
                self.assertEqual(code, 1)
                self.assertIn("share.include[1]", out)
        self.declare()
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("non-empty array", out)
