# Agency specialist roster

The backend carries the specialist roster from
[msitarzewski/agency-agents](https://github.com/msitarzewski/agency-agents)
(MIT licence, vendored under `app/agency/data/`). It is reference data, not
business data: every tenant reads the same catalogue, and hiring a specialist
is still a tenant-scoped write on `POST /api/agents`.

## What is in the catalogue

| Piece | Count | Stored in |
|---|---|---|
| Divisions (label, icon, colour) | 18 | `app/agency/data/divisions.json` |
| Specialist personas | 283 | `app/agency/data/specialists/*.json` (chunks of up to 20) |
| Scenario runbooks with team rosters | 4 | `app/agency/data/runbooks.json` |
| Phase playbooks (0–6) and coordination guides | 7 + 3 | `app/agency/data/playbooks.json` |

Each specialist keeps the upstream fields — `slug`, `name`, `description`,
`color`, `emoji`, `vibe` — and its markdown sections normalised under
`sections`: `identity`, `mission`, `rules`, `deliverables`, `workflow`,
`communication`, `learning`, `metrics`, `advanced`.

## How the backend uses it

- **Agent persona.** `Agent.specialist` holds a roster slug (for example
  `sales-outreach`). `app.runtime._system_prompt` appends
  `catalog.persona_prompt(slug)` — identity, mission, critical rules and
  communication style, capped at 1,800 characters — to that agent's system
  prompt for every model call. Unknown or empty slugs change nothing.
- **Voice ask.** `app.agents.routes._context` carries the specialist slug and
  a 1,200-character persona block into the Gemini answer prompt.
- **Demo seed.** Demo agents get the first curated specialist for their
  department (`DEPARTMENT_RECOMMENDATIONS`), so the seeded office speaks with
  real personas without any manual setup.
- **Hiring.** `POST /api/agents` accepts `specialist`; an unknown slug is
  rejected with 422. The response and `/api/bootstrap` include `specialist`.

## HTTP API (read-only, no tenant context needed)

| Method and path | Returns |
|---|---|
| `GET /api/agency/divisions` | 18 divisions with specialist counts |
| `GET /api/agency/specialists?division=&q=&limit=&offset=` | paginated summaries; `q` searches name, description, vibe and section text |
| `GET /api/agency/specialists/{slug}` | full specialist incl. all sections |
| `GET /api/agency/departments/{department}/recommendations` | curated specialists for a taxonomy department key |
| `GET /api/agency/runbooks` / `/{slug}` | runbook list; detail resolves every roster slug to a specialist |
| `GET /api/agency/playbooks` / `/{slug}` | phase list with sizes; detail returns the markdown |
| `GET /api/agency/guides/{key}` | `handoff_templates`, `agent_activation_prompts`, `nexus_strategy` |

## Updating from upstream

Re-import only from the upstream repository, keep `LICENSE-agency-agents.txt`
beside the data, and rerun `pytest -q tests/test_agency_catalog.py`. The test
fails if a division has no specialists, a slug is duplicated, or a curated
recommendation or runbook roster points at a slug that does not exist.

## Attribution

The specialist personas, runbooks and playbooks are Copyright (c) 2025
AgentLand Contributors, MIT licensed. The full licence text is in
`app/agency/data/LICENSE-agency-agents.txt`.
