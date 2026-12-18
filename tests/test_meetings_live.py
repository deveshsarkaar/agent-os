import uuid


def auth(client):
    email = "meetings-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Meet Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def tenant_headers(client, headers):
    name = "Meet Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=headers,
                          json={"name": name, "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    return {**headers, "X-Tenant-Id": str(created.json()["tenant_id"]),
            "X-Tenant-Slug": created.json()["slug"]}


def test_live_404_then_live_meeting_then_end_clears(client):
    h = tenant_headers(client, auth(client))
    assert client.get("/api/meetings/live", headers=h).status_code == 404

    started = client.post("/api/meetings", headers=h,
                          json={"topic": "Daily review"})
    assert started.status_code == 200, started.text
    meeting_id = started.json()["id"]
    assert started.json()["agents"]

    live = client.get("/api/meetings/live", headers=h)
    assert live.status_code == 200, live.text
    assert live.json()["id"] == meeting_id
    assert live.json()["topic"] == "Daily review"
    assert live.json()["agents"]

    ended = client.post("/api/meetings/%d/end" % meeting_id, headers=h)
    assert ended.status_code == 200 and ended.json()["status"] == "ended"
    assert client.get("/api/meetings/live", headers=h).status_code == 404

    again = client.post("/api/meetings", headers=h, json={"topic": "Next"})
    assert again.status_code == 200, again.text
    client.post("/api/meetings/%d/end" % again.json()["id"], headers=h)


def test_live_is_tenant_scoped(client):
    h1 = tenant_headers(client, auth(client))
    h2 = tenant_headers(client, auth(client))
    started = client.post("/api/meetings", headers=h1, json={"topic": "Secret"})
    assert started.status_code == 200, started.text
    assert client.get("/api/meetings/live", headers=h2).status_code == 404
    assert client.get("/api/meetings/live", headers=h1).status_code == 200
    client.post("/api/meetings/%d/end" % started.json()["id"], headers=h1)


def test_ask_honest_no_data_then_real_counts(client):
    h = tenant_headers(client, auth(client))
    started = client.post("/api/meetings", headers=h, json={"topic": "Review"})
    assert started.status_code == 200, started.text
    meeting_id = started.json()["id"]
    agent_id = started.json()["agents"][0]["id"]

    resp = client.post("/api/meetings/%d/ask" % meeting_id, headers=h, json={
        "agent_id": agent_id, "question": "Aaj ka haal batao"})
    assert resp.status_code == 200, resp.text
    answer = resp.json()["answer"]
    assert "Completed meeting" not in answer
    assert "data nahi hai" in answer
    assert "0 leads" in answer

    lead = client.post("/api/leads", json={
        "tenant": h["X-Tenant-Slug"], "name": "Asha", "phone": "9876543210",
        "source": "manual"})
    assert lead.status_code == 200, lead.text
    resp2 = client.post("/api/meetings/%d/ask" % meeting_id, headers=h,
                        json={"agent_id": agent_id, "question": "Ab batao"})
    assert "1 leads" in resp2.json()["answer"]
    assert "Completed meeting" not in resp2.json()["answer"]
    client.post("/api/meetings/%d/end" % meeting_id, headers=h)
