import uuid

from app.meetings import director as director_mod


def _tenant(client):
    email = "director-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Director Co", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": "Bearer " + resp.json()["token"]}
    name = "Director Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=headers,
                          json={"name": name, "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    headers = {**headers, "X-Tenant-Id": str(created.json()["tenant_id"])}
    return headers


def _base(text, **extra):
    state = {
        "event_id": "e-test", "timezone": "Asia/Kolkata",
        "as_of": "2027-01-01T17:00:00+05:30", "industry": "GharLeads",
        "language": "hi-IN Hinglish", "audience": "internal",
        "host_address": "aap", "facilitator": "anjali",
        "eligible_speakers": ["isha", "amit", "rohan", "anjali"],
        "muted": [], "event": "host_final", "human_speaking": False,
        "meeting_state": "active", "listening_only": False,
        "transcript_final": True, "topic": "today_owner_checks",
        "last_human_text": text, "heard_history": [],
        "peer_turns_remaining": 2, "requested_discussion_remaining": 0,
        "authorised_facts": [], "commitments": [], "allowed_actions": [],
        "last_tool_result": None,
    }
    state.update(extra)
    return state


def _post(client, headers, state):
    resp = client.post("/api/meetings/director", headers=headers, json=state)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"speaker", "intent", "tone", "text"}
    return body


def _off(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)


def test_director_example_uses_target_and_only_authorised_numbers(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    state = _base("अमित, पाँचों owner verify हो गए?", target_agent_id="amit",
                  authorised_facts=[{
                      "source": "demo verification log",
                      "as_of": "2027-01-01T16:59:00+05:30",
                      "scope": "today_owner_checks", "unit": "unique listings",
                      "checked_owner": 2, "awaiting_check": 3, "owner_tag": 5}])
    body = _post(client, h, state)
    assert body["speaker"] == "amit"
    assert body["intent"] == "answer"
    assert body["tone"] in director_mod.VALID_TONES
    assert "2" in body["text"] and "3" in body["text"] and "5" in body["text"]
    assert "demo verification log" in body["text"]


def test_director_stays_silent_when_human_is_speaking_or_transcript_partial(client,
                                                                              monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    for extra in ({"human_speaking": True}, {"transcript_final": False},
                  {"listening_only": True}, {"meeting_state": "ended"}):
        body = _post(client, h, _base("Amit batao", **extra))
        assert body == director_mod.SILENCE
    for event in ("host_partial", "host_hold", "host_stop", "meeting_end"):
        body = _post(client, h, _base("Amit batao", event=event))
        assert body == director_mod.SILENCE


def test_director_obeys_stop_and_chup_commands(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    for command in ("रुको", "दो मिनट, पहले मेरी सुनो", "chup baitho",
                    "shant raho sab", "please stop"):
        body = _post(client, h, _base(command))
        assert body["speaker"] is None and body["intent"] == "silence", command
        assert body["text"] == ""


def test_director_honours_negative_correction_and_possessive_mention(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    body = _post(client, h, _base("Amit nahi, Anjali bolo"))
    assert body["speaker"] == "anjali"
    body = _post(client, h, _base("Rohan ki file Isha, tumne dekhi?"))
    assert body["speaker"] == "isha"


def test_director_muted_target_gets_one_availability_hint(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    body = _post(client, h, _base("Rohan, ye case kya hua?", muted=["rohan"]))
    assert body["speaker"] == "anjali"
    assert body["intent"] == "clarify"
    assert "Rohan" in body["text"] and "muted" in body["text"]


def test_director_peer_budget_zero_forces_silence(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    body = _post(client, h, _base("Aur ek baat, Rohit ka callback pending hai",
                                  event="peer_final", peer_turns_remaining=0))
    assert body == director_mod.SILENCE


def test_director_greets_once_and_audio_check_is_answered(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    body = _post(client, h, _base("namaste team"))
    assert body["speaker"] == "anjali" and body["intent"] == "greet"
    body = _post(client, h, _base("Hello team, aawaz aa rahi hai meri?"))
    assert body["speaker"] == "anjali" and "saaf" in body["text"]


def test_director_routes_by_work_owner(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    assert _post(client, h, _base("kal ke callbacks ka kya hua?"))["speaker"] == "isha"
    assert _post(client, h, _base("Crm me duplicate entries ka farak kyu hai?"))["speaker"] == "anjali"
    assert _post(client, h, _base("Is lead ka budget fit hai ya requirement clear karo"))["speaker"] == "amit"
    assert _post(client, h, _base("failed calls ka retry aur stalled handover dekho"))["speaker"] == "rohan"


def test_director_never_invents_a_number_without_facts(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    body = _post(client, h, _base("Aaj kitne naye leads aaye?"))
    assert body["speaker"] == "anjali"
    assert not any(ch.isdigit() for ch in body["text"])
    assert "verified data" in body["text"]


def test_director_accepts_tenant_roster_ids(client, monkeypatch):
    _off(monkeypatch)
    h = _tenant(client)
    state = _base("Meera, aaj kitne leads hain?", target_agent_id="501",
                  facilitator="501", eligible_speakers=["501"],
                  roster=[{"id": "501", "name": "Meera",
                           "role": "CRM Data Steward",
                           "owns": "reports and duplicates"}],
                  authorised_facts=[{"source": "crm sync", "leads": 7}])
    body = _post(client, h, state)
    assert body["speaker"] == "501"
    assert "7" in body["text"]


def test_director_gemini_result_is_schema_and_grounding_checked(client, monkeypatch):
    h = _tenant(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    state = _base("Amit, paanch owner verify hue?", target_agent_id="amit",
                  authorised_facts=[{"source": "verification log",
                                     "checked_owner": 2, "awaiting_check": 3}])

    def good(api_key, state_in, plan, roster, eligible):
        return {"speaker": "amit", "intent": "answer", "tone": "focused",
                "text": "Do owner verify hue hain, baaki teen ka intezaar hai."}

    monkeypatch.setattr(director_mod, "_gemini_generate", good)
    body = _post(client, h, state)
    assert body == {"speaker": "amit", "intent": "answer", "tone": "focused",
                    "text": "Do owner verify hue hain, baaki teen ka intezaar hai."}

    def hallucinating(api_key, state_in, plan, roster, eligible):
        return {"speaker": "amit", "intent": "answer", "tone": "focused",
                "text": "Sirf 99 owner verify hue hain."}

    monkeypatch.setattr(director_mod, "_gemini_generate", hallucinating)
    body = _post(client, h, state)
    assert "99" not in body["text"]
    assert "2" in body["text"] and "3" in body["text"]

    def wrong_speaker(api_key, state_in, plan, roster, eligible):
        return {"speaker": "rohan", "intent": "answer", "tone": "focused",
                "text": "Do verify hue hain."}

    monkeypatch.setattr(director_mod, "_gemini_generate", wrong_speaker)
    body = _post(client, h, state)
    assert body["speaker"] == "amit"


def test_director_prompt_assets_are_loaded():
    assert "MEETING DIRECTOR" in director_mod.COMBINED_SYSTEM_PROMPT
    assert "SPEAKER" in director_mod.SPEAKER_PROMPT
    assert set(director_mod.DEFAULT_ROSTER) == {"isha", "amit", "rohan", "anjali"}
