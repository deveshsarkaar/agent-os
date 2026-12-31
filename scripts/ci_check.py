#!/usr/bin/env python3
"""One-command CI gate for agent-os: import check + ruff + full pytest.

    python scripts/ci_check.py                 # all three steps
    python scripts/ci_check.py --skip-tests    # imports + ruff only
    python scripts/ci_check.py -- -k voice     # extra args go to pytest

Exit code is 0 only when every step that ran passed, 1 otherwise, so CI
(or a human) can trust ``$?``. A missing pytest/ruff is a failed step,
never a silent skip: both are pinned in requirements.txt.

The import step imports every module under ``app/`` in a subprocess, so a
module that only breaks when imported on its own (missing dependency,
import-time side effect) fails here instead of in production. Use
``--skip-prefix app.integrations.adapters.`` to leave a subtree out.
Stdlib only; no network, no secrets.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUFF_PATHS = ("app", "tests", "scripts", "deploy")


@dataclass
class Step:
    name: str
    ok: bool
    detail: str = ""
    seconds: float = 0.0


def discover_modules(root: Path, skip_prefixes: tuple[str, ...] = ()) -> list[str]:
    """Every importable module name under ``root/app``, sorted."""
    app_dir = root / "app"
    modules = []
    for path in sorted(app_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(root).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        name = ".".join(parts)
        if any(name == p.rstrip(".") or name.startswith(p) for p in skip_prefixes):
            continue
        modules.append(name)
    return modules


def import_failures(modules: list[str]) -> list[tuple[str, str]]:
    """Import each module; return ``(module, error)`` for the ones that fail."""
    failures = []
    for name in modules:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - report, do not crash the gate
            failures.append((name, "%s: %s" % (type(exc).__name__, exc)))
    return failures


def _env(root: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    # Import-time app code expects these; never override a real environment.
    env.setdefault("DEMO_MODE", "1")
    env.setdefault("JWT_SECRET", "ci-check")
    if "DATABASE_URL" not in env:
        env["DATABASE_URL"] = "sqlite:///" + str(
            Path(tempfile.gettempdir()) / "agentos-ci-check.db")
    return env


def run_step(name: str, argv: list[str], root: Path) -> Step:
    print("\n=== %s: %s" % (name, " ".join(argv)), flush=True)
    started = time.monotonic()
    proc = subprocess.run(argv, cwd=root, env=_env(root))
    seconds = time.monotonic() - started
    ok = proc.returncode == 0
    return Step(name, ok, "exit %d" % proc.returncode, seconds)


def tool_step(name: str, module: str, argv: list[str], root: Path) -> Step:
    if importlib.util.find_spec(module) is None:
        print("\n=== %s: %s is not installed" % (name, module), flush=True)
        return Step(name, False,
                    "%s missing - pip install -r requirements.txt" % module)
    return run_step(name, argv, root)


def summarise(steps: list[Step]) -> int:
    print("\n=== CI summary")
    for step in steps:
        print("  %-8s %s  (%s, %.1fs)" % (
            "PASS" if step.ok else "FAIL", step.name, step.detail, step.seconds))
    failed = [s.name for s in steps if not s.ok]
    if failed:
        print("CI FAILED: %s" % ", ".join(failed))
        return 1
    print("CI PASSED: all %d step(s) green" % len(steps))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-imports", action="store_true")
    parser.add_argument("--skip-ruff", action="store_true")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--skip-prefix", action="append", default=[],
                        metavar="PREFIX",
                        help="module prefix the import step leaves out "
                             "(repeatable)")
    parser.add_argument("--imports-only", action="store_true",
                        help=argparse.SUPPRESS)  # subprocess worker mode
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER,
                        help="extra pytest args, after --")
    args = parser.parse_args(argv)

    if args.imports_only:
        sys.path.insert(0, str(ROOT))
        modules = discover_modules(ROOT, tuple(args.skip_prefix))
        failures = import_failures(modules)
        for name, error in failures:
            print("IMPORT FAIL %s: %s" % (name, error))
        print("imports: %d module(s), %d failure(s)"
              % (len(modules), len(failures)))
        return 1 if failures else 0

    pytest_args = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] \
        else args.pytest_args
    steps: list[Step] = []
    if not args.skip_imports:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--imports-only"]
        for prefix in args.skip_prefix:
            cmd += ["--skip-prefix", prefix]
        steps.append(run_step("imports", cmd, ROOT))
    if not args.skip_ruff:
        paths = [p for p in RUFF_PATHS if (ROOT / p).exists()]
        steps.append(tool_step(
            "ruff", "ruff",
            [sys.executable, "-m", "ruff", "check", *paths], ROOT))
    if not args.skip_tests:
        steps.append(tool_step(
            "pytest", "pytest",
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             *pytest_args], ROOT))
    if not steps:
        print("nothing to run: every step was skipped")
        return 1
    return summarise(steps)


if __name__ == "__main__":
    raise SystemExit(main())
