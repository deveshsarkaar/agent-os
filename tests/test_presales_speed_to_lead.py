"""Presales P1: speed-to-lead voice chain + WhatsApp agent.

Everything outbound must stay queued/approval-gated: no test here
places a call or sends a WhatsApp message, and the approved state
must honestly read ``approved_not_connected``.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.presales.graph import END, PresalesGraph, PresalesGraphError
from app.presales.language import detect


def register(client):
    email = "presales-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Presales Realty", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def new_enquiry(client, headers, **overrides):
    payload = {"name": "Riya Sharma", "phone": "9876543210",
               "source": "portal",
               "message": "Mujhe Vijay Nagar me 2 BHK chahiye"}
    payload.update(overrides)
    resp = client.post("/api/presales/enquiries/new", headers=headers,
                       json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def seed_property(client, headers):
    resp = client.post("/api/properties", headers=headers, json={
        "title": "Skyline 2BHK", "locality": "Vijay Nagar",
        "city": "Indore", "price": 5_000_000, "bhk": 2})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def approve_attempt(client, headers, attempt_id):
    resp = client.post("/api/presales/attempts/%d/decide" % attempt_id,
                       headers=headers, json={"decision": "approve"})
    assert resp.status_code == 200, resp.text
    return resp.json()


def outcome(client, headers, attempt_id, value):
    resp = client.post("/api/presales/attempts/%d/outcome" % attempt_id,
                       headers=headers, json={"outcome": value})
    assert resp.status_code == 200, resp.text
    return resp.json()


# -- language ----------------------------------------------------------

def test_language_detection():
    assert detect("मुझे घर चाहिए") == "hi"
    assert detect("Mujhe ghar chahiye, price batao") == "hinglish"
    assert detect("Please share the price of this flat") == "en"
    assert detect("anything", preferred="hindi") == "hi"
    assert detect("hello ji") == "hinglish"


# -- graph interface ----------------------------------------------------

def test_graph_interface_matches_pack_engine_shape():
    graph = PresalesGraph()
    graph.add_node("a", lambda state: {"x": 1})
    graph.add_node("b", lambda state: {"y": state["x"] + 1})
    graph.set_entry_point("a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)
    assert graph.compile().invoke({}) == {"x": 1, "y": 2}
    bad = PresalesGraph()
    bad.add_node("a", lambda state: {})
    bad.set_entry_point("missing")
    try:
        bad.compile()
        raise AssertionError("compile should reject a bad entry point")
    except PresalesGraphError:
        pass


# -- speed-to-lead -------------------------------------------------------

def test_new_enquiry_queues_attempt_one_with_sla_recorded(client):
    headers, _ = register(client)
    body = new_enquiry(client, headers)
    attempt = body["attempt"]
    assert attempt["attempt_no"] == 1
    assert attempt["channel"] == "voice"
    assert attempt["language"] == "hinglish"
    assert attempt["status"] == "approval_pending"
    assert attempt["sla_target_seconds"] == 60
    assert attempt["seconds_to_queue"] < 60
    assert attempt["sla_met"] is True
    assert attempt["provider"] == "not_connected"
    assert attempt["scoring"] == {"score": None,
                                   "source": "not_configured"}


def test_enquiry_for_existing_lead_is_idempotent(client):
    headers, _ = register(client)
    lead_id = new_enquiry(client, headers)["lead_id"]
    resp = client.post("/api/presales/enquiries", headers=headers,
                       json={"lead_id": lead_id, "language": "en"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["attempt_no"] == 1
    listed = client.get("/api/presales/attempts?lead_id=%d" % lead_id,
                        headers=headers).json()["attempts"]
    assert len(listed) == 1


def test_sla_missed_is_recorded_not_hidden(client):
    from app.db import SessionLocal
    from app.leads import Lead

    headers, tenant_id = register(client)
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Late Lead",
                    phone="9876543212", source="portal",
                    message="price batao")
        db.add(lead)
        db.commit()
        lead_id = lead.id
    old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    resp = client.post("/api/presales/enquiries", headers=headers,
                       json={"lead_id": lead_id, "enquiry_at": old})
    assert resp.status_code == 201, resp.text
    assert resp.json()["sla_met"] is False
    assert resp.json()["seconds_to_queue"] >= 600


def test_approve_is_honest_not_connected_and_outcome_retries(client):
    headers, _ = register(client)
    attempt = new_enquiry(client, headers)["attempt"]
    # outcome before approval is a conflict
    resp = client.post("/api/presales/attempts/%d/outcome" % attempt["id"],
                       headers=headers, json={"outcome": "no_answer"})
    assert resp.status_code == 409
    decided = approve_attempt(client, headers, attempt["id"])
    assert decided["status"] == "approved_not_connected"
    assert "nothing was sent" in decided["detail"]
    result = outcome(client, headers, attempt["id"], "no_answer")
    assert result["attempt"]["status"] == "no_answer"
    assert result["next_attempt"]["attempt_no"] == 2
    assert result["next_attempt"]["status"] == "approval_pending"
    assert result["fallback"] is None


def test_attempts_exhausted_falls_back_to_whatsapp_queue(client):
    headers, _ = register(client)
    attempt = new_enquiry(client, headers)["attempt"]
    for expected_no in (1, 2, 3):
        assert attempt["attempt_no"] == expected_no
        approve_attempt(client, headers, attempt["id"])
        result = outcome(client, headers, attempt["id"], "busy")
        attempt = result["next_attempt"]
    assert attempt is None
    assert result["attempt"]["status"] == "fallback_queued"
    fallback = result["fallback"]
    assert fallback["kind"] == "fallback_message"
    assert fallback["status"] == "approval_pending"
    assert fallback["language"] == "hinglish"
    assert "WhatsApp" in fallback["body"]
    # approving the fallback still sends nothing (not connected)
    resp = client.post("/api/presales/outbound/%d/decide" % fallback["id"],
                       headers=headers, json={"decision": "approve"})
    assert resp.json()["status"] == "approved_not_connected"


def test_answered_closes_chain_and_reject_places_no_call(client):
    headers, _ = register(client)
    attempt = new_enquiry(client, headers)["attempt"]
    approve_attempt(client, headers, attempt["id"])
    result = outcome(client, headers, attempt["id"], "answered")
    assert result["next_attempt"] is None and result["fallback"] is None
    attempt2 = new_enquiry(client, headers, phone="9876543211")["attempt"]
    resp = client.post("/api/presales/attempts/%d/decide" % attempt2["id"],
                       headers=headers, json={"decision": "reject"})
    assert resp.json()["status"] == "rejected"


def test_speed_to_lead_status_shape(client):
    headers, _ = register(client)
    new_enquiry(client, headers)
    resp = client.get("/api/presales/speed-to-lead", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["enquiries"], body
    row = body["enquiries"][0]
    assert row["call_status"] == "approval_pending"
    assert row["language"] == "hinglish"
    assert row["seconds_to_call"] is not None
    assert body["providers"]["voice"]["connected"] is False
    assert body["providers"]["whatsapp"]["connected"] is False
    assert body["counts"]["attempts_approval_pending"] >= 1


def test_tenant_isolation(client):
    headers, _ = register(client)
    attempt = new_enquiry(client, headers)["attempt"]
    other, _ = register(client)
    resp = client.post("/api/presales/attempts/%d/decide" % attempt["id"],
                       headers=other, json={"decision": "approve"})
    assert resp.status_code == 404
    listed = client.get("/api/presales/attempts", headers=other)
    assert all(a["id"] != attempt["id"]
               for a in listed.json()["attempts"])


# -- WhatsApp agent -------------------------------------------------------

def whatsapp(client, headers, lead_id, text, **extra):
    payload = {"lead_id": lead_id, "text": text}
    payload.update(extra)
    resp = client.post("/api/presales/whatsapp/inbound", headers=headers,
                       json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_whatsapp_reply_queued_in_buyer_language_not_sent(client):
    headers, _ = register(client)
    lead_id = new_enquiry(client, headers)["lead_id"]
    body = whatsapp(client, headers, lead_id,
                    "Namaste, mujhe 2 BHK ka price batao")
    assert body["sent"] is False
    assert body["language"] == "hinglish"
    assert body["intent"] == "price"
    queued = body["queued"]
    assert len(queued) == 1
    assert queued[0]["kind"] == "whatsapp_reply"
    assert queued[0]["status"] == "approval_pending"
    assert queued[0]["drafted_by"] in ("template", "gemini")
    hindi = whatsapp(client, headers, lead_id, "मुझे घर की कीमत बताइए")
    assert hindi["language"] == "hi"
    assert "जी" in hindi["queued"][0]["body"]


def test_whatsapp_brochure_only_when_registered(client):
    headers, _ = register(client)
    lead_id = new_enquiry(client, headers)["lead_id"]
    property_id = seed_property(client, headers)
    missing = whatsapp(client, headers, lead_id, "Brochure bhej do",
                       property_id=property_id)
    assert missing["brochure_status"] == "not_registered"
    assert all(q["kind"] != "brochure_share" for q in missing["queued"])
    resp = client.post("/api/presales/brochures", headers=headers, json={
        "title": "Skyline brochure",
        "asset_ref": "https://example.com/skyline.pdf",
        "property_id": property_id, "language": "hinglish"})
    assert resp.status_code == 201, resp.text
    shared = whatsapp(client, headers, lead_id, "Brochure bhej do",
                      property_id=property_id)
    assert shared["brochure_status"] == "queued_for_approval"
    kinds = [q["kind"] for q in shared["queued"]]
    assert "brochure_share" in kinds
    share = [q for q in shared["queued"]
             if q["kind"] == "brochure_share"][0]
    assert "skyline.pdf" in share["body"]
    assert share["status"] == "approval_pending"


def test_whatsapp_books_site_visit_via_existing_visits(client):
    headers, _ = register(client)
    lead_id = new_enquiry(client, headers)["lead_id"]
    property_id = seed_property(client, headers)
    slot = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=11, minute=0, second=0, microsecond=0)
    body = whatsapp(client, headers, lead_id,
                    "Site visit book kar do kal",
                    property_id=property_id, slot_at=slot.isoformat())
    assert body["intent"] == "visit"
    assert body["visit"]["status"] == "scheduled"
    assert body["visit"]["lead_id"] == lead_id
    assert body["session"]["state"] == "booked"
    assert any(q["kind"] == "visit_confirmation" for q in body["queued"])
    visits = client.get("/api/visits", headers=headers)
    assert visits.status_code == 200, visits.text


def test_whatsapp_visit_without_slot_asks_instead_of_booking(client):
    headers, _ = register(client)
    lead_id = new_enquiry(client, headers)["lead_id"]
    body = whatsapp(client, headers, lead_id, "Mujhe site visit karna hai")
    assert body["visit"] is None
    assert body["session"]["state"] == "visit_booking"
    assert body["queued"][0]["status"] == "approval_pending"


def test_whatsapp_handover_state(client):
    headers, _ = register(client)
    lead_id = new_enquiry(client, headers)["lead_id"]
    body = whatsapp(client, headers, lead_id,
                    "Mujhe kisi insaan se baat karni hai")
    assert body["intent"] == "handover"
    assert body["session"]["state"] == "handover"
