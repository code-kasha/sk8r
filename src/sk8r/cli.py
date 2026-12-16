"""The ``sk8r`` command line.

Exit codes: 0 success (including branch skips), 1 operational or configuration
error, 2 usage error, 3 stale output in ``pack --check``.
Results go to standard output; diagnostics go to standard error.
"""

from __future__ import annotations

import argparse
import shlex
import sys
import textwrap
from pathlib import Path
from shutil import get_terminal_size
from typing import TYPE_CHECKING, Any

from sk8r import __version__
from sk8r.config import CONTEXT_TOOLS, Config, ConfigError, load_config
from sk8r.git import GitError, find_root, private_path
from sk8r.records import resolve_records_branch
from sk8r.safewrite import SafeWriteError
from sk8r.trust import TrustError

if TYPE_CHECKING:
    from sk8r.presets import Preset

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_STALE = 3


def _action_help(
    parser: argparse.ArgumentParser,
    selector: str,
    arguments: tuple[argparse.Action, ...],
    pages: dict[str, tuple[str, set[str]]],
) -> None:
    # These actions share one parser so existing calls can put options before or after the action.
    class Help(argparse.Action):
        def __call__(self, parser, namespace, values, option_string=None):
            mode = getattr(namespace, selector, None)
            if mode in pages:
                description, options = pages[mode]
                page_arguments = [
                    action for action in (*arguments, help_action) if options.intersection(action.option_strings)
                ]
                formatter = argparse.HelpFormatter(f"{parser.prog} {mode}")
                formatter.add_usage(None, page_arguments, [])
                formatter.add_text(description)
                formatter.start_section("options")
                formatter.add_arguments(page_arguments)
                formatter.end_section()
                print(formatter.format_help(), end="")
            else:
                parser.print_help()
            parser.exit()

    help_action = parser.add_argument(
        "-h", "--help", action=Help, nargs=0, default=argparse.SUPPRESS, help="show this help message and exit"
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the ``sk8r`` argument parser with every command and its options."""
    parser = argparse.ArgumentParser(
        prog="sk8r",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Run your projects and carry context between AI coding sessions.\n\n"
            "Preview a briefing and plan with sk8r pack init --dry-run\n"
            "Preview app setup and launch checks with sk8r run --dry-run"
        ),
    )
    parser.add_argument("--version", action="version", version=f"sk8r {__version__}")
    parser.add_argument("--defaults", type=Path, help="read user preferences from this file")
    # The flat list argparse would print is hidden; the grouped list in the epilog replaces it.
    commands = parser.add_subparsers(dest="command", metavar="<command>", help=argparse.SUPPRESS)
    summaries: dict[str, str] = {}

    def command(name: str, **kwargs: Any) -> argparse.ArgumentParser:
        summaries[name] = kwargs["help"]
        return commands.add_parser(name, **kwargs)

    defaults = command("defaults", help="manage your user defaults")
    defaults.add_argument("--json", action="store_true")
    da = defaults.add_subparsers(dest="defaults_action")
    da.add_parser("path")
    di = da.add_parser("init")
    di.add_argument("--yes", action="store_true")
    ds = da.add_parser("set")
    ds.add_argument("key")
    ds.add_argument("value")
    du = da.add_parser("unset")
    du.add_argument("key")
    hook = command("hook", help="show manual hook integration")
    hook.add_argument("hook_action", choices=["show"])
    hook.add_argument("--json", action="store_true")
    remind = command("remind", help="optional agent reminder")
    remind.add_argument("adapter", choices=["claude"])
    remind.add_argument("--show-config", action="store_true")
    context = command("context", help="optional chat length warning and local compaction observations")
    context_actions = context.add_subparsers(dest="context_action", metavar="<action>", required=True)
    for action in ("install", "remove"):
        edit = context_actions.add_parser(action, help=f"{action} a project-local chat length hook")
        edit.add_argument("tool", choices=CONTEXT_TOOLS)
        edit.add_argument("--project", type=Path, help="project directory (defaults to the current directory)")
        edit.add_argument("--dry-run", action="store_true", help="show the change without writing")
        edit.add_argument("--yes", action="store_true", help="apply the change without a confirmation prompt")
    observed = context_actions.add_parser("observed", help="summarize recent local automatic compactions")
    observed.add_argument("--tool", choices=CONTEXT_TOOLS, help="report only this tool (defaults to both)")
    observed.add_argument("--json", action="store_true", help="print aggregate observations as JSON")
    from sk8r.budget import days

    cost = command("cost", help="report local chat usage and estimated start cost")
    scope = cost.add_mutually_exclusive_group()
    scope.add_argument("--since", type=days, help="aggregate a period such as 7d")
    scope.add_argument("--chat", help="report a specific recorded chat ID")
    cost.add_argument("cost_action", nargs="?", choices=["clear"], help="delete the local usage measurements")
    guard = command(
        "guard",
        help="prevent accidental AI writes and project removal",
        description="Catch accidental changes to team rules, writes in other projects, and project removal.",
    )
    guard_actions = guard.add_subparsers(dest="guard_action", metavar="<action>", required=True)
    for action, text in (
        ("status", "show guard settings and hook installations"),
        ("check", "no longer needed"),
        ("approve", "no longer needed"),
        ("restore", "restore the saved rules after reviewing the changes"),
        ("forget", "no longer needed"),
    ):
        part = guard_actions.add_parser(action, help=text)
        part.add_argument("--project", type=Path, metavar="PATH", help="project directory (defaults to this one)")
        if action in ("status", "check"):
            part.add_argument("--json", action="store_true", help="print the result as JSON")
        if action == "check":
            part.add_argument("--agent", required=True, metavar="MODEL", help="the teammate identifier or model name")
            part.add_argument("paths", nargs="*", type=Path, metavar="FILE", help="files the agent wants to change")
    for action, text in (
        ("install", "add the hook to a tool's user settings"),
        ("uninstall", "owner only: take the hook out again"),
    ):
        part = guard_actions.add_parser(action, help=text)
        part.add_argument("tool", choices=CONTEXT_TOOLS)
        if action == "install":
            part.add_argument("--dry-run", action="store_true", help="show the change without writing")
            part.add_argument("--yes", action="store_true", help="apply the change without a confirmation prompt")
    allow = guard_actions.add_parser("allow", help="grant a pass for rules or a project in this chat")
    allow.add_argument("target", metavar="rules|FOLDER")
    guide = command("guide", help="print the agent setup guide")
    guide.add_argument("--json", action="store_true", help="print the versioned guide as JSON")

    verify = command("verify", help="start one tab, check HTTP, then stop its process tree")
    verify.add_argument("profile")
    verify.add_argument("variant", nargs="?")
    verify.add_argument("--tab", required=True)
    verify.add_argument("--project", type=Path)
    verify.add_argument("--json", action="store_true")
    setup = command("setup", help="run declared setup after confirmation", usage="%(prog)s PROFILE [options]")
    setup.add_argument("profile", nargs="?", metavar="PROFILE", help="required profile (see sk8r start --list)")
    setup.add_argument("--dry-run", action="store_true")
    setup.add_argument("--yes", action="store_true")
    setup.add_argument("--project", type=Path, metavar="PATH")
    doctor = command("doctor", help="check readiness without changing anything")
    doctor.add_argument("profile", nargs="?")
    doctor.add_argument("variant", nargs="?")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--project", type=Path, metavar="PATH")
    records_help = (
        "Off the records branch, reads use its committed plan, report how many commits the checkout is behind, "
        "and warn if local records differ."
    )
    status = command(
        "status",
        help="read checkout and plan status",
        description="Read checkout and plan status without changing the repository.",
        epilog=records_help,
    )
    status.add_argument("--json", action="store_true", help="print status as JSON")
    status.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    handoff = command("handoff", help="track a project handoff in its workspace")
    handoff_actions = handoff.add_subparsers(dest="handoff_action", required=True)
    track = handoff_actions.add_parser(
        "track",
        help="record a saved HANDOFF.md",
        description="Track a saved HANDOFF.md with a Handoff ID and numbered issues.",
        epilog="Use **Handoff ID:** with a unique ID before the issues. For each ## Issue N: Title, "
        "add Description, Recommended action, Check first, Status and Result as Markdown list fields, "
        "for example - **Status:** open. A result can be left blank until the issue is settled.",
    )
    track.add_argument("project_key", help="the project key in .workspace/workspace.toml")
    track.add_argument("--why", required=True, help="a short reason for the handoff")
    track.add_argument("--project", type=Path, metavar="PATH", help="the workspace folder")
    track.add_argument("--replace", action="store_true", help="replace the record with a different handoff")

    pulse = command("pulse", help="read or update the project's Pulse", epilog=records_help)
    pulse.add_argument("--json", action="store_true", help="print the Pulse as JSON")
    pulse.add_argument("--project", type=Path, metavar="PATH", help="a folder inside the repository")
    pulse_actions = pulse.add_subparsers(dest="pulse_action", metavar="<action>")
    next_pulse = pulse_actions.add_parser("next", help="set the Next line")
    next_pulse.add_argument("text")
    add_one_off = pulse_actions.add_parser("add", help="add a one-off")
    add_one_off.add_argument("text")
    add_one_off.add_argument("--to", metavar="TEAMMATE", help="assign it to a teammate identifier")
    done_one_off = pulse_actions.add_parser("done", help="complete and archive a one-off")
    done_one_off.add_argument("id")
    adopt_pulse = pulse_actions.add_parser("adopt", help="accept a reviewed hand edit")
    for action in (next_pulse, add_one_off, done_one_off, adopt_pulse):
        action.add_argument("--project", type=Path, metavar="PATH", default=argparse.SUPPRESS)
    team = command(
        "team",
        add_help=False,
        help="show the teammate registry and each teammate's open work",
        description="Show the lead, records, permissions and checks from [agents], then each teammate "
        "from [teammates] with its open tasks. Read-only; off the records branch the records branch's "
        "committed sk8r.toml and plan are read, as sk8r status does.",
    )
    team.add_argument(
        "team_action",
        nargs="?",
        choices=["init", "refresh"],
        help="init: add [agents], the agreement block and entry files after one approval; "
        "refresh: regenerate the agreement block on the records branch",
    )
    team_options = (
        team.add_argument("--json", action="store_true", help="print the team (or init's plan) as JSON"),
        team.add_argument("--lead", metavar="IDENTIFIER", help="init: set [agents] lead to this teammate"),
        team.add_argument("--claude-md", action="store_true", help="init: add a CLAUDE.md entry file"),
        team.add_argument("--dry-run", action="store_true", help="init: show the plan; write nothing"),
        team.add_argument("--yes", action="store_true", help="init: carry out the plan without asking"),
        team.add_argument("--check", action="store_true", help="refresh: write nothing; exit 3 when stale"),
        team.add_argument(
            "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
        ),
    )
    _action_help(
        team,
        "team_action",
        team_options,
        {
            "init": (
                "Add the team agreement to AGENTS.md and the entry files after one approval.",
                {"--help", "--lead", "--claude-md", "--dry-run", "--yes", "--json", "--project"},
            ),
            "refresh": (
                (
                    "Refresh the team agreement from sk8r.toml on the records branch. With --check, write nothing and "
                    "exit 3 if the agreement is stale."
                ),
                {"--help", "--check", "--project"},
            ),
        },
    )
    step = command("step", help="start a claimed step on its own branch")
    step_actions = step.add_subparsers(dest="step_action", metavar="<action>", required=True)
    step_new = step_actions.add_parser(
        "new",
        help="check the recorded claim, then create the step branch and switch to it",
        description="Check, in order: the records branch's committed plan, no unfinished Git operation, no "
        "uncommitted changes, an open task claiming BRANCH with one (active) assignee, BRANCH not existing, "
        "and the base. Then show the plan and ask once. sk8r never merges, stashes or writes the claim. "
        "Exit codes: 0 done or dry run; 1 refused, cancelled or failed; 2 usage.",
    )
    step_new.add_argument("branch", help="the step branch a task claims with `branch: <name>`")
    step_new.add_argument("--from", dest="base", required=True, metavar="BASE", help="the branch to start from")
    step_new.add_argument(
        "--create-base", action="store_true", help="create a missing BASE at the records branch's tip first"
    )
    step_new.add_argument("--dry-run", action="store_true", help="show the plan; change nothing")
    step_new.add_argument("--yes", action="store_true", help="carry out the plan without asking")
    step_new.add_argument("--json", action="store_true", help="print the plan or refusal as JSON")
    step_new.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    step_check = step_actions.add_parser(
        "check",
        help="review a step branch's own work against the recorded permissions",
        description="Read-only. Looks only at commits on BRANCH that are in neither BASE nor the records branch, "
        "and reports files added outside may_create (create-not-permitted), files matching never_create "
        "(create-forbidden), records changed off the records branch (record-changed) and commits without the "
        "assignee's Co-Authored-By trailer (trailer-missing). Exit codes: 0 clean; 1 findings or refused; 2 usage.",
    )
    step_check.add_argument("branch", help="the step branch to review")
    step_check.add_argument("--from", dest="base", required=True, metavar="BASE", help="the branch it started from")
    step_check.add_argument("--json", action="store_true", help="print the result as JSON")
    step_check.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    brief = command(
        "brief",
        help="print a task's brief, filled from the records",
        description="Print the fixed task brief for TASK (<plan>:<line>, its code, a line number or a claimed branch), "
        "every fact taken from the records branch's committed plan and sk8r.toml. A missing fact is shown as "
        "<to fill: ...> and warned about on standard error, never invented. For a local model's open task, "
        "record when it was given out in Git's private folder.",
    )
    brief.add_argument("task", help="<plan>:<line>, the task's code (14, P4), a line number, or a branch a task claims")
    brief.add_argument("--from", dest="base", metavar="BASE", help="the branch the step starts from")
    brief.add_argument("--json", action="store_true", help="print the facts and the text as JSON")
    brief.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    check = command(
        "check",
        help="test a local model's result against the checks in its task",
        description="Test the files in the working folder against the check: lines of TASK (<plan>:<line>, its code, a line "
        "number or a claimed branch) in the records branch's committed plan. Checks are for tasks assigned to a "
        "teammate marked local = true. Files are only read and nothing is run. Checks test the form of a result, "
        "not whether its facts are right. Exit codes: 0 every check passed; 1 a check failed or the task cannot be "
        "checked; 2 usage.",
    )
    check.add_argument("task", help="<plan>:<line>, the task's code (14, P4), a line number, or a branch a task claims")
    check.add_argument("--json", action="store_true", help="print the results as JSON")
    check.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    finish = command(
        "finish",
        help="a local model's last command: check its result and report the task as done",
        description="Test the result of TASK (<plan>:<line>, its code, a line number or a claimed branch) and add an entry to the "
        "model's own log in .team/logs/. For open tasks assigned to a teammate marked local = true. Refuses when a "
        "check fails, no result is saved, a question is open or a file of the lead was changed. The plan is not "
        "changed and nothing is committed. Exit codes: 0 reported as done; 1 not finished; 2 usage.",
    )
    finish.add_argument(
        "task", help="<plan>:<line>, the task's code (14, P4), a line number, or a branch a task claims"
    )
    finish.add_argument("text", nargs="+", help="what you did, in one or two sentences")
    finish.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    ask = command(
        "ask",
        help="save a local model's question about its task, then stop",
        description="Save one question about TASK (<plan>:<line>, its code, a line number or a claimed branch) in "
        ".team/questions/. For open tasks assigned to a teammate marked local = true, with one open question per "
        "task. The plan is not changed and nothing is committed. Exit codes: 0 saved; 1 not saved; 2 usage.",
    )
    ask.add_argument("task", help="<plan>:<line>, the task's code (14, P4), a line number, or a branch a task claims")
    ask.add_argument("question", nargs="+", help="everything you need to know, in one question")
    ask.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    answer = command(
        "answer",
        help="answer a local model's question, from a project file or from the owner",
        description="Add the answer to question NUMBER in .team/questions/ and say where it comes from. sk8r checks "
        "that the source is a committed file of the project, not that it says this. An answered question is not "
        "changed again. Nothing is committed. Exit codes: 0 saved; 1 not saved; 2 usage.",
    )
    answer.add_argument("number", type=int, help="the question's number, as sk8r status shows it")
    answer.add_argument("answer", nargs="+", help="the answer")
    answered_by = answer.add_mutually_exclusive_group(required=True)
    answered_by.add_argument(
        "--source", metavar="FILE[:LINE]", help="the committed file in the project that has the fact"
    )
    answered_by.add_argument("--from-owner", action="store_true", help="these are the words of the project's owner")
    answer.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    pack = command(
        "pack",
        add_help=False,
        help="refresh the generated block of the context pack",
        description="Replace the generated block between the two marker lines of the context pack with current facts. "
        "Everything outside the markers is kept byte for byte, nothing is staged, and on any branch other than the "
        "records branch (or a detached HEAD) the command does nothing and exits 0. "
        "The block changes only when the plan's facts change, unless pack.recent_commits is set above 0 "
        "(default 0): the commit list then changes the pack with every commit. "
        "Exit codes: 0 done, current or skipped; 1 error; 2 usage; 3 stale (--check).",
    )
    pack.add_argument("pack_action", nargs="?", choices=["init"])
    pack_mode = pack.add_mutually_exclusive_group()
    pack_options = (
        pack.add_argument("--plan", help="with init: the plan's path when the project has none configured"),
        pack.add_argument("--pack", dest="pack_path", help="with init: the briefing's path when none is configured"),
        pack.add_argument("--claude-md", action="store_true", help="with init: add a CLAUDE.md entry file"),
        pack.add_argument("--no-pulse", action="store_true", help="with init: skip setting up a Pulse"),
        pack.add_argument("--remind", choices=["claude"], help="with init: add the optional Claude Code reminder"),
        pack.add_argument(
            "--general",
            action="store_true",
            help="with init: the light setup for a project that is not code (briefing, plan and log; no run kit)",
        ),
        pack.add_argument(
            "--log", metavar="PATH", help="with init --general: the log's path (default: found, or log.md)"
        ),
        pack.add_argument(
            "--master",
            metavar="NAME",
            action="append",
            help=(
                "with init: the project's one master model, a common identifier or another name"
                " (default: asked in a terminal)"
            ),
        ),
        pack.add_argument(
            "--model",
            metavar="NAME",
            action="append",
            help="with init: another model that works on the project; repeatable",
        ),
        pack.add_argument("--yes", action="store_true"),
        pack.add_argument("--json", action="store_true"),
        pack.add_argument(
            "--hook",
            action="store_true",
            help="with init: install the optional Git hook; otherwise: refresh staged records and check the Pulse",
        ),
        pack_mode.add_argument(
            "--check", action="store_true", help="write nothing; exit 0 when the block is current, 3 when it is stale"
        ),
        pack_mode.add_argument(
            "--dry-run",
            action="store_true",
            help="with init: show the adoption plan; otherwise: show the refreshed block",
        ),
        pack.add_argument(
            "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
        ),
    )
    _action_help(
        pack,
        "pack_action",
        pack_options,
        {
            "init": (
                (
                    "Set up the project briefing, plan and instructions for AI chats after one approval. For a project "
                    "that is not code, use --general to add a dated log too."
                ),
                {
                    "--help",
                    "--plan",
                    "--pack",
                    "--no-pulse",
                    "--claude-md",
                    "--remind",
                    "--general",
                    "--log",
                    "--master",
                    "--model",
                    "--yes",
                    "--json",
                    "--hook",
                    "--dry-run",
                    "--project",
                },
            ),
        },
    )
    checkpoint = command(
        "checkpoint",
        help="verified checkpoints of the project's declared folders, and the backup gate",
        description=(
            "Checkpoints copy the files each [folders.<name>] covers into a dated folder outside the project, "
            "hashing each file as it is read and again after it is written. guard exits 0 only when a reliable "
            "checkpoint covers every declared folder and the live files still match it."
        ),
    )
    checkpoint_actions = checkpoint.add_subparsers(dest="checkpoint_action", metavar="<action>", required=True)
    for action, text in (
        ("save", "copy the declared folders into a new checkpoint, after one approval"),
        ("list", "list this project's checkpoints"),
        ("verify", "check a checkpoint's files against its list (every hash unless --quick)"),
        ("guard", "exit 0 only when every declared folder is backed up and unchanged since"),
        ("switch", "replace the declared folders' files with a checkpoint's, after backing up the current ones"),
    ):
        sub = checkpoint_actions.add_parser(action, help=text, description=text)
        if action == "save":
            sub.add_argument("label", help="a short name: letters, digits, '.', '_' and '-'")
            sub.add_argument("--note", help="what this checkpoint is, for example the build and save slot")
        if action == "switch":
            sub.add_argument("label", help="a label or checkpoint folder name (newest wins)")
            sub.add_argument(
                "--allow-hard-links",
                action="store_true",
                help="replace or remove hard-linked files too; their links are lost and switching back does not rejoin",
            )
        if action in ("save", "switch"):
            sub.add_argument("--dry-run", action="store_true", help="show the plan; copy nothing")
            sub.add_argument("--yes", action="store_true", help="approve without asking (after the person approved)")
        if action == "verify":
            which = sub.add_mutually_exclusive_group(required=True)
            which.add_argument("label", nargs="?", help="a label or checkpoint folder name (newest wins)")
            which.add_argument("--latest", action="store_true", help="the newest checkpoint")
        if action in ("verify", "guard"):
            sub.add_argument("--quick", action="store_true", help="check sizes only, not every hash")
        if action in ("save", "guard", "switch"):
            sub.add_argument("--folder", action="append", metavar="NAME", help="only this folder (repeatable)")
        sub.add_argument("--json", action="store_true")
        sub.add_argument("--project", type=Path, metavar="PATH", help="a folder inside the repository")
    share = command("share", help="prepare a scrubbed local copy of declared project files")
    share.add_argument("--to", type=Path, metavar="DIR", help="a new directory outside the project")
    share.add_argument("--dry-run", action="store_true", help="check files and show the plan without writing")
    share.add_argument("--yes", action="store_true", help="approve the local copy")
    share.add_argument("--json", action="store_true", help="print a JSON result; apply requires --yes")
    share.add_argument("--project", type=Path, metavar="PATH", help="a folder inside the repository")
    config = command("config", help="inspect this repository's sk8r.toml")
    config.set_defaults(config_help=config.format_help)
    actions = config.add_subparsers(dest="config_action", metavar="<action>")
    check = actions.add_parser(
        "check",
        help="validate sk8r.toml without changing or running anything",
        description="Validate sk8r.toml at the repository root without changing or running anything.",
    )
    check.add_argument(
        "--project",
        type=Path,
        metavar="PATH",
        help="a folder inside the repository (default: the current folder)",
    )
    run = command(
        "run",
        help="set up a code project, add T3 buttons and check that the app starts",
        description="Identify the project and show a plan for setup, T3 buttons and start checks. "
        "Review the plan before approving it.",
    )
    run.add_argument("--pack", action="store_true", help="include the briefing, plan and chat instructions")
    run.add_argument("--master", metavar="NAME", action="append", help="with --pack: the project's one master model")
    run.add_argument("--model", metavar="NAME", action="append", help="with --pack: another model (repeatable)")
    run.add_argument("profile", nargs="?", help=argparse.SUPPRESS)
    run.add_argument("variant", nargs="?", help=argparse.SUPPRESS)
    preset_help = "preset name or number (see: sk8r presets list)"
    run.add_argument("--preset", metavar="NAME|NUMBER", help=preset_help)
    run.add_argument("--set", dest="values", action="append", default=[], type=_pair)
    run.add_argument("--t3", choices=("auto", "file", "settings", "tool", "both", "off"))
    for flag in ("--no-setup", "--no-env", "--no-verify"):
        run.add_argument(flag, action="store_true")
    run.add_argument("--yes", action="store_true")
    run.add_argument("--json", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--project", type=Path)
    start = command(
        "start",
        help="list profiles or launch a plan",
        description="List repository profiles, inspect a dry run, or launch commands.",
    )
    start.add_argument("profile", nargs="?", help="profile to launch (default: list profiles)")
    start.add_argument("variant", nargs="?", help="optional variant of the selected profile")
    start.add_argument(
        "--list", action="store_true", dest="list_profiles", help="list profiles and variants with descriptions"
    )
    start.add_argument("--tab")
    start.add_argument("--here", action="store_true")
    start.add_argument("--no-check", action="store_true", help="skip readiness checks")
    start.add_argument("--dry-run", action="store_true", help="validate and print a plan without starting commands")
    start.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    start.add_argument(
        "--launcher",
        choices=("auto", "wt", "tmux", "terminal", "print"),
        default=None,
        help="terminal adapter (default: auto)",
    )
    project_help = "a folder inside the repository (default: the current folder)"
    set_help = "set a preset parameter, e.g. --set port=8001 (repeatable)"
    rename_help = "add a preset profile under another name, e.g. --rename dev=web (repeatable)"

    presets = command(
        "presets", help="browse the profile presets shipped with sk8r and the project's own (.sk8r/presets)"
    )
    presets.set_defaults(presets_help=presets.format_help)
    preset_actions = presets.add_subparsers(dest="presets_action", metavar="<action>")
    preset_actions.add_parser(
        "list",
        help="list presets with their descriptions, tags and parameters",
        description="List the presets shipped with sk8r.",
    )
    show = preset_actions.add_parser(
        "show",
        help="print the profiles a preset would add",
        description="Print the exact TOML profiles a preset would add. Nothing is written.",
    )
    show.add_argument("name", metavar="NAME|NUMBER", help=preset_help)
    show.add_argument(
        "--set", dest="values", action="append", default=[], type=_pair, metavar="KEY=VALUE", help=set_help
    )
    show.add_argument(
        "--rename", dest="renames", action="append", default=[], type=_pair, metavar="OLD=NEW", help=rename_help
    )
    detect = preset_actions.add_parser(
        "detect",
        help="suggest presets from files in this repository",
        description="Suggest presets whose detect paths exist in the repository. Read-only.",
    )
    detect.add_argument("--project", type=Path, metavar="PATH", help=project_help)

    init = command(
        "init",
        help="add a preset's profiles to sk8r.toml",
        description="Add a preset's run profiles to this repository's sk8r.toml, creating the file when there is none. Existing text is never rewritten.",
    )
    init.add_argument("--preset", required=True, metavar="NAME|NUMBER", help=preset_help)
    init.add_argument(
        "--set", dest="values", action="append", default=[], type=_pair, metavar="KEY=VALUE", help=set_help
    )
    init.add_argument(
        "--rename", dest="renames", action="append", default=[], type=_pair, metavar="OLD=NEW", help=rename_help
    )
    init.add_argument("--replace", metavar="PROFILE")
    init.add_argument("--yes", action="store_true")
    init.add_argument("--dry-run", action="store_true", help="print the target and the exact text without writing")
    init.add_argument("--project", type=Path, metavar="PATH", help=project_help)

    run.add_argument("--t3-defaults", action="store_true", help="also write your T3 project defaults (model, threads)")
    run.add_argument("--t3-defaults-override", action="store_true")
    run.add_argument("--t3-project")
    run.add_argument("--t3-settings", type=Path)
    trust_parser = command(
        "trust",
        help="show or approve the commands a project may run",
        description="Show the commands sk8r.toml can make sk8r run, and approve or revoke them on this machine.",
    )
    trust_parser.add_argument("--project", type=Path, metavar="PATH")
    trust_choice = trust_parser.add_mutually_exclusive_group()
    trust_choice.add_argument("--yes", action="store_true", help="approve the current commands")
    trust_choice.add_argument("--revoke", action="store_true", help="remove this project's approval")
    trust_parser.add_argument("--json", action="store_true")
    t3_parser = command("t3", help="sk8r's buttons in T3's settings")
    t3_actions = t3_parser.add_subparsers(dest="t3_action", required=True)
    clean = t3_actions.add_parser(
        "clean",
        help="remove sk8r buttons left in T3's settings and old sk8r backups, after asking",
        description=(
            "Remove sk8r's buttons from T3 projects whose repository is gone or whose id was replaced, "
            "and old sk8r backups beside T3's settings. Nothing else in T3's settings is touched."
        ),
    )
    clean.add_argument("--project", action="append", default=[], metavar="ID", help="also clean this T3 project")
    clean.add_argument("--t3-settings", type=Path, metavar="PATH")
    clean.add_argument("--dry-run", action="store_true")
    clean.add_argument("--yes", action="store_true")
    clean.add_argument("--json", action="store_true")
    undo_parser = command("undo", help="reverse journaled project changes")
    undo_parser.add_argument("--project", type=Path)
    undo_parser.add_argument("--t3-settings", type=Path)
    undo_parser.add_argument("--dry-run", action="store_true")
    undo_parser.add_argument("--yes", action="store_true")

    shortcut = command(
        "shortcut",
        help="print an opt-in start shell function",
        description="Print a start function to add to your shell profile.",
    )
    shortcut.add_argument("shell", choices=("powershell", "bash", "zsh"), help="shell whose start function to print")
    parser.usage = "sk8r [-h] [--version] [--defaults DEFAULTS] <command> ..."
    parser.epilog = _grouped_commands(summaries)
    return parser


COMMAND_GROUPS: dict[str, tuple[str, ...]] = {
    "Handoff": ("pack", "status", "handoff", "pulse", "checkpoint", "share", "remind", "context", "cost", "hook"),
    "Team": ("team", "guard", "step", "brief", "check", "finish", "ask", "answer"),
    "App setup and run": (
        "run",
        "init",
        "presets",
        "start",
        "setup",
        "verify",
        "doctor",
        "trust",
        "t3",
        "shortcut",
    ),
    "Utilities": ("guide", "defaults", "config", "undo"),
}


def _grouped_commands(summaries: dict[str, str]) -> str:
    """The commands under their headings, each with its one-line help; ``sk8r <command> -h`` gives the rest."""
    width = max(len(name) for name in summaries) + 4
    lines: list[str] = []
    for heading, names in COMMAND_GROUPS.items():
        lines.append(f"{heading}:")
        for name in names:
            lines.extend(
                textwrap.wrap(
                    summaries[name],
                    width=79,
                    initial_indent=f"  {name}".ljust(width),
                    subsequent_indent=" " * width,
                )
            )
        lines.append("")
    lines.append("Run sk8r <command> -h for a command's options.")
    return "\n".join(lines)


def _pair(text: str) -> tuple[str, str]:
    key, separator, value = text.partition("=")
    if not separator or not key:
        raise argparse.ArgumentTypeError(f"expected KEY=VALUE, got {text!r}")
    return key, value


def _pairs(parser: argparse.ArgumentParser, option: str, pairs: list[tuple[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in pairs:
        if key in result:
            parser.error(f"{option} {key} is given more than once")
        result[key] = value
    return result


def _start_replacement(args: argparse.Namespace) -> str:
    """Show the replacement for a legacy positional `run` invocation."""
    command = ["sk8r"]
    if args.defaults is not None:
        command.append(f"--defaults={args.defaults}")
    command.extend(("start", args.profile))
    if args.variant is not None:
        command.append(args.variant)
    if args.dry_run:
        command.append("--dry-run")
    if args.project is not None:
        command.append(f"--project={args.project}")
    if sys.platform == "win32":
        from sk8r.launchers import ps_quote

        return " ".join(arg if shlex.quote(arg) == arg else ps_quote(arg) for arg in command)
    return shlex.join(command)


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return its exit code; see the module docstring for the codes.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.
    """
    argv = sys.argv[1:] if argv is None else argv
    if argv[:2] == ["cost", "hook"]:
        from sk8r.budget_hook import command

        return command(argv[2:])
    if argv[:2] == ["context", "hook"]:
        from sk8r.context_hook import command

        return command(argv[2:])

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")

    if not argv or argv == ["--version"]:
        from sk8r.banner import show

        if show(__version__) and argv:
            return EXIT_OK

    parser = build_parser()
    args = parser.parse_args(argv)
    from sk8r import defaults

    token = defaults.OVERRIDE.set(args.defaults)
    try:
        return dispatch(args, parser)
    except (defaults.DefaultsError, SafeWriteError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        defaults.OVERRIDE.reset(token)


def dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Dispatch with the defaults path scoped to this invocation."""
    if args.command == "defaults":
        from sk8r.defaults import command
        from sk8r.safewrite import SafeWriteError

        try:
            return command(args)
        except (ValueError, OSError, SafeWriteError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command is None:
        parser.print_help(sys.stderr)
        return EXIT_USAGE
    if args.command == "cost":
        from sk8r.budget import command

        if args.cost_action == "clear" and (args.since is not None or args.chat is not None):
            parser.error("cost clear does not take --since or --chat")
        return command(args)
    if args.command == "context":
        from sk8r.context_install import command

        return command(args)
    if args.command == "guard":
        from sk8r.guard_command import command

        return command(args)
    if args.command == "undo":
        from sk8r.journal import undo
        from sk8r.safewrite import SafeWriteError

        try:
            return undo(
                find_root(args.project or Path.cwd()), dry_run=args.dry_run, yes=args.yes, t3_settings=args.t3_settings
            )
        except (GitError, OSError, ValueError, SafeWriteError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "guide":
        import json

        from sk8r.guide import load_guide

        try:
            data = load_guide()
        except (OSError, ValueError) as exc:
            print(f"sk8r: cannot read the guide: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(data, ensure_ascii=False) if args.json else data["text"], end="\n" if args.json else "")
        return EXIT_OK
    if args.command == "status":
        import json

        from sk8r.overview import render_overview, workspace_status
        from sk8r.paths import PathError
        from sk8r.status import gather_status, render_status

        try:
            start = args.project or Path.cwd()
            if (overview := workspace_status(start)) is not None:
                print(json.dumps(overview, ensure_ascii=False) if args.json else render_overview(overview))
                return EXIT_OK
            data = gather_status(start)
            from sk8r.checkpoint import status_protection

            protection = status_protection(start)
            if protection is not None:
                data["protection"] = protection
            from sk8r.pulse import wants_emoji

            emoji = sys.stdout.isatty() and wants_emoji()
            print(json.dumps(data, ensure_ascii=False) if args.json else render_status(data, emoji=emoji))
            return EXIT_OK
        except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "handoff":
        from sk8r.handoff_tracking import track

        try:
            changed = track(
                args.project or Path.cwd(),
                args.project_key,
                args.why,
                explicit=args.project is not None,
                replace=args.replace,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
        print("Handoff tracked." if changed else "Handoff already tracked.")
        return EXIT_OK
    if args.command == "pulse":
        if args.pulse_action and args.json:
            parser.error("--json applies to reading the Pulse")
        return pulse_command(args)
    if args.command == "step":
        if args.step_action == "check":
            from sk8r.stepcheck import command as check_command

            return check_command(args)
        from sk8r.step import command as step_command

        return step_command(args)
    if args.command == "brief":
        from sk8r.brief import command as brief_command

        return brief_command(args)
    if args.command == "check":
        from sk8r.taskcheck import command as task_check

        return task_check(args)
    if args.command == "finish":
        from sk8r.finish import command as finish_task

        return finish_task(args)
    if args.command in ("ask", "answer"):
        from sk8r.questions import answer_command, ask_command

        return ask_command(args) if args.command == "ask" else answer_command(args)
    if args.command == "team" and args.team_action != "init" and args.claude_md:
        parser.error("--claude-md applies only to sk8r team init")
    if args.command == "team" and args.team_action is None and (args.lead or args.dry_run or args.yes or args.check):
        parser.error("--lead, --dry-run, --yes and --check belong to sk8r team init or sk8r team refresh")
    if args.command == "team" and args.team_action == "init":
        if args.check:
            parser.error("--check belongs to sk8r team refresh")
        from sk8r.agreement import init_command as team_init

        return team_init(args)
    if args.command == "team" and args.team_action == "refresh":
        if args.lead or args.dry_run or args.yes or args.json:
            parser.error("sk8r team refresh takes only --check and --project")
        from sk8r.agreement import refresh_command

        return refresh_command(args)
    if args.command == "team":
        import json

        from sk8r.paths import PathError
        from sk8r.team import gather_team, render_team

        try:
            data = gather_team(args.project or Path.cwd())
            print(json.dumps(data, ensure_ascii=False) if args.json else render_team(data))
            return EXIT_OK
        except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "hook":
        import json

        from sk8r.hooks import hook_info

        info = hook_info()
        print(json.dumps(info) if args.json else str(info["wrapper"]) + "\n" + str(info["instructions"]))
        return 0
    if args.command == "remind":
        from sk8r.hooks import remind_claude, template

        if args.show_config:
            print("Merge this snippet into .claude/settings.json; preserve existing settings and hooks.")
            print(template("claude-settings.json"))
        else:
            remind_claude()
        return 0
    if args.command == "pack" and args.pack_action != "init" and args.claude_md:
        parser.error("--claude-md applies only to sk8r pack init")
    if args.command == "pack" and args.pack_action != "init" and args.no_pulse:
        parser.error("--no-pulse applies only to sk8r pack init")
    if args.command == "pack" and args.pack_action != "init" and args.hook and (args.check or args.dry_run):
        parser.error("--hook cannot be combined with --check or --dry-run for refresh")
    if args.command == "pack" and args.hook and args.pack_action != "init":
        from sk8r.hooks import refresh_hook

        return refresh_hook(args.project or Path.cwd())
    if args.command == "pack":
        from sk8r.pack import PackError
        from sk8r.paths import PathError
        from sk8r.safewrite import SafeWriteError

        try:
            if args.pack_action != "init" and (
                args.general or args.log or args.master is not None or args.model is not None
            ):
                print("sk8r: --general, --log, --master and --model apply only to sk8r pack init", file=sys.stderr)
                return EXIT_USAGE
            if args.pack_action == "init":
                from sk8r.packinit import command

                return command(args)
            return pack_command(args)
        except ConfigError as exc:
            print(f"sk8r: {exc.describe()}", file=sys.stderr)
        except (GitError, PackError, SafeWriteError, PathError, OSError, ValueError, TypeError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.command == "share":
        from sk8r.share import command as share_command

        return share_command(args)
    if args.command == "checkpoint":
        from sk8r.checkpoint import CheckpointError
        from sk8r.checkpoint import command as checkpoint_command
        from sk8r.defaults import DefaultsError

        try:
            return checkpoint_command(args)
        except ConfigError as exc:
            print(f"sk8r: {exc.describe()}", file=sys.stderr)
        except (GitError, CheckpointError, DefaultsError, OSError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.command == "shortcut":
        from sk8r.shortcuts import shortcut

        print(shortcut(args.shell))
        return EXIT_OK
    if args.command == "doctor":
        import json

        from sk8r.doctor import diagnose
        from sk8r.start import PlanError

        try:
            report = diagnose(args.project or Path.cwd(), args.profile, args.variant)
            print(json.dumps(report.data()) if args.json else report.describe(summary=True))
            return EXIT_OK if report.ready else EXIT_ERROR
        except PlanError as exc:
            parser.error(str(exc))
        except (OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "setup":
        from sk8r.paths import PathError
        from sk8r.setup import check_setup_paths, setup_profile
        from sk8r.start import PlanError

        if args.profile is None:
            print(
                "sk8r: setup requires a profile. Run `sk8r start --list`, then `sk8r setup PROFILE`.", file=sys.stderr
            )
            return EXIT_USAGE
        try:
            config = load_config(find_root(args.project or Path.cwd()))
            from sk8r import trust

            # --yes confirms the setup (the T3 setup button passes it); it never approves commands
            # the user has not seen, so new or changed commands still need `sk8r trust`.
            if not args.dry_run:
                check_setup_paths(config, args.profile)
                if not trust.ensure(config, how="sk8r setup"):
                    return EXIT_ERROR
            result = setup_profile(config, args.profile, dry_run=args.dry_run, yes=args.yes)
            if result == EXIT_OK and not args.dry_run and config.measure_budget:
                print(
                    'Install the guard hooks to enable local cost measurement. Set [budget] measure = "off" to opt out.'
                )
            return result
        except (GitError, ConfigError, PlanError, PathError, OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "verify":
        from sk8r.setup_records import check_record_paths
        from sk8r.verify import display, verify_tab

        try:
            from sk8r import trust

            config = load_config(find_root(args.project or Path.cwd()))
            private_path(config.source.parent, "verify")
            check_record_paths(config, args.profile)
            if not trust.ensure(config, how="sk8r verify"):
                return 1
            result = verify_tab(config, args.profile, args.variant, args.tab)
            display(result, json_mode=args.json)
            return 0 if result["launched"] and result["port_free"] else 1
        except (ValueError, OSError, ConfigError, GitError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return 1
    if args.command == "trust":
        return trust_command(args)
    if args.command == "t3":
        from sk8r import t3state
        from sk8r.safewrite import SafeWriteError
        from sk8r.t3settings import settings_path

        try:
            return t3state.clean(
                settings_path(args.t3_settings), args.project, dry_run=args.dry_run, yes=args.yes, as_json=args.json
            )
        except (OSError, ValueError, SafeWriteError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "run":
        if not args.pack and (args.master or args.model):
            print("sk8r: --master and --model require sk8r run --pack", file=sys.stderr)
            return EXIT_USAGE
        if args.profile:
            print(f"sk8r: launching moved to {_start_replacement(args)}", file=sys.stderr)
            return EXIT_USAGE
        from sk8r.init import InitError
        from sk8r.paths import PathError
        from sk8r.run import run_project
        from sk8r.safewrite import SafeWriteError

        try:
            return run_project(args, _pairs(parser, "--set", args.values))
        except (GitError, ConfigError, InitError, PathError, SafeWriteError, OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            if args.json:
                import json

                print(
                    json.dumps(
                        {
                            "run_version": 1,
                            "identified": None,
                            "doctor": None,
                            "scripts": [],
                            "t3_mode": args.t3 or "auto",
                            "t3_file": None,
                            "t3_settings": {
                                "path": str(args.t3_settings) if args.t3_settings else None,
                                "project": args.t3_project,
                                "status": "skipped",
                                "backup": None,
                            },
                            "t3_reload_needed": False,
                            "ready": False,
                            "error": str(exc),
                        }
                    )
                )
            return EXIT_ERROR
    if args.command == "start":
        from sk8r.launchers import LauncherError, launch
        from sk8r.paths import PathError
        from sk8r.start import PlanError, build_plan, describe_plan, describe_profiles

        if args.here and not args.tab:
            parser.error("--here requires --tab")
        if args.tab and not args.profile:
            parser.error("--tab requires a profile")
        if args.list_profiles and args.profile:
            parser.error("--list cannot be combined with a profile")
        if args.dry_run and not args.profile:
            parser.error("--dry-run requires a profile")
        try:
            config = load_config(find_root(args.project or Path.cwd()))
            if args.profile is None:
                print(describe_profiles(config))
                return EXIT_OK
            from sk8r.doctor import Report

            plan = build_plan(config, args.profile, args.variant)
            from sk8r.start import run_here, select_tab

            selected_tab = select_tab(plan, args.tab) if args.tab else None
            if selected_tab is not None:
                from dataclasses import replace

                plan = replace(plan, tabs=(selected_tab,))
            if not args.no_check:
                from sk8r.start import start_findings

                report = Report(tuple(start_findings(config, plan)))
                if not report.ready:
                    print(report.describe(), file=sys.stderr)
                    if args.dry_run:
                        print(describe_plan(plan, config.source.parent))
                    return EXIT_ERROR
                if args.dry_run:
                    print(report.describe())
            from sk8r.paths import resolve_inside

            for tab in plan.tabs:
                resolve_inside(config.source.parent, tab.relative_dir)
            print(describe_plan(plan, config.source.parent))
            from sk8r import trust

            if args.dry_run:
                state = trust.status(config).state
                if state != "trusted":
                    print(f"trust: {state}; sk8r start shows these commands and asks before running them.")
            else:
                if not trust.ensure(config, how="sk8r start"):
                    return EXIT_ERROR
                if selected_tab is not None and args.here:
                    return run_here(config, selected_tab)
                from sk8r.defaults import load

                print(launch(plan, config.project.name, args.launcher or load().get("run.launcher", "auto")))
            return EXIT_OK
        except (GitError, ConfigError, PlanError, PathError, LauncherError, OSError, TrustError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command in ("presets", "init"):
        if args.command == "presets" and args.presets_action is None:
            print(args.presets_help(), file=sys.stderr, end="")
            return EXIT_USAGE
        from sk8r.init import InitError

        try:
            return presets_command(args, parser) if args.command == "presets" else init_command(args, parser)
        except ConfigError as exc:  # includes PresetError
            print(f"sk8r: {exc.describe()}", file=sys.stderr)
        except (GitError, InitError, OSError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.command == "config":
        if args.config_action is None:
            print(args.config_help(), file=sys.stderr, end="")
            return EXIT_USAGE
        return config_check(args.project)
    parser.error(f"unknown command {args.command!r}")  # pragma: no cover - argparse rejects first
    return EXIT_USAGE  # pragma: no cover


def _render_presets_list(presets: list[Preset], columns: int) -> str:
    """Lay out the preset index with aligned names and hanging labels."""
    name_width = max(16, max((len(preset.name) for preset in presets), default=0) + 2)
    number_width = max(2, len(str(len(presets))))
    indent = " " * (number_width + 2 + name_width)
    values_indent = indent + " " * 12
    width = max(columns, len(values_indent) + 24)

    def wrapped(value: str, first: str, continuation: str) -> list[str]:
        return textwrap.wrap(
            value, width=width, initial_indent=first, subsequent_indent=continuation, break_on_hyphens=False
        )

    blocks = []
    for number, preset in enumerate(presets, 1):
        heading = f"{number:>{number_width}}. {preset.name:<{name_width}}"
        lines = wrapped(preset.description, heading, indent) or [heading.rstrip()]
        if preset.origin == "project":
            lines.extend(wrapped(f"(project preset, {preset.path})", indent, indent))
        if preset.tags:
            lines.extend(wrapped(", ".join(preset.tags), indent + f"{'tags':<12}", values_indent))
        plain = "  ".join(param.summary() for param in preset.params.values() if not param.choices)
        choices = [
            f"{param.name}={param.default} ({' | '.join(param.choices)})"
            for param in preset.params.values()
            if param.choices
        ]
        for index, value in enumerate(filter(None, [plain, *choices])):
            first = values_indent if index else indent + f"{'parameters':<12}"
            lines.extend(wrapped(value, first, values_indent))
        blocks.append("\n".join(lines))
    blocks.append(
        "Show one:  sk8r presets show <name or number>\nAdd one:   sk8r init --preset <name or number> --dry-run"
    )
    return "\n\n".join(blocks)


def presets_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle ``sk8r presets list|show|detect``; all three are read-only."""
    from sk8r import presets
    from sk8r.tomlwriter import dump_profiles

    try:
        here = find_root(Path.cwd())
    except GitError:
        here = None
    if args.presets_action == "list":
        columns = get_terminal_size(fallback=(80, 24)).columns
        print(_render_presets_list(presets.load_presets(here), columns))
        return EXIT_OK
    if args.presets_action == "show":
        root = find_root(Path.cwd())
        preset = presets.select_preset(args.name, root)
        if args.name != preset.name:
            print(f"# Preset: {preset.name}")
        overrides = _pairs(parser, "--set", args.values)
        choices = preset.identify(root, overrides)
        print(preset.preview(root, overrides))
        run = preset.render(
            {k: v["value"] for k, v in choices.items()}, _pairs(parser, "--rename", args.renames), root=here
        )
        print(dump_profiles(run), end="")
        return EXIT_OK

    root = find_root(args.project or Path.cwd())
    matches = presets.detect(root, presets.load_presets(root))
    if not matches:
        print(f"No preset matches the files in {root}.")
        print("Presets look in their default folders; see: sk8r presets list")
        return EXIT_OK
    print(f"Presets matching {root}:")
    for match in matches:
        total = len(match.found) + len(match.missing)
        status = "match" if match.full else f"partial ({len(match.found)} of {total})"
        print(f"  {match.preset.name}: {status}; {match.preset.description}")
        print(f"    found: {', '.join(match.found)}")
        if match.missing:
            print(f"    missing: {', '.join(match.missing)}")
    print("Nothing was written. Preview one: sk8r init --preset <name> --dry-run")
    return EXIT_OK


def trust_command(args: argparse.Namespace) -> int:
    """Show, approve or revoke this machine's approval of a project's commands."""
    import json

    from sk8r import trust

    try:
        root = find_root(args.project or Path.cwd())
        if args.revoke:
            removed = trust.revoke(root)
            if args.json:
                print(json.dumps({"trust_version": trust.TRUST_VERSION, "revoked": removed}))
            else:
                print("Approval removed." if removed else "Nothing to revoke: this project was not approved.")
            return EXIT_OK
        config = load_config(root)
        current = trust.status(config)
        if args.yes and not current.trusted:
            trust.record(config, "sk8r trust --yes")
            approved = trust.status(config)
            if args.json:
                print(json.dumps(approved.data()))
            else:
                print(trust.describe(current, config))
                count = len(approved.lines)
                print(f"Approved {count} line{'' if count == 1 else 's'} for {approved.name}.")
            return EXIT_OK
        if args.json:
            print(json.dumps(current.data()))
        else:
            print(trust.describe(current, config))
            if not current.trusted:
                print("Approve with `sk8r trust --yes`; sk8r start, setup and verify also ask before running.")
        return EXIT_OK
    except (GitError, ConfigError, OSError, TrustError) as exc:
        print(f"sk8r: {exc.describe() if isinstance(exc, ConfigError) else exc}", file=sys.stderr)
        return EXIT_ERROR


def init_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle ``sk8r init --preset``: plan the addition, then print it (``--dry-run``) or write it."""
    from sk8r.init import plan_init, write_plan
    from sk8r.presets import select_preset

    values = _pairs(parser, "--set", args.values)
    renames = _pairs(parser, "--rename", args.renames)
    root = find_root(args.project or Path.cwd())
    preset = select_preset(args.preset, root)
    if args.preset != preset.name:
        print(f"# Preset: {preset.name}")
    if args.replace:
        from sk8r.init import plan_replace

        plan = plan_replace(root, preset, values, renames, args.replace)
        print(preset.preview(root, values))
        print(plan.addition)
        if (
            not args.dry_run
            and not args.yes
            and (not sys.stdin.isatty() or input("Replace this profile? [y/N] ").strip().lower() not in ("y", "yes"))
        ):
            print("sk8r: confirmation required; review the diff and use --yes.", file=sys.stderr)
            return EXIT_ERROR
    else:
        plan = plan_init(root, preset, values, renames)
        print(preset.preview(root, values))
    names = ", ".join(plan.profiles)
    noun = "profile" if len(plan.profiles) == 1 else "profiles"
    if args.dry_run:
        if args.replace:
            print("Dry run: nothing written.")
            return EXIT_OK
        action = "would be created with this text" if plan.creating else "would have this text appended"
        print(f"{plan.target} {action}:")
        print("-" * 60)
        print(plan.addition, end="")
        print("-" * 60)
        print("Dry run: nothing written.")
        return EXIT_OK
    old_config = load_config(root) if not plan.creating else None
    write_plan(plan)
    from sk8r import trust

    try:
        if not trust.after_sk8r_write(old_config, load_config(root), "sk8r init"):
            print("Existing commands in sk8r.toml are not approved on this machine; see `sk8r trust`.")
    except trust.TrustError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
    verb = "Created" if plan.creating else "Updated"
    print(f"{verb} {plan.target}: added {noun} {names} from preset {preset.name}.")
    if args.replace:
        print("Run sk8r run to refresh the T3 buttons.")
    for name in plan.profiles:
        print(f"Check it: sk8r start {name} --dry-run")
    return EXIT_OK


def pulse_command(args: argparse.Namespace) -> int:
    """Read the Pulse or apply one of its explicit edits."""
    import json

    from sk8r.pulse import display, judge, write
    from sk8r.status import check_records_checkout, gather_snapshot, source_line

    project = args.project or Path.cwd()
    try:
        if args.pulse_action:
            value = getattr(args, "text", getattr(args, "id", ""))
            print(write(project, args.pulse_action, value, getattr(args, "to", None)))
        else:
            snapshot = gather_snapshot(project)
            check_records_checkout(snapshot)
            source = snapshot.data["source"]
            found = judge(snapshot.root, snapshot.config, snapshot.joined(), snapshot.plan_text, source["branch"])
            text, facts = display(found) if found is not None else ("This project has no Pulse.", None)
            if "behind" in source:
                warnings = [
                    warning
                    for warning in snapshot.data["warnings"]
                    if warning["code"] in ("records-differ", "config-disagreement")
                ]
                if args.json and facts is not None:
                    facts.update(source=source, warnings=warnings)
                else:
                    output = sys.stderr if args.json else sys.stdout
                    print(source_line(source), file=output)
                    for warning in warnings:
                        print(f"Warning: {warning['message']}", file=output)
            print(json.dumps(facts, ensure_ascii=False) if args.json else text)
        return EXIT_OK
    except (GitError, ConfigError, SafeWriteError, OSError, ValueError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return EXIT_ERROR


def pack_command(args: argparse.Namespace) -> int:
    """Handle ``sk8r pack``: plan the refresh, then check, preview or write it.

    Returns:
        0 when written, already current or skipped off the records branch; 3 when ``--check`` finds it stale.
    """
    from sk8r.pack import PackSkip, plan_pack, write_pack

    if not args.check and not args.dry_run:
        from sk8r.pulse import revive

        if message := revive(args.project or Path.cwd()):
            print(message)
    plan = plan_pack(args.project or Path.cwd())
    if isinstance(plan, PackSkip):
        checked = " Nothing was checked: exit 0 here does not mean the pack is current." if args.check else ""
        print(f"sk8r pack: {plan.reason} Nothing written.{checked}")
        return EXIT_OK
    size = f"{plan.size} bytes, limit {plan.limit}"

    def warn_if_large(verb: str) -> None:
        if plan.size > plan.limit:
            print(
                f"sk8r: warning: {plan.label} {verb} {plan.size} bytes, over the limit of {plan.limit} (pack.max_bytes). "
                "Nothing is truncated; trim the handwritten text or the plan.",
                file=sys.stderr,
            )

    if not plan.changed:
        print(f"{plan.label} is already current ({size}). Nothing written.")
        warn_if_large("is")
        return EXIT_OK
    if args.check:
        print(f"sk8r: {plan.label} is stale; run `sk8r pack` to refresh it. Nothing written.", file=sys.stderr)
        return EXIT_STALE
    if args.dry_run:
        print(f"{plan.label} would get this block between its markers ({size}):")
        print("-" * 60)
        print(plan.block, end="")
        print("-" * 60)
        print("Dry run: nothing written.")
        warn_if_large("would be")
        return EXIT_OK
    write_pack(plan)
    print(f"Updated {plan.label}: generated block refreshed ({size}). Not staged.")
    warn_if_large("is")
    return EXIT_OK


def config_check(project: Path | None) -> int:
    """Handle ``sk8r config check``: validate ``sk8r.toml`` and print a summary, or the problems."""
    start = project if project is not None else Path.cwd()
    try:
        root = find_root(start)
        config = load_config(root)
    except (GitError, ConfigError) as exc:
        message = exc.describe() if isinstance(exc, ConfigError) else str(exc)
        print(f"sk8r: {message}", file=sys.stderr)
        return EXIT_ERROR
    try:
        description = describe_config(config)
    except (ValueError, GitError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(description)
    return EXIT_OK


def describe_config(config: Config) -> str:
    """Summarize valid settings: the project, the context pack and each run profile."""
    project = config.project
    lines = [
        f"{config.source} is valid (schema {config.schema_version})",
        f"t3 register: {config.t3_register}",
        f"project: {project.name} (records branch: {resolve_records_branch(config.source.parent, project)}{' (inferred)' if not project.records_branch_explicit else ''})",
        *([f"kind: general (no run kit; log: {project.log or 'none'})"] if project.kind == "general" else []),
        f"context pack: {project.pack} (plan: {project.plan}, limit: {config.pack.max_bytes} bytes)",
    ]
    if not config.run:
        lines.append("run profiles: none")
        return "\n".join(lines)
    lines.append(f"run profiles: {len(config.run)}")
    for profile in config.run.values():
        heading = f"  {profile.name}"
        if profile.description:
            heading += f": {profile.description}"
        lines.append(heading)
        tabs = ", ".join(
            f"{tab.title} ({tab.dir}, {len(tab.commands)} command{'s' if len(tab.commands) != 1 else ''})"
            for tab in profile.tabs
        )
        lines.append(f"    tabs: {tabs}")
        lines.append(f"    setup_on_worktree: {profile.setup_on_worktree}")
        if profile.env is not None:
            names = dict.fromkeys([*profile.env.get("required", []), *profile.env.get("defaults", {})])
            lines.append("    env keys: " + ", ".join(names))
        for tab in profile.tabs:
            if tab.preview_url:
                lines.append(f"    preview_url ({tab.title}): {tab.preview_url}")
        for entry in profile.setup:
            lines.append(f"    setup: {entry.description} (dir: {entry.dir})")
            lines.extend(f"      command: {list(command)!r}" for command in entry.commands)
            if entry.ready:
                lines.append(f"      ready: {', '.join(map(str, entry.ready))}")
        if profile.requires:
            lines.append(f"    requires: {', '.join(str(path) for path in profile.requires)}")
        if profile.variants:
            lines.append(f"    variants: {', '.join(profile.variants)}")
    return "\n".join(lines)
