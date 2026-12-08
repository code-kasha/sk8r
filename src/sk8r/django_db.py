"""Recognize a narrow, static subset of Django settings for local SQLite setup."""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from pathlib import Path

from sk8r.appenv import parse
from sk8r.safewrite import SafeWriteError, read_regular

SQLITE = "django.db.backends.sqlite3"
MIGRATE = ("manage.py", "migrate", "--noinput")
_OVERRIDES = {"DJANGO_SETTINGS_MODULE", "DATABASE_URL", "DATABASE_NAME"}


@dataclass(frozen=True)
class LocalDatabase:
    """The approved database path and the settings files that supplied it."""

    path: Path
    settings: tuple[Path, ...]


class _Unknown(ValueError):
    """The settings cannot be determined from supported static forms."""


def _read(folder: Path, source: Path) -> ast.Module:
    path = source.resolve()
    if not path.is_relative_to(folder) or not path.is_file() or path.stat().st_size > 512 * 1024:
        raise _Unknown
    return ast.parse(path.read_text(encoding="utf-8-sig"))


def _overrides(folder: Path) -> set[str]:
    values = read_regular(folder / ".env")
    return set(os.environ) | set(parse(values or b""))


def _module_name(tree: ast.Module) -> str:
    choices = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func) == "os.environ.setdefault"
            and len(node.args) == 2
            and isinstance(key := node.args[0], ast.Constant)
            and key.value == "DJANGO_SETTINGS_MODULE"
            and isinstance(value := node.args[1], ast.Constant)
            and isinstance(value.value, str)
        ):
            choices.add(value.value)
    if len(choices) != 1:
        raise _Unknown
    return choices.pop()


def _path(node: ast.expr, names: dict[str, Path], overrides: set[str]) -> Path:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
        return Path(node.value)
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        return _path(node.value, names, overrides).parent
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _path(node.left, names, overrides) / _path(node.right, names, overrides)
    if isinstance(node, ast.Call) and not node.keywords:
        func = ast.unparse(node.func)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "resolve" and not node.args:
            return _path(node.func.value, names, overrides)
        if func in ("Path", "os.path.abspath", "os.path.dirname") and len(node.args) == 1:
            value = _path(node.args[0], names, overrides)
            return value.parent if func == "os.path.dirname" else value
        if func == "os.path.join" and node.args:
            return Path(*(_path(arg, names, overrides) for arg in node.args))
        if (
            func in ("os.environ.get", "os.getenv")
            and len(node.args) == 2
            and isinstance(key := node.args[0], ast.Constant)
            and isinstance(key.value, str)
            and key.value not in overrides
        ):
            return _path(node.args[1], names, overrides)
    raise _Unknown


def _literal_dict(node: ast.expr, keys: set[str]) -> dict[str, ast.expr]:
    if not isinstance(node, ast.Dict):
        raise _Unknown
    result = {}
    for key, value in zip(node.keys, node.values, strict=True):
        if (
            not isinstance(key, ast.Constant)
            or not isinstance(key.value, str)
            or key.value not in keys
            or key.value in result
        ):
            raise _Unknown
        result[key.value] = value
    return result


def _module_file(folder: Path, module: str) -> tuple[Path, tuple[str, ...]]:
    parts = tuple(module.split("."))
    if any(not part.isidentifier() for part in parts):
        raise _Unknown
    base = folder.joinpath(*parts)
    path = base.with_suffix(".py")
    package = base / "__init__.py"
    return (package, parts) if package.is_file() else (path, parts[:-1])


def _star_module(node: ast.ImportFrom, package: tuple[str, ...]) -> str:
    if not node.level:
        return node.module or ""
    if node.level > len(package):
        raise _Unknown
    return ".".join((*package[: len(package) - node.level + 1], node.module or ""))


def _star(node: ast.AST) -> bool:
    return isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names)


class _Settings:
    def __init__(self, folder: Path, overrides: set[str]) -> None:
        self.folder = folder
        self.overrides = overrides
        self.sources: dict[Path, None] = {}

    def read(self, module: str, parents: tuple[str, ...] = ()) -> tuple[Path | None, dict[str, Path]]:
        if module in parents or len(parents) >= 10:
            raise _Unknown
        source, package = _module_file(self.folder, module)
        tree = _read(self.folder, source)
        self.sources[source] = None
        return self.statements(tree.body, package, (*parents, module), {"__file__": source}, None)

    def statements(
        self,
        nodes: list[ast.stmt],
        package: tuple[str, ...],
        parents: tuple[str, ...],
        names: dict[str, Path],
        database: Path | None,
    ) -> tuple[Path | None, dict[str, Path]]:
        for node in nodes:
            if isinstance(node, ast.ImportFrom) and _star(node):
                imported, paths = self.read(_star_module(node, package), parents)
                if imported is not None:
                    database = imported
                names.update({key: value for key, value in paths.items() if key != "__file__"})
            elif (
                isinstance(node, ast.Try)
                and len(node.body) == 1
                and isinstance(star := node.body[0], ast.ImportFrom)
                and _star(star)
                and not node.orelse
                and not node.finalbody
                and len(node.handlers) == 1
                and isinstance(handler := node.handlers[0].type, ast.Name)
                and handler.id == "ImportError"
                and all(isinstance(statement, ast.Pass) for statement in node.handlers[0].body)
            ):
                optional, _ = _module_file(self.folder, _star_module(star, package))
                self.sources[optional] = None
                if optional.exists() or optional.is_symlink():
                    database, names = self.statements(node.body, package, parents, names, database)
            elif isinstance(node, ast.If) and ast.unparse(node.test) == "'DATABASE_URL' in os.environ":
                if "DATABASE_URL" in self.overrides:
                    raise _Unknown
                database, names = self.statements(node.orelse, package, parents, names, database)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if len(targets) == 1 and isinstance(target := targets[0], ast.Name):
                    if target.id == "DATABASES":
                        default = _literal_dict(node.value, {"default"}).get("default")
                        if default is None:
                            raise _Unknown
                        settings = _literal_dict(default, {"ENGINE", "NAME"})
                        engine, name = settings.get("ENGINE"), settings.get("NAME")
                        if not isinstance(engine, ast.Constant) or engine.value != SQLITE or name is None:
                            raise _Unknown
                        database = _path(name, names, self.overrides)
                    else:
                        try:
                            names[target.id] = _path(node.value, names, self.overrides)
                        except _Unknown:
                            names.pop(target.id, None)
                    continue
                if any(isinstance(part, ast.Name) and part.id == "DATABASES" for part in ast.walk(node)):
                    raise _Unknown
            elif any(
                _star(part) or (isinstance(part, ast.Name) and part.id == "DATABASES")
                for part in ast.walk(node)
                if isinstance(part, (ast.stmt, ast.Name))
            ):
                raise _Unknown
        return database, names


def local_database(folder: Path) -> LocalDatabase | None:
    """Find an unambiguous SQLite file inside the Django folder without running project code."""
    try:
        folder = folder.resolve()
        manage = folder / "manage.py"
        env = _overrides(folder)
        if env & _OVERRIDES:
            return None
        settings = _Settings(folder, env)
        database, _ = settings.read(_module_name(_read(folder, manage)))
        if database is None or str(database) == ":memory:" or str(database).startswith("file:"):
            return None
        path = folder / database
        if not path.is_relative_to(folder):
            return None
        path = path.resolve()
        if path == folder or not path.is_relative_to(folder) or (path.exists() and not path.is_file()):
            return None
        return LocalDatabase(path, (manage, *settings.sources))
    except (OSError, RuntimeError, ValueError, SafeWriteError, SyntaxError):
        return None


# Called only inside the approved Django execution. Intercept the standard manage.py entry
# point, so the exact same Django settings instance is checked and then used for migrate.
GUARDED_MIGRATE = """\
import runpy
import sys
from pathlib import Path
from django.conf import settings
from django.core import management
from django.db.backends.base.base import BaseDatabaseWrapper

expected = Path(sys.argv[1])
sys.argv = sys.argv[2:]
run = management.execute_from_command_line
connect = BaseDatabaseWrapper.connect
called = False

def guard(db):
    folder = Path.cwd().resolve()
    raw = db.get('NAME')
    if db.get('ENGINE') != 'django.db.backends.sqlite3' or not raw or db.get('OPTIONS'):
        raise SystemExit('Expected one local SQLite database. Set up the database and run manage.py migrate manually.')
    name = folder / Path(raw)
    if not name.is_relative_to(folder) or name.resolve() != expected:
        raise SystemExit('The SQLite file does not match the approved project path. Review the Django settings.')
    for suffix in ('', '-journal', '-wal', '-shm'):
        candidate = Path(str(expected) + suffix)
        if (candidate.resolve() != candidate or candidate.is_symlink()
                or (candidate.exists() and (not candidate.is_file() or candidate.stat().st_nlink != 1))):
            raise SystemExit('The approved SQLite file or a sidecar is linked or is not a regular file.')

def connect_local(connection):
    if connection.alias != 'default':
        raise SystemExit('Guarded SQLite setup uses only the default database.')
    guard(connection.settings_dict)
    return connect(connection)

def migrate(argv):
    global called
    databases = settings.DATABASES
    if set(databases) != {'default'}:
        raise SystemExit('Guarded SQLite setup uses only the default database.')
    guard(databases['default'])
    if list(argv[1:]) != ['migrate', '--noinput']:
        raise SystemExit('Expected manage.py migrate --noinput.')
    called = True
    run(argv)

management.execute_from_command_line = migrate
BaseDatabaseWrapper.connect = connect_local
runpy.run_path(sys.argv[0], run_name='__main__')
if not called:
    raise SystemExit('manage.py did not invoke Django through its standard command entry point.')
"""
