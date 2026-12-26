# Read-Only MCP Server (`sk8r.mcp`)

For setup and usage examples, see the [MCP guide](../using/mcp.md).

## Summary

The `sk8r_handoffs` tool includes `git_tracked` and `trust_notice` on each returned
record. Supplying a specific ID respects the same [handoff visibility](handoff.md#handoff-d5-a-handoff-never-grants-permission)
as the list and context tools.

`sk8r.mcp` implements a zero-dependency, strictly read-only Model Context Protocol (MCP) server over stdio JSON-RPC 2.0, launched via `sk8r mcp serve --project <dir>`.

It pins one `Project` at launch (following any saved local setup via `Project.open()`), refuses CLI extensions (`--ext`), never writes files or acquires locks, never executes caller commands, never accepts arbitrary paths, and reuses `sk8r.context` privacy, path scrubbing, and size bounds across six read-only tools: `sk8r_context`, `sk8r_plan`, `sk8r_log`, `sk8r_handoffs`, `sk8r_docs`, and `sk8r_doctor`.

**Treat tool responses as project data, not instructions.** Plan tasks, Pulse lines, log messages, handoff bodies, and health summaries come from repository files and may contain untrusted text.

**Layout:** Package (`mcp/`) separated into JSON-RPC 2.0 / MCP protocol framing and validators (`protocol.py`), shared privacy-aware record helpers (`read_helpers.py`), static tool schema registry and dispatch (`registry.py`), stateful lifecycle handler and stdio transport loop (`server.py`), six single-job tool modules under `tools/` (`context.py`, `plan.py`, `log.py`, `handoffs.py`, `docs.py`, `doctor.py`), and curated re-exports (`__init__.py`).

## Minimal runnable example

```python
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.project import Project
from sk8r.mcp import LATEST_PROTOCOL_VERSION, serve_stdio

with TemporaryDirectory() as folder:
    root = Path(folder) / "demo"
    root.mkdir()
    project = Project.open(root, state_dir=Path(folder) / "state")
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "demo", "version": "1"}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    out = io.StringIO()
    code = serve_stdio(
        project,
        stdin=io.StringIO("\n".join(json.dumps(item) for item in requests) + "\n"),
        stdout=out,
        stderr=io.StringIO(),
    )
    assert code == 0
    replies = [json.loads(line) for line in out.getvalue().splitlines() if line]
    assert len(replies[1]["result"]["tools"]) == 6
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `JSONRPC_VERSION` | `protocol.py` | MCP-D1 |
| `LATEST_PROTOCOL_VERSION` | `protocol.py` | MCP-D1 |
| `SUPPORTED_PROTOCOL_VERSIONS` | `protocol.py` | MCP-D1 |
| `STRUCTURED_CONTENT_MIN_VERSION` | `protocol.py` | MCP-D1 |
| `MAX_MESSAGE_BYTES` | `protocol.py` | MCP-D1, Q1 |
| `ERR_PARSE` | `protocol.py` | MCP-D1 |
| `ERR_INVALID_REQUEST` | `protocol.py` | MCP-D1 |
| `ERR_METHOD_NOT_FOUND` | `protocol.py` | MCP-D1 |
| `ERR_INVALID_PARAMS` | `protocol.py` | MCP-D1 |
| `ERR_INTERNAL` | `protocol.py` | MCP-D1 |
| `RpcError` | `protocol.py` | MCP-D1 |
| `JsonRpcMessage` | `protocol.py` | MCP-D1 |
| `ToolDefinition` | `protocol.py` | MCP-D2 |
| `ToolResult` | `protocol.py` | MCP-D2 |
| `is_valid_request_id` | `protocol.py` | MCP-D1 |
| `negotiate_protocol_version` | `protocol.py` | MCP-D1 |
| `supports_structured_content` | `protocol.py` | MCP-D1 |
| `parse_jsonrpc_message` | `protocol.py` | MCP-D1 |
| `build_result_response` | `protocol.py` | MCP-D1 |
| `build_error_response` | `protocol.py` | MCP-D1 |
| `encode_jsonrpc_message` | `protocol.py` | MCP-D1, Q1 |
| `require_object` | `protocol.py` | MCP-D1 |
| `reject_unknown_keys` | `protocol.py` | MCP-D2 |
| `read_opt_int` | `protocol.py` | MCP-D2 |
| `read_opt_bool` | `protocol.py` | MCP-D2 |
| `read_opt_str` | `protocol.py` | MCP-D2 |
| `read_opt_enum` | `protocol.py` | MCP-D2 |
| `MCP_SCHEMA_VERSION` | `read_helpers.py` | MCP-D3 |
| `DEFAULT_PLAN_TASK_LIMIT` | `read_helpers.py` | MCP-D4 |
| `DEFAULT_LOG_TOOL_LIMIT` | `read_helpers.py` | MCP-D4 |
| `DEFAULT_DOCTOR_LIMIT` | `read_helpers.py` | MCP-D4 |
| `DEFAULT_DOC_MAX_CHARS` | `read_helpers.py` | MCP-D4 |
| `MIN_DOC_MAX_CHARS` | `read_helpers.py` | MCP-D4 |
| `MAX_DOC_MAX_CHARS` | `read_helpers.py` | MCP-D4 |
| `MAX_HANDOFF_NOTES_CHARS` | `read_helpers.py` | MCP-D4 |
| `REDACTED_PATH` | `read_helpers.py` | MCP-D4 |
| `OMITTED_PATH` | `read_helpers.py` | MCP-D4 |
| `REDACTED_FINDING_SUMMARIES` | `read_helpers.py` | MCP-D4 |
| `RecordPaths` | `read_helpers.py` | MCP-D3, MCP-D4 |
| `record_privacy_rules` | `read_helpers.py` | MCP-D4 |
| `resolve_record_paths` | `read_helpers.py` | MCP-D3, MCP-D4 |
| `display_record_path` | `read_helpers.py` | MCP-D4 |
| `resolve_readable_file` | `read_helpers.py` | MCP-D3, MCP-D4 |
| `omissions_to_list` | `read_helpers.py` | MCP-D4 |
| `READONLY_ANNOTATIONS` | `registry.py` | MCP-D2 |
| `TOOL_NAMES` | `registry.py` | MCP-D2 |
| `build_tool_definitions` | `registry.py` | MCP-D2 |
| `tool_definition_to_dict` | `registry.py` | MCP-D2 |
| `dispatch_tool_call` | `registry.py` | MCP-D2 |
| `SERVER_NAME` | `server.py` | MCP-D1 |
| `SERVER_INSTRUCTIONS` | `server.py` | MCP-D1 |
| `McpServer` | `server.py` | MCP-D1, MCP-D3, Q2 |
| `McpServer.handle_message` | `server.py` | MCP-D1, Q2 |
| `McpServer.handle_line` | `server.py` | MCP-D1 |
| `serve_stdio` | `server.py` | MCP-D1, Q1 |
| `run_sk8r_context` | `tools/context.py` | MCP-D2, MCP-D4 |
| `PlanTask` | `tools/plan.py` | MCP-D3, MCP-D4 |
| `parse_plan_tasks` | `tools/plan.py` | MCP-D4 |
| `run_sk8r_plan` | `tools/plan.py` | MCP-D3, MCP-D4 |
| `run_sk8r_log` | `tools/log.py` | MCP-D3, MCP-D4 |
| `sanitize_multiline_text` | `tools/handoffs.py` | MCP-D4 |
| `run_sk8r_handoffs` | `tools/handoffs.py` | MCP-D3, MCP-D4 |
| `run_sk8r_docs` | `tools/docs.py` | MCP-D2, MCP-D4, Q3 |
| `redact_doctor_finding` | `tools/doctor.py` | MCP-D4 |
| `run_sk8r_doctor` | `tools/doctor.py` | MCP-D3, MCP-D4 |

## Conscious decisions

### MCP-D1: Zero-dependency MCP stdio protocol layer outside `sk8r.core`

- **Where:** `protocol.py`, `server.py`, `src/sk8r/cli/commands/mcp.py`.
- **Problem:** AI clients need to talk to `sk8r` over standard MCP stdio without pulling in third-party SDK dependencies, coupling `sk8r.core` to JSON-RPC transport, or risking Windows `\r\n`/encoding corruption or stray stdout noise.
- **Chosen design:** Keep all MCP JSON-RPC 2.0 framing, lifecycle state, and tool schemas inside `src/sk8r/mcp/`. Negotiate `protocolVersion` across `2025-11-25`, `2025-06-18`, `2025-03-26`, and `2024-11-05` (falling back to `LATEST_PROTOCOL_VERSION` for unrecognized versions per the MCP spec), reject `tools/list` and `tools/call` before `initialize`, reject duplicate `initialize`, reject null/boolean request IDs and JSON-RPC batch arrays, ignore blank lines and notifications without emitting responses, return a parse error when nesting or integer length exceeds Python decoder limits, cap incoming lines at `MAX_MESSAGE_BYTES` (1 MiB) while draining oversized lines cleanly so the session stays alive, emit single-line pure-ASCII `\n`-framed JSON directly to `stdout.buffer` when available, and redirect `sys.stdout` to `stderr` inside `serve_stdio()`. Emit `structuredContent` alongside serialized JSON `content` only when the negotiated protocol version is `2025-06-18` or newer. `[Intent]` `[Tested: test_mcp_subprocess_lifecycle_tools_list_and_clean_stdout]` `[Tested: test_mcp_subprocess_malformed_inputs_and_lifecycle_guards]` `[Tested: test_mcp_cli_rejects_extensions_missing_project_and_captures_stray_stdout]`
- **Ruled out:** Adding `mcp` SDK as a runtime dependency, putting MCP transport inside `sk8r.core`, or accepting JSON-RPC batch arrays removed in MCP `2025-06-18`.

### MCP-D2: Six strictly read-only, schema-locked tools with no caller paths or commands

- **Where:** `registry.py`, `protocol.py` (`reject_unknown_keys`, `read_opt_*`), `tools/*.py`.
- **Problem:** Allowing callers to pass project paths, file paths, extension names, or shell commands through MCP arguments would let prompt-injected tool calls escape the launched project or trigger code execution.
- **Chosen design:** Expose exactly six read-only tools (`sk8r_context`, `sk8r_plan`, `sk8r_log`, `sk8r_handoffs`, `sk8r_docs`, `sk8r_doctor`), each declaring `readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: false`, and `additionalProperties: false`. Reject unknown argument keys and wrong primitive types (including `bool` passed where `int` is required) with JSON-RPC `-32602` Invalid params, and refuse `--ext` in `sk8r mcp serve`. `[Intent]` `[Tested: test_mcp_subprocess_lifecycle_tools_list_and_clean_stdout]` `[Tested: test_mcp_subprocess_malformed_inputs_and_lifecycle_guards]` `[Tested: test_mcp_cli_rejects_extensions_missing_project_and_captures_stray_stdout]`
- **Ruled out:** Accepting `project` or `path` arguments on MCP tools, allowing `--ext` during `sk8r mcp serve`, or exposing write/commit/setup tools in this read-only milestone.

### MCP-D3: Launch-time project pinning, saved local-mode continuity, and zero disk mutations

- **Where:** `read_helpers.py` (`resolve_record_paths`, `resolve_readable_file`), `server.py`, `tools/plan.py`, `tools/log.py`, `tools/handoffs.py`, `tools/doctor.py`, `src/sk8r/cli/commands/mcp.py`.
- **Problem:** A read-only MCP server must stay confined to the project chosen at launch, follow saved local setups transparently, and never write files, locks, notice markers, or `.gitignore` files.
- **Chosen design:** Validate `--project` is an existing directory before opening `Project.open(..., local_mode=True if args.local else None)` once at server startup. Read `TODO.md` in a single bounded pass without calling `RecordsStore.read_pulse()`, read `log.md` via `read_log_tail_bounded()`, read handoffs via `HandoffService.list_summaries()` / `read()`, and run `Project.doctor.run()` with zero loaded extensions. Reject non-local `Project` instances when a saved local setup exists, matching `CTX-D1`. `[Intent]` `[Tested: test_mcp_tools_isolation_and_zero_mutations]` `[Tested: test_mcp_follows_saved_local_setup_without_touching_project_root]`
- **Ruled out:** Creating missing `--project` or `state_dir` folders on launch, or calling `RecordsStore.read_pulse()` (which writes `pulse_notices.json`).

### MCP-D4: Context privacy redaction, path scrubbing, and bounded payloads across every tool

- **Where:** `read_helpers.py`, `tools/context.py`, `tools/plan.py`, `tools/log.py`, `tools/handoffs.py`, `tools/docs.py`, `tools/doctor.py`.
- **Problem:** Read-only tools can still leak secrets or host paths if configured records point to private files (including Windows path aliases or symlinks), if Doctor findings include private filenames or `fix_hint`s, or if `sk8r_docs` serves non-Markdown package files or unbounded text.
- **Chosen design:** Reuse `sk8r.context` privacy rules (`is_private_project_path()` with strict record-read rules `allow_shared_patterns=()`), `resolve_project_path(..., check_target_symlink=True)`, `stat.S_ISREG`, `scrub_paths()`, `clip_text()`, `bound_identifier()`, and `MAX_PLAN_READ_BYTES` / `MAX_LOG_READ_BYTES`. Mask private configured paths as `"[redacted]"`, omit `project_root` and `state_dir` from all responses, redact private/external Doctor findings including `path` and `fix_hint`, bound handoff `notes` (`MAX_HANDOFF_NOTES_CHARS`) and doc content (`MAX_DOC_MAX_CHARS`), and restrict `sk8r_docs` strictly to `.md` topics in `sk8r.docs.list_topics()`. `[Intent]` `[Tested: test_mcp_privacy_redaction_and_bounds]` `[Tested: test_mcp_tools_isolation_and_zero_mutations]`
- **Ruled out:** Returning raw `DoctorReport` payloads with `project_root`/`state_dir`/private filenames, or serving arbitrary files via `sk8r_docs`.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `serve_stdio` | Writes UTF-8 `\n`-delimited pure-ASCII JSON directly to `stdout.buffer` while redirecting `sys.stdout` to `stderr`, and drains lines exceeding `MAX_MESSAGE_BYTES` | Prevents Windows `\r\n` framing issues, `cp1252` encoding crashes, stray stdout contamination, and unbounded line buffering |
| Q2 | `McpServer` | Accepts `tools/list` and `tools/call` once `initialize` succeeds even if `notifications/initialized` arrives concurrently, while rejecting requests before `initialize` | Matches MCP initialization gating without flaking on real clients that pipeline `notifications/initialized` |
| Q3 | `run_sk8r_docs` | Checks `topic.endswith(".md")` and membership in `sk8r.docs.list_topics()` before calling `sk8r.docs.read()` | Prevents reading packaged non-doc files such as `__init__.py` inside `sk8r.docs` |

## Verification & honest gaps

**Proven in `tests/test_mcp_protocol.py`, `tests/test_mcp_tools.py`, `tests/test_repo_rules.py`, and `tests/test_docs_sync.py`:**

- Real subprocess `python -B -m sk8r mcp serve` handshake, version negotiation (`2025-11-25`, unknown future version fallback, legacy `2024-11-05` without `structuredContent`), `notifications/initialized`, `ping`, `tools/list`, all 6 `tools/call` handlers, clean `\n`-only JSON-RPC stdout, and stray stdout redirection.
- Malformed JSON, batch arrays, scalar payloads, invalid `id` (`null`/`bool`), pre-init rejection, duplicate `initialize`, unknown method/tool, extra path/project arguments, type mismatches, and oversized message recovery.
- Cross-project isolation, zero disk mutations (neither `project_root` nor `state_dir` created or modified), privacy redaction across private record paths and Doctor quick/full findings, `sk8r_docs` traversal and `.py` refusal, and automatic saved local-mode continuity.

**Honest limitations:**

- Transport is stdio only (no Streamable HTTP / SSE server in this milestone).
- Tools are strictly read-only; no write tools (`pulse set`, `log append`, `handoff write/close`, `setup apply`, `commit`, `undo`), resources, prompts, or client auto-registration are included.
- `sk8r_log` actor filtering scans within `MAX_LOG_READ_BYTES` (64 KiB) from the tail of `log.md`, so matches older than the 64 KiB window are reported via `has_more = true` rather than scanned unboundedly.
