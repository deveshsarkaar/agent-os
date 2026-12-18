import uuid

from contextlib import contextmanager

from app.config import settings


@contextmanager
def demo_mode(value):
    old = settings.demo_mode
    object.__setattr__(settings, "demo_mode", value)
    try:
        yield
    finally:
        object.__setattr__(settings, "demo_mode", old)


def auth(client):
    email = "demo-read-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Demo Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def test_demo_reads_without_token_when_demo_on(client):
  with demo_mode(True):
        leads = client.get("/api/leads")
        assert leads.status_code == 200, leads.text
        assert "leads" in leads.json()

        packs = client.get("/api/packs")
        assert packs.status_code == 200, packs.text
        keys = [row["key"] for row in packs.json()["packs"]]
        assert len(keys) > 1  # industry dropdown gets more than Real Estate

        me = client.get("/api/tenants/me")
        assert me.status_code == 200, me.text
        assert me.json()["slug"] == settings.demo_tenant_slug


def test_demo_reads_401_when_demo_off(client):
    with demo_mode(False):
        assert client.get("/api/leads").status_code == 401
        assert client.get("/api/packs").status_code == 401
        assert client.get("/api/tenants/me").status_code == 401
    # writes stay authenticated either way
    assert client.patch("/api/tenants/me/pack",
                        json={"pack_key": "clinic"}).status_code == 401


def test_demo_reads_still_work_with_token(client):
    h = auth(client)
    with demo_mode(False):
        assert client.get("/api/packs", headers=h).status_code == 200
        assert client.get("/api/leads", headers=h).status_code == 200
        assert client.get("/api/tenants/me", headers=h).status_code == 200


def _meeting(client):
    h = auth(client)
    name = "Answer Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=h,
                          json={"name": name, "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    h = {**h, "X-Tenant-Id": str(created.json()["tenant_id"])}
    started = client.post("/api/meetings", headers=h, json={"topic": "Review"})
    assert started.status_code == 200, started.text
    return h, started.json()["id"], started.json()["agents"][0]["id"]


def _ask(client, h, meeting_id, agent_id, question):
    resp = client.post("/api/meetings/%d/ask" % meeting_id, headers=h,
                       json={"agent_id": agent_id, "question": question})
    assert resp.status_code == 200, resp.text
    return resp.json()["answer"]


def test_ask_role_question_gets_role_and_skills(client):
    h, meeting_id, agent_id = _meeting(client)
    answer = _ask(client, h, meeting_id, agent_id, "Tumhara kaam kya hai?")
    assert "kaam" in answer.lower()
    assert "leads," not in answer  # numbers nahi ghusaye
    client.post("/api/meetings/%d/end" % meeting_id, headers=h)


def test_ask_numbers_question_gets_counts(client):
    h, meeting_id, agent_id = _meeting(client)
    answer = _ask(client, h, meeting_id, agent_id, "Aaj ke leads batao")
    assert "leads" in answer
    assert "data nahi hai" in answer or "asli numbers" in answer
    client.post("/api/meetings/%d/end" % meeting_id, headers=h)


def test_ask_both_question_gets_both(client):
    h, meeting_id, agent_id = _meeting(client)
    answer = _ask(client, h, meeting_id, agent_id,
                  "Tumhara kaam kya hai aur aaj kitne leads aaye?")
    assert "kaam" in answer.lower()
    assert "leads" in answer
    client.post("/api/meetings/%d/end" % meeting_id, headers=h)
