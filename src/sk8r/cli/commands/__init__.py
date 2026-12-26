"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

from sk8r.cli.commands.commit import cmd_commit, commit_to_dict
from sk8r.cli.commands.context import cmd_context
from sk8r.cli.commands.guard import cmd_guard_check, guard_decision_to_dict
from sk8r.cli.commands.handoff import (
    cmd_handoff_close,
    cmd_handoff_latest,
    cmd_handoff_list,
    cmd_handoff_read,
    cmd_handoff_write,
    handoff_summary_to_dict,
    handoff_to_dict,
)
from sk8r.cli.commands.inspect import (
    cmd_docs_list,
    cmd_docs_read,
    cmd_doctor,
    cmd_status,
    cmd_workspace_status,
    workspace_status_to_dict,
)
from sk8r.cli.commands.mcp import cmd_mcp_serve
from sk8r.cli.commands.records import cmd_log_append, cmd_log_read, cmd_pulse_read, cmd_pulse_set
from sk8r.cli.commands.setup import (
    cmd_setup_apply,
    cmd_setup_check,
    cmd_setup_plan,
    follows_local_setup,
    resolve_setup_mode,
)
from sk8r.cli.commands.undo import (
    cmd_undo_list,
    cmd_undo_preview,
    cmd_undo_resolve,
    cmd_undo_restore,
)

__all__ = [
    "cmd_commit",
    "cmd_context",
    "cmd_docs_list",
    "cmd_docs_read",
    "cmd_doctor",
    "cmd_guard_check",
    "cmd_handoff_close",
    "cmd_handoff_latest",
    "cmd_handoff_list",
    "cmd_handoff_read",
    "cmd_handoff_write",
    "cmd_log_append",
    "cmd_log_read",
    "cmd_mcp_serve",
    "cmd_pulse_read",
    "cmd_pulse_set",
    "cmd_setup_apply",
    "cmd_setup_check",
    "cmd_setup_plan",
    "cmd_status",
    "cmd_undo_list",
    "cmd_undo_preview",
    "cmd_undo_resolve",
    "cmd_undo_restore",
    "cmd_workspace_status",
    "commit_to_dict",
    "follows_local_setup",
    "guard_decision_to_dict",
    "handoff_summary_to_dict",
    "handoff_to_dict",
    "resolve_setup_mode",
    "workspace_status_to_dict",
]
