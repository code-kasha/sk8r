# Hand off a task to the next session

Use a handoff when someone else needs to take a specific next step. Keep the current task in the
Pulse and the reasons for decisions in the log. In the handoff, summarize where work stopped,
give the next action, and point to the files or records that support it.

## Leave enough context to resume

Suppose the museum visit moved to Sunday because the museum is closed Saturday. You updated
the plan and log, and the next session needs to check trains. From the project directory, write
the handoff with the sender and recipient identifiers your team uses.

```sh
sk8r handoff write --from planner --to travel-helper --summary "Museum visit moved to Sunday." --next "Check Sunday trains. Do not book." --ref TODO.md --ref log.md
```

By default, project handoffs are Markdown files under `.sk8r/handoffs/`. To keep a handoff in
local state, pass `--local` when you write, read, or close it. If you chose a custom state
directory, pass the same `--state-dir` each time. For a handoff another checkout should see,
agree on what to share before committing the project handoff file. Review the summary, notes,
and references before sharing.

## Pick up the work

```sh
sk8r handoff list --to travel-helper --status open
sk8r handoff latest --to travel-helper --status open
```

Use the list to pick a handoff by its summary. Use `sk8r handoff read HANDOFF_ID` to open a
specific one. Read only the referenced material you need to verify the next action. In this
example, the next session should be able to establish why the trip moved, what still needs
checking, and where its permission ends without reading the previous conversation.

## Close the handoff

After checking trains, update the plan and log with the result. Run
`sk8r handoff close HANDOFF_ID --status done` for completed work, or use
`--status superseded` if a newer handoff replaces it. Coordinate ownership with your
teammates before acting on an open handoff. Reading a handoff leaves its status as it was.
If closing reports a concurrent change, read the latest version before deciding whether to
try again.

See the [records guide](records.md) for maintaining the Pulse and log and the
[workspace guide](workspace.md) for finding projects with open handoffs.
