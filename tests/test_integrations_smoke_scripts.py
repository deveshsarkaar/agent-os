"""The per-adapter smoke scripts: coverage, skip rules, redaction, exit codes."""

import re
import sys
from pathlib import Path

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.adapters.manifest import _DECLARED

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_common  # noqa: E402  (the scripts directory is on the path above)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for adapter in ALL_ADAPTERS:
        for name in adapter.auth:
            monkeypatch.delenv(name, raising=False)
    for name in ("CHECK_ALLOW_WRITE", "CHECK_TO_NUMBER", "CHECK_FROM_NUMBER",
                 "CHECK_TELEGRAM_CHAT_ID", "CHECK_TO_EMAIL"):
        monkeypatch.delenv(name, raising=False)


def mock_http(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request",
        lambda _self, request: transport.handle_request(request),
    )


def test_every_adapter_has_exactly_one_check_script():
    adapters = {adapter.key for adapter in ALL_ADAPTERS}
    scripts = {path.stem.removeprefix("check_") for path in SCRIPTS.glob("check_*.py")}
    # The repo-wide helpers are not per-adapter scripts: check_common is the
    # shared runner, check_all drives every spec, and check_adapters is the
    # static self-check over the whole registry.
    scripts -= {"common", "all", "adapters"}
    assert scripts == adapters
    assert set(check_common.SPECS) == adapters


@pytest.mark.parametrize("key", sorted(check_common.SPECS), ids=str)
def test_each_script_names_its_own_adapter(key):
    source = (SCRIPTS / f"check_{key}.py").read_text()
    assert f'check_common.main("{key}")' in source
    assert "import check_common" in source
    # A script carries no credential and no literal secret: everything comes
    # from the environment at run time.
    assert not re.search(r"(?i)(api[_-]?key|token|secret)\s*=\s*['\"][^'\"]+['\"]", source)


@pytest.mark.parametrize("key", sorted(check_common.SPECS), ids=str)
def test_a_spec_uses_a_tool_the_adapter_publishes(key):
    adapter = check_common.adapter_for(key)
    spec = check_common.SPECS[key]
    published = {tool["name"]: tool for tool in adapter.tools()}
    assert spec.tool in published
    assert spec.mode in check_common.MODES
    if spec.mode == check_common.WRITE:
        # Only an adapter with no read-only tool needs the write opt-in.
        declared = _DECLARED.get(key, {}).get("tools", {})
        assert declared.get(spec.tool) != "read"
        assert spec.note, "a write-mode check must say what it changes"
    if spec.mode == check_common.READ:
        declared = _DECLARED.get(key, {}).get("tools", {})
        klass = declared.get(spec.tool)
        if klass is not None and klass != "read":
            # A write-class tool may run in read mode only when the call itself
            # is a provider dry run, which the spec has to say and switch on.
            assert "dry run" in spec.note, (key, spec.tool)
            assert any(value is True for value in spec.params.values()), key


@pytest.mark.parametrize("key", sorted(check_common.SPECS), ids=str)
def test_a_missing_credential_skips_and_names_the_variables(key):
    adapter = check_common.adapter_for(key)
    status, line = check_common.run(key)
    assert status == "skip"
    assert line.startswith(f"SKIP {key}: missing ")
    for name in adapter.auth:
        assert name in line
    assert check_common.main(key) == 0


def test_a_write_check_needs_the_opt_in(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:fake-bot-token")
    status, line = check_common.run("telegram")
    assert status == "skip"
    assert "no read-only tool" in line and "CHECK_ALLOW_WRITE=1" in line
    monkeypatch.setenv("CHECK_ALLOW_WRITE", "1")
    status, line = check_common.run("telegram")
    assert status == "skip" and "set CHECK_TELEGRAM_CHAT_ID" in line


def test_a_write_check_runs_only_with_its_identifiers(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:fake-bot-token")
    monkeypatch.setenv("CHECK_ALLOW_WRITE", "1")
    monkeypatch.setenv("CHECK_TELEGRAM_CHAT_ID", "424242")

    def handler(request):
        assert request.url.path == "/bot123456:fake-bot-token/sendMessage"
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    mock_http(monkeypatch, handler)
    status, line = check_common.run("telegram")
    assert status == "ok"
    assert line == "OK telegram: telegram_send_message -> 7 (write)"


def test_a_read_check_makes_one_live_call(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "fake-serper-key")
    calls = []

    def handler(request):
        calls.append(request)
        assert request.method == "POST"
        assert request.url.host == "google.serper.dev"
        return httpx.Response(200, json={"organic": []})

    mock_http(monkeypatch, handler)
    status, line = check_common.run("serper")
    assert status == "ok" and line.startswith("OK serper: serper_search -> ")
    assert len(calls) == 1


def test_a_local_check_sends_nothing(monkeypatch):
    monkeypatch.setenv("NINETY_NINE_ACRES_WEBHOOK_TOKEN", "fake-webhook-token")
    mock_http(monkeypatch, lambda _request: pytest.fail("a local check must not send a request"))
    status, line = check_common.run("ninety_nine_acres")
    assert status == "ok" and "(local)" in line


def test_a_provider_failure_is_reported_without_the_credential(monkeypatch, capsys):
    token = "fake-serper-key-must-not-leak"
    monkeypatch.setenv("SERPER_API_KEY", token)
    mock_http(monkeypatch, lambda _request: httpx.Response(401, json={"message": f"bad key {token}"}))
    status, line = check_common.run("serper")
    assert status == "fail"
    assert line == "FAIL serper: IntegrationError: serper: HTTP 401"
    assert token not in line
    assert check_common.main("serper") == 1
    assert token not in capsys.readouterr().out


def test_an_error_that_echoes_a_credential_is_redacted(monkeypatch):
    token = "fake-echoed-credential"
    monkeypatch.setenv("SERPER_API_KEY", token)
    adapter = check_common.adapter_for("serper")

    class Echoing:
        key = "serper"
        auth = adapter.auth

        def execute(self, action, params):
            raise RuntimeError(f"provider rejected {token}")

    monkeypatch.setattr(check_common, "adapter_for", lambda _key: Echoing())
    status, line = check_common.run("serper")
    assert status == "fail"
    assert token not in line and "***" in line


def test_a_spec_that_references_an_undeclared_credential_fails(monkeypatch):
    monkeypatch.setitem(check_common.SPECS, "serper", check_common.Spec(
        "serper_search", {"query": {"auth": 5}},
    ))
    monkeypatch.setenv("SERPER_API_KEY", "fake-serper-key")
    status, line = check_common.run("serper")
    assert status == "fail" and "does not declare" in line


def test_check_all_reports_a_summary(monkeypatch, capsys):
    monkeypatch.setattr(check_common, "adapter_keys", lambda: ["serper", "telegram"])
    import check_all

    assert check_all.main() == 0
    output = capsys.readouterr().out
    assert "SKIP serper" in output and "SKIP telegram" in output
    assert "summary: 0 ok, 2 skipped, 0 failed" in output
    assert "coverage: " in output


def test_check_all_reports_the_mode_coverage():
    import check_all

    line = check_all.coverage()
    modes = {}
    for spec in check_common.SPECS.values():
        modes[spec.mode] = modes.get(spec.mode, 0) + 1
    assert line.startswith(f"coverage: {len(check_common.SPECS)} adapters")
    assert f"{modes.get('read', 0)} read" in line
    assert f"{modes.get('local', 0)} local" in line
    assert f"{modes.get('write', 0)} write-gated" in line
