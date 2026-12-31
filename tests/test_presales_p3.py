"""P3 presales: enrichment (4) + scoring/routing/reminders (7).

No live Gemini call: the Gemini extractor is exercised through an
injected transport, and the no-key path must fall back cleanly.
Nothing here sends anything — reminders stay queued/approval-gated.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.presales.enrichment import DeterministicExtractor, GeminiExtractor
from app.presales.graph import PresalesGraph
from app.presales.scoring import score_lead
from app.properties import PropertyListing
from app.visits import SiteVisit


def auth(client, company):
    email = "p3-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}, resp.json()["tenant_id"]


def seed_lead(tenant_id, message="", budget=None, phone="9000000301"):
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Lead", phone=phone,
                    source="portal", message=message, budget=budget)
        db.add(lead)
        db.commit()
        return lead.id


# --- enrichment parser -------------------------------------------------

def test_parser_budget_location_intent():
    out = DeterministicExtractor().extract(
        message="Mujhe Indore mein 3 BHK flat chahiye, budget 80 lakh to 1.2 crore, "
                "within 1 month lena hai, hindi mein batao")
    assert out.budget_min == 8_000_000
    assert out.budget_max == 12_000_000
    assert out.city == "Indore"
    assert out.intent == "buy"
    assert out.bhk == 3
    assert out.timeline_days == 30
    assert out.language == "hindi"


def test_parser_rent_and_honest_empty():
    rent = DeterministicExtractor().extract(
        message="2 bhk rent par chahiye Pune mein, kiraya 25 hazaar")
    assert rent.intent == "rent"
    assert rent.budget_max == 25_000
    empty = DeterministicExtractor().extract(message="hello")
    assert empty.budget_max is None and empty.intent == "unknown"
    assert empty.location == ""


def test_gemini_fallback_and_injected_transport():
    no_key = GeminiExtractor(api_key="")
    out = no_key.extract(message="flat chahiye Indore mein 50 lakh")
    assert out.source == "deterministic" and out.budget_max == 5_000_000

    def fake_transport(prompt):
        return ('{"budget_min": 6000000, "budget_max": 7500000,'
                ' "location": "Vijay Nagar", "city": "Indore",'
                ' "intent": "buy", "bhk": 3, "timeline_days": 45,'
                ' "language": "hindi"}')

    gemini = GeminiExtractor(api_key="test-only", transport=fake_transport)
    out = gemini.extract(message="ghar chahiye")
    assert out.source == "gemini"
    assert out.budget_max == 7_500_000 and out.location == "Vijay Nagar"

    broken = GeminiExtractor(api_key="test-only",
                             transport=lambda prompt: "not json")
    assert broken.extract(message="ghar chahiye").source == "deterministic"


def test_scoring_explainable_and_jev_capped():
    enrichment = DeterministicExtractor().extract(
        message="3 BHK flat chahiye Indore mein, budget 90 lakh, urgent")
    scored = score_lead(enrichment, status="new", has_phone=True)
    assert scored.grade == "hot" and scored.score >= 70
    assert all("reason" in r and "points" in r for r in scored.reasons)
    assert scored.next_best_action
    with_jev = score_lead(enrichment, jev_score=100)
    jev = [r for r in with_jev.reasons if r["signal"] == "jev"]
    assert jev and jev[0]["points"] <= 20
    cold = score_lead(DeterministicExtractor().extract(message="hi"))
    assert cold.grade == "cold"
    assert any(r["points"] == 0 for r in cold.reasons)


def test_graph_interface():
    graph = (PresalesGraph()
             .add_node("a", lambda s: {"x": 1})
             .add_node("b", lambda s: {"y": s["x"] + 1})
             .add_edge("a", "b").add_edge("b", None)
             .set_entry_point("a").compile())
    assert graph.invoke({}) == {"x": 1, "y": 2}


# --- API: enrich + score + route ---------------------------------------

def test_enrich_route_and_tenant_isolation(client):
    headers, tenant_id = auth(client, "P3 A")
    other_headers, other_id = auth(client, "P3 B")
    # Routing pool: Hindi/Indore agent vs English/Mumbai agent.
    for payload in (
            {"name": "Hindi Indore", "languages": "hindi",
             "locations": "indore", "budget_min": 1000000,
             "budget_max": 20000000, "capacity": 10},
            {"name": "English Mumbai", "languages": "english",
             "locations": "mumbai", "capacity": 10}):
        resp = client.post("/api/presales/agents", json=payload, headers=headers)
        assert resp.status_code == 201, resp.text

    lead_id = seed_lead(
        tenant_id,
        message="Indore mein 3 BHK flat chahiye, budget 80 lakh, hindi mein batao")
    # Honest empty state before enrichment.
    resp = client.get("/api/presales/leads/%d" % lead_id, headers=headers)
    assert resp.json()["enriched"] is False
    assert resp.json()["score"] is None

    resp = client.post("/api/presales/leads/%d/enrich" % lead_id,
                       json={}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["enriched"] is True
    assert body["budget_max"] == 8_000_000
    assert body["city"] == "Indore" and body["intent"] == "buy"
    assert body["grade"] in ("warm", "hot") and body["reasons"]
    assert body["assigned_agent_name"] == "Hindi Indore"
    assert any(r["rule"] == "language" for r in body["routing_reasons"])

    # Another tenant cannot see or enrich this lead.
    assert client.get("/api/presales/leads/%d" % lead_id,
                      headers=other_headers).status_code == 404
    assert client.post("/api/presales/leads/%d/enrich" % lead_id,
                       json={}, headers=other_headers).status_code == 404
    assert other_id != tenant_id


def test_enrich_all_and_unassigned_when_no_agents(client):
    headers, tenant_id = auth(client, "P3 Solo")
    seed_lead(tenant_id, message="Pune mein flat chahiye 60 lakh", phone="9000000302")
    seed_lead(tenant_id, message="hello", phone="9000000303")
    resp = client.post("/api/presales/enrich-all", json={}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["enriched"] == 2
    assert all(row["assigned_agent_id"] is None for row in resp.json()["leads"])
    # Second run: nothing left unenriched.
    resp = client.post("/api/presales/enrich-all", json={}, headers=headers)
    assert resp.json()["enriched"] == 0


def test_routing_respects_capacity(client):
    headers, tenant_id = auth(client, "P3 Cap")
    client.post("/api/presales/agents", headers=headers, json={
        "name": "Only One", "languages": "hindi", "locations": "indore",
        "capacity": 1})
    first = seed_lead(tenant_id, phone="9000000304",
                      message="Indore mein flat chahiye hindi")
    second = seed_lead(tenant_id, phone="9000000305",
                       message="Indore mein flat chahiye hindi")
    one = client.post("/api/presales/leads/%d/enrich" % first,
                      json={}, headers=headers).json()
    two = client.post("/api/presales/leads/%d/enrich" % second,
                      json={}, headers=headers).json()
    assert one["assigned_agent_name"] == "Only One"
    assert two["assigned_agent_id"] is None  # capacity full, honest


# --- reminders: queued, approval-gated, never dispatched ---------------

def seed_visit(tenant_id, lead_id, hours=72):
    Base.metadata.create_all(
        bind=engine, tables=[PropertyListing.__table__, SiteVisit.__table__])
    with SessionLocal() as db:
        prop = PropertyListing(tenant_id=tenant_id, title="Flat",
                               area="Vijay Nagar", city="Indore",
                               price=8000000, bhk=3)
        db.add(prop)
        db.flush()
        slot = datetime.now(timezone.utc) + timedelta(hours=hours)
        visit = SiteVisit(tenant_id=tenant_id, lead_id=lead_id,
                          property_id=prop.id,
                          slot_at=slot.replace(tzinfo=None),
                          status="scheduled")
        db.add(visit)
        db.commit()
        return visit.id


def test_visit_reminders_queue_approve_never_dispatched(client):
    headers, tenant_id = auth(client, "P3 Remind")
    other_headers, _ = auth(client, "P3 Remind B")
    lead_id = seed_lead(tenant_id, phone="9000000306")
    visit_id = seed_visit(tenant_id, lead_id)

    resp = client.post("/api/presales/visits/%d/reminders" % visit_id,
                       json={"offsets_minutes": [1440, 120]},
                       headers=headers)
    assert resp.status_code == 201, resp.text
    reminders = resp.json()["reminders"]
    assert resp.json()["dispatched"] is False
    assert len(reminders) == 2
    assert all(r["status"] == "pending_approval" for r in reminders)
    assert all(r["dispatched"] is False for r in reminders)

    # Idempotent re-queue.
    again = client.post("/api/presales/visits/%d/reminders" % visit_id,
                        json={"offsets_minutes": [1440, 120]},
                        headers=headers).json()["reminders"]
    assert all(r["duplicate"] for r in again)

    # Cross-tenant queue/list/decide are invisible.
    assert client.post("/api/presales/visits/%d/reminders" % visit_id,
                       json={}, headers=other_headers).status_code == 404
    assert client.get("/api/presales/reminders",
                      headers=other_headers).json()["reminders"] == []

    reminder_id = reminders[0]["id"]
    approved = client.post(
        "/api/presales/reminders/%d/approve" % reminder_id, headers=headers)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved_queued"
    assert approved.json()["dispatched"] is False
    # Second decision conflicts.
    assert client.post("/api/presales/reminders/%d/cancel" % reminder_id,
                       headers=headers).status_code == 409


def test_reminder_past_offset_skipped(client):
    headers, tenant_id = auth(client, "P3 Past")
    lead_id = seed_lead(tenant_id, phone="9000000307")
    visit_id = seed_visit(tenant_id, lead_id, hours=3)
    resp = client.post("/api/presales/visits/%d/reminders" % visit_id,
                       json={"offsets_minutes": [1440, 60]}, headers=headers)
    statuses = {r["offset_minutes"]: r["status"]
                for r in resp.json()["reminders"]}
    assert statuses[1440] == "skipped_past"
    assert statuses[60] == "pending_approval"
