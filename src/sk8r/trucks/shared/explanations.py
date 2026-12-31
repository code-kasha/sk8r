"""
Written by: GPT-6.3 Astra, Gemini 4 Neon
Reviewed by: Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import KW_ONLY, dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from sk8r.core.errors import SymlinkRefusedError

if TYPE_CHECKING:
    from sk8r.guard.models import GuardDecision
    from sk8r.trucks.shared.events import Blocked


_DEFAULT_STEP = "Ask the owner to review this action."
_STOP = "Agent: stop, report this, and don't work around it."
_SAFE_SEGMENT_RE = re.compile(r"[\w.-]+(?: [\w.-]+)*")
_CLIENT_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
_NEXT_STEPS = {
    "guard.denied": _DEFAULT_STEP,
    "guard.unavailable": "Run `sk8r doctor` with `--ext` and the AI tool's name.",
    "guard.invalid_reply": "Check the OpenCode plugin and hook versions.",
    "guard.never_create": "The owner can write it or change the rule.",
    "guard.protected_path": "The owner makes the change and commits it.",
    "guard.protected_guard_file": "The owner makes the change.",
    "guard.unlisted_model": "Only the owner can add it.",
    "guard.missing_model": "The owner updates the AI tool or starts a new chat.",
    "guard.unsafe_target": "Use a plain path inside the project, without links.",
    "guard.protected_command_target": "If it's needed, the owner runs it.",
    "guard.unclear_command_target": "Clarify the working directory and use a full, explicit path.",
    "guard.missing_policy": "Ask the owner to restore sk8r.toml.",
    "guard.missing_agreement": "Ask the owner to restore the agreement.",
    "guard.tampered_policy": "The owner checks staged changes with `git diff --cached` and unstaged changes with `git diff`, then commits or restores the file.",
    "guard.tampered_agreement": "The owner checks staged changes with `git diff --cached` and unstaged changes with `git diff`, then commits or restores the file.",
    "guard.invalid_policy": "Ask the owner to repair and commit sk8r.toml.",
    "guard.no_git_baseline": "The owner runs `sk8r doctor` and checks that both files are committed.",
}
_COMMAND_RULES = {
    "other_project": "another sk8r project",
    "home_folder": "the home folder or a parent",
    "project_folder": "the project folder",
    "git_history": "the project's Git history",
    "owner_managed": "owner-managed files",
    "guard_file": "a file that controls the guard",
}
_FOLDER_STEPS = {
    "unclear_folder_bash": (
        "Confirm the working directory and specify full, explicit paths, or chain `cd` with `&&`."
    ),
    "unclear_folder": "Confirm the working directory and specify full, explicit paths.",
}
_EMPTY_VAR_STEPS = {
    "possibly_empty_variable_bash": "Write `${var:?}` so the command stops when empty, or name the folder.",
    "possibly_empty_variable_powershell": "Set the variable right before this command, or name the folder.",
}


@lru_cache(maxsize=1)
def _guard_summaries() -> dict[str, str]:
    from sk8r.core.messages import MessageCatalogue

    catalogue = MessageCatalogue()
    return {
        key: catalogue.render_for_log(key)
        for key in catalogue.known_ids()
        if key.startswith("guard.")
    }


def canonical_summary(message_id: str) -> str:
    summaries = _guard_summaries()
    return summaries.get(message_id, summaries["guard.denied"])


def _collapse(text: str) -> str:
    from sk8r.core.records.models import sanitize_display_text

    return " ".join(sanitize_display_text(text).split())


def _punctuate(text: str) -> str:
    return text if text.endswith((".", "!", "?")) else f"{text}."


def safe_target(value: object) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= 240:
        return None
    normalized = unicodedata.normalize("NFC", value)
    if not 0 < len(normalized) <= 120:
        return None
    if any(
        not _SAFE_SEGMENT_RE.fullmatch(part) or part in (".", "..") or part.endswith(".")
        for part in normalized.split("/")
    ):
        return None
    return normalized


@dataclass(frozen=True)
class Refusal:
    reason: str
    next_step: str | None = None
    _: KW_ONLY
    message_id: str = "guard.denied"
    category: Literal["policy_denied", "guard_unavailable", "invalid_reply"] = "policy_denied"
    rule: str | None = None
    target: str | None = None
    agent_guidance: str = _STOP

    def __post_init__(self) -> None:
        if (
            self.rule is None
            and self.category == "policy_denied"
            and self.message_id != "guard.denied"
        ):
            object.__setattr__(self, "rule", self.message_id.removeprefix("guard."))

    def text(self, operation: str = "Action", limit: int = 600) -> str:
        summaries = _guard_summaries()
        mid = self.message_id if self.message_id in summaries else "guard.denied"
        op = _collapse(operation)[:24] or "Action"
        target = safe_target(self.target)
        if mid == "guard.never_create" and target and "/" in target:
            target = None
        label = f" for `{target}`" if target else ""
        header = f"[{mid}] {op} blocked"
        raw_step = _collapse(self.next_step or "")
        step = raw_step if 0 < len(raw_step) <= 200 else _NEXT_STEPS.get(mid, _DEFAULT_STEP)
        step = _punctuate(step)
        guidance = _collapse(self.agent_guidance) or _STOP
        if mid in ("guard.protected_path", "guard.protected_guard_file"):
            guidance = "Agent: stop, show the owner the change you'd make, and don't work around this."
        if len(guidance) > 120:
            guidance = _STOP
        tail = f" {step} {guidance}"
        if mid == "guard.protected_command_target" and self.rule in _COMMAND_RULES:
            return f"{header} to protect {_COMMAND_RULES[self.rule]}.{tail}"[:max(0, limit)]
        if len(header) + 1 + len(tail) > limit:
            step_budget = limit - len(header) - len(guidance) - 3
            if step_budget >= 4:
                step = f"{step[: step_budget - 3].rstrip()}..."
                tail = f" {step} {guidance}"
            else:
                tail = f" {guidance}"
        if len(header) + 1 + len(tail) > limit:
            return f"{header}.{tail}"[: max(0, limit)]
        budget = limit - len(header) - len(tail) - 2
        raw_reason = _collapse(self.reason)
        reason = _punctuate(raw_reason) if raw_reason else summaries[mid]
        if label and (len(reason) + len(label) <= budget or budget - len(label) >= 40):
            budget -= len(label)
        else:
            label = ""
        if budget <= 0:
            return f"{header}{label}.{tail}"
        if len(reason) > budget:
            reason = f"{reason[: budget - 3].rstrip()}..." if budget >= 4 else reason[:budget]
        return f"{header}{label}. {reason}{tail}"


def from_decision(decision: GuardDecision) -> Refusal:
    summaries = _guard_summaries()
    rule = decision.rule or decision.code
    if decision.code == "unclear_command_target" and rule.startswith("command_word:"):
        from sk8r.guard.commands.decisions import text_refusal
        from sk8r.guard.commands.wrappers import COMMAND_WORDS

        word = rule.removeprefix("command_word:")
        if word in COMMAND_WORDS:
            safe = text_refusal(word)
            return Refusal(safe.reason, safe.next_step, message_id="guard.unclear_command_target")
        rule = decision.code
    if rule in _EMPTY_VAR_STEPS:
        mid = f"guard.{decision.code}"
        if mid not in summaries:
            mid = "guard.protected_command_target"
        return Refusal(
            "A shell variable may be empty, making the command target unsafe.",
            _EMPTY_VAR_STEPS[rule],
            message_id=mid,
            rule=rule,
        )
    if decision.code == "protected_command_target" and rule in _COMMAND_RULES:
        return Refusal(
            summaries["guard.protected_command_target"],
            _NEXT_STEPS["guard.protected_command_target"],
            message_id="guard.protected_command_target",
            rule=rule,
        )
    if rule in _FOLDER_STEPS:
        return Refusal(
            "The working folder is not certain.",
            _FOLDER_STEPS[rule],
            message_id="guard.unclear_command_target",
            rule=rule,
        )
    if rule == "forbidden_path":
        rule = "unsafe_target"
    mid = f"guard.{rule}"
    if mid not in summaries:
        return Refusal(summaries["guard.denied"], _NEXT_STEPS["guard.denied"], message_id="guard.denied")
    category: Literal["policy_denied", "guard_unavailable", "invalid_reply"] = (
        "guard_unavailable"
        if mid == "guard.unavailable"
        else ("invalid_reply" if mid == "guard.invalid_reply" else "policy_denied")
    )
    return Refusal(
        summaries[mid],
        decision.policy_step() if mid == "guard.invalid_policy" else _NEXT_STEPS[mid],
        message_id=mid,
        category=category,
        rule=rule if category == "policy_denied" else None,
    )


def _recovery(error: Exception, key: str) -> str:
    from sk8r.trucks.shared.events import _GuardDiagnostic, _PathDiagnostic

    if isinstance(error, (_GuardDiagnostic, _PathDiagnostic)):
        if error.details.get("recovery") == "cwd":
            return "Confirm the working directory and provide its absolute path."
        if error.details.get("recovery") == "patch":
            return "Supply a complete patch with explicit file paths."
    return _NEXT_STEPS[key]


def from_blocked(error: Blocked, *, custom: bool = False) -> Refusal:
    from sk8r.trucks.shared.events import _GuardDiagnostic

    summaries = _guard_summaries()
    key = error.message_id if error.message_id in summaries else "guard.denied"
    if key in ("guard.unavailable", "guard.invalid_reply"):
        return Refusal(
            summaries[key],
            _NEXT_STEPS[key],
            message_id=key,
            category="guard_unavailable" if key == "guard.unavailable" else "invalid_reply",
        )
    return Refusal(
        str(error) if custom or isinstance(error, _GuardDiagnostic) else summaries[key],
        _recovery(error, key),
        message_id=key,
        target=safe_target(error.details.get("target")) if custom else None,
    )


def unsafe_target(error: Exception) -> Refusal:
    from sk8r.trucks.shared.events import _PathDiagnostic

    reason = _guard_summaries()["guard.unsafe_target"]
    if isinstance(error, SymlinkRefusedError):
        reason = "The target or a parent is a link."
    elif isinstance(error, _PathDiagnostic) and error.message_id == "guard.unsafe_target":
        reason = str(error)
    return Refusal(
        reason,
        _recovery(error, "guard.unsafe_target"),
        message_id="guard.unsafe_target",
        rule="unsafe_target",
    )


def unavailable(client: str) -> Refusal:
    safe_client = _collapse(client)
    step = (
        f"Check the hook installation and run `sk8r --ext {safe_client} doctor`."
        if _CLIENT_RE.fullmatch(safe_client)
        else _NEXT_STEPS["guard.unavailable"]
    )
    return Refusal(
        _guard_summaries()["guard.unavailable"],
        step,
        message_id="guard.unavailable",
        category="guard_unavailable",
    )
