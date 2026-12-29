"""MUSE-VOICE-03: worker tool records land in the DB.

book_site_visit -> POST /api/voice/visit and hand_over ->
POST /api/voice/handover, with the exact payloads app.voice.agent
posts.  No live network: TestClient against the real app and DB.
"""
import json

from sqlalchemy import func, select

from app.db import SessionLocal
from app.leads import Lead
from app.models import Agent, Approval, Tenant, WorkflowRun
from app.voice.named import demo_tenant_id


def _demo_agent_id(name="Amit"):
    db = SessionLocal()
    try:
        tenant_id = demo_tenant_id(db)
        agent = db.scalar(select(Agent).where(
            Agent.tenant_id == tenant_id, Agent.name == name))
        assert agent is not None, "seeded demo agent %s missing" % name
        return tenant_id, agent.id
    finally:
        db.close()


def _run(run_id):
    db = SessionLocal()
    try:
        run = db.get(WorkflowRun, run_id)
        assert run is not None
        return run.tenant_id, run.workflow_key, run.status, \
            json.loads(run.payload)
    finally:
        db.close()


def test_visit_creates_record_with_agent(client):
    tenant_id, agent_id = _demo_agent_id()
    resp = client.post("/api/voice/visit", json={
        "project": "Skyline Heights, Wakad", "when": "kal subah 11 baje",
        "name": "Ramesh", "phone": "9876543210", "agent_id": agent_id})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["agent_id"] == agent_id and body["status"] == "queued"
    run_tenant, workflow, status, payload = _run(body["id"])
    assert run_tenant == tenant_id
    assert workflow == "voice_site_visit" and status == "queued"
    assert payload["project"] == "Skyline Heights, Wakad"
    assert payload["when"] == "kal subah 11 baje"
    assert payload["name"] == "Ramesh"
    assert payload["phone"] == "9876543210"
    assert payload["agent_id"] == agent_id
    assert payload["agent_name"] == "Amit"
    assert payload["confirmation_pending"] is True


def test_visit_without_agent_and_extra_fields(client):
    # Nia mode posts agent_id null and empty name/phone; extra worker
    # fields must be kept, not rejected.
    resp = client.post("/api/voice/visit", json={
        "project": "Baner 3BHK", "when": "Sunday 4pm", "name": "",
        "phone": "", "agent_id": None, "room": "demo-42"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["agent_id"] is None
    _, _, _, payload = _run(body["id"])
    assert payload["agent_id"] is None and payload["agent_name"] is None
    assert payload["extra"] == {"room": "demo-42"}


def test_handover_creates_record_and_pending_approval(client):
    tenant_id, agent_id = _demo_agent_id()
    resp = client.post("/api/voice/handover", json={
        "reason": "caller wants a human about pricing",
        "agent_id": agent_id})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["agent_id"] == agent_id and body["approval_id"]
    run_tenant, workflow, status, payload = _run(body["id"])
    assert run_tenant == tenant_id
    assert workflow == "voice_handover" and status == "waiting"
    assert payload["reason"] == "caller wants a human about pricing"
    assert payload["agent_id"] == agent_id
    db = SessionLocal()
    try:
        approval = db.get(Approval, body["approval_id"])
        assert approval is not None
        assert approval.tenant_id == tenant_id
        assert approval.run_id == body["id"]
        assert approval.status == "pending"
        meta = json.loads(approval.reason)
        assert meta["step"] == "voice_handover"
        assert meta["payload"]["agent_id"] == agent_id
    finally:
        db.close()


def test_handover_without_agent(client):
    resp = client.post("/api/voice/handover",
                       json={"reason": "caller upset", "agent_id": None})
    assert resp.status_code == 201, resp.text
    assert resp.json()["agent_id"] is None
    _, _, _, payload = _run(resp.json()["id"])
    assert payload["agent_id"] is None


def test_unknown_and_cross_tenant_agent_ignored_not_crash(client):
    db = SessionLocal()
    other_id = None
    try:
        other = Tenant(name="Other Co", slug="voice03-other")
        db.add(other)
        db.flush()
        stranger = Agent(tenant_id=other.id, name="Stranger",
                         department="leads", role="caller")
        db.add(stranger)
        db.commit()
        other_id = stranger.id
    finally:
        db.close()
    for bad_id in (999999, other_id):
        resp = client.post("/api/voice/visit", json={
            "project": "Hinjewadi", "when": "tomorrow", "name": "",
            "phone": "", "agent_id": bad_id})
        assert resp.status_code == 201, resp.text
        assert resp.json()["agent_id"] is None
        _, _, _, payload = _run(resp.json()["id"])
        assert payload["agent_id"] is None
        assert payload["agent_name"] is None
        resp = client.post("/api/voice/handover", json={
            "reason": "needs human", "agent_id": bad_id})
        assert resp.status_code == 201, resp.text
        assert resp.json()["agent_id"] is None


def test_missing_or_blank_fields_422(client):
    assert client.post("/api/voice/visit", json={
        "when": "tomorrow"}).status_code == 422
    assert client.post("/api/voice/visit", json={
        "project": "Baner"}).status_code == 422
    assert client.post("/api/voice/visit", json={
        "project": "  ", "when": "tomorrow"}).status_code == 422
    assert client.post("/api/voice/visit", json={
        "project": "Baner", "when": ""}).status_code == 422
    assert client.post("/api/voice/handover",
                       json={}).status_code == 422
    assert client.post("/api/voice/handover", json={
        "reason": "   "}).status_code == 422
    assert client.post("/api/voice/handover", json={
        "reason": "ok", "agent_id": True}).status_code == 422


def _demo_lead(phone="9000000777"):
    db = SessionLocal()
    try:
        tenant_id = demo_tenant_id(db)
        lead = Lead(tenant_id=tenant_id, name="Priya", phone=phone,
                    source="voice-test")
        db.add(lead)
        db.commit()
        return tenant_id, lead.id
    finally:
        db.close()


def _run_count(workflow_key):
    db = SessionLocal()
    try:
        return db.scalar(select(func.count()).select_from(WorkflowRun).where(
            WorkflowRun.workflow_key == workflow_key))
    finally:
        db.close()


def test_visit_and_handover_attach_lead_id(client):
    _, agent_id = _demo_agent_id()
    _, lead_id = _demo_lead()
    resp = client.post("/api/voice/visit", json={
        "project": "Lead Heights", "when": "kal 5 baje", "name": "Priya",
        "phone": "9000000777", "agent_id": agent_id, "lead_id": lead_id})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["lead_id"] == lead_id and body["duplicate"] is False
    _, _, _, payload = _run(body["id"])
    assert payload["lead_id"] == lead_id and payload["lead_name"] == "Priya"
    assert payload["agent_id"] == agent_id
    resp = client.post("/api/voice/handover", json={
        "reason": "pricing par human chahiye", "agent_id": agent_id,
        "lead_id": lead_id})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["lead_id"] == lead_id
    _, _, _, payload = _run(body["id"])
    assert payload["lead_id"] == lead_id
    db = SessionLocal()
    try:
        approval = db.get(Approval, body["approval_id"])
        meta = json.loads(approval.reason)
        assert meta["payload"]["lead_id"] == lead_id
    finally:
        db.close()


def test_unknown_and_cross_tenant_lead_ignored_not_crash(client):
    db = SessionLocal()
    try:
        other = Tenant(name="Lead Other", slug="voice03-lead-other")
        db.add(other)
        db.flush()
        stranger = Lead(tenant_id=other.id, name="Stranger",
                        phone="9000000888", source="test")
        db.add(stranger)
        db.commit()
        other_lead_id = stranger.id
    finally:
        db.close()
    for bad_id in (999999, other_lead_id):
        resp = client.post("/api/voice/visit", json={
            "project": "Cross Tenant Towers %s" % bad_id,
            "when": "tomorrow", "name": "", "phone": "9000000999",
            "agent_id": None, "lead_id": bad_id})
        assert resp.status_code == 201, resp.text
        assert resp.json()["lead_id"] is None
        _, _, _, payload = _run(resp.json()["id"])
        assert payload["lead_id"] is None and payload["lead_name"] is None
    assert client.post("/api/voice/visit", json={
        "project": "Baner", "when": "kal",
        "lead_id": True}).status_code == 422


def test_duplicate_booking_same_id_no_second_row(client):
    before = _run_count("voice_site_visit")
    body = {"project": "Dedupe Heights", "when": "Sunday 11am",
            "name": "Kiran", "phone": "+91 98111 22222",
            "agent_id": None}
    first = client.post("/api/voice/visit", json=body)
    assert first.status_code == 201, first.text
    assert first.json()["duplicate"] is False
    # Same booking, phone formatted differently, project case/spacing
    # different: still the same record.
    second = client.post("/api/voice/visit", json={
        **body, "project": "  dedupe   heights ", "phone": "919811122222"})
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["duplicate"] is True
    assert _run_count("voice_site_visit") == before + 1
    # A different slot for the same caller is a new booking.
    third = client.post("/api/voice/visit",
                        json={**body, "when": "Sunday 4pm"})
    assert third.json()["id"] != first.json()["id"]
    assert third.json()["duplicate"] is False
    assert _run_count("voice_site_visit") == before + 2


def test_explicit_idempotency_key_dedupes_visit_and_handover(client):
    visit = {"project": "Key Heights", "when": "Monday 10am", "name": "",
             "phone": "", "agent_id": None,
             "idempotency_key": "call-abc-visit-1"}
    first = client.post("/api/voice/visit", json=visit)
    second = client.post("/api/voice/visit", json=visit)
    assert first.json()["duplicate"] is False
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["duplicate"] is True
    before_runs = _run_count("voice_handover")
    handover = {"reason": "human chahiye", "agent_id": None,
                "idempotency_key": "call-abc-handover-1"}
    first = client.post("/api/voice/handover", json=handover)
    second = client.post("/api/voice/handover", json=handover)
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["approval_id"] == first.json()["approval_id"]
    assert second.json()["duplicate"] is True
    assert _run_count("voice_handover") == before_runs + 1
    # Same reason without a key is a legitimate new handover.
    third = client.post("/api/voice/handover",
                        json={"reason": "human chahiye", "agent_id": None})
    assert third.json()["id"] != first.json()["id"]
    assert third.json()["duplicate"] is False
    assert client.post("/api/voice/handover", json={
        "reason": "x", "idempotency_key": "  "}).status_code == 422
