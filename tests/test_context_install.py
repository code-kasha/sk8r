import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from sk8r import context_cache, context_install, journal
from sk8r.cli import main
from sk8r.safewrite import SafeWriteError


class ContextInstallTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="sk8r context install ")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "é project"
        self.project.mkdir()
        self.nested = self.project / "nested"
        self.nested.mkdir()
        subprocess.run(["git", "init", "-q", str(self.project)], check=True, capture_output=True)
        self.claude_home = self.base / "Claude settings"
        self.codex_home = self.base / "Codex settings"
        self.claude_home.mkdir()
        self.codex_home.mkdir()
        self.global_files = (self.claude_home / "settings.json", self.codex_home / "hooks.json")
        for path in self.global_files:
            path.write_bytes(b'{"global": true}\n')
        env = patch.dict(
            os.environ,
            {
                "CLAUDE_CONFIG_DIR": str(self.claude_home),
                "CODEX_HOME": str(self.codex_home),
                "LOCALAPPDATA": str(self.base / "state"),
                "XDG_STATE_HOME": str(self.base / "state"),
            },
        )
        env.start()
        self.addCleanup(env.stop)

    def target(self, tool: str) -> Path:
        return self.project / context_install._TARGETS[tool]

    def run_command(self, action: str, tool: str, *options: str) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["context", action, tool, "--project", str(self.nested), *options])
        for path in self.global_files:
            self.assertEqual(path.read_bytes(), b'{"global": true}\n')
        return code, out.getvalue(), err.getvalue()

    def test_add_and_remove_only_sk8r_hook(self) -> None:
        other_group = {"matcher": "", "hooks": [{"type": "command", "command": "user-hook", "timeout": 5}]}
        for tool in ("claude", "codex"):
            with self.subTest(tool=tool):
                target = self.target(tool)
                target.parent.mkdir()
                original = {"unrelated": {"value": "é"}, "hooks": {"UserPromptSubmit": [other_group], "Stop": []}}
                target.write_bytes(json.dumps(original, indent=2).replace("\n", "\r\n").encode("utf-8"))
                code, output, error = self.run_command("install", tool, "--yes")
                self.assertEqual((code, error), (0, ""))
                if tool == "codex":
                    for step in ("approve the project trust", "/hooks", "trust that hook", "version 0.1.16"):
                        self.assertIn(step, output)
                raw = target.read_bytes()
                self.assertIn(b"\r\n", raw)
                installed = json.loads(raw)
                self.assertEqual(installed["hooks"]["Stop"], [])
                self.assertEqual(installed["hooks"]["UserPromptSubmit"][0], other_group)
                self.assertEqual(installed["hooks"]["SessionStart"], [context_install._group(tool, "SessionStart")])
                self.assertEqual(installed["hooks"]["SessionStart"][0]["matcher"], "^(startup|compact)$")
                self.assertEqual(installed["unrelated"], original["unrelated"])
                handler = installed["hooks"]["UserPromptSubmit"][1]["hooks"][0]
                self.assertEqual(handler["timeout"], 1)
                self.assertIs(handler["async"], False)
                if tool == "claude":
                    self.assertEqual((handler["command"], handler["args"]), ("sk8r-context-hook", ["claude"]))
                else:
                    self.assertEqual(handler["command"], "sk8r-context-hook codex")
                self.assertEqual(self.run_command("install", tool, "--yes")[0], 0)
                self.assertEqual(target.read_bytes(), raw)
                installed["unrelated"]["value"] = "updated after installation"
                target.write_text(json.dumps(installed), encoding="utf-8")
                self.assertEqual(self.run_command("remove", tool, "--yes")[0], 0)
                original["unrelated"]["value"] = "updated after installation"
                self.assertEqual(json.loads(target.read_bytes()), original)
                raw = target.read_bytes()
                self.assertEqual(self.run_command("remove", tool, "--yes")[0], 0)
                self.assertEqual(target.read_bytes(), raw)
        self.assertEqual(len(journal.read(self.project)[1]), 4)

    def test_upgrade_keeps_legacy_prompt_hook_and_unrelated_startup_handler(self) -> None:
        target = self.target("claude")
        target.parent.mkdir()
        legacy = context_install._group("claude")
        other = {"matcher": "startup", "hooks": [{"type": "command", "command": "user-startup"}]}
        prior = {"hooks": {"UserPromptSubmit": [legacy], "SessionStart": [other]}}
        target.write_bytes(json.dumps(prior).encode())
        self.assertEqual(self.run_command("install", "claude", "--yes")[0], 0)
        hooks = json.loads(target.read_bytes())["hooks"]
        self.assertEqual(hooks["UserPromptSubmit"], [legacy])
        self.assertEqual(hooks["SessionStart"], [other, context_install._group("claude", "SessionStart")])
        self.assertEqual(self.run_command("remove", "claude", "--yes")[0], 0)
        self.assertEqual(json.loads(target.read_bytes()), {"hooks": {"SessionStart": [other]}})

    def test_preview_decline_and_undo(self) -> None:
        target = self.target("claude")
        code, out, err = self.run_command("install", "claude", "--dry-run", "--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(".claude/settings.local.json", out)
        self.assertIn("sk8r-context-hook", out)
        self.assertFalse(target.parent.exists())
        self.assertFalse(context_cache.state_directory().exists())
        self.assertEqual(journal.read(self.project), (None, []))
        with patch("sys.stdin", StringIO()):
            self.assertEqual(self.run_command("install", "claude")[0], 1)
        self.assertFalse(target.parent.exists())
        self.assertEqual(self.run_command("install", "claude", "--yes")[0], 0)
        raw = target.read_bytes()
        code, out, err = self.run_command("remove", "claude", "--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Remove", out)
        self.assertEqual(target.read_bytes(), raw)
        self.assertEqual(self.run_command("remove", "claude", "--yes")[0], 0)
        with redirect_stdout(StringIO()):
            self.assertEqual(journal.undo(self.project, yes=True), 0)
        self.assertFalse(target.exists())

    def test_update_remove_and_undo_startup_only_hooks(self) -> None:
        for tool in ("claude", "codex"):
            with self.subTest(tool=tool):
                target = self.target(tool)
                target.parent.mkdir()
                prompt = context_install._group(tool)
                legacy = {**context_install._group(tool, "SessionStart"), "matcher": "^startup$"}
                other = {"matcher": "resume", "hooks": [{"type": "command", "command": "user-resume"}]}
                original = {"hooks": {"UserPromptSubmit": [prompt], "SessionStart": [legacy, other]}}
                raw = json.dumps(original).encode()
                target.write_bytes(raw)
                self.assertEqual(self.run_command("install", tool, "--dry-run")[0], 0)
                self.assertEqual(target.read_bytes(), raw)
                self.assertEqual(self.run_command("install", tool, "--yes")[0], 0)
                hooks = json.loads(target.read_bytes())["hooks"]
                self.assertEqual(hooks["SessionStart"], [context_install._group(tool, "SessionStart"), other])
                with redirect_stdout(StringIO()):
                    self.assertEqual(journal.undo(self.project, yes=True), 0)
                self.assertEqual(target.read_bytes(), raw)
                self.assertEqual(self.run_command("remove", tool, "--yes")[0], 0)
                self.assertEqual(json.loads(target.read_bytes()), {"hooks": {"SessionStart": [other]}})
                with redirect_stdout(StringIO()):
                    self.assertEqual(journal.undo(self.project, yes=True), 0)
                self.assertEqual(target.read_bytes(), raw)

    def test_install_builds_the_selected_cache_in_private_state(self) -> None:
        logs = self.claude_home / "projects" / "sample-project"
        logs.mkdir(parents=True)
        now = datetime.now(UTC)
        assistant = {
            "type": "assistant",
            "entrypoint": "t3-code",
            "message": {"model": "example", "usage": {"input_tokens": 260000}, "content": "secret prompt"},
        }
        records = []
        for index in range(3):
            records.extend(
                (
                    assistant,
                    {
                        "type": "system",
                        "subtype": "compact_boundary",
                        "timestamp": (now - timedelta(minutes=index)).isoformat(),
                        "compactMetadata": {"trigger": "auto", "preTokens": 260000 + index},
                    },
                )
            )
        (logs / "private-session.jsonl").write_text(
            "".join(json.dumps(line) + "\n" for line in records), encoding="utf-8"
        )
        self.assertEqual(self.run_command("install", "claude", "--yes")[0], 0)
        cache = context_cache.cache_file("claude").read_text(encoding="utf-8")
        data = json.loads(cache)
        self.assertEqual(len(data), 1)
        self.assertEqual(next(iter(data.values()))["point"], 260000)
        for private in ("secret prompt", "private-session", str(self.base), "sample-project", "example", "t3-code"):
            self.assertNotIn(private, cache)
        self.assertFalse(context_cache.cache_file("codex").exists())

    def test_refuses_invalid_duplicate_and_modified_hook_config(self) -> None:
        target = self.target("codex")
        target.parent.mkdir()
        modified = context_install._group("codex")
        modified["hooks"][0]["timeout"] = 3
        exact = context_install._group("codex")
        for bad in (
            b"",
            b"{",
            b'{"hooks": {}, "hooks": {}}',
            b'{"hooks": {"UserPromptSubmit": {}}}',
            b'{"hooks": {"UserPromptSubmit": [{"hooks": [42]}]}}',
            b'{"hooks": null}',
            b'{"setting": NaN}',
            b"[]",
            json.dumps({"hooks": {"UserPromptSubmit": [modified]}}).encode(),
            json.dumps({"hooks": {"UserPromptSubmit": [exact, exact]}}).encode(),
            json.dumps({"hooks": {"Stop": [exact]}}).encode(),
        ):
            with self.subTest(data=bad):
                target.write_bytes(bad)
                for action in ("install", "remove"):
                    self.assertEqual(self.run_command(action, "codex", "--yes")[0], 1)
                    self.assertEqual(target.read_bytes(), bad)
        self.assertEqual(journal.read(self.project), (None, []))

    def test_refuses_concurrent_edit_even_after_yes(self) -> None:
        target = self.target("claude")
        target.parent.mkdir()
        changed = b'{"other writer": "keep this"}\n'
        for action in ("install", "remove"):
            with self.subTest(action=action):
                data = {"hooks": {"UserPromptSubmit": [context_install._group("claude")]}} if action == "remove" else {}
                target.write_text(json.dumps(data), encoding="utf-8")

                @contextmanager
                def lock_after_edit(_: Path) -> Iterator[None]:
                    target.write_bytes(changed)
                    yield

                with patch("sk8r.context_install.locked", lock_after_edit):
                    code, _, error = self.run_command(action, "claude", "--yes")
                self.assertEqual(code, 1)
                self.assertIn("changed while", error)
                self.assertEqual(target.read_bytes(), changed)
        self.assertEqual(journal.read(self.project), (None, []))

    def test_refuses_hard_links_and_project_directory_as_global_home(self) -> None:
        target = self.target("codex")
        target.parent.mkdir()
        with patch.dict(os.environ, {"CODEX_HOME": str(target.parent)}):
            self.assertEqual(self.run_command("install", "codex", "--yes")[0], 1)
        os.link(self.global_files[1], target)
        code, _, error = self.run_command("install", "codex", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("hard-linked", error)

    def test_restores_settings_if_undo_history_cannot_be_recorded(self) -> None:
        target = self.target("codex")
        with patch("sk8r.journal.record", side_effect=OSError("journal is full")):
            code, _, error = self.run_command("install", "codex", "--yes")
            self.assertEqual(code, 1)
            self.assertIn("original settings were restored", error)
            self.assertFalse(target.parent.exists())
            target.parent.mkdir()
            original = b'{"description": "keep this"}\n'
            target.write_bytes(original)
            self.assertEqual(self.run_command("install", "codex", "--yes")[0], 1)
            self.assertEqual(target.read_bytes(), original)
        self.assertEqual(journal.read(self.project), (None, []))

    def test_refuses_linked_targets_and_directories(self) -> None:
        target = self.target("codex")
        try:
            target.parent.symlink_to(self.codex_home, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.assertEqual(self.run_command("install", "codex", "--yes")[0], 1)
        if os.name == "nt":
            target.parent.rmdir()
        else:
            target.parent.unlink()
        target.parent.mkdir()
        target.symlink_to(self.global_files[1])
        self.assertEqual(self.run_command("install", "codex", "--yes")[0], 1)

    def test_agy_install_remove_undo_preserves_other_hooks_and_checks_scope(self) -> None:
        target = self.project / ".agents" / "hooks.json"
        fake_home = self.base / "home"
        with patch.object(Path, "home", return_value=fake_home):
            target.parent.mkdir()
            other = {"custom-hook": {"PreToolUse": [{"matcher": "run_command", "hooks": [{"command": "echo hi"}]}]}}
            original = (json.dumps(other, indent=2) + "\n").encode("utf-8")
            target.write_bytes(original)

            code, out, err = self.run_command("install", "agy", "--dry-run")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("sk8r-context", out)
            self.assertEqual(target.read_bytes(), original)

            code, _, err = self.run_command("install", "agy", "--yes")
            self.assertEqual((code, err), (0, ""))
            installed = json.loads(target.read_bytes())
            self.assertEqual(installed["custom-hook"], other["custom-hook"])
            self.assertEqual(
                installed["sk8r-context"],
                {"SessionStart": [{"type": "command", "command": "sk8r-context-hook agy", "timeout": 1}]},
            )
            self.assertEqual(context_install.hook_status(self.project, "agy"), "current")

            # Undo restores the exact original file.
            self.assertEqual(journal.undo(self.project, yes=True), 0)
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(context_install.hook_status(self.project, "agy"), "missing")

            # Install then remove preserves custom-hook.
            self.assertEqual(self.run_command("install", "agy", "--yes")[0], 0)
            self.assertEqual(self.run_command("remove", "agy", "--yes")[0], 0)
            self.assertEqual(json.loads(target.read_bytes()), other)

            # Scope check refuses writing when ~/.gemini/config overlaps project hook directory.
            overlap_home = self.base / "overlap-home"
            (overlap_home / ".gemini" / "config").mkdir(parents=True)
            with patch.object(Path, "home", return_value=overlap_home), self.assertRaises(SafeWriteError):
                context_install._check_scope("agy", overlap_home / ".gemini" / "config" / "hooks.json")

            # Changed hook is refused.
            target.parent.mkdir(exist_ok=True)
            target.write_text(json.dumps({"sk8r-context": {"SessionStart": [{"command": "sk8r-context-hook agy"}]}}))
            self.assertEqual(self.run_command("install", "agy", "--yes")[0], 1)
