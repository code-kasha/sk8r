# Hand work over from a workspace

Plan the work in a workspace chat. Open a chat in the project to do it. Back in the workspace, check how much is left.

## Save the handoff

Start with a [workspace map](overview.md#choose-what-you-see). For example, in `.workspace/workspace.toml`:

```toml
[projects.travel-blog]
path = "sites/travel-blog"
```

Ask the workspace chat to save the plan in `sites/travel-blog/HANDOFF.md`. Use this format:

```markdown
# Review the trip photos

**Handoff ID:** travel-photos-1

## Issue 1: Choose the cover photo
- **Description:** The trip page needs a cover photo.
- **Recommended action:** Choose one from the shortlist.
- **Check first:** Confirm which photos can be published.
- **Status:** open
- **Result:**
```

Save the file as UTF-8. Give each new handoff its own ID, before the first issue. Use 1 to 80 ASCII letters, digits, hyphens or underscores, starting with a letter or digit.
Give each issue a title and a unique positive number. Keep the ID and issue numbers while the work is in progress. Leave the result blank until there is one.

With [sk8r-guard](guard.md#a-chat-above-your-projects), a planning chat opened outside a project may create or edit that project's top-level `HANDOFF.md`.
Moving or deleting it and changing other project files still follow the guard's rules.

## Track it in the workspace

From the workspace, run:

```text
sk8r handoff track travel-blog --why "Prepare the photo review"
```

`travel-blog` is the key after `projects.` in the map. `--why` takes one short line. From somewhere else, use `--project` to name the workspace folder:

```text
sk8r handoff track travel-blog --why "Prepare the photo review" --project "C:\projects"
```

sk8r saves the ID, date, reason and original issue numbers in the workspace's `.workspace/handoffs.toml`. Each workspace has its own map and record.
Tracking the same ID again keeps its original record. For a new handoff in the same project, save it with a new ID and track it with `--replace`:

```text
sk8r handoff track travel-blog --why "Review the final captions" --replace
```

If tracking fails, correct the problem and run the command again. The saved plan is still in `HANDOFF.md`.

## Work through it and check progress

1. Open a chat in the project and ask it to read `HANDOFF.md` and check the plan. Work through one issue at a time.
2. When an issue is finished or dropped, set its status to `done` or `dropped` and write what happened in `Result`. Both fields are needed to settle it.
3. Back in the workspace, run `sk8r status`. The [Handoffs section](overview.md#follow-tracked-handoffs) shows how many original issues are left. Use `sk8r status --json` for the same facts in JSON.

Reopen an issue by setting its status back to `open`. The next report clears the checkmark. The issue descriptions and results stay in `HANDOFF.md`.
Older handoffs without an ID still appear in project status. The workspace list starts when you track a handoff.
