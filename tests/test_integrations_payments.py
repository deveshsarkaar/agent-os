"""Provider behaviour for the payment adapters: Cashfree and PayU.

The uniform matrix in ``test_integrations_matrix.py`` proves every adapter has a
schema, a NotConfigured path, an invalid-input path, a provider-error path and
one mocked success. This module covers what is specific to these two: the exact
headers each provider reads, the body each one expects, the token exchange PayU
needs before a link can be created, and the responses that must not be reported
as success.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import base as base_module
from app.integrations.adapters.base import IntegrationError
from app.integrations.adapters.cashfree import API_VERSION
from app.integrations.adapters.cashfree import ADAPTER as CASHFREE
from app.integrations.adapters.payu import ADAPTER as PAYU

_FAKE = "example-credential-only"

_CASHFREE_LINK = {
    "cf_link_id": "1996567",
    "link_id": "booking-token-1",
    "link_status": "ACTIVE",
    "link_url": "https://payments.cashfree.com/links/abc123",
}
_PAYU_TOKEN = {"access_token": "payu-access-token", "expires_in": 7200, "token_type": "bearer"}
_PAYU_LINK = {
    "status": 0,
    "message": "paymentLink generated",
    "result": {"invoiceNumber": "INV-1", "paymentLink": "https://pp72.pmny.in/WxYzAbCdEfGh"},
}


@pytest.fixture
def http(monkeypatch):
    state = SimpleNamespace(requests=[], replies=[])

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", lambda _seconds: None)
    for adapter in (CASHFREE, PAYU):
        for env in adapter.auth:
            monkeypatch.setenv(env, _FAKE)
    PAYU.forget_cached_token()
    return state


def _link(**overrides):
    params = {"amount": 1499.5, "purpose": "Booking token", "reference_id": "booking-token-1"}
    params.update(overrides)
    return params


def test_cashfree_sends_its_three_headers_and_a_non_notifying_link(http):
    http.replies = [httpx.Response(200, json=_CASHFREE_LINK)]
    result = CASHFREE.execute("cashfree_create_payment_link", _link())
    request = http.requests[0]
    assert request.url == "https://api.cashfree.com/pg/links"
    assert request.headers["x-client-id"] == _FAKE
    assert request.headers["x-client-secret"] == _FAKE
    assert request.headers["x-api-version"] == API_VERSION
    body = json.loads(request.content)
    assert body["link_amount"] == 1499.5
    assert body["link_currency"] == "INR"
    assert body["link_id"] == "booking-token-1"
    assert body["link_purpose"] == "Booking token"
    # Creating a link must never message the payer by itself.
    assert body["link_notify"] == {"send_email": False, "send_sms": False, "send_whatsapp": False}
    assert result.reference == "1996567"


def test_cashfree_rejects_a_response_without_a_link(http):
    http.replies = [httpx.Response(200, json={"link_status": "ACTIVE"})]
    with pytest.raises(IntegrationError, match="^cashfree: response did not confirm a payment link$"):
        CASHFREE.execute("cashfree_create_payment_link", _link())


def test_cashfree_rejects_sub_rupee_precision_before_transport(http):
    with pytest.raises(IntegrationError, match="^cashfree: amount has more than two decimals$"):
        CASHFREE.execute("cashfree_create_payment_link", _link(amount=10.005))
    assert http.requests == []


def test_payu_fetches_one_token_and_reuses_it(http):
    http.replies = [
        httpx.Response(200, json=_PAYU_TOKEN),
        httpx.Response(200, json=_PAYU_LINK),
        httpx.Response(200, json=_PAYU_LINK),
    ]
    params = {"amount": 1499, "description": "Order 42", "invoice_number": "INV-1"}
    first = PAYU.execute("payu_create_payment_link", dict(params))
    second = PAYU.execute("payu_create_payment_link", dict(params))
    assert len(http.requests) == 3, "the second call must reuse the cached token"
    token_request, link_request, _ = http.requests
    assert str(token_request.url) == "https://accounts.payu.in/oauth/token"
    assert b"grant_type=client_credentials" in token_request.content
    assert b"scope=create_payment_links" in token_request.content
    assert str(link_request.url) == "https://oneapi.payu.in/payment-links"
    assert link_request.headers["Authorization"] == "Bearer payu-access-token"
    assert link_request.headers["merchantId"] == _FAKE
    body = json.loads(link_request.content)
    assert body["subAmount"] == 1499
    assert body["description"] == "Order 42"
    assert body["source"] == "API"
    assert body["invoiceNumber"] == "INV-1"
    assert (body["viaEmail"], body["viaSms"], body["viaWhatsapp"]) == (False, False, False)
    assert first.reference == second.reference == "INV-1"


def test_payu_refuses_a_token_without_an_expiry(http):
    http.replies = [httpx.Response(200, json={"access_token": "payu-access-token"})]
    with pytest.raises(IntegrationError, match="^payu: token response carried no expiry$"):
        PAYU.execute("payu_create_payment_link",
                     {"amount": 10, "description": "Order 42", "invoice_number": "INV-1"})
    assert len(http.requests) == 1


def test_payu_refuses_a_link_response_with_a_nonzero_status(http):
    http.replies = [
        httpx.Response(200, json=_PAYU_TOKEN),
        httpx.Response(200, json={"status": -1, "message": "description is required.", "result": None}),
    ]
    with pytest.raises(IntegrationError, match="^payu: response did not confirm a payment link$"):
        PAYU.execute("payu_create_payment_link",
                     {"amount": 10, "description": "Order 42", "invoice_number": "INV-1"})


def test_payu_carries_delivery_only_when_asked(http):
    http.replies = [httpx.Response(200, json=_PAYU_TOKEN), httpx.Response(200, json=_PAYU_LINK)]
    PAYU.execute("payu_create_payment_link", {
        "amount": 1499, "description": "Order 42", "invoice_number": "INV-1",
        "customer": {"name": "Arjun Mehta", "email": "arjun@example.com"},
        "notify": {"email": True},
    })
    body = json.loads(http.requests[1].content)
    assert body["viaEmail"] is True
    assert body["customer"] == {"name": "Arjun Mehta", "email": "arjun@example.com"}


def test_the_smoke_checks_exit_zero_and_skip_without_credentials(monkeypatch):
    """The operator scripts must report SKIP, not fail, on an unset connector."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for script in ("check_cashfree.py", "check_payu.py"):
        for env in ("CASHFREE_CLIENT_ID", "CASHFREE_CLIENT_SECRET",
                    "PAYU_CLIENT_ID", "PAYU_CLIENT_SECRET", "PAYU_MERCHANT_ID"):
            monkeypatch.delenv(env, raising=False)
        result = subprocess.run([sys.executable, str(root / "scripts" / script)],
                                cwd=root, capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        key = script.removeprefix("check_").removesuffix(".py")
        assert f"SKIP {key}:" in result.stdout, result.stdout
