"""The T4 resilience contract, checked on the payment, eSign and WhatsApp adapters.

``test_integrations_resilience_complete.py`` proves the shared mechanism with a
probe adapter. This module proves the same behaviour reaches the shipped
adapters: each one declares an idempotency key, sends it as ``Idempotency-Key``
so a POST may be retried, refuses to send when the tenant's quota is spent, and
records a structured audit event that never carries a credential.
"""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import _quota
from app.integrations.adapters import base as base_module
from app.integrations.adapters import _observability
from app.integrations.adapters.base import RateLimited
from app.integrations.adapters.cashfree import ADAPTER as CASHFREE
from app.integrations.adapters.digio import ADAPTER as DIGIO
from app.integrations.adapters.gupshup import ADAPTER as GUPSHUP
from app.integrations.adapters.interakt import ADAPTER as INTERAKT
from app.integrations.adapters.payu import ADAPTER as PAYU

_FAKE = "example-credential-only"
_PDF = base64.b64encode(b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n").decode()
_TEMPLATE_ID = "c6aecef6-bcb0-4fb1-8100-28c094e3bc6b"

#: One valid call per adapter, the reply that confirms it, and the header name
#: that carries the retry key.
CASES = {
    "cashfree": {
        "adapter": CASHFREE,
        "tool": "cashfree_create_payment_link",
        "params": {"amount": 1499.5, "purpose": "Booking token"},
        "reply": {"cf_link_id": "1996567", "link_url": "https://payments.cashfree.com/links/x"},
    },
    "payu": {
        "adapter": PAYU,
        "tool": "payu_create_payment_link",
        "params": {"amount": 1499, "description": "Order 42", "invoice_number": "INV-1"},
        "reply": {"status": 0, "result": {"invoiceNumber": "INV-1", "paymentLink": "https://pp72.pmny.in/x"}},
        "token": {"access_token": "token-value", "expires_in": 7200},
    },
    "digio": {
        "adapter": DIGIO,
        "tool": "digio_create_esign_request",
        "params": {"file_name": "a.pdf", "file_data": _PDF,
                   "signers": [{"identifier": "v@example.com"}]},
        "reply": {"id": "DID-1"},
    },
    "interakt": {
        "adapter": INTERAKT,
        "tool": "interakt_send_template",
        "params": {"country_code": "+91", "phone_number": "9876543210",
                   "template_name": "visit", "language_code": "en"},
        "reply": {"result": True, "id": "m1"},
    },
    "gupshup": {
        "adapter": GUPSHUP,
        "tool": "gupshup_send_template",
        "params": {"destination": "919876543210", "template_id": _TEMPLATE_ID},
        "reply": {"status": "submitted", "messageId": "m1"},
    },
}


@pytest.fixture
def http(monkeypatch):
    state = SimpleNamespace(requests=[], replies=[])
    _quota.reset()

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", lambda _seconds: None)
    for case in CASES.values():
        for env in case["adapter"].auth:
            monkeypatch.setenv(env, _FAKE)
        if case["adapter"].key == "gupshup":
            monkeypatch.setenv("GUPSHUP_SOURCE_NUMBER", "917834811114")
    for adapter in {id(case["adapter"]): case["adapter"] for case in CASES.values()}.values():
        forget = getattr(adapter, "forget_cached_token", None)
        if forget is not None:
            forget()
    yield state
    _quota.reset()


def _queue(case):
    return ([httpx.Response(200, json=case["token"])] if "token" in case else []) + [
        httpx.Response(200, json=case["reply"])
    ]


@pytest.mark.parametrize("key", sorted(CASES))
def test_every_tool_declares_an_idempotency_key(key):
    case = CASES[key]
    tool = next(t for t in case["adapter"].tools() if t["name"] == case["tool"])
    assert "idempotency_key" in tool["input_schema"]["properties"]
    assert "idempotency_key" not in tool["input_schema"].get("required", ())


@pytest.mark.parametrize("key", sorted(CASES))
def test_a_declared_key_is_sent_as_the_idempotency_header(http, key):
    case = CASES[key]
    http.replies = _queue(case)
    params = dict(case["params"], idempotency_key="order-42")
    case["adapter"].execute(case["tool"], params)
    action_request = http.requests[-1]
    assert action_request.headers["Idempotency-Key"] == "order-42"


@pytest.mark.parametrize("key", sorted(CASES))
def test_a_retryable_status_is_retried_once_the_key_is_declared(http, monkeypatch, key):
    case = CASES[key]
    replies = ([httpx.Response(200, json=case["token"])] if "token" in case else [])
    replies += [httpx.Response(429, headers={"Retry-After": "1"}), httpx.Response(200, json=case["reply"])]
    http.replies = replies
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "20")
    params = dict(case["params"], idempotency_key="order-42")
    result = case["adapter"].execute(case["tool"], params)
    assert result.ok is True
    action_requests = [
        r for r in http.requests
        if r.headers.get("Idempotency-Key") == "order-42" and "/oauth/token" not in str(r.url)
    ]
    assert len(action_requests) == 2


@pytest.mark.parametrize("key", sorted(CASES))
def test_a_spent_quota_refuses_before_any_request(http, monkeypatch, key):
    case = CASES[key]
    # PayU spends two calls (token, then the link); the others spend one.
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "2" if key == "payu" else "1")
    monkeypatch.setenv("ADAPTER_QUOTA_WINDOW_SECONDS", "3600")
    http.replies = _queue(case) * 2
    case["adapter"].execute(case["tool"], dict(case["params"]))
    sent = len(http.requests)
    with pytest.raises(RateLimited):
        case["adapter"].execute(case["tool"], dict(case["params"]))
    assert len(http.requests) == sent


@pytest.mark.parametrize("key", sorted(CASES))
def test_the_audit_event_carries_no_credential(http, monkeypatch, key):
    case = CASES[key]
    events: list[dict] = []
    monkeypatch.setattr(_observability, "record_call", lambda **event: events.append(event))
    monkeypatch.setattr(base_module, "record_call", lambda **event: events.append(event))
    http.replies = _queue(case)
    case["adapter"].execute(case["tool"], dict(case["params"]))
    assert events, "an executed tool must record an audit event"
    encoded = json.dumps(events, default=str)
    assert _FAKE not in encoded
    assert events[-1]["status"] == "ok"
    assert events[-1]["adapter"] == key
