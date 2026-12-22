"""Name-based voice profiles for Real Estate agents (Ghar Leads)."""
from app.agents import routes as agent_routes
from app.voice.profiles import VOICE_OPTIONS, infer_gender, resolve_voice_profile


def test_known_names_map_to_expected_gender():
    assert infer_gender("Amit") == "male"
    assert infer_gender("Neha") == "female"
    assert infer_gender("Tina") == "female"
    for name, gender in (("Amit", "male"), ("Neha", "female"), ("Tina", "female")):
        chosen, voice = resolve_voice_profile(name, gender, "")
        assert chosen == gender
        assert voice in VOICE_OPTIONS[gender]
        assert resolve_voice_profile(name, "", "not-a-voice") == (chosen, voice)


def _demo_employees(client):
    body = client.get("/api/company/workforce?limit=200").json()
    return {employee["name"]: employee for employee in body["employees"]}


def test_demo_roster_exposes_gendered_voices(client):
    employees = _demo_employees(client)
    for name, gender in (("Amit", "male"), ("Neha", "female"), ("Tina", "female")):
        row = employees[name]
        assert row["gender"] == gender
        assert row["voice"] in VOICE_OPTIONS[gender]
    # female and male pools never bleed into each other
    male_voices = {e["voice"] for e in employees.values() if e["gender"] == "male"}
    female_voices = {e["voice"] for e in employees.values() if e["gender"] == "female"}
    assert male_voices <= set(VOICE_OPTIONS["male"])
    assert female_voices <= set(VOICE_OPTIONS["female"])


def test_voice_profile_get_and_patch_in_demo(client):
    employees = _demo_employees(client)
    amit = next(e for e in employees.values() if e["name"] == "Amit")
    agent_id = int(amit["id"].removeprefix("ag_"))
    profile = client.get("/api/agents/%d/voice-profile" % agent_id)
    assert profile.status_code == 200, profile.text
    body = profile.json()
    assert body["agent_id"] == agent_id
    assert body["name"] == "Amit"
    assert body["gender"] == "male"
    assert body["voice"] == amit["voice"]
    assert body["label"] == "Male voice"
    assert set(body["options"]) == {"male", "female"}
    assert set(body["options"]["male"]) == set(VOICE_OPTIONS["male"])

    # wrong-pool voice and empty edits are rejected before any change
    assert client.patch("/api/agents/%d/voice" % agent_id,
                        json={"gender": "male", "voice": "Kore"}).status_code == 422
    assert client.patch("/api/agents/%d/voice" % agent_id, json={}).status_code == 422
    assert client.patch("/api/agents/%d/voice" % agent_id,
                        json={"gender": "other"}).status_code == 422

    original = {"gender": body["gender"], "voice": body["voice"]}
    try:
        changed = client.patch("/api/agents/%d/voice" % agent_id,
                               json={"gender": "male", "voice": "Charon"})
        assert changed.status_code == 200, changed.text
        assert changed.json()["voice"] == "Charon"
        assert changed.json()["label"] == "Male voice"
        fresh = client.get("/api/agents/%d/voice-profile" % agent_id).json()
        assert fresh["voice"] == "Charon"
    finally:
        client.patch("/api/agents/%d/voice" % agent_id, json=original)


def test_ask_uses_the_agents_own_voice(client, monkeypatch):
    employees = _demo_employees(client)
    neha = next(e for e in employees.values() if e["name"] == "Neha")
    agent_id = int(neha["id"].removeprefix("ag_"))
    seen = {}

    def fake_answer(api_key, ctx, text, language):
        return "Main %s hoon." % ctx["agent"]

    def fake_tts(api_key, text, voice="Kore"):
        seen["voice"] = voice
        return "ZmFrZQ==", "audio/wav"

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_answer", fake_answer)
    monkeypatch.setattr(agent_routes, "gemini_tts", fake_tts)
    response = client.post("/api/agents/%d/ask" % agent_id,
                           json={"text": "Neha, leads batao", "language": "hinglish"})
    assert response.status_code == 200, response.text
    assert seen["voice"] == neha["voice"]
    assert seen["voice"] in VOICE_OPTIONS["female"]
