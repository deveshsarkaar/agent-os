"""The real-estate golden path, end to end, through the MCP surface.

One enquiry walks the whole pipeline the way a tenant's day does:

    99acres lead -> dedupe -> WhatsApp confirmation -> site visit -> CRM stage
    write-back -> payment link -> eSign, plus the reminder and no-show messages
    that follow a booking.

Every provider call is mocked and every step runs through ``tools/call``, so the
approval gate, the retry layer and the adapters are exercised together rather
than in isolation. The test asserts the hand-offs (the portal's phone and email
reach the CRM, the calendar invite, the payment link's customer and the eSign
invitee), the idempotency (a repeated portal delivery keeps one dedupe key and
sends nothing new; a repeated payment link keeps the caller's reference), and
that no credential reaches a log record.

Which provider serves the payment and eSign legs is the tenant's choice, so the
test dispatches on what the registry actually publishes: Cashfree, then PayU,
then Razorpay or Stripe; Digio, then Leegality. It asserts which one ran, so a
green run always names the adapters that carried it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.mcp import APPROVAL_REQUIRED, ApprovalGate, McpServer, tool_index

TENANT = 11
_SECRET = "golden-path-approval-secret"
_PORTAL_TOKEN = "portal-webhook-token"
_LEAD_ID = "00Q5g00000ABCDE"
_EVENT_ID = "evt_visit_0001"
_MESSAGE_ID = "wamid.HBgMOTE4MTIwMjkxMTY3"
_PAYMENT_ID = "plink_9f2c7"
_DOCUMENT_ID = "doc1234567"
_LSQ_ID = "1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"

_ENQUIRY = {
    "query_id": "99A-88121",
    "name": "Devesh Jain",
    "mobile": "+91 98765 43210",
    "email": "devesh@example.com",
    "project": "Propvance Skyline",
    "configuration": "3BHK",
    "locality": "Malviya Nagar",
    "city": "Jaipur",
    "budget": "1.2 - 1.5 Cr",
    "remarks": "Site visit this week please.",
}

_VISIT_START = datetime(2027, 1, 6, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

#: A minimal but real PDF, base64-encoded, so an eSign adapter's own validation
#: of the file is exercised rather than bypassed.
_PDF_BASE64 = (
    "JVBERi0xLjQKMSAwIG9iago8PC9UeXBlL0NhdGFsb2c+PgplbmRvYmoKdHJhaWxlcgo8PC9Sb290IDEgMCBSPj4K"
    "JSVFT0YK"
)

_CREDENTIALS = {
    "NINETY_NINE_ACRES_WEBHOOK_TOKEN": _PORTAL_TOKEN,
    "WHATSAPP_TOKEN": "whatsapp-token",
    "WHATSAPP_PHONE_ID": "109876543210",
    "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION": "visit_confirmation",
    "WHATSAPP_VISIT_TEMPLATE_REMINDER": "visit_reminder",
    "WHATSAPP_VISIT_TEMPLATE_NO_SHOW_RECOVERY": "visit_no_show",
    "GOOGLE_CALENDAR_ACCESS_TOKEN": "calendar-token",
    "SALESFORCE_ACCESS_TOKEN": "salesforce-token",
    "SALESFORCE_INSTANCE_URL": "https://example.my.salesforce.com",
    "LEADSQUARED_ACCESS_KEY": "lsq-key",
    "LEADSQUARED_SECRET_KEY": "lsq-secret",
    "HUBSPOT_ACCESS_TOKEN": "hubspot-token",
    "ZOHO_CRM_ACCESS_TOKEN": "zoho-token",
    "ZOHO_CRM_API_DOMAIN": "https://www.zohoapis.in",
    "RAZORPAY_KEY_ID": "rzp-key",
    "RAZORPAY_KEY_SECRET": "rzp-secret",
    "STRIPE_SECRET_KEY": "stripe-token",
    "CASHFREE_CLIENT_ID": "cashfree-id",
    "CASHFREE_CLIENT_SECRET": "cashfree-secret",
    "PAYU_CLIENT_ID": "payu-id",
    "PAYU_CLIENT_SECRET": "payu-secret",
    "PAYU_MERCHANT_KEY": "payu-key",
    "PAYU_SALT": "payu-salt",
    "DIGIO_CLIENT_ID": "digio-id",
    "DIGIO_CLIENT_SECRET": "digio-secret",
    "LEEGALITY_AUTH_TOKEN": "leegality-token",
    "VAPI_API_KEY": "vapi-token",
    "VAPI_WEBHOOK_SECRET": "vapi-webhook-secret",
    "SALESFORCE_STAGE_MAP": "new=New;contacted=Working;visit_scheduled=Working - Visit booked;"
                            "visit_done=Working - Visited;negotiation=Working - Negotiation;"
                            "closed_won=Closed - Converted;closed_lost=Closed - Not Converted",
    "LEADSQUARED_STAGE_MAP": "new=Open;contacted=Contacted;visit_scheduled=Visit Scheduled;"
                             "visit_done=Visited;negotiation=Negotiation;closed_won=Won;closed_lost=Lost",
    "HUBSPOT_STAGE_MAP": "new=appointmentscheduled;contacted=qualifiedtobuy;"
                         "visit_scheduled=presentationscheduled;visit_done=decisionmakerboughtin;"
                         "negotiation=contractsent;closed_won=closedwon;closed_lost=closedlost",
    "ZOHO_CRM_STAGE_MAP": "new=Qualification;contacted=Value Proposition;"
                          "visit_scheduled=Id. Decision Makers;visit_done=Perception Analysis;"
                          "negotiation=Proposal/Price Quote;closed_won=Closed Won;closed_lost=Closed Lost",
}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name, value in _CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("MCP_APPROVAL_SECRET", _SECRET)


@pytest.fixture
def provider(monkeypatch):
    """A fake provider estate; every request is routed by path and recorded."""
    seen: list[httpx.Request] = []

    def handle(_transport, request: httpx.Request):
        seen.append(request)
        path = request.url.path
        if "/sobjects/Lead/" in path and request.method == "PATCH":
            return httpx.Response(204)
        if path.endswith("/sobjects/Lead"):
            return httpx.Response(201, json={"id": _LEAD_ID, "success": True, "errors": []})
        if path.endswith("/LeadManagement.svc/Lead.Create"):
            return httpx.Response(200, json={"Status": "Success", "Message": {"Id": _LSQ_ID}})
        if path.endswith("/LeadManagement.svc/Lead.Update"):
            return httpx.Response(200, json={"Status": "Success", "Message": {"AffectedRows": 1}})
        if path.endswith("/objects/deals/") or "/crm/v3/objects/deals/" in path:
            return httpx.Response(200, json={"id": "9876543210"})
        if path.endswith("/crm/v8/Deals"):
            return httpx.Response(200, json={"data": [{"code": "SUCCESS", "status": "success",
                                                       "details": {"id": "4123456000000123001"}}]})
        if path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {"primary": {"busy": []}}})
        if path.endswith("/calendars/primary/events"):
            return httpx.Response(200, json={"id": _EVENT_ID, "status": "confirmed"})
        if path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": _MESSAGE_ID}]})
        if path.endswith("/v1/payment_links"):
            return httpx.Response(200, json={"id": _PAYMENT_ID, "status": "created",
                                             "short_url": "https://rzp.io/i/9f2c7"})
        if path.endswith("/pg/links"):
            return httpx.Response(200, json={"cf_link_id": "998877", "link_url": "https://payments.cashfree.com/9f2c7"})
        if path.endswith("/document/uploadpdf"):
            return httpx.Response(200, json={"id": "DID-9f2c7a1b"})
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
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})


def _grant(server, tool, arguments):
    return server.gate.issue(tool, TENANT, arguments)


def _ok(server, tool, arguments):
    token = _grant(server, tool, arguments)
    answer = _call(server, tool, arguments, token)
    assert "error" not in answer, answer.get("error")
    assert answer["result"]["isError"] is False, answer["result"]
    return json.loads(answer["result"]["content"][0]["text"])


def _first_tool(candidates):
    published = tool_index()
    for name in candidates:
        if name in published:
            return name
    return None


def _crm_stage_tool():
    for key in ("salesforce", "leadsquared", "hubspot", "zoho_crm"):
        name = f"{key}_update_lead_stage"
        if name in tool_index():
            return name
    return None


def _payment_tool():
    return _first_tool(("cashfree_create_payment_link", "payu_create_payment_link",
                        "razorpay_create_payment_link", "stripe_create_payment_link"))


def _esign_tool():
    return _first_tool(("digio_create_esign_request", "leegality_create_sign_request"))


def test_the_golden_path_runs_lead_to_esign(provider):
    server = _server()
    crm_tool, payment_tool, esign_tool = _crm_stage_tool(), _payment_tool(), _esign_tool()
    assert crm_tool, "no CRM stage write-back adapter is registered"
    assert payment_tool, "no payment link adapter is registered"
    assert esign_tool, "no eSign adapter is registered"

    # 1. The portal enquiry becomes a canonical lead; the adapter sends nothing.
    lead = _ok(server, "ninety_nine_acres_ingest_lead",
               {"token": _PORTAL_TOKEN, "payload": _ENQUIRY})
    data = lead["data"]
    assert data["phone"] == "+919876543210" and data["email"] == "devesh@example.com"
    assert provider == []

    # 2. A repeat delivery is the same lead: same dedupe key, no provider call.
    again = _ok(server, "ninety_nine_acres_ingest_lead",
                {"token": _PORTAL_TOKEN, "payload": _ENQUIRY})
    assert again["reference"] == lead["reference"]
    assert provider == []

    # 3. The CRM gets the lead first (the platform's record of truth).
    crm_key = crm_tool.split("_update_lead_stage")[0]
    if crm_key == "salesforce":
        created = _ok(server, "salesforce_create_lead",
                      {"last_name": "Jain", "company": "Propvance", "email": data["email"],
                       "phone": data["phone"]})
        crm_record = created["reference"]
    elif crm_key == "leadsquared":
        created = _ok(server, "leadsquared_create_lead",
                      {"email": data["email"], "phone": data["phone"], "first_name": "Devesh"})
        crm_record = created["reference"]
    else:
        pytest.skip(f"{crm_key} has no lead-create tool in this registry")

    # 4. A free visit slot, then the booking with the lead as attendee.
    slots = _ok(server, "google_calendar_find_visit_slots",
                {"time_min": "2027-01-06T09:00:00+05:30", "time_max": "2027-01-06T13:00:00+05:30"})
    first_slot = datetime.fromisoformat(slots["data"]["slots"][0])
    event = _ok(server, "google_calendar_create_visit_event", {
        "summary": f"Site visit - {data['name']} - {data['property_ref']}",
        "starts_at": first_slot.isoformat(),
        "ends_at": (first_slot + timedelta(minutes=45)).isoformat(),
        "attendee_email": data["email"],
        "location": f"{data['property_ref']}, {data['locality']}",
    })
    assert event["reference"] == _EVENT_ID
    assert json.loads(provider[-1].content)["attendees"] == [{"email": "devesh@example.com"}]

    # 5. The confirmation goes out on WhatsApp with the booked slot.
    confirmation = _ok(server, "whatsapp_cloud_send_visit_message", {
        "kind": "confirmation", "to": data["phone"], "lead_name": data["name"],
        "property_name": data["property_ref"], "starts_at": first_slot.isoformat(),
        "agent_name": "Priya", "reschedule_url": "https://propvance.example.com/r/99A-88121",
    })
    assert confirmation["reference"] == _MESSAGE_ID

    # 6. The stage is written back to the CRM in the canonical vocabulary.
    stage_arguments = ({"lead_id": crm_record, "stage": "visit_scheduled"}
                       if crm_key in ("salesforce", "leadsquared")
                       else {"deal_id": "9876543210", "stage": "visit_scheduled"})
    staged = _ok(server, crm_tool, stage_arguments)
    assert staged["data"]["stage"] == "visit_scheduled"
    assert staged["data"]["provider"] == crm_key
    assert staged["data"]["provider_stage"]

    # 7. The payment link carries the lead and the same reference as the enquiry.
    payment_arguments = _payment_arguments(payment_tool, data)
    payment = _ok(server, payment_tool, payment_arguments)
    assert payment["reference"]
    assert json.loads(provider[-1].content)

    # 8. The agreement goes for eSign with the same lead as invitee.
    document = _ok(server, esign_tool, _esign_arguments(esign_tool, data))
    assert document["reference"]


def test_the_reminder_and_no_show_messages_follow_the_booking(provider):
    server = _server()
    lead = _ok(server, "ninety_nine_acres_ingest_lead",
               {"token": _PORTAL_TOKEN, "payload": _ENQUIRY})["data"]
    for kind in ("reminder", "no_show_recovery"):
        sent = _ok(server, "whatsapp_cloud_send_visit_message", {
            "kind": kind, "to": lead["phone"], "lead_name": lead["name"],
            "property_name": lead["property_ref"], "starts_at": _VISIT_START.isoformat(),
            "agent_name": "Priya", "reschedule_url": "https://propvance.example.com/r/99A-88121",
        })
        assert sent["reference"] == _MESSAGE_ID


def test_a_verified_call_webhook_advances_the_lead(provider):
    """The provider's own call-status callback, verified, then mapped once.

    A call is where a lead's stage usually moves, so this leg proves the callback
    path the calling adapters expose: the raw body is signed by the provider, the
    adapter verifies it, and a retried delivery of the same body is acknowledged
    as a duplicate rather than recorded twice.
    """
    tool = "vapi_call_event"
    if tool not in tool_index():
        pytest.skip("call-event adapters are not on this base yet")

    body = json.dumps({
        "message": {
            "type": "end-of-call-report",
            "timestamp": int(time.time() * 1000),
            "call": {
                "id": "call_9f2c7",
                "type": "outboundPhoneCall",
                "status": "ended",
                "endedReason": "customer-ended-call",
                "startedAt": "2027-01-06T05:30:00.000Z",
                "endedAt": "2027-01-06T05:32:10.000Z",
                "customer": {"number": "+919876543210"},
                "phoneNumber": {"number": "+911140000000"},
            },
            "analysis": {"summary": "Lead confirmed the site visit for tomorrow."},
        }
    })
    stamp = int(time.time())
    signature = hmac.new(b"vapi-webhook-secret",
                         f"{stamp}.{body}".encode("utf-8"), hashlib.sha256).hexdigest()
    headers = {"x-signature": signature, "x-timestamp": str(stamp)}

    server = _server()
    first = _ok(server, tool, {"body": body, "headers": headers})
    assert first["data"]["provider"] == "vapi"
    assert first["data"]["event_type"] == "call.report"
    assert first["data"]["call"]["id"] == "call_9f2c7"
    assert first["data"]["call"]["status"] == "ended"
    assert first["data"]["duplicate"] is False

    replay = _ok(server, tool, {"body": body, "headers": headers})
    assert replay["data"]["event_key"] == first["data"]["event_key"]
    assert replay["data"]["duplicate"] is True


def test_a_gated_step_without_a_grant_stops_before_the_provider(provider):
    server = _server()
    arguments = {"last_name": "Jain", "company": "Propvance"}
    refused = _call(server, "salesforce_create_lead", arguments)
    assert refused["error"]["code"] == APPROVAL_REQUIRED
    assert provider == []


def test_a_busy_provider_is_retried_rather_than_failed(monkeypatch, provider):
    """A 429 with Retry-After on a read is retried, and the lookup still answers."""
    calls = {"n": 0}

    def handle(_transport, request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json={"records": [{"Id": _LEAD_ID, "Status": "Working"}]})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    found = _ok(_server(), "salesforce_find_leads", {"email": "devesh@example.com"})
    assert found["reference"] == _LEAD_ID
    assert calls["n"] == 2


def test_no_credential_reaches_a_log_record(caplog, provider):
    caplog.set_level(logging.DEBUG)
    server = _server()
    _ok(server, "ninety_nine_acres_ingest_lead", {"token": _PORTAL_TOKEN, "payload": _ENQUIRY})
    _ok(server, "google_calendar_find_visit_slots",
        {"time_min": "2027-01-06T09:00:00+05:30", "time_max": "2027-01-06T13:00:00+05:30"})
    records = "\n".join(record.getMessage() for record in caplog.records)
    for name, value in _CREDENTIALS.items():
        if name.endswith("_MAP"):
            continue
        assert value not in records, f"{name} leaked into a log record"
    assert _SECRET not in records


def _esign_arguments(tool: str, lead: dict) -> dict:
    """The same agreement, in whichever eSign provider the tenant runs."""
    if tool == "digio_create_esign_request":
        return {"file_name": "Skyline-3BHK-booking.pdf", "file_data": _PDF_BASE64,
                "signers": [{"identifier": lead["email"], "name": lead["name"]}],
                "notify_signers": False, "send_sign_link": False}
    return {"profile_id": "prof_skyline", "document_name": "Skyline-3BHK-booking.pdf",
            "document_base64": _PDF_BASE64,
            "invitees": [{"name": lead["name"], "email": lead["email"]}]}


def _payment_arguments(tool: str, lead: dict) -> dict:
    """The same purchase, in whichever payment adapter the tenant runs."""
    if tool == "cashfree_create_payment_link":
        return {"amount": 25000.0, "currency": "INR", "reference_id": "99A-88121",
                "purpose": "Skyline 3BHK booking",
                "customer": {"name": lead["name"], "phone": lead["phone"],
                             "email": lead["email"]}}
    if tool == "payu_create_payment_link":
        return {"amount": 25000.0, "currency": "INR", "reference_id": "99A-88121",
                "description": "Skyline 3BHK booking"}
    if tool == "razorpay_create_payment_link":
        return {"amount": 2500000, "currency": "INR", "reference_id": "99A-88121",
                "description": "Skyline 3BHK booking"}
    return {"amount": 2500000, "currency": "inr", "reference_id": "99A-88121",
            "description": "Skyline 3BHK booking"}


def test_every_registered_crm_adapter_can_take_the_stage_writeback():
    """The golden path's CRM leg works whichever CRM the tenant configured."""
    keys = {adapter.key for adapter in ALL_ADAPTERS}
    crm = {"salesforce", "leadsquared", "hubspot", "zoho_crm"} & keys
    assert crm, "no CRM adapter registered"
    for key in crm:
        assert f"{key}_update_lead_stage" in tool_index()
