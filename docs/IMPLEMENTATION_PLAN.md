# IMPLEMENTATION PLAN

Baseline: PRD, TRD, System Architecture, Agent/Tool Integration Spec, DevOps Runbook, 27-Industry Blueprint, MCP Readiness Appendix, Master Engineering Prompt.

## Milestones

| M | Scope | Deliverable | Target |
|---|---|---|---|
| M0 | Audit, UI inventory, ADRs, roadmap | docs + PROJECT_STATUS | done |
| M1 | Config, DB schema, migrations, auth, tenant guard, CI | green CI, `/api/health` | +3 days |
| M2 | Industry taxonomy (27), onboarding preview, business units | preview API drives existing modal | +6 days |
| M3 | Agent templates + instances, skills, model gateway, cost ledger | agent CRUD persisted, runs costed | +10 days |
| M4 | Tool catalogue, capability registry, agent action allowlists, approvals | deny-by-default proven by tests | +14 days |
| M5 | Durable queue, workflow runs, retries, DLQ, idempotency | worker restart test passes | +18 days |
| M6 | UI wired to real APIs on existing routes | no mock data, E2E green | +22 days |
| M7 | Hardening: tenant isolation, rate limits, secrets, backups, load test | security checklist signed | +28 days |
| M8 | Self-hosting: compose, installer, upgrade/rollback, staging on VPS | staging URL | +34 days |
| M9 | Production readiness review, release gates | release checklist | +42 days |

Pilot demo (one industry, mocked connectors) is available at end of M2. Production-ready v1 (multi-tenant, approvals, durable workflows, 3-5 industries, self-host) is M7. Full 27-industry catalogue with per-agent voice and customer-VPS installer follows M8-M9.

## Phase 1 work items (current)

1. `app/config.py` — environment-driven settings, no secrets in code.
2. `app/db.py` — engine, session, declarative base, SQLite for dev / PostgreSQL for deploy.
3. `app/models.py` — tenants, users, memberships, industry taxonomy, agents, tools, permissions, workflows, runs, tasks, approvals, audit, usage, events. Every business row carries `tenant_id`.
4. `app/security.py` — PBKDF2 password hashing, HS256 tokens, current-user dependency, server-side tenant membership check.
5. `app/taxonomy.py` — 27 industry seeds, department/agent templates, activity-level tool recommendation.
6. `app/orchestrator.py` — durable task table, lease-based claim, retry with backoff, dead-letter, idempotency key uniqueness.
7. `app/main.py` — preserves `/api/bootstrap`, `/api/agents`, `/api/events`, `/api/run`, `/api/approvals/{thread_id}` for the existing UI; adds auth, onboarding, tools, workflow and health routes.
8. Tests: tenant isolation, taxonomy relevance, deny-by-default permissions, idempotent task completion, approval pause/resume.
9. CI: ruff, pytest, migration smoke test.

## Explicit non-goals for this phase

- No UI redesign, no route changes, no branding changes.
- No real connector calls; connectors stay unverified until credentials exist.
- No production deployment; staging only, after approval.
