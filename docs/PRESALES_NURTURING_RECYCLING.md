# Presales nurturing, cold outreach, lead recycling (P2 items 3+5+6)

Backend for three presales motions. Everything is **queued and
approval-gated**: this module never sends a WhatsApp/email, never
places a call, and never contacts a customer. Approving a queue item
only flips its approval marker; actual delivery stays with the
existing consent/approval + channel-adapter path.

Code: `app/presales_nurturing/` (`planner.py` pure planning,
`service.py` tenant-scoped queue, `routes.py` API under
`/api/presales`). Queued touches reuse the existing `follow_up_tasks`
table, so there is no new tenant table, no RLS-registry change
(`app/db.py`), and no Postgres-cutover count change. The presales
payload (kind, template key, fresh reason, approval state) is stored
as JSON in the task note.

## Item 3 — 90-day follow-up / nurturing

`plan_nurturing(lead, start_at)` / `POST /api/presales/nurturing/enqueue`

A 13-touch cadence over 90 days across **call, WhatsApp and email**
(days 1, 2, 4, 7, 10, 14, 21, 30, 40, 50, 60, 75, 90). Every touch
carries `day`, `channel`, `template_key`, the fresh `reason` it
exists, `goal="visit_booked"`, `approval_status="pending"` and
`send_mode="queued_only"`. `GET /api/presales/cadence` returns the
template. Enqueueing is idempotent per lead + enrolment date + step.

Stop conditions — checked at plan time and again when a queued item
is approved: **visit booked, opt-out, lost** (and won). A stopped lead
queues nothing and returns `status="stopped"` with the stop reason
(the honest empty state); `apply_stop_event` cancels pending touches
when a stop event lands mid-cadence. This extends, and does not
replace, the short 10-day sequence in `app/followups.py` and the
due-follow-up scheduler in `app/followup/service.py`.

## Item 5 — cold-lead outreach

`build_cold_campaign(...)` / `POST /api/presales/cold-outreach/enqueue`

An old database is re-contacted only with a **fresh reason to talk**:
the caller must name a hook (`new_launch`, `price_drop`,
`new_inventory_match`, `ready_to_move`, `payment_plan`,
`site_visit_weekend`, `area_price_update`) and supply the concrete
reason text. There is deliberately no "just checking in" hook. A lead
qualifies only if untouched for at least `cold_after_days` (default
90), not opted out, not visit-booked/won/lost (lost leads belong to
recycling), and reachable on the chosen channel. Duplicates by
phone/email are queued once; every skipped lead is reported with a
reason (`duplicate`, `not_cold_yet`, `stopped:<reason>`,
`unreachable_on_<channel>`, `over_limit`).

## Item 6 — lead recycling

`build_recycling_pool(...)` / `POST /api/presales/recycling/enqueue`

Lost / no-response leads are matched against a named new launch using
only recorded preferences (locality 40, BHK 25, budget-in-range 25,
property type 10; default threshold 40). A lead contacted or recycled
inside `cooldown_days` (default 45) is skipped (`in_cooldown`), and
dedupe is by phone/email. Opted-out, visit-booked and won leads never
enter the pool. Queueing a recycled lead **does not change its
pipeline status** — `lost` is terminal in `app/leads/status.py`, so a
human must explicitly reopen it before any approved touch is acted on.

`Lead` has no locality/BHK/opt-out/last-contact columns, so recorded
preferences are passed per lead (`preferences` in the API) from
CRM/import data the caller already holds; identity fields always come
from the tenant-scoped lead row and cannot be overridden.

## Queue API

- `GET /api/presales/queue?kind=nurture|cold_outreach|recycling&approval_status=pending`
  — tenant-scoped; an empty queue returns `empty_reason="queue_empty"`.
- `POST /api/presales/queue/{id}/decide` with `{"decision": "approve"|"reject"}`
  — approve re-checks stop conditions (a lead who booked/opted out/was
  lost after queueing is cancelled instead, with the stop reason);
  reject cancels the item. Approval is a marker only, never a send.

## Graph pattern / dependencies

LangGraph is not a declared dependency (`requirements.txt` carries
`google-genai` only — Gemini, no OpenAI), so nothing here imports it
or any LLM, and no API key is read. `NurtureGraph` mirrors the
graph-interface pattern of PR #174 (`add_node` / `add_edge` /
`set_entry_point` / `compile` / `invoke`); `build_presales_graph()`
runs `assess_stop -> plan_cadence -> queue_preview`.

Known overlaps/dependencies: PR #168 (M4 real-estate) and PR #180
(presales web UI, web-only) touch adjacent surface — this PR is the
backend queue those screens can read; PR #173 touches
`app/followups.py` terminal stages, which this module's stop rules
already agree with. No `app/integrations/**`, `web/**` or
`web-next/**` files are touched.
