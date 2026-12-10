"""`sk8r step new`: check a recorded claim, then create the step branch (Step 4.3).

The claim is read from the records branch's committed plan and settings, never from
the working tree, so only a recorded claim counts (D24: sk8r does not write it). Every
check runs before anything changes; the first failure refuses with nothing changed.
After one approval sk8r runs at most two Git commands, ``git branch <base> <records>``
(only with ``--create-base``) and ``git switch -c <branch> <base>``. It never merges,
stashes or discards work, and writes no files, so nothing is journalled.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sk8r.config import ConfigError
from sk8r.git import GitError, find_root, run_git, run_git_bytes
from sk8r.paths import PathError
from sk8r.status import dirty_counts, gather_snapshot

STEP_VERSION = 1
# Files Git leaves in the Git folder while an operation is unfinished.
_IN_PROGRESS = (
    ("MERGE_HEAD", "a merge"),
    ("rebase-merge", "a rebase"),
    ("rebase-apply", "a rebase or am"),
    ("CHERRY_PICK_HEAD", "a cherry-pick"),
    ("REVERT_HEAD", "a revert"),
    ("BISECT_LOG", "a bisect"),
)


class StepRefused(Exception):
    """A check failed; nothing was changed."""

    def __init__(self, code: str, message: str, fix: str) -> None:
        """Record the stable ``code``, what is wrong and what to do."""
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix


@dataclass
class StepPlan:
    """Everything `step new` found and will do; JSON-ready through :func:`dataclasses.asdict`."""

    branch: str
    base: str
    create_base: bool
    start: str
    records: str
    records_revision: str
    plan: str
    assignee: str
    display_name: str
    tasks: list[dict[str, Any]]
    previous: str | None
    commands: list[list[str]]
    notes: list[str] = field(default_factory=list)
    other_steps: list[dict[str, Any]] = field(default_factory=list)


def _exists(root: Path, branch: str) -> bool:
    try:
        run_git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], root)
        return True
    except GitError:
        return False


def _valid_name(root: Path, name: str, what: str) -> None:
    problem = name.startswith("-")
    if not problem:
        try:
            run_git(["check-ref-format", "--branch", name], root)
        except GitError:
            problem = True
    if problem:
        raise StepRefused(
            "invalid-name", f"{what} {name!r} is not a valid branch name.", "Choose a valid Git branch name."
        )


def plan_step(project: Path, branch: str, base: str, *, create_base: bool = False) -> StepPlan:
    """Run every check for ``sk8r step new`` and return the plan; raise :class:`StepRefused` on the first failure."""
    # 1. A repository with commits and a readable plan on the records branch.
    try:
        root = find_root(project)
        snapshot = gather_snapshot(root, committed_only=True)
    except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
        raise StepRefused(
            "records-unreadable",
            f"cannot read the recorded plan: {exc}",
            "Commit sk8r.toml and the plan on the records branch first.",
        ) from exc
    if branch == base:
        raise StepRefused("same-branch", "the step branch and its base are the same.", "Name the base with --from.")
    _valid_name(root, branch, "Branch")
    _valid_name(root, base, "Base")
    source = snapshot.data["source"]
    records, revision, plan_path = source["branch"], source["revision"], source["plan"]
    notes: list[str] = []
    if any(w["code"] == "config-disagreement" for w in snapshot.data["warnings"]):
        notes.append(f"Your working tree's sk8r.toml differs from {records}'s committed one; the committed one counts.")

    # 2. No unfinished Git operation.
    gitdir = Path(run_git(["rev-parse", "--absolute-git-dir"], root).strip())
    for name, what in _IN_PROGRESS:
        if (gitdir / name).exists():
            raise StepRefused(
                "operation-in-progress",
                f"{what} is in progress.",
                "Finish or abort it with Git first; sk8r does not touch it.",
            )

    # 3. No staged, unstaged or conflicted changes; untracked files are allowed.
    dirty = dirty_counts(
        run_git_bytes(["--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"], root)
    )
    if dirty["staged"] or dirty["unstaged"] or dirty["conflicted"]:
        counts = ", ".join(f"{dirty[k]} {k}" for k in ("staged", "unstaged", "conflicted") if dirty[k])
        raise StepRefused(
            "uncommitted-changes",
            f"the checkout has uncommitted changes ({counts}).",
            "Commit your work first (a claim too: only a committed claim counts); sk8r never stashes or discards it.",
        )
    if dirty["untracked"]:
        notes.append(
            f"{dirty['untracked']} untracked file(s) stay in the folder; Git refuses a switch that would overwrite one."
        )

    # 4. A recorded claim with one assignee, a known and active teammate when teammates are configured.
    config = snapshot.config
    plan = snapshot.joined()
    claim_notes = [f"{w.file or plan_path}:{w.line}: {w.message}" for w in plan.claim_warnings(branch)]
    notes.extend(claim_notes)

    # 5. The pulse check (P3): a flatlined Pulse blocks new work; a skipped beat is only behind.
    from sk8r.pulse import judge

    pulse = judge(root, config, plan, snapshot.plan_text, records)
    if pulse is not None and pulse.state == "flatlined":
        reason = pulse.reasons[0].message.rstrip(".")
        reason = reason[:1].upper() + reason[1:]
        raise StepRefused(
            "pulse-flatlined",
            f"Pulse check failed: flatlined. {reason}.",
            "Update the Pulse, then start new work.",
        )
    if pulse is not None and pulse.state == "skipped":
        notes.append(f"The Pulse skipped a beat: run sk8r pack on {records} to revive it.")
    open_locks = [t for t in plan.tasks if not t.completed and t.field("branch")]
    claims = [t for t in open_locks if t.field("branch") == branch]
    where = f"{plan_path} on {records}@{revision[:7]}"
    if not claims:
        raise StepRefused(
            "no-claim",
            f"no open task in {where} claims branch {branch!r}.",
            "\n".join(claim_notes)
            or f"Put `assigned_to` and `branch: {branch}` on the task's first line on {records} and commit it.",
        )
    assignees = {t.assignee for t in claims}
    if None in assignees:
        line = next(t.line for t in claims if t.assignee is None)
        raise StepRefused(
            "claim-unassigned",
            f"L{line} claims {branch!r} without an assignee.",
            "\n".join(claim_notes) or f"Add `assigned_to` to the task's first line on {records} and commit it.",
        )
    if len(assignees) > 1:
        raise StepRefused(
            "claim-conflict",
            f"open tasks with different assignees claim {branch!r}: {', '.join(sorted(a for a in assignees if a))}.",
            "One model per step: correct the claims on the records branch.",
        )
    assignee = claims[0].assignee or ""
    display_name = assignee
    if config.teammates:
        found = config.teammate(assignee)
        if found is None:
            raise StepRefused(
                "assignee-unknown",
                f"{assignee!r} is not in the registry ([teammates] on {records}).",
                "Add the teammate to sk8r.toml on the records branch, or correct the assignee.",
            )
        if not found[1].active:
            raise StepRefused(
                "assignee-inactive",
                f"{assignee!r} is marked active = false.",
                "Reassign the task on the records branch.",
            )
        display_name = found[1].display_name

    # 5. The step branch must be new.
    if _exists(root, branch):
        raise StepRefused(
            "branch-exists",
            f"branch {branch!r} already exists.",
            f"Switch to it with `git switch {branch}` to resume; step new only starts steps.",
        )
    remotes = [
        ref
        for ref in run_git(["for-each-ref", "--format=%(refname:short)", "refs/remotes"], root).split()
        if ref.endswith("/" + branch)
    ]
    if remotes:
        notes.append(f"A remote branch has the same name: {', '.join(remotes)}.")

    # 6. The base: existing, or created from the records branch only on request.
    commands: list[list[str]] = []
    base_exists = _exists(root, base)
    if base_exists:
        start = run_git(["rev-parse", "--verify", f"refs/heads/{base}^{{commit}}"], root).strip()
        behind = int(run_git(["rev-list", "--count", f"{start}..{revision}"], root).strip() or 0)
        if behind:
            notes.append(
                f"{base} is {behind} commit(s) behind {records}; after switching, `git merge {records}` "
                "brings in the record updates (sk8r does not merge)."
            )
    elif create_base:
        start = revision
        commands.append(["git", "branch", base, revision])
    else:
        local = run_git(["for-each-ref", "--format=%(refname:short)", "refs/heads"], root).split()
        close = difflib.get_close_matches(base, local, n=3, cutoff=0.6)
        hint = f" Did you mean {', '.join(close)}?" if close else ""
        raise StepRefused(
            "base-missing",
            f"base branch {base!r} does not exist.{hint}",
            f"Name an existing branch with --from, or add --create-base to start {base!r} at {records}'s tip.",
        )
    commands.append(["git", "switch", "-c", branch, base])
    previous = run_git(["rev-parse", "--abbrev-ref", "HEAD"], root).strip()
    others = [
        {"line": t.line, "task": t.text, "assignee": t.assignee, "branch": t.field("branch")}
        for t in open_locks
        if t.field("branch") != branch
    ]
    return StepPlan(
        branch=branch,
        base=base,
        create_base=not base_exists,
        start=start,
        records=records,
        records_revision=revision,
        plan=plan_path,
        assignee=assignee,
        display_name=display_name,
        tasks=[{"line": t.line, "task": t.text} for t in claims],
        previous=None if previous == "HEAD" else previous,
        commands=commands,
        notes=notes,
        other_steps=others,
    )


def apply_step(project: Path, plan: StepPlan) -> list[str]:
    """Run the plan's Git commands and return what to tell the person."""
    root = find_root(project)
    for command in plan.commands:
        run_git(command[1:], root)
    back = [f"git switch {plan.previous}" if plan.previous else f"git switch --detach {plan.start[:12]}"]
    back.append(f"git branch -d {plan.branch}")
    if plan.create_base:
        back.append(f"git branch -d {plan.base}")
    return [
        f"Switched to {plan.branch} at {plan.start[:7]}, for {plan.display_name}.",
        "To go back: " + "; ".join(back),
    ]


def render_plan(plan: StepPlan) -> str:
    """The plan as text, without a final newline."""
    who = plan.display_name if plan.display_name == plan.assignee else f"{plan.display_name} ({plan.assignee})"
    base = (
        f"{plan.base}, created at {plan.records}'s tip {plan.start[:7]}"
        if plan.create_base
        else f"{plan.base} at {plan.start[:7]}"
    )
    lines = [f"Step: {plan.branch}"]
    lines += [f"  Task: {plan.plan}:{t['line']} {t['task']}" for t in plan.tasks]
    lines += [
        f"  Claim read from: {plan.records}@{plan.records_revision[:7]} (committed)",
        f"  Assignee: {who}",
        f"  Base: {base}",
    ]
    lines += [f"  Note: {note}" for note in plan.notes]
    if plan.other_steps:
        lines.append("Other open steps holding branches (one checkout has one active task writer):")
        lines += [
            f"  {plan.plan}:{s['line']} {s['task']} | {s['assignee'] or 'unassigned'} | {s['branch']}"
            for s in plan.other_steps
        ]
    lines.append("Will run:")
    lines += [f"  {i}. {' '.join(c)}" for i, c in enumerate(plan.commands, 1)]
    return "\n".join(lines)


def command(args: argparse.Namespace) -> int:
    """``sk8r step new``: refuse, show the plan, ask once, then create and switch."""
    project = args.project or Path.cwd()

    def emit(data: dict[str, Any]) -> None:
        print(json.dumps({"step_version": STEP_VERSION, "action": "new", **data}, ensure_ascii=False))

    try:
        plan = plan_step(project, args.branch, args.base, create_base=args.create_base)
    except StepRefused as refusal:
        if args.json:
            emit({"ok": False, "refused": {"code": refusal.code, "message": refusal.message, "fix": refusal.fix}})
        else:
            print(
                f"sk8r: refused [{refusal.code}]: {refusal.message}\nFix: {refusal.fix}\nNothing changed.",
                file=sys.stderr,
            )
        return 1
    if args.json and not args.yes:
        emit({"ok": True, "done": False, "plan": asdict(plan)})
    elif not args.json:
        print(render_plan(plan))
    if args.dry_run:
        if not args.json:
            print("Dry run: nothing changed.")
        return 0
    if not args.yes:
        confirmed = False
        if sys.stdin.isatty():
            try:
                confirmed = input(f"Create {plan.branch} and switch to it? [y/N] ").strip().lower() in ("y", "yes")
            except EOFError:
                confirmed = False
        if not confirmed:
            print("sk8r: confirmation required; review the plan and use --yes. Nothing changed.", file=sys.stderr)
            return 1
    try:
        messages = apply_step(project, plan)
    except GitError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        if plan.create_base and _exists(find_root(project), plan.base):
            print(
                f"sk8r: {plan.base} was created; remove it with `git branch -d {plan.base}` if unwanted.",
                file=sys.stderr,
            )
        return 1
    if args.json:
        emit({"ok": True, "done": True, "plan": asdict(plan), "messages": messages})
    else:
        print("\n".join(messages))
    return 0
