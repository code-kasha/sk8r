# Changelog

## [2.0.0](https://github.com/code-kasha/sk8r/releases/tag/v2.0.0) · 31 December 2026

sk8r now keeps the plan, decisions and handoffs in your project so you can
resume work in Claude Code, Codex, Google Antigravity or OpenCode.

- Use `sk8r context` to pick up the next step. Tools with MCP support can
  read the same project records.
- The guard explains why it refused a change and what you can do next.
- `sk8r undo restore` now restores one change. Use `--all` to go back to
  the first setup.
- Git-tracked handoffs stay hidden unless the project explicitly shares them.

**Upgrading from 0.7?** [Review the setup and script changes](src/sk8r/docs/releasing.md#if-you-used-07-from-github)
before running setup again.

## Earlier milestones

The [development history](src/sk8r/docs/releasing.md#the-steps-on-the-way)
covers the GitHub tags from 0.1.0 through 0.9.0.
