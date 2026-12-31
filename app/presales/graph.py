"""Graph-interface pipeline: enrich -> score -> route.

Deviation note (same as PR #174): LangGraph is not a declared
project dependency (absent from requirements.txt), so no heavy
dependency is added. This exposes the same shape — ``add_node`` /
``add_edge`` / ``set_entry_point`` / ``compile`` and the compiled
graph's ``invoke`` — as the single seam to swap if LangGraph is
adopted later.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional

NodeFn = Callable[[Dict[str, Any]], Dict[str, Any]]


class PresalesGraph:
    def __init__(self) -> None:
        self._nodes: Dict[str, NodeFn] = {}
        self._edges: Dict[str, Optional[str]] = {}
        self._entry: Optional[str] = None

    def add_node(self, name: str, fn: NodeFn) -> "PresalesGraph":
        if name in self._nodes:
            raise ValueError("duplicate node: %s" % name)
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
            raise ValueError("entry point is not a node")
        for source, target in self._edges.items():
            if source not in self._nodes:
                raise ValueError("edge from unknown node: %s" % source)
            if target is not None and target not in self._nodes:
                raise ValueError("edge to unknown node: %s" % target)
        return CompiledPresalesGraph(self._nodes, self._edges, self._entry)


class CompiledPresalesGraph:
    def __init__(self, nodes: Dict[str, NodeFn],
                 edges: Dict[str, Optional[str]], entry: str) -> None:
        self._nodes, self._edges, self._entry = nodes, edges, entry

    def invoke(self, state: Dict[str, Any]) -> Dict[str, Any]:
        current: Optional[str] = self._entry
        seen = set()
        while current is not None:
            if current in seen:
                raise ValueError("cycle in presales graph at %s" % current)
            seen.add(current)
            state = {**state, **self._nodes[current](state)}
            current = self._edges.get(current)
        return state
