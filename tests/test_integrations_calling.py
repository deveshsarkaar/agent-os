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
        assert all(
            field["type"] in {"string", "integer", "boolean", "object"}
            for field in schema["properties"].values()
        )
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


_VAPI_CALL = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
_EXOTEL_SID = "c5797dcbaaeed7678c4062a4a3ed2f8a"


def test_vapi_get_call_reads_status(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    offline.status = 200
    offline.reply = {
        "id": _VAPI_CALL,
        "status": "ended",
        "endedReason": "customer-ended-call",
        "cost": 0.42,
    }
    result = adapter.execute("vapi_get_call", {"call_id": _VAPI_CALL})
    request = offline.requests[0]
    assert request.method == "GET"
    assert str(request.url) == f"https://api.vapi.ai/call/{_VAPI_CALL}"
    assert request.headers["authorization"] == "Bearer fake-vapi"
    assert result.ok and result.reference == _VAPI_CALL
    assert result.raw["status"] == "ended"


def test_vapi_list_calls_sends_filters_and_returns_array(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    offline.status = 200
    offline.reply = [
        {"id": "call-a", "status": "ended"},
        {"id": "call-b", "status": "queued"},
    ]
    result = adapter.execute(
        "vapi_list_calls",
        {
            "assistant_id": "asst-1",
            "call_id": "call-a",
            "limit": 25,
            "created_after": "2026-12-01T00:00:00Z",
            "updated_before": "2026-12-31T00:00:00+05:30",
        },
    )
    request = offline.requests[0]
    assert request.method == "GET"
    assert str(request.url).startswith("https://api.vapi.ai/call?")
    assert dict(request.url.params) == {
        "assistantId": "asst-1",
        "id": "call-a",
        "limit": "25",
        "createdAtGt": "2026-12-01T00:00:00Z",
        "updatedAtLt": "2026-12-31T00:00:00+05:30",
    }
    assert result.reference == ""
    assert result.raw == {"calls": offline.reply}


def test_vapi_update_and_delete_call(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    offline.status = 200
    offline.reply = {"id": _VAPI_CALL, "status": "ended", "name": "lead-42"}
    result = adapter.execute(
        "vapi_update_call", {"call_id": _VAPI_CALL, "name": "lead-42"}
    )
    update = offline.requests[0]
    assert update.method == "PATCH"
    assert str(update.url) == f"https://api.vapi.ai/call/{_VAPI_CALL}"
    assert json.loads(update.content) == {"name": "lead-42"}
    assert result.reference == _VAPI_CALL
    result = adapter.execute("vapi_delete_call", {"call_id": _VAPI_CALL})
    delete = offline.requests[1]
    assert delete.method == "DELETE"
    assert str(delete.url) == f"https://api.vapi.ai/call/{_VAPI_CALL}"
    assert result.reference == _VAPI_CALL


def test_vapi_rejects_unsafe_ids_and_bad_filters(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    for bad in ["../assistant", "id/../x", "a b", ""]:
        with pytest.raises(IntegrationError, match="call_id"):
            adapter.execute("vapi_get_call", {"call_id": bad})
    with pytest.raises(IntegrationError, match="limit"):
        adapter.execute("vapi_list_calls", {"limit": 0})
    with pytest.raises(IntegrationError, match="created_after"):
        adapter.execute("vapi_list_calls", {"created_after": "31/12/2026"})
    with pytest.raises(IntegrationError, match="name"):
        adapter.execute("vapi_update_call", {"call_id": _VAPI_CALL, "name": " "})
    assert not offline.requests


def test_vapi_rejects_incomplete_or_mismatched_responses(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    offline.status = 200
    offline.reply = {"id": _VAPI_CALL}
    with pytest.raises(IntegrationError, match="missing call status"):
        adapter.execute("vapi_get_call", {"call_id": _VAPI_CALL})
    offline.reply = {"id": "someone-else"}
    with pytest.raises(IntegrationError, match="does not match the call"):
        adapter.execute("vapi_delete_call", {"call_id": _VAPI_CALL})
    offline.reply = {"calls": []}
    with pytest.raises(IntegrationError, match="expected a JSON array"):
        adapter.execute("vapi_list_calls", {})


def test_vapi_http_error_does_not_leak_response_body(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    offline.status = 429
    offline.reply = {"message": "fake-vapi is rate limited"}
    with pytest.raises(IntegrationError) as failure:
        adapter.execute("vapi_get_call", {"call_id": _VAPI_CALL})
    assert str(failure.value) == "vapi: HTTP 429"


def test_exotel_call_details_and_call_records(monkeypatch, offline):
    adapter = _configured(monkeypatch, "exotel")
    offline.status = 200
    offline.reply = {
        "Call": {"Sid": _EXOTEL_SID, "Status": "completed", "Duration": "45"}
    }
    result = adapter.execute(
        "exotel_get_call", {"call_sid": _EXOTEL_SID, "details": True}
    )
    details = offline.requests[0]
    assert details.method == "GET"
    assert str(details.url) == (
        f"https://api.exotel.com/v1/Accounts/acct/Calls/{_EXOTEL_SID}.json"
        "?details=true"
    )
    assert details.headers["authorization"] == _basic("fake-key", "fake-token")
    assert result.reference == _EXOTEL_SID
    assert result.raw["Call"]["Status"] == "completed"

    offline.reply = {
        "Metadata": {"Total": 1, "NextPageUri": "/v1/Accounts/acct/Calls.json?After=x"},
        "Calls": [{"Sid": _EXOTEL_SID, "Status": "completed"}],
    }
    result = adapter.execute(
        "exotel_list_calls",
        {
            "created_from": "2026-12-01 00:00:00",
            "created_to": "2026-12-02T00:00:00",
            "status": "completed",
            "page_size": 20,
        },
    )
    records = offline.requests[1]
    assert str(records.url).startswith(
        "https://api.exotel.com/v1/Accounts/acct/Calls.json?"
    )
    assert dict(records.url.params) == {
        "DateCreated": "gte:2026-12-01 00:00:00;lte:2026-12-02 00:00:00",
        "Status": "completed",
        "PageSize": "20",
    }
    assert result.reference == ""
    assert result.raw["Metadata"]["Total"] == 1


def test_exotel_rejects_open_ended_or_oversized_windows(monkeypatch, offline):
    adapter = _configured(monkeypatch, "exotel")
    with pytest.raises(IntegrationError, match="missing required input"):
        adapter.execute("exotel_list_calls", {"created_from": "2026-12-01 00:00:00"})
    with pytest.raises(IntegrationError, match="31 days or less"):
        adapter.execute(
            "exotel_list_calls",
            {"created_from": "2026-11-01 00:00:00", "created_to": "2026-12-31 00:00:00"},
        )
    with pytest.raises(IntegrationError, match="before"):
        adapter.execute(
            "exotel_list_calls",
            {"created_from": "2026-12-02 00:00:00", "created_to": "2026-12-01 00:00:00"},
        )
    with pytest.raises(IntegrationError, match="created_from"):
        adapter.execute(
            "exotel_list_calls",
            {"created_from": "2026-12-01", "created_to": "2026-12-02 00:00:00"},
        )
    assert not offline.requests


def test_exotel_rejects_unknown_status_and_unsafe_call_sid(monkeypatch, offline):
    adapter = _configured(monkeypatch, "exotel")
    window = {"created_from": "2026-12-01 00:00:00", "created_to": "2026-12-02 00:00:00"}
    with pytest.raises(IntegrationError, match="status"):
        adapter.execute("exotel_list_calls", {**window, "status": "ringing"})
    with pytest.raises(IntegrationError, match="page_size"):
        adapter.execute("exotel_list_calls", {**window, "page_size": 500})
    with pytest.raises(IntegrationError, match="call_sid"):
        adapter.execute("exotel_get_call", {"call_sid": "../Calls"})
    assert not offline.requests


def test_exotel_missing_call_and_records_do_not_report_success(monkeypatch, offline):
    adapter = _configured(monkeypatch, "exotel")
    offline.status = 200
    offline.reply = {"Call": {"Status": "completed"}}
    with pytest.raises(IntegrationError, match="missing call SID"):
        adapter.execute("exotel_get_call", {"call_sid": _EXOTEL_SID})
    offline.reply = {"Metadata": {"Total": 0}}
    with pytest.raises(IntegrationError, match="missing calls"):
        adapter.execute(
            "exotel_list_calls",
            {"created_from": "2026-12-01 00:00:00", "created_to": "2026-12-02 00:00:00"},
        )


def test_vapi_create_call_tags_the_lead(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    offline.reply = {"id": "vapi-123"}
    result = adapter.execute(
        "vapi_create_call",
        {
            "assistant_id": "assistant",
            "phone_number_id": "phone",
            "to_number": _TO,
            "name": "lead-4821",
            "metadata": {"lead_id": "lead-4821", "crm_deal_id": "deal-77"},
        },
    )
    body = json.loads(offline.requests[0].content)
    assert body == {
        "assistantId": "assistant",
        "phoneNumberId": "phone",
        "customer": {"number": _TO},
        "name": "lead-4821",
        "metadata": {"lead_id": "lead-4821", "crm_deal_id": "deal-77"},
    }
    assert result.reference == "vapi-123"


@pytest.mark.parametrize(
    "metadata",
    [
        ["lead_id"],
        {"lead_id": {"nested": "no"}},
        {"lead_id": True},
        {f"k{index}": "v" for index in range(21)},
        {"k" * 65: "v"},
        {"lead_id": "x" * 257},
    ],
)
def test_vapi_create_call_rejects_unusable_metadata(monkeypatch, offline, metadata):
    adapter = _configured(monkeypatch, "vapi")
    with pytest.raises(IntegrationError, match="metadata"):
        adapter.execute(
            "vapi_create_call",
            {
                "assistant_id": "assistant",
                "phone_number_id": "phone",
                "to_number": _TO,
                "metadata": metadata,
            },
        )
    assert not offline.requests


def test_exotel_connect_wires_the_status_callback(monkeypatch, offline):
    adapter = _configured(monkeypatch, "exotel")
    offline.reply = {"Call": {"Sid": "ex-123"}}
    adapter.execute(
        "exotel_connect_call",
        {
            **_NUMBER_ARGS,
            "caller_id": _CALLER,
            "status_callback": "https://hooks.example.test/exotel",
            "status_callback_json": True,
            "status_callback_events": "both",
            "custom_field": "lead-4821",
            "time_limit": 900,
        },
    )
    form = parse_qs(offline.requests[0].content.decode())
    assert form["StatusCallback"] == ["https://hooks.example.test/exotel"]
    assert form["StatusCallbackContentType"] == ["application/json"]
    assert form["StatusCallbackEvents"] == ["terminal", "answered"]
    assert form["CustomField"] == ["lead-4821"]
    assert form["TimeLimit"] == ["900"]


def test_exotel_connect_rejects_callback_options_without_a_callback(monkeypatch, offline):
    adapter = _configured(monkeypatch, "exotel")
    with pytest.raises(IntegrationError, match="status_callback is required"):
        adapter.execute(
            "exotel_connect_call",
            {**_NUMBER_ARGS, "caller_id": _CALLER, "status_callback_json": True},
        )
    with pytest.raises(IntegrationError, match="must be an HTTPS URL"):
        adapter.execute(
            "exotel_connect_call",
            {
                **_NUMBER_ARGS,
                "caller_id": _CALLER,
                "status_callback": "http://hooks.example.test/exotel",
            },
        )
    with pytest.raises(IntegrationError, match="status_callback_events"):
        adapter.execute(
            "exotel_connect_call",
            {
                **_NUMBER_ARGS,
                "caller_id": _CALLER,
                "status_callback": "https://hooks.example.test/exotel",
                "status_callback_events": "terminal,answered",
            },
        )
    with pytest.raises(IntegrationError, match="invalid time_limit"):
        adapter.execute(
            "exotel_connect_call",
            {**_NUMBER_ARGS, "caller_id": _CALLER, "time_limit": 14401},
        )
    assert not offline.requests


def _sequence(monkeypatch, statuses, reply):
    """Answer successive requests with the given statuses, counting attempts."""
    calls = []

    def handle(_transport, request):
        calls.append(request)
        status = statuses[min(len(calls) - 1, len(statuses) - 1)]
        return httpx.Response(status, json=reply)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(
        "app.integrations.adapters._resilience.sleep", lambda _seconds: None
    )
    return calls


def test_a_paid_call_is_never_retried(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    calls = _sequence(monkeypatch, [503, 201], {"id": "vapi-123"})
    with pytest.raises(IntegrationError, match=r"^vapi: HTTP 503$"):
        adapter.execute(
            "vapi_create_call",
            {"assistant_id": "assistant", "phone_number_id": "phone", "to_number": _TO},
        )
    assert len(calls) == 1


def test_reading_a_call_retries_a_busy_provider(monkeypatch, offline):
    adapter = _configured(monkeypatch, "vapi")
    calls = _sequence(
        monkeypatch, [503, 200], {"id": _VAPI_CALL, "status": "ended"}
    )
    result = adapter.execute("vapi_get_call", {"call_id": _VAPI_CALL})
    assert result.reference == _VAPI_CALL
    assert len(calls) == 2
