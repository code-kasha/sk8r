"""Read the session-start Pulse within a deadline, without scanning status or chat history."""

from __future__ import annotations

import stat
import tomllib
from functools import cache, partial
from pathlib import Path, PurePosixPath

from sk8r import pulse
from sk8r.config import CONFIG_FILE, parse_config
from sk8r.git import read_git as _git
from sk8r.paths import resolve_inside
from sk8r.plan import join_plans, parse_plan

_READ_BYTES = 256 * 1024


class PulseSourceError(ValueError):
    """A file needed to read a configured Pulse is missing."""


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


def _committed(
    root: Path, deadline: float, revision: str, names: list[str], *, trust: bool = False
) -> list[bytes | None]:
    requests = "".join(f"{revision}:{name}\n" for name in names).encode()
    if requests.count(b"\n") != len(names):
        raise ValueError("line breaks in Git object names are unsupported by this hook")
    raw = _git(root, deadline, ["cat-file", "--batch"], stdin=requests, trust=trust)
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


def read_pulse(root: Path, deadline: float, *, require_plan: bool = False, trust: bool = False) -> pulse.Pulse | None:
    """Read the working plan on the records branch and the committed plan elsewhere.

    ``trust`` is for a project Git refuses because another account owns it; see ``read_git``.
    """
    read = partial(_git, trust=trust)
    local = _working_file(root, PurePosixPath(CONFIG_FILE))
    raw = read(root, deadline, ["for-each-ref", "--format=%(refname)%00%(HEAD)%00%(objectname)", "refs/heads/"])
    refs = {}
    branch = ""
    for row in raw.decode().splitlines():
        ref, head, revision = row.split("\0")
        name = ref.removeprefix("refs/heads/")
        refs[name] = revision
        if head == "*":
            branch = name
    if not branch:
        branch = read(root, deadline, ["symbolic-ref", "--quiet", "--short", "HEAD"], optional=True).decode().strip()
    tables = tomllib.loads(local.decode()) if local else {}
    records = tables.get("project", {}).get("records_branch") or next(
        (name for name in ("main", "master", branch) if name in refs), branch
    )
    if not records:
        return None
    working = branch == records and local is not None
    tip = refs.get(records)
    if not working:
        (recorded,) = _committed(root, deadline, tip, [CONFIG_FILE], trust=trust) if tip else (None,)
        if recorded is None:
            if require_plan and tables.get("plan", {}).get("pulse"):
                raise PulseSourceError(f"missing {CONFIG_FILE} on the records branch")
            return None
        tables = tomllib.loads(recorded.decode())
    if not require_plan and not tables.get("plan", {}).get("pulse"):
        return None
    config = parse_config(tables, source=root / CONFIG_FILE)
    if not config.pulse:
        return None
    paths = config.project.plans
    if working:
        files = [_working_file(root, path) for path in paths]
    else:
        assert tip is not None
        files = _committed(root, deadline, tip, [str(path) for path in paths], trust=trust)
    if require_plan:
        for path, raw in zip(paths, files, strict=True):
            if raw is None:
                raise PulseSourceError(f"missing plan file: {path}")
    elif any(raw is None for raw in files[1:]):
        return None
    texts = [(raw or b"").decode() for raw in files]
    template = join_plans([(str(path), parse_plan(text, config)) for path, text in zip(paths, texts, strict=True)])

    def git_text(args: list[str], directory: Path) -> str:
        return read(directory, deadline, args).decode()

    @cache
    def work_state(name: str) -> str:
        return pulse.branch_state(root, name, records, refs=refs, git=git_text)

    return pulse.judge(root, config, template, texts[0], records, work_state=work_state)
