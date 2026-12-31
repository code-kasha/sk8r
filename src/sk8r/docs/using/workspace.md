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
show each project's next step, and count its open handoffs. Use them to decide which project to
open, then run `sk8r context` there. `error=Invalid settings` means that project's `sk8r.toml` needs a fix first. The line says
which setting to look at, or run `sk8r doctor` there. A `private:` project only shows that the inspection failed.

```text
- Day trip [active, general]: main (clean) · local handoffs=1
  next (local): Book the train
```

"Local" means it comes from your [local setup](privacy.md#keep-your-notes-private), on this computer only.
sk8r doesn't write to the project to show it, but the report itself now contains your notes. Check it before you
paste it somewhere or give it to an AI. If you chose a folder with `--state-dir`, the workspace view can't find it.

Use a `private:` prefix to omit a project's note body and next step from the workspace report. The original
note remains in the TOML file, so anyone who can read the manifest can read it.

See the [workspace reference](../code/workspace.md) for the manifest fields and the
[handoff guide](handoff.md) for picking up work.
