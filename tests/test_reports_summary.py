import uuid

from app.db import Base, SessionLocal, engine
from app.leads import Lead


def auth(client, company):
    email = "reports-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}, resp.json()["tenant_id"]


def test_summary_empty_data_zeros(client):
    headers, _ = auth(client, "Reports Empty")
    resp = client.get("/api/reports/summary?days=7", headers=headers)
    assert resp.status_code == 200, resp.text
    series = resp.json()["series"]
    assert len(series) == 7
    assert all(row["leads"] == 0 and row["runs"] == 0 and row["approvals"] == 0
               for row in series)


def test_summary_counts_one_lead_today(client):
    headers, tenant_id = auth(client, "Reports One")
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    with SessionLocal() as db:
        db.add(Lead(tenant_id=tenant_id, name="Riya", phone="9000000301",
                    source="portal"))
        db.commit()
    resp = client.get("/api/reports/summary?days=7", headers=headers)
    assert resp.status_code == 200, resp.text
    series = resp.json()["series"]
    assert series[-1]["leads"] == 1
    assert sum(row["leads"] for row in series) == 1
