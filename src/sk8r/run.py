"""Identify, check and register a project, with explicit write confirmation."""

import argparse
import json
import sys
import tomllib
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from typing import Any

from sk8r.config import Setup, is_loopback_url, load_config, parse_config
from sk8r.doctor import Report, diagnose, registration_scope
from sk8r.git import find_root, private_path
from sk8r.init import plan_init, write_plan
from sk8r.master import parse_model_choices
from sk8r.presets import detect, load_presets, select_preset
from sk8r.programs import python_program_name
from sk8r.safewrite import SafeWriteError
from sk8r.start import build_plan
from sk8r.t3 import build_scripts, merge_scripts, owned_scripts, read_t3

NO_PROJECT_HINT = (
    "Run sk8r run from a T3 thread to register the buttons (its model passes --t3-project and sk8r remembers it), "
    "or import the actions from t3.json under Settings > Projects > Actions if your T3 Code version offers import."
)


def _pack_adopted(root: Path, config: Any) -> bool:
    """Whether this project already has a context pack, configured or on disk."""
    if config is not None and config.project.pack_explicit:
        return True
    pack = config.project.pack if config is not None else "docs/context-pack.md"
    return (root / pack).is_file()


def _setup_action(profile: str, entry: Setup) -> dict[str, Any]:
    from sk8r.setup import setup_command_note

    commands = tuple((python_program_name(c[0]), *c[1:]) for c in entry.commands)
    action: dict[str, Any] = {"action": "setup", "profile": profile, "dir": str(entry.dir), "commands": commands}
    notes = {str(index): note for index, command in enumerate(commands) if (note := setup_command_note(command))}
    if notes:
        action["command_notes"] = notes
    if entry.sqlite_database is not None:
        action["sqlite_database"] = str(entry.sqlite_database)
    return action


def run_project(args: argparse.Namespace, values: dict[str, str]) -> int:
    """Plan writes, confirm each, check readiness and emit a versioned result."""
    from sk8r.defaults import load

    user = load()
    root = find_root(args.project or Path.cwd())
    master, others = parse_model_choices(args.master, args.model)
    destination = sys.stderr if args.json else sys.stdout
    preview_output = StringIO()
    output = destination if args.json else preview_output
    config = load_config(root) if (root / "sk8r.toml").exists() else None
    existing_profiles = set(config.run) if config is not None else set()
    if config is not None and config.project.kind == "general":
        raise ValueError(
            'this is a general project ([project] kind = "general"); sk8r run sets up code projects. '
            "Use sk8r status, sk8r pack and sk8r doctor here."
        )
    identified: dict[str, Any] = {"preset": None, "written": False, "would_write": False}
    new_config: bytes | None = None  # the configuration sk8r would write, if any
    data: dict[str, Any] = {
        "run_version": 1,
        "identified": identified,
        "doctor": None,
        "scripts": [],
        "t3_import_needed": False,
        "t3_mode": args.t3 or (config.t3_register if config else "auto"),
        "t3_file": {"path": str(root / "t3.json"), "status": "unchanged"},
        "ready": False,
        "t3_settings": {
            "path": str(args.t3_settings) if args.t3_settings else None,
            "project": args.t3_project,
            "status": "skipped",
            "backup": None,
        },
        "t3_reload_needed": False,
    }

    actions: list[Callable[[], None]] = []
    data["plan"] = []
    data["states"] = {}
    data["verify"] = []

    def finish(code: int) -> int:
        if args.json:
            print(json.dumps(data))
        elif output is preview_output:
            print(preview_output.getvalue(), end="", file=destination)
        return code

    def confirm() -> bool:
        if args.dry_run or args.yes:
            return True
        if sys.stdin.isatty():
            print("Carry out this whole plan? [y/N] ", end="", file=output, flush=True)
            try:
                if input().strip().lower() in ("y", "yes"):
                    return True
            except EOFError:
                pass
        print("sk8r: confirmation required; review the plan and use --yes.", file=sys.stderr)
        return False

    if config and config.run and (args.preset or values):
        print("sk8r: existing profiles; use sk8r init --preset to add profiles.", file=sys.stderr)
        return finish(2)
    if config is None or not config.run:
        name = args.preset
        if name is None:
            matches = detect(root, load_presets(root))
            identified["candidates"] = [
                {"preset": m.preset.name, "full": m.full, "missing": list(m.missing)} for m in matches
            ]
            partials = [m for m in matches if not m.full]
            if partials:
                print(
                    "Partial candidates: "
                    + "; ".join(m.preset.name + " (partial: missing " + ", ".join(m.missing) + ")" for m in partials),
                    file=output,
                )
            full = [m for m in matches if m.full]
            own = [m for m in full if m.preset.origin == "project"]
            if len(full) > 1 and len(own) == 1:
                # The repository's own preset (G1) wins over shipped ones that also match.
                print(
                    f"Using {own[0].preset.label}; it also matches: "
                    + ", ".join(m.preset.name for m in full if m is not own[0]),
                    file=output,
                )
                full = own
            if len(full) != 1:
                if matches:
                    message = (
                        ("Several presets match" if full else "No preset fully matches")
                        + "; choose one with --preset. Candidates: "
                        + ", ".join(m.preset.name for m in matches)
                    )
                else:
                    message = (
                        "No preset matches this repository. See `sk8r presets list` for choices to use with --preset."
                    )
                print(message, file=output)
                if not full:
                    print(
                        "For a briefing and plan, preview `sk8r pack init --dry-run`.\n"
                        "To launch your code, set up a custom profile in sk8r.toml.\n"
                        "See https://github.com/code-kasha/sk8r/blob/main/docs/run.md#custom-profiles",
                        file=output,
                    )
                return finish(1)
            name = full[0].preset.name
        preset = select_preset(name, root)
        identified["choices"] = preset.identify(root, values)
        print(preset.preview(root, values), file=output)
        plan = plan_init(root, preset, values)
        identified.update(preset=preset.name, would_write=True)
        new_config = plan.new_bytes
        preview = plan.addition
        for profile_data in preset.run.values():
            for value in profile_data.get("env", {}).get("defaults", {}).values():
                preview = preview.replace('"' + value + '"', '"<local development default>"')
        print(f"{plan.target}:\n{preview}", file=output)
        config = parse_config(tomllib.loads(plan.new_bytes.decode("utf-8")), source=plan.target, root=root)
        data["plan"].append({"action": "configuration", "path": str(plan.target)})

        def configure() -> None:
            write_plan(plan, command="sk8r run")
            identified["written"] = True

        actions.append(configure)
    if args.pack or user.get("pack.adopt", False):
        from sk8r.packinit import REFRESH_STEP, apply, plan_adoption

        adoption = plan_adoption(
            root,
            config_bytes=new_config,
            master=master,
            others=others,
            master_hint="--master" if args.pack else "--pack --master",
        )
        for note in adoption.notes:
            print(note, file=output)
        data["plan"].extend(
            {"action": "context pack", "path": str(write.path), "description": write.description}
            for write in adoption.writes
        )
        if adoption.refresh:
            data["plan"].append(
                {
                    "action": "context pack",
                    "path": "refresh on records branch (never stage)",
                    "description": REFRESH_STEP,
                }
            )

        def adopt() -> None:
            for message in apply(root, adoption.writes):
                print(message, file=output)

        actions.append(adopt)
    elif not args.json and not _pack_adopted(root, config):
        # G6: offered only to a project without a context pack.
        print("Optional: sk8r pack init adopts the context pack", file=output)
    from sk8r.appenv import inspect

    data["env"] = {}
    for name, profile in config.run.items():
        if profile.env is not None:
            _, _, missing, keys = inspect(root, profile.env)
            target = (root / profile.env.get("file", ".env")).relative_to(root).as_posix()
            data["env"][name] = {"would_add": keys, "missing": missing, "file": target}
            if keys:
                print(f"App settings setup ({name}, {target}): " + ", ".join(keys), file=output)
    from sk8r import t3state

    try:
        remembered = t3state.remembered(root)
    except t3state.T3StateError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return finish(1)
    t3_project = args.t3_project or remembered
    mode = args.t3 or config.t3_register
    if mode == "auto":
        # Write straight into T3's settings when the project is known, or provide t3.json.
        mode = "settings" if t3_project else "file"
    data["t3_mode"] = mode
    data["t3_project_source"] = "given" if args.t3_project else "remembered" if remembered else None
    if remembered and not args.t3_project and mode in ("settings", "both"):
        print(f"T3 project {remembered}: remembered from an earlier sk8r run on this machine.", file=output)
    report = diagnose(root, config_override=config)
    data["doctor"] = report.data()
    print(
        (report if args.json else Report(tuple(f for f in report.findings if f.level in ("block", "warn")))).describe(),
        file=output,
    )
    from sk8r import trust

    try:
        approved = trust.status(config).trusted
    except trust.TrustError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return finish(1)
    # The single plan approval records this same surface before setup executes.
    # Generate buttons for that prospective approval, including sk8r-written config.
    scripts = build_scripts(config, trusted=True)
    if not approved and any(p.setup_on_worktree for p in config.run.values()):
        print("Automatic worktree setup waits for approval (sk8r trust); this plan approves it.", file=output)
    data["scripts"] = scripts
    scope, skipped = registration_scope(config, report.findings)
    data["skipped_profiles"] = list(skipped)
    if scope is None:
        return finish(0 if args.dry_run else 1)
    if skipped:
        # One profile that cannot start yet must not cost every other profile its buttons (G2).
        names = ", ".join(skipped)
        print(
            f"Left out of T3 for now: {names} (blocked above). Their buttons, setup and checks wait until "
            "doctor is clear for them; run sk8r run again then.",
            file=output,
        )
        scripts = build_scripts(scope, trusted=True)
        data["scripts"] = scripts
    if mode in ("file", "tool", "both"):
        path = root / "t3.json"
        try:
            old, existing = read_t3(path)
        except (ValueError, SafeWriteError) as exc:
            if mode != "tool":
                print(f"sk8r: {exc}", file=sys.stderr)
                return finish(1)
            print(f"t3.json is invalid: {exc}", file=output)
            old, existing = None, {}

        changed = old is None or owned_scripts(existing) != scripts
        if changed and old is not None:
            print("t3.json sk8r scripts differ from sk8r.toml.", file=output)
        if args.json:
            print(json.dumps(scripts, indent=2), file=output)
        if mode in ("file", "both") and changed:
            new = (json.dumps(merge_scripts(existing, scripts), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            data["t3_file"]["status"] = "would change"
            data["t3_import_needed"] = True
            if not t3_project:
                print(NO_PROJECT_HINT, file=output)
            if args.json:
                print(f"{path}:\n{new.decode('utf-8')}", file=output)
            data["plan"].append({"action": "t3.json", "path": str(path)})

            def write_t3(path=path, old=old, new=new) -> None:
                try:
                    from sk8r.journal import write_file

                    write_file(root, path, old, new, command="sk8r run")
                except (OSError, SafeWriteError) as exc:
                    print(f"sk8r: {exc}", file=sys.stderr)
                    raise
                data["t3_file"]["status"] = "written"

            actions.append(write_t3)
    if mode == "tool":
        print(
            "Tool-only scripts are stored but buttons will not be visible; import t3.json or use settings mode.",
            file=output,
        )
    from sk8r.journal import check_writable, record
    from sk8r.t3settings import plan as settings_plan
    from sk8r.t3settings import settings_path
    from sk8r.t3settings import write as settings_write

    path = settings_path(args.t3_settings) if t3_project and mode in ("settings", "both") else args.t3_settings
    data["t3_settings"] = {
        "path": str(path) if path is not None else None,
        "project": t3_project,
        "status": "skipped",
        "backup": None,
    }
    data["t3_reload_needed"] = False
    if mode in ("settings", "both"):
        if not t3_project:
            print("T3 settings skipped: no T3 project id. " + NO_PROJECT_HINT, file=output)
        else:
            assert path is not None
            project_defaults = {}
            if "t3.project.model" in user:
                model = user["t3.project.model"]
                project_defaults["defaultModelSelection"] = {"instanceId": model["instance"], "model": model["model"]}
            if "t3.project.thread_env_mode" in user:
                project_defaults["defaultThreadEnvMode"] = user["t3.project.thread_env_mode"]
            if project_defaults and not (args.t3_defaults or args.t3_defaults_override):
                # D20: your model and thread defaults go into a T3 project only when asked.
                print(
                    "Your T3 project defaults (model, threads) are not written; add --t3-defaults to set them "
                    "for this project.",
                    file=output,
                )
                project_defaults = {}
            old_settings, new_settings = settings_plan(
                path, t3_project, scripts, project_defaults, args.t3_defaults_override
            )
            before = json.loads(old_settings or b"{}").get("projectSettingsOverrides", {}).get(t3_project, {})
            for key, value in project_defaults.items():
                kept = key in before and before[key] != value and not args.t3_defaults_override
                label = (
                    f"model {value['model']} ({value['instanceId']})" if isinstance(value, dict) else f"threads {value}"
                )
                description = ("Keep existing T3 project default: " if kept else "Set T3 project defaults: ") + label
                if not kept and key in before and before[key] != value:
                    description += " (will change existing value)"
                print(description + " (from your defaults)", file=output)
                data["plan"].append({"action": description, "kept": kept})
            data["t3_settings"]["status"] = "unchanged"
            if old_settings != new_settings:
                data["t3_settings"]["status"] = "skipped"
                print(f"Update sk8r buttons in {path} for project {t3_project}.", file=output)
                data["plan"].append({"action": "T3 settings", "path": str(path), "project": t3_project})

                def write_settings() -> None:
                    saved = settings_write(path, old_settings, new_settings)
                    record(
                        root,
                        path,
                        "t3-entries",
                        old_settings,
                        new_settings,
                        command="sk8r run",
                        project=t3_project,
                        scripts=scripts,
                        backup=saved,
                    )
                    data["t3_settings"].update(status="written", backup=saved)
                    data["t3_reload_needed"] = True
                    data["t3_import_needed"] = False
                    print("Buttons appear in T3; if they don't, press Ctrl+R.", file=output)

                actions.append(write_settings)
    from sk8r.setup import setup_profile
    from sk8r.setup_records import check_record_paths, needed
    from sk8r.verify import display, verify_tab

    for name, profile in scope.run.items():
        if not args.no_setup:
            for entry in profile.setup:
                if entry.sqlite_database is None:
                    data["plan"].append(_setup_action(name, entry))
        if not args.no_env and profile.env is not None and data["env"][name]["would_add"]:
            data["plan"].append(
                {
                    "action": "env",
                    "profile": name,
                    "keys": data["env"][name]["would_add"],
                    "file": data["env"][name]["file"],
                }
            )
        if not args.no_setup:
            for index, entry in enumerate(profile.setup):
                if entry.sqlite_database is not None and needed(root, name, index, entry):
                    data["plan"].append(_setup_action(name, entry))
    for name, profile in scope.run.items():
        if not args.no_verify:
            for tab in sorted(profile.tabs, key=lambda t: t.title != "backend"):
                if is_loopback_url(tab.check_url or tab.preview_url):
                    data["plan"].append(
                        {
                            "action": "verify",
                            "profile": name,
                            "tab": tab.title,
                            "url": tab.check_url or tab.preview_url,
                            "timeout": tab.check_timeout,
                            "dir": str(tab.dir),
                            "commands": next(t.commands for t in build_plan(config, name).tabs if t.title == tab.title),
                        }
                    )
    from sk8r import trust

    executes = any(action["action"] in ("setup", "verify") for action in data["plan"])
    approve_commands = False
    if identified["would_write"]:
        data["trust"] = {"trust_version": trust.TRUST_VERSION, "state": "written by sk8r run"}
    else:
        try:
            current = trust.status(config)
        except trust.TrustError as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return finish(1)
        data["trust"] = current.data()
        if (executes or any(p.setup_on_worktree for p in config.run.values())) and not current.trusted:
            approve_commands = True
            data["plan"].append(
                {"action": "trust", "state": current.state, "description": trust.describe(current, config)}
            )
    if args.json:
        print("Whole plan:\n" + json.dumps(data["plan"], indent=2), file=output)
    else:
        output = destination
        print(describe_actions(data, tuple(config.run)), file=output)
        print(preview_output.getvalue(), end="", file=output)
    if data["plan"] and not confirm():
        return finish(1)
    if not args.dry_run:
        kinds = {item["action"] for item in data["plan"]}
        if actions or kinds & {"setup", "env"}:
            check_writable(root)
        for name in {item["profile"] for item in data["plan"] if item["action"] in ("setup", "verify")}:
            check_record_paths(config, name)
        if "verify" in kinds:
            private_path(root, "verify")
        for action in actions:
            action()
        if args.t3_project and mode in ("settings", "both") and args.t3_project != remembered:
            t3state.remember(root, args.t3_project)
            print(
                f"Remembered T3 project {args.t3_project} for this repository; later runs need no --t3-project.",
                file=output,
            )
        try:
            if identified["written"]:
                trust.record(load_config(root), "written by sk8r run")
            elif approve_commands:
                trust.record(config, "sk8r run plan approval")
            if (root / "sk8r.toml").exists():
                data["trust"] = trust.status(load_config(root)).data()
        except trust.TrustError as exc:
            print(f"sk8r: {exc}", file=sys.stderr)
            return finish(1)
    failed = False
    for name, profile in scope.run.items():
        setup_config = replace(
            config,
            run={
                **config.run,
                name: replace(
                    profile, setup=() if args.no_setup else profile.setup, env=None if args.no_env else profile.env
                ),
            },
        )
        setup_failed = False
        if not args.dry_run and (not args.no_setup or not args.no_env):
            with redirect_stdout(output):
                setup_failed = (
                    setup_profile(setup_config, name, yes=True, command_output=output if args.json else None) != 0
                )
            failed |= setup_failed
    setup_failed = failed
    for name, profile in config.run.items():
        dependencies = [(i, entry) for i, entry in enumerate(profile.setup) if entry.sqlite_database is None]
        reasons = [reason for i, entry in dependencies if (reason := needed(root, name, i, entry))]
        current = diagnose(root, config_override=config)
        blocks = [f for f in current.findings if f.level == "block" and f.subject.startswith("profile:" + name)]
        profile_ready = not blocks
        codes = list(dict.fromkeys(f.code for f in blocks))
        # Environment defaults are advisory in doctor, but still await setup in a preview.
        env = profile.env or {}
        missing_env = set(data["env"].get(name, {}).get("missing", ()))
        blocking_env = missing_env & (set(env.get("required", ())) | set(env.get("defaults", {})))
        pending_env = bool(blocking_env) and args.dry_run
        if pending_env and "env-missing" not in codes:
            codes.append("env-missing")
        setup_clears = all(
            f.code == "program-missing" and f.fix.command and f.fix.command[:2] == ("sk8r", "setup") for f in blocks
        ) and (not pending_env or blocking_env <= set(env.get("defaults", {})))
        blocked_reason = ("blocked until setup: " if setup_clears else "doctor blocked: ") + ", ".join(codes)
        tabs = {}
        for tab in sorted(profile.tabs, key=lambda t: t.title != "backend"):
            reason = (
                "left out: doctor blocked this profile"
                if name in skipped
                else "dry run: nothing launched"
                if args.dry_run
                else "verification disabled"
                if args.no_verify
                else "setup failed"
                if setup_failed
                else "cannot verify: preview_url is not on this machine; set check_url"
                if tab.preview_url and not tab.check_url
                else "cannot verify: no check_url or preview_url"
            )
            if (
                name not in skipped
                and not args.dry_run
                and not args.no_verify
                and not setup_failed
                and is_loopback_url(tab.check_url or tab.preview_url)
            ):
                result = verify_tab(config, name, None, tab.title)
                data["verify"].append(result)
                reason = result["reason"]
                tabs[tab.title] = {"value": result["launched"], "reason": reason}
                if not args.json:
                    display(result)
                failed |= not result["launched"] or not result["port_free"]
            else:
                tabs[tab.title] = {"value": False, "reason": reason}
        configured = name in existing_profiles
        written = identified["written"]
        data["states"][name] = {
            "configured": {
                "value": configured or written,
                "reason": "configuration exists"
                if configured
                else "configuration written"
                if written
                else "would create",
            },
            "dependencies installed": {
                "value": bool(dependencies) and not reasons,
                "reason": "; ".join(reasons)
                if reasons
                else "setup recorded"
                if dependencies
                else "no dependency setup declared",
            },
            "dry-run verified": {
                "value": profile_ready if args.json else profile_ready and not pending_env,
                "reason": ("doctor paths/programs passed" if profile_ready else "doctor blocked")
                if args.json
                else blocked_reason
                if codes
                else "doctor paths/programs passed",
            },
            "launched": tabs,
        }
    data["doctor"] = diagnose(root, config_override=config).data()
    data["ready"] = data["doctor"]["ready"]
    if args.json:
        print("States:\n" + json.dumps(data["states"], indent=2), file=output)
    else:
        print(describe_states(data["states"]), file=output)
    return finish(1 if failed else 0)


def describe_actions(data: dict[str, Any], profiles: tuple[str, ...]) -> str:
    """Describe the approval in one numbered line per action."""
    lines = ["Whole plan:"]
    for action in data["plan"]:
        kind = action["action"]
        if kind == "configuration":
            choices = ", ".join(
                f"{key}={info['value']} {info['source']}" for key, info in data["identified"].get("choices", {}).items()
            )
            text = f"Write sk8r.toml (profile {', '.join(profiles)}, preset {data['identified']['preset']}: {choices})"
        elif kind == "t3.json":
            text = f"Update t3.json ({len(data['scripts'])} buttons)"
        elif kind == "T3 settings":
            text = (
                f"Write {len(data['scripts'])} buttons into T3 settings for project {action['project']} (backup first)"
            )
        elif kind.startswith(("Set T3 project defaults:", "Keep existing T3 project default:")):
            text = kind
        elif kind == "context pack":
            text = f"Context pack: {action.get('description', action['path'])}"
        elif kind == "setup":
            text = f"Setup {action['profile']} in {action['dir']}: "
            notes = action.get("command_notes", {})
            commands = []
            for index, command in enumerate(action["commands"]):
                line = " ".join(command)
                if note := notes.get(str(index)):
                    line += f"\n      {note}"
                commands.append(line)
            text += "\n   " + "\n   ".join(commands) if notes else "; ".join(commands)
            if database := action.get("sqlite_database"):
                text += f" (guarded SQLite file: {database})"
        elif kind == "env":
            text = (
                f"Add app settings for {action['profile']} to {action['file']}: "
                f"{', '.join(action['keys']) or 'none'} (names only)"
            )
        elif kind == "trust":
            what = "first time" if action["state"] == "needed" else "changed since you approved them"
            body = "\n".join("   " + line for line in action["description"].splitlines())
            text = f"Approve the commands this project runs ({what}; stored outside the repository):\n{body}"
        else:
            text = f"Start check: {action['profile']}/{action['tab']} → {action['url']}"
            text += "\n" + "\n".join("   " + json.dumps(command) for command in action["commands"])
        lines.append(f"{len(lines)}. {text}")
    return "\n".join(lines)


def describe_states(states: dict[str, Any]) -> str:
    """Render the four outcomes with a reason for each tab's launch."""
    lines = ["States:", "Profile | State | Yes/No | Reason", "--- | --- | --- | ---"]
    for profile, outcomes in states.items():
        for state, result in outcomes.items():
            rows = result.items() if state == "launched" else ((None, result),)
            for tab, outcome in rows:
                label = f"launched ({tab})" if tab else state
                value = "yes" if outcome["value"] else "no"
                lines.append(f"{profile} | {label} | {value} | {outcome['reason']}")
    return "\n".join(lines)
