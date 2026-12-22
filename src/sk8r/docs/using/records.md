# Carry a decision into the next chat

*Scope: this walkthrough shows the end-user flow powered by `sk8r.core`. `RecordsStore` ships today (see [`code/core/records.md`](../code/core/records.md)); live chat/CLI automation below is planned separately.*

Imagine you planned a museum visit for Saturday. The museum is closed that day, so you move the trip to Sunday.
You haven't checked the trains yet. A new chat should know all three facts without reading the old conversation.

## Put the decision where the next chat will find it

The **Pulse** is the short section at the top of the plan that tells you where to resume.
The **log** keeps the reason for the change. Here's sample wording you can adapt.

**Plan** — In the default `TODO.md`, put the Pulse near the top. Keep each item on one line.

```markdown
# Plan

## Pulse

- In progress:
  - T1: Plan the Sunday museum visit
- Next: T2: Check Sunday train times. Don't book anything.

## Tasks

- [ ] T1: Plan the Sunday museum visit
- [ ] T2: Check Sunday train times
```

**Log** — Add this decision to the log (by default, `log.md`).

> Moved the trip from Saturday to Sunday because the museum is closed on Saturday.
> We haven't checked the Sunday timetable.

You can edit the plan and Pulse by hand. When you finish checking trains, mark T2 done and update
`Next`. If T2 is checked off but still listed as next, sk8r warns you without blocking a commit.
The same warning stays quiet for the rest of the chat and returns in a new chat if still relevant.
Check the day yourself. The task check alone cannot tell whether Saturday or Sunday is correct.

## Try a fresh chat

Start a new chat without the previous conversation. Give it access to the saved plan and the relevant log
entry. For a shared project, try this from a fresh copy containing the saved records. For a local project,
point the chat to the notes on this computer.

> What day are we going, why did it change, and what can you do next?

A good answer is “Sunday, because the museum is closed on Saturday. I can check Sunday trains.
I don't have permission to book.” A specific departure time has no support in these records.

If the answer is wrong, check which copy the chat read, whether the Pulse is current and whether the
log entry is available there. Don't copy private chat history into shared records to fix a missing fact.

## When two answers disagree

*Planned workflow · `RecordsStore` covers the Pulse and append-only log only.*

Keep the question linked to the decision that answered it. A result based on Saturday's plan needs another
look after the change to Sunday. If sk8r cannot tell which answer applies, settle that question before using
the result. Unrelated work can continue.

See also [how to recover an earlier file](recovery.md).
