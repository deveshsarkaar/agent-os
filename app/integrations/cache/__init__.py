"""A TTL cache for the read-only research adapters.

Repeating a search or a scrape that was already paid for answers from memory
inside its TTL; a write or paid tool never does.
"""
from .research import (
    CACHE_KEY_VERSION,
    CACHEABLE_CLASSES,
    DEFAULT_MAX_ENTRIES,
    DEFAULT_TTL_SECONDS,
    FALLBACK_TTL_SECONDS,
    RESEARCH_ADAPTER_KEYS,
    CachedAdapter,
    ResearchCache,
    cache_from_env,
    cache_key,
    cached_research_adapters,
)

__all__ = [
    "CACHE_KEY_VERSION", "CACHEABLE_CLASSES", "DEFAULT_MAX_ENTRIES",
    "DEFAULT_TTL_SECONDS", "FALLBACK_TTL_SECONDS", "RESEARCH_ADAPTER_KEYS",
    "CachedAdapter", "ResearchCache", "cache_from_env", "cache_key",
    "cached_research_adapters",
]
