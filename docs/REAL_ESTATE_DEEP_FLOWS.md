# Real-estate deep flows (M4)

Backend package `app/realestate/`, HTTP under `/api/realestate`
(authenticated, tenant-scoped; another tenant's id is a 404).
Money is integer rupees, percentages are integer basis points
(100 bps = 1%), dates are ISO `YYYY-MM-DD`. Reminder and reply
endpoints only **generate queue rows** — nothing is sent from here;
a sender consumes the due queues and marks rows done/ready.

## What already existed (built on, not redone)

- `app/properties/*` — broker inventory CRUD + buyer matching.
- `app/listings.py` — pure listing matcher.
- `app/leads/*` — lead intake + status pipeline. Portal intake links
  its canonical lead to a row here.
- `app/integrations/adapters/_portals.py` + the three portal adapters
  (#135) — webhook token verification and field mapping to a canonical
  lead with a dedupe key. It stored nothing; M4 adds persistence,
  email parsing and merge on top, reusing its normalisers.
- `app/demo/real_estate.py` — demo tenant/roster (untouched).

## Builder / developer inventory (`builder.py`)

- Projects: builder, name, city/locality, RERA id, status
  (launching/under_construction/ready/archived), possession date.
- Units: bulk create (atomic, ≤500, duplicate `unit_code` rejected),
  tower/floor/BHK/carpet/facing, optional asking-price override.
  Status machine: available → blocked/booked/sold/archived;
  booked → sold/available; sold → archived only; archived → available.
- Price sheets are **versioned**: creating one makes a draft (version
  auto-increments); publishing supersedes the previous published
  sheet, so old quotes stay reproducible. A draft never moves live
  quotes, but can be quoted explicitly as a preview.
- Quote: base = unit override, else carpet × rate + floor-rise
  (per sqft per floor above the first) × carpet; plus PLC, clubhouse
  and parking; GST (bps) on the subtotal. Itemised response.
- Inventory summary: counts by status, available carpet, and the
  potential value of available units at the published sheet.

## Channel partners (`partners.py`)

- Onboarding with KYC fields. Only **last-4 fragments** of PAN / ID
  proof / bank account are stored (a full PAN is rejected, not
  truncated); IFSC and GSTIN are format-validated.
- Approval gate: PAN + ID proof + bank + signed agreement. RERA agent
  id is recorded but not gated (state rules vary). States:
  applied → kyc_pending (auto when KYC completes) → approved;
  reject (reason required), suspend, reinstate (KYC re-checked).
- Lead distribution modes: `territory_first` (default;
  `city:locality` match beats `city` match beats everyone,
  round-robin inside the winning pool), `territory_only`,
  `round_robin`, or manual `partner_id`. Only approved partners under
  their `max_active_leads` cap (0 = unlimited) are eligible.
  Round-robin fairness key: fewest held leads, then longest since
  last assignment. Every decision (including reassign, which moves
  the held-lead count) writes a `re_lead_assignments` audit row.
- Commissions: amount from sale value × bps (partner default or
  override), optional TDS bps, net amount. Lifecycle
  accrued → invoiced → due → paid (cancel from any open state);
  overdue is computed from `due_date`. Summary per partner/tenant.
- Commission reminders: generated rows at offsets (default
  7/3/0/−3 days around the due date), idempotent, cancelled
  automatically on pay/cancel. `GET /reminders?due_by=YYYY-MM-DD`
  is the sender's queue.

## Rentals & property management (`rentals.py`)

- Leases (optionally linked to a `properties` row) with a tenant
  verification checklist: id/address/income proof, police
  verification, references, photo — each
  pending/received/verified/rejected/waived. Overall status is
  derived (any rejected → rejected; all verified/waived → verified)
  and **activation is gated on verified**.
- Rent schedule: one invoice per month (≤120), prorated for partial
  first/last months, annual escalation (bps) on each lease
  anniversary, due day clamped into the month and never before the
  covered start. Regeneration is idempotent and never rewrites an
  existing period.
- Refresh moves scheduled → due (within 7 days) → overdue as of a
  date; partial payments track balance and overdue-ness; overpayment
  is rejected; waive is supported. Rent reminders mirror commission
  reminders (default offsets 5/1/0/−3), cancelled on pay/waive.
- Maintenance tickets: category, priority with default SLA hours
  (urgent 4 / high 24 / normal 72 / low 168, overridable), status
  machine with assign-on-assignee, resolve stamps, reopen restarts
  the SLA clock, `sla_breached` / `resolved_late` computed, and a
  breached-only list filter.

## NRI desk (`nri.py`)

- `next_reply_time`: earliest instant inside the contact's local
  reply window (default 09:00–21:00) and outside quiet hours
  (default 21:00–08:00, wraps midnight, can shrink the window).
  Boundaries are built in local time via `zoneinfo`, so DST is
  honoured. Quiet hours covering the whole window is an error.
- Reply queue with optional idempotency key; `due_by` listing and
  `mark-due-ready` flip queued → ready. There is deliberately no
  "sent" state — sending belongs to a channel sender.

## Portal lead intake (`portal_intake.py`)

- Webhook: verified/mapped by the #135 adapters (per-portal token
  from env), then stored. Email: labelled-field parsing
  (`Mobile:`, `Project:`, `Budget:` …) with phone/email fallbacks
  (the portal's own sender address is never taken as the buyer),
  portal auto-detection from sender/subject (`portal=auto`).
- Dedupe/merge, strongest first: same portal + external id; same
  phone + same property; same email + same property. Same contact
  but a **different property is a new enquiry**. If phone and email
  point at two different enquiries for the same property, the
  email-matched one is merged into the phone-matched one and marked
  `merged` (conflict merge).
- On merge: missing fields fill in, budget widens to the union
  range, new messages append with a `[Source]` tag, `times_seen`
  increments, earliest `received_at` is kept, and the linked
  `leads` row's budget/message follow. Every delivery writes a
  `re_portal_intake_events` audit row (created/merged/conflict_merged).

## Schema, tenancy, migration

13 additive `re_*` tables, each with `tenant_id`, registered in
`app.db.RLS_TENANT_TABLES` (Postgres RLS) and imported from
`app.models` so `create_all` / the migration runner always see them.
`app.realestate.common.ensure_schema` reuses the properties package's
idempotent create-or-add-column pattern for pre-existing databases.
`app/main.py` gained exactly two lines (import + include_router).

## Out of scope (deliberate)

- Sending any message (WhatsApp/email/SMS) — queues only.
- A public unauthenticated portal webhook endpoint: tenant routing
  for inbound deliveries needs a product decision (token→tenant
  mapping); the authenticated route resolves the tenant from the
  user. No live portal calls are made anywhere.
- Payments/payouts, agreement e-signing, police-verification vendor
  integration, and any `web/**` UI (#142 already shipped the suite).
