"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import io
import os
import site
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from typing import Any, cast

from sk8r.cli.models import CliUsageError
from sk8r.core.errors import ConfirmationRequiredError, ExtensionError, Sk8rError


def _is_untrusted(candidate: Path, untrusted_roots: set[Path], trusted_prefixes: set[Path]) -> bool:
    for root in untrusted_roots:
        if (candidate == root or candidate.is_relative_to(root)) and not any(
            prefix != root
            and prefix.is_relative_to(root)
            and (candidate == prefix or candidate.is_relative_to(prefix))
            for prefix in trusted_prefixes
        ):
            return True
    return False


def trusted_search_paths(project_root: Path | None = None) -> list[str]:
    untrusted_roots = {Path.cwd().resolve(strict=False)}
    if project_root is not None:
        untrusted_roots.add(project_root.resolve(strict=False))
    trusted_prefixes = {
        Path(sys.prefix).resolve(strict=False),
        Path(sys.base_prefix).resolve(strict=False),
    }
    if getattr(site, "ENABLE_USER_SITE", False):
        user_site = site.getusersitepackages()
        if user_site:
            trusted_prefixes.add(Path(user_site).resolve(strict=False))
    trusted: list[str] = []
    seen: set[str] = set()
    for raw in sys.path:
        if raw in ("", "."):
            continue
        candidate = Path(raw).resolve(strict=False)
        if _is_untrusted(candidate, untrusted_roots, trusted_prefixes):
            continue
        norm = os.path.normcase(str(candidate))
        if norm not in seen:
            seen.add(norm)
            trusted.append(raw)
    return trusted


@contextmanager
def scoped_trusted_sys_path(
    trusted_paths: list[str], *, json_mode: bool = False
) -> Generator[None, None, None]:
    original = list(sys.path)
    sys.path[:] = trusted_paths
    try:
        if json_mode:
            with redirect_stdout(io.StringIO()):
                yield
        else:
            yield
    finally:
        sys.path[:] = original


def _safe_type_name(obj: Any) -> str:
    try:
        return str.__str__(type(obj).__name__)
    except (Exception, SystemExit):
        return "Exception"


def safe_text(value: Any, fallback: str) -> str:
    try:
        text = str.__str__(str(value))
    except (Exception, SystemExit):
        return fallback
    return text or fallback


def _safe_message_id(exc: BaseException) -> str | None:
    try:
        mid = getattr(exc, "message_id", None)
        return str.__str__(cast(str, mid)) if issubclass(type(mid), str) else None
    except (Exception, SystemExit):
        return None


def _contain_exception(
    exc: BaseException,
    label: str,
    *,
    preserve_usage: bool = True,
    prefix_detail: bool = True,
) -> Exception:
    try:
        exc_type = type(exc)
        fallback = _safe_type_name(exc)
        if issubclass(exc_type, SystemExit):
            try:
                raw_code = cast(SystemExit, exc).code
            except (Exception, SystemExit):
                code_text = fallback
            else:
                code_text = safe_text(raw_code, _safe_type_name(raw_code))
            return ExtensionError(f"sk8r: {label} called sys.exit({code_text}).")
        if issubclass(exc_type, ConfirmationRequiredError) and preserve_usage:
            return ConfirmationRequiredError(
                safe_text(exc, fallback), message_id=_safe_message_id(exc)
            )
        if issubclass(exc_type, Sk8rError):
            msg, mid = safe_text(exc, fallback), _safe_message_id(exc)
            if preserve_usage and exc_type is Sk8rError:
                return Sk8rError(msg, message_id=mid)
            return ExtensionError(msg, message_id=mid)
        if issubclass(exc_type, CliUsageError) and preserve_usage:
            return CliUsageError(safe_text(exc, fallback))
        detail = safe_text(exc, fallback)
        return ExtensionError(f"sk8r: {label} failed: {detail}" if prefix_detail else detail)
    except (Exception, SystemExit):
        return ExtensionError(f"sk8r: {label} failed.")


def run_contained(
    fn: Callable[[], Any],
    trusted_paths: list[str],
    label: str,
    *,
    json_mode: bool = False,
    preserve_usage: bool = True,
    prefix_detail: bool = True,
) -> Any:
    with scoped_trusted_sys_path(trusted_paths, json_mode=json_mode):
        try:
            return fn()
        except (Exception, SystemExit) as exc:
            raise _contain_exception(
                exc, label, preserve_usage=preserve_usage, prefix_detail=prefix_detail
            ) from None
