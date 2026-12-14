# Contributing to sk8r

Thanks for helping. sk8r is small on purpose: a standard-library Python tool whose behaviour is
predictable, previewable and undoable. Contributions that keep it that way are very welcome.

<!-- 2.0 notice (Akash, logs 510 and 520): remove when 2.0 is released -->
> **sk8r 2.0 is on its way.** It will be sk8r's stable release. Before it lands, the repository's layout and the
> docs are being reorganised, so some pages are moving. Old links keep working until 2.0, and 2.0 comes with an
> upgrade guide. Thanks for bearing with it, it won't be long. Feedback and issues are welcome.
> [See what's open](https://github.com/code-kasha/sk8r/issues).
<!-- end 2.0 notice -->

## Good first contributions

- **A preset for your stack.** Presets are data files: how a kind of project is detected, which
  tabs it runs, how its dependencies are installed and which local settings it needs. Rails,
  Laravel, Go, plain Node, Flask and Spring Boot are all missing. See
  [docs/contributing-presets.md](docs/contributing-presets.md).
- **A field result.** Set a real project up with sk8r and write down what happened, including what
  went wrong. See [results/README.md](results/README.md) for the format.
- **Docs and error messages.** If a message confused you, it will confuse others.
- Issues labelled [`good first issue`](https://github.com/code-kasha/sk8r/labels/good%20first%20issue).

For anything larger, open an issue first so we can agree on the shape before you write code.

## Development setup

You need [uv](https://docs.astral.sh/uv/) and Git. Python 3.11 or later is fetched by uv if needed.

```bash
git clone https://github.com/code-kasha/sk8r
cd sk8r
uv sync                                        # sk8r plus the development tools
uv run sk8r --version
uv run pytest -n auto                          # the full test suite
```

## The checks every change passes

```bash
uv run ruff format --check     # formatting
uv run ruff check              # lint (Google-style docstrings, 120 columns)
uv run basedpyright            # types (basic mode)
uv run pytest -n auto
```

Tests are written with `unittest`. To run them serially with the standard library runner,
use `uv run python -m unittest discover -s tests`.

CI runs the same commands on Linux, macOS and Windows with Python 3.11 (the oldest supported)
and 3.15 (the newest). Fix findings rather than silencing them; a `noqa` or `type: ignore` needs a
reason beside it.

**Trying sk8r on a Mac is a contribution in itself.** sk8r has not been run on a real Mac yet; if you
have one, set up a project with it and file a [platform report](https://github.com/code-kasha/sk8r/issues/new?template=platform_report.yml).

## Engineering rules

- **Standard library only at runtime.** No runtime dependencies; development tools are fine.
- **Cross-platform.** Use `pathlib`, explicit UTF-8, and subprocess argument lists, never shell
  strings. Think about Windows (`.exe`, `.cmd`, CRLF) and POSIX alike.
- **Tests come with the change**, in temporary directories and temporary Git repositories. Never
  run tests against a real project, a real `.env` or a real editor configuration.
- **Ask before acting.** Anything that writes, installs or launches is shown first and needs a yes
  or `--yes`. Anything that writes is journalled so `sk8r undo` can reverse it.
- **Never print secrets.** `.env` values must not appear in output, JSON, logs or journals.
- **Never touch processes sk8r did not start.**

## Commits and pull requests

- One logical change per pull request, with tests and updated docs.
- Describe what changed, what you tested and on which platforms, and what you did not test.
- If an AI assistant helped, say so in the pull request; you remain responsible for the change.
- Be kind. See the [Code of Conduct](CODE_OF_CONDUCT.md).

We aim to reply to new issues and pull requests within a few days, even when a full review takes
longer. If you have heard nothing after a week, a friendly ping is welcome.

## Reporting bugs

Open an issue with your platform, Python version, `sk8r --version`, the command you ran and its
output (`--json` output is ideal). Remove any secrets first. Security problems go privately
through [SECURITY.md](SECURITY.md).
