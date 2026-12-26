"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse

from sk8r.cli.models import CliUsageError
from sk8r.core.project import Project
from sk8r.mcp import serve_stdio


def cmd_mcp_serve(args: argparse.Namespace) -> int:
    if not args.project.is_dir():
        raise CliUsageError(f"Project path is not an existing directory: {args.project}")
    project = Project.open(
        args.project,
        state_dir=args.state_dir,
        local_mode=True if args.local else None,
    )
    return serve_stdio(project)
