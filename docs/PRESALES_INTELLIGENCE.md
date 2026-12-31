# Presales intelligence (P3 items 4 + 7)

Backend for the presales command centre (frontend: PR #180, which
shows honest "Backend pending" panels for score/grade/location/
intent/next-best-action until this lands).

## Item 4 — Lead enrichment

`POST /api/presales/leads/{id}/enrich` extracts **budget**
(min/max, integer rupees), **location/city**, **intent**
(buy/rent/sell/invest/unknown), plus bhk, timeline and language,
from the lead's own message. `POST /api/presales/enrich-all`
enriches every not-yet-enriched lead of the tenant, so every lead
carries these fields. `GET /api/presales/leads/{id}` returns the
honest empty state (`enriched: false`, `score: null`) before that.

Extraction is deterministic by default (regex/keyword parser, no
network). With `{"use_gemini": true}` and `GEMINI_API_KEY` set, the
Gemini extractor runs first and falls back to the deterministic
parser on any failure; the row records `extraction_source`
(`gemini`/`deterministic`). Gemini only — no OpenAI. Fields the lead
did not state stay empty; nothing is invented.

## Item 7 — Scoring, routing, reminders

- **Scoring** is explainable: `score` 0–100, `grade`
  hot/warm/cold, `reasons` = one `{signal, points, reason}` per
  signal (budget, location, intent, timeline, configuration,
  contact, stage), and a `next_best_action`. An optional Jev score
  (`jev_score` in the enrich request) is blended as one labelled
  signal capped at 20 points; it is never required.
- **Routing**: presales agents are tenant-scoped rows
  (`POST/GET /api/presales/agents`) with languages, locations,
  budget band and capacity. Routing scores language match,
  location match and budget-band fit, breaks ties by current load,
  never exceeds capacity, and leaves the lead honestly unassigned
  (with the reason) when nobody fits. `routing_reasons` explains
  the decision.
- **Site-visit reminders**: `POST /api/presales/visits/{id}/reminders`
  queues reminders (default 24h and 2h before, idempotent per
  offset/channel, past offsets skipped) as `pending_approval`.
  `POST /api/presales/reminders/{id}/approve|cancel` decides them;
  approval only marks `approved_queued`. **Nothing is dispatched**
  by this package — every response carries `dispatched: false`
  until a future sender exists.

## Pipeline / LangGraph deviation

Enrich → score → route runs through `app/presales/graph.py`, a
graph-interface (`add_node`/`add_edge`/`set_entry_point`/`compile`/
`invoke`) mirroring PR #174. LangGraph is not a declared dependency
(absent from `requirements.txt`), so none was added; the graph class
is the single seam to swap if it is adopted.

## Tables / tenancy

`lead_enrichments`, `presales_agents`, `visit_reminders` — all
tenant-scoped, registered in `RLS_TENANT_TABLES` and in the
postgres RLS model registration. Note: table counts in
`tests/test_postgres_cutover.py` are pre-existing base failures
fixed in PR #167; this PR adds three tenant tables, so #167's
live-schema counting (not hard-coded numbers) is the dependency.
