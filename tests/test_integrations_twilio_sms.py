"""Twilio SMS tools: request contract, mocked provider traffic, no automatic resend."""

import logging

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.twilio_sms import ADAPTER as SMS

CREDENTIALS = {
    "TWILIO_ACCOUNT_SID": "ACfakeaccountsid0000000000000000000",
    "TWILIO_API_KEY_SID": "SKfakeapikeysid00000000000000000000",
    "TWILIO_API_KEY_SECRET": "fake-api-key-secret",
}
FROM = "+12025550123"
TO = "+919876543210"


@pytest.fixture(autouse=True)
def fake_http(monkeypatch):
    for name in CREDENTIALS:
        monkeypatch.delenv(name, raising=False)
    responses = []
    requests = []

    def handle_request(self, request):
        requests.append(request)
        assert responses, "Unexpected provider HTTP request"
        return responses.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests, responses


def configure(monkeypatch):
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    assert SMS.configured()


def test_tool_contract():
    assert SMS.key == "twilio_sms"
    assert SMS.department == "outreach"
    assert SMS.base_url == "https://api.twilio.com"
    tools = {tool["name"]: tool for tool in SMS.tools()}
    assert set(tools) == {"twilio_sms_send_message", "twilio_sms_get_message"}
    assert tools["twilio_sms_send_message"]["input_schema"]["required"] == ["to_number", "body"]
    assert tools["twilio_sms_get_message"]["input_schema"]["required"] == ["message_sid"]


def test_unconfigured_adapter_sends_nothing(fake_http):
    requests, _ = fake_http
    assert not SMS.configured()
    for tool in SMS.tools():
        with pytest.raises(NotConfigured, match="^twilio_sms: not configured$"):
            SMS.execute(tool["name"], {})
    assert requests == []


def test_send_posts_the_documented_message(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(201, json={"sid": "SMfake", "status": "queued", "num_segments": "1"}))
    result = SMS.execute("twilio_sms_send_message", {
        "to_number": TO, "from_number": FROM, "body": "Site visit confirmed for 4pm.",
    })
    request = requests[0]
    assert request.method == "POST"
    assert request.url.host == "api.twilio.com"
    assert request.url.path == f"/2010-04-01/Accounts/{CREDENTIALS['TWILIO_ACCOUNT_SID']}/Messages.json"
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    form = dict(httpx.QueryParams(request.content.decode()))
    assert form == {"To": TO, "Body": "Site visit confirmed for 4pm.", "From": FROM}
    assert request.headers["authorization"].startswith("Basic ")
    assert result.ok and result.reference == "SMfake"
    assert result.raw["status"] == "queued"


def test_send_can_use_a_messaging_service(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(201, json={"sid": "SMservice"}))
    SMS.execute("twilio_sms_send_message", {
        "to_number": TO, "messaging_service_sid": "MGfake", "body": "Hello",
    })
    form = dict(httpx.QueryParams(requests[0].content.decode()))
    assert form == {"To": TO, "Body": "Hello", "MessagingServiceSid": "MGfake"}


def test_send_requires_exactly_one_sender(monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match="provide from_number or messaging_service_sid"):
        SMS.execute("twilio_sms_send_message", {"to_number": TO, "body": "Hello"})
    with pytest.raises(IntegrationError, match="not both"):
        SMS.execute("twilio_sms_send_message", {
            "to_number": TO, "body": "Hello", "from_number": FROM,
            "messaging_service_sid": "MGfake",
        })
    assert requests == []


@pytest.mark.parametrize("params,problem", [
    ({"to_number": "9876543210", "from_number": FROM, "body": "Hello"}, "invalid or missing to_number"),
    ({"to_number": TO, "from_number": FROM, "body": "   "}, "invalid or missing body"),
    ({"to_number": TO, "from_number": FROM, "body": "x" * 1601}, "at most 1600 characters"),
])
def test_send_validates_input_before_transport(monkeypatch, fake_http, params, problem):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match=problem):
        SMS.execute("twilio_sms_send_message", params)
    assert requests == []


def test_get_reads_one_message(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"sid": "SMfake", "status": "delivered", "price": "-0.0075"}))
    result = SMS.execute("twilio_sms_get_message", {"message_sid": "SMfake"})
    assert requests[0].url.path == (
        f"/2010-04-01/Accounts/{CREDENTIALS['TWILIO_ACCOUNT_SID']}/Messages/SMfake.json"
    )
    assert result.reference == "SMfake" and result.raw["status"] == "delivered"


def test_a_rejected_send_is_never_retried(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(500, json={"message": "provider exploded"}))
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError) as raised:
        SMS.execute("twilio_sms_send_message", {"to_number": TO, "from_number": FROM, "body": "Hello"})
    assert str(raised.value) == "twilio_sms: HTTP 500"
    assert len(requests) == 1
    assert CREDENTIALS["TWILIO_API_KEY_SECRET"] not in caplog.text


def test_accepted_without_a_sid_is_an_error(monkeypatch, fake_http):
    _, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(202, json={"status": "queued"}))
    with pytest.raises(IntegrationError, match="unexpected HTTP 202"):
        SMS.execute("twilio_sms_send_message", {"to_number": TO, "from_number": FROM, "body": "Hello"})
