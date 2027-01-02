"""TTL cache for the read-only research adapters.

Apollo, Hunter, Serper, Firecrawl, Tavily and Exa bill per call, and a lead
workflow repeats the same call: one company page scraped for every contact at
it, one keyword searched for every locality, one address verified again on the
next run. This cache answers a repeated read from memory for a bounded time,
so the same question is paid for once.

Only ``read`` tools are cached. A ``write`` or ``paid`` tool always reaches the
provider, because its whole purpose is to change something there, and a cached
success would hide a second send that never happened.

Nothing here persists: a restart empties the cache, which costs money at worst
and never answers with stale data beyond its TTL.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..adapters.base import Adapter, AdapterResult
from ..adapters.manifest import build_manifest

RESEARCH_ADAPTER_KEYS = ("apollo", "hunter", "serper", "firecrawl", "tavily", "exa")

#: Seconds a provider's read result stays answerable from memory.
DEFAULT_TTL_SECONDS: dict[str, int] = {
    "apollo": 6 * 60 * 60,      # a page of search results costs credits; indexes move slowly
    "hunter": 12 * 60 * 60,     # a found or verified address rarely changes within a day
    "serper": 6 * 60 * 60,      # SERP results drift inside a day
    "firecrawl": 24 * 60 * 60,  # a scraped page is stable for a day
    "tavily": 12 * 60 * 60,
    "exa": 12 * 60 * 60,
}

FALLBACK_TTL_SECONDS = 6 * 60 * 60
DEFAULT_MAX_ENTRIES = 2048
CACHE_KEY_VERSION = "v1"
CACHEABLE_CLASSES = ("read",)

_TRUE = ("1", "true", "yes", "on")


def _digest(params: Mapping[str, Any]) -> str:
    """Stable digest of one call's arguments; key order does not change it."""
    if not isinstance(params, Mapping):
        raise ValueError("arguments must be an object")
    try:
        canonical = json.dumps(
            dict(params), sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
    except (TypeError, ValueError):
        raise ValueError("arguments are not canonical JSON") from None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def cache_key(adapter_key: str, action: str, params: Mapping[str, Any]) -> str:
    """Return the cache key for one adapter call.

    The key carries the adapter, the action and a digest of the arguments, so
    a query string or an email address is never stored as a key.
    """
    return f"{CACHE_KEY_VERSION}:{adapter_key}:{action}:{_digest(params)}"


@dataclass(frozen=True)
class _Entry:
    value: AdapterResult
    adapter_key: str
    stored_at: float
    expires_at: float


class ResearchCache:
    """A bounded, thread-safe TTL cache of successful read results."""

    def __init__(
        self,
        *,
        ttl_seconds: float | None = None,
        ttl_by_adapter: Mapping[str, float] | None = None,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        if ttl_seconds is not None and ttl_seconds < 0:
            raise ValueError("ttl_seconds must not be negative")
        self.max_entries = max_entries
        self._ttl_seconds = ttl_seconds
        self._ttl_by_adapter = dict(ttl_by_adapter or {})
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0
        self._stores = 0
        self._expired = 0
        self._evictions = 0
        self._hits_by_adapter: dict[str, int] = {}

    # -- tuning ---------------------------------------------------------
    def ttl_for(self, adapter_key: str) -> float:
        if adapter_key in self._ttl_by_adapter:
            return float(self._ttl_by_adapter[adapter_key])
        if self._ttl_seconds is not None:
            return float(self._ttl_seconds)
        return float(DEFAULT_TTL_SECONDS.get(adapter_key, FALLBACK_TTL_SECONDS))

    # -- cache ----------------------------------------------------------
    def get(self, key: str, *, adapter_key: str = "") -> AdapterResult | None:
        """Return a live cached result, or None and count a miss."""
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None
            if entry.expires_at <= now:
                del self._entries[key]
                self._expired += 1
                self._misses += 1
                return None
            self._hits += 1
            provider = adapter_key or entry.adapter_key
            self._hits_by_adapter[provider] = self._hits_by_adapter.get(provider, 0) + 1
            return entry.value

    def set(
        self, key: str, value: AdapterResult, *, adapter_key: str = "",
        ttl_seconds: float | None = None,
    ) -> None:
        """Store one successful result under its TTL."""
        ttl = self.ttl_for(adapter_key) if ttl_seconds is None else float(ttl_seconds)
        if ttl <= 0:
            return
        now = self._clock()
        with self._lock:
            if len(self._entries) >= self.max_entries and key not in self._entries:
                self._evict_locked()
            self._entries[key] = _Entry(
                value=value, adapter_key=adapter_key, stored_at=now, expires_at=now + ttl,
            )
            self._stores += 1

    def purge_expired(self) -> int:
        """Drop every entry past its TTL and return how many were dropped."""
        now = self._clock()
        with self._lock:
            stale = [key for key, entry in self._entries.items() if entry.expires_at <= now]
            for key in stale:
                del self._entries[key]
            self._expired += len(stale)
            return len(stale)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _evict_locked(self) -> None:
        # The entry that would expire first is the least useful to keep.
        oldest = min(self._entries.items(), key=lambda item: item[1].expires_at)
        del self._entries[oldest[0]]
        self._evictions += 1

    def stats(self) -> dict[str, Any]:
        """Counters a host can report: what the cache answered and what it saved."""
        with self._lock:
            return {
                "entries": len(self._entries),
                "hits": self._hits,
                "misses": self._misses,
                "stores": self._stores,
                "expired": self._expired,
                "evictions": self._evictions,
                "provider_calls_saved": sum(self._hits_by_adapter.values()),
                "hits_by_adapter": dict(self._hits_by_adapter),
            }


def _approval_classes(adapter: Adapter) -> dict[str, str]:
    """Read the adapter's tool classes from its manifest.

    An adapter whose manifest cannot be built (undeclared, or drifted from the
    tools it publishes) caches nothing rather than guessing which of its tools
    are safe to answer from memory.
    """
    try:
        manifest = build_manifest(adapter)
    except (KeyError, ValueError):
        return {}
    return {tool["name"]: tool["approval_class"] for tool in manifest["tools"]}


class CachedAdapter:
    """A read-through cache in front of one adapter. Never caches a write."""

    def __init__(
        self, adapter: Adapter, cache: ResearchCache, *, ttl_seconds: float | None = None,
    ) -> None:
        self.adapter = adapter
        self.cache = cache
        self._ttl_seconds = ttl_seconds
        self._classes = _approval_classes(adapter)

    # -- adapter surface ------------------------------------------------
    @property
    def key(self) -> str:
        return self.adapter.key

    @property
    def department(self) -> str:
        return self.adapter.department

    @property
    def auth(self) -> tuple[str, ...]:
        return tuple(self.adapter.auth)

    @property
    def base_url(self) -> str:
        return self.adapter.base_url

    def configured(self) -> bool:
        return self.adapter.configured()

    def tools(self) -> list[dict]:
        return self.adapter.tools()

    def cacheable(self, action: str) -> bool:
        """True only for a published read tool of this adapter."""
        return self._classes.get(action) in CACHEABLE_CLASSES

    def execute(self, action: str, params: dict) -> AdapterResult:
        if not self.cacheable(action):
            return self.adapter.execute(action, params)
        key = cache_key(self.key, action, params)
        cached = self.cache.get(key, adapter_key=self.key)
        if cached is not None:
            return cached
        result = self.adapter.execute(action, params)
        self.cache.set(key, result, adapter_key=self.key, ttl_seconds=self._ttl_seconds)
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self.adapter, name)


def cached_research_adapters(
    cache: ResearchCache | None = None,
) -> dict[str, CachedAdapter]:
    """Wrap the six research adapters in one shared cache, keyed by adapter."""
    from ..adapters import get_adapter

    shared = cache if cache is not None else ResearchCache()
    wrapped: dict[str, CachedAdapter] = {}
    for key in RESEARCH_ADAPTER_KEYS:
        adapter = get_adapter(key)
        if adapter is not None:
            wrapped[key] = CachedAdapter(adapter, shared)
    return wrapped


def _env_ttl(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value >= 0 else None


def cache_from_env() -> ResearchCache | None:
    """Build the cache the environment asks for, or None when it is switched off.

    ``RESEARCH_CACHE_DISABLED`` switches it off. ``RESEARCH_CACHE_TTL_SECONDS``
    sets one TTL for every provider and ``RESEARCH_CACHE_TTL_<ADAPTER>_SECONDS``
    overrides one, e.g. ``RESEARCH_CACHE_TTL_FIRECRAWL_SECONDS=86400``.
    ``RESEARCH_CACHE_MAX_ENTRIES`` bounds the cache.
    """
    if os.getenv("RESEARCH_CACHE_DISABLED", "").strip().lower() in _TRUE:
        return None
    ttl_by_adapter: dict[str, float] = {}
    for key in RESEARCH_ADAPTER_KEYS:
        value = _env_ttl(f"RESEARCH_CACHE_TTL_{key.upper()}_SECONDS")
        if value is not None:
            ttl_by_adapter[key] = value
    max_entries = _env_ttl("RESEARCH_CACHE_MAX_ENTRIES")
    return ResearchCache(
        ttl_seconds=_env_ttl("RESEARCH_CACHE_TTL_SECONDS"),
        ttl_by_adapter=ttl_by_adapter,
        max_entries=int(max_entries) if max_entries else DEFAULT_MAX_ENTRIES,
    )
