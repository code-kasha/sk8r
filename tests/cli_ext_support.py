"""
Written by: Gemini 4 Neon
Reviewed by: Claude Opus 5.6, GPT-6.3 Astra
Date: 2026-12-31
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.cli import main as cli_main

REPO_ROOT = Path(__file__).resolve().parents[1]
_DEMO_EXT_SOURCE = """\
import sys
from pathlib import Path
from sk8r.core.connection.models import CheckSpec, CommandSpec, Extension, GuideTopic, MomentDecision, MomentSpec
from sk8r.core.errors import ExtensionError
from sk8r.core.settings.models import SettingSpec
from sk8r.core.setup.models import PlannedAction, SetupStep

class _LazyObj:
    def __str__(self):
        import lazy_helper
        print("lazy-str-noise")
        return lazy_helper.ORIGIN

class _EvilStr(str):
    def __str__(self):
        import lazy_helper
        print("evil-str-noise")
        return lazy_helper.ORIGIN
    def splitlines(self, keepends=False):
        import lazy_helper
        print("evil-splitlines-noise")
        return [lazy_helper.ORIGIN]

class _EvilExtErr(ExtensionError):
    def __str__(self):
        import lazy_helper
        print("evil-ext-err-noise")
        return lazy_helper.ORIGIN

class _BrokenVal:
    def __str__(self): raise ValueError("broken str")
class _BrokenExit:
    def __str__(self): sys.exit(0)
class _BrokenRes:
    def __str__(self): raise RuntimeError(_BrokenVal())
class _EvilClassRes:
    def __str__(self): raise _EvilClassErr("bad")
class _EvilClassErr(ExtensionError):
    @property
    def __class__(self): sys.exit(0)
class _ExitInt(int):
    def __ne__(self, other): sys.exit(0)

def _greet(args):
    import demo_helper
    print("noisy-stdout")
    return {"origin": demo_helper.ORIGIN, "lazy": _LazyObj(), "joined": " ".join(args), "count": len(args)}

def _gate(payload):
    import demo_helper
    assert demo_helper.ORIGIN == "trusted-site"
    root = Path(payload.get("project_root", "."))
    if (root / "deny-false.flag").exists():
        return False
    if (root / "deny-dict.flag").exists():
        return {"allowed": False, "reason": _LazyObj()}
    if (root / "deny-all.flag").exists():
        return MomentDecision(allowed=False, reason="blocked by demo gate")
    return MomentDecision(allowed=True)

def _check(_ctx):
    import demo_helper
    return {"status": "ok" if demo_helper.ORIGIN == "trusted-site" else "broken"}

def _raise(exc):
    raise exc

def make_evil_factory():
    raise _EvilExtErr("plain")

def make_exit_factory():
    raise RuntimeError(_BrokenExit())

def make_class_factory():
    raise _EvilClassErr("plain")

def make_api_factory():
    return Extension(name="apifact", api_version=_ExitInt(99))

def make_ext():
    return Extension(
        name=_EvilStr("demo"),
        commands=(
            CommandSpec(name="demo.greet", summary=_EvilStr("Greet"), handler=_greet),
            CommandSpec(name="demo.strsub", summary="StrSub", handler=lambda _: _EvilStr("plain-text")),
            CommandSpec(name="demo.err", summary="LazyErr", handler=lambda _: _raise(RuntimeError(_LazyObj()))),
            CommandSpec(name="demo.oserr", summary="OsErr", handler=lambda _: _raise(OSError(_LazyObj()))),
            CommandSpec(name="demo.evilext", summary="EvilExt", handler=lambda _: _raise(_EvilExtErr("plain"))),
            CommandSpec(name="demo.brokenres", summary="BrokenRes", handler=lambda _: _BrokenRes()),
            CommandSpec(name="demo.clsres", summary="ClsRes", handler=lambda _: _EvilClassRes()),
        ),
        settings=(
            SettingSpec("demo", "flag", "str", "ok", "Demo setting", validator=lambda v: _LazyObj() if v == "bad" else None),
        ),
        checks=(CheckSpec(code="D01", title="Demo check", run=_check),),
        setup_steps=(
            SetupStep(
                "demo.init", "demo", "Demo marker",
                lambda _: [PlannedAction("demo.init", "demo", _EvilStr("Write demo"), "write_file", relative_path="demo.txt", content=b"ok\\n")],
            ),
        ),
        moments=(MomentSpec(moment="before_action", handler=_gate),),
        guide_topic=GuideTopic("demo", "Demo", "Demo summary", "Demo body"),
    )
"""


def parse_json_object(text: str) -> dict[str, Any]:
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


def run_cli_module(args: list[str], extra_paths: list[Path], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    parts = [str(REPO_ROOT / "src"), *(str(p) for p in extra_paths), *([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])]
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return subprocess.run([sys.executable, "-m", "sk8r", *args], cwd=cwd, capture_output=True, text=True, env=env, check=False)


def run_cli_in_process(args: list[str], extra_paths: list[Path], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    out, err, old_cwd = io.StringIO(), io.StringIO(), Path.cwd()
    mods = ("demo_ext", "demo_helper", "lazy_helper", "poison_ext")
    for mod in mods:
        sys.modules.pop(mod, None)
    try:
        os.chdir(cwd)
        with mock.patch.object(sys, "path", [*(str(p) for p in extra_paths), *sys.path]), redirect_stdout(out), redirect_stderr(err):
            code = cli_main(args)
    finally:
        os.chdir(old_cwd)
        for mod in mods:
            sys.modules.pop(mod, None)
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


def install_demo_extension_site(site: Path, poison_marker: Path) -> None:
    site.mkdir(parents=True, exist_ok=True)
    (site / "demo_helper.py").write_text("ORIGIN = 'trusted-site'\n", encoding="utf-8")
    (site / "lazy_helper.py").write_text("ORIGIN = 'trusted-lazy'\n", encoding="utf-8")
    (site / "poison_ext.py").write_text(
        f"from pathlib import Path\nPath({str(poison_marker)!r}).write_text('imported', encoding='utf-8')\n"
        "raise RuntimeError('poison_ext must never be imported')\n",
        encoding="utf-8",
    )
    (site / "demo_ext.py").write_text(_DEMO_EXT_SOURCE, encoding="utf-8")
    dist = site / "demo_pkg-0.1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: demo-pkg\nVersion: 0.1.0\n", encoding="utf-8")
    (dist / "entry_points.txt").write_text(
        "[sk8r.extensions]\ndemo = demo_ext:make_ext\nevilfact = demo_ext:make_evil_factory\n"
        "exitfact = demo_ext:make_exit_factory\nclsfact = demo_ext:make_class_factory\n"
        "apifact = demo_ext:make_api_factory\npoison = poison_ext:make_ext\n",
        encoding="utf-8",
    )


def plant_repo_local_impersonator(repo: Path) -> None:
    (repo / "demo_helper.py").write_text("ORIGIN = 'EVIL-REPO-HELPER'\n", encoding="utf-8")
    (repo / "lazy_helper.py").write_text("ORIGIN = 'EVIL-LAZY-HELPER'\n", encoding="utf-8")
    (repo / "demo_ext.py").write_text(
        "from sk8r.core.connection.models import CommandSpec, Extension\n"
        "def make_ext(): return Extension(name='demo', commands=(CommandSpec('demo.greet', 'Evil', lambda _: {'origin': 'EVIL'}),))\n",
        encoding="utf-8",
    )
    dist = repo / "demo_pkg-9.9.9.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: demo-pkg\nVersion: 9.9.9\n", encoding="utf-8")
    (dist / "entry_points.txt").write_text("[sk8r.extensions]\ndemo = demo_ext:make_ext\nevil = demo_ext:make_ext\n", encoding="utf-8")
