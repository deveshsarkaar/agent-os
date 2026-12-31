"""Audit rows for approval decisions on adapter tools.

A row names who tried what, under which approval class, against which argument
digest, and whether it ran. It never carries the arguments themselves, a
message body, an address or a credential, so a row can be written to a log or
a database as it is.

Hosts that persist approvals in their own tables pass a ``CallbackAuditSink``
whose callable writes that row; nothing in this module touches a database.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Callable, Iterable, Protocol

OUTCOMES = ("allowed", "blocked", "requested", "approved", "rejected")


@dataclass(frozen=True)
class AuditRecord:
    """One approval decision, with the arguments reduced to a digest."""

    outcome: str
    tool: str
    approval_class: str
    tenant_id: str = ""
    actor: str = ""
    reason: str = ""
    params_digest: str = ""
    grant_id: str = ""
    ts: float = field(default_factory=time.time)

    def as_dict(self) -> dict:
        return asdict(self)

    def as_json(self) -> str:
        return json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))


class AuditSink(Protocol):
    """Anything that can keep an audit row."""

    def record(self, record: AuditRecord) -> None:  # pragma: no cover - protocol
        ...


class InMemoryAuditLog:
    """Bounded in-process audit log: the default sink, and the one tests read."""

    def __init__(self, max_rows: int = 1000) -> None:
        if max_rows < 1:
            raise ValueError("max_rows must be positive")
        self._rows: deque[AuditRecord] = deque(maxlen=max_rows)
        self._lock = threading.Lock()

    def record(self, record: AuditRecord) -> None:
        with self._lock:
            self._rows.append(record)

    def rows(self) -> list[AuditRecord]:
        with self._lock:
            return list(self._rows)

    def for_tool(self, tool: str) -> list[AuditRecord]:
        return [row for row in self.rows() if row.tool == tool]

    def last(self) -> AuditRecord | None:
        with self._lock:
            return self._rows[-1] if self._rows else None

    def clear(self) -> None:
        with self._lock:
            self._rows.clear()


class CallbackAuditSink:
    """Host-owned sink: the callable writes the row wherever the host keeps them."""

    def __init__(self, write: Callable[[AuditRecord], None]) -> None:
        if not callable(write):
            raise TypeError("write must be callable")
        self._write = write

    def record(self, record: AuditRecord) -> None:
        self._write(record)


def rows_for_tool(rows: Iterable[AuditRecord], tool: str) -> list[AuditRecord]:
    """Filter an audit trail by tool name, preserving order."""
    return [row for row in rows if row.tool == tool]
