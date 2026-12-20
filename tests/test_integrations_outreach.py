"""Provider request contracts for outreach; all provider traffic is mocked."""

import json
import logging

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.brevo import ADAPTER as BREVO
from app.integrations.adapters.resend import ADAPTER as RESEND
from app.integrations.adapters.sendgrid import ADAPTER as SENDGRID
from app.integrations.adapters.telegram import ADAPTER as TELEGRAM
from app.integrations.adapters.wabridge import ADAPTER as WABRIDGE
from app.integrations.adapters.whatsapp_cloud import ADAPTER as WHATSAPP_CLOUD

CREDENTIALS = {
    "RESEND_API_KEY": "fake-resend-key",
    "SENDGRID_API_KEY": "fake-sendgrid-key",
    "BREVO_API_KEY": "fake-brevo-key",
    "TELEGRAM_BOT_TOKEN": "123456:fake-bot-token",
    "WHATSAPP_TOKEN": "fake-meta-token",
    "WHATSAPP_PHONE_ID": "1234567890",
    "WABRIDGE_APP_KEY": "fake-bridge-app",
    "WABRIDGE_AUTH_KEY": "fake-bridge-auth",
    "WABRIDGE_DEVICE_ID": "mock-device",
    "WABRIDGE_TEMPLATE_ID": "mock-template",
}
ADAPTERS = (RESEND, SENDGRID, BREVO, TELEGRAM, WHATSAPP_CLOUD, WABRIDGE)
MAIL_INPUT = {"from_email": "sender@example.test", "to_email": "recipient@example.test",
              "subject": "Test message", "text": "Hi", "html": "<p>Hi</p>"}
PHONE = "+12025550123"
BRIDGE_MESSAGE = {"status": True, "data": {"messageid": "bridge-message-id"}}
TEMPLATE_COMPONENTS = [{"type": "body", "parameters": [{"type": "text", "text": "order A"}]}]
WHATSAPP_BASE = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": PHONE}
WHATSAPP_TEMPLATE = {"name": "order_confirmation", "language": {"code": "en_US"},
                     "components": TEMPLATE_COMPONENTS}
WHATSAPP_RESPONSE = {"messaging_product": "whatsapp", "messages": [{"id": "wamid.test"}]}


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


def configure(monkeypatch, adapter):
    for name in adapter.auth:
        monkeypatch.setenv(name, CREDENTIALS[name])
    assert adapter.configured()


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda adapter: adapter.key)
def test_outreach_tool_contract_and_unconfigured(adapter, fake_http):
    requests, _ = fake_http
    assert adapter.department == "outreach"
    assert not adapter.configured()
    tools = adapter.tools()
    assert tools
    for tool in tools:
        assert tool["name"].startswith(f"{adapter.key}_") and tool["description"]
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        assert schema["properties"] and set(schema["required"]) <= set(schema["properties"])
        with pytest.raises(NotConfigured, match=adapter.key):
            adapter.execute(tool["name"], {})
    assert requests == []


@pytest.mark.parametrize(
    "adapter,action,params,url,expected_headers,expected_json,status,reply,response_headers,reference",
    [
        pytest.param(
            RESEND, "resend_send_email", MAIL_INPUT, "https://api.resend.com/emails",
            {"authorization": "Bearer fake-resend-key"},
            {"from": "sender@example.test", "to": ["recipient@example.test"], "subject": "Test message",
             "text": "Hi", "html": "<p>Hi</p>"},
            200, {"id": "resend-message-id"}, {}, "resend-message-id", id="resend",
        ),
        pytest.param(
            SENDGRID, "sendgrid_send_email", MAIL_INPUT, "https://api.sendgrid.com/v3/mail/send",
            {"authorization": "Bearer fake-sendgrid-key"},
            {"personalizations": [{"to": [{"email": "recipient@example.test"}]}],
             "from": {"email": "sender@example.test"}, "subject": "Test message",
             "content": [{"type": "text/plain", "value": "Hi"}, {"type": "text/html", "value": "<p>Hi</p>"}]},
            202, None, {"X-Message-ID": "sendgrid-message-id"}, "sendgrid-message-id", id="sendgrid",
        ),
        pytest.param(
            BREVO, "brevo_send_email", MAIL_INPUT, "https://api.brevo.com/v3/smtp/email",
            {"api-key": "fake-brevo-key"},
            {"sender": {"email": "sender@example.test"}, "to": [{"email": "recipient@example.test"}],
             "subject": "Test message", "textContent": "Hi", "htmlContent": "<p>Hi</p>"},
            201, {"messageId": "<brevo-message-id@example.test>"}, {}, "<brevo-message-id@example.test>", id="brevo",
        ),
        pytest.param(
            TELEGRAM, "telegram_send_message", {"chat_id": -10012345, "text": "Hi"},
            "https://api.telegram.org/bot123456:fake-bot-token/sendMessage", {},
            {"chat_id": -10012345, "text": "Hi"},
            200, {"ok": True, "result": {"message_id": 11}}, {}, "11", id="telegram",
        ),
        pytest.param(
            WHATSAPP_CLOUD, "whatsapp_cloud_send_text", {"to": PHONE, "text": "Hi"},
            "https://graph.facebook.com/v23.0/1234567890/messages", {"authorization": "Bearer fake-meta-token"},
            WHATSAPP_BASE | {"type": "text", "text": {"body": "Hi"}},
            200, WHATSAPP_RESPONSE, {}, "wamid.test", id="whatsapp_cloud_text",
        ),
        pytest.param(
            WHATSAPP_CLOUD, "whatsapp_cloud_send_template",
            {"to": PHONE, "template_name": "order_confirmation", "language_code": "en_US",
             "components": TEMPLATE_COMPONENTS},
            "https://graph.facebook.com/v23.0/1234567890/messages", {"authorization": "Bearer fake-meta-token"},
            WHATSAPP_BASE | {"type": "template", "template": WHATSAPP_TEMPLATE},
            200, WHATSAPP_RESPONSE, {}, "wamid.test", id="whatsapp_cloud_template",
        ),
        pytest.param(
            WABRIDGE, "wabridge_send_text", {"to": PHONE, "text": "Hi"},
            "https://web.wabridge.com/api/createmessage", {},
            {"app-key": "fake-bridge-app", "auth-key": "fake-bridge-auth", "destination_number": "12025550123",
             "template_id": "mock-template", "device_id": "mock-device", "variables": [], "button_variable": [],
             "media": "", "message": "Hi"},
            200, BRIDGE_MESSAGE, {}, "bridge-message-id", id="wabridge",
        ),
    ],
)
def test_outreach_prepares_documented_request(
    adapter, action, params, url, expected_headers, expected_json, status, reply, response_headers, reference,
    monkeypatch, fake_http, caplog,
):
    requests, responses = fake_http
    configure(monkeypatch, adapter)
    if adapter is WHATSAPP_CLOUD:
        configure(monkeypatch, WABRIDGE)  # A configured bridge must never take over the Cloud action.
    responses.append(httpx.Response(status, json=reply, headers=response_headers) if reply is not None
                     else httpx.Response(status, headers=response_headers))
    with caplog.at_level(logging.DEBUG):
        result = adapter.execute(action, params)
    assert len(requests) == 1 and not responses
    request = requests[0]
    assert request.method == "POST" and str(request.url) == url
    assert request.headers["content-type"] == "application/json"
    assert all(request.headers[key] == value for key, value in expected_headers.items())
    assert json.loads(request.content) == expected_json
    assert all(0 < timeout <= 15 for timeout in request.extensions["timeout"].values())
    assert result.ok and result.action == action and result.provider == adapter.key
    assert result.reference == reference
    assert result.raw == (reply if reply is not None else {"status_code": 202, "x-message-id": reference})
    assert all(CREDENTIALS[key] not in caplog.text for key in adapter.auth if "ID" not in key)


@pytest.mark.parametrize(
    "adapter,action,params,status,payload,http_failure",
    [
        (RESEND, "resend_send_email", MAIL_INPUT, 200, {"error": "sensitive rejected detail"}, False),
        (SENDGRID, "sendgrid_send_email", MAIL_INPUT, 202, None, False),
        (BREVO, "brevo_send_email", MAIL_INPUT, 201, {"messageId": None}, False),
        (TELEGRAM, "telegram_send_message", {"chat_id": 123, "text": "Hi"}, 200,
         {"ok": False, "description": "sensitive rejected detail"}, False),
        (WHATSAPP_CLOUD, "whatsapp_cloud_send_text", {"to": PHONE, "text": "Hi"}, 200, {"messages": []}, False),
        (WABRIDGE, "wabridge_send_text", {"to": PHONE, "text": "Hi"}, 200,
         {"status": False, "message": "sensitive rejected detail", "data": {"messageid": "ignored"}}, False),
        (WABRIDGE, "wabridge_send_text", {"to": PHONE, "text": "Hi"}, 200, {"data": ["bad structure"]}, False),
        (WABRIDGE, "wabridge_send_text", {"to": PHONE, "text": "Hi"}, 401,
         {"message": "sensitive rejected detail"}, True),
        (TELEGRAM, "telegram_send_message", {"chat_id": 123, "text": "Hi"}, 429,
         {"ok": False, "description": "sensitive rejected detail"}, True),
    ],
)
def test_outreach_never_makes_up_success_or_exposes_provider_errors(
    adapter, action, params, status, payload, http_failure, monkeypatch, fake_http, caplog,
):
    requests, responses = fake_http
    configure(monkeypatch, adapter)
    responses.append(httpx.Response(status, json=payload) if payload is not None else httpx.Response(status))
    match = f"{adapter.key}: HTTP {status}" if http_failure else f"{adapter.key}: "
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError, match=match) as exc:
        adapter.execute(action, params)
    assert len(requests) == 1 and not responses
    assert "sensitive rejected detail" not in str(exc.value)
    assert all(CREDENTIALS[key] not in str(exc.value) + caplog.text for key in adapter.auth)


def test_wabridge_never_uses_legacy_template_default(monkeypatch, fake_http):
    requests, _ = fake_http
    for name in WABRIDGE.auth[:-1]:
        monkeypatch.setenv(name, CREDENTIALS[name])
    assert not WABRIDGE.configured()
    with pytest.raises(NotConfigured, match="wabridge"):
        WABRIDGE.execute("wabridge_send_text", {"to": PHONE, "text": "Hi"})
    assert requests == []


@pytest.mark.parametrize("adapter,action,params,setting", [
    (TELEGRAM, "telegram_send_message", {"chat_id": 123, "text": "Hi"}, "TELEGRAM_BOT_TOKEN"),
    (WHATSAPP_CLOUD, "whatsapp_cloud_send_text", {"to": PHONE, "text": "Hi"}, "WHATSAPP_PHONE_ID"),
])
def test_outreach_rejects_invalid_configured_path_segment(adapter, action, params, setting, monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch, adapter)
    invalid = "bad-config/../other?private=synthetic"
    monkeypatch.setenv(setting, invalid)
    with pytest.raises(IntegrationError, match=f"{adapter.key}: invalid configured") as exc:
        adapter.execute(action, params)
    assert invalid not in str(exc.value)
    assert requests == []
