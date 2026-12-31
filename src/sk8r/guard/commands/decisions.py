"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from sk8r.guard.models import GuardDecision


def stop_decision(reason: str, target: str, *, rule: str | None = None) -> GuardDecision:
    step = (
        "Leave protected project files and Git history untouched, "
        "or ask the user to run this command."
    )
    return GuardDecision(False, "protected_command_target", reason, next_step=step, target_path=target, rule=rule)


def unclear_decision(
    reason: str, target: str = "", *, step: str = "Write the command again with the full, explicit path."
) -> GuardDecision:
    return GuardDecision(
        False, "unclear_command_target", reason,
        next_step=step, target_path=target or None,
    )


def text_refusal(word: str) -> GuardDecision:
    return GuardDecision(
        False, "unclear_command_target", f"The word `{word}` in this command's text looks like a command.",
        next_step="Run a delete or move as its own command with a clear path. "
        "If this is only text, rephrase it or ask the owner to run the command.",
        rule=f"command_word:{word}",
    )


def unclear_folder_decision(target: str, *, shell: str = "bash") -> GuardDecision:
    step = (
        "Name the folder: `Remove-Item build/*`. In PowerShell 7, `Set-Location build && Remove-Item *` works too."
        if shell == "powershell"
        else "Use `cd build && rm -rf *`, or name the folder: `rm -rf build/*`."
    )
    rule = "unclear_folder_bash" if shell == "bash" else "unclear_folder"
    return GuardDecision(
        False, "unclear_command_target", f"The working folder is not certain for `{target}`.",
        next_step=step, target_path=target, rule=rule,
    )
