"""The repo-wide adapter self-check must stay clean.

``scripts/check_adapters.py`` is the command a reviewer runs by hand; these
tests keep it honest: the check passes on this tree, and it really does report
the failures it claims to report.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_adapters.py"


def load_script():
    """Import the script as a module so its functions can be exercised."""
    spec = importlib.util.spec_from_file_location("check_adapters", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # A dataclass in the script needs its module registered while it executes.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_self_check_script_exists():
    assert SCRIPT.is_file()


def test_the_self_check_passes_on_this_tree():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK: every adapter imports" in result.stdout


def test_the_self_check_covers_every_registered_adapter():
    from app.integrations.adapters import ALL_ADAPTERS

    report = load_script().check()
    assert report.ok, report.problems
    assert report.adapters == sorted(adapter.key for adapter in ALL_ADAPTERS)
    assert report.tools == sum(len(adapter.tools()) for adapter in ALL_ADAPTERS)


def test_the_self_check_reports_a_missing_module(monkeypatch):
    module = load_script()
    monkeypatch.setattr(module, "_provider_modules", lambda: ["no_such_provider"])
    report = module.check()
    assert not report.ok
    assert any("no_such_provider: module does not import" in problem for problem in report.problems)


def test_the_self_check_reports_a_registry_entry_with_no_module(monkeypatch):
    module = load_script()
    monkeypatch.setattr(module, "_provider_modules", lambda: [])
    report = module.check()
    assert not report.ok
    assert any("is in ALL_ADAPTERS with no module" in problem for problem in report.problems)
