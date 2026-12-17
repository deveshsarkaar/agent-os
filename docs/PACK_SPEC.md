# Industry Pack Specification

A pack is a JSON document. It is the only thing that differs between industries.

## File

`app/packs/<industry>.json`, lowercase snake_case file name, matching `"key"`.

## Required fields

| Field | Type | Meaning |
|---|---|---|
| `key` | string | stable id, equals file name |
| `version` | string | semver, bump on behaviour change |
| `label` | string | client-facing industry name |
| `roles` | array | agent-employees: `id`, `name`, `title`, `station`, `goal` |
| `workflows` | array | `id`, `name`, `steps`, `approval_steps` |
| `kpis` | array | `id`, `label`, `formula` (must map to stored rows) |
| `templates` | object | message templates with `{slots}` |
| `compliance` | object | `forbidden_claims`, `escalate_keywords` |
| `connectors` | array | which transports the pack may use |

## Rules

1. A pack never contains code, keys, URLs of private systems or customer data.
2. Every step named in `workflows[].steps` must exist in the orchestrator's step registry.
3. Every `approval_steps` entry must also appear in `steps`.
4. Every KPI formula must be computable from stored rows; if it cannot, it does not ship.
5. Templates use `{slot}` placeholders only, and every slot must be filled by the workflow.
6. `compliance.escalate_keywords` must include the platform defaults: legal, court, refund, fraud, police.

## Test

Each pack gets `tests/test_pack_<key>.py`, asserting schema validity, step registration, approval coverage
and that no template leaves an unfilled slot. A pack without this test is not merged.

## Adding an industry

1. Copy `real_estate.json` as the shape reference.
2. Fill roles, workflows, KPIs, templates, compliance.
3. Write the test file.
4. Add the key to `ENABLED_PACKS` documentation, not to code defaults.
5. Open one PR containing exactly those two files.
