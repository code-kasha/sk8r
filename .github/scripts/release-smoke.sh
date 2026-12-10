#!/usr/bin/env bash
# The release smoke test: run the installed sk8r as a user would, in a fresh repository.
# Usage: release-smoke.sh <expected version>
set -euo pipefail
test "$(sk8r --version)" = "sk8r $1"
sk8r guide --json > /dev/null
sk8r presets list > /dev/null
project="$(mktemp -d)"
git -C "$project" init -q -b main
printf '%s\n' '## Phase 1' '- [ ] Smoke task' > "$project/TODO.md"
git -C "$project" add TODO.md
git -C "$project" -c user.name=ci -c user.email=ci@example.invalid commit -q -m first
touch "$project/manage.py"
sk8r doctor --project "$project"
sk8r run --dry-run --json --t3 off --project "$project" > /dev/null
sk8r status --project "$project" || true  # no sk8r.toml yet: reports, never crashes
test ! -e "$project/sk8r.toml"  # a dry run writes nothing

before="$(git -C "$project" status --porcelain --untracked-files=all)"
sk8r pack init --yes --project "$project"
# Change progress so the refresh writes a new generated block, then put back the plan as
# pack init left it (with the Pulse it adds), so undo can reverse every recorded change.
cp "$project/TODO.md" "$project/TODO.before"
sed 's/- \[ \] Smoke task/- [x] Smoke task/' "$project/TODO.before" > "$project/TODO.md"
sk8r pack --project "$project"
grep -Fq '**Progress:** 1/1 tasks done.' "$project/docs/context-pack.md"
mv "$project/TODO.before" "$project/TODO.md"
sk8r undo --yes --project "$project"
test ! -e "$project/sk8r.toml"
test ! -e "$project/docs/context-pack.md"
after="$(git -C "$project" status --porcelain --untracked-files=all)"
test "$after" = "$before"
