import hashlib

import pytest

from app.connectors.base import ChannelError, OutboundMessage
from app.connectors.whatsapp import WhatsAppTransport, message_id


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {"messages": [{"id": "wamid.1"}]}
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, response=None):
        self.response = response or FakeResponse()
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append((url, json, headers))
        return self.response


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "test-token")
    monkeypatch.setenv("WHATSAPP_PHONE_ID", "123456")


def test_send_returns_idempotent_message_id():
    client = FakeClient()
    transport = WhatsAppTransport(client=client)
    first = transport.send(7, "+91 98765 43210", "Namaste")
    second = transport.send(7, "919876543210", "Namaste")
    expected = "wa_" + hashlib.sha256(b"7+919876543210+Namaste").hexdigest()
    assert first == second == expected == message_id(7, "919876543210", "Namaste")
    assert client.calls[0][1]["to"] == "919876543210"
    assert client.calls[0][1]["type"] == "text"


def test_template_send():
    client = FakeClient()
    WhatsAppTransport(client=client).send(7, "9876543210", "", template="visit_reminder")
    body = client.calls[0][1]
    assert body["type"] == "template" and body["template"]["name"] == "visit_reminder"


def test_long_text_channel_error():
    with pytest.raises(ChannelError):
        WhatsAppTransport(client=FakeClient()).send(7, "9876543210", "x" * 4001)


@pytest.mark.parametrize("phone", ["12345", "abc", "1" * 16, ""])
def test_bad_phone_channel_error(phone):
    with pytest.raises(ChannelError):
        WhatsAppTransport(client=FakeClient()).send(7, phone, "hi")


def test_http_error_channel_error_with_code():
    client = FakeClient(FakeResponse(401, {"error": {"message": "bad token"}}))
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, "9876543210", "hi")
    assert "401" in str(exc.value) and "bad token" in str(exc.value)


def test_existing_outbound_message_pattern_still_works():
    client = FakeClient()
    result = WhatsAppTransport(client=client).send(
        OutboundMessage(to="919876543210", text="hello"))
    assert result == {"channel": "whatsapp", "id": "wamid.1"}
