# Field results

Real projects set up with sk8r inside T3 Code, recorded with what happened, what failed and what
changed in sk8r because of it. Paths are relative and no settings values are recorded.

| Project | Date | Build | Result |
|---|---|---|---|
| [6,242 files outside the project](cyberpunk-2077.md) (not code) | 2026-12-03 | `9a4ce05` and `eb42c4a` (pre-1.4.0; features shipped in 1.4.0) | **6,242 files checkpointed; saves switched and back, all 84 identical**; 1 finding (hard links), fixed |
| [rootstock](rootstock.md) | 2026-11-15 | `11cb62a` (public 0.1.0, fresh install) | **Fresh install, one approval → HTTP 200 in 88 s**; 5 findings (status without a plan, nested task list, optional settings shown as required, Django preset on 0.0.0.0, outdated Ctrl+R advice); undone afterwards |
| [operations-api](operations-api.md) | 2026-11-15 | `4b9f007` (Step 2.14) | **One approval → HTTP 200 in about 11 s**; 3 T3 buttons; 346 project tests still passing |
| [lead-platform](lead-platform.md) | 2026-11-15 | `8a5321a` → `dd9bc99` | Four attempts; each failure became a fix (8 fixes across Steps 2.10–2.14); dependencies installed, migrations ran, start not yet confirmed |

## Headline numbers

- **1 sentence + 1 approval** to configure, install, fill app settings, add T3 buttons and confirm a
  start (operations-api).
- **About 11 seconds** from approval to a verified HTTP 200, with dependencies already present.
- **8 sk8r fixes** traced directly to the lead-platform attempts.
- **0** `.env` values printed or stored in any output, journal or result.
- sk8r's own test suite at the time: **359 tests** on Windows and Linux (Python 3.11 and 3.14).

## How to add a result

Record the date, platform, build (commit), the user's words and approvals, sk8r's plan, the four
states (configured, dependencies installed, dry-run verified, launched), the terminal output sk8r
kept (`.git/sk8r/verify/*.log`), and the limits. Never paste `.env` contents.
