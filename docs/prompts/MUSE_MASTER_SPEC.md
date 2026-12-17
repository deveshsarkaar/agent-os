# Muse — complete work document

Send this whole document. It is self-contained: rules, context, and every task with files, contracts and tests.
Work top to bottom. One branch and one pull request per task. Never merge — the platform owner merges.

## 0. Project in one paragraph
AI Workforce OS is a white-label platform where a business rents an AI office. A client picks an industry, enters
company details, and gets named agent-employees with tools, KPIs and an approval queue. One engine serves every
industry; an industry is JSON configuration, never a separate app. Pilot industry: real estate. Model provider:
Gemini. The dashboard must never show anything the backend did not do.

## 1. Repository and ground rules
- Repo: `https://github.com/deveshsarkaar/agent-os`, base branch `platform-foundation`.
- Never touch: `app/config.py`, `app/orchestrator.py`, `web/`, `app/packs/`, `app/connectors/`. Those belong to other
  workers. If a change is needed there, describe it in the pull request instead of editing.
- Only the files listed in a task may appear in that task's diff.
- Python 3.12, FastAPI, SQLAlchemy ORM, SQLite in the pilot, pytest. No new pip dependency unless the task says so.
- Every public function keeps its name and signature unless a task says otherwise.
- No secret, token, phone number or personal data in code, fixtures or logs.
- Structured errors, never a stack trace to a user. No print statements; use the existing logger.
- Conventional Commits, small commits, rebase on `platform-foundation` before opening the pull request.
- Definition of done for every task: `pytest -q` green, new tests for the happy path and one failure path, scoped
  diff, docs updated if behaviour changed, PR body with what / why / how tested / what you left out.

## 2. Tenant model you must assume
Every business table carries `tenant_id`. A request resolves exactly one tenant from the authenticated user's
membership, or the explicit demo tenant in demo mode. A tenant id in a request body is never trusted. Asking for a
row that belongs to another tenant returns "not found", never a permission error that reveals existence.

## 3. Task 1 — Tenant isolation (if not already merged)
Branch `feat/tenancy-rls`. Files: `app/security.py`, `app/db.py`, `app/models.py`, `tests/test_tenancy.py`.
- Bind the session to one tenant once it is resolved.
- Every select, update and delete on tenant-owned tables gets the tenant predicate automatically; a forgotten
  predicate must not widen the result set.
- Flushed inserts whose `tenant_id` disagrees with the bound tenant raise a typed error; a missing `tenant_id` is
  filled from the bound tenant.
- Development mode raises when a query on a tenant-owned table runs without a tenant predicate.
- Tests: two tenants cannot read or update each other's runs; a member of both sees only the selected one; a forged
  tenant header falls back to the user's own membership; the guard raises in development.

## 4. Task 2 — Business Brain, per-tenant knowledge
Branch `feat/business-brain`. Files: `app/brain/__init__.py`, `app/brain/store.py`, `app/brain/routes.py`,
`tests/test_brain.py`.
Purpose: every agent answers from the client's own facts — projects, price bands, policies, timing, tone.

`app/brain/store.py`:
- `upsert_document(db, tenant_id, kind, title, body, source=None) -> str` — idempotent on
  `(tenant_id, kind, title)`; same title updates the body instead of adding a row.
- `search(db, tenant_id, query, limit=5) -> list[dict]` — `{id, kind, title, snippet, score}`, ranked, tenant-scoped.
- `context_block(db, tenant_id, query, limit=5, max_chars=2000) -> str` — the text a prompt embeds; returns `""`
  when nothing relevant; never invents content; never exceeds `max_chars`.
- `delete_document(db, tenant_id, document_id) -> bool` — tenant-scoped; False when not found.

Storage: table `brain_documents` with `tenant_id`, `kind`, `title`, `body`, `source`, `created_at`, `updated_at`,
and a normalised `search_text`. Ranking without any extension: title-weighted token overlap, then recency.

`app/brain/routes.py`: `POST /api/brain/documents`, `GET /api/brain/search?q=`, `DELETE /api/brain/documents/{id}`,
all resolving the tenant through the existing security layer.

Tests: same title twice keeps one row and updates the body; search never returns another tenant's document;
`context_block` is empty when nothing matches and respects `max_chars`; cross-tenant delete returns False.

## 5. Task 3 — Approvals
Branch `feat/approvals`. Files: `app/approvals/__init__.py`, `app/approvals/service.py`,
`app/approvals/routes.py`, `tests/test_approvals.py`.
Purpose: anything that messages a customer or spends money waits for a human, without the run stalling overnight.

- `request(db, tenant_id, run_id, step, payload, requested_by) -> id` — at most one pending approval per
  `(run_id, step)`.
- `decide(db, tenant_id, approval_id, decision, note, decided_by)` — approve resumes the run, reject closes it with
  the note as the reason. Deciding twice returns 409. Another tenant sees "not found".
- Every decision writes an `AuditEvent`.
- API: `POST /api/approvals`, `GET /api/approvals?status=pending`, `POST /api/approvals/{id}/decide`.
- Tests: approve resumes, reject closes, double decide 409, cross-tenant isolated.

## 6. Task 4 — Daily report
Branch `feat/daily-report`. Files: `app/reports/__init__.py`, `app/reports/daily.py`, `app/reports/routes.py`,
`tests/test_daily_report.py`.
- `build(db, tenant_id, day) -> dict` — leads, median first-reply seconds, visits booked, approvals waiting, cost per
  lead, every value counted from stored rows; missing data is `null`, never zero.
- `whatsapp_text(report) -> str` — Hinglish, under 4000 characters, only the numbers present in the report.
- API: `GET /api/reports/daily?day=YYYY-MM-DD`.
- Tests: empty day gives all nulls; after one lead the counts move; the text contains no invented number.

## 7. Task 5 — Pack loader validation
Branch `feat/pack-validation`. Files: `app/packs/__init__.py`, `tests/test_pack_validation.py`.
- Validate every pack at startup: required keys, semver version, unique role ids, every workflow step registered in
  the orchestrator, every approval step also present in steps, every KPI formula computable from stored rows,
  templates with no unfilled slot, compliance keyword list containing legal, court, refund, fraud, police.
- A broken pack fails loudly in development and is skipped with a logged error in production.
- Tests: a valid pack passes; each broken case above raises with the pack key in the message.

## 8. Task 6 — README and runbook
Branch `docs/runbook`. Files: `README.md`, `docs/RUNBOOK.md`.
- README: what the product is, architecture in one diagram, local run, tests, environment variables by name only.
- RUNBOOK: deploy, rollback, where logs live, how to check health and KPIs, what to do when the queue backs up,
  how to rotate a key without downtime, the exact command for each check.

## 9. How to report
After each pull request, five lines: task name, branch, PR link, files changed, test result. Flag anything you had to
leave out, and anything you believe is a design risk.
