"""
Written by: Gemini 4 Helium
Reviewed by: Gemini 4 Helium, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/connection.md
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from sk8r.core import (
    EXTENSION_API_VERSION,
    CheckSpec,
    CommandSpec,
    Extension,
    MomentDecision,
    MomentSpec,
    Project,
    SafeFileWriter,
    UndoStore,
)


class _SampleAdapterTruck:
    def __init__(self, *, allow_actions: bool = True, fail_moment: bool = False) -> None:
        self.allow_actions = allow_actions
        self.fail_moment = fail_moment
        self.seen_payloads: list[dict[str, Any]] = []

    def extension(self, *, api_version: int = EXTENSION_API_VERSION) -> Extension:
        def mutate_payload(payload: dict[str, Any]) -> None:
            payload["mutated_by_first"] = True
            self.seen_payloads.append(dict(payload))

        def observe_payload(payload: dict[str, Any]) -> None:
            self.seen_payloads.append(dict(payload))
            if self.fail_moment:
                raise RuntimeError("moment boom")

        def gate(_payload: dict[str, Any]) -> MomentDecision:
            if not self.allow_actions:
                return MomentDecision(allowed=False, reason="blocked by truck policy")
            return MomentDecision(allowed=True)

        def fail_cmd(_args: tuple[str, ...]) -> str:
            raise ValueError("command boom")

        def echo_cmd(args: tuple[str, ...]) -> str:
            return f"truck:{','.join(args)}"

        return Extension(
            name="sample-truck",
            api_version=api_version,
            commands=(
                CommandSpec(name="truck.echo", summary="Echo input", handler=echo_cmd),
                CommandSpec(name="truck.fail", summary="Raise error", handler=fail_cmd),
            ),
            messages={"truck.ready": "Truck ready: {name}"},
            checks=(CheckSpec(code="truck.ok", title="Sample truck check", run=lambda _ctx: {}),),
            moments=(
                MomentSpec(moment="after_action", handler=mutate_payload),
                MomentSpec(moment="after_action", handler=observe_payload),
                MomentSpec(moment="before_action", handler=gate),
            ),
        )


class AdapterAndBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()
        self.state = Path(self._tmp.name) / "state"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_external_adapter_fixture_contract(self) -> None:
        project = Project(self.root, state_dir=self.state)
        bad_truck = _SampleAdapterTruck()
        self.assertFalse(project.connection.register(bad_truck.extension(api_version=EXTENSION_API_VERSION + 1)))
        self.assertEqual(project.connection.commands(), ())
        self.assertTrue(project.connection.failures())

        truck = _SampleAdapterTruck(allow_actions=True, fail_moment=True)
        self.assertTrue(project.connection.register(truck.extension()))
        self.assertEqual(project.catalogue.render("truck.ready", name="demo"), "Truck ready: demo")
        self.assertEqual(project.connection.run_command("truck.echo", ("ok",)), "truck:ok")

        with self.assertRaises(ValueError):
            project.connection.run_command("truck.fail", ("boom",))

        original = {"path": "notes.txt"}
        project.connection.dispatch_moment("after_action", original)
        self.assertNotIn("mutated_by_first", original)
        self.assertEqual(len(truck.seen_payloads), 2)
        self.assertTrue(truck.seen_payloads[0]["mutated_by_first"])
        self.assertNotIn("mutated_by_first", truck.seen_payloads[1])
        self.assertTrue(any(f.stage == "moment:after_action" for f in project.connection.failures()))

        decision_ok = project.connection.dispatch_before_action({"path": "notes.txt"})
        self.assertTrue(decision_ok.allowed)

        denying_project = Project(self.root, state_dir=self.state)
        denying_truck = _SampleAdapterTruck(allow_actions=False)
        self.assertTrue(denying_project.connection.register(denying_truck.extension()))
        decision_no = denying_project.connection.dispatch_before_action({"path": "notes.txt"})
        self.assertFalse(decision_no.allowed)
        self.assertEqual(decision_no.reason, "blocked by truck policy")

    def test_undo_last_good_fallback_dedup_and_dry_run_order(self) -> None:
        writer = SafeFileWriter(self.root, state_dir=self.state)
        store_a = UndoStore(self.root, state_dir=self.state, writer=writer)
        receipt = writer.write_text("note.txt", "hello")
        first = store_a.record_receipt(receipt)
        self.assertIsNotNone(first)
        self.assertIsNone(store_a.record_receipt(receipt))

        store_b = UndoStore(self.root, state_dir=self.state, writer=writer)
        duplicate = store_b.record_receipt(receipt)
        self.assertIsNone(duplicate)

        plan = store_a.plan_undo()
        called = False

        def confirm(_p: object) -> bool:
            nonlocal called
            called = True
            return False

        dry = store_a.apply_undo(plan, confirmed=False, confirm_fn=confirm, dry_run=True)
        self.assertFalse(called)
        self.assertFalse(dry.cancelled)
        self.assertTrue(all(outcome.reason for outcome in dry.outcomes))
        self.assertTrue((self.root / "note.txt").exists())

        last_good_lines = store_a.last_good_file.read_text(encoding="utf-8").splitlines()
        valid_entry = json.loads(last_good_lines[0])
        store_a.history_file.write_text("{broken-primary-json\n", encoding="utf-8")
        store_a.last_good_file.write_text(
            json.dumps(valid_entry) + "\n{broken-last-good-json\n",
            encoding="utf-8",
        )
        active, damaged = store_a.load_active_records()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].record_id, receipt.record_id)
        self.assertEqual(len(damaged), 1)


if __name__ == "__main__":
    unittest.main()
