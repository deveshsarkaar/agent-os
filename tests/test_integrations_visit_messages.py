"""Site-visit message flows: shared content plus each outreach provider contract.

All provider traffic is mocked; nothing here contacts WhatsApp, WABRIDGE or Resend.
"""

import json
import logging

import httpx
import pytest

from app.integrations.adapters import _visit_messages as visits
from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.resend import ADAPTER as RESEND
from app.integrations.adapters.wabridge import ADAPTER as WABRIDGE
from app.integrations.adapters.whatsapp_cloud import ADAPTER as WHATSAPP_CLOUD

CREDENTIALS = {
    "WHATSAPP_TOKEN": "fake-meta-token",
    "WHATSAPP_PHONE_ID": "1234567890",
    "WABRIDGE_APP_KEY": "fake-bridge-app",
    "WABRIDGE_AUTH_KEY": "fake-bridge-auth",
    "WABRIDGE_DEVICE_ID": "mock-device",
    "WABRIDGE_TEMPLATE_ID": "mock-template",
    "RESEND_API_KEY": "fake-resend-key",
    "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION": "visit_confirmation",
    "WHATSAPP_VISIT_TEMPLATE_REMINDER": "visit_reminder",
    "WHATSAPP_VISIT_TEMPLATE_NO_SHOW_RECOVERY": "visit_no_show",
    "WABRIDGE_VISIT_TEMPLATE_CONFIRMATION": "4100000000001",
    "WABRIDGE_VISIT_TEMPLATE_REMINDER": "4100000000002",
    "WABRIDGE_VISIT_TEMPLATE_NO_SHOW_RECOVERY": "4100000000003",
}
VISIT = {
    "kind": "confirmation",
    "to": "+919876543210",
    "lead_name": "Asha Verma",
    "property_name": "Palm Grove 3BHK",
    "starts_at": "2027-01-03T05:30:00Z",
    "agent_name": "Ravi Sharma",
    "reschedule_url": "https://gharleads.example/visit/reschedule?id=42",
}
VISIT_TIME = "Sun 03 Jan 2027, 11:00 AM IST"
PARAMETERS = ["Asha Verma", "Palm Grove 3BHK", VISIT_TIME, "Ravi Sharma",
              VISIT["reschedule_url"]]
WHATSAPP_RESPONSE = {"messaging_product": "whatsapp", "messages": [{"id": "wamid.visit"}]}
BRIDGE_RESPONSE = {"status": True, "data": {"messageid": "bridge-visit-id"}}


@pytest.fixture(autouse=True)
def provider_env(monkeypatch):
    for name in CREDENTIALS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_http(monkeypatch):
    requests = []
    responses = []

    def handle_request(self, request):
        requests.append(request)
        assert responses, "Unexpected provider HTTP request"
        return responses.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests, responses


def configure(monkeypatch, adapter, *extra):
    for name in adapter.auth:
        monkeypatch.setenv(name, CREDENTIALS[name])
    for name in extra:
        monkeypatch.setenv(name, CREDENTIALS[name])
    assert adapter.configured()


def test_visit_time_is_always_quoted_in_ist():
    for stamp in ("2027-01-03T05:30:00Z", "2027-01-03T05:30:00+00:00",
                  "2027-01-03T11:00:00+05:30"):
        visit = visits.parse_visit({**VISIT, "starts_at": stamp})
        assert visit.visit_time == VISIT_TIME


def test_parameter_order_is_fixed_and_public():
    visit = visits.parse_visit(VISIT)
    assert visits.PARAMETER_ORDER == ("lead_name", "property_name", "visit_time",
                                      "agent_name", "reschedule_url")
    assert visits.whatsapp_body_parameters(visit) == PARAMETERS


@pytest.mark.parametrize("overrides,message", [
    ({"lead_name": ""}, "lead_name"),
    ({"lead_name": "Asha\nBcc: x@example.test"}, "control characters"),
    ({"property_name": "x" * 161}, "property_name"),
    ({"starts_at": "2027-01-03T11:00:00"}, "UTC offset"),
    ({"starts_at": "3rd Jan 11am"}, "ISO 8601"),
    ({"starts_at": ""}, "starts_at is required"),
    ({"agent_name": 42}, "agent_name is required"),
    ({"reschedule_url": "javascript:alert(1)"}, "single http"),
    ({"reschedule_url": "https://gharleads.example/a b"}, "single http"),
    ({"reschedule_url": "https://gharleads.example/x#frag"}, "single http"),
    ({"reschedule_url": ""}, "reschedule_url is required"),
])
def test_invalid_visit_details_are_refused(overrides, message):
    with pytest.raises(visits.VisitInputError, match=message):
        visits.parse_visit({**VISIT, **overrides})


def test_unknown_visit_kind_is_refused():
    visit = visits.parse_visit(VISIT)
    with pytest.raises(visits.VisitInputError, match="kind must be one of"):
        visits.email_content("promo", visit)


def test_email_content_escapes_every_substituted_value():
    visit = visits.parse_visit({**VISIT, "lead_name": 'Asha "<script>alert(1)</script>',
                                "property_name": "Palm & Grove"})
    subject, text, html = visits.email_content("reminder", visit)
    assert subject == "Reminder: aapki site visit - Palm & Grove"
    assert "<script>" in text and VISIT_TIME in text
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "Palm &amp; Grove" in html
    assert f'<a href="{VISIT["reschedule_url"].replace("&", "&amp;")}">' in html


def test_whatsapp_cloud_visit_message_prepares_documented_request(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch, WHATSAPP_CLOUD, "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION")
    responses.append(httpx.Response(200, json=WHATSAPP_RESPONSE))
    with caplog.at_level(logging.DEBUG):
        result = WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message", VISIT)
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://graph.facebook.com/v23.0/1234567890/messages"
    assert request.headers["authorization"] == "Bearer fake-meta-token"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "+919876543210",
        "type": "template",
        "template": {
            "name": "visit_confirmation",
            "language": {"code": "en"},
            "components": [{
                "type": "body",
                "parameters": [{"type": "text", "text": value} for value in PARAMETERS],
            }],
        },
    }
    assert result.reference == "wamid.visit" and result.raw == WHATSAPP_RESPONSE
    assert CREDENTIALS["WHATSAPP_TOKEN"] not in caplog.text


def test_whatsapp_cloud_visit_language_is_configurable(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch, WHATSAPP_CLOUD, "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION")
    monkeypatch.setenv("WHATSAPP_TEMPLATE_LANGUAGE", "hi")
    responses.append(httpx.Response(200, json=WHATSAPP_RESPONSE))
    WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message", VISIT)
    (request,) = requests
    assert json.loads(request.content)["template"]["language"] == {"code": "hi"}


def test_whatsapp_cloud_requires_the_template_for_that_kind(monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch, WHATSAPP_CLOUD, "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION")
    with pytest.raises(NotConfigured, match="whatsapp_cloud: not configured"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message",
                               {**VISIT, "kind": "no_show_recovery"})
    assert requests == []


@pytest.mark.parametrize("setting,value,message", [
    ("WHATSAPP_VISIT_TEMPLATE_CONFIRMATION", "Bad Name!", "invalid configured visit template name"),
    ("WHATSAPP_VISIT_TEMPLATE_CONFIRMATION", "tpl/../other", "invalid configured visit template name"),
])
def test_whatsapp_cloud_rejects_unsafe_configured_template_name(
    monkeypatch, fake_http, setting, value, message,
):
    requests, _ = fake_http
    configure(monkeypatch, WHATSAPP_CLOUD, setting)
    monkeypatch.setenv(setting, value)
    with pytest.raises(IntegrationError, match=message) as raised:
        WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message", VISIT)
    assert value not in str(raised.value)
    assert requests == []


def test_whatsapp_cloud_visit_message_rejects_bad_details_before_any_request(monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch, WHATSAPP_CLOUD, "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION")
    with pytest.raises(IntegrationError, match="whatsapp_cloud: starts_at must include a UTC offset"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message",
                               {**VISIT, "starts_at": "2027-01-03T11:00:00"})
    assert requests == []


def test_whatsapp_cloud_visit_message_never_exposes_provider_errors(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch, WHATSAPP_CLOUD, "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION")
    responses.append(httpx.Response(401, json={"error": {"message": "sensitive rejected detail"}}))
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError, match="^whatsapp_cloud: HTTP 401$") as raised:
        WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message", VISIT)
    assert "sensitive rejected detail" not in str(raised.value) + caplog.text
    assert CREDENTIALS["WHATSAPP_TOKEN"] not in caplog.text
    assert len(requests) == 1


def test_wabridge_visit_message_prepares_documented_request(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch, WABRIDGE, "WABRIDGE_VISIT_TEMPLATE_REMINDER")
    responses.append(httpx.Response(200, json=BRIDGE_RESPONSE))
    with caplog.at_level(logging.DEBUG):
        result = WABRIDGE.execute("wabridge_send_visit_message", {**VISIT, "kind": "reminder"})
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://web.wabridge.com/api/createmessage"
    assert json.loads(request.content) == {
        "app-key": "fake-bridge-app",
        "auth-key": "fake-bridge-auth",
        "destination_number": "919876543210",
        "template_id": "4100000000002",
        "device_id": "mock-device",
        "variables": PARAMETERS,
        "button_variable": [],
        "media": "",
        "message": "",
    }
    assert result.reference == "bridge-visit-id" and result.raw == BRIDGE_RESPONSE
    assert CREDENTIALS["WABRIDGE_AUTH_KEY"] not in caplog.text


def test_wabridge_visit_message_requires_the_template_for_that_kind(monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch, WABRIDGE, "WABRIDGE_VISIT_TEMPLATE_REMINDER")
    with pytest.raises(NotConfigured, match="wabridge: not configured"):
        WABRIDGE.execute("wabridge_send_visit_message", VISIT)
    assert requests == []


def test_wabridge_visit_message_reports_provider_refusal(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch, WABRIDGE, "WABRIDGE_VISIT_TEMPLATE_CONFIRMATION")
    responses.append(httpx.Response(200, json={"status": False, "message": "sensitive rejected detail"}))
    with pytest.raises(IntegrationError, match="^wabridge: provider refused the message$") as raised:
        WABRIDGE.execute("wabridge_send_visit_message", VISIT)
    assert "sensitive rejected detail" not in str(raised.value)
    assert len(requests) == 1


def test_resend_visit_email_prepares_documented_request(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch, RESEND)
    responses.append(httpx.Response(200, json={"id": "resend-visit-id"}))
    with caplog.at_level(logging.DEBUG):
        result = RESEND.execute("resend_send_visit_email", {
            **VISIT, "from_email": "visits@propvance.example",
            "to_email": "asha@example.test",
        })
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["authorization"] == "Bearer fake-resend-key"
    payload = json.loads(request.content)
    assert payload["from"] == "visits@propvance.example"
    assert payload["to"] == ["asha@example.test"]
    assert payload["subject"] == "Aapki site visit confirm hai - Palm Grove 3BHK"
    assert VISIT_TIME in payload["text"] and VISIT["reschedule_url"] in payload["text"]
    assert "<html" not in payload["html"] and VISIT["reschedule_url"] in payload["html"]
    assert result.reference == "resend-visit-id"
    assert CREDENTIALS["RESEND_API_KEY"] not in caplog.text


@pytest.mark.parametrize("field,value", [
    ("to_email", "not-an-address"),
    ("to_email", "a@example.test, b@example.test"),
    ("from_email", "visits@"),
])
def test_resend_visit_email_rejects_bad_addresses(monkeypatch, fake_http, field, value):
    requests, _ = fake_http
    configure(monkeypatch, RESEND)
    params = {**VISIT, "from_email": "visits@propvance.example",
              "to_email": "asha@example.test", field: value}
    with pytest.raises(IntegrationError, match=f"resend: {field} must be a single email address"):
        RESEND.execute("resend_send_visit_email", params)
    assert requests == []


def test_visit_tools_are_listed_with_their_lifecycle_kinds():
    for adapter in (WHATSAPP_CLOUD, WABRIDGE, RESEND):
        tool = next(entry for entry in adapter.tools()
                    if entry["name"].endswith("send_visit_message")
                    or entry["name"].endswith("send_visit_email"))
        assert tool["input_schema"]["properties"]["kind"]["enum"] == list(visits.VISIT_KINDS)
        assert {"kind", "starts_at", "reschedule_url"} <= set(tool["input_schema"]["required"])
