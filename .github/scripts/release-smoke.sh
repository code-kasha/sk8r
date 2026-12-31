#!/usr/bin/env bash
set -euo pipefail

project="$(mktemp -d)"
cd "$project"
git init -q -b main
git -c user.name=Trial -c user.email=trial commit -q --allow-empty -m init

version="$(sk8r --version)"
test "${version%$'\r'}" = "sk8r $1"
sk8r docs read using/start.md > /dev/null
sk8r setup apply --mode local --yes
sk8r pulse set --next "Verify the installed wheel"
sk8r handoff write --from trial --summary "Resume the release trial"
context="$(sk8r context)"
grep -Fq "Verify the installed wheel" <<< "$context"
grep -Fq "Resume the release trial" <<< "$context"

sk8r-antigravity-hook --check
sk8r-claude-hook --check
sk8r-codex-hook --check
sk8r-opencode-hook --check
