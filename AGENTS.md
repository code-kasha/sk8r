# Working on sk8r

- Never read `README.md`; it is for people. Read `src/sk8r/docs/agents.md` instead. Only exception: your task is to edit the README.
- Read the task and acceptance criteria before editing. Do not edit files without Akash's go-ahead.
- Keep the core independent of AI clients; put client behaviour in trucks.
- Keep every code and test file focused on one job and under 300 lines.
- Keep `.py` files comment-free: one opening module docstring (`Written by`, `Reviewed by`, `Date`, `Docs`), no inline comments. Classes and their methods may also have short docstrings, for trucks and other object-oriented code, because editors show them. List all reviewing models in `Reviewed by:` in review order (comma-separated); each reviewer verifies their name is listed in order, and merge commits carry Akash as reviewer alongside author/co-author/tester attribution.
- Put design decisions and "why" docs in `src/sk8r/docs/` (start at `src/sk8r/docs/INDEX.md`) and keep them in sync with code changes.
- Keep root files minimal: add only what the commit needs, and remove replaced files promptly.
- Keep tests few, fast, and high-signal — test safety boundaries and real regressions, not trivial cases. Use temporary folders only; leave personal settings and real project files alone.
- Run the checks before reporting. Report what changed, what you verified, and anything still open. Akash decides acceptance, merging, and publication.
