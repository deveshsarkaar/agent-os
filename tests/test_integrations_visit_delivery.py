"""WhatsApp delivery receipts and the email half of the site-visit flow.

All provider traffic is mocked; nothing here contacts Meta, SendGrid, Brevo or
Resend.
"""

import hashlib
import hmac
import json
import time

import httpx
import pytest

from app.integrations.adapters import _visit_messages as visits
from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.brevo import ADAPTER as BREVO
from app.integrations.adapters.resend import ADAPTER as RESEND
from app.integrations.adapters.sendgrid import ADAPTER as SENDGRID
from app.integrations.adapters.whatsapp_cloud import ADAPTER as WHATSAPP_CLOUD

APP_SECRET = "fake-app-secret"
VISIT = {
    "kind": "reminder",
    "to": "+919876543210",
    "lead_name": "Asha Verma",
    "property_name": "Palm Grove 3BHK",
    "starts_at": "2027-01-03T05:30:00Z",
    "agent_name": "Ravi Sharma",
    "reschedule_url": "https://gharleads.example/visit/reschedule?id=42",
}
EMAIL = {"from_email": "visits@propvance.example", "to_email": "asha@example.test"}
WHATSAPP_RESPONSE = {"messaging_product": "whatsapp", "messages": [{"id": "wamid.visit"}]}


@pytest.fixture(autouse=True)
def provider_env(monkeypatch):
    for name in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID", "WHATSAPP_APP_SECRET",
                 "WHATSAPP_VISIT_TEMPLATE_REMINDER", "SENDGRID_API_KEY",
                 "BREVO_API_KEY", "RESEND_API_KEY", "WHATSAPP_TEMPLATE_LANGUAGE"):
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


def configure_whatsapp(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "fake-meta-token")
    monkeypatch.setenv("WHATSAPP_PHONE_ID", "1234567890")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", APP_SECRET)
    monkeypatch.setenv("WHATSAPP_VISIT_TEMPLATE_REMINDER", "visit_reminder")


def status_payload(*statuses, when=None, field="messages"):
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "102290129340398",
            "time": int(time.time()) if when is None else when,
            "changes": [{
                "field": field,
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"display_phone_number": "15550783881",
                                 "phone_number_id": "1234567890"},
                    "statuses": list(statuses),
                },
            }],
        }],
    }


def sign(raw: str, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()


def deliver(body: dict, secret: str = APP_SECRET, signature: str | None = None):
    raw = json.dumps(body)
    return WHATSAPP_CLOUD.execute(
        "whatsapp_cloud_parse_delivery_receipts",
        {"raw_body": raw, "signature": signature if signature is not None else sign(raw, secret)},
    )


def test_status_callback_becomes_delivery_receipts(monkeypatch, fake_http):
    requests, _ = fake_http
    configure_whatsapp(monkeypatch)
    body = status_payload(
        {"id": "wamid.one", "status": "sent", "timestamp": "1767225600",
         "recipient_id": "919876543210", "biz_opaque_callback_data": "visit-42"},
        {"id": "wamid.one", "status": "delivered", "timestamp": "1767225660",
         "recipient_id": "919876543210", "biz_opaque_callback_data": "visit-42"},
        {"id": "wamid.one", "status": "read", "timestamp": "1767225720",
         "recipient_id": "919876543210"},
        {"id": "wamid.two", "status": "failed", "timestamp": "1767225780",
         "recipient_id": "919876543211",
         "errors": [{"code": 131049, "title": "not delivered", "message": "not delivered"}]},
        {"id": "wamid.three", "status": "played", "timestamp": "1767225840"},
    )
    result = deliver(body)
    receipts = result.raw["receipts"]
    assert result.raw["count"] == 4
    assert [item["state"] for item in receipts] == ["sent", "delivered", "read", "failed"]
    assert receipts[0] == {
        "provider": "whatsapp_cloud",
        "message_id": "wamid.one",
        "state": "sent",
        "recipient": "919876543210",
        "occurred_at": 1767225600,
        "tracking_id": "visit-42",
        "error_code": None,
    }
    assert receipts[2]["tracking_id"] is None
    assert receipts[3]["error_code"] == 131049
    assert requests == []


def test_repeated_status_in_one_callback_is_reported_once(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    duplicate = {"id": "wamid.same", "status": "delivered", "timestamp": "1767225660"}
    result = deliver(status_payload(duplicate, dict(duplicate)))
    assert result.raw["count"] == 1


def test_callback_without_statuses_is_not_a_failure(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    body = status_payload(field="message_template_status_update")
    body["entry"][0]["changes"][0]["value"] = {"messaging_product": "whatsapp",
                                               "messages": [{"id": "wamid.inbound"}]}
    result = deliver(body)
    assert result.raw == {"count": 0, "receipts": []}


def test_bad_signature_is_refused(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    body = status_payload({"id": "wamid.bad", "status": "delivered", "timestamp": "1767225660"})
    raw = json.dumps(body)
    with pytest.raises(IntegrationError, match=r"^whatsapp_cloud: webhook rejected \(bad_signature\)$"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_parse_delivery_receipts",
                               {"raw_body": raw, "signature": sign(raw, "another-secret")})
    assert fake_http[0] == []


def test_missing_signature_is_refused_before_verification(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    with pytest.raises(IntegrationError, match="^whatsapp_cloud: signature is required$"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_parse_delivery_receipts",
                               {"raw_body": "{}", "signature": "  "})
    assert fake_http[0] == []


def test_replayed_delivery_is_refused(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    body = status_payload({"id": "wamid.replay", "status": "delivered", "timestamp": "1767225660"})
    deliver(body)
    with pytest.raises(IntegrationError, match=r"webhook rejected \(replayed\)$"):
        deliver(body)


def test_stale_callback_is_refused(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    body = status_payload({"id": "wamid.stale", "status": "delivered", "timestamp": "1767225660"},
                          when=int(time.time()) - 8 * 24 * 3600)
    with pytest.raises(IntegrationError, match=r"webhook rejected \(stale_timestamp\)$"):
        deliver(body)


def test_unknown_status_is_refused_rather_than_guessed(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    body = status_payload({"id": "wamid.new", "status": "deleted", "timestamp": "1767225660"})
    with pytest.raises(IntegrationError, match="^whatsapp_cloud: payload has an unknown message status$"):
        deliver(body)


def test_a_foreign_payload_is_refused(monkeypatch, fake_http):
    fake_http[0].clear()
    configure_whatsapp(monkeypatch)
    with pytest.raises(IntegrationError, match="not a WhatsApp Business Account callback"):
        deliver({"object": "page", "entry": []})


def test_receipts_need_the_app_secret(monkeypatch, fake_http):
    fake_http[0].clear()
    monkeypatch.setenv("WHATSAPP_TOKEN", "fake-meta-token")
    monkeypatch.setenv("WHATSAPP_PHONE_ID", "1234567890")
    body = status_payload({"id": "wamid.nosecret", "status": "delivered", "timestamp": "1767225660"})
    with pytest.raises(NotConfigured, match="^whatsapp_cloud: not configured$"):
        deliver(body)


def test_visit_message_carries_the_tracking_id_the_receipt_echoes(monkeypatch, fake_http):
    requests, responses = fake_http
    configure_whatsapp(monkeypatch)
    responses.append(httpx.Response(200, json=WHATSAPP_RESPONSE))
    WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message",
                           {**VISIT, "tracking_id": "visit-42"})
    (request,) = requests
    assert json.loads(request.content)["biz_opaque_callback_data"] == "visit-42"

    body = status_payload({"id": "wamid.visit", "status": "delivered",
                           "timestamp": "1767225660", "biz_opaque_callback_data": "visit-42"})
    receipt = deliver(body).raw["receipts"][0]
    assert receipt["tracking_id"] == "visit-42"
    assert receipt["message_id"] == "wamid.visit"


@pytest.mark.parametrize("tracking", ["visit\n42", "v" * 513, 42])
def test_tracking_id_must_be_printable_and_bounded(monkeypatch, fake_http, tracking):
    requests, _ = fake_http
    configure_whatsapp(monkeypatch)
    with pytest.raises(IntegrationError, match="tracking_id must be 1 to 512 printable characters"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_send_visit_message",
                               {**VISIT, "tracking_id": tracking})
    assert requests == []


def test_sendgrid_visit_email_prepares_documented_request(monkeypatch, fake_http):
    requests, responses = fake_http
    monkeypatch.setenv("SENDGRID_API_KEY", "fake-sendgrid-key")
    responses.append(httpx.Response(202, headers={"X-Message-ID": "sg-visit-id"}))
    result = SENDGRID.execute("sendgrid_send_visit_email", {**VISIT, **EMAIL})
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.sendgrid.com/v3/mail/send"
    assert request.headers["authorization"] == "Bearer fake-sendgrid-key"
    payload = json.loads(request.content)
    assert payload["from"] == {"email": EMAIL["from_email"]}
    assert payload["personalizations"] == [{"to": [{"email": EMAIL["to_email"]}]}]
    assert payload["subject"] == "Reminder: aapki site visit - Palm Grove 3BHK"
    assert [part["type"] for part in payload["content"]] == ["text/plain", "text/html"]
    assert result.reference == "sg-visit-id"


def test_sendgrid_visit_email_refuses_an_address_list(monkeypatch, fake_http):
    requests, _ = fake_http
    monkeypatch.setenv("SENDGRID_API_KEY", "fake-sendgrid-key")
    with pytest.raises(IntegrationError, match="sendgrid: to_email must be a single email address"):
        SENDGRID.execute("sendgrid_send_visit_email",
                         {**VISIT, **EMAIL, "to_email": "asha@example.test, ravi@example.test"})
    assert requests == []


def test_sendgrid_visit_email_needs_a_message_id(monkeypatch, fake_http):
    _, responses = fake_http
    monkeypatch.setenv("SENDGRID_API_KEY", "fake-sendgrid-key")
    responses.append(httpx.Response(202))
    with pytest.raises(IntegrationError, match="do not resend automatically"):
        SENDGRID.execute("sendgrid_send_visit_email", {**VISIT, **EMAIL})


def test_brevo_visit_email_prepares_documented_request(monkeypatch, fake_http):
    requests, responses = fake_http
    monkeypatch.setenv("BREVO_API_KEY", "fake-brevo-key")
    responses.append(httpx.Response(201, json={"messageId": "brevo-visit-id"}))
    result = BREVO.execute("brevo_send_visit_email", {**VISIT, **EMAIL})
    (request,) = requests
    assert str(request.url) == "https://api.brevo.com/v3/smtp/email"
    assert request.headers["api-key"] == "fake-brevo-key"
    payload = json.loads(request.content)
    assert payload["sender"] == {"email": EMAIL["from_email"]}
    assert payload["to"] == [{"email": EMAIL["to_email"]}]
    assert payload["subject"] == "Reminder: aapki site visit - Palm Grove 3BHK"
    assert VISIT["reschedule_url"] in payload["textContent"]
    assert VISIT["reschedule_url"] in payload["htmlContent"]
    assert result.reference == "brevo-visit-id"


def test_brevo_visit_email_rejects_a_bad_address(monkeypatch, fake_http):
    requests, _ = fake_http
    monkeypatch.setenv("BREVO_API_KEY", "fake-brevo-key")
    with pytest.raises(IntegrationError, match="brevo: from_email must be a single email address"):
        BREVO.execute("brevo_send_visit_email", {**VISIT, **EMAIL, "from_email": "visits@"})
    assert requests == []


def test_brevo_visit_email_needs_a_message_id(monkeypatch, fake_http):
    _, responses = fake_http
    monkeypatch.setenv("BREVO_API_KEY", "fake-brevo-key")
    responses.append(httpx.Response(201, json={}))
    with pytest.raises(IntegrationError, match="brevo: response lacks a message ID"):
        BREVO.execute("brevo_send_visit_email", {**VISIT, **EMAIL})


def test_every_email_provider_sends_the_same_visit_copy(monkeypatch, fake_http):
    requests, responses = fake_http
    monkeypatch.setenv("SENDGRID_API_KEY", "fake-sendgrid-key")
    monkeypatch.setenv("BREVO_API_KEY", "fake-brevo-key")
    monkeypatch.setenv("RESEND_API_KEY", "fake-resend-key")
    responses.extend([
        httpx.Response(202, headers={"X-Message-ID": "sg"}),
        httpx.Response(201, json={"messageId": "brevo"}),
        httpx.Response(200, json={"id": "resend"}),
    ])
    SENDGRID.execute("sendgrid_send_visit_email", {**VISIT, **EMAIL})
    BREVO.execute("brevo_send_visit_email", {**VISIT, **EMAIL})
    RESEND.execute("resend_send_visit_email", {**VISIT, **EMAIL})
    sendgrid, brevo, resend = (json.loads(request.content) for request in requests)
    expected = visits.email_content("reminder", visits.parse_visit(VISIT))
    assert sendgrid["subject"] == brevo["subject"] == resend["subject"] == expected[0]
    assert sendgrid["content"][0]["value"] == brevo["textContent"] == resend["text"] == expected[1]
    assert sendgrid["content"][1]["value"] == brevo["htmlContent"] == resend["html"] == expected[2]


def test_visit_email_tools_are_declared_with_their_lifecycle_kinds():
    for adapter in (SENDGRID, BREVO, RESEND):
        tool = next(entry for entry in adapter.tools()
                    if entry["name"].endswith("send_visit_email"))
        assert tool["input_schema"]["properties"]["kind"]["enum"] == list(visits.VISIT_KINDS)
        assert {"kind", "starts_at", "reschedule_url"} <= set(tool["input_schema"]["required"])
