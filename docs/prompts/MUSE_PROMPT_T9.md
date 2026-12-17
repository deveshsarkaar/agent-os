# Prompt for Muse — ticket T9, copy everything below this line

Continue in `https://github.com/deveshsarkaar/agent-os`. Your tenancy work is in review; do not touch those files again.

New ticket: **T9 — Business Brain (per-tenant knowledge)**
Branch: `feat/business-brain`, cut from the current `platform-foundation` (rebase after the tenancy PR merges).

## Why
Every agent needs to answer from the client's own facts: projects, price bands, policies, timing, tone. Today the
prompt has no memory. Build the one store all workflows read from.

## Files you may create or change
- `app/brain/__init__.py` (new)
- `app/brain/store.py` (new)
- `app/brain/routes.py` (new)
- `tests/test_brain.py` (new)

Nothing else. Not `app/main.py`, not `app/workflows/`, not `web/`. If wiring is needed elsewhere, describe it in the
PR body.

## Interfaces to implement in `app/brain/store.py`
- `upsert_document(db, tenant_id, kind, title, body, source=None) -> str` — idempotent on `(tenant_id, kind, title)`,
  returns the document id, updates the body when the title already exists.
- `search(db, tenant_id, query, limit=5) -> list[dict]` — returns `{id, kind, title, snippet, score}` ranked by
  relevance, tenant-scoped, never returning another tenant's rows.
- `context_block(db, tenant_id, query, limit=5, max_chars=2000) -> str` — the exact text a prompt can embed. Empty
  string when nothing matches; never invents text.
- `delete_document(db, tenant_id, document_id) -> bool` — tenant-scoped, False when not found.

## Storage
SQLite-compatible first. Use a table `brain_documents` with `tenant_id`, `kind`, `title`, `body`, `source`,
`created_at`, `updated_at`, and a normalised `search_text` column. Ranking must work without any extension:
token overlap with title weighting, then recency. Postgres and pgvector can come later; do not add a dependency now.

## API in `app/brain/routes.py`
- `POST /api/brain/documents` — body `{kind, title, body, source}`.
- `GET /api/brain/search?q=` — top matches for the caller's tenant.
- `DELETE /api/brain/documents/{id}`.
All three resolve the tenant through the existing security layer. Never read a tenant from the request body.

## Tests in `tests/test_brain.py`
- Upserting the same title twice keeps one row and updates the body.
- Search returns the matching document first and never a document from another tenant.
- `context_block` returns "" when there is nothing relevant, and stays under `max_chars`.
- Delete is tenant-scoped: another tenant's delete returns False and leaves the row.

## Definition of done
- `pytest -q` passes.
- Only the four files above in the diff.
- PR title: `feat(brain): per-tenant knowledge store and search`.
- PR body: what changed, why, how it was tested, what you deliberately left out.
