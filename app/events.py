"""In-process event bus. The dashboard is a pure listener: it never invents activity."""
import asyncio
import time
import uuid
from typing import Any, Dict, List, Set


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue] = set()
        self._history: List[Dict[str, Any]] = []

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    async def publish(self, kind: str, payload: Dict[str, Any]) -> None:
        event = {"id": uuid.uuid4().hex, "ts": time.time(), "kind": kind, "payload": payload}
        self._history.append(event)
        del self._history[:-500]
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    @property
    def history(self) -> List[Dict[str, Any]]:
        return list(self._history)


bus = EventBus()
