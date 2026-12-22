# Paired release checklist

Use this checklist for each code and public docs release until sk8r 2.0 has a dedicated directory in `sk8r-docs`.

1. Agree on the release scope and pair the code and docs changes with links to the tracking issues. Record the candidate commit in each repository.
2. In the code repository, update the package version and homepage. Run the core suite, doc sync, type checks, and wheel build. Check that the wheel includes the packaged docs and license.
3. In the public docs repository, rerun every runnable example against that exact code candidate. Use temporary project and state directories. Record the code SHA, platform, Python version, and results, and label any interactive walkthrough that still needs a live run.
4. Update both short homepages together. Show the current 2.0 foundation version and link to live 1.x. Pin public links to the code tag, including its packaged docs index and any linked decision records. Publish or resolve the code tag before publishing docs that link to it.
5. Review the pair together. After publication, check that the tag resolves to the reviewed code commit, the public docs point to the same release, and links resolve. Record both published SHAs in the release issue.

## Verified baseline

`v0.2.0` at `c09b10e` pairs with [public docs at `fb03e7c`](https://github.com/code-kasha/sk8r-docs/tree/fb03e7c15cb709c9e530e17d70161ed099632843).
The core suite passed 44 tests across Python 3.11–3.13 CI with `ruff`, `pyright`, and wheel build green.

## Proposed v0.3.0 scope

Add a thin, zero-dependency stdlib CLI entry point (`sk8r.cli`, `[project.scripts] sk8r = "sk8r.cli:main"`, and `python -m sk8r`) wrapping `Project` and `sk8r.docs`, leaving `sk8r.core` untouched and independent of AI clients.
[CLI reference](code/cli.md) · [Issue #16](https://github.com/code-kasha/sk8r/issues/16) · [Issue #17](https://github.com/code-kasha/sk8r/issues/17)
