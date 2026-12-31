"""The real-estate journey, end to end, through the MCP surface (T10).

One 99acres enquiry arrives, becomes a CRM lead, gets a site visit found and
booked in the tenant's calendar, receives the approved WhatsApp visit message,
and the agreement goes out for eSign. Every provider call is mocked; every step
runs through ``tools/call`` so the approval gate is exercised with the journey
rather than beside it: the write and paid steps are refused until the exact call
carries a grant, and only then does the transport see a request.

The point of the test is the hand-off between steps: the phone and email the
portal supplied must reach the CRM, the calendar invite and the eSign invitee,
and each provider reference must come back to the caller.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.integrations.mcp import APPROVAL_REQUIRED, ApprovalGate, McpServer

TENANT = 7
_SECRET = "journey-approval-secret"
_PORTAL_TOKEN = "portal-webhook-token"
_INSTANCE = "https://propvance.my.salesforce.com"
_LEAD_ID = "00Q5g00000ABCDE"
_EVENT_ID = "evt_visit_0001"
_MESSAGE_ID = "wamid.HBgMOTE4MTIwMjkxMTY3"
_DOCUMENT_ID = "doc1234567"

_ENQUIRY = {
    "query_id": "99A-77120",
    "name": "Devesh Jain",
    "mobile": "+91 98765 43210",
    "email": "devesh@example.com",
    "project": "Propvance Skyline",
    "configuration": "3BHK",
    "locality": "Malviya Nagar",
    "city": "Jaipur",
    "budget": "1.2 - 1.5 Cr",
    "remarks": "Looking for a site visit this week.",
}

_VISIT_START = datetime(2027, 1, 5, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
_VISIT_END = _VISIT_START + timedelta(minutes=45)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name, value in {
        "NINETY_NINE_ACRES_WEBHOOK_TOKEN": _PORTAL_TOKEN,
        "SALESFORCE_ACCESS_TOKEN": "salesforce-token",
        "SALESFORCE_INSTANCE_URL": _INSTANCE,
        "GOOGLE_CALENDAR_ACCESS_TOKEN": "calendar-token",
        "WHATSAPP_TOKEN": "whatsapp-token",
        "WHATSAPP_PHONE_ID": "109876543210",
        "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION": "visit_confirmation",
        "LEEGALITY_AUTH_TOKEN": "leegality-token",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("MCP_APPROVAL_SECRET", _SECRET)


@pytest.fixture
def provider(monkeypatch):
    """A fake provider estate: dispatch on the request, record every call."""
    seen: list[httpx.Request] = []

    def handle(_transport, request: httpx.Request):
        seen.append(request)
        path = request.url.path
        if path.endswith("/sobjects/Lead"):
            return httpx.Response(201, json={"id": _LEAD_ID, "success": True, "errors": []})
        if path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {"primary": {"busy": []}}})
        if path.endswith("/calendars/primary/events"):
            return httpx.Response(200, json={"id": _EVENT_ID, "status": "confirmed"})
        if path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": _MESSAGE_ID}]})
        if path.endswith("/sign/request"):
            return httpx.Response(200, json={"status": 1, "data": {"documentId": _DOCUMENT_ID}})
        pytest.fail(f"unexpected provider call: {request.method} {request.url}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return seen


def _server():
    return McpServer(tenant_id=TENANT, gate=ApprovalGate(_SECRET))


def _call(server, tool, arguments, token=None):
    params = {"name": tool, "arguments": arguments}
    if token is not None:
        params["_meta"] = {"approval_token": token}
    answer = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    return answer


def _ok(server, tool, arguments, token=None):
    answer = _call(server, tool, arguments, token)
    assert "error" not in answer, answer.get("error")
    assert answer["result"]["isError"] is False, answer["result"]
    return json.loads(answer["result"]["content"][0]["text"])


def _granted(server, tool, arguments):
    return server.gate.issue(tool, TENANT, arguments)


def _portal(server, payload, token=_PORTAL_TOKEN):
    """Deliver one portal webhook; ingesting a lead is itself a write."""
    arguments = {"token": token, "payload": payload}
    return _ok(server, "ninety_nine_acres_ingest_lead", arguments,
               _granted(server, "ninety_nine_acres_ingest_lead", arguments))


def test_the_whole_journey_runs_through_the_approval_gate(provider):
    server = _server()

    # 1. The portal enquiry becomes a canonical lead. The portal adapter sends
    #    nothing to a provider: it verifies the token and normalizes the body.
    lead = _portal(server, _ENQUIRY)
    data = lead["data"]
    assert data["source"] == "99acres"
    assert data["name"] == "Devesh Jain"
    assert data["phone"] == "+919876543210"
    assert data["email"] == "devesh@example.com"
    assert data["property_ref"] == "Propvance Skyline"
    assert data["dedupe_key"] and data["dedupe_key"] == lead["reference"]
    assert provider == []

    # 2. The lead goes into the CRM. Without a grant the call is refused and no
    #    provider sees anything; with one it lands with the portal's contact data.
    crm_args = {
        "last_name": "Jain",
        "company": "Propvance",
        "first_name": "Devesh",
        "email": data["email"],
        "phone": data["phone"],
        "description": f"99acres {data['external_lead_id']} - {data['locality']}, {data['city']}",
    }
    refused = _call(server, "salesforce_create_lead", crm_args)
    assert refused["error"]["code"] == APPROVAL_REQUIRED
    assert provider == []

    crm = _ok(server, "salesforce_create_lead", crm_args, _granted(server, "salesforce_create_lead", crm_args))
    assert crm["reference"] == _LEAD_ID
    crm_request = provider[-1]
    assert crm_request.url.host == "propvance.my.salesforce.com"
    crm_body = json.loads(crm_request.content)
    assert crm_body["LastName"] == "Jain"
    assert crm_body["Email"] == "devesh@example.com"
    assert crm_body["Phone"] == "+919876543210"

    # 3. A free visit slot, then the booking. Reading the calendar needs no grant.
    window = {"time_min": "2027-01-05T09:00:00+05:30", "time_max": "2027-01-05T13:00:00+05:30"}
    slots = _ok(server, "google_calendar_find_visit_slots", window)
    assert slots["data"]["calendar_id"] == "primary"
    assert slots["data"]["slots"], "the fixture calendar is free, so slots must come back"
    first_slot = datetime.fromisoformat(slots["data"]["slots"][0])

    event_args = {
        "summary": f"Site visit - {data['name']} - {data['property_ref']}",
        "starts_at": first_slot.isoformat(),
        "ends_at": (first_slot + timedelta(minutes=45)).isoformat(),
        "attendee_email": data["email"],
        "location": f"{data['property_ref']}, {data['locality']}",
        "description": f"Booked from the 99acres enquiry {data['dedupe_key']}.",
    }
    event = _ok(server, "google_calendar_create_visit_event", event_args,
                _granted(server, "google_calendar_create_visit_event", event_args))
    assert event["reference"] == _EVENT_ID
    event_body = json.loads(provider[-1].content)
    assert event_body["attendees"] == [{"email": "devesh@example.com"}]
    assert event_body["start"]["dateTime"] == first_slot.isoformat()

    # 4. The approved WhatsApp visit message, a paid tool: it needs its own grant,
    #    and the grant for the calendar call must not open it.
    visit_args = {
        "kind": "confirmation",
        "to": data["phone"],
        "lead_name": data["name"],
        "property_name": data["property_ref"],
        "starts_at": first_slot.isoformat(),
        "agent_name": "Priya",
        "reschedule_url": "https://propvance.example.com/visit/reschedule/99A-77120",
    }
    stolen = _call(server, "whatsapp_cloud_send_visit_message", visit_args,
                   _granted(server, "google_calendar_create_visit_event", event_args))
    assert stolen["error"]["code"] == APPROVAL_REQUIRED
    assert provider[-1].url.path.endswith("/calendars/primary/events")

    message = _ok(server, "whatsapp_cloud_send_visit_message", visit_args,
                  _granted(server, "whatsapp_cloud_send_visit_message", visit_args))
    assert message["reference"] == _MESSAGE_ID
    whatsapp_body = json.loads(provider[-1].content)
    assert whatsapp_body["to"] == "+919876543210"
    assert whatsapp_body["type"] == "template"

    # 5. The agreement goes for eSign with the same lead as invitee.
    sign_args = {
        "profile_id": "prof_skyline",
        "document_name": "Skyline-3BHK-booking.pdf",
        "document_base64": "JVBERi0xLjQK",
        "invitees": [{"name": data["name"], "email": data["email"]}],
    }
    document = _ok(server, "leegality_create_sign_request", sign_args,
                   _granted(server, "leegality_create_sign_request", sign_args))
    assert document["reference"] == _DOCUMENT_ID
    sign_body = json.loads(provider[-1].content)
    assert sign_body["invitees"][0]["email"] == "devesh@example.com"

    # Six provider calls in total: one CRM create, one freeBusy, one event, one
    # WhatsApp send, one eSign request - and nothing else, in that order.
    assert [request.url.path.split("/")[-1] for request in provider] == [
        "Lead", "freeBusy", "events", "messages", "request",
    ]


def test_a_duplicate_portal_delivery_keeps_one_dedupe_key(provider):
    server = _server()
    first = _portal(server, _ENQUIRY)
    again = _portal(server, _ENQUIRY)
    assert first["reference"] == again["reference"]
    assert provider == [], "a duplicate delivery must not reach a provider"


def test_a_wrong_portal_token_never_creates_a_lead(provider):
    server = _server()
    arguments = {"token": "not-the-token", "payload": _ENQUIRY}
    answer = _call(server, "ninety_nine_acres_ingest_lead", arguments,
                   _granted(server, "ninety_nine_acres_ingest_lead", arguments))
    assert answer["result"]["isError"] is True
    assert "invalid webhook token" in json.loads(answer["result"]["content"][0]["text"])["message"]
    assert provider == []


def test_an_enquiry_without_contact_details_is_refused(provider):
    server = _server()
    arguments = {"token": _PORTAL_TOKEN, "payload": {"city": "Jaipur", "remarks": "no contact details in this delivery"}}
    answer = _call(server, "ninety_nine_acres_ingest_lead", arguments,
                   _granted(server, "ninety_nine_acres_ingest_lead", arguments))
    assert answer["result"]["isError"] is True
    assert provider == []


def test_the_journey_stops_when_the_provider_refuses(monkeypatch, provider):
    """A refused CRM create surfaces as a tool error, and the journey stops there."""
    def refuse(_transport, request):
        return httpx.Response(400, json=[{"errorCode": "REQUIRED_FIELD_MISSING"}])

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    server = _server()
    args = {"last_name": "Jain", "company": "Propvance"}
    answer = _call(server, "salesforce_create_lead", args,
                   _granted(server, "salesforce_create_lead", args))
    assert answer["result"]["isError"] is True
    payload = json.loads(answer["result"]["content"][0]["text"])
    assert payload["message"] == "salesforce: HTTP 400"
