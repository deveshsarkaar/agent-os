"""Calling adapters against prepared, offline HTTPX requests."""

import importlib
import json
from base64 import b64encode
from urllib.parse import parse_qs
from xml.etree.ElementTree import fromstring

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured

_FROM = "+12025550101"
_TO = "+12025550102"
_CALLER = "+12025550103"
_NUMBER_ARGS = {"from_number": _FROM, "to_number": _TO}
_SETTINGS = {
    "twilio_voice": {
        "TWILIO_ACCOUNT_SID": "ACtest",
        "TWILIO_API_KEY_SID": "SKtest",
        "TWILIO_API_KEY_SECRET": "fake-secret",
    },
    "exotel": {
        "EXOTEL_ACCOUNT_SID": "acct",
        "EXOTEL_API_KEY": "fake-key",
        "EXOTEL_API_TOKEN": "fake-token",
        "EXOTEL_REGION": "singapore",
    },
    "vapi": {"VAPI_API_KEY": "fake-vapi"},
    "retell": {"RETELL_API_KEY": "fake-retell"},
    "plivo": {"PLIVO_AUTH_ID": "MAfake", "PLIVO_AUTH_TOKEN": "fake-token"},
    "knowlarity": {
        "KNOWLARITY_SR_API_KEY": "fake-sr",
        "KNOWLARITY_APPLICATION_ACCESS_KEY": "fake-app",
    },
}


def _module(key):
    return importlib.import_module(f"app.integrations.adapters.{key}")


def _basic(user, secret):
    return "Basic " + b64encode(f"{user}:{secret}".encode()).decode()


class _HTTP:
    def __init__(self):
        self.requests = []
        self.reply = {}
        self.status = 201

    def respond(self, request):
        self.requests.append(request)
        return httpx.Response(self.status, json=self.reply)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    http = _HTTP()
    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        lambda _transport, request: http.respond(request),
    )
    for settings in _SETTINGS.values():
        for name in settings:
            monkeypatch.delenv(name, raising=False)
    return http


def _configured(monkeypatch, key):
    for name, value in _SETTINGS[key].items():
        monkeypatch.setenv(name, value)
    return _module(key).ADAPTER


@pytest.mark.parametrize("key", _SETTINGS)
def test_metadata_and_missing_credentials(key, offline):
    adapter = _module(key).ADAPTER
    assert adapter.key == key
    assert adapter.department == "calling"
    assert set(adapter.auth) == set(_SETTINGS[key])
    assert not adapter.configured()
    assert adapter.tools()
    for item in adapter.tools():
        assert item["name"].startswith(f"{key}_") and item["description"]
        schema = item["input_schema"]
        assert schema["type"] == "object"
        assert set(schema["required"]) <= schema["properties"].keys()
        assert schema["additionalProperties"] is False
        assert all(field["type"] == "string" for field in schema["properties"].values())
        with pytest.raises(NotConfigured, match=key):
            adapter.execute(item["name"], {})
    assert not offline.requests


_TWIML_MESSAGE = "Hello & <Dial>not a command</Dial>"
_ANSWER_URL = "https://answers.example.test/voice.xml"
_KNOW_PARAMS = {
    "k_number": _CALLER,
    "agent_number": _FROM,
    "customer_number": _TO,
    "caller_id": _CALLER,
    "country_code": "US",
}


@pytest.mark.parametrize(
    (
        "key",
        "action",
        "params",
        "url",
        "authorization",
        "encoding",
        "payload",
        "reply",
        "ref",
    ),
    [
        pytest.param(
            "twilio_voice",
            "twilio_voice_create_call",
            {**_NUMBER_ARGS, "message": _TWIML_MESSAGE},
            "https://api.twilio.com/2010-04-01/Accounts/ACtest/Calls.json",
            _basic("SKtest", "fake-secret"),
            "form",
            {"From": [_FROM], "To": [_TO]},
            {"sid": "CAfake"},
            "CAfake",
            id="twilio",
        ),
        pytest.param(
            "exotel",
            "exotel_connect_call",
            {**_NUMBER_ARGS, "caller_id": _CALLER},
            "https://api.exotel.com/v1/Accounts/acct/Calls/connect",
            _basic("fake-key", "fake-token"),
            "form",
            {"From": [_FROM], "To": [_TO], "CallerId": [_CALLER]},
            {"Call": {"Sid": "ex-123"}},
            "ex-123",
            id="exotel",
        ),
        pytest.param(
            "vapi",
            "vapi_create_call",
            {"assistant_id": "assistant", "phone_number_id": "phone", "to_number": _TO},
            "https://api.vapi.ai/call",
            "Bearer fake-vapi",
            "json",
            {
                "assistantId": "assistant",
                "phoneNumberId": "phone",
                "customer": {"number": _TO},
            },
            {"id": "vapi-123"},
            "vapi-123",
            id="vapi",
        ),
        pytest.param(
            "retell",
            "retell_create_phone_call",
            {**_NUMBER_ARGS, "override_agent_id": "agent"},
            "https://api.retellai.com/v2/create-phone-call",
            "Bearer fake-retell",
            "json",
            {**_NUMBER_ARGS, "override_agent_id": "agent"},
            {"call_id": "ret-123"},
            "ret-123",
            id="retell",
        ),
        pytest.param(
            "plivo",
            "plivo_create_call",
            {**_NUMBER_ARGS, "answer_url": _ANSWER_URL},
            "https://api.plivo.com/v1/Account/MAfake/Call/",
            _basic("MAfake", "fake-token"),
            "json",
            {"from": _FROM, "to": _TO, "answer_url": _ANSWER_URL},
            {"request_uuid": "req-123", "api_id": "not-the-call-reference"},
            "req-123",
            id="plivo",
        ),
        pytest.param(
            "knowlarity",
            "knowlarity_make_call",
            _KNOW_PARAMS,
            "https://kpi.knowlarity.com/Basic/v1/account/call/makecall",
            "fake-sr",
            "json",
            _KNOW_PARAMS,
            {"success": {"status": "success", "call_id": "know-123"}},
            "know-123",
            id="knowlarity",
        ),
    ],
)
def test_call_wire_contract(
    monkeypatch,
    offline,
    key,
    action,
    params,
    url,
    authorization,
    encoding,
    payload,
    reply,
    ref,
):
    adapter = _configured(monkeypatch, key)
    assert adapter.configured()
    offline.reply = reply
    result = adapter.execute(action, params)
    assert len(offline.requests) == 1
    request = offline.requests[0]
    assert request.method == "POST"
    assert str(request.url) == url
    assert request.headers["authorization"] == authorization
    if key == "knowlarity":
        assert request.headers["x-api-key"] == "fake-app"
    if encoding == "json":
        assert request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == payload
    else:
        assert request.headers["content-type"] == "application/x-www-form-urlencoded"
        actual = parse_qs(request.content.decode())
        if key == "twilio_voice":
            xml = fromstring(actual.pop("Twiml")[0])
            assert xml.tag == "Response"
            assert [element.tag for element in xml] == ["Say"]
            assert xml[0].text == _TWIML_MESSAGE
        assert actual == payload
    assert result.ok and result.provider == key and result.action == action
    assert result.reference == ref and result.raw == reply


def test_exotel_requires_explicit_region_and_rejects_arbitrary_origin(
    monkeypatch, offline
):
    adapter = _configured(monkeypatch, "exotel")
    action = "exotel_connect_call"
    params = {**_NUMBER_ARGS, "caller_id": _CALLER}
    monkeypatch.delenv("EXOTEL_REGION")
    assert not adapter.configured()
    with pytest.raises(NotConfigured, match="exotel"):
        adapter.execute(action, params)
    monkeypatch.setenv("EXOTEL_REGION", "https://example.test")
    with pytest.raises(IntegrationError, match="must be singapore or mumbai"):
        adapter.execute(action, params)
    assert not offline.requests
    monkeypatch.setenv("EXOTEL_REGION", "mumbai")
    offline.reply = {"Call": {"Sid": "mumbai-123"}}
    assert adapter.execute(action, params).reference == "mumbai-123"
    assert (
        str(offline.requests[0].url)
        == "https://api.in.exotel.com/v1/Accounts/acct/Calls/connect"
    )


def test_knowlarity_rejects_error_status_in_success_envelope(monkeypatch, offline):
    adapter = _configured(monkeypatch, "knowlarity")
    offline.status = 200
    offline.reply = {"success": {"status": "error", "call_id": "not-accepted"}}
    with pytest.raises(IntegrationError, match="call was not accepted"):
        adapter.execute("knowlarity_make_call", _KNOW_PARAMS)


def test_plivo_rejects_multiple_numbers_and_non_https_answer_url(monkeypatch, offline):
    adapter = _configured(monkeypatch, "plivo")
    action = "plivo_create_call"
    with pytest.raises(IntegrationError, match="invalid or missing to_number"):
        adapter.execute(
            action,
            {
                **_NUMBER_ARGS,
                "to_number": f"{_TO}<{_CALLER}",
                "answer_url": _ANSWER_URL,
            },
        )
    with pytest.raises(IntegrationError, match="answer_url must be an HTTPS URL"):
        adapter.execute(
            action,
            {**_NUMBER_ARGS, "answer_url": "http://answers.example.test/voice.xml"},
        )
    assert not offline.requests


def test_missing_call_id_and_http_errors_do_not_report_success(monkeypatch, offline):
    adapter = _configured(monkeypatch, "retell")
    action = "retell_create_phone_call"
    offline.reply = {"status": "queued"}
    with pytest.raises(
        IntegrationError, match="retell: response missing call reference"
    ):
        adapter.execute(action, _NUMBER_ARGS)
    offline.status = 401
    offline.reply = {"message": "fake-retell is secret"}
    with pytest.raises(IntegrationError, match=r"^retell: HTTP 401$"):
        adapter.execute(action, _NUMBER_ARGS)
    assert len(offline.requests) == 2
    assert json.loads(offline.requests[0].content) == _NUMBER_ARGS
