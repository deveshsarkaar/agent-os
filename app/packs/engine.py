"""Generic industry-pack engine: one runner for every pack JSON document.

A pack describes *what* an industry needs (agents, tools, KPIs, workflows);
this module is the only code that runs it, and it contains no industry
knowledge at all. Adding an industry means adding a JSON document, never a
new code path here.

Canonical pack schema (shared with the pack-authoring work, keep compatible)::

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
          {"id": "reply", "agent": "greeter", "tool": "messaging",
           "next": null}
        ]}
      ]
    }

``next`` names the following step id, or ``null``/absent for the last step,
so step order comes from the pointers, not from list position. ``tool`` may
be ``null``/absent for an agent-only step; when a tool is named, the step's
agent must declare that tool.

The pack files already shipped in this package use the older department
shape (``key``/``name``/``departments``/...). :func:`normalize_pack` converts
that shape into the canonical schema above, so existing packs run through
the same engine without being rewritten. Legacy workflow steps name no
agent or tool, so a normalized legacy step is assigned to the pack's first
agent with no tool; canonical packs should always name both explicitly.

Graph interface: ``app/graph.py`` imports LangGraph, but LangGraph is not a
declared project dependency (it is absent from ``requirements.txt`` and is
not installed), and adding a heavy dependency was out of scope. This module
therefore exposes the same graph shape on the existing stack --
``PackGraph.add_node`` / ``add_edge`` / ``set_entry_point`` / ``compile``,
and the compiled graph's ``invoke`` / ``ainvoke`` -- so callers written
against that interface keep working if LangGraph is adopted later.
"""
import copy
import inspect
import json
import os
import re
from typing import Any, Callable, Dict, List, Optional

from . import PackError

__all__ = [
    "CompiledPackGraph",
    "KpiCollector",
    "PackGraph",
    "PackRunError",
    "PackRunner",
    "load_pack_file",
    "load_pack_json",
    "load_runner_pack",
    "normalize_pack",
    "parse_pack",
    "validate_engine_pack",
]

Handler = Callable[[Dict[str, Any]], Any]

END = None  # terminal edge target, mirroring the graph interface in app/graph.py


class PackRunError(RuntimeError):
    """A workflow run failed; ``result`` carries the partial run record."""

    def __init__(self, message: str, result: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.result = result or {}


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def _fail(path: str, message: str) -> None:
    raise PackError("pack.%s: %s" % (path, message) if path else "pack: %s" % message)


def _require_str(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(path, "must be a non-empty string, got %r" % (value,))
    return value


def _require_list(value: Any, path: str) -> List[Any]:
    if not isinstance(value, list):
        _fail(path, "must be a list, got %s" % type(value).__name__)
    return value


def _index(items: List[Dict[str, Any]], path: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            _fail("%s[%d]" % (path, i), "must be an object")
        item_id = _require_str(item.get("id"), "%s[%d].id" % (path, i))
        if item_id in out:
            _fail("%s[%d].id" % (path, i), "duplicate id %r" % item_id)
        out[item_id] = item
    return out


def _id_list(value: Any, path: str, known: Dict[str, Any], kind: str) -> List[str]:
    ids = _require_list(value, path)
    seen = set()
    for i, ref in enumerate(ids):
        _require_str(ref, "%s[%d]" % (path, i))
        if ref in seen:
            _fail("%s[%d]" % (path, i), "duplicate %s id %r" % (kind, ref))
        seen.add(ref)
        if ref not in known:
            _fail("%s[%d]" % (path, i), "unknown %s id %r" % (kind, ref))
    return list(ids)


def validate_engine_pack(pack: Any) -> Dict[str, Any]:
    """Validate a canonical pack document and return a normalized copy.

    The returned copy always carries every canonical field (``tools`` /
    ``kpis`` default to ``[]`` on agents, ``next`` / ``tool`` default to
    ``None`` on steps), so the runner never re-checks shapes. Raises
    :class:`PackError` with the offending path on any problem.
    """
    if not isinstance(pack, dict):
        _fail("", "must be a JSON object, got %s" % type(pack).__name__)
    pack = copy.deepcopy(pack)

    for field in ("pack_id", "industry", "version"):
        _require_str(pack.get(field), field)

    tools = _index(_require_list(pack.get("tools", []), "tools"), "tools")
    for i, tool in enumerate(pack.get("tools", [])):
        _require_str(tool.get("name"), "tools[%d].name" % i)
        tool.setdefault("description", "")
        if not isinstance(tool["description"], str):
            _fail("tools[%d].description" % i, "must be a string")

    kpis = _index(_require_list(pack.get("kpis", []), "kpis"), "kpis")
    for i, kpi in enumerate(pack.get("kpis", [])):
        _require_str(kpi.get("name"), "kpis[%d].name" % i)
        kpi.setdefault("target", None)
        target = kpi["target"]
        if target is not None and not isinstance(target, (int, float)):
            _fail("kpis[%d].target" % i, "must be a number or null")

    agents_raw = _require_list(pack.get("agents"), "agents")
    if not agents_raw:
        _fail("agents", "must declare at least one agent")
    agents = _index(agents_raw, "agents")
    for i, agent in enumerate(agents_raw):
        _require_str(agent.get("name"), "agents[%d].name" % i)
        _require_str(agent.get("role"), "agents[%d].role" % i)
        agent["tools"] = _id_list(agent.get("tools", []),
                                  "agents[%d].tools" % i, tools, "tool")
        agent["kpis"] = _id_list(agent.get("kpis", []),
                                 "agents[%d].kpis" % i, kpis, "kpi")

    workflows_raw = _require_list(pack.get("workflows", []), "workflows")
    _index(workflows_raw, "workflows")
    for w, workflow in enumerate(workflows_raw):
        wpath = "workflows[%d]" % w
        _require_str(workflow.get("name"), wpath + ".name")
        steps_raw = _require_list(workflow.get("steps"), wpath + ".steps")
        if not steps_raw:
            _fail(wpath + ".steps", "must declare at least one step")
        steps = _index(steps_raw, wpath + ".steps")
        for s, step in enumerate(steps_raw):
            spath = "%s.steps[%d]" % (wpath, s)
            agent_id = _require_str(step.get("agent"), spath + ".agent")
            if agent_id not in agents:
                _fail(spath + ".agent", "unknown agent id %r" % agent_id)
            step.setdefault("tool", None)
            if step["tool"] is not None:
                _require_str(step["tool"], spath + ".tool")
                if step["tool"] not in tools:
                    _fail(spath + ".tool", "unknown tool id %r" % step["tool"])
                if step["tool"] not in agents[agent_id]["tools"]:
                    _fail(spath + ".tool",
                          "agent %r does not declare tool %r"
                          % (agent_id, step["tool"]))
            step.setdefault("next", None)
            if step["next"] is not None:
                _require_str(step["next"], spath + ".next")
                if step["next"] not in steps:
                    _fail(spath + ".next", "unknown step id %r" % step["next"])
        _validate_step_chain(workflow, steps, wpath)

    pack.setdefault("tools", [])
    pack.setdefault("kpis", [])
    pack.setdefault("workflows", [])
    return pack


def _validate_step_chain(workflow: Dict[str, Any],
                         steps: Dict[str, Dict[str, Any]], wpath: str) -> None:
    """The ``next`` chain from the first step must visit every step once."""
    seen: List[str] = []
    current: Optional[str] = workflow["steps"][0]["id"]
    while current is not None:
        if current in seen:
            _fail(wpath + ".steps", "cycle in next chain at step %r" % current)
        seen.append(current)
        current = steps[current]["next"]
    unreachable = [sid for sid in steps if sid not in seen]
    if unreachable:
        _fail(wpath + ".steps",
              "steps unreachable from first step %r: %s"
              % (workflow["steps"][0]["id"], ", ".join(unreachable)))


# --------------------------------------------------------------------------
# Loading / normalization (canonical schema + legacy department shape)
# --------------------------------------------------------------------------

def _slug(text: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return slug or "agent"


def _unique(base: str, taken: set) -> str:
    candidate, n = base, 2
    while candidate in taken:
        candidate = "%s_%d" % (base, n)
        n += 1
    taken.add(candidate)
    return candidate


def _normalize_legacy(pack: Dict[str, Any]) -> Dict[str, Any]:
    """Convert the shipped department-shaped pack into the canonical schema."""
    from . import validate as _validate_legacy

    _validate_legacy(copy.deepcopy(pack))
    agents: List[Dict[str, Any]] = []
    tool_ids: List[str] = []
    taken_agents: set = set()
    for dept in pack["departments"]:
        for raw in dept["agents"]:
            agent_tools = list(raw.get("tools", []))
            for tool_id in agent_tools:
                if tool_id not in tool_ids:
                    tool_ids.append(tool_id)
            base = raw.get("id") or _slug("%s_%s" % (dept["key"], raw["name"]))
            agents.append({
                "id": _unique(_slug(base), taken_agents),
                "name": raw["name"],
                "role": raw["role"],
                "tools": agent_tools,
                "kpis": [],
            })

    kpis: List[Dict[str, Any]] = []
    taken_kpis: set = set()
    for raw in pack.get("kpis", []):
        if isinstance(raw, dict):
            kpi_id = raw.get("id") or raw.get("key")
            name = raw.get("name") or raw.get("label") or kpi_id
            target = raw.get("target")
        else:
            kpi_id, name, target = raw, raw, None
        kpis.append({"id": _unique(_slug(kpi_id), taken_kpis),
                     "name": str(name), "target": target})

    workflows: List[Dict[str, Any]] = []
    first_agent = agents[0]["id"] if agents else None
    for raw in pack.get("workflows", []) or []:
        step_names = [s if isinstance(s, str) else s.get("id")
                      for s in raw.get("steps", [])]
        taken_steps: set = set()
        step_ids = [_unique(_slug(name), taken_steps) for name in step_names]
        steps = [{
            "id": step_id,
            "agent": first_agent,
            "tool": None,
            "next": step_ids[i + 1] if i + 1 < len(step_ids) else None,
        } for i, step_id in enumerate(step_ids)]
        workflows.append({
            "id": _slug(raw.get("id") or raw.get("key") or "workflow"),
            "name": raw.get("name") or raw.get("description")
                    or raw.get("key") or "Workflow",
            "steps": steps,
        })

    return {
        "pack_id": pack["key"],
        "industry": pack.get("name") or pack["key"],
        "version": str(pack["version"]),
        "agents": agents,
        "tools": [{"id": t, "name": t, "description": ""} for t in tool_ids],
        "kpis": kpis,
        "workflows": workflows,
    }


def normalize_pack(raw: Any) -> Dict[str, Any]:
    """Return a validated canonical pack from either supported shape."""
    if not isinstance(raw, dict):
        _fail("", "must be a JSON object, got %s" % type(raw).__name__)
    if "pack_id" in raw:
        return validate_engine_pack(raw)
    if "departments" in raw:
        return validate_engine_pack(_normalize_legacy(raw))
    _fail("", "unrecognized pack shape: expected canonical 'pack_id' or "
              "legacy 'departments'")


def parse_pack(raw: Any) -> Dict[str, Any]:
    """Alias for :func:`normalize_pack` (dict in, validated pack out)."""
    return normalize_pack(raw)


def load_pack_json(text: str) -> Dict[str, Any]:
    try:
        raw = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise PackError("pack: invalid JSON (%s)" % exc) from exc
    return normalize_pack(raw)


def load_pack_file(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        raise PackError("pack file not found: %s" % path)
    with open(path, "r", encoding="utf-8") as handle:
        return load_pack_json(handle.read())


def load_runner_pack(key: str) -> Dict[str, Any]:
    """Load a shipped pack by key through the existing loader, normalized."""
    from . import load_pack

    return normalize_pack(load_pack(key))


# --------------------------------------------------------------------------
# KPI collection
# --------------------------------------------------------------------------

class KpiCollector:
    """Accumulates KPI values reported by step handlers for one run.

    Handlers report values by returning ``{"kpis": {"<kpi_id>": value}}``.
    Numeric values are summed across steps; any other value replaces the
    previous one. Reporting an undeclared KPI id is an error, so a typo in
    a handler cannot silently invent a metric.
    """

    def __init__(self, kpi_defs: List[Dict[str, Any]]):
        self._defs = {k["id"]: k for k in kpi_defs}
        self._values: Dict[str, Any] = {k["id"]: 0 for k in kpi_defs}

    def record(self, reported: Any, step_id: str) -> None:
        if reported is None:
            return
        if not isinstance(reported, dict):
            raise PackRunError(
                "step %r: 'kpis' in handler result must be an object" % step_id)
        for kpi_id, value in reported.items():
            if kpi_id not in self._defs:
                raise PackRunError(
                    "step %r: handler reported undeclared kpi %r"
                    % (step_id, kpi_id))
            current = self._values[kpi_id]
            if isinstance(current, (int, float)) and isinstance(value, (int, float)):
                self._values[kpi_id] = current + value
            else:
                self._values[kpi_id] = value

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        out = {}
        for kpi_id, definition in self._defs.items():
            target = definition.get("target")
            value = self._values[kpi_id]
            met = None
            if isinstance(target, (int, float)) and isinstance(value, (int, float)):
                met = value >= target
            out[kpi_id] = {"name": definition["name"], "value": value,
                           "target": target, "met": met}
        return out


# --------------------------------------------------------------------------
# Graph interface (same shape as app/graph.py, on the existing stack)
# --------------------------------------------------------------------------

class PackGraph:
    """Nodes + edges + entry point, compiled to an invokable graph."""

    def __init__(self):
        self._nodes: Dict[str, Callable] = {}
        self._edges: Dict[str, Optional[str]] = {}
        self._entry: Optional[str] = None

    def add_node(self, name: str, fn: Callable) -> None:
        if name in self._nodes:
            raise PackError("graph: duplicate node %r" % name)
        self._nodes[name] = fn

    def add_edge(self, source: str, target: Optional[str]) -> None:
        self._edges[source] = target

    def set_entry_point(self, name: str) -> None:
        self._entry = name

    def compile(self) -> "CompiledPackGraph":
        if self._entry is None or self._entry not in self._nodes:
            raise PackError("graph: entry point %r is not a node" % (self._entry,))
        for source, target in self._edges.items():
            if source not in self._nodes:
                raise PackError("graph: edge from unknown node %r" % source)
            if target is not None and target not in self._nodes:
                raise PackError("graph: edge to unknown node %r" % target)
        return CompiledPackGraph(dict(self._nodes), dict(self._edges), self._entry)


class CompiledPackGraph:
    def __init__(self, nodes, edges, entry):
        self._nodes, self._edges, self._entry = nodes, edges, entry

    def _order(self) -> List[str]:
        order, seen, current = [], set(), self._entry
        while current is not None:
            if current in seen:
                raise PackRunError("graph: cycle at node %r" % current)
            seen.add(current)
            order.append(current)
            current = self._edges.get(current)
        return order

    def invoke(self, state: Dict[str, Any]) -> Dict[str, Any]:
        for name in self._order():
            update = self._nodes[name](state)
            if inspect.isawaitable(update):
                close = getattr(update, "close", None)
                if close is not None:
                    close()
                raise PackRunError(
                    "node %r returned a coroutine; use ainvoke()" % name)
            if update:
                state.update(update)
        return state

    async def ainvoke(self, state: Dict[str, Any]) -> Dict[str, Any]:
        for name in self._order():
            update = self._nodes[name](state)
            if inspect.isawaitable(update):
                update = await update
            if update:
                state.update(update)
        return state


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

class PackRunner:
    """Runs any validated pack's workflows through injectable handlers.

    Dispatch order for a step: the handler registered for the step's tool,
    else the handler registered for the step's agent, else
    ``default_handler``. With none of those, the run fails naming the step
    -- the engine never fakes a step it cannot execute.

    A handler receives one context dict: ``pack``, ``workflow``, ``step``,
    ``agent``, ``tool`` (definition or ``None``), ``state`` (the run state,
    including the caller's input and every earlier step's merged output)
    and ``input`` (the caller's original input). It returns a dict merged
    into the state, or ``None``; a ``"kpis"`` entry in that dict is
    collected as KPI values instead of being merged. Handlers may be sync
    or async; async handlers require :meth:`arun`.
    """

    def __init__(self, pack: Any,
                 tool_handlers: Optional[Dict[str, Handler]] = None,
                 agent_handlers: Optional[Dict[str, Handler]] = None,
                 default_handler: Optional[Handler] = None):
        self.pack = normalize_pack(pack)
        self.tool_handlers = dict(tool_handlers or {})
        self.agent_handlers = dict(agent_handlers or {})
        self.default_handler = default_handler
        self._agents = {a["id"]: a for a in self.pack["agents"]}
        self._tools = {t["id"]: t for t in self.pack["tools"]}
        self._workflows = {w["id"]: w for w in self.pack["workflows"]}

    # -- introspection -----------------------------------------------------
    @property
    def pack_id(self) -> str:
        return self.pack["pack_id"]

    def workflow_ids(self) -> List[str]:
        return list(self._workflows)

    def _workflow(self, workflow_id: str) -> Dict[str, Any]:
        workflow = self._workflows.get(workflow_id)
        if workflow is None:
            raise PackRunError(
                "pack %r has no workflow %r (has: %s)"
                % (self.pack_id, workflow_id,
                   ", ".join(self._workflows) or "none"))
        return workflow

    # -- execution ---------------------------------------------------------
    def _handler_for(self, step: Dict[str, Any]) -> Optional[Handler]:
        if step["tool"] is not None and step["tool"] in self.tool_handlers:
            return self.tool_handlers[step["tool"]]
        if step["agent"] in self.agent_handlers:
            return self.agent_handlers[step["agent"]]
        return self.default_handler

    def _prepare(self, workflow_id: str, run_input: Optional[Dict[str, Any]]):
        workflow = self._workflow(workflow_id)
        state: Dict[str, Any] = dict(run_input or {})
        result: Dict[str, Any] = {
            "pack_id": self.pack_id,
            "industry": self.pack["industry"],
            "version": self.pack["version"],
            "workflow_id": workflow_id,
            "status": "running",
            "steps": [],
            "state": state,
            "kpis": {},
        }
        collector = KpiCollector(self.pack["kpis"])
        return workflow, state, result, collector

    def _context(self, workflow, step, state, run_input):
        return {
            "pack": self.pack,
            "workflow": workflow,
            "step": step,
            "agent": self._agents[step["agent"]],
            "tool": self._tools.get(step["tool"]) if step["tool"] else None,
            "state": state,
            "input": run_input,
        }

    def _apply(self, step, output, state, result, collector) -> None:
        record = {"step": step["id"], "agent": step["agent"],
                  "tool": step["tool"], "status": "completed", "output": {}}
        if output is not None:
            if not isinstance(output, dict):
                raise PackRunError(
                    "step %r: handler must return a dict or None, got %s"
                    % (step["id"], type(output).__name__), result)
            output = dict(output)
            collector.record(output.pop("kpis", None), step["id"])
            state.update(output)
            record["output"] = output
        result["steps"].append(record)

    def _fail_run(self, step, message, result, collector, cause=None):
        result["status"] = "failed"
        result["kpis"] = collector.snapshot()
        result["steps"].append({"step": step["id"], "agent": step["agent"],
                                "tool": step["tool"], "status": "failed",
                                "error": message})
        error = PackRunError(message, result)
        if cause is not None:
            raise error from cause
        raise error

    def build_graph(self, workflow_id: str,
                    run_input: Optional[Dict[str, Any]] = None) -> PackGraph:
        """Build the step graph for a workflow (nodes = steps, edges = next).

        The compiled graph's ``invoke(state)`` runs the workflow and returns
        the run result; prefer :meth:`run` / :meth:`arun` unless the graph
        interface itself is what a caller needs.
        """
        workflow = self._workflow(workflow_id)
        graph = PackGraph()
        for step in workflow["steps"]:
            graph.add_node(step["id"],
                           self._node(workflow, step, run_input or {}))
            graph.add_edge(step["id"], step["next"])
        graph.set_entry_point(workflow["steps"][0]["id"])
        return graph

    def _node(self, workflow, step, run_input):
        def node(run_state):
            # run_state carries the runner bookkeeping between nodes.
            state, result, collector = (run_state["state"], run_state["result"],
                                        run_state["collector"])
            handler = self._handler_for(step)
            if handler is None:
                self._fail_run(
                    step,
                    "step %r: no handler for tool %r / agent %r and no "
                    "default_handler" % (step["id"], step["tool"], step["agent"]),
                    result, collector)
            try:
                output = handler(self._context(workflow, step, state, run_input))
            except PackRunError:
                raise
            except Exception as exc:  # handler failure = run failure, named
                self._fail_run(step, "step %r failed: %s" % (step["id"], exc),
                               result, collector, cause=exc)
            if inspect.isawaitable(output):
                return _PendingStep(self, step, output, state, result, collector)
            self._apply_guarded(step, output, state, result, collector)
            return {}
        return node

    def _apply_guarded(self, step, output, state, result, collector) -> None:
        try:
            self._apply(step, output, state, result, collector)
        except PackRunError as exc:
            self._fail_run(step, str(exc), result, collector, cause=exc)

    def run(self, workflow_id: str,
            run_input: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        _workflow, state, result, collector = self._prepare(workflow_id, run_input)
        compiled = self.build_graph(workflow_id, run_input).compile()
        try:
            compiled.invoke({"state": state, "result": result,
                             "collector": collector})
        except PackRunError as exc:
            if not exc.result:
                exc.result = result
            raise
        result["status"] = "completed"
        result["kpis"] = collector.snapshot()
        return result

    async def arun(self, workflow_id: str,
                   run_input: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        _workflow, state, result, collector = self._prepare(workflow_id, run_input)
        compiled = self.build_graph(workflow_id, run_input).compile()
        try:
            await compiled.ainvoke({"state": state, "result": result,
                                    "collector": collector})
        except PackRunError as exc:
            if not exc.result:
                exc.result = result
            raise
        result["status"] = "completed"
        result["kpis"] = collector.snapshot()
        return result


class _PendingStep:
    """Awaitable wrapping an async handler result for one step.

    ``close()`` also closes the handler coroutine, so a sync ``invoke()``
    rejecting an async handler leaves no un-awaited coroutine behind.
    """

    def __init__(self, runner, step, awaitable, state, result, collector):
        self._runner, self._step, self._awaitable = runner, step, awaitable
        self._state, self._result, self._collector = state, result, collector

    def __await__(self):
        return self._finish().__await__()

    async def _finish(self):
        try:
            resolved = await self._awaitable
        except Exception as exc:
            self._runner._fail_run(
                self._step, "step %r failed: %s" % (self._step["id"], exc),
                self._result, self._collector, cause=exc)
        self._runner._apply_guarded(self._step, resolved, self._state,
                                    self._result, self._collector)
        return {}

    def close(self):
        close = getattr(self._awaitable, "close", None)
        if close is not None:
            close()
