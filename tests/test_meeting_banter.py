import uuid
from contextlib import contextmanager

from app.config import settings
from app.meetings import banter as banter_mod


@contextmanager
def demo_mode(value):
    old = settings.demo_mode
    object.__setattr__(settings, "demo_mode", value)
    try:
        yield
    finally:
        object.__setattr__(settings, "demo_mode", old)


def _tenant_with_roster(client):
    email = "banter-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Banter Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    h = {"Authorization": "Bearer " + resp.json()["token"]}
    name = "Banter Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=h,
                          json={"name": name, "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    h = {**h, "X-Tenant-Id": str(created.json()["tenant_id"])}
    me = client.get("/api/tenants/me", headers=h)
    assert me.status_code == 200, me.text
    return h, me.json()["agents"]


def test_banter_fallback_uses_only_tenant_roster(client, monkeypatch):
    h, agents = _tenant_with_roster(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    resp = client.get("/api/meetings/banter?seed=morning", headers=h)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "fallback"
    assert 6 <= len(body["turns"]) <= 10
    assert len(body["turns"]) == 8
    ids = {a["id"] for a in agents}
    assert {t["agent_id"] for t in body["turns"]} <= ids
    assert len({t["agent_id"] for t in body["turns"]}) >= 4
    for turn in body["turns"]:
        assert set(turn) == {"agent_id", "name", "department", "role",
                             "text", "mood", "interrupt"}
        assert turn["text"] and not any(ch.isdigit() for ch in turn["text"])
        assert isinstance(turn["interrupt"], bool)
    assert any(turn["interrupt"] for turn in body["turns"])
    assert any(turn["mood"] == "peacemaker" for turn in body["turns"])


def test_banter_post_accepts_seed_and_rotates_deterministically(client,
                                                                monkeypatch):
    h, _agents = _tenant_with_roster(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    one = client.post("/api/meetings/banter", headers=h,
                      json={"seed": ""}).json()
    again = client.post("/api/meetings/banter", headers=h,
                        json={"seed": ""}).json()
    assert one["turns"] == again["turns"]
    two = client.post("/api/meetings/banter", headers=h,
                      json={"seed": "a"}).json()
    assert [t["agent_id"] for t in one["turns"]] != [
        t["agent_id"] for t in two["turns"]]


def test_banter_gemini_turns_are_validated_against_roster(client, monkeypatch):
    h, agents = _tenant_with_roster(client)

    def fake_generate(api_key, roster, seed):
        ids = [r["agent_id"] for r in roster[:4]]
        order = [0, 1, 0, 2, 3, 1, 2, 0]
        texts = ["Kaam theek chal raha hai", "Arre apna desk dekh pehle",
                 "Tu bas bolne mein hero hai", "Arey bas karo dono yaar",
                 "Mera update bilkul clear hai", "Peacemaker mat ban jaa",
                 "Chup, credit mujhe milega", "Chalo agla status do"]
        return [{"agent_id": ids[index], "text": texts[index],
                 "mood": "teasing", "interrupt": index in (2, 5)}
                for index in order]

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(banter_mod, "_gemini_generate", fake_generate)
    resp = client.get("/api/meetings/banter?seed=gemini", headers=h)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "gemini"
    assert len(body["turns"]) == 8
    roster_names = {a["name"] for a in agents}
    assert all(t["name"] in roster_names for t in body["turns"])
    assert [t["interrupt"] for t in body["turns"]] == [
        False, False, False, True, False, False, True, False]


def test_banter_gemini_failure_falls_back(client, monkeypatch):
    h, _agents = _tenant_with_roster(client)

    def broken(api_key, roster, seed):
        raise RuntimeError("model down")

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(banter_mod, "_gemini_generate", broken)
    body = client.get("/api/meetings/banter", headers=h).json()
    assert body["source"] == "fallback"
    assert len(body["turns"]) == 8


def test_banter_demo_without_token_and_auth_required_when_not_demo(client):
    with demo_mode(True):
        resp = client.get("/api/meetings/banter")
        assert resp.status_code == 200, resp.text
        assert resp.json()["roster_size"] >= 4
    with demo_mode(False):
        resp = client.get("/api/meetings/banter")
        assert resp.status_code == 401, resp.text


def test_banter_indian_bank_is_large_and_changes_between_seeds(client, monkeypatch):
    h, agents = _tenant_with_roster(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    one = client.get("/api/meetings/banter?seed=office-one", headers=h).json()
    two = client.get("/api/meetings/banter?seed=office-two", headers=h).json()
    assert one["source"] == "fallback"
    variety = one["variety"]
    assert variety["templates"] >= 900
    assert variety["possible_lines"] >= 3000
    assert len(one["boss_lines"]) >= 10
    assert any("boss" in line.lower() or "Boss" in line for line in one["boss_lines"])
    assert [t["text"] for t in one["turns"]] != [t["text"] for t in two["turns"]]
    names = {a["name"].split()[0] for a in agents}
    for turn in one["turns"] + two["turns"]:
        assert "{" not in turn["text"] and "}" not in turn["text"]
        for nm in names:
            pass
        assert not any(ch.isdigit() for ch in turn["text"])
