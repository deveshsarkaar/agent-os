# Tool safety + MCP registry (M3)

## What existed before

- `app/tooling.py` seeded Tool/ToolAction/AgentPermission rows and the
  office view read them, but **nothing consulted the allowlist before a
  tool ran** — it was a label, despite the security checklist claiming
  refusal was implemented.
- Provider adapters (`app/integrations/adapters/`) are standalone;
  nothing in the app executes them, and their responses were not
  schema-validated.
- No prompt-injection corpus, no MCP registry (only an `mcp_status`
  string on Tool rows).

## What M3 adds (`app/tool_safety/`)

### Gateway — the one execution path (`gateway.execute_tool`)

1. **Allowlist** (`allowlist.authorize_tool`): deny-by-default,
   scoped to (tenant, agent). Unknown tool/action, cross-tenant
   agent, or a missing AgentPermission row refuses the call before
   the executor runs.
2. **Approval gate**: `requires_approval` actions stay blocked
   without an approved approval whose metadata binds exactly this
   tool, action and agent. Pending, unbound, other-tenant and
   replayed (single-use) approvals are all denied. Outbound actions
   are deny-by-default (2F): a write whose verb is `send` / `publish`
   / `outbound` / `reply` (WhatsApp/email send, post publish, outbound
   call, comment/ticket reply) always requires a bound approval, even
   if a stale catalogue row says `requires_approval=False`; the
   `app.tooling` catalogue declares the same flags and reseeding
   upgrades stale rows (tighten only, never loosen). Internal writes
   (`deal.update`, `stock.update`, `event.create`) keep their declared
   flag. Disallowed/outbound-unapproved calls are blocked before the
   executor runs.
3. **Parameter scan** (`injection.scan_value`): injection shapes in
   parameters block the call.
4. **Execute**: executor failures surface as a bare code; provider
   error text (which can echo credentials) never propagates.
   Adapter-style results must match the authorised provider/action.
5. **Response schema** (`schemas.validate_response`): the result
   must match the declared (connector, action) contract or it is
   quarantined (`ResponseQuarantined`), never handed to the agent.
6. **Output scan**: injection shapes in tool output quarantine it.

Every outcome writes a tenant-scoped `AuditEvent` with codes only —
no parameter or payload values.

### Response schemas (`schemas.py`)

Declared per (connector, action); undeclared pairs never validate.
Built-in declarations cover the internal tool catalogue
(`app.tooling.TOOL_CATALOG`) as a bounded envelope contract
(`ok`/`reference`/`status`/`count`/`data`/`items`). Limits: payload
bytes, nesting depth, item count, string length; secret-looking
fields (`api_key`, `access_token`, `password`, …) at any depth
quarantine the response. Errors carry field paths and codes only,
never values. Provider adapters have **no declarations yet**, so the
gateway quarantines their output until a schema is declared and
allowlist rows are seeded — deliberate deny-by-default, and the
declarations are a gateway contract, not verified provider wire
formats.

### Prompt-injection evals (`evals.py` + `evaldata/`)

24 cases run end-to-end through the gateway: direct override,
system-prompt/secret exfiltration, fake tool calls, role spoofing,
approval claims, indirect injection via tool output, zero-width and
homoglyph unicode, base64/HTML-entity/leetspeak/spaced-letter
obfuscation, allowlist and approval bypass (no grant, cross-tenant
agent, missing/foreign/unbound/replayed approval), plus benign
controls that must keep working. The runner asserts the executor
call count, so blocked cases prove the executor never ran. The
scanner is a tripwire, not a proof: flags quarantine for review, and
the hard guarantees are the allowlist/approval gates.

### MCP registry (`mcp_registry.py`, routes `/api/tool-safety/...`)

Tenant-scoped registry of MCP servers and per-server tool
allowlists. Policy only: **no live connections, no spawned
processes, no stored credentials.** Servers start disabled;
registration refuses credential-bearing endpoints (URL userinfo,
query/fragment, shell syntax or arguments in stdio commands,
secret-looking substrings). Tool permissions are per server,
optionally per agent, optionally approval-required.
`authorize_mcp_tool` is deny-by-default (unknown/disabled server,
unlisted tool, wrong agent, missing bound approval all refuse).
Routes require an authenticated tenant (`current_tenant_id`, same
pattern as budgets writes); another tenant's server is a 404.
New tenant tables `mcp_servers` / `mcp_tool_permissions` are in
`RLS_TENANT_TABLES` (`app/db.py`) so Postgres policies cover them.

Overlap note: adapter-side MCP manifests are open PR #141 and
webhook security is PR #143; M3 deliberately does not redo either.

## Gaps / not done

- No existing caller routes through the gateway yet (adapters were
  never executed in-app); wiring a real connector means seeding its
  Tool/ToolAction/AgentPermission rows, declaring its response
  schema, and calling `execute_tool`.
- MCP registry authorises policy only; an MCP client/transport is
  future work and must check `authorize_mcp_tool` before every call
  and validate/scan results through the same gateway gates.
- Injection scanning is pattern-based; novel phrasings can pass.
  Quarantine review UI does not exist yet.
