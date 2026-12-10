"""`sk8r team`: the teammate registry with each teammate's open work (Step 4.2).

Read-only. Team facts come from the same reading as `sk8r status` (:func:`gather_snapshot`):
on the records branch its working tree, anywhere else the records branch's committed
``sk8r.toml`` and plan, so a step branch cannot change what its builder is allowed (R1).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.config import Config
from sk8r.plan import Plan, parse_plan
from sk8r.status import gather_snapshot, line_ref

TEAM_VERSION = 1
# Plan warnings that concern who works on what; the rest belong to `sk8r status`.
_TEAM_WARNINGS = ("unknown-teammate", "assignee-inactive", "lock-without-assignee", "duplicate-branch")


def team_facts(config: Config, plan: Plan | str) -> dict[str, Any]:
    """Project the registry and the plan (parsed, or one file's text) onto the facts `sk8r team` shows. Pure."""
    plan = parse_plan(plan, config) if isinstance(plan, str) else plan
    several = len(config.project.plans) > 1
    open_tasks = [t for t in plan.tasks if not t.completed and t.top_level and t.phase_line is not None]
    agents = config.agents
    lead = agents.lead if agents else None
    mates = []
    for key, mate in config.teammates.items():
        identifier = mate.identifier(key)
        mine = [t for t in open_tasks if t.assignee == identifier]
        mates.append(
            {
                "identifier": identifier,
                "key": key,
                "display_name": mate.display_name,
                "maker": mate.maker,
                "lead": identifier == lead,
                "active": mate.active,
                "local": mate.local,
                "role": mate.role,
                "strengths": list(mate.strengths),
                "delivery": mate.delivery,
                "may_create": None
                if agents is None
                else "anything except never_create"
                if identifier == lead
                else list(mate.may_create),
                "trailer": "Co-Authored-By: " + mate.trailer_text(key),
                "open_tasks": [
                    {"line": t.line, "task": t.display_title, "branch": t.field("branch")}
                    | ({"file": t.file} if several else {})
                    for t in mine
                ],
            }
        )
    known = {m["identifier"] for m in mates}
    others = sorted({t.assignee for t in open_tasks if t.assignee and t.assignee not in known})
    return {
        "team_version": TEAM_VERSION,
        "configured": bool(config.teammates) or agents is not None,
        "lead": lead,
        "agents": None
        if agents is None
        else {
            "agreement": str(agents.agreement),
            "entry_files": [str(path) for path in agents.entry_files],
            "log": str(agents.log) if agents.log else None,
            "records": list(config.records()),
            "never_create": list(agents.never_create),
            "checks": list(agents.checks),
        },
        "teammates": mates,
        "unknown_assignees": others,
        "unassigned_open_tasks": sum(1 for t in open_tasks if not t.assignee),
        "warnings": [
            {"code": w.code, "line": w.line, "message": w.message} | ({"file": w.file} if several else {})
            for w in plan.warnings
            if w.code in _TEAM_WARNINGS
        ],
    }


def gather_team(project: Path) -> dict[str, Any]:
    """Read the team for the repository containing ``project``; see the module docstring.

    Raises the same errors as :func:`sk8r.status.gather_snapshot`.
    """
    snapshot = gather_snapshot(project)
    data = team_facts(snapshot.config, snapshot.plan or snapshot.plan_text)
    data["source"] = snapshot.data["source"]["label"]
    return data


def render_team(data: dict[str, Any]) -> str:
    """Render the team facts as the text `sk8r team` prints, without a final newline."""
    lines = [f"Source: {data['source']}"] if "source" in data else []
    if not data["configured"]:
        lines += [
            "No team configured.",
            "Add a [teammates.<key>] table per teammate (display_name, maker, model) and an [agents] table",
            "with lead = <identifier> to sk8r.toml; docs/README.md links to the team settings.",
        ]
        return "\n".join(lines)
    agents = data["agents"]
    lines.append(f"Lead: {data['lead'] or 'none ([agents] lead is not set)'}")
    if agents is not None:
        lines.append(f"Agreement: {agents['agreement']}; entry files: {', '.join(agents['entry_files']) or 'none'}")
        lines.append("Records (lead only, on the records branch):")
        lines += [f"  {path}" for path in agents["records"]]
        if agents["never_create"]:
            lines.append("Nobody commits: " + ", ".join(agents["never_create"]))
        if agents["checks"]:
            lines.append("Checks before every commit (sk8r never runs them):")
            lines += [f"  {check}" for check in agents["checks"]]
    else:
        lines.append("No [agents] table: records, permissions and checks are not configured.")
    lines.append("Teammates:")
    for mate in data["teammates"]:
        tags = [
            name
            for name, on in (("lead", mate["lead"]), ("local", mate["local"]), ("inactive", not mate["active"]))
            if on
        ]
        heading = f"  {mate['display_name']} ({mate['identifier']}, {mate['maker']})"
        lines.append(heading + (f" [{', '.join(tags)}]" if tags else ""))
        if mate["role"]:
            lines.append(f"    role: {mate['role']}")
        if mate["strengths"]:
            lines.append("    strengths: " + ", ".join(mate["strengths"]))
        if mate["delivery"]:
            lines.append(f"    delivery: {mate['delivery']}")
        may = mate["may_create"]
        if may is None:
            may = "not configured (no [agents] table)"
        elif not isinstance(may, str):
            may = ", ".join(may) or "nothing without asking the lead"
        lines.append(f"    may create: {may}")
        lines.append(f"    trailer: {mate['trailer']}")
        tasks = mate["open_tasks"]
        task_limit = 5
        lines.append(f"    open tasks: {len(tasks)}")
        lines += [
            f"      {line_ref(t)}: {t['task']}" + (f" (branch {t['branch']})" if t["branch"] else "")
            for t in tasks[:task_limit]
        ]
        if len(tasks) > task_limit:
            lines.append(f"      and {len(tasks) - task_limit} more; see `sk8r status`")
    if data["unknown_assignees"]:
        lines.append("Assignees not in the registry: " + ", ".join(data["unknown_assignees"]))
    if data["unassigned_open_tasks"]:
        lines.append(f"Unassigned open tasks: {data['unassigned_open_tasks']}")
    if data["warnings"]:
        lines.append("Warnings:")
        lines += [f"  {w['code']} {line_ref(w)}: {w['message']}" for w in data["warnings"]]
    return "\n".join(lines)
