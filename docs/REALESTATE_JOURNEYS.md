# Real-estate journeys (2A)

One explicit state machine per persona over the rows that already
exist (M4 #191, lead pipeline, site visits). No new table, no
duplicated flow, nothing sent to any customer.

| Journey | Stored entity | States |
|---|---|---|
| buyer | `leads` | new → contacted → qualified → visit_booked → negotiation → won / lost |
| seller | `properties` + `site_visits` | listed → visit_scheduled → sold / archived |
| landlord | `re_leases` | draft → active → notice → ended / terminated |
| tenant | `re_leases` verification + status | not_started → in_progress → verified / rejected → residing → notice → ended / terminated |
| builder | `re_projects` (+ units, price sheets as facts) | launching → under_construction → ready → archived |
| channel_partner | `re_channel_partners` (+ commissions as facts) | applied → kyc_pending → approved / rejected / suspended |
| nri | `re_scheduled_replies` | queued → ready → cancelled |

No dead ends: every state lists next actions and allowed transitions,
or is an explicit terminal with `terminal_reason` (e.g. `won` →
`deal_closed_won`; a rejected partner still has the `reapply_with_kyc`
next action). `journeys.validate_no_dead_ends()` proves this over the
registry; transitions mirror the owning services (`leads.status`,
`visits.service`, `rentals.LEASE_TRANSITIONS`, `builder`,
`partners`, `nri`).

API (authenticated, tenant-scoped):

- `GET /api/realestate/journeys` — catalog + `dead_ends` (must be `[]`)
- `GET /api/realestate/journeys/kpis` — per-journey KPIs from stored
  rows; a rate with a zero denominator is `null` with `empty_reason`,
  never a fabricated percentage
- `GET /api/realestate/journeys/{kind}/{entity_id}` — current state,
  next actions, transitions, and real facts (visit counts, units by
  status, overdue invoices, …). Another tenant's id is a 404.

Deviation note: LangGraph is not a declared dependency
(`requirements.txt` carries `google-genai` only), and no
`app/packs/engine.py` exists on this base, so journeys are a plain
registry + read model — no new dependency. The graph-interface
pattern already in the tree is `presales_nurturing.planner.NurtureGraph`
(#182); the speed-to-lead chain (2B) builds on that interface.
