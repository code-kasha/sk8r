<!-- AI agents: stop here. This page is for people. Read AGENTS.md, then src/sk8r/docs/agents.md. -->

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/code-kasha/sk8r/main/.github/assets/logo-light.png">
    <img alt="sk8r" src="https://raw.githubusercontent.com/code-kasha/sk8r/main/.github/assets/logo.png" width="420">
  </picture>
</p>

<p align="center"><strong>Vibe responsibly.</strong></p>

[![CI](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml/badge.svg)](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/code-kasha/sk8r?label=release)](https://github.com/code-kasha/sk8r/releases)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)](https://github.com/code-kasha/sk8r/blob/main/pyproject.toml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/code-kasha/sk8r/blob/main/LICENSE)

sk8r is a free command-line tool for people who work with AI. It keeps the plan, the next step and the reasons behind
your decisions in your project, so a fresh chat, a teammate or a different model can pick up where you left off.

> **sk8r 2.0 is still being built here.** For everyday work, use [sk8r 1.x](https://github.com/code-kasha/sk8r-1.x).

## Your workspace. Your crew. Your responsibility.

Part of the fun of vibe coding is seeing an idea come to life in an evening. You can also create weeks of work for
yourself in that same evening.

Your AI crew is expected to follow your project's agreement. When your AI client calls the Guard before a change,
it can check who's making the change and whether they're allowed to touch that path. The client can then warn you
or block the change.

As the sk8r, you’re expected to know your workspace and follow the agreement too. Your crew might be allowed to
edit a test. Only you can decide whether the behaviour it was protecting should change. Review the work and own
what you ship.

These are our choices, and the docs say why. If yours are different, fork it and make it your own.

## Try it

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/downloads). Then, in a
practice project, ask your AI:

> Run `uvx --from git+https://github.com/code-kasha/sk8r@v0.5.0 sk8r docs read using/setup.md`, follow it, and show me
> the plan before you change anything.

This runs sk8r 2.0 without replacing an installed 1.x. Setup shows a plan first and changes nothing until you apply it.

## Good to know

- **Three files hold the thread.** `TODO.md` says what's next, `log.md` says why things changed, and `sk8r.toml` holds
  the settings.
- **Local.** There's no account or server. Your chat's AI does see the files it reads, so keep passwords out of your notes.
- **Reversible.** sk8r backs up a file before changing it, and `sk8r undo` can bring the earlier version back.
- **AI tools.** sk8r works with Claude Code, Codex, Google Antigravity and OpenCode.
- **Guard: a helmet, not a wall.** It checks file edits in all four AI tools. In Claude Code, it also stops common
  commands that would delete or move your project. A script can still get past it, so keep a backup outside the project.
- **Private files.** sk8r's checks help keep your private notes out of shared repositories.

## Learn more

[Guides](https://github.com/code-kasha/sk8r-docs) ·
[How it's built](https://github.com/code-kasha/sk8r/blob/main/src/sk8r/docs/INDEX.md) ·
[Releases](https://github.com/code-kasha/sk8r/releases) ·
[Apache-2.0 license](https://github.com/code-kasha/sk8r/blob/main/LICENSE)
