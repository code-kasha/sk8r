"""
Written by: GPT-6.3 Astra, Gemini 4 Neon
Reviewed by: Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.core.errors import SettingsError, UnsafePathError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.settings.store import SettingsStore
from sk8r.guard.commands import check_command
from sk8r.guard.models import GuardDecision
from sk8r.trucks.antigravity.payload import extract_target_paths
from sk8r.trucks.antigravity.truck import AntigravityTruck
from sk8r.trucks.claude.truck import ClaudeTruck
from sk8r.trucks.codex.truck import CodexTruck
from sk8r.trucks.shared.events import Blocked, Event, Moment
from sk8r.trucks.shared.explanations import (
    _NEXT_STEPS,
    Refusal,
    from_blocked,
    from_decision,
    safe_target,
    unavailable,
    unsafe_target,
)
from sk8r.trucks.shared.protected_files import GUARD_FILES, is_guard_path
from sk8r.trucks.shared.targets import WriteTarget
from sk8r.trucks.shared.writes import ModelClaim, refuse_writes

_POLICY = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.lead]
model = "m1"

[teammates.retired]
model = "old-model"
active = false
"""


def _git_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, "init", "-q"], cwd=root, check=True, capture_output=True)
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    subprocess.run(["git", *identity, "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", *identity, "commit", "-q", "-m", "policy"], cwd=root, check=True, capture_output=True)
    return root


class ExplanationTests(unittest.TestCase):
    def test_only_verified_fields_reach_the_reason(self) -> None:
        for path in ("/private", "C:/private", "../private", "a/\nprivate", "private" * 50):
            error = Blocked(
                "Unsafe.",
                message_id="guard.unsafe_target",
                details={"target": path, "raw": "private"},
            )
            refusal = from_blocked(error)
            self.assertEqual(refusal.rule, "unsafe_target")
            self.assertNotIn("private", refusal.text())
        for key, category, expected in (
            ("unavailable", "guard_unavailable", "could not check this action"),
            ("invalid_reply", "invalid_reply", "returned an invalid reply"),
        ):
            refusal = from_blocked(Blocked("private", message_id=f"guard.{key}"))
            self.assertEqual(refusal.category, category)
            self.assertIn(expected, refusal.text())
            self.assertNotIn("private", refusal.text())
        unknown = from_blocked(Blocked("Custom block", message_id="guard.unregistered_custom"))
        self.assertEqual(unknown.message_id, "guard.denied")
        self.assertNotIn("Custom block", unknown.text())
        decision = GuardDecision(False, "tampered_policy", "private", next_step="private")
        refusal = from_decision(decision)
        self.assertEqual(refusal.message_id, "guard.tampered_policy")
        self.assertEqual(refusal.category, "policy_denied")
        self.assertNotIn("private", refusal.text())
        unlisted = from_decision(GuardDecision(False, "unlisted_model", "private"))
        self.assertEqual(unlisted.message_id, "guard.unlisted_model")
        self.assertEqual(unavailable("codex").category, "guard_unavailable")

    def test_private_targets_and_model_names_stay_out_of_chat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _git_repo(Path(tmp) / "repo")
            for path in (".env", "private/key.pem"):
                ref = refuse_writes([WriteTarget(root, path, root / path)], ModelClaim(("m1",)))
                assert ref is not None
                text = ref.text("Write")
                self.assertIn("[guard.never_create]", text)
                self.assertEqual(".env" in text, path == ".env")
                for private in ("private", "key.pem", "*.pem"):
                    self.assertNotIn(private, text)
            ref = refuse_writes([WriteTarget(root, "a.py", root / "a.py")], ModelClaim(("unknown",)))
            assert ref is not None
            self.assertNotIn("lead", ref.text())
            self.assertNotIn("unknown", ref.text())
            inactive = refuse_writes([WriteTarget(root, "a.py", root / "a.py")], ModelClaim(("old-model",)))
            self.assertEqual(inactive, ref)
            nested = Blocked("Denied", message_id="guard.never_create", details={"target": "private/key.pem"})
            self.assertNotIn("key.pem", from_blocked(nested, custom=True).text())

    def test_earlier_denials_preserve_nested_privacy_and_legacy_model_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _git_repo(Path(tmp) / "repo")
            target = WriteTarget(root, "private/key.pem", root / "private/key.pem")
            legacy = ModelClaim(("unknown",), ("No model.", "Update it."))
            visible = WriteTarget(root, "src/app.py", root / "src/app.py")
            ref = refuse_writes([visible], legacy)
            assert ref is not None
            self.assertIn("for `src/app.py`", ref.text())
            for claim in (legacy, ModelClaim(("old-model",)), ModelClaim(())):
                refusal = refuse_writes([target], claim)
                assert refusal is not None
                self.assertEqual(refusal.message_id, "guard.unlisted_model" if claim.names else "guard.missing_model")
                self.assertIsNone(refusal.target)
            (root / "sk8r.toml").write_text(_POLICY + "\n# changed\n", encoding="utf-8")
            for path in (target, visible):
                refusal = refuse_writes([path], legacy)
                assert refusal is not None
                self.assertEqual(refusal.message_id, "guard.tampered_policy")
                self.assertIsNone(refusal.target)

    def test_catalogue_parity_and_override_isolation(self) -> None:
        cat = MessageCatalogue()
        guard_ids = {key for key in cat.known_ids() if key.startswith("guard.")}
        self.assertEqual(guard_ids, set(_NEXT_STEPS))
        for gid in sorted(guard_ids):
            rule = gid.removeprefix("guard.")
            rendered = from_decision(GuardDecision(False, rule, "private")).text("Action", 594)
            self.assertIn(f"[{gid}]", rendered)
            self.assertIn(cat.render_for_log(gid), rendered)
        with tempfile.TemporaryDirectory() as tmp:
            root = _git_repo(Path(tmp) / "repo")
            ref = refuse_writes([WriteTarget(root, "a.py", root / "a.py")], ModelClaim(("other",)))
            assert ref is not None
            self.assertEqual(ref.reason, cat.render_for_log("guard.unlisted_model"))
        store = SettingsStore()
        with self.assertRaisesRegex(SettingsError, "cannot be overridden"):
            store.load(user_data={"messages": {"guard.never_create": "override"}}, project_data={})

    def test_safe_target_allows_verified_spaces_and_nfd(self) -> None:
        self.assertEqual(safe_target("release notes.txt"), "release notes.txt")
        self.assertEqual(safe_target("docs/release notes.txt"), "docs/release notes.txt")
        self.assertEqual(safe_target("cafe\u0301.py"), "caf\u00e9.py")
        for bad in (
            " lead.txt",
            "trail.txt ",
            "a  b.txt",
            "a\tb.txt",
            "a\u00a0b.txt",
            "a\u2028b.txt",
            "a`b.txt",
            "a[guard.ok]",
            "a/b.",
            "../x",
            "a\u202eb",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(safe_target(bad))

    def test_shortening_and_block_after_preserve_guidance(self) -> None:
        text = Refusal("x" * 900, "Review it.", target="src/app.py").text(limit=490)
        self.assertLessEqual(len(text), 490)
        self.assertIn("for `src/app.py`", text)
        self.assertIn("... Review it. Agent: stop", text)
        tight = Refusal("reason", "S" * 199, message_id="guard.denied", agent_guidance="G" * 300).text(
            "Command", 494
        )
        self.assertLessEqual(len(tight), 494)
        self.assertIn("Agent: stop, report this, and don't work around it.", tight)
        for base in (CodexTruck, ClaudeTruck, AntigravityTruck):
            sub = type(
                f"_{base.__name__}Blocked",
                (base,),
                {"read_event": lambda self, payload: (_ for _ in ()).throw(Blocked("X" * 700, message_id="guard.unsafe_target"))},
            )
            truck = sub()
            out = io.StringIO()
            truck.main(io.BytesIO(b"{}"), out, io.StringIO(), [])
            body = json.loads(out.getvalue() or "{}")
            reason = body.get("hookSpecificOutput", {}).get("permissionDecisionReason") or body.get("reason", "")
            with self.subTest(truck=base.__name__):
                self.assertLessEqual(len(reason), truck.max_reason_chars)
                self.assertTrue(reason.startswith("sk8r: [guard.unsafe_target]"), reason)
                self.assertTrue(reason.endswith("Agent: stop, report this, and don't work around it."), reason)

    def test_control_sanitization_and_also_refuse(self) -> None:
        dirty = "line1\x1b[31mRED\x1b[0m\x1bPdcspayload\x1b\\\u202e\u2028line2\nline3\tindented"
        self.assertEqual(sanitize_display_text(dirty), "line1RED line2 line3 indented")
        for hidden in (
            "\x9d52;c;SYNTH_SECRET\x9c",
            "\x90SYNTH_SECRET\x9c",
            "\x98A\x07SYNTH_SECRET\x9c",
            "\x1bXA\x07SYNTH_SECRET\x1b\\",
            "\x98A\x1b[31mSYNTH_SECRET\x9c",
            "\x1b]0;A\x1b[31mSYNTH_SECRET\x07",
            "\x1b[38:2:1:2:3m",
            "\u061c",
        ):
            with self.subTest(hidden=hidden):
                self.assertEqual(sanitize_display_text(hidden), "")
        unsafe_guidance = Refusal("No period", "step", agent_guidance="Stop\x1b[31m\u202e\nNOW").text("Write", 494)
        self.assertNotIn("\x1b", unsafe_guidance)
        self.assertNotIn("\u202e", unsafe_guidance)
        self.assertIn("No period. step.", unsafe_guidance)
        with tempfile.TemporaryDirectory() as tmp:
            root = _git_repo(Path(tmp) / "repo")
            for custom in ("", "   ", "\x1b[38:2:1:2:3m\u061c"):
                sub = type(f"_Refuse_{len(custom)}", (ClaudeTruck,), {"also_refuse": lambda self, ev, c=custom: c})
                payload = json.dumps({
                    "hook_event_name": "PreToolUse", "tool_name": "Write",
                    "tool_input": {"file_path": str(root / "a.py")}, "cwd": str(root), "model": "m1",
                }).encode()
                out = io.StringIO()
                self.assertEqual(sub().main(io.BytesIO(payload), out, io.StringIO(), []), 0)
                reason = json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertIn("[guard.denied]", reason)
                self.assertIn("The guard denied this action.", reason)
        ask_reason = (ClaudeTruck().ask(Event(Moment.BEFORE_TOOL)).body or {})["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("[guard.missing_model]", ask_reason)
        self.assertIn("Agent: stop", ask_reason)

    def test_command_rules_and_builtin_unsafe_paths(self) -> None:
        with self.assertRaises(UnsafePathError) as ctx:
            extract_target_paths({"Path": ""})
        self.assertIn("Path", unsafe_target(ctx.exception).text())
        with self.assertRaises(UnsafePathError) as codex_ctx:
            CodexTruck().session_root(Event(Moment.BEFORE_TOOL, folder="relative"))
        self.assertIn("absolute working directory", unsafe_target(codex_ctx.exception).text())
        with tempfile.TemporaryDirectory() as tmp:
            root = _git_repo(Path(tmp) / "repo")
            for cmd in ("rm -f .claude/settings.json", 'git rm -f ".claude/*"'):
                dec = check_command(cmd, shell="bash", cwd=root, project_root=root, protected_files=GUARD_FILES, is_guard_path=is_guard_path)
                self.assertEqual((dec.code, dec.rule), ("protected_command_target", "guard_file"))
                self.assertIn("controls the guard", from_decision(dec).text("Command", 494))
            d_empty = check_command('if false; then d=build; fi; rm -rf "$d"/*', shell="bash", cwd=root, project_root=root)
            self.assertIn("${var:?}", from_decision(d_empty).text("Command", 494))
            for sh, cmd, expected_rule in (
                ("bash", "mv note.txt x.txt", "unclear_folder_bash"),
                ("powershell", "Move-Item note.txt x.txt", "unclear_folder"),
                ("cmd", "del note.txt", "unclear_folder"),
            ):
                dec = check_command(cmd, shell=sh, cwd=root, project_root=root, cwd_known=False)
                self.assertEqual(dec.rule, expected_rule)
                rendered = from_decision(dec).text("Command", 494)
                for bad in ("rm -rf", "Remove-Item", "Set-Location"):
                    self.assertNotIn(bad, rendered)
                self.assertIn("Confirm the working directory", rendered)
            alias = root / "alias.txt"
            os.link(root / "sk8r.toml", alias)
            ref = refuse_writes([WriteTarget(root, "alias.txt", alias)], ModelClaim(("m1",)))
            assert ref is not None
            self.assertIn("show the owner", ref.text("Write", 494))
            self.assertNotIn("sk8r.toml", ref.text("Write", 494))
