"""M7 — security & data protection.

Four small, separately testable pieces, none of which runs on its own:

* ``secrets``    — one resolver over env / file / Vault-HTTP backends.
* ``ratelimit``  — plan-aware per-tenant limits on top of the existing
  DB-backed limiter (app.observability + app.auth_store, M-PROD-13).
* ``retention``  — PII retention policy engine; dry-run by default,
  purge only behind an explicit flag, tenant-scoped, audit-logged.
* ``backup``     — backup / verify / restore-drill; restore is dry-run
  by default and never touches the live database implicitly.

See docs/DATA_PROTECTION.md for operations.
"""
