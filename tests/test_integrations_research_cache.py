"""Research cache: a repeated read is answered from memory, a write never is.

Every test here intercepts the provider request, so a cache miss that reached
the network would be counted rather than sent.
"""
from __future__ import annotations

import httpx
import pytest

from app.integrations.adapters import get_adapter
from app.integrations.cache import (
    RESEARCH_ADAPTER_KEYS,
    CachedAdapter,
    ResearchCache,
    cache_from_env,
    cache_key,
    cached_research_adapters,
)

SERPER_OK = {
    "organic": [{"title": "3BHK in Vijay Nagar", "link": "https://example.invalid/1"}],
    "places": [{"title": "Vijay Nagar", "cid": "1234567890"}],
}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(_transport, _request):
        pytest.fail("Unexpected outbound provider request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny)


def fake_http(monkeypatch, status, response):
    requests = []

    def capture(_transport, request):
        requests.append(request)
        return httpx.Response(status, json=response)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", capture)
    return requests


class Clock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def cache() -> ResearchCache:
    return ResearchCache(clock=Clock())


@pytest.fixture
def serper(monkeypatch, cache):
    monkeypatch.setenv("SERPER_API_KEY", "fake-key")
    return CachedAdapter(get_adapter("serper"), cache)


# -- read-through -------------------------------------------------------

def test_repeated_read_is_answered_from_memory(monkeypatch, cache, serper):
    requests = fake_http(monkeypatch, 200, SERPER_OK)
    params = {"query": "flats in indore"}
    first = serper.execute("serper_search", params)
    second = serper.execute("serper_search", params)
    assert len(requests) == 1
    assert second.raw == first.raw and second.reference == first.reference
    stats = cache.stats()
    assert (stats["hits"], stats["misses"], stats["stores"]) == (1, 1, 1)
    assert stats["provider_calls_saved"] == 1
    assert stats["hits_by_adapter"] == {"serper": 1}


def test_a_different_query_reaches_the_provider(monkeypatch, cache, serper):
    requests = fake_http(monkeypatch, 200, SERPER_OK)
    serper.execute("serper_search", {"query": "flats in indore"})
    serper.execute("serper_search", {"query": "flats in bhopal"})
    assert len(requests) == 2


def test_argument_order_does_not_split_the_cache(monkeypatch, cache, serper):
    requests = fake_http(monkeypatch, 200, SERPER_OK)
    serper.execute("serper_search", {"query": "flats", "country": "in"})
    serper.execute("serper_search", {"country": "in", "query": "flats"})
    assert len(requests) == 1


def test_each_action_has_its_own_entry(monkeypatch, cache, serper):
    requests = fake_http(monkeypatch, 200, SERPER_OK)
    serper.execute("serper_search", {"query": "flats in indore"})
    serper.execute("serper_places", {"query": "flats in indore"})
    assert len(requests) == 2


def test_an_expired_entry_reaches_the_provider_again(monkeypatch, cache, serper):
    requests = fake_http(monkeypatch, 200, SERPER_OK)
    params = {"query": "flats in indore"}
    serper.execute("serper_search", params)
    cache._clock.advance(cache.ttl_for("serper") + 1)
    serper.execute("serper_search", params)
    assert len(requests) == 2
    assert cache.stats()["expired"] == 1


# -- never cache a change ----------------------------------------------

def test_a_write_tool_always_reaches_the_provider(monkeypatch, cache):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:test-token")
    requests = fake_http(monkeypatch, 200, {"ok": True, "result": {"message_id": 11}})
    adapter = CachedAdapter(get_adapter("telegram"), cache)
    params = {"chat_id": 1, "text": "hi"}
    assert adapter.cacheable("telegram_send_message") is False
    adapter.execute("telegram_send_message", params)
    adapter.execute("telegram_send_message", params)
    assert len(requests) == 2
    assert cache.stats()["stores"] == 0


def test_a_paid_tool_always_reaches_the_provider(monkeypatch, cache):
    monkeypatch.setenv("HEYGEN_API_KEY", "fake-key")
    requests = fake_http(monkeypatch, 200, {"data": {"video_id": "vid_123"}})
    adapter = CachedAdapter(get_adapter("heygen"), cache)
    params = {"avatar_id": "a", "voice_id": "v", "script": "s"}
    assert adapter.cacheable("heygen_create_avatar_video") is False
    adapter.execute("heygen_create_avatar_video", params)
    adapter.execute("heygen_create_avatar_video", params)
    assert len(requests) == 2
    assert cache.stats()["stores"] == 0


def test_an_undeclared_adapter_caches_nothing():
    from app.integrations.adapters.base import Adapter

    class UndeclaredAdapter(Adapter):
        key = "undeclared_research"
        department = "lead_research"
        auth = ("UNDECLARED_API_KEY",)
        base_url = "https://example.invalid"

        def tools(self):
            return [{"name": "undeclared_research_search", "description": "Search.",
                     "input_schema": {"type": "object", "properties": {}}}]

    adapter = CachedAdapter(UndeclaredAdapter(), ResearchCache())
    assert adapter.cacheable("undeclared_research_search") is False


def test_read_adapters_are_the_six_research_ones(cache):
    wrapped = cached_research_adapters(cache)
    assert set(wrapped) == set(RESEARCH_ADAPTER_KEYS)
    assert set(RESEARCH_ADAPTER_KEYS) == {"apollo", "hunter", "serper", "firecrawl", "tavily", "exa"}
    assert all(wrapped[key].cache is cache for key in wrapped)


# -- keys and bounds ----------------------------------------------------

def test_a_key_carries_no_query_text():
    key = cache_key("hunter", "hunter_email_finder",
                    {"domain": "example.com", "first_name": "Ava", "last_name": "Jones"})
    assert "example.com" not in key and "Ava" not in key
    assert key.startswith("v1:hunter:hunter_email_finder:")
    assert cache_key("hunter", "hunter_email_finder",
                     {"last_name": "Jones", "first_name": "Ava", "domain": "example.com"}) == key


def test_cache_is_bounded(monkeypatch):
    cache = ResearchCache(max_entries=2, clock=Clock())
    monkeypatch.setenv("SERPER_API_KEY", "fake-key")
    fake_http(monkeypatch, 200, SERPER_OK)
    adapter = CachedAdapter(get_adapter("serper"), cache)
    for query in ("a", "b", "c"):
        adapter.execute("serper_search", {"query": query})
    assert len(cache) == 2
    assert cache.stats()["evictions"] == 1


def test_a_zero_ttl_caches_nothing():
    cache = ResearchCache(ttl_seconds=0)
    from app.integrations.adapters.base import AdapterResult

    cache.set("k", AdapterResult(True, "serper", "serper_search", "", {}), adapter_key="serper")
    assert len(cache) == 0
    assert cache.get("k", adapter_key="serper") is None


def test_purge_drops_expired_entries():
    clock = Clock()
    cache = ResearchCache(ttl_seconds=10, clock=clock)
    from app.integrations.adapters.base import AdapterResult

    cache.set("a", AdapterResult(True, "serper", "serper_search", "", {}), adapter_key="serper")
    clock.advance(11)
    assert cache.purge_expired() == 1
    assert len(cache) == 0


# -- configuration ------------------------------------------------------

def test_environment_sets_one_ttl_for_every_provider(monkeypatch):
    monkeypatch.setenv("RESEARCH_CACHE_TTL_SECONDS", "120")
    cache = cache_from_env()
    assert cache is not None
    assert cache.ttl_for("serper") == 120 and cache.ttl_for("apollo") == 120


def test_environment_overrides_one_provider(monkeypatch):
    monkeypatch.setenv("RESEARCH_CACHE_TTL_FIRECRAWL_SECONDS", "86400")
    cache = cache_from_env()
    assert cache is not None
    assert cache.ttl_for("firecrawl") == 86400
    assert cache.ttl_for("serper") > 0


def test_environment_can_switch_the_cache_off(monkeypatch):
    monkeypatch.setenv("RESEARCH_CACHE_DISABLED", "1")
    assert cache_from_env() is None


def test_default_ttls_are_bounded_and_positive():
    from app.integrations.cache import DEFAULT_TTL_SECONDS

    assert set(DEFAULT_TTL_SECONDS) == set(RESEARCH_ADAPTER_KEYS)
    assert all(0 < seconds <= 24 * 60 * 60 for seconds in DEFAULT_TTL_SECONDS.values())
