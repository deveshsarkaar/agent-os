"""Inventory CRUD: validation, tenant isolation, archive vs match."""
import uuid

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.listings import Listing, Requirement, match as listing_match
from app.properties.schema import ensure_property_schema


def register(client):
    email = "inv-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Inv " + email, "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def create(client, headers, **overrides):
    payload = {"title": "Skyline 3BHK", "locality": "Vijay Nagar",
               "city": "Indore", "property_type": "apartment",
               "price": 10_000_000, "bhk": 3, "bathrooms": 2,
               "area_sqft": 1450, "description": "Park facing"}
    payload.update(overrides)
    return client.post("/api/properties", headers=headers, json=payload)


def test_create_get_list_roundtrip(client):
    headers, tenant_id = register(client)
    resp = create(client, headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["tenant_id"] == tenant_id
    assert body["area"] == body["locality"] == "Vijay Nagar"
    assert body["city"] == "Indore" and body["status"] == "active"
    assert body["bathrooms"] == 2 and body["area_sqft"] == 1450

    got = client.get("/api/properties/%d" % body["id"], headers=headers)
    assert got.status_code == 200 and got.json()["id"] == body["id"]

    listed = client.get("/api/properties", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    assert listed.json()["properties"][0]["id"] == body["id"]


def test_create_validation_422(client):
    headers, _ = register(client)
    for overrides in ({"price": 0}, {"price": -5}, {"bhk": 0},
                      {"locality": "  ", "area": ""}, {"title": " "},
                      {"status": "pending"}, {"bathrooms": -1},
                      {"area_sqft": 0},
                      {"area": "Palasia", "locality": "Vijay Nagar"}):
        resp = create(client, headers, **overrides)
        assert resp.status_code == 422, (overrides, resp.text)
    # Nothing invalid was stored.
    assert client.get("/api/properties", headers=headers).json()["total"] == 0


def test_update_and_status_transitions(client):
    headers, _ = register(client)
    prop_id = create(client, headers).json()["id"]
    resp = client.patch("/api/properties/%d" % prop_id, headers=headers,
                        json={"price": 9_500_000, "status": "sold"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["price"] == 9_500_000 and resp.json()["status"] == "sold"
    # Relist is allowed; empty patch and bad values are 422.
    resp = client.patch("/api/properties/%d" % prop_id, headers=headers,
                        json={"status": "active"})
    assert resp.json()["status"] == "active"
    assert client.patch("/api/properties/%d" % prop_id, headers=headers,
                        json={}).status_code == 422
    assert client.patch("/api/properties/%d" % prop_id, headers=headers,
                        json={"price": 0}).status_code == 422
    assert client.patch("/api/properties/%d" % prop_id, headers=headers,
                        json={"status": "gone"}).status_code == 422


def test_archive_excluded_from_match_and_idempotent(client):
    headers, _ = register(client)
    keep = create(client, headers, title="Keep").json()["id"]
    drop = create(client, headers, title="Drop").json()["id"]

    def matched_ids():
        resp = client.get("/api/properties/match", headers=headers, params={
            "budget": 10_000_000, "area": "Vijay Nagar", "bhk": 3})
        assert resp.status_code == 200, resp.text
        return [m["id"] for m in resp.json()["matches"]]

    assert set(matched_ids()) == {keep, drop}
    resp = client.post("/api/properties/%d/archive" % drop, headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "archived"
    assert matched_ids() == [keep]
    # Archiving again is a no-op success; sold also leaves the match.
    assert client.post("/api/properties/%d/archive" % drop,
                       headers=headers).status_code == 200
    client.patch("/api/properties/%d" % keep, headers=headers,
                 json={"status": "sold"})
    assert matched_ids() == []


def test_tenant_isolation_404_and_list(client):
    headers_a, _ = register(client)
    headers_b, _ = register(client)
    mine = create(client, headers_a).json()["id"]
    assert client.get("/api/properties", headers=headers_b).json()["total"] == 0
    assert client.get("/api/properties/%d" % mine,
                      headers=headers_b).status_code == 404
    assert client.patch("/api/properties/%d" % mine, headers=headers_b,
                        json={"price": 1}).status_code == 404
    assert client.post("/api/properties/%d/archive" % mine,
                       headers=headers_b).status_code == 404
    # Owner's row untouched by the cross-tenant attempts.
    body = client.get("/api/properties/%d" % mine, headers=headers_a).json()
    assert body["price"] == 10_000_000 and body["status"] == "active"


def test_list_filters_and_pagination_guard(client):
    headers, _ = register(client)
    for i in range(5):
        create(client, headers, title="Flat %d" % i,
               locality="Vijay Nagar" if i % 2 == 0 else "Palasia",
               price=5_000_000 + i * 1_000_000, bhk=2 + (i % 2))
    by_area = client.get("/api/properties", headers=headers,
                         params={"locality": "vijay nagar"}).json()
    assert by_area["total"] == 3
    by_bhk_price = client.get("/api/properties", headers=headers, params={
        "bhk": 2, "min_price": 6_000_000, "max_price": 9_000_000}).json()
    assert by_bhk_price["total"] == 2
    page = client.get("/api/properties", headers=headers,
                      params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 5 and len(page["properties"]) == 2
    assert client.get("/api/properties", headers=headers,
                      params={"limit": 1000}).status_code == 422
    assert client.get("/api/properties", headers=headers,
                      params={"status": "nope"}).status_code == 422
    search = client.get("/api/properties", headers=headers,
                        params={"q": "flat 3"}).json()
    assert search["total"] == 1


def test_unauthenticated_401(client):
    assert client.get("/api/properties").status_code == 401
    assert client.post("/api/properties", json={}).status_code == 401


def test_old_schema_table_upgraded_in_place():
    """A pre-existing properties table gains columns; rows survive."""
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, slug VARCHAR(64),"
            " name VARCHAR(200), created_at DATETIME)"))
        conn.execute(text(
            "CREATE TABLE properties (id INTEGER PRIMARY KEY,"
            " tenant_id INTEGER REFERENCES tenants(id), title VARCHAR(200),"
            " area VARCHAR(120), price INTEGER, bhk INTEGER,"
            " created_at DATETIME)"))
        conn.execute(text("INSERT INTO tenants VALUES (1, 'a', 'A', NULL)"))
        conn.execute(text(
            "INSERT INTO properties VALUES (1, 1, 'Old flat', 'Palasia',"
            " 5000000, 2, '2026-12-01 00:00:00')"))
    ensure_property_schema(engine)
    ensure_property_schema(engine)  # idempotent second run
    columns = {c["name"] for c in inspect(engine).get_columns("properties")}
    assert {"city", "property_type", "status", "bathrooms", "area_sqft",
            "description", "updated_at"} <= columns
    with Session(engine) as db:
        row = db.execute(text(
            "SELECT title, status, city FROM properties WHERE id = 1")).one()
    assert row == ("Old flat", "active", "")


def test_pure_listing_matcher_accepts_active_status():
    active = Listing("l1", "3BHK", "Sector 150", 9_500_000, 3, 1650,
                     status="active")
    archived = Listing("l2", "3BHK", "Sector 150", 9_500_000, 3, 1650,
                       status="archived")
    got = listing_match(
        Requirement(budget=10_000_000, bhk=3, locality="Sector 150"),
        [active, archived])
    assert [m["id"] for m in got] == ["l1"]
