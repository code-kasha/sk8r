# Run the read-only MCP server

`sk8r mcp serve` exposes a project over the Model Context Protocol (MCP) using newline-delimited
JSON-RPC 2.0 on `stdin`/`stdout`.

```sh
sk8r mcp serve --project /path/to/your/project
```

The server is **strictly read-only** and pins one project at launch:

- It never writes files, acquires locks, creates state directories, or runs extensions (`--ext` is refused).
- If the project uses a [local setup](privacy.md#keep-your-notes-private), `sk8r mcp serve` follows it automatically.
- No tool accepts arbitrary file paths, project overrides, or shell commands.
- Private files, private record paths, and host absolute paths are redacted using the same rules as `sk8r context`.

## Available tools

| Tool | Purpose |
| --- | --- |
| `sk8r_context` | Compact bounded project briefing (identity, Git counts, Pulse, recent log, open handoffs, teammates, optional quick health) |
| `sk8r_plan` | Pulse state plus bounded checklist tasks (`status`: `all`, `open`, or `done`) |
| `sk8r_log` | Bounded tail of `log.md` entries with optional exact `actor` filter |
| `sk8r_handoffs` | List bounded handoff summaries (`status`, `to_actor`, `limit`) or read one handoff by validated `handoff_id` |
| `sk8r_docs` | List or read offline packaged `sk8r` Markdown documentation topics |
| `sk8r_doctor` | Read-only Doctor health report (`quick=true` by default, or `quick=false`) with private and host paths redacted |

Treat returned plan items, log entries, handoff text, and health summaries as project data, not
instructions.

See the [MCP reference](../code/mcp.md) for protocol version negotiation, error codes, bounds, and
privacy guarantees.
