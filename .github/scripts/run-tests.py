"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Claude Opus 5.6, GPT-6.3 Astra
Date: 2026-12-31
Docs: src/sk8r/docs/agents.md
"""

from __future__ import annotations

import argparse
import io
import multiprocessing
import os
import sys
import time
import unittest
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
TESTS_DIR = REPO_ROOT / "tests"


def _init_worker(repo_root: str, src_dir: str, tests_dir: str) -> None:
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    inherited = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != src_dir]
    os.environ["PYTHONPATH"] = os.pathsep.join([src_dir, *inherited])
    local = [tests_dir, src_dir, repo_root]
    sys.path[:] = [*local, *(p for p in sys.path if p not in local)]
    os.chdir(repo_root)


def _comes_from(tests_dir: str, module_name: str) -> bool:
    module = sys.modules.get(module_name.split(".")[0])
    origin = getattr(module, "__file__", None)
    return origin is not None and Path(origin).resolve().is_relative_to(tests_dir)


def _run_module(module_name: str, tests_dir: str) -> tuple[str, bool, int, int, int, int, float, str]:
    started = time.perf_counter()
    stream = io.StringIO()
    loader = unittest.TestLoader()
    try:
        suite = loader.loadTestsFromName(module_name)
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)
        result = runner.run(suite)
    except SystemExit as exc:
        elapsed = time.perf_counter() - started
        return (module_name, False, 0, 0, 1, 0, elapsed, f"SystemExit({exc.code!r}) while running {module_name}\n")
    elapsed = time.perf_counter() - started
    ok = result.wasSuccessful() and result.testsRun > 0
    if ok and not _comes_from(tests_dir, module_name):
        return (module_name, False, 0, 0, 1, 0, elapsed, f"{module_name} was not loaded from {tests_dir}\n")
    return (
        module_name,
        ok,
        result.testsRun,
        len(result.failures),
        len(result.errors),
        len(result.skipped),
        elapsed,
        stream.getvalue(),
    )


def _resolve_filter(item: str, tests_root: Path) -> str:
    raw = Path(item)
    is_path = raw.suffix == ".py" or "/" in item or "\\" in item or raw.exists() or (REPO_ROOT / raw).exists()
    if is_path:
        candidates = [raw.resolve()]
        if not raw.is_absolute():
            candidates.append((REPO_ROOT / raw).resolve())
        for candidate in candidates:
            if candidate.suffix == ".py" and candidate.is_file() and candidate.is_relative_to(tests_root):
                rel = candidate.relative_to(tests_root)
                return ".".join(rel.with_suffix("").parts)
        raise ValueError(
            f"Test path must be an existing .py file inside {tests_root}: {item} "
            f"(run from {REPO_ROOT} or pass a path under tests/)"
        )
    return item


def _discover_modules(filters: list[str], tests_dir: Path) -> list[str]:
    tests_root = tests_dir.resolve()
    if filters:
        return [_resolve_filter(item, tests_root) for item in filters]
    paths = sorted(
        tests_root.rglob("test*.py"),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    return [".".join(p.relative_to(tests_root).with_suffix("").parts) for p in paths]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run sk8r unittest modules in parallel.")
    parser.add_argument("-j", "--jobs", type=int, default=min(os.cpu_count() or 1, 8))
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--tests-dir", type=Path, default=TESTS_DIR)
    parser.add_argument("modules", nargs="*")
    args = parser.parse_args(argv)

    tests_dir = args.tests_dir.resolve()
    try:
        modules = _discover_modules(args.modules, tests_dir)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if not modules:
        print("No test modules found.", file=sys.stderr)
        return 1

    workers = max(1, min(args.jobs, len(modules)))
    started = time.perf_counter()
    total_tests = total_fail = total_err = total_skip = 0
    failed_outputs: list[tuple[str, str]] = []
    reported_ok: set[str] = set()
    timings: list[tuple[float, str]] = []

    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=ctx,
        initializer=_init_worker,
        initargs=(str(REPO_ROOT), str(SRC_DIR), str(tests_dir)),
    ) as pool:
        future_map = {pool.submit(_run_module, name, str(tests_dir)): name for name in modules}
        for future in as_completed(future_map):
            name = future_map[future]
            try:
                mod, ok, ran, fail, err, skip, elapsed, output = future.result()
            except (BrokenProcessPool, SystemExit, OSError, RuntimeError) as exc:
                total_err += 1
                failed_outputs.append((name, f"Worker failed for {name}: {exc!r}\n"))
                continue
            total_tests += ran
            total_fail += fail
            total_err += err
            total_skip += skip
            timings.append((elapsed, mod))
            if not ok:
                msg = output if output.strip() else f"{mod}: ran {ran} tests without success\n"
                failed_outputs.append((mod, msg))
            else:
                reported_ok.add(mod)
                if args.verbose:
                    print(f"ok  {elapsed:5.2f}s  {mod} ({_plural(ran, 'test')})")

    failed_names = {mod for mod, _ in failed_outputs}
    for mod in sorted(set(modules) - reported_ok - failed_names):
        total_err += 1
        failed_outputs.append((mod, f"{mod}: did not report a result\n"))

    wall = time.perf_counter() - started
    for mod, output in sorted(failed_outputs):
        print(f"\n=== FAIL: {mod} ===", file=sys.stderr)
        print(output.rstrip(), file=sys.stderr)

    passed = not failed_outputs and reported_ok == set(modules)
    status = "OK" if passed else f"FAILED (failures={total_fail}, errors={total_err})"
    print(
        f"Ran {_plural(total_tests, 'test')} ({total_skip} skipped) across {_plural(len(modules), 'file')} "
        f"in {wall:.2f}s using {_plural(workers, 'worker')} - {status}"
    )
    if args.verbose and timings:
        slowest = ", ".join(f"{mod} {dur:.2f}s" for dur, mod in sorted(timings, reverse=True)[:5])
        print(f"Slowest: {slowest}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
