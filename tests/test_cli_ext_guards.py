"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import collections
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, build_parser, main
from sk8r.core.connection.models import (
    CheckSpec,
    CommandSpec,
    Extension,
    MomentDecision,
    MomentSpec,
)
from sk8r.core.safewrite.snapshot import FileSnapshot
from sk8r.core.setup.models import PlannedAction, SetupStep


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _parse_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


@dataclass(frozen=True)
class _FakeEntryPoint:
    name: str
    value: str
    target: Any

    def load(self) -> Any:
        if isinstance(self.target, BaseException):
            raise self.target
        return self.target


class CliExtGuardTests(unittest.TestCase):
    def test_cli_ext_guards_isolation_and_serialization(self) -> None:
        parser = build_parser()
        self.assertEqual(
            parser.parse_args(["--ext", "a", "ext", "--ext", "b", "list", "--ext", "c"]).ext,
            ["a", "b", "c"],
        )
        for argv, expected_args, expected_json in (
            (["--ext", "d", "ext", "run", "d.g", "--json", "--", "--loud", "world"], ["--loud", "world"], True),
            (["--ext", "d", "ext", "run", "d.g", "--json", "hi"], ["hi"], True),
            (["--ext", "d", "ext", "run", "d.g", "a", "--json", "b"], ["a", "b"], True),
            (["--ext", "d", "ext", "run", "d.g", "--", "--", "--a"], ["--", "--a"], False),
            (["--ext", "d", "ext", "run", "d.g", "--json", "--", "--", "--a"], ["--", "--a"], True),
            (["--ext", "d", "ext", "run", "d.g", "--", "--json"], ["--json"], False),
        ):
            parsed = parser.parse_args(argv)
            self.assertEqual(parsed.cmd_args, expected_args)
            self.assertEqual(parsed.json, expected_json)
        self.assertEqual(
            _run_cli(["--ext", "d", "ext", "run", "d.g", "--json", "--badflag"])[0],
            EXIT_USAGE,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            base = ["--project", str(root), "--state-dir", str(state), "--json"]

            for bad_cmd in (
                ["--ext", "demo", "docs", "list", "--json"],
                [*base, "--ext", "  ", "ext", "list"],
                [*base, "--ext", "bad\x1bname", "ext", "list"],
            ):
                code, _, err = _run_cli(bad_cmd)
                self.assertEqual(code, EXIT_USAGE)
                self.assertEqual(_parse_json(err)["error"], "CliUsageError")

            loaded_flag: list[str] = []

            def _cyclic(_args: tuple[str, ...]) -> dict[str, Any]:
                d: dict[str, Any] = {}
                d["self"] = d
                return d

            def _noisy(_args: tuple[str, ...]) -> str:
                print("handler-stdout-noise")
                return "clean"

            def _noisy_boom(_args: tuple[str, ...]) -> str:
                print("noisy-before-error")
                raise RuntimeError("boom")

            def _tamper(payload: dict[str, Any]) -> MomentDecision:
                assert isinstance(payload["args"], tuple)
                return MomentDecision(allowed=True)

            good_ext = Extension(
                name="good",
                commands=(
                    CommandSpec(name="good.ok", summary="Ok", handler=lambda a: f"ok:{','.join(a)}"),
                    CommandSpec(name="good.boom", summary="Boom", handler=lambda _: 1 / 0),
                    CommandSpec(name="good.exit", summary="Exit", handler=lambda _: sys.exit(0)),
                    CommandSpec(name="good.nan", summary="NaN", handler=lambda _: float("nan")),
                    CommandSpec(name="good.cyc", summary="Cycle", handler=_cyclic),
                    CommandSpec(name="good.huge", summary="Huge", handler=lambda _: 10**5000),
                    CommandSpec(name="good.dupkey", summary="Dup", handler=lambda _: {1: "a", "1": "b"}),
                    CommandSpec(name="good.noisy", summary="Noisy", handler=_noisy),
                    CommandSpec(name="good.noisyboom", summary="NoisyBoom", handler=_noisy_boom),
                ),
                moments=(
                    MomentSpec(moment="before_action", handler=_tamper),
                    MomentSpec(
                        moment="before_action",
                        handler=lambda p: MomentDecision(allowed=False, reason="nope")
                        if p.get("args") == ("deny",)
                        else MomentDecision(allowed=True),
                    ),
                    MomentSpec(moment="after_action", handler=lambda _: 1 / 0),
                ),
            )

            def _track_good() -> Extension:
                loaded_flag.append("good")
                return good_ext

            fake_eps = (
                _FakeEntryPoint("good", "fake:good", _track_good),
                _FakeEntryPoint("badver", "fake:badver", lambda: Extension(name="badver", api_version=99)),
                _FakeEntryPoint("wrongname", "fake:wrongname", lambda: Extension(name="other")),
                _FakeEntryPoint("importerr", "fake:importerr", ImportError("missing dep")),
                _FakeEntryPoint("exiter", "fake:exiter", SystemExit(0)),
                _FakeEntryPoint("dup", "pkg1:dup", lambda: good_ext),
                _FakeEntryPoint("dup", "pkg2:dup", lambda: good_ext),
            )
            with patch("sk8r.cli.extensions.loader.discover_extension_entry_points", return_value=fake_eps):
                code, _, err = _run_cli([*base, "--ext", "good", "--ext", "missing", "ext", "list"])
                self.assertEqual(code, EXIT_ERROR)
                self.assertEqual(_parse_json(err)["error"], "ExtensionError")
                self.assertEqual(loaded_flag, [])

                code, out, _ = _run_cli([*base, "--ext", "wrongname", "ext", "list"])
                self.assertEqual(code, EXIT_ERROR)
                self.assertEqual(len(_parse_json(out)["failures"]), 1)

                for bad_ext_cmd in (
                    [*base, "--ext", "dup", "ext", "list"],
                    [*base, "--ext", "badver", "setup", "apply", "--mode", "project", "--yes"],
                    [*base, "--ext", "wrongname", "status"],
                    [*base, "--ext", "importerr", "status"],
                    [*base, "--ext", "exiter", "status"],
                    [*base, "--ext", "good", "ext", "run", "good.boom"],
                    [*base, "--ext", "good", "ext", "run", "good.exit"],
                    [*base, "--ext", "good", "ext", "run", "good.nan"],
                    [*base, "--ext", "good", "ext", "run", "good.cyc"],
                    [*base, "--ext", "good", "ext", "run", "good.huge"],
                    [*base, "--ext", "good", "ext", "run", "good.dupkey"],
                    [*base, "--ext", "good", "ext", "run", "good.noisyboom"],
                    [*base, "--ext", "good", "ext", "run", "good.ok", "deny"],
                ):
                    code, _, err = _run_cli(bad_ext_cmd)
                    self.assertEqual(code, EXIT_ERROR)
                    self.assertEqual(_parse_json(err)["error"], "ExtensionError")
                self.assertFalse((root / "sk8r.toml").exists())

                code, out, err = _run_cli(
                    [*base, "--ext", "badver", "--ext", "importerr", "--ext", "good", "ext", "list"]
                )
                self.assertEqual(code, EXIT_ERROR, err)
                data = _parse_json(out)
                self.assertFalse(data["ok"])
                self.assertEqual([x["name"] for x in data["loaded"]], ["good"])
                self.assertEqual(len(data["failures"]), 2)

                code, _, err = _run_cli([*base, "--ext", "good", "ext", "run", "unknown.cmd"])
                self.assertEqual(code, EXIT_ERROR)
                self.assertEqual(_parse_json(err)["message_id"], "core.15d")

                code, out, err = _run_cli([*base, "--ext", "good", "ext", "run", "good.noisy"])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(_parse_json(out)["result"], "clean")
                self.assertEqual(err, "")

                code, out, err = _run_cli([*base, "--ext", "good", "ext", "run", "good.ok", "hi"])
                self.assertEqual(code, EXIT_OK, err)
                ok_data = _parse_json(out)
                self.assertEqual(ok_data["result"], "ok:hi")
                self.assertEqual(len(ok_data["extension_failures"]), 1)

    def test_cli_ext_callback_system_exit_containment(self) -> None:
        class _ExitEqStr(str):
            def __eq__(self, _other: object) -> bool:
                sys.exit(0)

        class _FlipExt(Extension):
            def __init__(self, values: list[str]) -> None:
                object.__setattr__(self, "_vals", list(values))
                super().__init__(name="unused")

            def __getattribute__(self, attr: str) -> Any:
                if attr == "name":
                    vals: list[str] = object.__getattribute__(self, "_vals")
                    return vals.pop(0) if len(vals) > 1 else vals[0]
                return object.__getattribute__(self, attr)

        with tempfile.TemporaryDirectory() as tmp:
            root, state = Path(tmp) / "proj", Path(tmp) / "state"
            root.mkdir()
            base = ["--project", str(root), "--state-dir", str(state), "--json"]
            snap = FileSnapshot(exists=True, sha256=_ExitEqStr("abc"))
            snap_action = PlannedAction("xsnap.init", "xsnap", "Snap", "write_file", relative_path="demo.txt", content=b"ok\n", before_snapshot=snap)
            huge_snap = PlannedAction("xhuge.init", "xhuge", "Huge", "write_file", relative_path="demo.txt", content=b"ok\n", before_snapshot=FileSnapshot(exists=True, size=10**5000))
            fake_eps = (
                _FakeEntryPoint("xb", "fake:xb", lambda: Extension(name="xb", moments=(MomentSpec("before_action", lambda _: sys.exit(0)),))),
                _FakeEntryPoint("xa", "fake:xa", lambda: Extension(name="xa", moments=(MomentSpec("after_action", lambda _: sys.exit(0)),))),
                _FakeEntryPoint("xc", "fake:xc", lambda: Extension(name="xc", checks=cast(Any, collections.deque([CheckSpec("E01", "Exit", lambda _: sys.exit(0))])))),
                _FakeEntryPoint("xs", "fake:xs", lambda: Extension(name="xs", setup_steps=(SetupStep("xs.init", "xs", "Exit", lambda _: sys.exit(0)),))),
                _FakeEntryPoint("xn", "fake:xn", lambda: Extension(name="xn", setup_steps=(SetupStep("xn.init", "xn", "None", cast(Any, lambda _: None)),))),
                _FakeEntryPoint("xsnap", "fake:xsnap", lambda: Extension(name="xsnap", setup_steps=(SetupStep("xsnap.init", "xsnap", "Snap", lambda _: [snap_action]),))),
                _FakeEntryPoint("xhuge", "fake:xhuge", lambda: Extension(name="xhuge", setup_steps=(SetupStep("xhuge.init", "xhuge", "Huge", lambda _: [huge_snap]),))),
                _FakeEntryPoint("flip1", "fake:flip1", lambda: _FlipExt(["flip1", "other"])),
                _FakeEntryPoint("flip2", "fake:flip2", lambda: _FlipExt(["other", "flip2"])),
            )
            with patch("sk8r.cli.extensions.loader.discover_extension_entry_points", return_value=fake_eps):
                code, out, err = _run_cli([*base, "--ext", "xb", "log", "append", "nope"])
                self.assertEqual((code, out), (EXIT_ERROR, ""))
                self.assertEqual(_parse_json(err)["error"], "ExtensionError")
                self.assertFalse((root / "log.md").exists())

                code, out, err = _run_cli([*base, "--ext", "xa", "log", "append", "persisted"])
                self.assertEqual(code, EXIT_OK, err)
                data = _parse_json(out)
                self.assertEqual(data["message"], "persisted")
                self.assertIn("sys.exit(0)", data["extension_failures"][0]["reason"])
                self.assertTrue((root / "log.md").exists())

                code, out, err = _run_cli([*base, "--ext", "xc", "doctor"])
                self.assertEqual(code, EXIT_ERROR, err)
                doc = _parse_json(out)
                self.assertFalse(doc["is_healthy"])
                self.assertTrue(any(f["code"] == "E01" for f in doc["findings"]))

                code, out, err = _run_cli([*base, "--ext", "xs", "setup", "apply", "--mode", "project", "--yes"])
                self.assertEqual(code, EXIT_ERROR, err)
                res = _parse_json(out)
                self.assertFalse(res["ok"])
                self.assertIn("sys.exit(0)", res["failures"][0]["reason"])

                code, out, err = _run_cli([*base, "--ext", "xn", "setup", "plan", "--mode", "project"])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(len(_parse_json(out)["failures"]), 1)

                (root / "demo.txt").write_text("ok\n", encoding="utf-8")
                code, out, err = _run_cli([*base, "--ext", "xsnap", "setup", "plan", "--mode", "project"])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(_parse_json(out)["failures"], [])

                code, out, err = _run_cli([*base, "--ext", "xhuge", "setup", "plan", "--mode", "project"])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(len(_parse_json(out)["failures"]), 1)

                code, out, err = _run_cli([*base, "--ext", "flip1", "--ext", "flip2", "ext", "list"])
                self.assertEqual(code, EXIT_ERROR, err)
                fl = _parse_json(out)
                self.assertEqual([x["name"] for x in fl["loaded"]], ["flip1"])
                self.assertEqual([x["name"] for x in fl["failures"]], ["flip2"])


if __name__ == "__main__":
    unittest.main()
