"""scripts/ci_check.py: discovery, summary exit codes, graph lazy import."""
import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "ci_check", ROOT / "scripts" / "ci_check.py")
ci_check = importlib.util.module_from_spec(spec)
sys.modules["ci_check"] = ci_check  # dataclasses resolve via sys.modules
spec.loader.exec_module(ci_check)


def _fake_app(tmp_path):
    app = tmp_path / "app"
    (app / "sub").mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text("")
    (app / "sub" / "__init__.py").write_text("")
    (app / "sub" / "deep.py").write_text("")
    (app / "__pycache__").mkdir()
    (app / "__pycache__" / "stale.py").write_text("")
    return tmp_path


def test_discover_modules_names_packages_and_skips_pycache(tmp_path):
    assert ci_check.discover_modules(_fake_app(tmp_path)) == [
        "app", "app.main", "app.sub", "app.sub.deep"]


def test_discover_modules_skip_prefix_leaves_subtree_out(tmp_path):
    root = _fake_app(tmp_path)
    # the prefix also leaves out the package itself (app.sub)
    assert ci_check.discover_modules(root, ("app.sub.",)) == [
        "app", "app.main"]


def test_discover_modules_on_real_tree_covers_app_main():
    modules = ci_check.discover_modules(ROOT)
    assert "app.main" in modules
    assert len(modules) > 100


def test_import_failures_reports_broken_module():
    failures = ci_check.import_failures(
        ["json", "app.module_that_does_not_exist_xyz"])
    assert [name for name, _ in failures] == [
        "app.module_that_does_not_exist_xyz"]
    assert "ModuleNotFoundError" in failures[0][1]


def test_summarise_exit_codes(capsys):
    ok = ci_check.Step("ruff", True, "exit 0", 0.1)
    bad = ci_check.Step("pytest", False, "exit 1", 1.0)
    assert ci_check.summarise([ok]) == 0
    assert ci_check.summarise([ok, bad]) == 1
    out = capsys.readouterr().out
    assert "CI PASSED" in out and "CI FAILED: pytest" in out


def test_missing_tool_is_a_failed_step_not_a_skip(tmp_path):
    step = ci_check.tool_step(
        "ruff", "module_that_does_not_exist_xyz", [sys.executable], tmp_path)
    assert step.ok is False
    assert "missing" in step.detail


def test_all_steps_skipped_is_failure():
    assert ci_check.main(
        ["--skip-imports", "--skip-ruff", "--skip-tests"]) == 1


def test_graph_imports_without_langgraph_and_fails_clearly_on_build():
    # langgraph is not in requirements.txt; importing app.graph must work
    # regardless, and building must say what is missing (or succeed where
    # langgraph happens to be installed).
    from app import graph

    assert graph.OutreachState is not None
    if importlib.util.find_spec("langgraph") is None:
        with pytest.raises(RuntimeError, match="langgraph"):
            graph.build_graph()
        with pytest.raises(RuntimeError, match="langgraph"):
            graph.workflow
    else:
        assert graph.workflow is graph.workflow  # built once, cached
