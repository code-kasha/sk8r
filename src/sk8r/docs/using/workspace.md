# Check which projects need attention

To review several projects at once, put a manifest at `.workspace/workspace.toml` under their
common workspace root. Give each project a stable key and a path relative to that root.

```toml
schema_version = 1

[workspace]
id = "weekend"
name = "Weekend plans"

[projects.day-trip]
name = "Day trip"
path = "projects/day-trip"
kind = "general"
state = "active"
```

From the workspace root, run `sk8r status --workspace`. From another directory, pass the root
as `sk8r status --workspace PATH`. Add `--json` when another tool needs to read the report.
The workspace view can flag a missing project directory, show Git state for a repository,
and count open project handoffs. Use the project name and count to decide which project to
open, then list open handoffs from that project directory.

Use a `private:` prefix to omit a project's note body from the workspace report. The original
note remains in the TOML file, so anyone who can read the manifest can read it.

See the [workspace reference](../code/workspace.md) for the manifest fields and the
[handoff guide](handoff.md) for picking up work.
