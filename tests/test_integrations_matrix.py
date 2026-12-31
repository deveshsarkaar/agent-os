"""The contract every adapter owes, checked for every adapter and every tool.

Department test modules cover provider-specific behaviour. This module is the
uniform matrix on top of them: for each adapter, a tools-schema check, a
NotConfigured check, an invalid-input check, a provider-error check and one
mocked HTTP success call. A new adapter fails here until it has all of them, so
the coverage report in ``app/integrations/contract_matrix.json`` cannot drift
from the code.

Set ``UPDATE_CONTRACT_MATRIX=1`` to rewrite the report after adding an adapter
or a tool.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.adapters import base as base_module
from app.integrations.adapters.base import IntegrationError, NotConfigured

REPORT_PATH = Path(__file__).resolve().parents[1] / "app/integrations/contract_matrix.json"
REPORT_MARKDOWN_PATH = REPORT_PATH.with_suffix(".md")

ADAPTER_IDS = [adapter.key for adapter in ALL_ADAPTERS]
TOOL_IDS = [f"{adapter.key}::{tool['name']}" for adapter in ALL_ADAPTERS for tool in adapter.tools()]

#: Environment each adapter needs beyond its declared credentials, so a success
#: call reaches the provider URL the adapter really uses.
EXTRA_ENV: dict[str, dict[str, str]] = {
    "exotel": {"EXOTEL_REGION": "singapore"},
    "telegram": {"TELEGRAM_BOT_TOKEN": "123456:fake-token"},
    "whatsapp_cloud": {"WHATSAPP_PHONE_ID": "1234567890"},
    "zoho_crm": {"ZOHO_CRM_API_DOMAIN": "https://www.zohoapis.in"},
    "zoho_bigin": {"ZOHO_BIGIN_API_DOMAIN": "https://www.zohoapis.in"},
    "freshsales": {"FRESHSALES_HOST": "acme.myfreshworks.com"},
    "wabridge": {"WABRIDGE_TEMPLATE_ID": "visit_confirmation"},
    "salesforce": {"SALESFORCE_INSTANCE_URL": "https://example.my.salesforce.com"},
    "gupshup": {"GUPSHUP_SOURCE_NUMBER": "917834811114"},
}

#: One mocked provider success per adapter: the tool, valid input, the reply the
#: provider would send, and the reference the adapter must report back.
SUCCESS_CASES: dict[str, dict] = {
    "twilio_voice": {
        "tool": "twilio_voice_create_call",
        "params": {"from_number": "+919876543210", "to_number": "+919876543211", "message": "hi"},
        "status": 201, "body": {"sid": "CA123", "status": "queued"}, "reference": "CA123",
    },
    "exotel": {
        "tool": "exotel_connect_call",
        "params": {"from_number": "+919876543210", "to_number": "+919876543211", "caller_id": "+919876543212"},
        "body": {"Call": {"Sid": "cs1", "Status": "in-progress"}}, "reference": "cs1",
    },
    "vapi": {
        "tool": "vapi_create_call",
        "params": {"assistant_id": "a1", "phone_number_id": "p1", "to_number": "+919876543210"},
        "status": 201, "body": {"id": "call_1", "status": "queued"}, "reference": "call_1",
    },
    "retell": {
        "tool": "retell_create_phone_call",
        "params": {"from_number": "+919876543210", "to_number": "+919876543211"},
        "status": 201, "body": {"call_id": "call_1", "call_status": "registered"}, "reference": "call_1",
    },
    "plivo": {
        "tool": "plivo_create_call",
        "params": {"from_number": "+919876543210", "to_number": "+919876543211",
                   "answer_url": "https://example.com/answer"},
        "status": 201, "body": {"request_uuid": "r1", "message": "call fired"}, "reference": "r1",
    },
    "knowlarity": {
        "tool": "knowlarity_make_call",
        "params": {"k_number": "+919876543210", "agent_number": "+919876543211",
                   "customer_number": "+919876543212", "caller_id": "+919876543213",
                   "country_code": "IN"},
        "body": {"success": {"status": "success", "call_id": "c1"}}, "reference": "c1",
    },
    "resend": {
        "tool": "resend_send_email",
        "params": {"from_email": "a@example.com", "to_email": "b@example.com",
                   "subject": "hi", "text": "hello"},
        "body": {"id": "m1"}, "reference": "m1",
    },
    "sendgrid": {
        "tool": "sendgrid_send_email",
        "params": {"from_email": "a@example.com", "to_email": "b@example.com",
                   "subject": "hi", "text": "hello"},
        "status": 202, "headers": {"X-Message-ID": "m1"}, "body": None, "reference": "m1",
    },
    "brevo": {
        "tool": "brevo_send_email",
        "params": {"from_email": "a@example.com", "to_email": "b@example.com",
                   "subject": "hi", "text": "hello"},
        "status": 201, "body": {"messageId": "m1"}, "reference": "m1",
    },
    "telegram": {
        "tool": "telegram_send_message",
        "params": {"chat_id": "12345", "text": "hi"},
        "body": {"ok": True, "result": {"message_id": 1}}, "reference": "1",
    },
    "whatsapp_cloud": {
        "tool": "whatsapp_cloud_send_text",
        "params": {"to": "+919876543210", "text": "hi"},
        "body": {"messages": [{"id": "wamid.X"}]}, "reference": "wamid.X",
    },
    "wabridge": {
        "tool": "wabridge_send_text",
        "params": {"to": "+919876543210", "text": "hi"},
        "body": {"status": "success", "data": {"messageid": "m1"}}, "reference": "m1",
    },
    "hubspot": {
        "tool": "hubspot_create_contact",
        "params": {"email": "a@example.com"},
        "status": 201, "body": {"id": "123"}, "reference": "123",
    },
    "salesforce": {
        "tool": "salesforce_create_lead",
        "params": {"last_name": "Jain", "company": "Propvance"},
        "status": 201, "body": {"id": "00Q5g00000ABCDE", "success": True, "errors": []},
        "reference": "00Q5g00000ABCDE",
    },
    "leadsquared": {
        "tool": "leadsquared_create_lead",
        "params": {"email": "lead@example.com", "first_name": "Devesh"},
        "body": {"Status": "Success",
                 "Message": {"Id": "1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"}},
        "reference": "1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d",
    },
    "msg91": {
        "tool": "msg91_send_flow_sms",
        "params": {"template_id": "tpl_123456",
                   "recipients": [{"mobile": "919876543210", "variables": {"VAR1": "Devesh"}}]},
        "body": {"type": "success", "message": "req_123"},
        "reference": "req_123",
    },
    "leegality": {
        "tool": "leegality_create_sign_request",
        "params": {"profile_id": "prof_1", "document_name": "agreement.pdf",
                   "document_base64": "JVBERi0xLjQK",
                   "invitees": [{"name": "Devesh Jain", "email": "lead@example.com"}]},
        "body": {"status": 1, "data": {"documentId": "doc1234567"}},
        "reference": "doc1234567",
    },
    "zoho_crm": {
        "tool": "zoho_crm_create_lead",
        "params": {"last_name": "Jain"},
        "body": {"data": [{"code": "SUCCESS", "status": "success", "details": {"id": "1"}}]},
        "reference": "1",
    },
    "pipedrive": {
        "tool": "pipedrive_create_person",
        "params": {"name": "Jain"},
        "status": 201, "body": {"success": True, "data": {"id": 1}}, "reference": "1",
    },
    "freshsales": {
        "tool": "freshsales_create_contact",
        "params": {"email": "a@example.com"},
        "status": 201, "body": {"contact": {"id": 1}}, "reference": "1",
    },
    "zoho_bigin": {
        "tool": "zoho_bigin_create_contact",
        "params": {"last_name": "Jain"},
        "body": {"data": [{"code": "SUCCESS", "status": "success", "details": {"id": "1"}}]},
        "reference": "1",
    },
    "razorpay": {
        "tool": "razorpay_create_payment_link",
        "params": {"amount": 100, "currency": "INR"},
        "body": {"id": "plink_1", "short_url": "https://rzp.io/x", "status": "created"},
        "reference": "plink_1",
    },
    "stripe": {
        "tool": "stripe_create_payment_link",
        "params": {"line_items": [{"price_id": "price_1", "quantity": 1}]},
        "body": {"object": "payment_link", "id": "plink_1", "url": "https://buy.stripe.com/x"},
        "reference": "plink_1",
    },
    "google_calendar": {
        "tool": "google_calendar_find_visit_slots",
        "params": {"time_min": "2026-01-01T00:00:00Z", "time_max": "2026-01-02T00:00:00Z"},
        "body": {"calendars": {"primary": {"busy": []}}}, "reference": "",
    },
    "apollo": {
        "tool": "apollo_people_search",
        "params": {"person_titles": ["founder"]},
        "body": {"people": [], "total_entries": 0}, "reference": "",
    },
    "hunter": {
        "tool": "hunter_email_finder",
        "params": {"domain": "example.com", "first_name": "A", "last_name": "B"},
        "body": {"data": {"email": "a@example.com", "confidence": 90}},
        "reference": "",
    },
    "serper": {
        "tool": "serper_search",
        "params": {"query": "flats"},
        "body": {"organic": [{"title": "t", "link": "https://example.com", "snippet": "s"}]},
        "reference": "",
    },
    "firecrawl": {
        "tool": "firecrawl_scrape",
        "params": {"url": "https://example.com"},
        "body": {"success": True, "data": {"markdown": "hi"}}, "reference": "",
    },
    "tavily": {
        "tool": "tavily_search",
        "params": {"query": "flats"},
        "body": {"results": [{"url": "https://example.com", "content": "hi"}]}, "reference": "",
    },
    "exa": {
        "tool": "exa_search",
        "params": {"query": "flats"},
        "body": {"results": [{"url": "https://example.com", "title": "t"}]}, "reference": "",
    },
    "ninety_nine_acres": {
        "tool": "ninety_nine_acres_ingest_lead",
        "params": {"token": "fake-value", "payload": {"phone": "+919876543210"}},
        "transport": False, "reference": None,
    },
    "magicbricks": {
        "tool": "magicbricks_ingest_lead",
        "params": {"token": "fake-value", "payload": {"phone": "+919876543210"}},
        "transport": False, "reference": None,
    },
    "housing_com": {
        "tool": "housing_com_ingest_lead",
        "params": {"token": "fake-value", "payload": {"phone": "+919876543210"}},
        "transport": False, "reference": None,
    },
    "nobroker": {
        "tool": "nobroker_ingest_lead",
        "params": {"token": "fake-value", "payload": {"phone": "+919876543210"}},
        "transport": False, "reference": None,
    },
    "meta_graph": {
        "tool": "meta_graph_publish_page_post",
        "params": {"page_id": "123456", "message": "hi"},
        "body": {"id": "post_1"}, "reference": "post_1",
    },
    "meta_lead_ads": {
        "tool": "meta_lead_ads_get_lead",
        "params": {"lead_id": "123"},
        "body": {"id": "123", "field_data": []}, "reference": "123",
    },
    "instagram_graph": {
        "tool": "instagram_graph_create_media",
        "params": {"ig_user_id": "123", "media_type": "IMAGE",
                   "media_url": "https://example.com/i.jpg"},
        "body": {"id": "1"}, "reference": "1",
    },
    "linkedin": {
        "tool": "linkedin_create_post",
        "params": {"author_urn": "urn:li:person:abc", "text": "hi"},
        "status": 201, "headers": {"x-restli-id": "urn:li:share:1"},
        "body": None, "reference": "urn:li:share:1",
    },
    "youtube_data": {
        "tool": "youtube_data_init_upload",
        "params": {"title": "Demo", "made_for_kids": False,
                   "content_length": 100, "content_type": "video/mp4"},
        "headers": {"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=abc"},
        "body": None, "reference": "",
    },
    "buffer": {
        "tool": "buffer_create_update",
        "params": {"channel_id": "c1", "text": "hi", "mode": "shareNow",
                   "scheduling_type": "automatic"},
        "body": {"data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "p1"}}}},
        "reference": "p1",
    },
    "heygen": {
        "tool": "heygen_create_avatar_video",
        "params": {"avatar_id": "a1", "voice_id": "v1", "script": "hi"},
        "body": {"data": {"video_id": "v1"}}, "reference": "v1",
    },
    "twilio_sms": {
        "tool": "twilio_sms_send_message",
        "params": {"to_number": "+919876543210", "from_number": "+919876543211", "body": "hi"},
        "status": 201, "body": {"sid": "SM1", "status": "queued"}, "reference": "SM1",
    },
    "sendgrid_inbound": {
        "tool": "sendgrid_inbound_parse",
        "params": {"token": "fake-value", "from_email": "a@example.com", "subject": "hi",
                   "text": "hello"},
        "transport": False, "reference": "",
    },
    "slack": {
        "tool": "slack_post_message",
        "params": {"channel": "C1", "text": "hi"},
        "body": {"ok": True, "channel": "C1", "ts": "1767225600.000100"},
        "reference": "1767225600.000100",
    },
    "google_business": {
        "tool": "google_business_list_reviews",
        "params": {"account_id": "1045678901", "location_id": "7654321098765432109"},
        "body": {"reviews": [], "totalReviewCount": 0}, "reference": "",
    },
    "google_ads": {
        "tool": "google_ads_ingest_lead_conversion",
        "params": {"operating_account_id": "1234567890", "conversion_action_id": "1",
                   "event_timestamp": "2026-01-01T00:00:00Z", "gclid": "abc123"},
        "body": {"requestId": "req-1"}, "reference": "req-1",
    },
    "cashfree": {
        "tool": "cashfree_create_payment_link",
        "params": {
            "amount": 1499.5,
            "purpose": "Booking token",
            "reference_id": "booking-token-1"
        },
        "body": {
            "cf_link_id": "1996567",
            "link_id": "booking-token-1",
            "link_status": "ACTIVE",
            "link_url": "https://payments.cashfree.com/links/abc123"
        },
        "reference": "1996567"
    },
    "payu": {
        "tool": "payu_create_payment_link",
        "params": {
            "amount": 1499,
            "description": "Order 42",
            "invoice_number": "INV-1"
        },
        "replies": [
            {
                "body": {
                    "access_token": "payu-access-token",
                    "expires_in": 7200,
                    "token_type": "bearer"
                }
            },
            {
                "body": {
                    "status": 0,
                    "message": "paymentLink generated",
                    "result": {
                        "invoiceNumber": "INV-1",
                        "paymentLink": "https://pp72.pmny.in/WxYzAbCdEfGh"
                    }
                }
            }
        ],
        "requests": 2,
        "reference": "INV-1"
    },
    "interakt": {
        "tool": "interakt_send_template",
        "params": {
            "country_code": "+91",
            "phone_number": "9876543210",
            "template_name": "visit_confirmation",
            "language_code": "en",
            "body_values": [
                "Asha",
                "3BHK Whitefield"
            ]
        },
        "body": {
            "result": True,
            "message": "Message created successfully",
            "id": "6c2d7175-fddd-4fbf-b0eb-084f170dbe08"
        },
        "reference": "6c2d7175-fddd-4fbf-b0eb-084f170dbe08"
    },
    "gupshup": {
        "tool": "gupshup_send_template",
        "params": {
            "destination": "919876543210",
            "template_id": "c6aecef6-bcb0-4fb1-8100-28c094e3bc6b",
            "params": [
                "Asha"
            ]
        },
        "body": {
            "status": "submitted",
            "messageId": "ee4a68a0-1203-4c85-8dc3-49d0b3226a35"
        },
        "reference": "ee4a68a0-1203-4c85-8dc3-49d0b3226a35"
    },
    "digio": {
        "tool": "digio_create_esign_request",
        "params": {
            "file_name": "vendor-agreement.pdf",
            "file_data": "JVBERi0xLjcKMSAwIG9iago8PD4+CmVuZG9iagp0cmFpbGVyCjw8Pj4KJSVFT0YK",
            "signers": [
                {
                    "identifier": "vendor@example.com",
                    "name": "Vendor"
                }
            ]
        },
        "body": {
            "id": "DID-1234567890",
            "agreement_status": "requested"
        },
        "reference": "DID-1234567890"
    },
}


@pytest.fixture
def http(monkeypatch):
    """A transport the test drives: replies queue up, nothing reaches a network."""
    state = SimpleNamespace(requests=[], replies=[])

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", lambda _seconds: None)
    return state


def configure(monkeypatch, adapter) -> None:
    for env in adapter.auth:
        monkeypatch.setenv(env, "fake-value")
    for env, value in EXTRA_ENV.get(adapter.key, {}).items():
        monkeypatch.setenv(env, value)
    # An adapter may cache a token it derived from its credentials. Each test
    # starts without one, so the replies it queued line up with the calls made.
    forget = getattr(adapter, "forget_cached_token", None)
    if forget is not None:
        forget()


def reply(case: dict, status: int | None = None) -> httpx.Response:
    kwargs: dict = {"status_code": status or case.get("status", 200),
                    "headers": case.get("headers", {})}
    if case.get("body") is not None:
        kwargs["json"] = case["body"]
    return httpx.Response(**kwargs)


def replies_for(case: dict, status: int | None = None) -> list[httpx.Response]:
    """The provider replies one case expects, in order.

    A case lists ``replies`` when the adapter has to call the provider more than
    once for a single tool, such as an OAuth token exchange before the action.
    """
    if "replies" in case:
        return [reply({**case, **item}, status=status) for item in case["replies"]]
    return [reply(case, status=status)]


def adapter_case(adapter):
    case = SUCCESS_CASES.get(adapter.key)
    if case is None:
        pytest.fail(f"{adapter.key}: no mocked success case; add one to SUCCESS_CASES")
    return case


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_every_adapter_has_a_mocked_success_case(adapter):
    case = adapter_case(adapter)
    names = {tool["name"] for tool in adapter.tools()}
    assert case["tool"] in names


@pytest.mark.parametrize("adapter,tool", [(a, t) for a in ALL_ADAPTERS for t in a.tools()], ids=TOOL_IDS)
def test_tool_schema_is_publishable(adapter, tool):
    assert set(tool) >= {"name", "description", "input_schema"}
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,128}", tool["name"])
    assert tool["name"].startswith(f"{adapter.key}_")
    assert isinstance(tool["description"], str) and tool["description"].strip()
    schema = tool["input_schema"]
    assert schema["type"] == "object"
    properties = schema.get("properties", {})
    assert isinstance(properties, dict)
    assert set(schema.get("required", ())) <= properties.keys()
    assert schema.get("additionalProperties", False) is False or "additionalProperties" not in schema
    json.dumps(schema, allow_nan=False)


@pytest.mark.parametrize("adapter,tool", [(a, t) for a in ALL_ADAPTERS for t in a.tools()], ids=TOOL_IDS)
def test_tool_reports_not_configured(monkeypatch, http, adapter, tool):
    for env in adapter.auth:
        monkeypatch.delenv(env, raising=False)
    for env in EXTRA_ENV.get(adapter.key, {}):
        monkeypatch.delenv(env, raising=False)
    with pytest.raises(NotConfigured, match=rf"^{adapter.key}: not configured$"):
        adapter.execute(tool["name"], {})
    assert http.requests == []


@pytest.mark.parametrize("adapter,tool", [(a, t) for a in ALL_ADAPTERS for t in a.tools()], ids=TOOL_IDS)
def test_tool_rejects_missing_input_before_transport(monkeypatch, http, adapter, tool):
    configure(monkeypatch, adapter)
    required = tool["input_schema"].get("required", [])
    if not required:
        pytest.skip("tool takes no required input")
    with pytest.raises(IntegrationError, match=rf"^{adapter.key}: missing required input$"):
        adapter.execute(tool["name"], {})
    assert http.requests == []


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_provider_error_is_an_integration_error(monkeypatch, http, adapter):
    case = adapter_case(adapter)
    if case.get("transport") is False:
        pytest.skip("adapter verifies a webhook locally and sends no provider request")
    configure(monkeypatch, adapter)
    http.replies = replies_for(case, status=400)
    with pytest.raises(IntegrationError, match=rf"^{adapter.key}: HTTP 400$") as raised:
        adapter.execute(case["tool"], dict(case["params"]))
    assert raised.value.__cause__ is None
    assert len(http.requests) == 1


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_mocked_http_success(monkeypatch, http, adapter):
    case = adapter_case(adapter)
    configure(monkeypatch, adapter)
    http.replies = replies_for(case)
    result = adapter.execute(case["tool"], dict(case["params"]))
    assert result.ok is True
    assert (result.provider, result.action) == (adapter.key, case["tool"])
    if case["reference"] is None:
        assert result.reference
    else:
        assert result.reference == case["reference"]
    assert len(http.requests) == (0 if case.get("transport") is False else case.get("requests", 1))


def build_report() -> dict:
    """What this matrix proves, per adapter and per tool."""
    adapters = []
    for adapter in sorted(ALL_ADAPTERS, key=lambda item: item.key):
        case = SUCCESS_CASES.get(adapter.key, {})
        tools = []
        for tool in adapter.tools():
            required = tool["input_schema"].get("required", [])
            tools.append({
                "name": tool["name"],
                "schema": "covered",
                "not_configured": "covered",
                "invalid_input": "covered" if required else "not_applicable_no_required_input",
            })
        adapters.append({
            "key": adapter.key,
            "department": adapter.department,
            "auth": list(adapter.auth),
            "tools": tools,
            "provider_error": (
                "missing" if not case
                else "not_applicable_webhook_only" if case.get("transport") is False
                else "covered"
            ),
            "http_success": "covered" if case else "missing",
            "success_tool": case.get("tool", ""),
        })
    return {
        "schema_version": "1.0",
        "checks": ["schema", "not_configured", "invalid_input", "provider_error", "http_success"],
        "adapter_count": len(adapters),
        "tool_count": sum(len(item["tools"]) for item in adapters),
        "adapters": adapters,
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# Adapter contract matrix",
        "",
        "Generated by `tests/test_integrations_matrix.py`; do not edit by hand.",
        f"{report['adapter_count']} adapters, {report['tool_count']} tools.",
        "",
        "| adapter | department | tools | schema | not configured | invalid input | provider error | HTTP success |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in report["adapters"]:
        skipped = sum(
            1 for tool in item["tools"] if tool["invalid_input"] != "covered"
        )
        invalid = "covered" if skipped < len(item["tools"]) else "n/a"
        if skipped:
            invalid = f"{invalid} ({skipped} without required input)"
        lines.append(
            f"| `{item['key']}` | {item['department']} | {len(item['tools'])} | covered | "
            f"covered | {invalid} | {item['provider_error']} | {item['http_success']} |"
        )
    lines.append("")
    return "\n".join(lines)


def test_contract_matrix_report_is_current():
    report = build_report()
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    markdown = render_markdown(report)
    if os.getenv("UPDATE_CONTRACT_MATRIX"):
        REPORT_PATH.write_text(rendered, encoding="utf-8")
        REPORT_MARKDOWN_PATH.write_text(markdown, encoding="utf-8")
        return
    assert all(item["http_success"] == "covered" for item in report["adapters"])
    assert all(
        item["provider_error"] in {"covered", "not_applicable_webhook_only"}
        for item in report["adapters"]
    )
    # Compare after normalising line endings and the trailing newline a web
    # editor may add, so the report is stable whoever commits it.
    on_disk = REPORT_PATH.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    assert on_disk == rendered.strip(), (
        "contract_matrix.json is stale; regenerate it with UPDATE_CONTRACT_MATRIX=1"
    )
    markdown_on_disk = (
        REPORT_MARKDOWN_PATH.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    )
    assert markdown_on_disk == markdown.strip()
