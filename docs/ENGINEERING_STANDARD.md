# Engineering Standard — AI Workforce OS

Read this before writing a single line. It applies to every human and every AI worker on this repo.

## 1. What we are building

One platform engine that any industry can rent. An industry is **configuration, never a separate app**.
A client picks an industry, enters company details, and gets a living office: named agents, their tools,
their KPIs and an approval queue. Nothing in the dashboard may show something the backend did not do.

## 2. Repo layout and who owns what

| Path | Contents | Owner |
|---|---|---|
| `app/config.py`, `app/db.py`, `app/models.py` | settings, engine, tables | platform owner only |
| `app/orchestrator.py` | durable queue, leases, retries, DLQ, approvals | platform owner only |
| `app/runtime.py` | model providers (Gemini default, OpenAI fallback, deterministic) | platform owner only |
| `app/decisions/` | Jev structured decisions | platform owner only |
| `app/security.py` | auth, tenant isolation, token rotation | platform owner only |
| `app/workflows/` | one file per workflow | one worker per workflow |
| `app/packs/*.json` | industry configuration | one worker per pack file |
| `app/connectors/` | email, WhatsApp, Telegram transports | one worker per connector |
| `app/main.py` | API surface and startup wiring | platform owner only |
| `web/` | dashboard | front-end owner only |
| `tests/` | pytest, mirrors `app/` | the worker who wrote the code |
| `deploy/`, `docs/` | deployment and design notes | whoever changes behaviour |

**Rule:** a worker touches only the files named in the ticket. Anything outside is a review comment, not an edit.

## 3. Branch, commit, pull request

- One ticket, one branch, one PR. Branch: `feat/<area>-<slug>`, `fix/<area>-<slug>`, `docs/<slug>`.
- Base branch is `platform-foundation`. Rebase before opening a PR; never merge the base into your branch.
- Commit messages follow Conventional Commits: `feat(packs): add clinic pack`, `fix(connectors): cap message length`.
- PR description must contain: what changed, why, how it was tested, screenshots for UI, and the ticket id.
- Only the platform owner merges. One PR merged at a time; everyone else rebases after.
- Never commit secrets. Keys live in `.env` on the server; `.env.example` documents the names only.

## 4. Definition of done

A ticket is done only when all of these hold:

1. Code follows the layout table above and the ticket scope exactly.
2. `pytest -q` passes locally, and new behaviour has new tests (happy path + one failure path).
3. No secret, key, phone number or token appears in code, logs or fixtures.
4. Logs are structured and never contain message bodies or personal data.
5. Errors return a typed error, not a stack trace, and the run is retried or sent to the DLQ, never silently dropped.
6. Any user-visible number comes from a real database row.
7. Docs updated when behaviour, config or API changes.

## 5. Multi-tenancy

Every business table carries `tenant_id`. Every query filters by the tenant resolved from the request, never
from a client-supplied field. Postgres deployments enforce this with row level security; SQLite uses explicit
predicates. A cross-tenant read is a security incident, not a bug.

## 6. Security

- Keys and passwords are supplied through the secure auth flow, never in chat, code or commits.
- Outbound messages pass through `app/connectors/base.py`: validation, length cap, typed errors.
- Nothing that spends money or messages a customer leaves the system without a human approval step.
- The voice agent may inform, qualify and book. It may never quote a price, discount or approval.

## 7. Observability

- Every workflow step writes a `TaskRun` row: attempt, status, timings, error code.
- `/api/health` reports process and database health; `/api/kpis` counts from rows.
- Log level by environment: `INFO` in production, `DEBUG` locally. No print statements.

## 8. Deployment

- Pilot: single container, loopback port, memory capped, SQLite volume, one nginx server block per hostname.
- Never touch existing sites, containers, DNS records or certificates on shared hosts.
- Deploy is `docker compose -f deploy/demo.compose.yml up -d --build`, then health and KPI checks.
- Rollback: previous image tag, or `git checkout <previous-sha>` and rebuild.

## 9. Review checklist

- [ ] Scope matches the ticket; no drive-by refactors.
- [ ] Tests cover the new path and a failure path.
- [ ] Tenant filter present on every new query.
- [ ] Approval gate present on anything outbound or paid.
- [ ] Numbers shown in the UI trace back to rows.
- [ ] Docs and `.env.example` updated if config changed.
