"""M4 builder/developer inventory + versioned price sheets."""
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Tenant
from app.realestate import builder
from app.realestate.common import NotFoundError, ValidationError, ensure_schema


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        ensure_schema(session)
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B")])
        session.commit()
        yield session


def make_project(db, tenant=1, **over):
    fields = {"builder_name": "Skyline Developers", "name": "Skyline Heights",
              "city": "Indore", "locality": "Vijay Nagar",
              "rera_id": "P-IND-26-001", "status": "under_construction",
              "possession_date": "2028-06-30"}
    fields.update(over)
    return builder.create_project(db, tenant, fields)


def unit(code, **over):
    fields = {"unit_code": code, "tower": "A", "floor": 5, "bhk": 3,
              "carpet_sqft": 1200, "facing": "east"}
    fields.update(over)
    return fields


def test_project_crud_and_validation(db):
    project = make_project(db)
    assert project.status == "under_construction"
    assert builder.get_project(db, 1, project.id).name == "Skyline Heights"
    rows, total = builder.list_projects(db, 1, city="indore")
    assert total == 1 and rows[0].id == project.id
    updated = builder.update_project(db, 1, project.id, {"status": "ready"})
    assert updated.status == "ready"
    with pytest.raises(ValidationError):
        make_project(db, name="  ")
    with pytest.raises(ValidationError):
        make_project(db, status="sold-out")
    with pytest.raises(ValidationError):
        make_project(db, possession_date="30-06-2028")
    with pytest.raises(ValidationError):
        builder.list_projects(db, 1, status="nope")


def test_project_tenant_isolation(db):
    project = make_project(db, tenant=1)
    assert builder.list_projects(db, 2)[1] == 0
    with pytest.raises(NotFoundError):
        builder.get_project(db, 2, project.id)
    with pytest.raises(NotFoundError):
        builder.update_project(db, 2, project.id, {"status": "ready"})
    with pytest.raises(NotFoundError):
        builder.create_units(db, 2, project.id, [unit("A-501")])
    with pytest.raises(NotFoundError):
        builder.inventory_summary(db, 2, project.id)


def test_bulk_units_atomic_and_duplicate_rejected(db):
    project = make_project(db)
    rows = builder.create_units(db, 1, project.id,
                                [unit("A-501"), unit("A-502", floor=5),
                                 unit("B-101", tower="B", floor=1, bhk=2)])
    assert len(rows) == 3
    assert all(r.status == "available" for r in rows)
    with pytest.raises(ValidationError):
        builder.create_units(db, 1, project.id,
                             [unit("A-601"), unit("A-501")])  # dup of existing
    with pytest.raises(ValidationError):
        builder.create_units(db, 1, project.id,
                             [unit("A-701"), unit("A-701")])  # dup in batch
    # Atomic: neither failed batch left rows behind.
    _rows, total = builder.list_units(db, 1, project.id)
    assert total == 3
    with pytest.raises(ValidationError):
        builder.create_units(db, 1, project.id, [unit("A-801", bhk=0)])
    with pytest.raises(ValidationError):
        builder.create_units(db, 1, project.id, [])


def test_unit_status_transitions(db):
    project = make_project(db)
    row = builder.create_unit(db, 1, project.id, unit("A-501"))
    assert builder.set_unit_status(db, 1, row.id, "available").status == "available"
    builder.set_unit_status(db, 1, row.id, "blocked")
    builder.set_unit_status(db, 1, row.id, "booked")
    with pytest.raises(ValidationError):
        builder.set_unit_status(db, 1, row.id, "blocked")
    builder.set_unit_status(db, 1, row.id, "sold")
    with pytest.raises(ValidationError):
        builder.set_unit_status(db, 1, row.id, "available")  # sold is terminal
    builder.set_unit_status(db, 1, row.id, "archived")
    builder.set_unit_status(db, 1, row.id, "available")  # relist
    with pytest.raises(ValidationError):
        builder.set_unit_status(db, 1, row.id, "gone")
    with pytest.raises(NotFoundError):
        builder.set_unit_status(db, 2, row.id, "blocked")


def publish_sheet(db, project_id, **over):
    fields = {"base_rate_per_sqft": 8000, "floor_rise_per_floor": 50,
              "plc_amount": 200_000, "clubhouse_amount": 150_000,
              "parking_amount": 300_000, "gst_bps": 500}
    fields.update(over)
    sheet = builder.create_price_sheet(db, 1, project_id, fields)
    return builder.publish_price_sheet(db, 1, sheet.id)


def test_price_sheet_versioning_and_quote_math(db):
    project = make_project(db)
    row = builder.create_unit(db, 1, project.id, unit("A-501"))  # floor 5, 1200
    with pytest.raises(ValidationError):
        builder.quote_unit(db, 1, row.id)  # nothing published yet
    v1 = publish_sheet(db, project.id)
    assert v1.version == 1 and v1.status == "published"
    quote = builder.quote_unit(db, 1, row.id)
    # base 1200*8000=9,600,000; floor rise (5-1)*50*1200=240,000;
    # charges 650,000; subtotal 10,490,000; GST 5% = 524,500.
    assert quote["base_amount"] == 9_600_000
    assert quote["floor_rise_amount"] == 240_000
    assert quote["subtotal"] == 10_490_000
    assert quote["gst_amount"] == 524_500
    assert quote["total"] == 11_014_500
    assert quote["price_sheet_version"] == 1

    # A new draft does not move live quotes until published.
    v2 = builder.create_price_sheet(db, 1, project.id,
                                    {"base_rate_per_sqft": 9000})
    assert v2.version == 2 and v2.status == "draft"
    assert builder.quote_unit(db, 1, row.id)["price_sheet_version"] == 1
    # ...but quoting against the draft explicitly works (preview).
    preview = builder.quote_unit(db, 1, row.id, v2.id)
    assert preview["base_amount"] == 10_800_000
    assert preview["price_sheet_status"] == "draft"

    builder.publish_price_sheet(db, 1, v2.id)
    sheets = {s.version: s.status
              for s in builder.list_price_sheets(db, 1, project.id)}
    assert sheets == {1: "superseded", 2: "published"}
    assert builder.quote_unit(db, 1, row.id)["price_sheet_version"] == 2
    # Old quote still reproducible via the superseded sheet; no republish.
    assert builder.quote_unit(db, 1, row.id, v1.id)["total"] == 11_014_500
    with pytest.raises(ValidationError):
        builder.publish_price_sheet(db, 1, v1.id)
    assert builder.publish_price_sheet(db, 1, v2.id).status == "published"
    with pytest.raises(ValidationError):
        builder.create_price_sheet(db, 1, project.id,
                                   {"base_rate_per_sqft": 1, "version": 2})


def test_quote_base_price_override_and_ground_floor(db):
    project = make_project(db)
    publish_sheet(db, project.id)
    ground = builder.create_unit(db, 1, project.id,
                                 unit("A-001", floor=0, carpet_sqft=1000))
    quote = builder.quote_unit(db, 1, ground.id)
    assert quote["floor_rise_amount"] == 0
    assert quote["base_amount"] == 8_000_000
    override = builder.create_unit(db, 1, project.id,
                                   unit("PH-1", floor=20, base_price=25_000_000))
    quote = builder.quote_unit(db, 1, override.id)
    assert quote["base_amount"] == 25_000_000
    assert quote["floor_rise_amount"] == 0
    assert quote["subtotal"] == 25_650_000


def test_inventory_summary(db):
    project = make_project(db)
    builder.create_units(db, 1, project.id,
                         [unit("A-501"), unit("A-502"),
                          unit("A-503", status="booked"),
                          unit("A-504", status="sold")])
    summary = builder.inventory_summary(db, 1, project.id)
    assert summary["total_units"] == 4
    assert summary["counts"]["available"] == 2
    assert summary["counts"]["booked"] == 1
    assert summary["available_carpet_sqft"] == 2400
    assert summary["available_potential_value"] is None  # no sheet yet
    publish_sheet(db, project.id)
    summary = builder.inventory_summary(db, 1, project.id)
    assert summary["published_price_sheet_version"] == 1
    assert summary["available_potential_value"] == 2 * 11_014_500


def test_builder_api_and_isolation(client):
    def register():
        email = "re-%s@example.com" % uuid.uuid4().hex[:10]
        resp = client.post("/api/auth/register", json={
            "email": email, "password": "strong-pass-123",
            "company": "RE " + email, "industry": "real-estate"})
        assert resp.status_code == 200, resp.text
        return {"Authorization": "Bearer " + resp.json()["token"]}

    headers_a, headers_b = register(), register()
    resp = client.post("/api/realestate/projects", headers=headers_a, json={
        "builder_name": "Skyline", "name": "Heights", "city": "Indore"})
    assert resp.status_code == 201, resp.text
    project_id = resp.json()["id"]
    resp = client.post("/api/realestate/projects/%d/units" % project_id,
                       headers=headers_a,
                       json={"units": [unit("A-501"), unit("A-502")]})
    assert resp.status_code == 201 and resp.json()["total"] == 2
    unit_id = resp.json()["units"][0]["id"]
    resp = client.post(
        "/api/realestate/projects/%d/price-sheets" % project_id,
        headers=headers_a, json={"base_rate_per_sqft": 8000, "gst_bps": 500})
    sheet_id = resp.json()["id"]
    assert client.post("/api/realestate/price-sheets/%d/publish" % sheet_id,
                       headers=headers_a).status_code == 200
    quote = client.get("/api/realestate/units/%d/quote" % unit_id,
                       headers=headers_a)
    assert quote.status_code == 200 and quote.json()["total"] > 0
    # Cross-tenant: everything is a 404, lists are empty.
    assert client.get("/api/realestate/projects/%d" % project_id,
                      headers=headers_b).status_code == 404
    assert client.get("/api/realestate/units/%d/quote" % unit_id,
                      headers=headers_b).status_code == 404
    assert client.get("/api/realestate/projects",
                      headers=headers_b).json()["total"] == 0
    assert client.get("/api/realestate/projects").status_code == 401
    bad = client.post("/api/realestate/projects", headers=headers_a,
                      json={"builder_name": "x"})
    assert bad.status_code == 422


def test_schema_ensure_idempotent_on_existing_db():
    from sqlalchemy import inspect, text
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, slug VARCHAR(64),"
            " name VARCHAR(200), created_at DATETIME)"))
        conn.execute(text("INSERT INTO tenants VALUES (1, 'a', 'A', NULL)"))
    with Session(engine) as session:
        ensure_schema(session)
        ensure_schema(session)  # second run is a no-op
        project = make_project(session)
        assert project.id is not None
    tables = set(inspect(engine).get_table_names())
    assert {"re_projects", "re_units", "re_price_sheets",
            "re_channel_partners", "re_lead_assignments", "re_commissions",
            "re_reminders", "re_leases", "re_rent_invoices",
            "re_maintenance_tickets", "re_scheduled_replies",
            "re_portal_leads", "re_portal_intake_events"} <= tables
