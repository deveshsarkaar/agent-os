"""Graph interface for presales flows.

Deviation note: LangGraph is not a declared dependency of this repo
(it is absent from requirements.txt; ``app/graph.py`` imports it but
nothing declares it), so this module does not add or import it.  It
implements the same small interface the pack engine (PR #174,
``app/packs/engine.py``) uses -- ``add_node`` / ``add_edge`` /
``set_entry_point`` / ``compile()`` -> ``invoke(state)`` /
``ainvoke(state)``, with ``END = None`` as the terminal edge target --
so a presales flow can move onto either engine unchanged.
"""
from __future__ import annotations

import inspect
from typing import Any, Callable, Dict, List, Optional

END = None  # terminal edge target, mirroring PR #174's pack engine


class PresalesGraphError(RuntimeError):
    """Graph definition or execution error."""


class PresalesGraph:
    """Nodes + edges + entry point, compiled to an invokable graph."""

    def __init__(self) -> None:
        self._nodes: Dict[str, Callable] = {}
        self._edges: Dict[str, Optional[str]] = {}
        self._entry: Optional[str] = None

    def add_node(self, name: str, fn: Callable) -> "PresalesGraph":
        if name in self._nodes:
            raise PresalesGraphError("graph: duplicate node %r" % name)
        self._nodes[name] = fn
        return self

    def add_edge(self, source: str, target: Optional[str]) -> "PresalesGraph":
        self._edges[source] = target
        return self

    def set_entry_point(self, name: str) -> "PresalesGraph":
        self._entry = name
        return self

    def compile(self) -> "CompiledPresalesGraph":
        if self._entry is None or self._entry not in self._nodes:
            raise PresalesGraphError(
                "graph: entry point %r is not a node" % (self._entry,))
        for source, target in self._edges.items():
            if source not in self._nodes:
                raise PresalesGraphError(
                    "graph: edge from unknown node %r" % source)
            if target is not None and target not in self._nodes:
                raise PresalesGraphError(
                    "graph: edge to unknown node %r" % target)
        return CompiledPresalesGraph(
            dict(self._nodes), dict(self._edges), self._entry)


class CompiledPresalesGraph:
    def __init__(self, nodes, edges, entry):
        self._nodes, self._edges, self._entry = nodes, edges, entry

    def _order(self) -> List[str]:
        order, seen, current = [], set(), self._entry
        while current is not None:
            if current in seen:
                raise PresalesGraphError("graph: cycle at node %r" % current)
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
                raise PresalesGraphError(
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
