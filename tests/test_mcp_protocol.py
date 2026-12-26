"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.mcp import (
    ERR_INVALID_PARAMS,
    ERR_INVALID_REQUEST,
    ERR_METHOD_NOT_FOUND,
    ERR_PARSE,
    LATEST_PROTOCOL_VERSION,
    MAX_MESSAGE_BYTES,
    TOOL_NAMES,
    McpServer,
    serve_stdio,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"


def _subproc_env() -> dict[str, str]:
    env = dict(os.environ, PYTHONINTMAXSTRDIGITS="4300")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC_DIR) if not existing else f"{SRC_DIR}{os.pathsep}{existing}"
    return env


def _run_mcp_session(
    project_root: Path,
    state_dir: Path,
    lines: list[str],
    *,
    extra_args: list[str] | None = None,
) -> tuple[int, list[dict[str, Any]], bytes, str]:
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "sk8r",
        "mcp",
        "serve",
        "--project",
        str(project_root),
        "--state-dir",
        str(state_dir),
        *(extra_args or []),
    ]
    payload = ("\n".join(lines) + "\n").encode("utf-8") if lines else b""
    proc = subprocess.run(
        cmd,
        input=payload,
        capture_output=True,
        env=_subproc_env(),
        timeout=30,
        check=False,
    )
    raw_out = proc.stdout
    responses: list[dict[str, Any]] = []
    if raw_out:
        for raw_line in raw_out.split(b"\n"):
            if not raw_line:
                continue
            responses.append(json.loads(raw_line.decode("utf-8")))
    return proc.returncode, responses, raw_out, proc.stderr.decode("utf-8", errors="replace")


def _req(req_id: int | str, method: str, params: dict[str, Any] | None = None) -> str:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    return json.dumps(msg)


def _init_req(req_id: int = 1, version: str = LATEST_PROTOCOL_VERSION) -> str:
    return _req(
        req_id,
        "initialize",
        {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": "sk8r-test", "version": "1.0"},
        },
    )


class McpProtocolTests(unittest.TestCase):
    def test_mcp_subprocess_lifecycle_tools_list_and_clean_stdout(self) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            root.mkdir()
            state = Path(folder) / "state"
            (root / "TODO.md").write_text(
                "# Plan\n\n## Pulse\n\n- In progress:\n  - A1 Wire MCP\n- Next: Verify checks\n\n"
                "## Tasks\n\n- [ ] A1 Wire MCP\n- [x] A0 Context engine\n",
                encoding="utf-8",
            )
            (root / "log.md").write_text(
                "- 2026-12-26T10:00:00Z | log-1 | neon | Shipped context engine\n",
                encoding="utf-8",
            )

            lines = [
                _init_req(1, "2025-11-25"),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                _req(2, "ping"),
                _req(3, "tools/list", {}),
                _req(4, "tools/call", {"name": "sk8r_context", "arguments": {"include_health": False}}),
                _req(5, "tools/call", {"name": "sk8r_plan", "arguments": {"status": "open"}}),
                _req(6, "tools/call", {"name": "sk8r_log", "arguments": {"limit": 5}}),
                _req(7, "tools/call", {"name": "sk8r_handoffs", "arguments": {"action": "list"}}),
                _req(8, "tools/call", {"name": "sk8r_docs", "arguments": {"action": "list"}}),
                _req(9, "tools/call", {"name": "sk8r_doctor", "arguments": {"quick": True}}),
            ]
            code, responses, raw_out, stderr = _run_mcp_session(root, state, lines)
            self.assertEqual(code, 0, stderr)
            self.assertEqual(stderr, "")
            self.assertNotIn(b"\r\n", raw_out)
            self.assertEqual(len(responses), 9)
            self.assertEqual([r["id"] for r in responses], list(range(1, 10)))

            init_res = responses[0]["result"]
            self.assertEqual(init_res["protocolVersion"], "2025-11-25")
            self.assertEqual(init_res["serverInfo"]["name"], "sk8r")
            self.assertEqual(init_res["capabilities"], {"tools": {"listChanged": False}})
            self.assertEqual(responses[1]["result"], {})

            tools = responses[2]["result"]["tools"]
            self.assertEqual(tuple(t["name"] for t in tools), TOOL_NAMES)
            forbidden_props = {"path", "project", "project_root", "state_dir", "command", "cmd", "ext"}
            for tool in tools:
                self.assertEqual(tool["annotations"]["readOnlyHint"], True)
                self.assertEqual(tool["annotations"]["destructiveHint"], False)
                self.assertEqual(tool["annotations"]["idempotentHint"], True)
                self.assertEqual(tool["annotations"]["openWorldHint"], False)
                schema = tool["inputSchema"]
                self.assertIs(schema["additionalProperties"], False)
                self.assertEqual(set(schema["properties"]).intersection(forbidden_props), set())

            for resp in responses[3:]:
                res = resp["result"]
                self.assertFalse(res["isError"])
                self.assertEqual(res["content"][0]["type"], "text")
                parsed_text = json.loads(res["content"][0]["text"])
                self.assertEqual(res["structuredContent"], parsed_text)

            self.assertEqual(responses[4]["result"]["structuredContent"]["open_count"], 1)
            self.assertEqual(responses[5]["result"]["structuredContent"]["entries"][0]["actor"], "neon")
            self.assertIn("INDEX.md", responses[7]["result"]["structuredContent"]["topics"])

    def test_mcp_subprocess_malformed_inputs_and_lifecycle_guards(self) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            root.mkdir()
            state = Path(folder) / "state"
            oversized = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping", "pad": "x" * (MAX_MESSAGE_BYTES + 128)})
            lines = [
                _req(1, "tools/list"),
                _req(2, "tools/call", {"name": "sk8r_docs", "arguments": {}}),
                "",
                "   ",
                "{not-json",
                '{"jsonrpc":"2.0","id":90,"method":"ping","params":{"_meta":{"x":NaN}}}',
                json.dumps([{"jsonrpc": "2.0", "id": 3, "method": "ping"}]),
                json.dumps("scalar"),
                json.dumps({"jsonrpc": "2.0", "id": None, "method": "ping"}),
                json.dumps({"jsonrpc": "2.0", "id": True, "method": "ping"}),
                json.dumps({"jsonrpc": "1.0", "id": 4, "method": "ping"}),
                json.dumps({"jsonrpc": "2.0", "id": 5, "method": "notifications/initialized"}),
                _init_req(6, "2099-01-01"),
                _init_req(7, "2025-11-25"),
                _req(8, "resources/list"),
                _req(9, "tools/call", {"name": "sk8r_exec", "arguments": {}}),
                _req(10, "tools/call", {"name": "sk8r_context", "arguments": {"project": "/tmp"}}),
                _req(11, "tools/call", {"name": "sk8r_plan", "arguments": {"path": "TODO.md"}}),
                _req(12, "tools/call", {"name": "sk8r_log", "arguments": {"limit": True}}),
                _req(13, "tools/call", {"name": "sk8r_log", "arguments": {"limit": 0}}),
                _req(14, "tools/call", {"name": "sk8r_doctor", "arguments": {"quick": "yes"}}),
                oversized,
                "9" * 5000,
                _req(15, "ping"),
            ]
            code, responses, _raw_out, stderr = _run_mcp_session(root, state, lines)
            self.assertEqual(code, 0, stderr)
            self.assertEqual(stderr, "")
            expected_codes = [
                (1, ERR_INVALID_REQUEST),
                (2, ERR_INVALID_REQUEST),
                (None, ERR_PARSE),
                (None, ERR_PARSE),
                (None, ERR_INVALID_REQUEST),
                (None, ERR_INVALID_REQUEST),
                (None, ERR_INVALID_REQUEST),
                (None, ERR_INVALID_REQUEST),
                (4, ERR_INVALID_REQUEST),
                (5, ERR_INVALID_REQUEST),
            ]
            for idx, (exp_id, exp_code) in enumerate(expected_codes):
                self.assertEqual(responses[idx]["id"], exp_id)
                self.assertEqual(responses[idx]["error"]["code"], exp_code)

            self.assertEqual(responses[10]["id"], 6)
            self.assertEqual(responses[10]["result"]["protocolVersion"], LATEST_PROTOCOL_VERSION)
            self.assertEqual(responses[11]["error"]["code"], ERR_INVALID_REQUEST)
            self.assertEqual(responses[12]["error"]["code"], ERR_METHOD_NOT_FOUND)
            for idx in range(13, 19):
                self.assertEqual(responses[idx]["error"]["code"], ERR_INVALID_PARAMS)
            self.assertIsNone(responses[19]["id"])
            self.assertEqual(responses[19]["error"]["code"], ERR_INVALID_REQUEST)
            self.assertEqual(responses[20]["error"]["code"], ERR_PARSE)
            self.assertEqual(responses[21]["id"], 15)
            self.assertEqual(responses[21]["result"], {})

    def test_mcp_cli_rejects_extensions_missing_project_and_captures_stray_stdout(self) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            root.mkdir()
            state = Path(folder) / "state"
            missing = Path(folder) / "does-not-exist"

            code_ext, _, raw_ext, err_ext = _run_mcp_session(root, state, [], extra_args=["--ext", "agy"])
            self.assertEqual(code_ext, 2)
            self.assertEqual(raw_ext, b"")
            self.assertIn("--ext", err_ext)

            code_missing, _, raw_missing, _ = _run_mcp_session(missing, state, [])
            self.assertEqual(code_missing, 2)
            self.assertEqual(raw_missing, b"")
            self.assertFalse(missing.exists())
            self.assertFalse(state.exists())

            project = Project.open(root, state_dir=state)
            server = McpServer(project)
            init_out = json.loads(server.handle_line(_init_req(1, "2024-11-05")) or "{}")
            self.assertEqual(init_out["result"]["protocolVersion"], "2024-11-05")
            call_out = json.loads(
                server.handle_line(_req(2, "tools/call", {"name": "sk8r_docs", "arguments": {}})) or "{}"
            )
            self.assertNotIn("structuredContent", call_out["result"])
            self.assertIn("INDEX.md", json.loads(call_out["result"]["content"][0]["text"])["topics"])

            out_buf = io.StringIO()
            err_buf = io.StringIO()
            in_buf = io.StringIO(_init_req(1) + "\n" + _req(2, "ping") + "\n")
            orig_handle = McpServer.handle_line

            def _noisy_handle(self_srv: McpServer, raw: str) -> str | None:
                print("stray diagnostic stdout")
                return orig_handle(self_srv, raw)

            with mock.patch.object(McpServer, "handle_line", _noisy_handle):
                rc = serve_stdio(project, stdin=in_buf, stdout=out_buf, stderr=err_buf)
            self.assertEqual(rc, 0)
            out_lines = [line for line in out_buf.getvalue().splitlines() if line]
            self.assertEqual(len(out_lines), 2)
            for line in out_lines:
                parsed = json.loads(line)
                self.assertEqual(parsed["jsonrpc"], "2.0")
            self.assertIn("stray diagnostic stdout", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
