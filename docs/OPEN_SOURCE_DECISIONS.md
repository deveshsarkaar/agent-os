# Open-source building blocks we can reuse

Rule: reuse for undifferentiated plumbing, never for the parts that make the product ours.
Everything below was checked in December 2026; licences are stated because that decides what we
may ship inside a white-label product.

## 1. Durable orchestration
We already wrote our own small lease-based queue (`app/orchestrator.py`). That is enough for the
pilot and has no licence question. If runs must survive deploys for hours or days, the upgrade is a
durable runtime, and the ordering is:

| Option | Licence | Why it fits or not |
|---|---|---|
| Temporal | MIT | Most mature; workflows + activities, deterministic replay, human signals. Cost: a cluster to run. |
| Restate | BSL 1.1, Apache 2.0 after 4 years | One binary, native idempotency keys. BSL is awkward for a resold white-label product. |
| Inngest | Source-available server, Apache 2.0 SDKs | Great DX, TypeScript-first. Server licence is SSPL, so not for shipping inside our product. |
| DBOS | MIT | Library plus Postgres. Interesting because Postgres is already our store. |
| LangGraph checkpointer | MIT | Good for human-in-the-loop pause inside one run, not a replacement for durable execution. |

Decision: stay on our own queue for the pilot; evaluate **Temporal** (MIT) or **DBOS** (MIT) when we
need multi-hour runs. Never build the product on SSPL/BSL server code.

## 2. WhatsApp gateway
- **watahub** (MIT, TypeScript): self-hostable Cloud API gateway with webhook multiplexing, HSM
  template sync and message routing. Matches our multi-tenant need: one gateway, many tenant numbers.
- **OpenWA** (MIT): self-hosted gateway, popular, but its focus is the unofficial/individual route.
- Official Cloud API direct calls remain the fallback; our `app/tooling.py` already models the
  `whatsapp` tool, so the gateway sits behind that tool and stays swappable.

Decision: use the official **WhatsApp Cloud API** for the pilot with our own thin client; evaluate
**watahub** only when we need many client numbers and template sync in one place.

## 3. Multi-tenant safety
Patterns worth copying (not code, unless the licence fits):
- `shijinb/fastapi-production-starter` (MIT): refresh-token rotation, tenant scoping in the service
  layer, append-only audit, RFC 9457 errors, 30 tests against real Postgres.
- `AnirudhVermaCoding/secure-multitenant-saas-starter` (MIT): Postgres RLS helpers, `FORCE ROW LEVEL
  SECURITY`, restricted runtime DB role, pool-isolation tests.
- `therealfullmetal55555/workbench` (MIT): RLS + Stripe state machine + entitlements + audit
  immutability; useful reference for billing later.

Decision: adopt the RLS pattern (tenant from JWT, `FORCE ROW LEVEL SECURITY`, restricted runtime
role) and refresh-token rotation. Keep our own models; copy the tests, not the app.

## 4. Vector memory (Business Brain)
- **pgvector**: extension in the Postgres we already run. No new service, transactional with tenant
  rows, one backup story. Right answer up to a few million vectors.
- **Qdrant** (Apache 2.0): one Rust binary, better filtered search at scale, native hybrid search.

Decision: **pgvector** first. Move to Qdrant only when retrieval volume or filtered latency forces it.

## 5. What we deliberately do not reuse
- No fork of a competing "AI employee" UI; our office view stays ours.
- No SSPL/BSL server component inside the shipped product.
- No third-party auth SaaS in the serving path for the pilot; our own JWT + RLS is auditable and free.

## Follow-ups this creates
1. Add `tests/test_tenancy.py` proving RLS or service-layer scoping returns 404 across tenants.
2. Add refresh-token rotation to `app/security.py` before any client pilot.
3. Add `pgvector` in a migration and a `KnowledgeChunk` model with `tenant_id`.
4. Keep `whatsapp` tool behind one adapter so gateway choice stays a config decision.
