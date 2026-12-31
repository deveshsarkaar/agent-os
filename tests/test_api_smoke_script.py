"""scripts/api_smoke.py logic, exercised with a fake opener (no network)."""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "api_smoke", ROOT / "scripts" / "api_smoke.py")
api_smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api_smoke)


def fake_opener(status_by_path, seen=None):
    def opener(url, headers):
        path = url.split("8000", 1)[1]
        if seen is not None:
            seen.append((path, dict(headers)))
        return status_by_path[path]
    return opener


def all_ok_statuses(demo_status):
    statuses = {path: 200 for path in api_smoke.HEALTH_PATHS}
    statuses.update({path: demo_status
                     for path in api_smoke.DEMO_READ_PATHS})
    return statuses


def test_demo_off_no_token_expects_401_on_demo_reads():
    checks = api_smoke.run_checks(
        "http://localhost:8000", opener=fake_opener(all_ok_statuses(401)))
    assert all(ok for _path, ok, _detail in checks), checks
    # A public demo read in demo-off mode is a failure, not a pass.
    checks = api_smoke.run_checks(
        "http://localhost:8000", opener=fake_opener(all_ok_statuses(200)))
    failed = [path for path, ok, _detail in checks if not ok]
    assert failed == list(api_smoke.DEMO_READ_PATHS)


def test_demo_on_expects_200_and_meetings_may_404():
    statuses = all_ok_statuses(200)
    statuses["/api/meetings/live"] = 404
    checks = api_smoke.run_checks(
        "http://localhost:8000", demo=True, opener=fake_opener(statuses))
    assert all(ok for _path, ok, _detail in checks), checks


def test_token_mode_sends_bearer_and_checks_audit_export():
    statuses = all_ok_statuses(200)
    statuses["/api/ops/audit/export?limit=1"] = 200
    seen = []
    checks = api_smoke.run_checks(
        "http://localhost:8000", token="test-token",
        opener=fake_opener(statuses, seen))
    assert all(ok for _path, ok, _detail in checks), checks
    assert seen[-1][0] == "/api/ops/audit/export?limit=1"
    assert all(headers.get("Authorization") == "Bearer test-token"
               for _path, headers in seen)


def test_connection_error_is_a_failed_check_not_a_crash():
    def boom(url, headers):
        raise OSError("refused")
    checks = api_smoke.run_checks("http://localhost:8000", opener=boom)
    assert checks and not any(ok for _path, ok, _detail in checks)
