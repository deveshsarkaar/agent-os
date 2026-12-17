# Phase 2 - from foundation to a working pilot

Order matters. Nothing below starts before the step above it is green.

## Gate 0 - access (owner: user)
1. DNS: one A record `demo.softwarehub.tech` -> VPS IPv4, TTL 600. No other record touched.
2. SSH: add the assistant's public key to the deploy user on that VPS. No password in chat.
3. Keys: `GEMINI_API_KEY` and `JEV_API_KEY` supplied through the secure credential link only.
4. GitHub: Actions enabled (or repo public) so CI stops returning `startup_failure`.

Acceptance: `dig +short demo.softwarehub.tech` returns the VPS IP, `ssh` login works, CI run on
`platform-foundation` shows `success`.

## Step 1 - trust the base (2 days)
- CI green: ruff + pytest on Python 3.12.
- Migrations create every table in `app/models.py`; `/api/ready` fails when the DB is unreachable.
- Auth: register, login, `me`, and tenant isolation proven by a test that a second tenant cannot read
  the first tenant's agents, runs or approvals.
- Audit: every write action produces an `AuditEvent` row in the same transaction.

## Step 2 - one lead, end to end (3-4 days)
Workflow `lead_response` for the `real_estate` pack:
1. `validate` - reject missing phone or consent, no LLM involved.
2. `decide` - Jev `lead.intent`; below threshold or high impact goes to `human_review`.
3. `reply` - Gemini drafts, tool permission checked, WhatsApp send through the connector.
4. `qualify` - budget, timeline, location captured into structured fields.
5. `book` - calendar slot offered, confirmation sent.
6. `notify_human` - approval queue entry for anything the rules mark as a commitment.

Acceptance: a recorded run shows five `TaskRun` rows, one `Approval`, one `AuditEvent` per write, and
a dashboard event for each state change. Replaying the same lead twice must not double-send
(idempotency key proven by test).

## Step 3 - UI on real APIs (4-5 days)
- `/api/bootstrap` feeds departments and agents from the active pack, not from fixtures.
- Agent click opens the real agent record: role, skills, tools from `AgentPermission`, today's counts
  from `TaskRun`.
- Meeting room: a room-level event that moves selected agents into `meeting` status and opens a
  transcript panel; the transcript is stored, not simulated.
- SSE stream drives bubbles, counters and status dots. No number on screen without a backend source.

## Step 4 - three packs and a deploy (1 week)
- `real_estate`, `marketing_agency`, `healthcare` packs loaded from config only.
- Docker deploy to the pilot VPS behind nginx, TLS via Let's Encrypt, one container per service,
  Postgres with daily `pg_dump` to object storage, health checks and restart policy.
- Deploy only from a green CI run; rollback is "redeploy previous image tag".

## Step 5 - pilot (2 weeks)
- One broker, one WhatsApp number, 50 real leads.
- Success measures: first reply under 60 seconds, visit booked rate, zero unauthorised sends,
  every number on the dashboard traceable to an event.

## Explicit non-goals for Phase 2
- No 27 industries, no billing, no self-serve signup, no voice cloning, no generated video.
- No change to existing sites, domains, DNS records or containers other than the pilot subdomain.
