"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/code/core/setup.md
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sk8r.core.connection import (
    EXTENSION_API_VERSION,
    CheckSpec,
    CommandSpec,
    CoreConnection,
    Extension,
    GuideTopic,
    MomentDecision,
    MomentSpec,
)
from sk8r.core.errors import (
    ConfirmationRequiredError,
    SafetyLooseningError,
    SetupDriftError,
    SetupError,
    UnsafePathError,
)
from sk8r.core.settings import SettingSpec, SettingsStore
from sk8r.core.setup import PlannedAction, SetupEngine, SetupStep


class SetupAndConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()
        self.state = Path(self._tmp.name) / "state"
        self.engine = SetupEngine(self.root, state_dir=self.state)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_one_go_setup_drift_binding_local_mode_and_external_permission(self) -> None:
        plan = self.engine.plan_setup(mode="project", guard_choice="strict", project_name="demo")
        with self.assertRaises(ConfirmationRequiredError):
            self.engine.apply_setup(plan)

        other_engine = SetupEngine(Path(self._tmp.name) / "other", state_dir=Path(self._tmp.name) / "other-state")
        with self.assertRaises(SetupError):
            other_engine.apply_setup(plan, confirmed=True)

        (self.root / "TODO.md").write_text("# Human edit after plan\n", encoding="utf-8")
        with self.assertRaises(SetupDriftError):
            self.engine.apply_setup(plan, confirmed=True)
        (self.root / "TODO.md").unlink()

        res = self.engine.apply_setup(
            self.engine.plan_setup(mode="project", guard_choice="strict", project_name="demo"), confirmed=True
        )
        self.assertEqual(len(res.applied), 3)
        self.assertTrue(self.engine.plan_setup(mode="project", guard_choice="strict", project_name="demo").is_empty)

        with self.assertRaises(SafetyLooseningError):
            self.engine.plan_setup(mode="project", guard_choice="soft", project_name="demo")

        local_root = Path(self._tmp.name) / "local_proj"
        local_root.mkdir()
        with self.assertRaises(UnsafePathError):
            SetupEngine(local_root).plan_setup(mode="local", guard_choice="strict")

        ext_file = Path(self._tmp.name) / "external.json"
        local_engine = SetupEngine(local_root, state_dir=Path(self._tmp.name) / "local_state")
        local_engine.register_step(
            SetupStep(
                "tool.cfg",
                "tool",
                "External",
                lambda _: [
                    PlannedAction(
                        "tool.cfg", "tool", "Write hook", "external_write", external_path=ext_file, content=b"{}\n"
                    )
                ],
            )
        )
        ext_plan = local_engine.plan_setup(mode="local", guard_choice="strict")
        with self.assertRaises(SetupError):
            local_engine.apply_setup(ext_plan, confirmed=True, allow_external=True)

        allowed_engine = SetupEngine(
            local_root,
            state_dir=Path(self._tmp.name) / "local_state",
            user_data={"safety": {"allow_external_writes": True}},
        )
        allowed_engine.register_step(
            SetupStep(
                "tool.cfg",
                "tool",
                "External",
                lambda _: [
                    PlannedAction(
                        "tool.cfg", "tool", "Write hook", "external_write", external_path=ext_file, content=b"{}\n"
                    )
                ],
            )
        )
        ext_plan2 = allowed_engine.plan_setup(mode="local", guard_choice="strict")
        with self.assertRaises(SetupError):
            allowed_engine.apply_setup(ext_plan2, confirmed=True, allow_external=False)
        allowed_engine.apply_setup(ext_plan2, confirmed=True, allow_external=True)
        self.assertEqual(ext_file.read_bytes(), b"{}\n")
        self.assertEqual(list(local_root.iterdir()), [])

    def test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables(self) -> None:
        store = SettingsStore()
        store.register(SettingSpec("custom", "tag", "str", "", "Tag", owner="custom-ext"))
        engine = SetupEngine(
            self.root, state_dir=self.state, settings=store, user_data={"safety": {"guard_level": "off"}}
        )
        cfg = self.root / "sk8r.toml"
        original_crlf = (
            "# Top comment\r\n"
            "schema_version = 1  # schema\r\n\r\n"
            "[project]\r\n"
            'name = "demo"  # keep\r\n'
            'kind = "code"  # change\r\n\r\n'
            "[custom]\r\n"
            'tag = "color #ff00aa \\"quoted # too\\""  # keep tag\r\n\r\n'
            "[safety]\r\n"
            'guard_level = "off"  # upgrade\r\n'
        )
        cfg.write_bytes(original_crlf.encode())

        plan = engine.plan_setup(mode="project", guard_choice="strict", project_kind="general")
        engine.apply_setup(plan, confirmed=True)
        updated = cfg.read_bytes()
        self.assertNotIn(b"\r\r\n", updated)
        text = updated.decode("utf-8")
        self.assertIn("# Top comment\r\n", text)
        self.assertIn('kind = "general"  # change\r\n', text)
        self.assertIn('guard_level = "strict"  # upgrade\r\n', text)
        self.assertIn('tag = "color #ff00aa \\"quoted # too\\""  # keep tag\r\n', text)

        inline = 'schema_version = 1\nproject = { name = "demo", kind = "code", mode = "project" }\n[safety]\nguard_level = "strict"\n'
        cfg.write_text(inline, encoding="utf-8")
        with self.assertRaises(SetupError):
            self.engine.plan_setup(mode="project", guard_choice="strict", project_kind="general")
        self.assertEqual(cfg.read_text(encoding="utf-8"), inline)

    def test_all_seven_extension_points_and_broken_extension_isolation(self) -> None:
        conn = CoreConnection(setup_engine=self.engine)
        seen: list[dict[str, object]] = []

        self.assertFalse(conn.load_factory("broken-load", lambda: (_ for _ in ()).throw(RuntimeError("boom"))))
        self.assertFalse(
            conn.register(
                Extension(
                    name="bad-moment",
                    commands=(CommandSpec("leaked", "No", lambda _: "no"),),
                    moments=(MomentSpec("not_real", lambda _: None),),
                )
            )
        )
        self.assertNotIn("leaked", [c.name for c in conn.commands()])

        broken_step = Extension(
            name="broken-step",
            setup_steps=(SetupStep("bad.s", "broken-step", "Bad", lambda _: (_ for _ in ()).throw(ValueError("bad"))),),
            moments=(MomentSpec("before_action", lambda _: 1 / 0),),
        )
        healthy = Extension(
            name="tiny",
            commands=(CommandSpec("hello", "Hi", lambda args: f"hello {' '.join(args)}"),),
            settings=(SettingSpec("tiny", "word", "str", "hi", "Word"),),
            messages={"tiny.01": "Tiny: {v}"},
            checks=(CheckSpec("T01", "Check", lambda ctx: {"ok": True, "ctx": ctx}),),
            setup_steps=(
                SetupStep(
                    "tiny.init",
                    "tiny",
                    "Init",
                    lambda _: [
                        PlannedAction(
                            "tiny.init", "tiny", "Marker", "write_file", relative_path="tiny.txt", content=b"ok\n"
                        )
                    ],
                ),
            ),
            moments=(MomentSpec("before_action", lambda p: seen.append(p) or "ok"),),
            guide_topic=GuideTopic("tiny", "Tiny", "Summary", "Content"),
        )
        self.assertTrue(conn.register(broken_step))
        self.assertTrue(conn.register(healthy))

        self.assertEqual(conn.run_command("hello", ["world"]), "hello world")
        self.assertEqual(conn.settings.load(project_data={"tiny": {"word": "hey"}}).get("tiny", "word"), "hey")
        self.assertEqual(conn.catalogue.render("tiny.01", v="ok"), "Tiny: ok")
        self.assertEqual(conn.checks()[0].run({"x": 1})["ok"], True)
        self.assertEqual(conn.guide_topics()[0].slug, "tiny")
        self.assertEqual(conn.dispatch_moment("before_action", {"op": "t"}), [("tiny", "ok")])
        self.assertEqual(seen, [{"op": "t"}])

        plan = self.engine.plan_setup(mode="project", guard_choice="strict")
        self.assertEqual(len(plan.failures), 1)
        self.engine.apply_setup(plan, confirmed=True)
        self.assertEqual((self.root / "tiny.txt").read_bytes(), b"ok\n")
        self.assertIn("broken-step", [f.name for f in conn.failures()])

    def test_extension_api_version_and_fail_closed_before_action(self) -> None:
        conn = CoreConnection()
        self.assertEqual(EXTENSION_API_VERSION, 1)
        self.assertFalse(conn.register(Extension(name="future", api_version=99)))
        self.assertTrue(
            conn.register(
                Extension(
                    name="guard-ext",
                    moments=(
                        MomentSpec(
                            "before_action",
                            lambda p: MomentDecision(allowed=False, reason="blocked")
                            if p.get("deny")
                            else MomentDecision(allowed=True),
                        ),
                    ),
                )
            )
        )
        self.assertTrue(conn.dispatch_before_action({"deny": False}).allowed)
        denied = conn.dispatch_before_action({"deny": True})
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.owner, "guard-ext")

        conn.register(
            Extension(
                name="crash-ext",
                moments=(MomentSpec("before_action", lambda _: (_ for _ in ()).throw(RuntimeError("oops"))),),
            )
        )
        crashed = conn.dispatch_before_action({"deny": False})
        self.assertFalse(crashed.allowed)
        self.assertEqual(crashed.owner, "crash-ext")


if __name__ == "__main__":
    unittest.main()
