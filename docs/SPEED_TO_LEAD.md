# Speed-to-lead chain (2B)

Portal/webhook lead → enrichment → score → routing → WhatsApp agent
queue + voice call queue → attempt log → WhatsApp fallback →
follow-up → site visit → calendar hold → reminders → CRM write-back
→ sales dashboard view-model.

Queue/interface only: every outbound item is approval-gated
(`pending_approval`, `send_mode="queued_only"`) and nothing is sent,
called or emailed from this package. Approving an item only marks it
ready. The Vapi/Exotel voice adapters and the WhatsApp sender are
Instinct's scope — `service.VoiceCallAdapter` is the interface they
plug into, and adapter status honestly reads `not_connected` (same
for CRM and calendar) until they land.

Reuse, not duplication: portal dedupe/merge and partner distribution
(#191), follow-up tasks, site visits, lead status pipeline, and the
nurturing graph interface (#182). New tenant tables `stl_leads` and
`stl_queue_items` are RLS-registered (`app/db.py` `RLS_TENANT_TABLES`,
which `app/migrations/postgres_rls.py` consumes). Idempotent:
re-delivery returns the existing chain (`times_seen` bumps, nothing
queued twice); every queue item carries a tenant-scoped dedupe key.

Scoring is deterministic and explainable (`score_reasons`); band
hot/warm/cold sets the first-attempt SLA (5/15/60 min). Optional
injected Gemini enricher / Jev scorer hooks exist for the caller —
no key is read here, and Jev's contribution is capped at +10.
Attempts: only an approved call/WhatsApp item can record an outcome;
`no_answer`/`busy` queues a WhatsApp fallback, a retry call (max 3)
and a follow-up task; `opted_out` cancels pending items and closes
the chain. Site-visit booking queues a calendar hold, two reminders
(1 day / 2 hours before) and a CRM write-back, all pending approval.

API (authenticated, tenant-scoped): `POST /api/speed-to-lead/intake`,
`GET /api/speed-to-lead/dashboard`, `GET /api/speed-to-lead/{id}`,
`POST /api/speed-to-lead/queue/{item}/decide`,
`POST /api/speed-to-lead/queue/{item}/attempt`,
`POST /api/speed-to-lead/{id}/visit`. Dashboard rates are `null`
with `empty_reason` when nothing has been attempted yet.

Deviation note: LangGraph is not a declared dependency
(`requirements.txt` carries `google-genai` only) and there is no
`app/packs/engine.py` on this base, so the chain uses
`presales_nurturing.planner.NurtureGraph`
(add_node/add_edge/set_entry_point/compile/invoke, #182). No heavy
dependency added.
