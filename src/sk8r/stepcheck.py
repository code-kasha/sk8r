"""`sk8r step check`: review a step branch's own work against the records (Step 4.4, D26).

Read-only and report-only. The registry and plan come from the records branch's committed
files. Only the branch's own work is looked at (R2): non-merge commits reachable from the
branch but from neither its base nor the records branch, so work that arrived by merging
the records branch in is never the builder's. sk8r never runs the project's ``checks``.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path
from typing import Any

from sk8r.config import ConfigError
from sk8r.finish import log_name
from sk8r.git import GitError, find_root, run_git, run_git_bytes
from sk8r.paths import PathError
from sk8r.patterns import matches_any
from sk8r.questions import FOLDER
from sk8r.status import gather_snapshot
from sk8r.step import STEP_VERSION, StepRefused
from sk8r.taskcheck import uses_checks


def _exists(root: Path, branch: str) -> bool:
    try:
        run_git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], root)
        return True
    except GitError:
        return False


def trailers(body: str) -> list[str]:
    """The values of a commit message's ``Co-Authored-By`` lines, any letter case."""
    return [line.split(":", 1)[1].strip() for line in body.splitlines() if line.lower().startswith("co-authored-by:")]


def check_step(project: Path, branch: str, base: str) -> dict[str, Any]:
    """Review ``branch`` against ``base``; see the module docstring.

    Raises:
        StepRefused: the records, the branch, the base or the claim cannot be found.
    """
    try:
        root = find_root(project)
        snapshot = gather_snapshot(root, committed_only=True)
    except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
        raise StepRefused(
            "records-unreadable", f"cannot read the recorded plan: {exc}", "Commit the records first."
        ) from exc
    for name, what in ((branch, "branch"), (base, "base")):
        if not _exists(root, name):
            raise StepRefused(f"{what}-missing", f"{what} {name!r} does not exist locally.", "Name local branches.")
    config = snapshot.config
    source = snapshot.data["source"]
    records, revision, plan_path = source["branch"], source["revision"], source["plan"]
    plan = snapshot.joined()
    warnings = plan.claim_warnings(branch)
    tasks = plan.tasks
    claims = [t for t in tasks if t.field("branch") == branch and not t.completed] or [
        t for t in tasks if t.field("branch") == branch
    ]
    if not claims:
        raise StepRefused(
            "no-claim",
            f"no task in {plan_path} on {records}@{revision[:7]} claims branch {branch!r}.",
            "\n".join(f"{w.file or plan_path}:{w.line}: {w.message}" for w in warnings)
            or "Put `assigned_to` and `branch` on the task's first line, or name a branch that is still claimed.",
        )
    assignee = claims[0].assignee
    agents = config.agents
    lead = agents.lead if agents else None
    found = config.teammate(assignee) if assignee else None
    allowed = tuple(
        dict.fromkeys((*(found[1].may_create if found else ()), *(p for t in claims for p in t.may_create)))
    )
    if uses_checks(config, assignee):
        # `sk8r ask` and `sk8r finish` write there for the model.
        allowed = (*allowed, f"{FOLDER}/*.md", log_name(config, str(assignee)))
    own = [f"refs/heads/{branch}", f"^refs/heads/{base}", f"^{revision}"]
    findings: list[dict[str, str]] = []
    info = [
        {
            "code": w.code,
            "subject": f"{w.file or plan_path}:{w.line}",
            "message": f"{w.file or plan_path}:{w.line}: {w.message}",
        }
        for w in warnings
    ]

    def finding(code: str, subject: str, message: str) -> None:
        findings.append({"code": code, "subject": subject, "message": message})

    from sk8r.pulse import judge

    pulse = judge(root, config, plan, snapshot.plan_text, records)
    if pulse is not None and pulse.state == "flatlined":
        reason = pulse.reasons[0]
        finding("pulse-flatlined", f"{plan_path}:{reason.line}" if reason.line else plan_path, reason.message + ".")

    tips = run_git(["rev-parse", f"refs/heads/{branch}", f"refs/heads/{base}"], root).split()
    if tips[0] == tips[1]:
        # A step just started sits at its base's tip: "merged" would be true but misleading.
        info.append({"code": "no-commits-yet", "subject": branch, "message": f"{branch} is still at {base}'s tip."})
    else:
        try:
            run_git(["merge-base", "--is-ancestor", f"refs/heads/{branch}", f"refs/heads/{base}"], root)
            info.append(
                {
                    "code": "already-merged",
                    "subject": branch,
                    "message": f"{branch} is fully merged into {base}: tick the task and remove its lock on {records}.",
                }
            )
        except GitError:
            pass

    raw = run_git(["log", "--no-merges", "--format=%H%x1f%s%x1f%B%x1e", *own], root)
    commits = [entry.strip("\n").split("\x1f", 2) for entry in raw.split("\x1e") if entry.strip()]
    tip = run_git_bytes(["ls-tree", "-r", "-z", "--name-only", f"refs/heads/{branch}"], root)
    present = set(tip.decode("utf-8", errors="replace").split("\0"))
    names = "--name-only"
    added_log = run_git(
        ["-c", "core.quotePath=false", "log", "--no-merges", "--diff-filter=A", names, "--format=", *own], root
    )
    added = sorted({p for p in added_log.splitlines() if p and p in present})
    changed_log = run_git(["-c", "core.quotePath=false", "log", "--no-merges", names, "--format=", *own], root)
    changed = sorted({p for p in changed_log.splitlines() if p})

    for path in added:
        if agents is not None and matches_any(agents.never_create, path):
            finding("create-forbidden", path, f"{path} matches never_create; nobody commits it.")
        elif agents is not None and assignee != lead and not matches_any(allowed, path):
            finding(
                "create-not-permitted",
                path,
                f"{path} was added outside {assignee}'s may_create ({', '.join(allowed) or 'none'}).",
            )
    record_patterns = config.records()
    for path in changed:
        if matches_any(record_patterns, path):
            finding("record-changed", path, f"{path} is a record and changed on {branch}; records change on {records}.")
    if "sk8r.toml" in changed:

        def tables(rev: str) -> tuple[Any, Any]:
            try:
                data = tomllib.loads(run_git_bytes(["show", f"{rev}:sk8r.toml"], root).decode("utf-8"))
            except (GitError, UnicodeDecodeError, tomllib.TOMLDecodeError):
                return None, None
            return data.get("agents"), data.get("teammates")

        for name, ours, theirs in zip(
            ("agents", "teammates"), tables(f"refs/heads/{branch}"), tables(revision), strict=True
        ):
            if ours != theirs:
                finding(
                    "record-changed",
                    f"sk8r.toml [{name}]",
                    f"sk8r.toml's [{name}] differs from {records}'s; the registry changes only on {records}.",
                )

    if assignee:
        accepted = {assignee}
        if found:
            accepted |= {found[1].display_name, found[1].trailer_text(found[0])}
        for sha, subject, body in commits:
            if not any(name in value for value in trailers(body) for name in accepted):
                finding("trailer-missing", sha[:7], f"{sha[:7]} {subject!r} has no Co-Authored-By naming {assignee}.")
    if agents is None:
        info.append(
            {
                "code": "permissions-not-configured",
                "subject": "sk8r.toml",
                "message": "no [agents] table: added files are not checked against permissions.",
            }
        )
    return {
        "step_version": STEP_VERSION,
        "action": "check",
        "branch": branch,
        "base": base,
        "records": f"{records}@{revision[:7]}",
        "assignee": assignee,
        "lead": lead,
        "tasks": [{"line": t.line, "task": t.text} for t in claims],
        "commits": len(commits),
        "added": added,
        "findings": findings,
        "info": info,
        "clean": not findings,
    }


def render_check(data: dict[str, Any]) -> str:
    """The check's result as text, without a final newline."""
    role = " (the lead)" if data["assignee"] and data["assignee"] == data["lead"] else ""
    lines = [
        f"Step check: {data['branch']} against {data['base']}, claim read from {data['records']}",
        f"  Assignee: {data['assignee'] or 'none'}{role}",
        f"  Own commits: {data['commits']} (work from {data['base']} and the records branch excluded)",
        f"  Files added: {len(data['added'])}",
    ]
    lines += [f"  {item['code']}: {item['message']}" for item in data["info"]]
    if data["findings"]:
        lines.append("Findings:")
        lines += [f"  {item['code']}: {item['message']}" for item in data["findings"]]
    else:
        lines.append("No findings.")
    return "\n".join(lines)


def command(args: argparse.Namespace) -> int:
    """``sk8r step check``: exit 0 when clean, 1 with findings or when refused."""
    try:
        data = check_step(args.project or Path.cwd(), args.branch, args.base)
    except StepRefused as refusal:
        if args.json:
            refused = {"code": refusal.code, "message": refusal.message, "fix": refusal.fix}
            print(json.dumps({"step_version": STEP_VERSION, "action": "check", "refused": refused}))
        else:
            print(f"sk8r: refused [{refusal.code}]: {refusal.message}\nFix: {refusal.fix}", file=sys.stderr)
        return 1
    print(json.dumps(data, ensure_ascii=False) if args.json else render_check(data))
    return 0 if data["clean"] else 1
