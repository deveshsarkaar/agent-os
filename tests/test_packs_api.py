import uuid


def auth(client):
    email = "packs-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Packs Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def test_packs_requires_auth(client):
    from app.config import settings
    object.__setattr__(settings, "demo_mode", False)
    try:
        assert client.get("/api/packs").status_code == 401
    finally:
        object.__setattr__(settings, "demo_mode", True)
    assert client.get("/api/packs/clinic").status_code == 401


def test_packs_list_shape(client):
    resp = client.get("/api/packs", headers=auth(client))
    assert resp.status_code == 200, resp.text
    packs = resp.json()["packs"]
    assert packs
    for pack in packs:
        assert pack["key"] and pack["name"] and pack["version"]
        assert isinstance(pack["departments"], int) and pack["departments"] > 0
    assert "clinic" in {p["key"] for p in packs}


def test_pack_detail_and_unknown_404(client):
    headers = auth(client)
    resp = client.get("/api/packs/clinic", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["key"] == "clinic" and resp.json()["departments"]
    assert client.get("/api/packs/no-such-pack", headers=headers).status_code == 404
