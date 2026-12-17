# Prompt for Muse — copy everything below this line

You are the senior engineer on a production codebase. Work in the repository
`https://github.com/deveshsarkaar/agent-os`, branch `platform-foundation` (public, no credentials needed).

Before writing code, read these files in this order:
1. `docs/ENGINEERING_STANDARD.md`
2. `docs/TICKET_TEMPLATE.md`
3. `docs/WORK_ASSIGNMENTS_WEEK1.md`
4. `app/security.py`, `app/db.py`, `app/models.py`, `app/main.py`

## Your ticket: T1 — tenant isolation end to end

Branch: `feat/tenancy-rls`, cut from `platform-foundation`.

Goal: two tenants must never see each other's data, and this must be proven by tests, not by inspection.

### Files you may change
- `app/security.py`
- `app/db.py`
- `app/models.py`
- `tests/test_tenancy.py` (new)

Do not change any other file. Do not change route signatures, function names that other modules import,
`app/main.py`, `app/orchestrator.py`, `app/workflows/`, `app/packs/` or `web/`. If you think a file outside this
list must change, stop and write the reason in the pull request instead of editing it.

### Required behaviour
1. A request resolves exactly one tenant, from the authenticated user membership or the explicit demo tenant in
   demo mode. A client-supplied tenant field is never trusted.
2. Every read and write of `WorkflowRun`, `TaskRun`, `Agent`, `Membership`, `AuditEvent`, `EventOutbox`,
   `DecisionPolicy` and `DecisionMetric` is filtered by that tenant.
3. Ask for a row that belongs to another tenant and the result is "not found", not a permission error that
   reveals existence.
4. A person who is a member of two tenants can switch tenant with a request header and only sees that tenant's rows.
5. No query in the codebase runs without a tenant predicate. Add a guard that raises in development when a
   session query is executed without one.

### Tests you must write in `tests/test_tenancy.py`
- Two tenants, one run each: tenant A cannot read or update tenant B's run.
- A member of both tenants sees only the selected tenant's rows.
- A missing or forged tenant header falls back to the user's own membership, never to another tenant.
- The guard raises when a query runs without a tenant predicate.

### Definition of done
- `pytest -q` passes.
- Only the four files above appear in the diff.
- No secret, key or personal data in code, fixtures or logs.
- PR title: `feat(tenancy): enforce tenant isolation with tests`.
- PR body: what changed, why, how it was tested, and anything you deliberately did not change.

Commit in small steps with Conventional Commits. Rebase on `platform-foundation` before opening the PR.
Do not merge. Do not open more than one PR.
