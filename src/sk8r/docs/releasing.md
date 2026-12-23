# Paired release checklist

Use this checklist for each code and public docs release until sk8r 2.0 has a dedicated directory in `sk8r-docs`.

1. Agree on the release scope and pair the code and docs changes with links to the tracking issues. Record the candidate commit in each repository.
2. In the code repository, update the package version and homepage. Run the core suite, doc sync, type checks, and wheel build. Check that the wheel includes the packaged docs and license.
3. In the public docs repository, rerun every runnable example against that exact code candidate. Use temporary project and state directories. Record the code SHA, platform, Python version, and results, and label any interactive walkthrough that still needs a live run.
4. Update both short homepages together. Show the current 2.0 foundation version and link to live 1.x. Pin public links to the code tag, including its packaged docs index and any linked decision records. Publish or resolve the code tag before publishing docs that link to it.
5. Review the pair together. After publication, check that the tag resolves to the reviewed code commit, the public docs point to the same release, and links resolve. Record both published SHAs in the release issue.

## Verified baseline

`v0.3.0` at `c547b4a` pairs with [public docs at `3bd2ec7`](https://github.com/code-kasha/sk8r-docs/tree/3bd2ec75ed9834ff229f70a4c2699cfe4df2197b).
The suite passed 49 tests across Python 3.11–3.13 CI with `ruff`, `pyright`, and wheel build green, and all 9 public examples passed on Windows with Python 3.14.5.

## v0.3.1

`v0.3.1` at `24250dd` added safe local commits (`sk8r commit` over `CoreGit`) and explicit opt-in extension loading (`--ext` / `sk8r ext list|run` via `CoreConnection`).

## v0.4.0 candidate

Adds core safety hardening (committed-but-unrecorded undo recovery markers, centralized private-state symlink/reparse protection, lock diagnostics, acyclic `sk8r.core`), the first Bucket 2 AI-client truck (`sk8r.trucks.agy`, opt-in via `--ext agy`, with the dedicated `sk8r-agy-hook` console script), Markdown handoff/Pulse/Doctor/Setup hardening, and Windows Python 3.12 CI coverage.
[Antigravity truck reference](code/trucks/agy.md) · [Antigravity user guide](using/antigravity.md) · [Recovery guide](using/recovery.md)

Pair `code-kasha/sk8r-docs` with the `v0.4.0` tag after Akash reviews and merges the release PR.
