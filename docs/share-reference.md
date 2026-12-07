# Share command and settings reference

## Shareable lists: `sk8r share`

Tell your AI which repository-relative UTF-8 files to list in `sk8r.toml` and review the list. Each entry names one file.

```toml
[share]
include = ["notes/reading-list.csv", "progress.md"]
```

Run `sk8r share --dry-run` to check the files and preview replacements. Run `sk8r share --yes`
to create an export under `share/<project>/<timestamp>/` beside the user defaults file. Use
`--to DIR` for a new directory outside the project, or when the project name cannot be used as a
directory name. Use `--project PATH` to select a repository and `--json` for one result object.
Applying in JSON mode requires `--yes`.

The export replaces the home directory, user name and machine name with `<home>`, `<user>` and
`<machine>`. A generated README counts the replacements by file. The command refuses links,
private folders, filenames containing local identifiers, and likely secrets. The checks are
heuristic. Review the local export before publishing it in your own tools.

For `.json` files, share checks decoded strings, including object keys, and keeps other formatting.
It refuses invalid JSON or a replacement that would give distinct keys the same name.
