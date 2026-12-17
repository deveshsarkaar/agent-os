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
