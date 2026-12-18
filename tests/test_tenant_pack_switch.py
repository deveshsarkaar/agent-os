import uuid

from app.packs import load_pack


def auth(client, industry="real-estate"):
    email = "packswitch-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Switch Co",
        "industry": industry})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def test_me_requires_auth(client):
    from app.config import settings
    object.__setattr__(settings, "demo_mode", False)
    try:
        assert client.get("/api/tenants/me").status_code == 401
    finally:
        object.__setattr__(settings, "demo_mode", True)
    assert client.patch("/api/tenants/me/pack",
                        json={"pack_key": "clinic"}).status_code == 401


def test_me_returns_tenant_pack_departments_agents(client):
    headers = auth(client)
    name = "Me Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=headers,
                          json={"name": name, "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    tid = created.json()["tenant_id"]
    resp = client.get("/api/tenants/me", headers={**headers, "X-Tenant-Id": str(tid)})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == name and body["slug"] == created.json()["slug"]
    assert body["pack_key"] == "clinic"
    pack = load_pack("clinic")
    assert len(body["agents"]) == sum(len(d["agents"]) for d in pack["departments"])
    assert {d["key"] for d in body["departments"]} == {d["key"] for d in pack["departments"]}


def test_switch_pack_seeds_new_keeps_old_no_duplicates(client):
    headers = auth(client)
    name = "Switch Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=headers,
                          json={"name": name, "pack_key": "clinic"})
    tid = created.json()["tenant_id"]
    h = {**headers, "X-Tenant-Id": str(tid)}
    before = client.get("/api/tenants/me", headers=h).json()
    resp = client.patch("/api/tenants/me/pack", headers=h,
                        json={"pack_key": "coaching"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["pack_key"] == "coaching" and body["agents_added"] > 0
    old_names = {a["name"] for a in before["agents"]}
    assert old_names <= {a["name"] for a in body["agents"]}
    again = client.patch("/api/tenants/me/pack", headers=h,
                         json={"pack_key": "coaching"})
    assert again.json()["agents_added"] == 0
    assert len(again.json()["agents"]) == len(body["agents"])


def test_switch_unknown_pack_404_and_tenant_scoped(client):
    headers = auth(client)
    name = "Scope Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=headers,
                          json={"name": name, "pack_key": "clinic"})
    tid = created.json()["tenant_id"]
    h = {**headers, "X-Tenant-Id": str(tid)}
    assert client.patch("/api/tenants/me/pack", headers=h,
                        json={"pack_key": "no-such-pack"}).status_code == 404
    other = auth(client)
    resp = client.get("/api/tenants/me",
                      headers={**other, "X-Tenant-Id": str(tid)})
    assert resp.status_code in (403, 404) or resp.json()["tenant_id"] != tid


def test_init_db_adds_pack_key_to_old_schema(tmp_path):
    """Purana SQLite DB (tenants bina pack_key) init ke baad column paaye,
    existing row intact rahe, aur dobara init bhi safe ho."""
    from sqlalchemy import create_engine, text

    from app.db import init_db

    old_engine = create_engine("sqlite:///%s" % (tmp_path / "old.db"))
    with old_engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, "
            "slug VARCHAR(64) UNIQUE, name VARCHAR(200), "
            "created_at DATETIME)"))
        conn.execute(text(
            "INSERT INTO tenants (id, slug, name) VALUES (1, 'old-co', 'Old Co')"))

    init_db(old_engine)
    init_db(old_engine)  # idempotent: column pehle se hai to ALTER nahi

    with old_engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(tenants)"))}
        assert "pack_key" in columns
        row = conn.execute(text(
            "SELECT slug, name, pack_key FROM tenants WHERE id = 1")).one()
        assert row.slug == "old-co"
        assert row.name == "Old Co"
        assert row.pack_key == ""
