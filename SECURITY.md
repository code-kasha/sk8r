# Security policy

## Reporting a vulnerability

Please report security problems **privately** through GitHub's
[private vulnerability reporting](https://github.com/code-kasha/sk8r/security/advisories/new),
not in a public issue. Include the sk8r version, your platform, steps to reproduce and the impact
you see. You can expect an acknowledgement within a week.

## What counts

sk8r runs commands from a project's `sk8r.toml`, edits `.env` files and writes editor settings, so
these matter most:

- a way to make sk8r run a command, write a file or install something **without** the user's
  confirmation;
- a way for `sk8r.toml`, `t3.json` or a preset to escape the repository folder;
- any `.env` value appearing in sk8r's output, JSON, logs or journal;
- `sk8r undo` or the start check deleting or stopping something sk8r did not create;
- damage to editor settings beyond sk8r's own entries.

## A note on trust

Running `sk8r setup`, `sk8r start` or `sk8r run --yes` executes the commands declared in that
project's `sk8r.toml`, just as running a project's own scripts would. Review the plan sk8r shows
before approving it in a repository you do not trust.

## Supported versions

sk8r is pre-1.0; fixes go into the latest release only.
