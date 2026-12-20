"""HTTP surface for the Agency specialist roster."""
from app.agency import catalog


def test_agency_divisions_and_specialists(client):
    resp = client.get("/api/agency/divisions")
    assert resp.status_code == 200, resp.text
    divisions = resp.json()["divisions"]
    assert len(divisions) == 18
    assert any(row["key"] == "engineering" and row["count"] > 0 for row in divisions)

    resp = client.get("/api/agency/specialists", params={"q": "instagram", "limit": 5})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] >= 1
    assert len(body["specialists"]) <= 5
    assert all("sections" in row for row in body["specialists"])

    page = client.get("/api/agency/specialists",
                      params={"division": "sales", "limit": 3, "offset": 0}).json()
    assert page["total"] == len(catalog.list_specialists(division="sales"))
    assert all(row["division"] == "sales" for row in page["specialists"])


def test_agency_specialist_detail_and_404(client):
    resp = client.get("/api/agency/specialists/engineering-frontend-developer")
    assert resp.status_code == 200, resp.text
    row = resp.json()
    assert row["name"] == "Frontend Developer"
    assert row["sections"]["mission"]
    missing = client.get("/api/agency/specialists/not-a-real-slug")
    assert missing.status_code == 404


def test_agency_department_recommendations(client):
    resp = client.get("/api/agency/departments/outreach/recommendations")
    assert resp.status_code == 200, resp.text
    rows = resp.json()["recommended"]
    assert rows
    assert rows[0]["slug"] == "sales-outreach"


def test_agency_runbooks_and_playbooks(client):
    resp = client.get("/api/agency/runbooks")
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["runbooks"]) >= 4

    book = client.get("/api/agency/runbooks/startup-mvp")
    assert book.status_code == 200, book.text
    roster = book.json()["roster"]
    assert any(agent.get("name") == "Agents Orchestrator" for group in roster
               for agent in group["agents"])
    assert client.get("/api/agency/runbooks/nope").status_code == 404

    listing = client.get("/api/agency/playbooks")
    assert listing.status_code == 200, listing.text
    assert len(listing.json()["phases"]) == 7
    assert listing.json()["guides"]

    detail = client.get("/api/agency/playbooks/phase-0-discovery")
    assert detail.status_code == 200, detail.text
    assert detail.json()["content"].strip()
    assert client.get("/api/agency/playbooks/nope").status_code == 404
    assert client.get("/api/agency/guides/handoff_templates").status_code == 200
    assert client.get("/api/agency/guides/nope").status_code == 404


def test_create_agent_rejects_unknown_specialist(client):
    resp = client.post("/api/agents", json={
        "name": "Tara", "department": "leads", "role": "Lead responder",
        "specialist": "not-a-real-specialist"})
    assert resp.status_code == 422, resp.text
