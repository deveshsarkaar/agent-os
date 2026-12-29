# Voice channel with LiveKit

## What the plan gives us
- LiveKit **Scale** free for twelve months: rooms, SIP, recordings, and no per-minute room cost.
- **10,000 USD** LiveKit credits for the paid edges (egress, SIP minutes, transcoding).
- **1,000 USD each** from Deepgram, Fish Audio, AssemblyAI, Gradium, Rime, Inworld, Gamma.
  That covers speech-to-text and text-to-speech for a long pilot.

## What it unlocks for Ghar Leads
1. **Website voice agent.** A caller taps "Talk to Nia", gets a Hinglish conversation, and the
   visit lands in the same database the dashboard reads.
2. **Real phone number.** LiveKit SIP plus a number from a carrier (Exotel, Plivo or Twilio in
   India). Incoming calls ring the agent, not a person.
3. **Recordings and transcripts.** Every call is stored, so the owner hears what was asked and
   where the call stalled. This is also the training data for better scripts.
4. **One account, two products.** Ghar Leads and Gyanam share the same project and credits.

## Code in this repo
- `app/voice/routes.py`: `POST /api/voice/token` issues a 15-minute join token. It refuses with 503
  when the LiveKit keys are absent, so the rest of the app keeps working.
- `app/voice/agent.py`: the worker. Deepgram `nova-3` multi-language STT, Gemini `gemini-2.5-flash`
  for reasoning, Google Hindi TTS, Silero VAD. Two tools only: `book_site_visit` and `hand_over`.
  The agent cannot promise prices or approvals, by instruction.
- `requirements-voice.txt`: installs beside the API image, not inside the web container.

## Run it
```bash
pip install -r requirements-voice.txt
export LIVEKIT_URL=wss://<project>.livekit.cloud
export LIVEKIT_API_KEY=...        # via the secure form, never in chat
export LIVEKIT_API_SECRET=...
python -m app.voice.agent dev
```

## Rules
- The agent never states a price, a discount or an approval. It books and hands over.
- Every call writes a record through the API, so the dashboard cannot show a call that did not happen.
- Recordings need the caller to be told. The greeting includes that line before the first question.
- Numbers stay with the client. We never move or reuse a client's existing number.

## Order of work
1. Token endpoint live, browser widget talking to the agent in a test room.
2. Visit booking writes to `workflow_runs`, visible on the dashboard.
3. SIP trunk and one Indian number for the pilot broker.
4. Recordings to storage, transcript summary on the call record.

## Named agents (MUSE-VOICE-02)

- `GET /api/voice/token?agent=<id|name>`: optional selector (id, full
  name, or first name; case-insensitive) resolved inside the demo
  tenant only. Unknown or ambiguous (shared first name) -> 404, blank
  -> 422, missing LiveKit keys -> 503 (checked first, as before).
  Without `agent`, behaviour is unchanged: Nia answers.
- Common names + pronunciation tolerance (M-PROD-14): the real_estate
  roster uses common Indian names (Neha, Amit, Mohit, Priya, Sana,
  Pooja, Ram, Riya, Ravi, Raj, Isha, Rohan, Kavya, Rahul, Meera,
  Arjun, Anjali, Nitin, Nisha, Suresh, Divya, Karan, Tina, Manoj,
  Rekha, Deepak, Shilpa, Sunil, Ritu, Ajay); already-seeded tenants
  are renamed in place (ids preserved, no duplicates) on demo seed /
  onboarding activation. After exact matching, slight STT
  mishearings resolve only on a clear best match (Leha -> Neha,
  Puja -> Pooja, Kabya -> Kavya); ambiguous/unknown still 404. A
  fuzzy hit adds `agent.corrected_from` + `agent.confirmation`
  ("Aapne Leha kaha, main Neha hoon") and the worker confirms the
  correct name out loud in its greeting.
- The response adds `agent {id, name, role, department, gender,
  voice}` (same profile as `GET /api/agents/{id}/voice-profile`), and
  the token carries `{agent_id, agent_name}` JSON in the LiveKit room
  configuration metadata (plus participant metadata as fallback).
- The worker reads room metadata in its entrypoint. With an agent it
  builds instructions from that agent's real name, role, department,
  tenant pack and the same context helper as
  `POST /api/agents/{id}/ask` (real counts only; unknown stays `-`,
  never invented). Malformed/missing metadata keeps the Nia broker.
  If the metadata agent cannot be loaded from the DB, it still answers
  under its metadata name with unknown role/counts — never silently as
  Nia or another agent.
- Voice mapping (`app/voice/named.py`): Gemini profile voices
  (male Puck/Charon/Fenrir/Orus, female Kore/Aoede/Leda/Zephyr) map to
  Google Cloud TTS Chirp3-HD names `hi-IN-Chirp3-HD-<voice>` for the
  LiveKit google plugin, so the gender pools carry over unchanged.
  Verify `voice_name` support against the deployed plugin version.
- `book_site_visit` and `hand_over` post `agent_id` with their records
  (null in Nia mode) so the dashboard knows which agent spoke.
- The agent never states a price, discount or approval and escalates
  to a human when asked. Live 503 on the VPS is a deploy/env issue
  (Twin), not this code path.

## Tool records (MUSE-VOICE-03)

- `POST /api/voice/visit {project, when, name, phone, agent_id?,
  lead_id?, idempotency_key?}` and `POST /api/voice/handover
  {reason, agent_id?, lead_id?, idempotency_key?}` now exist; the
  worker tools were posting to endpoints that stored nothing. Both
  answer 201 `{id, type, status, agent_id, lead_id, duplicate}`
  (handover also `approval_id`). Missing/blank required fields ->
  422; extra worker fields are kept in the record payload, never
  rejected. The worker posts `lead_id` when room metadata carries
  one, plus a stable per-call `idempotency_key`.
- Duplicate booking is idempotent (M-PROD-01): an explicit
  `idempotency_key` always dedupes; without one, a visit with a
  phone dedupes on tenant + phone digits + normalized project +
  when. A duplicate returns the existing record id with
  `duplicate: true` and writes no second row (handover also returns
  the existing `approval_id`). Handovers dedupe only on an explicit
  key — the same reason on a later call is a legitimate new
  handover. A visit with neither key nor phone stores fresh.
- A visit is a `workflow_runs` row (`voice_site_visit`, status
  `queued`, payload with project/when/name/phone,
  `confirmation_pending: true`) — the human team confirms after the
  call. It is not a `site_visits` row: that needs a lead id, property
  id and parsed slot, which a caller does not give; inventing those
  rows would fake inventory.
- A handover is a `workflow_runs` row (`voice_handover`, status
  `waiting`) plus a pending `approvals` row (`step: voice_handover`)
  so a human picks it up from the approval queue. It asks a human to
  take over; it promises the caller no price, discount or approval.
- `agent_id`/`lead_id` have no column on these models, so the
  validated ids and names are stored structured in the run payload
  JSON. Only a demo-tenant agent/lead is attached; unknown or
  other-tenant ids are ignored (stored null) — no crash, no
  cross-tenant leak. Records are demo-tenant scoped like the token
  endpoint and store even though demo reads are read-only: the
  record is the call outcome. Known gap: no auth on these POSTs yet
  (the worker `post()` is unauthenticated; worker auth is a separate
  ticket), and the visit time stays spoken text until a human
  confirms — no `site_visits` row until lead/property/slot exist.
