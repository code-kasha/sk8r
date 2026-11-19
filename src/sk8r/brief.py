"""`sk8r brief <task>`: a fixed task brief filled from the records (Step 4.4).

Read-only. The plan and the registry come from the records branch's committed files, as
`sk8r step new` reads them. Every fact is taken from the records; one that cannot be
found is written as ``<to fill: ...>`` and listed as a warning, never invented.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

from sk8r.config import Config, ConfigError
from sk8r.git import GitError
from sk8r.paths import PathError
from sk8r.plan import Plan, Task, parse_plan
from sk8r.status import gather_snapshot

BRIEF_VERSION = 1


class BriefError(ValueError):
    """The task cannot be found in the plan."""


def template() -> str:
    """The packaged brief template."""
    return files("sk8r").joinpath("templates", "brief.md").read_text(encoding="utf-8")


def find_task(plan: Plan, plan_path: str, ref: str) -> Task:
    """Find a task by ``<plan>:<line>``, a line number or a claimed branch."""
    text = ref.strip()
    if ":" in text and text.rsplit(":", 1)[1].isdigit():
        path, number = text.rsplit(":", 1)
        if path.replace("\\", "/").removeprefix("./") != plan_path:
            raise BriefError(f"{path} is not the plan; the plan is {plan_path}")
        text = number
    if text.isdigit():
        line = int(text)
        found = next((t for t in plan.tasks if t.line == line), None)
        if found is None:
            raise BriefError(f"no task at {plan_path}:{line}")
        return found
    claims = [t for t in plan.tasks if t.field("branch") == text]
    open_claims = [t for t in claims if not t.completed]
    if not (open_claims or claims):
        raise BriefError(f"no task in {plan_path} claims branch {text!r}, and it is not a line number")
    return (open_claims or claims)[0]


def brief_facts(
    config: Config, plan_text: str, plan_path: str, records: str, ref: str, base: str | None
) -> dict[str, Any]:
    """Fill the brief's facts for the task ``ref``; pure apart from reading the packaged template."""
    plan = parse_plan(plan_text, config)
    task = find_task(plan, plan_path, ref)
    warnings: list[dict[str, str]] = []

    def missing(code: str, what: str, message: str) -> str:
        warnings.append({"code": code, "message": message})
        return f"<to fill: {what}>"

    def who(identifier: str | None, what: str, code: str, message: str) -> str:
        if not identifier:
            return missing(code, what, message)
        found = config.teammate(identifier)
        return f"{found[1].display_name} ({identifier})" if found else identifier

    agents = config.agents
    assignee = task.assignee
    lead = agents.lead if agents else None
    phase = next((p.title for p in plan.phases if p.line == task.phase_line), None)
    branch = task.field("branch") or missing("no-claim", "branch", "the task carries no `branch` field; claim it first")
    found = config.teammate(assignee) if assignee else None
    title = task.text.replace("**", "").strip()  # the plan's bold step names read plainly in a brief

    if agents is None:
        may_create = missing(
            "no-agents", "may_create", "sk8r.toml has no [agents] table: permissions are not configured"
        )
        never_create = missing("no-agents", "never_create", "no [agents] table")
        checks = missing("no-checks", "checks", "no [agents] checks")
        agreement = missing("no-agents", "agreement", "no [agents] agreement")
    else:
        if assignee and assignee == lead:
            may_create = "anything except never_create (you lead)"
        else:
            patterns = (*(found[1].may_create if found else ()), *task.may_create)
            may_create = ", ".join(dict.fromkeys(patterns)) or "nothing without asking the lead"
        never_create = ", ".join(agents.never_create) or "nothing listed"
        checks = "; ".join(agents.checks) or missing("no-checks", "checks", "[agents] lists no checks")
        agreement = str(agents.agreement)
    if found:
        trailer = found[1].trailer_text(found[0])
        if not found[1].trailer and not found[1].email:
            trailer = trailer.replace("<email>", "<to fill: email>")
            warnings.append({"code": "no-email", "message": f"{assignee} has no email or trailer in [teammates]"})
    elif assignee:
        trailer = missing("unknown-teammate", "trailer", f"{assignee} is not in [teammates]")
    else:
        trailer = "<to fill: trailer>"
    facts = {
        "you": who(assignee, "assignee", "no-assignee", "the task has no `assigned_to` field"),
        "project": config.project.name,
        "title": title,
        "where": f"{plan_path}:{task.line}",
        "phase": phase or missing("no-phase", "phase", "the task is outside the counted phases"),
        "lead": who(lead, "lead", "no-lead", "no lead: [agents] lead is not set"),
        "agreement": agreement,
        "pack": str(config.project.pack),
        "plan": plan_path,
        "records": records,
        "branch": branch,
        "base": base or missing("no-base", "base", "name the base with --from"),
        "scope": " ".join((title, *task.notes)),
        "may_create": may_create,
        "never_create": never_create,
        "records_list": ", ".join((*config.records(), "sk8r.toml [agents] and [teammates]")),
        "checks": checks,
        "trailer": trailer,
    }
    text = re.sub(r"\{(\w+)\}", lambda m: str(facts.get(m[1], m[0])), template())
    seen: set[str] = set()
    unique = [w for w in warnings if not (w["code"] in seen or seen.add(w["code"]))]
    return {
        "brief_version": BRIEF_VERSION,
        "task": {"line": task.line, "title": task.text, "notes": list(task.notes), "completed": task.completed},
        "facts": facts,
        "warnings": unique,
        "text": text,
    }


def command(args: argparse.Namespace) -> int:
    """``sk8r brief``: print the brief, its warnings to standard error."""
    try:
        snapshot = gather_snapshot(args.project or Path.cwd(), committed_only=True)
        source = snapshot.data["source"]
        data = brief_facts(snapshot.config, snapshot.plan_text, source["plan"], source["branch"], args.task, args.base)
    except BriefError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
    except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
        print(f"sk8r: cannot read the recorded plan: {exc}", file=sys.stderr)
        return 1
    data["source"] = source["label"]
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
        return 0
    print(data["text"], end="")
    if data["task"]["completed"]:
        print("sk8r: note: this task is already ticked off.", file=sys.stderr)
    for warning in data["warnings"]:
        print(f"sk8r: warning [{warning['code']}]: {warning['message']}", file=sys.stderr)
    return 0
