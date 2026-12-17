# Week 1 assignments — who builds what

Rules for everyone: one ticket, one branch off `platform-foundation`, one PR, scoped files only, `pytest -q`
green, merge by the platform owner only. Rebase after every merge. Never touch `app/main.py`, `app/orchestrator.py`,
`app/config.py`, `web/` or another worker's files. Read `docs/ENGINEERING_STANDARD.md`, `docs/PACK_SPEC.md` and
`docs/TICKET_TEMPLATE.md` before starting.

| # | Worker | Branch | Scope |
|---|---|---|---|
| T1 | Muse | `feat/tenancy-rls` | tenant isolation end to end |
| T2 | Instinct lead | `feat/orchestrator-hardening` | durable queue, retries, DLQ |
| T3 | Instinct 1 | `feat/pack-clinic` | clinic industry pack |
| T4 | Instinct 2 | `feat/pack-coaching` | coaching industry pack |
| T5 | Instinct 3 | `feat/pack-car-dealer` | car dealer pack |
| T6 | Instinct 4 | `feat/connector-whatsapp` | WhatsApp Cloud API transport |
| T7 | Instinct 5 | `feat/leads-intake` | public lead intake API |
| T8 | Instinct 6 | `feat/voice-token` | voice token + meeting hardening |

## T1 — Muse: tenant isolation (highest risk, one strong coder)

Files: `app/security.py`, `app/db.py`, `app/models.py`, `tests/test_tenancy.py`.
Keep every existing public function name. Add a request-scoped tenant, make every query filter on it, add a test
that two tenants cannot read each other's runs, tasks or agents. Do not change route signatures.

## T2 — Instinct lead: orchestrator hardening

Files: `app/orchestrator.py`, `tests/test_orchestrator.py`.
Guarantee: a task is claimed once, a lease expires and is retried at most `MAX_ATTEMPTS`, the last failure lands in
the DLQ with the error code, and replaying the same idempotency key never creates a second run. Tests for each.

## T3, T4, T5 — one pack each

Files: `app/packs/<key>.json` and `tests/test_pack_<key>.py` only. Follow `docs/PACK_SPEC.md`. Roles must be real
agent jobs for that industry, KPIs must be computable from stored rows, compliance must escalate legal, payment,
refund, fraud, police keywords.

## T6 — Instinct 4: WhatsApp transport

Files: `app/connectors/whatsapp.py`, `tests/test_connectors_whatsapp.py`.
Implement the existing `Transport` protocol, cap text at 4000 chars, raise `ChannelError` on provider failure, and
return an idempotent message id. No network calls in tests; use a fake client.

## T7 — Instinct 5: lead intake

Files: `app/leads/__init__.py`, `app/leads/routes.py`, `tests/test_leads_intake.py`.
Expose `POST /api/leads` that validates a lead, stores it with the tenant, and enqueues the `lead_response`
workflow with an idempotency key derived from phone + source + day. Duplicate posts must not create two runs.

## T8 — Instinct 6: voice token

Files: `app/voice/routes.py`, `app/voice/agent.py`, `tests/test_voice_token.py`.
Token endpoint returns 503 when LiveKit is unconfigured and a 15-minute token when it is. Agent may inform,
qualify and book; it must refuse to quote price, discount or approval. Tests cover both branches.

## Merge order

T2 → T1 → T7 → T6 → T8 → T3 → T4 → T5. Packs last because they depend on the step registry being stable.
