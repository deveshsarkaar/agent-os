# Tickets for the Instinct workers

One repository, one branch per ticket, one reviewer. A worker never edits another worker's files.
Every ticket ends with a pull request that links the test that proves it.

| # | Worker | Ticket | Files it owns | Done when |
|---|--------|--------|---------------|-----------|
| 1 | W1 | CI and local checks green | `.github/workflows/`, `Makefile` | ruff and pytest pass on 3.12 |
| 2 | W2 | Tenant isolation tests | `tests/test_tenancy.py` | second tenant gets 404/403 on every tenant route |
| 3 | W3 | Lead workflow implementation | `app/workflows/lead_response.py` | recorded run produces the 5 rows in `docs/PHASE2_PLAN.md` |
| 4 | W4 | Idempotency and retry proof | `tests/test_orchestrator.py` | replay sends once, DLQ after 3 attempts |
| 5 | W5 | Tool permission enforcement | `app/tooling.py`, `tests/test_tools.py` | unpermitted action is refused and audited |
| 6 | W6 | Real estate pack content | `app/packs/real_estate.json` | validates via `load_pack` |
| 7 | W7 | Marketing and healthcare packs | `app/packs/*.json` | both validate, no code change |
| 8 | W8 | UI bootstrap wiring | `web/app.js`, `web/index.html` | no fixture data left in the office view |
| 9 | W9 | Meeting room feature | `web/app.js`, `app/main.py` | room event + stored transcript |
| 10 | W10 | Deploy pipeline | `.github/workflows/deploy.yml`, `deploy/` | green CI deploys, rollback documented |

Rules for every worker: no secrets in code, no new dependency without a reason in the PR body,
no UI redesign, keep existing routes working.
