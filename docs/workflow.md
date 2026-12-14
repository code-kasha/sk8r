# How to run a team of AI models with sk8r

Use sk8r 1.6.0 or later to pick up a project in a fresh chat, hand a task to a builder and leave the next
chat ready to start. One lead keeps the plan and team rules, assigns work, reviews changes and
merges approved steps. One builder owns each step and its tests through review. You approve what
starts and what merges.

**You read the Pulse. Your agent keeps the pace.**

## Set up once

Run the commands from your Git project. If you need to install sk8r, see [Start here](start.md).

- **Set up the plan and briefing.** Preview `sk8r pack init --dry-run`, then approve
  `sk8r pack init --yes`. This enables the Pulse by default. Commit the setup in a new repository
  before running `sk8r pulse`. Have the lead replace the starter Next with your first real
  task or decision using `sk8r pulse next`.
- **Choose the files the lead maintains.** This example uses `main` as the records branch and the
  base for the step. In `sk8r.toml`, `[project]` can use `plan = "TODO.md"` for one file or
  `plan = ["TODO.md", "todos/search.md"]` for several existing files. The first file holds the
  Pulse. Put task details and claims in the file that contains each task.
- **Register the team.** Ask the lead to set up `[teammates]` with each model's identifier,
  display name, maker, role and commit email, and the paths where builders may create files. Preview
  `sk8r team init --lead claude-opus-5-5 --dry-run` and, once approved, apply it with
  `sk8r team init --lead claude-opus-5-5 --yes`. Here `claude-opus-5-5` is the registered lead.
  Ask it to set `[agents].checks` to your test and lint commands, run `sk8r team refresh` and
  commit the setup. Use `sk8r team` to see roles, permissions, assignments and commit trailers.
  [Team setup](agents.md#set-it-up)

## 1. Open a chat and pick today's step

**Read the Pulse to see what is underway and what needs your decision.** Ask your lead to run
`sk8r pulse` or read the Pulse supplied by the installed chat-start hook. Have it read the plan
and project instructions too. Use `sk8r status` for progress, open claims and warnings.
If the Pulse has skipped a beat because In progress is behind, ask the lead to run `sk8r pack`
on the records branch. If the Pulse is flatlined, have the lead fix and commit the records
before starting another step.
[From one task to the next](pulse.md#from-one-task-to-the-next) · [Chat-start hook](pulse.md#chat-start-hook)

Have the lead outline the work, its rough size, the checks and where it will pause. Approve a
specific step. If there are several decisions, have the lead number them so a reply such as
“Pass 1. Leave 2 open.” approves the recommendation you chose. Approve the merge separately.

## 2. Claim the task and brief the builder

**Commit the claim so sk8r can identify the builder and the branch.** On `main`, the lead adds
`assigned_to` and `branch` to the first line of the open task. Here `gpt-6.2-sol` is the builder's
registered identifier.

```text
## Search

- [ ] Handle empty search queries · `assigned_to: gpt-6.2-sol` · `branch: search-empty-query`
  Return an empty result for blank queries. Test whitespace-only input.
```

The lead runs `sk8r pack` to refresh the briefing and the Pulse's in-progress list, then
reviews and commits the claim and updated records. From a clean checkout, the lead previews
the new branch. After approval, it starts the step and prints the brief.

```text
sk8r step new search-empty-query --from main --dry-run
sk8r step new search-empty-query --from main --yes
sk8r brief search-empty-query --from main
```

Have the lead fill in any gaps marked in the brief and give it to the builder as the first
message in its chat. [Step and brief options](agents.md#reference)

## 3. Build and hand off for review

**Leave the lead a commit it can review and test.** The builder reads the project instructions,
works on the step branch, adds the agreed tests and runs the project checks. It commits the
result with its `Co-Authored-By` trailer, then reports the changes, check results and anything
still unverified and pauses for review. Use the actual commit hash and file paths in the handoff.

```text
[HANDOFF] search-empty-query@abc1234: src/search.py, tests/test_search.py
Blank queries return no results. Search tests passed, including whitespace-only input.
Ready for review.
```

Copy the acting model's trailer from `sk8r team` or its brief and put it after a blank line at
the end of the commit message. The lead uses its own trailer for its commits, including merges.

## 4. Review and merge after approval

**Check the branch against the brief before deciding whether to merge.** The lead runs
`sk8r step check search-empty-query --from main` for findings such as new files outside the
builder's permissions, changes to records and missing commit credit. The lead also reads the
diff, runs the relevant project checks and brings you its findings. If fixes are needed, the
builder makes them on the same branch and hands the work back for review.

After your approval, the lead switches to the base and uses `--no-ff` to create a merge
commit. In this example the base is `main`. Add the lead's trailer in the merge message.

```text
git switch main
git merge --no-ff --edit search-empty-query
```

If your step uses a separate phase branch, merge into that branch and return to the records
branch to close the task. [The loop for one step](agents.md#the-loop-for-one-step)

## 5. Close the task and leave Next for the next chat

**Save the outcome and the next decision in the same records commit.** On the records branch,
the lead ticks the task and removes its `branch` claim. It then sets the agreed Next, which
also rebuilds In progress, and refreshes the briefing.

```text
sk8r pulse next "Decide whether to add search suggestions"
sk8r pack
sk8r pulse
```

A finished task still listed under In progress flatlines the Pulse. `sk8r pack` leaves a
flatlined Pulse alone. Run `sk8r pulse next` after ticking the task. Review and stage the
updated root plan, the task file if separate, and the refreshed briefing, then commit them
together. [When sk8r stops you](pulse.md#when-sk8r-stops-you)

For a job outside the plan, have the lead run `sk8r pulse add "Back up the project before release"`.
When the job is done, use its actual ID, for example `sk8r pulse done o1`. This archives the
one-off. Review and commit those updates on the records branch as well.

Before ending the chat, ask the lead to save any remaining decisions and unfinished work in
the plan, shorten or update the handwritten briefing as needed, and record the outcome in the
project log if you keep one. Have it run `sk8r pack` and commit any remaining record updates.
In a fresh chat in the same project, ask “What's next?” and start with the Pulse again.

[Project briefing](briefing.md) · [Local model workflow](agents.md#give-a-small-task-to-a-local-model) · [Documentation index](README.md)
