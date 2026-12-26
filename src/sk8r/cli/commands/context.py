"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse

from sk8r.cli.format import emit_output
from sk8r.cli.models import EXIT_OK, CliUsageError
from sk8r.context import (
    ContextOptions,
    build_project_context,
    context_to_dict,
    format_context_lines,
    validate_context_options,
)
from sk8r.core.project import Project


def cmd_context(project: Project, args: argparse.Namespace) -> int:
    try:
        options = validate_context_options(
            ContextOptions(
                log_limit=args.log_limit,
                handoff_limit=args.handoff_limit,
                health_limit=args.health_limit,
                include_health=not bool(args.no_health),
                to_actor=args.to_actor,
            )
        )
    except ValueError as exc:
        raise CliUsageError(str(exc)) from exc
    brief = build_project_context(project, options=options)
    emit_output(format_context_lines(brief), context_to_dict(brief), as_json=args.json)
    return EXIT_OK
