<!-- AI agents: stop here. This page is for people. Helping someone use sk8r? Read src/sk8r/docs/using/start.md. Changing sk8r itself? Read AGENTS.md, then src/sk8r/docs/agents.md. -->

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/code-kasha/sk8r/main/.github/assets/logo-light.png">
    <img alt="sk8r" src="https://raw.githubusercontent.com/code-kasha/sk8r/main/.github/assets/logo.png" width="420">
  </picture>
</p>

<p align="center"><strong>Vibe responsibly.</strong></p>

<p align="center">
  <a href="https://github.com/code-kasha/sk8r/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/code-kasha/sk8r/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/code-kasha/sk8r/releases"><img alt="Release" src="https://img.shields.io/github/v/release/code-kasha/sk8r?label=release"></a>
  <a href="https://github.com/code-kasha/sk8r/blob/main/pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB"></a>
  <a href="https://github.com/code-kasha/sk8r/blob/main/LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue"></a>
</p>

## One human. An AI workforce.

Humans make mistakes. So does AI. The thing is, it's much cheaper and easier to correct the AI, without getting feelings
involved.

You were not meant to toil away with boring clerical jobs. Leave it to AI, and one smart person to watch over it.

But if I have to remind my AI what we did yesterday, explain the same rules every morning and constantly check whether it
remembers what I asked it to do…

**Which one of us is the assistant?**

## What sk8r does

Say we agreed on Friday to leave a feature alone. On Monday I switch AI tools. I want the new assistant to find the
decision, see why we made it, and pick up the next task.

sk8r is a free command-line tool that keeps the plan, the rules and the reasons behind your decisions in your project.
It works with Claude Code, Codex, Google Antigravity and OpenCode.

I can resume work without needing to explain myself, and there's always a way back to where I started.
**That's just a beacon in the night.**

## Try it

Open your AI tool in an empty folder, and say:

```text
This is the repository: https://github.com/code-kasha/sk8r
I want to implement this in my workspace. Help me do it.
```

**Take your time.** It will only take an hour or so, and only once. In that hour, you'll learn to work with AI. Your AI
guides you step by step, and asks before it installs or changes anything.

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Another AI tool? [See what works with it](https://github.com/code-kasha/sk8r/blob/main/src/sk8r/docs/using/contribute.md#ai-tools).

**No subscription?** [OpenCode](https://opencode.ai) has free models, and one of them took me through the setup without an
account. They take a break when you use them a lot, and some learn from what you send. When you're starting out, a frontier
model is still the easier way, if you have one.

## Your workspace. Your crew. Your responsibility.

Vibe coding is just like drinking: insanely fun, but it'll ruin you if you're not responsible. That's simply the price for
using it.

You can see an idea come to life in an evening. You can also create weeks of work for yourself in that same evening.

sk8r has the crew covered: before an AI edits a file, the guard checks which model it is and whether it may touch that file.
The sk8r must be equally conscious. Your crew might be allowed to edit a test. Only you can decide whether the behaviour it
was protecting should change. Review the work and own what you ship.

## Good to know

- **Three files hold the thread.** `TODO.md` says what's next, `log.md` says why things changed, and `sk8r.toml` holds
  the settings.
- **Local.** There's no account or server. Your chat's AI does see the files it reads, so keep passwords out of your notes.
- **Reversible.** sk8r backs up a file before changing it, and `sk8r undo` can bring the earlier version back.
- **Guard: a helmet, not a wall.** In all four AI tools, it checks file edits and stops common commands that
  would delete or move your project. A script can still get past it, and if it can't start, Codex and Antigravity
  carry on without it. Keep a backup outside the project.
- **Private files.** sk8r's checks help keep your private notes out of shared repositories.

## I have opinions. Quite a few of them, actually.

When I start something, I want to finish it. So everything here is meticulously designed for you to finish what you start.

Some people might outright claim, “This is just stupid. He's just wasting your time.” I don't care. I have things to finish.

You are free to disagree with every opinion I have. It's your project, after all.

## Why open source?

sk8r is part of my toolkit, and a toolkit is supposed to be extremely personal. It is only valuable if it has what you need.

You could give me the finest set of tools money can buy, made in the USA. If I'm sitting in India trying to undo a bolt that
none of those sockets fit, what good is that expensive toolkit to me?

What I value the most about AI is that I can take an idea, put it together in a language I understand, and share it with
programmers who are much better than me at some things.

Someone seeing this might think, “Hey, I can implement it in C. It would be super fast.”<br>
Someone would say, “Hold on, don't rush. Let's try it in Rust first.”<br>
Someone would say, “I need to think about memory management.”

Fantastic. Now we have something we can run, measure, argue over and improve.

**Take what you need. Change what you disagree with. Throw away what you don't want. Build something better.**
And if AI companies take a few ideas and make my life easier, I'll happily use whatever they offer.

## What vibe coding is for me

All you need is a vision and perseverance. You can have a literal army of AI agents working under you. Under your watchful
eye, your vision comes to life.

How beautiful is that?

— Akash

---

<p align="center">
  <a href="https://github.com/code-kasha/sk8r/blob/main/src/sk8r/docs/using/questions.md">Guides and answers</a> ·
  <a href="https://github.com/code-kasha/sk8r/blob/main/src/sk8r/docs/INDEX.md">How it's built</a> ·
  <a href="https://github.com/code-kasha/sk8r/releases">Releases</a> ·
  <a href="https://github.com/code-kasha/sk8r/blob/main/LICENSE">Apache-2.0 license</a>
</p>
