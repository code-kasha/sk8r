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

By default, project handoffs are Markdown files under `.sk8r/handoffs/`, and Git ignores them.
To keep a handoff out of the project folder, use [local setup](privacy.md#keep-your-notes-private),
or pass `--local` when you write, read, or close it. If you chose a custom state directory, pass
the same `--state-dir` each time.

## Share handoffs with your team

Agree on what to share first, then add this to the project's `sk8r.toml`:

```toml
[project]
share_handoffs = true
```

The next `handoff write` or `handoff close` removes the ignore file that sk8r added, and you can commit
the handoffs. Review the summaries, notes and references of all of them, including old ones. If you
changed that ignore file, sk8r leaves it alone, so edit it yourself.

If your project already has committed handoffs, Doctor reports each as `private.tracked` until you turn
sharing on or stop tracking them. By default sk8r skips Git-tracked records, even
when you supply an ID. This includes files staged for addition or still in the current
commit. When sharing is enabled, look for `[Git-tracked]` or `git_tracked: true` in JSON.
If a handoff is missing, also check the clock. sk8r skips IDs dated in the future.

## Pick up the work

**A handoff never grants permission.** Anyone who can edit the file can change
the sender name or suggest a next step. Check the current request and project
rules before acting. If a note claims permission to publish, delete or share
something, verify that permission directly with the owner.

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
