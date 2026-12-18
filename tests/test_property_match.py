import uuid
from types import SimpleNamespace

from app.db import Base, SessionLocal, engine
from app.properties import PropertyListing
from app.properties.match import rank_matches, score_property

BUDGET = 10_000_000


def register(client):
    email = "prop-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Prop " + email, "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def seed(tenant_id, title, area, price, bhk):
    Base.metadata.create_all(bind=engine, tables=[PropertyListing.__table__])
    with SessionLocal() as db:
        row = PropertyListing(tenant_id=tenant_id, title=title, area=area,
                              price=price, bhk=bhk)
        db.add(row)
        db.commit()
        return row.id


def match(client, headers, budget=BUDGET, area="Vijay Nagar", bhk=3):
    resp = client.get("/api/properties/match", headers=headers,
                      params={"budget": budget, "area": area, "bhk": bhk})
    assert resp.status_code == 200, resp.text
    return resp.json()["matches"]


def test_perfect_match_on_top(client):
    headers, tenant_id = register(client)
    near = seed(tenant_id, "Near", "Vijay Nagar", int(BUDGET * 1.10), 4)  # bhk +1
    perfect = seed(tenant_id, "Perfect", "vijay nagar", BUDGET, 3)  # case-insensitive
    matches = match(client, headers)
    assert [m["id"] for m in matches] == [perfect, near]
    assert matches[0]["score"] == 1.0
    assert 0.5 <= matches[1]["score"] < 1.0


def test_over_budget_dropped(client):
    headers, tenant_id = register(client)
    seed(tenant_id, "Too pricey", "Vijay Nagar", int(BUDGET * 1.30), 3)
    seed(tenant_id, "Too cheap", "Vijay Nagar", int(BUDGET * 0.70), 3)
    inside = seed(tenant_id, "Inside band", "Vijay Nagar", int(BUDGET * 1.14), 3)
    assert [m["id"] for m in match(client, headers)] == [inside]


def test_cross_tenant_never_returned(client):
    headers_a, tenant_a = register(client)
    headers_b, tenant_b = register(client)
    mine = seed(tenant_a, "Mine", "Vijay Nagar", BUDGET, 3)
    theirs = seed(tenant_b, "Theirs", "Vijay Nagar", BUDGET, 3)
    assert [m["id"] for m in match(client, headers_a)] == [mine]
    assert [m["id"] for m in match(client, headers_b)] == [theirs]


def test_empty_result(client):
    headers, tenant_id = register(client)
    seed(tenant_id, "Elsewhere", "Palasia", BUDGET, 2)
    assert match(client, headers, area="Bhawarkua", bhk=5) == []


def test_unauthenticated_rejected(client):
    resp = client.get("/api/properties/match",
                      params={"budget": BUDGET, "area": "Vijay Nagar", "bhk": 3})
    assert resp.status_code == 401


def test_scoring_boundaries():
    # Exactly +15% is inside the band; one rupee beyond is dropped.
    assert score_property(int(BUDGET * 1.15), "Vijay Nagar", 3,
                          BUDGET, "VIJAY NAGAR", 3) == 0.6
    assert score_property(int(BUDGET * 1.15) + 1, "Vijay Nagar", 3,
                          BUDGET, "Vijay Nagar", 3) is None
    # Budget-only fit (0.4) is below the 0.5 floor and dropped by ranking.
    weak = SimpleNamespace(id=1, price=BUDGET, area="Palasia", bhk=2)
    assert score_property(weak.price, weak.area, weak.bhk, BUDGET, "Vijay Nagar", 3) == 0.4
    assert rank_matches([weak], BUDGET, "Vijay Nagar", 3) == []
    # Top-5 cap, best first.
    many = [SimpleNamespace(id=i, price=BUDGET + i * 1000, area="Vijay Nagar", bhk=3)
            for i in range(8)]
    ranked = rank_matches(many, BUDGET, "Vijay Nagar", 3)
    assert [prop.id for prop, _ in ranked] == [0, 1, 2, 3, 4]
