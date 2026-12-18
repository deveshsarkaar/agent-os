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
    """Mock HTTP client: records calls, never touches the network."""

    def __init__(self, response=None, exc=None):
        self.response = response or FakeResponse()
        self.exc = exc
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append((url, json, headers))
        if self.exc is not None:
            raise self.exc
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
    transport = WhatsAppTransport(client=client)
    # Empty text is fine for a template send, and the id stays idempotent.
    first = transport.send(7, "9876543210", "", template="visit_reminder")
    second = transport.send(7, "9876543210", "", template="visit_reminder")
    assert first == second
    body = client.calls[0][1]
    assert body["type"] == "template" and body["template"]["name"] == "visit_reminder"
    assert body["template"]["language"] == {"code": "en"}


def test_text_at_cap_is_sent():
    client = FakeClient()
    WhatsAppTransport(client=client).send(7, "9876543210", "x" * 4000)
    assert len(client.calls) == 1


def test_long_text_channel_error():
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, "9876543210", "x" * 4001)
    assert exc.value.code == "whatsapp_too_long"
    assert client.calls == []


@pytest.mark.parametrize("phone", ["12345", "abc", "1" * 16, ""])
def test_bad_phone_channel_error(phone):
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, phone, "hi")
    assert exc.value.code == "invalid_phone"
    assert client.calls == []


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text_channel_error(text):
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, "9876543210", text)
    assert exc.value.code == "empty_text"
    assert client.calls == []


def test_not_configured_channel_error(monkeypatch):
    monkeypatch.delenv("WHATSAPP_TOKEN")
    monkeypatch.delenv("WHATSAPP_PHONE_ID")
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, "9876543210", "hi")
    assert exc.value.code == "not_configured"
    assert client.calls == []


def test_http_error_channel_error_with_code():
    client = FakeClient(FakeResponse(401, {"error": {"message": "bad token"}}))
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, "9876543210", "hi")
    assert exc.value.code == "http_401"
    assert "401" in str(exc.value) and "bad token" in str(exc.value)


def test_request_failure_channel_error_with_code():
    client = FakeClient(exc=ConnectionError("network down"))
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(7, "9876543210", "hi")
    assert exc.value.code == "request_failed"


def test_channel_error_code_defaults_to_none():
    # Backward compat: existing ChannelError("...") raises keep working.
    assert ChannelError("boom").code is None
    assert ChannelError("boom", code="http_500").code == "http_500"


def test_existing_outbound_message_pattern_still_works():
    client = FakeClient()
    result = WhatsAppTransport(client=client).send(
        OutboundMessage(to="+91 98765 43210", text="hello"))
    assert result == {"channel": "whatsapp", "id": "wamid.1"}
    # Phone is normalised to digits, same as the tenant path.
    assert client.calls[0][1]["to"] == "919876543210"


def test_outbound_message_long_text_code():
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(
            OutboundMessage(to="9876543210", text="x" * 4001))
    assert exc.value.code == "whatsapp_too_long"
    assert client.calls == []


@pytest.mark.parametrize("phone", ["12345", "abc", ""])
def test_outbound_message_bad_phone_code(phone):
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(OutboundMessage(to=phone, text="hi"))
    assert exc.value.code == "invalid_phone"
    assert client.calls == []


@pytest.mark.parametrize("text", ["", "   "])
def test_outbound_message_empty_text_code(text):
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(
            OutboundMessage(to="9876543210", text=text))
    assert exc.value.code == "empty_text"
    assert client.calls == []


def test_outbound_message_not_configured_code(monkeypatch):
    monkeypatch.delenv("WHATSAPP_TOKEN")
    monkeypatch.delenv("WHATSAPP_PHONE_ID")
    client = FakeClient()
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(
            OutboundMessage(to="9876543210", text="hi"))
    assert exc.value.code == "not_configured"
    assert client.calls == []


def test_outbound_message_http_error_code():
    client = FakeClient(FakeResponse(429, {"error": {"message": "rate limited"}}))
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(
            OutboundMessage(to="9876543210", text="hi"))
    assert exc.value.code == "http_429"
    assert "rate limited" in str(exc.value)


def test_outbound_message_request_failure_code():
    client = FakeClient(exc=ConnectionError("network down"))
    with pytest.raises(ChannelError) as exc:
        WhatsAppTransport(client=client).send(
            OutboundMessage(to="9876543210", text="hi"))
    assert exc.value.code == "request_failed"
