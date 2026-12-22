# Paired release checklist

Use this checklist for each code and public docs release until sk8r 2.0 has a dedicated directory in `sk8r-docs`.

1. Agree on the release scope and pair the code and docs changes with links to the tracking issues. Record the candidate commit in each repository.
2. In the code repository, update the package version and homepage. Run the core suite, doc sync, type checks, and wheel build. Check that the wheel includes the packaged docs and license.
3. In the public docs repository, rerun every runnable example against that exact code candidate. Use temporary project and state directories. Record the code SHA, platform, Python version, and results, and label any interactive walkthrough that still needs a live run.
4. Update both short homepages together. Show the current 2.0 foundation version and link to live 1.x. Pin public links to the code tag, including its packaged docs index and any linked decision records. Publish or resolve the code tag before publishing docs that link to it.
5. Review the pair together. After publication, check that the tag resolves to the reviewed code commit, the public docs point to the same release, and links resolve. Record both published SHAs in the release issue.

## Verified baseline

`v0.1.0` at `0102b08` pairs with [public docs at `3879ffe`](https://github.com/code-kasha/sk8r-docs/tree/3879ffe8dd0c356f919505383c5fadbf8e26da21).
The core suite passed 42 tests, and eight public Python examples passed on Windows with Python 3.14.5.

## Proposed v0.2.0 scope

Exercise extension API version 1 with an external adapter fixture that covers registration, version handling, and fail-closed dispatch. Choose regression tests for selected `[Untested]` boundaries from integration evidence and update the companion docs with the results. Client prompts, events, and SDK dependencies belong in trucks.
[CoreConnection reference](code/core/connection.md) · [Paired release and scope issue](https://github.com/code-kasha/sk8r/issues/7)
