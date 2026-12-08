# Result: serving MDN's beginner CSS example

**Date** 2026-12-07 · **Platforms** Windows 11 and Ubuntu under WSL 2 · **Build**
[sk8r 1.4.1 from PyPI](https://pypi.org/project/sk8r/1.4.1/)

**Outcome.** On both platforms, sk8r detected the static site, wrote its run configuration,
and registered one server action in temporary T3 Code settings. The action's command served
the homepage with **HTTP 200** at `http://127.0.0.1:8765/`. The run needed Python and Git
and had no app dependencies to install.

## The project

MDN's [beginner-html-site-styled](https://github.com/mdn/beginner-html-site-styled) is a
CC0 one-page CSS tutorial example. The fresh clones used
[`ce5b1ce`](https://github.com/mdn/beginner-html-site-styled/commit/ce5b1ceef4a83bd7fcb69571a0c8bfbc2e7b4129).
The root `index.html` matched the shipped `python-server` preset. There was no existing
`sk8r.toml` or `t3.json`, database, or Docker setup.

## What happened

| Step | Result | Windows | Ubuntu (WSL 2) |
|---|---|---:|---:|
| Shallow clone | Fresh copy of the example | 1.25 s | 1.22 s |
| `sk8r run --dry-run --set port=8765` with T3 settings mode | Proposed a `serve` profile using `python -m http.server 8765` and one `server` action | 0.63 s | 0.22 s |
| Apply the same plan with `--yes` | Wrote `sk8r.toml` and the T3 settings entry. Doctor passed the path and program checks. | 1.01 s | 0.17 s |
| Run `sk8r start serve --tab server --here`, the generated action command | HTTP 200 with the expected homepage heading in the response | 0.59 s | 0.22 s |

Times measure the individual commands and the first successful HTTP response. They exclude
chat, user interaction, and tool installation. The setup left the upstream files untouched.
Settings mode left `t3.json` absent. Both servers were stopped and the temporary clones removed.

## Findings

- In 1.4.1, the shipped `python-server` profile has no `check_url` or `preview_url`. The setup
  report therefore reads “cannot verify: no check_url or preview_url.” The HTTP 200 above
  came from a separate request after starting the generated action.
- Python's stock `http.server` command binds on all interfaces by default. The requests
  in this trial used the loopback address.
- The trial wrote an isolated settings file and ran the generated command from the shell.
  Button rendering and clicks in the T3 Code UI, AI chats, and browser rendering were
  outside this trial.
