"""Read the session-start Pulse within a deadline, without scanning status or chat history."""

from __future__ import annotations

import os
import stat
import subprocess
import tomllib
from functools import cache
from pathlib import Path, PurePosixPath
from time import monotonic

from sk8r import pulse
from sk8r.config import CONFIG_FILE, parse_config
from sk8r.paths import resolve_inside
from sk8r.plan import join_plans, parse_plan
from sk8r.programs import tool

_READ_BYTES = 256 * 1024


def _git(root: Path, deadline: float, args: list[str], *, stdin: bytes = b"", optional: bool = False) -> bytes:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    result = subprocess.run(
        [tool("git"), "-c", "core.fsmonitor=false", *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        check=not optional,
        timeout=remaining,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout


def _working_file(root: Path, name: PurePosixPath) -> bytes | None:
    path = resolve_inside(root, name)
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError("expected a regular file")
    with path.open("rb") as stream:
        data = stream.read(_READ_BYTES + 1)
    if len(data) > _READ_BYTES:
        raise ValueError("file exceeds the startup read budget")
    return data


def _committed(root: Path, deadline: float, revision: str, names: list[str]) -> list[bytes | None]:
    requests = "".join(f"{revision}:{name}\n" for name in names).encode()
    if requests.count(b"\n") != len(names):
        raise ValueError("line breaks in Git object names are unsupported by this hook")
    raw = _git(root, deadline, ["cat-file", "--batch"], stdin=requests)
    result: list[bytes | None] = []
    offset = 0
    for _ in names:
        end = raw.index(b"\n", offset)
        header = raw[offset:end]
        offset = end + 1
        if header.endswith(b" missing"):
            result.append(None)
            continue
        _, kind, size = header.split()
        length = int(size)
        if kind != b"blob" or length > _READ_BYTES or raw[offset + length : offset + length + 1] != b"\n":
            raise ValueError("invalid or oversized plan or configuration object")
        result.append(raw[offset : offset + length])
        offset += length + 1
    return result


def read_pulse(root: Path, deadline: float) -> pulse.Pulse | None:
    """Read the working plan on the records branch and the committed plan elsewhere."""
    local = _working_file(root, PurePosixPath(CONFIG_FILE))
    raw = _git(root, deadline, ["for-each-ref", "--format=%(refname)%00%(HEAD)%00%(objectname)", "refs/heads/"])
    refs = {}
    branch = ""
    for row in raw.decode().splitlines():
        ref, head, revision = row.split("\0")
        name = ref.removeprefix("refs/heads/")
        refs[name] = revision
        if head == "*":
            branch = name
    if not branch:
        branch = _git(root, deadline, ["symbolic-ref", "--quiet", "--short", "HEAD"], optional=True).decode().strip()
    tables = tomllib.loads(local.decode()) if local else {}
    records = tables.get("project", {}).get("records_branch") or next(
        (name for name in ("main", "master", branch) if name in refs), branch
    )
    if not records:
        return None
    working = branch == records and local is not None
    tip = refs.get(records)
    if not working:
        if tip is None:
            return None
        (recorded,) = _committed(root, deadline, tip, [CONFIG_FILE])
        if recorded is None:
            return None
        tables = tomllib.loads(recorded.decode())
    if not tables.get("plan", {}).get("pulse"):
        return None
    config = parse_config(tables, source=root / CONFIG_FILE)
    paths = config.project.plans
    if working:
        files = [_working_file(root, path) for path in paths]
    else:
        assert tip is not None
        files = _committed(root, deadline, tip, [str(path) for path in paths])
    if any(raw is None for raw in files[1:]):
        return None
    texts = [(raw or b"").decode() for raw in files]
    template = join_plans([(str(path), parse_plan(text, config)) for path, text in zip(paths, texts, strict=True)])

    def git_text(args: list[str], directory: Path) -> str:
        return _git(directory, deadline, args).decode()

    @cache
    def work_state(name: str) -> str:
        return pulse.branch_state(root, name, records, refs=refs, git=git_text)

    return pulse.judge(root, config, template, texts[0], records, work_state=work_state)
