# Your first try: ten minutes, no programming

AI chats forget. You explain your plans, get good answers, close the window, and the next chat knows nothing about it.
This page lets you see that happen, and then see it stop, with a small made-up example: planning a birthday.

You need:

- **A chat that can work with files in a folder on your computer**, such as a chat in T3 Code, Claude Code or Codex. A chat on a website usually can't.
- **sk8r**, installed once as shown in the [Start here](start.md#install-sk8r). It is free and works without an account.

## 1. See the problem (2 minutes)

Make an empty folder called `party-without` and [start a chat in it](start.md#open-the-project-in-a-chat). Send:

> I'm planning my sister's birthday, on a Saturday in June. 14 people, budget 250 euros. We decided on a picnic in the park instead of a
> restaurant. Maya bakes the cake. Tom can't eat nuts. The park needs a permit, and I have to ask for it three weeks before. What should I do first? Keep it short.

You get sensible advice. Now **start a new chat** in the same folder and ask:

> What's next for the party, and what must I not forget? Keep it short.

It has no idea which party you mean. When we tried it, the answer was: *"I don't have any details about this party."*

Some chat apps have a memory of their own and may remember parts of it. That memory stays inside that one app: you don't see it in your folder, and another model can't read it.

## 2. Set up sk8r (2 minutes)

Your chat needs permission to make a commit, which saves a version of your files. Git keeps that history in the hidden `.git` folder.
sk8r also saves the information it needs to undo the setup there. If the chat is blocked, use a terminal in the project folder or
allow it to write there. See the [word list](words.md).

Make another empty folder, `party`, and start a chat in it. Send:

> Set this folder up with sk8r. It is not a code project. Run `git init` first if needed, then follow the instructions
> for an everyday project in `sk8r guide`.
> Show me what will be created and wait for my OK. Then commit and stop.

It asks which model is the **master**, the one that looks after the plan. Name the one you are talking to. Then it shows you which files it wants to create. Say yes. They are ordinary text files that you can open and read:

| File | What it is for |
|---|---|
| `docs/context-pack.md` | The briefing: what this is about and where things stand |
| `TODO.md` | The plan: what is done and what comes next |
| `log.md` | What was decided, with dates |
| `AGENTS.md` | Tells every new chat to read the others first |
| `CLAUDE.md` | Sends Claude to `AGENTS.md` |
| `sk8r.toml` | sk8r's settings, such as the master. You don't need to open it |

## 3. Plan the party (3 minutes)

Send the same message about the birthday as in part 1. Then finish the way you would finish every chat from now on:

> Wrap up: write what we decided into this project's briefing, plan and log, with the next tasks in the plan, so that any other chat can continue
> from the files. Then run `sk8r pack` and commit.

Name the files, as this message does. If you only say "save this", some models write it into their own memory instead, where no other model finds it.

## 4. Feel the difference (1 minute)

Close that chat. Start a **new one in the `party` folder**, and if you can, **choose a different model**, even from another company. Ask the same question:

> What's next for the party, and what must I not forget? Keep it short.

Now it knows: the picnic, the 250 euros, the permit three weeks before, Maya's cake and Tom's nuts. Nobody told it. It read the files.

When we tried this, Claude Haiku 5.5 did the planning and GPT-6.2 Sol picked it up. Its answer began:

> Pick a Saturday in June 2027 and a park. Ask the park office what it needs and submit the permit application at least three weeks before the picnic.

To see the progress yourself, open a terminal in the `party` folder and type:

```text
sk8r status
```

## 5. Use it for something real

Pick something you keep coming back to: a job search, a trip, a course, your paperwork. Make a folder for it and repeat part 2. After that there are two habits:

1. **Start** a new chat with "What's next?"
2. **End** it with the wrap-up message from part 3. What isn't written down, the next chat doesn't know.

After wrapping up, you can start a new chat whenever the old one gets long or slow. You can use a cheaper model for small things and a stronger one for hard ones.

- [A full example: a trip from budget to report](general-projects.md#a-full-example-a-trip)
- [For code projects](start.md#code-projects): sk8r also gets the project running
- [Several models on one project](agents.md)

## If it didn't work

| What happened | What to do |
|---|---|
| The chat says it can't find `sk8r` | Run `uv tool update-shell`, then close and reopen the app |
| The new chat still knows nothing | Check that it was started in the `party` folder. Then ask: "Read AGENTS.md and the files it names. What's next?" |
| The files are still empty | The wrap-up message is missing, or the model saved somewhere else. Send it again |
| You want it gone | Delete the two example folders. In a real project, `sk8r undo` takes back the setup |

## What to expect

sk8r doesn't make a model smarter, and it doesn't check whether the advice is right. It keeps what you decided in your own folder, where every chat can read
it. We tried the messages on this page on small examples with two models; others may word things differently or need a reminder to wrap up.
