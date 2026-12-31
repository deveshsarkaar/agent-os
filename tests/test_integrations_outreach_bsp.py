"""Provider behaviour for the WhatsApp BSP adapters: Interakt and Gupshup.

``test_integrations_matrix.py`` proves the uniform contract. This module covers
what is specific to the two business solution providers: Interakt's API key in a
Basic header and its Template body, Gupshup's ``apikey`` header with one
urlencoded JSON form field, and the responses that must not read as success.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import base as base_module
from app.integrations.adapters.base import IntegrationError
from app.integrations.adapters.gupshup import ADAPTER as GUPSHUP
from app.integrations.adapters.interakt import ADAPTER as INTERAKT

_FAKE = "example-credential-only"
_TEMPLATE_ID = "c6aecef6-bcb0-4fb1-8100-28c094e3bc6b"


@pytest.fixture
def http(monkeypatch):
    state = SimpleNamespace(requests=[], replies=[])

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", lambda _seconds: None)
    for env in INTERAKT.auth:
        monkeypatch.setenv(env, _FAKE)
    for env, value in zip(GUPSHUP.auth, (_FAKE, "ghar-leads", "917834811114")):
        monkeypatch.setenv(env, value)
    return state


def test_interakt_sends_a_template_with_its_api_key_in_a_basic_header(http):
    http.replies = [httpx.Response(200, json={
        "result": True, "message": "Message created successfully", "id": "6c2d7175-fddd",
    })]
    result = INTERAKT.execute("interakt_send_template", {
        "country_code": "+91", "phone_number": "9876543210",
        "template_name": "visit_confirmation", "language_code": "en",
        "body_values": ["Asha", "3BHK Whitefield"], "campaign_id": "camp-1",
    })
    request = http.requests[0]
    assert str(request.url) == "https://api.interakt.ai/v1/public/message/"
    assert request.headers["Authorization"] == f"Basic {_FAKE}"
    body = json.loads(request.content)
    assert body["countryCode"] == "+91"
    assert body["phoneNumber"] == "9876543210"
    assert body["type"] == "Template"
    assert body["template"] == {
        "name": "visit_confirmation",
        "languageCode": "en",
        "bodyValues": ["Asha", "3BHK Whitefield"],
    }
    assert body["campaignId"] == "camp-1"
    assert result.reference == "6c2d7175-fddd"


def test_interakt_refuses_a_response_that_did_not_create_a_message(http):
    http.replies = [httpx.Response(200, json={"result": False, "message": "invalid template"})]
    with pytest.raises(IntegrationError, match="^interakt: response did not confirm the message$"):
        INTERAKT.execute("interakt_send_template", {
            "country_code": "+91", "phone_number": "9876543210",
            "template_name": "visit_confirmation", "language_code": "en",
        })


def test_gupshup_posts_one_urlencoded_form_with_its_apikey_header(http):
    http.replies = [httpx.Response(200, json={"status": "submitted", "messageId": "ee4a68a0"})]
    result = GUPSHUP.execute("gupshup_send_template", {
        "destination": "919876543210", "template_id": _TEMPLATE_ID,
        "params": ["Asha", "3BHK Whitefield"],
    })
    request = http.requests[0]
    assert str(request.url) == "https://api.gupshup.io/wa/api/v1/template/msg"
    assert request.headers["apikey"] == _FAKE
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    form = dict(httpx.QueryParams(request.content.decode()))
    assert form["channel"] == "whatsapp"
    assert form["source"] == "917834811114"
    assert form["destination"] == "919876543210"
    assert form["src.name"] == "ghar-leads"
    assert json.loads(form["template"]) == {
        "id": _TEMPLATE_ID, "params": ["Asha", "3BHK Whitefield"],
    }
    assert "message" not in form
    assert result.reference == "ee4a68a0"


def test_gupshup_adds_the_media_header_when_the_template_needs_one(http):
    http.replies = [httpx.Response(200, json={"status": "submitted", "messageId": "ee4a68a0"})]
    GUPSHUP.execute("gupshup_send_template", {
        "destination": "919876543210", "template_id": _TEMPLATE_ID,
        "params": ["Asha"],
        "media": {"type": "document", "link": "https://example.com/agreement.pdf"},
    })
    form = dict(httpx.QueryParams(http.requests[0].content.decode()))
    assert json.loads(form["message"]) == {
        "type": "document", "document": {"link": "https://example.com/agreement.pdf"},
    }


def test_gupshup_refuses_a_response_that_was_not_submitted(http):
    http.replies = [httpx.Response(200, json={"status": "error", "message": "invalid template id"})]
    with pytest.raises(IntegrationError, match="^gupshup: response did not confirm the message$"):
        GUPSHUP.execute("gupshup_send_template", {
            "destination": "919876543210", "template_id": _TEMPLATE_ID, "params": [],
        })
