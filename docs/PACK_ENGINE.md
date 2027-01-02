# Generic Industry-Pack Engine

One runner (`app/packs/engine.py`, exported from `app.packs`) loads agents,
tools, KPIs and workflows from any pack JSON document and executes its
workflows. No industry is hardcoded in the engine: adding an industry means
adding a JSON document, never a new code path.

## Canonical pack schema

This schema is shared with the pack-authoring work; keep it compatible.

```json
{
  "pack_id": "example_pack",
  "industry": "Example Industry",
  "version": "1.0.0",
  "agents": [
    {"id": "greeter", "name": "Greeter", "role": "First reply",
     "tools": ["messaging"], "kpis": ["replies_sent"]}
  ],
  "tools": [
    {"id": "messaging", "name": "Messaging", "description": "Send a reply"}
  ],
  "kpis": [
    {"id": "replies_sent", "name": "Replies sent", "target": 100}
  ],
  "workflows": [
    {"id": "intake", "name": "Intake", "steps": [
      {"id": "reply", "agent": "greeter", "tool": "messaging", "next": null}
    ]}
  ]
}
```

Rules enforced by `validate_engine_pack` / `normalize_pack` (every failure
is a `PackError` naming the offending path, e.g.
`pack.workflows[0].steps[1].agent: unknown agent id 'ghost'`):

- `pack_id`, `industry`, `version` are non-empty strings; at least one
  agent is declared.
- Ids are unique within `agents`, `tools`, `kpis`, `workflows`, and within
  each workflow's `steps`.
- Every agent `tools` / `kpis` entry references a declared tool / KPI.
- Every step references a declared agent; a named `tool` must be declared
  and must be in that agent's `tools` list. `tool` may be `null`/absent
  for an agent-only step.
- Step sequencing follows the `next` pointers (not list position):
  `next` is the following step id or `null`/absent for the last step. The
  chain from the first step must visit every step exactly once — cycles
  and unreachable steps are validation errors.
- KPI `target` is a number or `null`. Tool `description` defaults to `""`.

## Legacy packs

The shipped `app/packs/<industry>.json` files use the older department
shape (`key` / `name` / `departments` / string KPIs / string workflow
steps). `normalize_pack` converts that shape into the canonical schema —
agents are flattened out of departments (ids kept where present, otherwise
derived from department + name), tools are the union of agent tools, KPI
strings become `{id, name, target: null}` — so every shipped pack runs
through the same engine without being rewritten. Legacy workflow steps
name no agent or tool, so a normalized legacy step is assigned to the
pack's first agent with no tool; canonical packs should name both.

Loaders: `normalize_pack(dict)` / `parse_pack(dict)`,
`load_pack_json(text)`, `load_pack_file(path)`, and
`load_runner_pack(key)` for a shipped pack by key (reusing the existing
`load_pack`).

## Running a workflow

```python
from app.packs import PackRunner, load_runner_pack

runner = PackRunner(
    load_runner_pack("clinic"),          # or any canonical pack dict
    tool_handlers={"calendar": book_slot},
    agent_handlers={"clinic_reception": answer},
    default_handler=fallback,
)
result = runner.run("appointment", {"patient_ref": "..."})
# async handlers: result = await runner.arun(...)
```

Dispatch order per step: handler for the step's tool, else handler for the
step's agent, else `default_handler`. With none of those the run fails
naming the step — the engine never fakes a step it cannot execute.

A handler receives one context dict (`pack`, `workflow`, `step`, `agent`,
`tool` definition or `None`, `state`, `input`) and returns a dict merged
into the run state, or `None`. A `"kpis"` entry in the returned dict is
collected as KPI values instead of being merged: numeric values are summed
across steps, other values replace, and reporting an undeclared KPI id is
an error. Handlers may be sync or async; async handlers require `arun`.

The result is `{pack_id, industry, version, workflow_id, status, steps,
state, kpis}`, where `kpis` maps every declared KPI id to
`{name, value, target, met}` (`met` is `value >= target`, or `None` when
there is no numeric target). A handler exception raises `PackRunError`
carrying the partial result (`status: "failed"`, completed steps, KPIs
collected so far) on `.result`.

## Graph interface and the LangGraph deviation

`app/graph.py` imports LangGraph, but LangGraph is **not a declared
project dependency**: it is absent from `requirements.txt` and is not
installed in the project environment. Rather than silently adding a heavy
dependency, the engine exposes the same graph shape on the existing stack
— `PackGraph.add_node` / `add_edge` / `set_entry_point` / `compile`, and
the compiled graph's `invoke` / `ainvoke` (`runner.build_graph(workflow_id)`
builds one from a pack workflow). If LangGraph is adopted as a declared
dependency later, `PackGraph` is the single seam to swap; pack documents,
handlers and results do not change.
