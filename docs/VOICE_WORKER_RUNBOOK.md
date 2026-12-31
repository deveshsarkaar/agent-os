# LiveKit voice worker — deploy runbook (M2)

The worker connects named agents to real-time mic conversation:
barge-in (caller can interrupt TTS), a 16 kHz mono audio contract,
and avatar lip-sync events. **Deploy is Twin/owner's job** — this
runbook is the handover. Nothing here was run against a live room
or a real microphone from CI; every "verify" step below is a real
check on the deploy box, not a formality.

## What runs where

| Piece | Where | Code |
|---|---|---|
| Token minting + health endpoint | API container (no SDK) | `app/voice/routes.py` |
| Voice worker | Its own process/container, voice extra installed | `python -m app.voice.worker.entrypoint start` |
| Worker core (audio/barge-in/lip-sync/dispatch/health) | Imported by both; stdlib only | `app/voice/worker/` |
| Speaker selection (named agent vs Nia) | Worker | `app/voice/agent.py` `select_speaker` |

The API must keep booting without the LiveKit SDK: all SDK imports
in the worker are lazy, and `requirements.txt` gains nothing.
Voice dependencies stay in `requirements-voice.txt`.

## Environment variables (names only — values live in the server `.env`)

Required for readiness:

- `LIVEKIT_URL`
- `LIVEKIT_API_KEY`
- `LIVEKIT_API_SECRET`

Provider / behaviour (absence degrades STT/TTS/LLM at call time):

- `DEEPGRAM_API_KEY` — STT plugin
- `GOOGLE_API_KEY` / `GEMINI_API_KEY` — Google LLM/TTS plugins
  (confirm which name the deployed plugin version reads)
- `GEMINI_MODEL` — optional, defaults in code
- `VOICE_API_BASE` — where the worker posts visit/handover records
  (default `http://127.0.0.1:8000`)
- `VOICE_BROKER_NAME` — default Nia broker display name
- `VOICE_WORKER_NAME` — optional; empty accepts every dispatched
  room (current behaviour), set it to pin the worker to
  explicit-dispatch rooms only

Never paste values into chat, tickets or this repo. The health
endpoint reports presence booleans only.

## Start

```bash
pip install -r requirements-voice.txt   # beside the API image, not inside it
python -m app.voice.worker.entrypoint start
# local smoke instead of start:  python -m app.voice.worker.entrypoint dev
```

The older `python -m app.voice.agent dev` still works and selects
the same speaker; the new entrypoint adds dispatch parsing
(room > job > participant metadata), session lifecycle/counters and
the lip-sync data-channel publisher. Run **one** of them per room
pool — two workers accepting the same dispatch will both join.

## Health check

```
GET /api/voice/worker/health              full snapshot (always 200)
GET /api/voice/worker/health?probe=live   liveness  (200 while process is up)
GET /api/voice/worker/health?probe=ready  readiness (503 until config + SDK present)
```

- Liveness never depends on config/network — an unconfigured worker
  must not restart-loop.
- Readiness is per-process: the API container normally reports
  `not_ready` with `livekit.*` in `missing_modules`; that is honest,
  not an outage. Probe readiness against the **worker** process (or
  accept the API snapshot as config-presence only).
- Body contains presence booleans and missing names only — no
  values, safe for an unauthenticated probe.

## Verify on the deploy box (before calling it live)

1. `pip show livekit-agents` — note the version. Confirm
   `AgentSession(allow_interruptions=...)` is accepted by that
   version; the entrypoint falls back without it, but then barge-in
   relies on Silero endpointing only — check the worker log/behaviour
   and say which path is active.
2. Health: `?probe=ready` returns 200 in the worker environment.
3. Test room: open the voice widget with `?agent=<name>`, confirm
   the named agent greets as itself (and confirms its name when the
   selector was a mishearing), then without `agent` confirm Nia.
4. Barge-in with a real mic: interrupt mid-sentence; agent must stop
   and listen. Try a cough/click (must not interrupt) and a noisy
   room; tune `BargeInConfig.threshold_dbfs` (-35 default) if needed.
5. Lip-sync: subscribe to data topic `avatar.lipsync`; events are
   `{v:1, type:"lipsync", seq, t_ms, dur_ms, amplitude, mouth_open,
   viseme}` per 40 ms of TTS audio. Viseme is an energy heuristic,
   not phonemes — judge it on the actual avatar.
6. Measure latency on the box (mic -> first TTS audio, interrupt ->
   TTS stop) before quoting any number. **Latency is unmeasured**
   until this step; no figure in this repo claims otherwise.
7. Book a visit / ask for a human on the call; confirm the record
   lands via `POST /api/voice/visit|handover` as before.

## Scaling

- One worker process handles multiple concurrent rooms; scale by
  running more worker processes/containers against the same LiveKit
  project — dispatch spreads rooms across them. Keep
  `VOICE_WORKER_NAME` identical across replicas of one pool.
- Watch CPU first: Silero VAD + resampling are the hot paths.
  Session counters (`mic_frames`, `barge_ins`, `tts_ms`,
  `lipsync_events`) are in `VoiceSession.summary()` for log lines.
- Token TTL is 15 minutes (`app/voice/livekit.py`); long calls need
  the client to refresh — unchanged by this ticket.

## Rollback

1. Stop the new worker process/container. Rooms stop being answered
   by it immediately; the API and token endpoint are unaffected.
2. To restore the previous behaviour exactly, start the old worker:
   `python -m app.voice.agent dev` (same env vars, same speaker
   selection, no lip-sync/barge-in contract).
3. Code rollback is a plain revert of the M2 commit: it only adds
   `app/voice/worker/`, one health route in `app/voice/routes.py`,
   tests and this doc. No schema, no `requirements.txt` change, no
   `app/main.py` change.

## Known limits (honest list)

- Never run against a live LiveKit room or real mic from CI; echo
  cancellation and room-noise behaviour are deploy-box checks.
- Lip-sync visemes are heuristic classes, not phoneme alignment.
- Worker -> API record posts are still unauthenticated (existing
  known gap, separate ticket).
- Latency unmeasured until step 6 above.
