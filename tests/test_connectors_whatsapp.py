import json
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import httpx
import pytest

from app.connectors import ChannelError, OutboundMessage, Transport, WhatsAppTransport
from app.connectors import whatsapp

RECIPIENT = "synthetic-recipient"


@pytest.fixture
def sender(monkeypatch):
    sender_id = f"sender-{uuid4().hex}"
    monkeypatch.setenv("WHATSAPP_PHONE_ID", sender_id)
    monkeypatch.setenv("WHATSAPP_TOKEN", "test-placeholder")
    return sender_id


@pytest.fixture
def provider(sender):
    calls = []

    def accept(request):
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": f"wamid.synthetic-{len(calls)}"}]})

    with httpx.Client(transport=httpx.MockTransport(accept)) as client:
        yield client, calls


def test_text_at_limit_uses_cloud_api_and_returns_provider_id(sender, provider):
    client, calls = provider
    transport: Transport = WhatsAppTransport(client)
    text = "é" * 4000

    assert transport.configured()
    assert transport.send(OutboundMessage(RECIPIENT, text)) == {
        "channel": "whatsapp", "id": "wamid.synthetic-1",
    }
    request, = calls
    assert request.method == "POST"
    assert request.url == f"{whatsapp.GRAPH}/{sender}/messages"
    assert request.headers["Authorization"] == "Bearer test-placeholder"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp", "to": RECIPIENT, "type": "text", "text": {"body": text},
    }


def test_retains_image_and_caption_support(provider):
    client, calls = provider
    image_url = "https://example.test/image.png"
    WhatsAppTransport(client).send(OutboundMessage(RECIPIENT, "caption", media_url=image_url))

    assert json.loads(calls[0].content) == {
        "messaging_product": "whatsapp", "to": RECIPIENT, "type": "image",
        "image": {"link": image_url, "caption": "caption"},
    }


@pytest.mark.parametrize(("recipient", "text", "error"), [
    (" ", "body", "recipient is empty"),
    (RECIPIENT, " ", "body is empty"),
    (RECIPIENT, "x" * 4001, "body too long"),
])
def test_validation_precedes_any_post(provider, recipient, text, error):
    client, calls = provider
    with pytest.raises(ChannelError, match=error):
        WhatsAppTransport(client).send(OutboundMessage(recipient, text))
    assert not calls


@pytest.mark.parametrize("setting", ["WHATSAPP_PHONE_ID", "WHATSAPP_TOKEN"])
def test_unconfigured_transport_does_not_post(provider, monkeypatch, setting):
    client, calls = provider
    monkeypatch.delenv(setting)
    transport = WhatsAppTransport(client)
    assert not transport.configured()
    with pytest.raises(ChannelError, match="not configured"):
        transport.send(OutboundMessage(RECIPIENT, "body"))
    assert not calls


@pytest.mark.parametrize(("status", "content", "error"), [
    (302, b"", "HTTP 302"),
    (429, b'{"error":{"message":"private-details"}}', "HTTP 429"),
    (502, b"upstream unavailable", "HTTP 502"),
    (200, b"not JSON", "invalid JSON"),
    (200, b'{"error":{"message":"private-details"}}', "provider error"),
    (200, b"[]", "did not contain a message ID"),
    (200, b'{"messages":[]}', "did not contain a message ID"),
    (200, b'{"messages":[null]}', "did not contain a message ID"),
    (200, b'{"messages":[{"id":" "}]}', "did not contain a message ID"),
    (200, b'{"messages":[{"id":123}]}', "did not contain a message ID"),
])
def test_bad_provider_response_raises_sanitized_channel_error(sender, status, content, error):
    def respond(request):
        return httpx.Response(status, content=content, headers={"Location": "https://example.test/"})

    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
        with pytest.raises(ChannelError, match=error) as exc:
            WhatsAppTransport(client).send(OutboundMessage(RECIPIENT, "body"))
    assert "private-details" not in str(exc.value)


def keyed(text="body", *, tenant="tenant-a", key="step-1"):
    return OutboundMessage(RECIPIENT, text, meta={"tenant_id": tenant, "idempotency_key": key})


def test_timeout_is_typed_and_does_not_record_success(sender):
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("private-details", request=request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.synthetic"}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        transport = WhatsAppTransport(client)
        with pytest.raises(ChannelError, match="request failed") as exc:
            transport.send(keyed())
        assert "private-details" not in str(exc.value)
        assert attempts == 1
        assert transport.send(keyed())["id"] == "wamid.synthetic"
        assert transport.send(keyed())["id"] == "wamid.synthetic"
        assert attempts == 2


def test_keys_are_scoped_to_sender_and_tenant(provider, monkeypatch):
    client, calls = provider
    first = WhatsAppTransport(client).send(keyed())["id"]
    assert WhatsAppTransport(client).send(keyed())["id"] == first
    assert WhatsAppTransport(client).send(keyed(tenant="tenant-b"))["id"] != first
    monkeypatch.setenv("WHATSAPP_PHONE_ID", "other-sender")
    assert WhatsAppTransport(client).send(keyed())["id"] != first
    assert len(calls) == 3
    assert all("tenant_id" not in json.loads(call.content) for call in calls)
    assert all("idempotency_key" not in json.loads(call.content) for call in calls)


def test_keyed_send_without_tenant_fails_closed(provider):
    client, calls = provider
    with pytest.raises(ChannelError, match="requires a tenant"):
        WhatsAppTransport(client).send(keyed(tenant=""))
    assert not calls


def test_caller_controls_which_messages_are_duplicates(provider):
    client, calls = provider
    transport = WhatsAppTransport(client)
    first = transport.send(keyed())
    with pytest.raises(ChannelError, match="different message"):
        transport.send(keyed("different content"))
    assert transport.send(keyed(key="step-2")) != first
    unkeyed = OutboundMessage(RECIPIENT, "body")
    assert transport.send(unkeyed) != transport.send(unkeyed)
    assert len(calls) == 4


def test_receipt_cache_is_bounded_and_evicts_least_recently_used(provider, monkeypatch):
    client, calls = provider
    monkeypatch.setattr(whatsapp, "_receipts", OrderedDict())
    monkeypatch.setattr(whatsapp, "_RECEIPT_LIMIT", 2)
    transport = WhatsAppTransport(client)
    first = transport.send(keyed(key="first"))
    second = transport.send(keyed(key="second"))
    assert transport.send(keyed(key="first")) == first
    transport.send(keyed(key="third"))
    assert transport.send(keyed(key="first")) == first
    assert transport.send(keyed(key="second")) != second
    assert len(calls) == 4


@pytest.mark.parametrize("times_out", [False, True])
def test_concurrent_duplicates_share_one_attempt(sender, monkeypatch, times_out):
    started = Event()
    waiting = Event()
    finish = Event()
    calls = []

    class ObservedFuture(Future):
        def result(self, timeout=None):
            waiting.set()
            return super().result(timeout)

    def respond(request):
        calls.append(request)
        started.set()
        assert finish.wait(5), "test did not release the fake provider"
        if times_out:
            raise httpx.ReadTimeout("private-details", request=request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.synthetic"}]})

    monkeypatch.setattr(whatsapp, "Future", ObservedFuture)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client, ThreadPoolExecutor(2) as pool:
        first = pool.submit(WhatsAppTransport(client).send, keyed())
        try:
            assert started.wait(5)
            repeat = pool.submit(WhatsAppTransport(client).send, keyed())
            assert waiting.wait(5), "the replay did not wait for the first send"
            with pytest.raises(ChannelError, match="different message"):
                WhatsAppTransport(client).send(keyed("different while pending"))
        finally:
            finish.set()
        if times_out:
            for send in (first, repeat):
                with pytest.raises(ChannelError, match="request failed"):
                    send.result(timeout=5)
        else:
            assert first.result(timeout=5) == repeat.result(timeout=5)
    assert len(calls) == 1
