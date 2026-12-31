"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from types import MappingProxyType
from typing import Any

from sk8r.core.errors import SetupError
from sk8r.trucks.shared.installed_files import HookFile, SkillFile

_TOP_KEYS = frozenset({"schema_version", "commands", "guidance", "layouts", "clients"})
_REQ_CMDS = frozenset((
    "context", "handoff_list", "handoff_read", "handoff_write", "guard_check", "doctor",
    "undo_preview",
))
_GUIDANCE_KEYS = frozenset({"refusal", "rule_change", "extra"})
_BULLET_KEYS = frozenset({"kind", "heading", "description", "start", "handoff", "recovery"})
_NUMBERED_KEYS = frozenset({"kind", "heading", "intro", "rules_prefix", "steps"})
_REQ_CLIENT = frozenset({"layout", "name", "legacy_hashes"})
_CLIENT_OPT = (("action_subject", False), ("guard_prefix", True), ("description", False))
_CLIENT_KEYS = _REQ_CLIENT | {k for k, _ in _CLIENT_OPT} | {"description_lines"}
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_PLACEHOLDER_RE = re.compile(r"(?<!\$)\{([A-Za-z0-9_.-]+)\}")


@dataclass(frozen=True)
class WorkflowConfig:
    """Validated, immutable workflow skill configuration."""

    commands: Mapping[str, str]
    guidance: Mapping[str, str | tuple[str, ...]]
    layouts: Mapping[str, Mapping[str, Any]]
    clients: Mapping[str, Mapping[str, Any]]


def _freeze(val: Any) -> Any:
    if isinstance(val, Mapping):
        return MappingProxyType({str(k): _freeze(v) for k, v in val.items()})
    return tuple(_freeze(i) for i in val) if isinstance(val, (list, tuple)) else val


def _req_map(val: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(val, Mapping) or not val:
        raise ValueError(f"Expected non-empty table for {label}.")
    return val


def _text(val: Any, label: str, *, multi: bool = False, empty: bool = False) -> str:
    if not isinstance(val, str) or (not empty and not val.strip()):
        raise ValueError(f"Invalid string for {label}.")
    if any(ord(c) in (0, 127) or (ord(c) < 32 and not (multi and c == "\n")) for c in val):
        raise ValueError(f"{label} contains a disallowed control character.")
    return val


def _str_list(val: Any, label: str, *, empty: bool = False, multi: bool = False) -> tuple[str, ...]:
    if not isinstance(val, (list, tuple)) or (not empty and not val):
        raise ValueError(f"Expected list of strings for {label}.")
    return tuple(_text(item, f"{label}[]", multi=multi) for item in val)


def _text_or_lines(val: Any, label: str) -> str | tuple[str, ...]:
    return _text(val, label, multi=True) if isinstance(val, str) else _str_list(val, label)


def _validate_state(raw: Mapping[str, Any]) -> dict[str, Any]:
    cmds = {k: _text(v, f"commands.{k}") for k, v in _req_map(raw["commands"], "commands").items()
            if re.fullmatch(r"[a-z][a-z0-9_]*", k)}
    if len(cmds) != len(raw["commands"]) or not _REQ_CMDS <= cmds.keys():
        raise ValueError(f"Invalid or missing workflow commands: {sorted(_REQ_CMDS - cmds.keys())}.")
    g = _req_map(raw["guidance"], "guidance")
    if not g.keys() <= _GUIDANCE_KEYS or not {"refusal", "rule_change"} <= g.keys():
        raise ValueError("Invalid keys in guidance.")
    extra = _str_list(g["extra"], "extra", empty=True, multi=True) if "extra" in g else ()
    guidance = {k: _text_or_lines(g[k], f"guidance.{k}") for k in ("refusal", "rule_change")}
    layouts = _validate_layouts(raw["layouts"], set(cmds))
    clients = _validate_clients(raw["clients"], set(layouts))
    return {"commands": cmds, "guidance": {**guidance, "extra": extra}, "layouts": layouts,
            "clients": clients}


def _validate_layouts(raw: Any, command_keys: set[str]) -> dict[str, dict[str, Any]]:
    layouts: dict[str, dict[str, Any]] = {}
    for key, value in _req_map(raw, "layouts").items():
        entry = _req_map(value, f"layouts.{key}")
        kind = entry.get("kind")
        if kind == "bullet":
            if entry.keys() != _BULLET_KEYS:
                raise ValueError(f"layouts.{key} keys must equal {sorted(_BULLET_KEYS)}.")
            multi = {"start", "handoff", "recovery"}
            layouts[key] = {k: _text(entry[k], k, multi=k in multi) for k in _BULLET_KEYS}
        elif kind == "numbered":
            raw_steps = entry.get("steps")
            if entry.keys() != _NUMBERED_KEYS or not isinstance(raw_steps, (list, tuple)) or not raw_steps:
                raise ValueError(f"Invalid numbered layout in layouts.{key}.")
            steps: list[dict[str, Any]] = []
            for idx, raw_step in enumerate(entry["steps"]):
                step = _req_map(raw_step, f"layouts.{key}.steps[{idx}]")
                if step.keys() != {"label", "commands"}:
                    raise ValueError(f"Invalid keys in layouts.{key}.steps[{idx}].")
                names = list(_str_list(step["commands"], f"steps[{idx}].commands"))
                if bad := [n for n in names if n not in command_keys]:
                    raise ValueError(f"Unknown command {bad[0]!r} in layouts.{key}.")
                steps.append({"label": _text(step["label"], "step.label"), "commands": names})
            layouts[key] = {
                "kind": "numbered", "steps": steps, "heading": _text(entry["heading"], "heading"),
                "intro": _text(entry["intro"], "intro"),
                "rules_prefix": _text(entry["rules_prefix"], "rules_prefix", empty=True),
            }
        else:
            raise ValueError(f"Unknown layout kind {kind!r} in layouts.{key}.")
    return layouts


def _validate_clients(raw: Any, layout_keys: set[str]) -> dict[str, dict[str, Any]]:
    clients: dict[str, dict[str, Any]] = {}
    for key, value in _req_map(raw, "clients").items():
        entry = _req_map(value, f"clients.{key}")
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", key) or not _REQ_CLIENT <= entry.keys() <= _CLIENT_KEYS:
            raise ValueError(f"Invalid client entry {key!r}.")
        layout = entry["layout"]
        if not isinstance(layout, str) or layout not in layout_keys:
            raise ValueError(f"clients.{key}.layout {layout!r} does not exist.")
        name = _text(entry["name"], f"clients.{key}.name")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
            raise ValueError(f"Invalid skill name for {key}.")
        hashes = _str_list(entry["legacy_hashes"], f"clients.{key}.legacy_hashes", empty=True)
        if bad := [h for h in hashes if not _HASH_RE.fullmatch(h)]:
            raise ValueError(f"Invalid legacy SHA-256 hash in clients.{key}: {bad[0]!r}.")
        item: dict[str, Any] = {"layout": layout, "name": name, "legacy_hashes": list(hashes)}
        for field, allow_empty in _CLIENT_OPT:
            if field in entry:
                item[field] = _text(entry[field], f"clients.{key}.{field}", empty=allow_empty)
        if "description_lines" in entry:
            item["description_lines"] = list(_str_list(entry["description_lines"], "desc_lines"))
        clients[key] = item
    return clients


def _sub(template: str, values: Mapping[str, str]) -> str:
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise ValueError(f"Unknown workflow placeholder: {{{key}}}.")
        return values[key]

    return _PLACEHOLDER_RE.sub(_replace, template)


def _render_from_state(client: str, state: Mapping[str, Any]) -> str:
    if client not in state["clients"]:
        raise ValueError(f"Unknown workflow client: {client!r}")
    cfg = state["clients"][client]
    layout = state["layouts"][cfg["layout"]]
    cmds = {k: _sub(v, {"client": client}) for k, v in state["commands"].items()}
    vals = {"client": client, **cmds}
    if "action_subject" in cfg:
        vals["action_subject"] = cfg["action_subject"]
    raw_ref, raw_rule = state["guidance"]["refusal"], state["guidance"]["rule_change"]
    if isinstance(raw_ref, str):
        ref_lines: list[str] | tuple[str, ...] = [s.strip() for s in raw_ref.splitlines() if s.strip()]
    else:
        ref_lines = raw_ref
    refusal = "\n  ".join(_sub(ln, vals) for ln in ref_lines)
    if isinstance(raw_rule, str):
        rule_bullet = rule_numbered = _sub(raw_rule, vals)
    else:
        rl = [_sub(ln, vals) for ln in raw_rule]
        rule_bullet, rule_numbered = " ".join(rl), "\n".join(rl)
    extra = state["guidance"].get("extra", ())
    if "description_lines" in cfg:
        desc = ["description: >-", *(f"  {_sub(ln, vals)}" for ln in cfg["description_lines"])]
    else:
        desc_tpl = cfg.get("description", layout.get("description"))
        if not isinstance(desc_tpl, str):
            raise ValueError(f"Workflow client {client!r} is missing a description.")
        description = _sub(desc_tpl, vals)
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,.'!?-]*[.!?]", description):
            description = json.dumps(description, ensure_ascii=False)
        desc = [f"description: {description}"]
    lines = ["---", f"name: {cfg['name']}", *desc, "---", "", _sub(layout["heading"], vals), ""]
    if layout["kind"] == "bullet":
        p = _sub(cfg.get("guard_prefix", ""), vals)
        lines.extend([
            f"- {_sub(layout['start'], vals)}", f"- {p}{refusal}", f"- {rule_bullet}",
            f"- {_sub(layout['handoff'], vals)}", f"- {_sub(layout['recovery'], vals)}",
            *("- " + _sub(i, vals).replace("\r\n", "\n").replace("\n", "\n  ") for i in extra),
        ])
    else:
        lines.extend([_sub(layout["intro"], vals), ""])
        for idx, step in enumerate(layout["steps"], start=1):
            lines += [f"{idx}. {_sub(step['label'], vals)}", *(f"   `{cmds[n]}`" for n in step["commands"])]
        lines += ["", f"{_sub(layout['rules_prefix'], vals)}{refusal}", rule_numbered]
        lines += [_sub(item, vals).replace("\r\n", "\n") for item in extra]
    return "\n".join(lines).replace("\r\n", "\n").rstrip("\n") + "\n"


def parse_workflow_config(text: str) -> WorkflowConfig:
    raw = tomllib.loads(text)
    if raw.keys() != _TOP_KEYS:
        raise ValueError("Invalid top-level keys in workflow configuration.")
    if type(raw["schema_version"]) is not int or raw["schema_version"] != 1:
        raise ValueError(f"Unsupported workflow schema_version: {raw['schema_version']!r}.")
    state = _validate_state(raw)
    for client in state["clients"]:
        _render_from_state(client, state)
    return WorkflowConfig(**_freeze(state))


@lru_cache(maxsize=1)
def load_workflow_config() -> WorkflowConfig:
    res = resources.files("sk8r.trucks.shared").joinpath("workflow.toml")
    return parse_workflow_config(res.read_text(encoding="utf-8"))


def render_workflow_skill(client: str, *, config: WorkflowConfig | None = None) -> str:
    return _render_from_state(client, vars(config or load_workflow_config()))


def workflow_previous_hashes(
    client: str, *, config: WorkflowConfig | None = None
) -> tuple[str, ...]:
    cfg = config or load_workflow_config()
    current = hashlib.sha256(render_workflow_skill(client, config=cfg).encode()).hexdigest()
    hashes = cfg.clients[client]["legacy_hashes"]
    return tuple(h for h in dict.fromkeys(hashes) if h != current)


def workflow_skill_file(
    client: str, path: str, *, config: WorkflowConfig | None = None
) -> SkillFile:
    @lru_cache(maxsize=1)
    def load() -> HookFile:
        try:
            content = render_workflow_skill(client, config=config).encode("utf-8")
            hashes = workflow_previous_hashes(client, config=config)
        except (OSError, ValueError, RecursionError) as error:
            raise SetupError("Check the packaged workflow.toml or reinstall sk8r.") from error
        return HookFile(path, content, previous_hashes=hashes)

    return SkillFile(path, load)
