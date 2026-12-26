"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium), Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

import re

from sk8r.core.errors import GitError, GitOperationForbiddenError

_ALLOWED_SUBCOMMANDS = frozenset(
    {
        "rev-parse", "status", "branch", "cat-file", "rev-list",
        "log", "diff", "ls-files", "config", "add", "commit",
    }
)

_SUBCOMMAND_FLAGS: dict[str, frozenset[str]] = {
    "rev-parse": frozenset(
        {
            "--verify", "--quiet", "--abbrev-ref", "--symbolic-full-name",
            "--is-bare-repository", "--show-toplevel", "--git-dir", "--git-common-dir",
        }
    ),
    "status": frozenset({"--porcelain=v1", "-z", "-uall", "--short"}),
    "branch": frozenset({"--list"}),
    "cat-file": frozenset({"-s", "-p", "-e", "-t"}),
    "rev-list": frozenset({"--left-right", "--count"}),
    "log": frozenset(
        {
            "--oneline", "--no-merges", "--stat", "--name-only", "--name-status",
            "--branches", "--tags", "--remotes", "--root", "--no-renames", "-c", "-z",
        }
    ),
    "diff": frozenset(
        {
            "--stat", "--name-only", "--name-status", "--cached", "--staged",
            "--numstat", "--shortstat", "--no-ext-diff", "--no-textconv", "-z",
        }
    ),
    "ls-files": frozenset({"-z", "--cached", "--others", "--exclude-standard", "--error-unmatch", "--with-tree=HEAD"}),
    "config": frozenset({"--name-only", "--get-regexp", "--includes", "--local", "--global", "--system", "--null"}),
    "add": frozenset({"-N", "--intent-to-add"}),
    "commit": frozenset({"--no-verify", "--no-gpg-sign", "--only", "-m", "--allow-empty"}),
}

_SUBCOMMAND_PREFIXES: dict[str, tuple[str, ...]] = {
    "branch": ("--format=",),
    "log": ("--format=",),
    "rev-list": ("--max-count=",),
}

_COUNT_FLAG_RE = re.compile(r"^-n\d+$")

_SINGLE_VALUE_SAFE_KEYS = frozenset(
    {"user.name", "user.email", "core.autocrlf", "core.eol", "core.longpaths"}
)

BASE_GIT_OVERRIDES = (
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
    "-c", "core.editor=false",
    "-c", "core.sshCommand=false",
    "-c", "core.askPass=",
    "-c", "credential.helper=",
    "-c", "diff.external=",
    "-c", "gpg.program=false",
    "-c", "commit.gpgsign=false",
    "-c", "tag.gpgsign=false",
    "-c", "protocol.allow=never",
)


def validate_ref_name(ref: str) -> str:
    if not ref or not ref.strip():
        raise GitError("sk8r: Git ref name can't be empty.", message_id="core.10b")
    if "\n" in ref or "\r" in ref or "\x00" in ref:
        raise GitError(
            "sk8r: line breaks in Git object names are not allowed.",
            message_id="core.19",
        )
    if ref.startswith("-"):
        raise GitError(f"sk8r: unsafe Git ref `{ref}`.", message_id="core.10b")
    return ref


def _flag_allowed(subcommand: str, token: str) -> bool:
    if token in _SUBCOMMAND_FLAGS[subcommand]:
        return True
    prefixes = _SUBCOMMAND_PREFIXES.get(subcommand, ())
    if prefixes and token.startswith(prefixes):
        return True
    return subcommand in ("log", "rev-list") and _COUNT_FLAG_RE.match(token) is not None


def check_command_allowed(args: tuple[str, ...]) -> None:
    if not args:
        raise GitOperationForbiddenError(
            "sk8r: empty Git command is not allowed.",
            message_id="core.10f",
        )
    subcommand = args[0]
    if subcommand not in _ALLOWED_SUBCOMMANDS:
        raise GitOperationForbiddenError(
            f"sk8r: core Git doesn't run `{subcommand}`; it can only look and make a local commit.",
            message_id="core.10f",
        )
    seen_flags: set[str] = set()
    skip_next = False
    for token in args[1:]:
        if skip_next:
            skip_next = False
            continue
        if token == "--":
            break
        if token.startswith("-"):
            if not _flag_allowed(subcommand, token):
                raise GitOperationForbiddenError(
                    f"sk8r: core Git doesn't allow `{subcommand} {token}`.",
                    message_id="core.10f",
                )
            seen_flags.add(token)
            if (subcommand == "commit" and token == "-m") or (
                subcommand == "config" and token == "--get-regexp"
            ):
                skip_next = True
    if subcommand == "branch" and "--list" not in seen_flags:
        raise GitOperationForbiddenError(
            "sk8r: core Git only lists branches; it can't create, rename, or delete branches.",
            message_id="core.10f",
        )
    if subcommand == "config" and not {"--name-only", "--get-regexp"}.issubset(seen_flags):
        raise GitOperationForbiddenError(
            "sk8r: core Git doesn't edit Git configuration.",
            message_id="core.10f",
        )


def parse_dynamic_overrides(raw_keys: str) -> tuple[str, ...]:
    overrides: list[str] = []
    filter_names: set[str] = set()
    for raw_key in set(raw_keys.splitlines()):
        key = raw_key.strip()
        if not key:
            continue
        if key.startswith("filter."):
            parts = key.split(".")
            if len(parts) >= 3:
                filter_names.add(".".join(parts[1:-1]))
        elif (key.startswith("diff.") and key.endswith((".textconv", ".command"))) or (
            key.startswith("merge.") and key.endswith(".driver")
        ):
            overrides.extend(["-c", f"{key}="])
        elif key.startswith("gpg.") and key.endswith(".program"):
            overrides.extend(["-c", f"{key}=false"])
    for name in sorted(filter_names):
        overrides.extend(
            [
                "-c", f"filter.{name}.clean=",
                "-c", f"filter.{name}.smudge=",
                "-c", f"filter.{name}.process=",
                "-c", f"filter.{name}.required=false",
            ]
        )
    return tuple(overrides)


def extract_local_safe_keys(raw_keys: str) -> frozenset[str]:
    found = {line.strip().lower() for line in raw_keys.splitlines() if line.strip()}
    return frozenset(found & _SINGLE_VALUE_SAFE_KEYS)
