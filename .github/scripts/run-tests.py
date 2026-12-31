"""
Written by: Gemini 4 Neon
Reviewed by: Claude Opus 5.6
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
    existing = os.environ.get("PYTHONPATH", "")
    parts = [p for p in existing.split(os.pathsep) if p] if existing else []
    if src_dir not in parts:
        os.environ["PYTHONPATH"] = os.pathsep.join([src_dir, *parts])
    for entry in (tests_dir, repo_root, src_dir):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    os.chdir(repo_root)


def _run_module(module_name: str) -> tuple[str, bool, int, int, int, int, float, str]:
    started = time.perf_counter()
    stream = io.StringIO()
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName(module_name)
    runner = unittest.TextTestRunner(stream=stream, verbosity=1)
    result = runner.run(suite)
    elapsed = time.perf_counter() - started
    ok = result.wasSuccessful() and result.testsRun > 0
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


def _discover_modules(filters: list[str]) -> list[str]:
    if filters:
        modules: list[str] = []
        for item in filters:
            candidate = Path(item)
            if candidate.suffix == ".py":
                rel = candidate.resolve().relative_to(TESTS_DIR.resolve())
                modules.append(".".join(rel.with_suffix("").parts))
            else:
                modules.append(item)
        return modules
    paths = sorted(
        TESTS_DIR.rglob("test*.py"),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    return [".".join(p.relative_to(TESTS_DIR).with_suffix("").parts) for p in paths]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run sk8r unittest modules in parallel.")
    parser.add_argument("-j", "--jobs", type=int, default=min(os.cpu_count() or 1, 8))
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("modules", nargs="*")
    args = parser.parse_args(argv)

    modules = _discover_modules(args.modules)
    if not modules:
        print("No test modules found.", file=sys.stderr)
        return 1

    workers = max(1, min(args.jobs, len(modules)))
    started = time.perf_counter()
    total_tests = total_fail = total_err = total_skip = 0
    failed_outputs: list[tuple[str, str]] = []
    timings: list[tuple[float, str]] = []

    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=ctx,
        initializer=_init_worker,
        initargs=(str(REPO_ROOT), str(SRC_DIR), str(TESTS_DIR)),
    ) as pool:
        future_map = {pool.submit(_run_module, name): name for name in modules}
        for future in as_completed(future_map):
            name = future_map[future]
            try:
                mod, ok, ran, fail, err, skip, elapsed, output = future.result()
            except (BrokenProcessPool, OSError, RuntimeError) as exc:
                total_err += 1
                failed_outputs.append((name, f"Worker crashed for {name}: {exc!r}\n"))
                continue
            total_tests += ran
            total_fail += fail
            total_err += err
            total_skip += skip
            timings.append((elapsed, mod))
            if not ok:
                msg = output if output.strip() else f"{mod}: ran {ran} tests without success\n"
                failed_outputs.append((mod, msg))
            elif args.verbose:
                print(f"ok  {elapsed:5.2f}s  {mod} ({ran} tests)")

    wall = time.perf_counter() - started
    for mod, output in sorted(failed_outputs):
        print(f"\n=== FAIL: {mod} ===", file=sys.stderr)
        print(output.rstrip(), file=sys.stderr)

    status = "OK" if not failed_outputs else f"FAILED (failures={total_fail}, errors={total_err})"
    print(
        f"Ran {total_tests} tests ({total_skip} skipped) across {len(modules)} files "
        f"in {wall:.2f}s using {workers} workers - {status}"
    )
    if args.verbose and timings:
        slowest = ", ".join(f"{mod} {dur:.2f}s" for dur, mod in sorted(timings, reverse=True)[:5])
        print(f"Slowest: {slowest}")
    return 0 if not failed_outputs else 1


if __name__ == "__main__":
    raise SystemExit(main())
