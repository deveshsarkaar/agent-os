# Billing, licence aur admin console (M6)

Plan catalogue, tenant subscription, usage metering, invoices,
licences aur platform-admin console API. Koi live payment call nahi
hai: plan change aur invoice `paid` sirf state transition record
karte hain; paisa collect karna operator ke gateway ka kaam hai,
is package ke bahar.

## Plans

Static catalogue (`app/billing/plans.py`), price integer minor units
(paise, INR/month, tax exclusive), `null` limit = unlimited:

| plan | price_minor | seats | leads | runs | messages | api_calls |
|---|---|---|---|---|---|---|
| free | 0 | 1 | 100 | 50 | 200 | 1000 |
| pro | 499900 | 10 | 5000 | 2000 | 10000 | 100000 |
| enterprise | 2499900 | 100 | null | null | null | null |

Tenant bina subscription row ke Free par hai; row pehli billing read
par lazily banti hai (koi backfill migration nahi).

## Tenant API (bearer token, tenant membership se resolve)

- `GET /api/billing/plans`
- `GET /api/billing/subscription` — plan, status, seats, period, usage
- `POST /api/billing/subscription/change-plan` `{plan_key, seats?}`
- `POST /api/billing/subscription/cancel` `{at_period_end}`
- `POST /api/billing/usage/events`
  `{metric, quantity, idempotency_key, meta?, occurred_at?, enforce_quota?}`
  — same idempotency key dobara count nahi hota (`deduplicated: true`);
  `enforce_quota: true` par quota se upar typed `402 quota_exceeded`.
- `GET /api/billing/usage?period=YYYY-MM` — per-period aggregate +
  limit/remaining/over_quota per metric
- `GET /api/billing/usage/quota?metric=leads&quantity=1`
- `POST /api/billing/invoices` `{line_items[], tax_rate_bps=1800, ...}`
  — subtotal/tax/total server-side compute (18% GST default)
- `POST /api/billing/invoices/from-plan` — current plan ka invoice
- `GET /api/billing/invoices?status=` / `GET /api/billing/invoices/{id}`
- `POST /api/billing/invoices/{id}/issue|pay|void`
  — transitions: `draft -> issued|void`, `issued -> paid|void`;
  `paid`/`void` terminal, galat transition `409`
- `POST /api/billing/licences` `{label?, plan_key?, seats?, valid_days?|expires_at?}`
  — plaintext `licence_key` sirf isi response mein, ek baar
- `GET /api/billing/licences` — prefix/seats/status/expiry, kabhi
  plaintext ya hash nahi
- `POST /api/billing/licences/{id}/revoke`
- `POST /api/billing/licences/validate` `{licence_key, seats_used?}`
  — key hi credential hai; jawab `{valid, reason}` jahan reason
  `ok|not_found|revoked|expired|seats_exceeded`

Licence storage: sirf SHA-256 hash + 12-char prefix. Plaintext DB,
audit log ya list response mein kabhi nahi jata.

## Admin console API (platform admin only)

Admin = authenticated user jiska email `PLATFORM_ADMIN_EMAILS`
(comma-separated allowlist, har request par read) mein hai. Env set
nahi hai to koi admin nahi — tenant owner bhi nahi (`403`); bina
token `401`. Admin routes tenant bind nahi karte; har tenant-scoped
action target tenant par audit-log hota hai (`admin.tenant_viewed`,
`billing.plan_changed`, `billing.licence_issued/revoked`, ...).

- `GET /api/admin/tenants?limit&offset&q`
- `GET /api/admin/tenants/{id}` — tenant + subscription + usage +
  licences + invoices + per-status totals
- `PATCH /api/admin/tenants/{id}/plan` `{plan_key, status?, seats?}`
- `GET /api/admin/usage/overview?period=YYYY-MM` — per-tenant + totals
- `GET|POST /api/admin/tenants/{id}/licences`
- `POST /api/admin/tenants/{id}/licences/{licence_id}/revoke`
- `GET /api/admin/tenants/{id}/invoices?status=`

## Schema / migration

Additive tables (models `app/models.py` mein, baaki tenant tables ki
tarah `create_all` + ORM guard + Postgres RLS registry mein):
`tenant_subscriptions`, `billing_usage_events`, `invoices`,
`invoice_line_items`, `licences`.

Explicit idempotent step (SQLite/Postgres, dobara chalana no-op):

```bash
python -m app.migrations.billing
# Postgres par RLS policy ke saath poora runner (table owner se):
python -m app.migrations.runner
```

## Isolation

Har query explicit `tenant_id` predicate ke saath; doosre tenant ka
invoice/licence `404` (missing jaisa) deta hai, usage/subscription
kabhi cross-tenant nahi dikhta. Tests: `tests/test_billing.py`.
