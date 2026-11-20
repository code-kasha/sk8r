"""The ``sk8r`` command line.

Exit codes: 0 success (including branch skips), 1 operational or configuration
error, 2 usage error, 3 stale output in ``pack --check``.
Results go to standard output; diagnostics go to standard error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sk8r import __version__
from sk8r.config import Config, ConfigError, load_config
from sk8r.git import GitError, find_root
from sk8r.records import resolve_records_branch
from sk8r.trust import TrustError

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_STALE = 3


def build_parser() -> argparse.ArgumentParser:
    """Build the ``sk8r`` argument parser with every command and its options."""
    parser = argparse.ArgumentParser(
        prog="sk8r",
        description="Run your projects and carry context between AI coding sessions.",
    )
    parser.add_argument("--version", action="version", version=f"sk8r {__version__}")
    parser.add_argument("--defaults", type=Path)
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    defaults = commands.add_parser("defaults", help="manage your user defaults")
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
    hook = commands.add_parser("hook", help="show manual hook integration")
    hook.add_argument("hook_action", choices=["show"])
    hook.add_argument("--json", action="store_true")
    remind = commands.add_parser("remind", help="optional agent reminder")
    remind.add_argument("adapter", choices=["claude"])
    remind.add_argument("--show-config", action="store_true")
    guide = commands.add_parser("guide", help="print the agent setup guide for a T3 Code thread")
    guide.add_argument("--json", action="store_true", help="print the versioned guide as JSON")

    verify = commands.add_parser("verify", help="start one tab, check HTTP, then stop its process tree")
    verify.add_argument("profile")
    verify.add_argument("variant", nargs="?")
    verify.add_argument("--tab", required=True)
    verify.add_argument("--project", type=Path)
    verify.add_argument("--json", action="store_true")
    setup = commands.add_parser("setup", help="run declared setup after confirmation")
    setup.add_argument("profile")
    setup.add_argument("--dry-run", action="store_true")
    setup.add_argument("--yes", action="store_true")
    setup.add_argument("--project", type=Path, metavar="PATH")
    doctor = commands.add_parser("doctor", help="check readiness without changing anything")
    doctor.add_argument("profile", nargs="?")
    doctor.add_argument("variant", nargs="?")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--project", type=Path, metavar="PATH")
    status = commands.add_parser(
        "status",
        help="read checkout and plan status",
        description="Read checkout and plan status without changing the repository.",
    )
    status.add_argument("--json", action="store_true", help="print status as JSON")
    status.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    team = commands.add_parser(
        "team",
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
    team.add_argument("--json", action="store_true", help="print the team (or init's plan) as JSON")
    team.add_argument("--lead", metavar="IDENTIFIER", help="init: set [agents] lead to this teammate")
    team.add_argument("--dry-run", action="store_true", help="init: show the plan; write nothing")
    team.add_argument("--yes", action="store_true", help="init: carry out the plan without asking")
    team.add_argument("--check", action="store_true", help="refresh: write nothing; exit 3 when stale")
    team.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    step = commands.add_parser("step", help="start a claimed step on its own branch")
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
    brief = commands.add_parser(
        "brief",
        help="print a task's brief, filled from the records",
        description="Print the fixed task brief for TASK (<plan>:<line>, a line number or a claimed branch), "
        "every fact taken from the records branch's committed plan and sk8r.toml. A missing fact is shown as "
        "<to fill: ...> and warned about on standard error, never invented. Read-only.",
    )
    brief.add_argument("task", help="<plan>:<line>, a line number, or a branch a task claims")
    brief.add_argument("--from", dest="base", metavar="BASE", help="the branch the step starts from")
    brief.add_argument("--json", action="store_true", help="print the facts and the text as JSON")
    brief.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    pack = commands.add_parser(
        "pack",
        help="refresh the generated block of the context pack",
        description="Replace the generated block between the two marker lines of the context pack with current facts. "
        "Everything outside the markers is kept byte for byte, nothing is staged, and on any branch other than the "
        "records branch (or a detached HEAD) the command does nothing and exits 0. "
        "The block changes only when the plan's facts change, unless pack.recent_commits is set above 0 "
        "(default 0): the commit list then changes the pack with every commit. "
        "Exit codes: 0 done, current or skipped; 1 error; 2 usage; 3 stale (--check).",
    )
    pack.add_argument("pack_action", nargs="?", choices=["init"])
    pack.add_argument("--plan")
    pack.add_argument("--pack", dest="pack_path")
    pack.add_argument("--remind", choices=["claude"])
    pack.add_argument(
        "--general",
        action="store_true",
        help="with init: the light setup for a project that is not code (briefing, plan and log; no run kit)",
    )
    pack.add_argument("--log", metavar="PATH", help="with init --general: the log's path (default: found, or log.md)")
    pack.add_argument("--yes", action="store_true")
    pack.add_argument("--json", action="store_true")
    pack_mode = pack.add_mutually_exclusive_group()
    pack.add_argument("--hook", action="store_true", help="advisory staged refresh; always exits 0")
    pack_mode.add_argument(
        "--check", action="store_true", help="write nothing; exit 0 when the block is current, 3 when it is stale"
    )
    pack_mode.add_argument(
        "--dry-run", action="store_true", help="print the block that would be written, without writing"
    )
    pack.add_argument(
        "--project", type=Path, metavar="PATH", help="a folder inside the repository (default: the current folder)"
    )
    config = commands.add_parser("config", help="inspect this repository's sk8r.toml")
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
    run = commands.add_parser("run", help="project identification and T3 registration (Step 2.7)")
    run.add_argument("--pack", action="store_true")
    run.add_argument("profile", nargs="?")
    run.add_argument("variant", nargs="?")
    run.add_argument("--preset")
    run.add_argument("--set", dest="values", action="append", default=[], type=_pair)
    run.add_argument("--t3", choices=("auto", "file", "settings", "tool", "both", "off"))
    for flag in ("--no-setup", "--no-env", "--no-verify"):
        run.add_argument(flag, action="store_true")
    run.add_argument("--yes", action="store_true")
    run.add_argument("--json", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--project", type=Path)
    start = commands.add_parser(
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

    presets = commands.add_parser(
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
    show.add_argument("name", help="preset name (see: sk8r presets list)")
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

    init = commands.add_parser(
        "init",
        help="add a preset's profiles to sk8r.toml",
        description="Add a preset's run profiles to this repository's sk8r.toml, creating the file when there is none. Existing text is never rewritten.",
    )
    init.add_argument("--preset", required=True, metavar="NAME", help="preset to add (see: sk8r presets list)")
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
    trust_parser = commands.add_parser(
        "trust",
        help="show or approve the commands a project may run",
        description="Show the commands sk8r.toml can make sk8r run, and approve or revoke them on this machine.",
    )
    trust_parser.add_argument("--project", type=Path, metavar="PATH")
    trust_choice = trust_parser.add_mutually_exclusive_group()
    trust_choice.add_argument("--yes", action="store_true", help="approve the current commands")
    trust_choice.add_argument("--revoke", action="store_true", help="remove this project's approval")
    trust_parser.add_argument("--json", action="store_true")
    t3_parser = commands.add_parser("t3", help="sk8r's buttons in T3's settings")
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
    undo_parser = commands.add_parser("undo", help="reverse journaled project changes")
    undo_parser.add_argument("--project", type=Path)
    undo_parser.add_argument("--t3-settings", type=Path)
    undo_parser.add_argument("--dry-run", action="store_true")
    undo_parser.add_argument("--yes", action="store_true")

    shortcut = commands.add_parser(
        "shortcut",
        help="print an opt-in start shell function",
        description="Print a start function to add to your shell profile.",
    )
    shortcut.add_argument("shell", choices=("powershell", "bash", "zsh"), help="shell whose start function to print")
    return parser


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


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return its exit code; see the module docstring for the codes.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")

    parser = build_parser()
    args = parser.parse_args(argv)
    from sk8r import defaults

    token = defaults.OVERRIDE.set(args.defaults)
    try:
        return dispatch(args, parser)
    except defaults.DefaultsError as exc:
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

        data = load_guide()
        print(json.dumps(data, ensure_ascii=False) if args.json else data["text"], end="\n" if args.json else "")
        return EXIT_OK
    if args.command == "status":
        import json

        from sk8r.paths import PathError
        from sk8r.status import gather_status, render_status

        try:
            data = gather_status(args.project or Path.cwd())
            print(json.dumps(data, ensure_ascii=False) if args.json else render_status(data))
            return EXIT_OK
        except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "step":
        if args.step_action == "check":
            from sk8r.stepcheck import command as check_command

            return check_command(args)
        from sk8r.step import command as step_command

        return step_command(args)
    if args.command == "brief":
        from sk8r.brief import command as brief_command

        return brief_command(args)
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
    if args.command == "pack" and args.pack_action != "init" and args.hook and (args.check or args.dry_run):
        parser.error("--hook cannot be combined with --check or --dry-run for refresh")
    if args.command == "pack" and args.hook and args.pack_action != "init":
        from sk8r.hooks import refresh_hook

        refresh_hook(args.project or Path.cwd())
        return 0
    if args.command == "pack":
        from sk8r.pack import PackError
        from sk8r.paths import PathError
        from sk8r.safewrite import SafeWriteError

        try:
            if args.pack_action != "init" and (args.general or args.log):
                print("sk8r: --general and --log apply only to sk8r pack init", file=sys.stderr)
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
            print(json.dumps(report.data()) if args.json else report.describe())
            return EXIT_OK if report.ready else EXIT_ERROR
        except PlanError as exc:
            parser.error(str(exc))
        except (OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "setup":
        from sk8r.paths import PathError
        from sk8r.setup import setup_profile
        from sk8r.start import PlanError

        try:
            config = load_config(find_root(args.project or Path.cwd()))
            from sk8r import trust

            # --yes confirms the setup (the T3 setup button passes it); it never approves commands
            # the user has not seen, so new or changed commands still need `sk8r trust`.
            if not args.dry_run and not trust.ensure(config, how="sk8r setup"):
                return EXIT_ERROR
            return setup_profile(config, args.profile, dry_run=args.dry_run, yes=args.yes)
        except (GitError, ConfigError, PlanError, PathError, OSError, ValueError) as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return EXIT_ERROR
    if args.command == "verify":
        from sk8r.verify import display, verify_tab

        try:
            from sk8r import trust

            config = load_config(find_root(args.project or Path.cwd()))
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
        if args.profile:
            print(
                f"sk8r: launching moved to sk8r start {args.profile}" + (f" {args.variant}" if args.variant else ""),
                file=sys.stderr,
            )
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


def presets_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle ``sk8r presets list|show|detect``; all three are read-only."""
    from sk8r import presets
    from sk8r.tomlwriter import dump_profiles

    try:
        here = find_root(Path.cwd())
    except GitError:
        here = None
    if args.presets_action == "list":
        for preset in presets.load_presets(here):
            origin = f" (project preset, {preset.path})" if preset.origin == "project" else ""
            print(f"{preset.name}{origin}: {preset.description}")
            if preset.tags:
                print(f"  tags: {', '.join(preset.tags)}")
            if preset.params:
                print(f"  parameters: {', '.join(param.summary() for param in preset.params.values())}")
        print("Show one: sk8r presets show <name>. Add one: sk8r init --preset <name> --dry-run")
        return EXIT_OK
    if args.presets_action == "show":
        root = find_root(Path.cwd())
        preset = presets.load_preset(args.name, root)
        overrides = _pairs(parser, "--set", args.values)
        choices = preset.identify(root, overrides)
        print(preset.preview(root, overrides))
        run = preset.render({k: v["value"] for k, v in choices.items()}, _pairs(parser, "--rename", args.renames))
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
    from sk8r.presets import load_preset

    values = _pairs(parser, "--set", args.values)
    renames = _pairs(parser, "--rename", args.renames)
    root = find_root(args.project or Path.cwd())
    preset = load_preset(args.preset, root)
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


def pack_command(args: argparse.Namespace) -> int:
    """Handle ``sk8r pack``: plan the refresh, then check, preview or write it.

    Returns:
        0 when written, already current or skipped off the records branch; 3 when ``--check`` finds it stale.
    """
    from sk8r.pack import PackSkip, plan_pack, write_pack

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
