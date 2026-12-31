# Industry pack workflow configs (TASK 2C)

## Existing format found

`app/packs/` already has an installed pack format, used by every
`app/packs/<key>.json` file and by `app.packs.load_pack` /
`validate_pack`: `key`, `name`, `version` (semver), `currency`,
`timezone`, `kpis`, `departments[].agents[]` (`id`, `name`, `role`,
`skills`, `tools`), `activities[]` (`slug`, `departments`, `trigger`,
`first_message`, `action`, `escalation`), `compliance_keywords` and
`policy` (approval/escalation rules). That format is kept as the pack
format; it is not replaced.

Of the top five industries, clinic, coaching, ecommerce and legal (the
law pack) already existed in that format. Restaurant did not
(`hospitality` covers hotels/venues), so `app/packs/restaurant.json` is
new, written in the same installed format.

## What was added

Each of the five packs now also carries a `workflow_config` section in
the generic pack schema:

```json
{
  "pack_id": "clinic",
  "industry": "clinic",
  "version": "1.0.0",
  "agents":    [{"id": "...", "name": "...", "role": "...",
                 "tools": ["tool_id"], "kpis": ["kpi_id"]}],
  "tools":     [{"id": "...", "name": "...", "description": "..."}],
  "kpis":      [{"id": "...", "name": "...", "target": 120}],
  "workflows": [{"id": "...", "name": "...",
                 "steps": [{"id": "...", "agent": "agent_id",
                            "tool": "tool_id", "next": "step_id|null"}]}]
}
```

Rules the five configs follow (enforced by the validator):

- `pack_id` equals the pack `key`; `industry` is the industry name
  (`legal` pack -> industry `law`); `version` matches the pack version.
- Workflow agents are exactly the pack's department roster (same id,
  name, role) — no second invented roster that can drift.
- Workflow KPI ids are a subset of the pack's own `kpis`; `target` is a
  monthly number (or an at-most bound, said in the KPI name).
- Every agent tool/KPI reference, workflow step agent/tool reference and
  step `next` pointer resolves; ids are unique per section (step ids
  unique per workflow); the `next` chain from the first step reaches
  every step once and terminates in `null`.
- Tool entries are configured slots for the engine. Naming a slot does
  not claim a live integration, and no pack contains customer data,
  keys or secrets. Guardrails already in each pack still apply (clinic:
  no medical answers; legal: no legal advice, no conflict clearance;
  restaurant: no allergen-free guarantee; refunds/discounts/waivers
  stay human-approved everywhere).

## Validation CLI

```bash
python -m app.packs.validate                 # the five industry packs
python -m app.packs.validate app/packs/clinic.json app/packs/legal.json
python -m app.packs.validate --require-workflows app/packs/*.json
```

- Installed-format packs are checked for required fields, semver,
  key/file-name match, duplicate department/agent/activity/KPI ids,
  activity -> department references, default compliance keywords, and
  (when present) the whole `workflow_config` section above.
- A standalone generic pack (`{pack_id, industry, ...}` with no `key`)
  is checked against the generic schema alone.
- `--require-workflows` additionally fails installed packs that have no
  `workflow_config` section yet (the other packs, for now). Without the
  flag they validate on the installed format only, so the CLI can run
  over every pack file today.
- Exit codes: `0` all valid, `1` validation errors (one
  `ERROR <path>: <message>` line each on stderr, all errors collected,
  not just the first), `2` usage error or unreadable/unparseable file.
  Valid files print `OK <path>`.

Note: importing the `app.packs.validate` submodule shadows the
`app.packs.validate` function attribute, so `app/packs/__init__.py`
keeps a private `_validate` alias for its internal callers.

## Integration point for the workflow engine (TASK 2A)

The packs and validator stand alone: nothing here imports or assumes
the engine. The engine's integration point is the `workflow_config`
section (or a standalone generic pack): read `agents`/`tools`/`kpis`
by id, start each workflow at `steps[0]`, execute the step with its
`agent` + `tool`, then follow `next` until `null`. Because the
validator guarantees references resolve and the chain terminates, the
engine does not need defensive dangling-reference handling for packs
that passed validation. Approval/escalation behaviour stays governed
by the pack's existing `policy`/`compliance_keywords`, not by the
workflow graph.

Follow-ups not in this ticket: adding `restaurant` to
`app/taxonomy.py` INDUSTRIES and sample conversations
(`app/packs/samples/restaurant.json`), and rolling `workflow_config`
out to the remaining packs.
