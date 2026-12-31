# SECURITY CHECKLIST

Legend: [x] implemented in code, [ ] pending, [~] partially.

## Identity and access
- [x] Password hashing with PBKDF2-HMAC-SHA256, per-user salt, 240k iterations
- [x] Signed session tokens (HS256), expiry enforced server-side
- [x] Tenant membership verified on every protected request, never trusted from payload
- [ ] MFA / SSO
- [x] Session revocation list (DB-backed, M-PROD-13)

## Data isolation
- [x] `tenant_id` on every business table, indexed
- [x] Query helpers always scope by `tenant_id`
- [ ] Row-level security in PostgreSQL (defence in depth)
- [ ] Cross-tenant access tests in CI against PostgreSQL (SQLite in unit tests)

## Agent and tool safety
- [x] Agents hold explicit action allowlists; unlisted action calls are refused (enforced in `app/tool_safety` gateway, M3; callers must route through it)
- [x] Read and write actions separated; write actions carry `requires_approval`
- [x] High-impact action classes (payments, bulk send, publish, delete, sign) require approval (bound, single-use approval enforced by the gateway)
- [x] Prompt-injection corpus in evaluation suite (`app/tool_safety/evaldata`, 24 cases through the gateway)
- [~] Tool output schema validation on every connector response (declared schemas + quarantine in the gateway; provider adapters not yet declared/routed, deny-by-default until they are)

## Secrets
- [x] No secrets in source, prompts or logs
- [x] Credentials referenced by id, resolved at call time
- [x] Vault/KMS integration interface: env/file/Vault-HTTP resolver, redacted values, rotation TTL (M7, docs/DATA_PROTECTION.md); call sites migrate incrementally

## Application
- [x] Input validation via Pydantic models
- [x] SQL access only through parameterised ORM queries
- [x] Rate limiting per tenant and per token (DB-backed M-PROD-13; plan-aware per-tenant limits M7)
- [~] Security headers (set in app middleware; verify in staging)
- [ ] CSRF protection for cookie-based sessions (token auth today)

## Operations
- [~] Backups with restore drill (M7: checksum manifest, temp-restore drill, dry-run restore); encryption at rest = encrypted volume/object store, operator-owned
- [x] PII retention policy engine: per-category windows, dry-run default, tenant-scoped audited purge (M7); scheduler wiring pending operator decision
- [ ] Dependency scanning in CI
- [ ] Log redaction review
- [ ] Incident runbook
