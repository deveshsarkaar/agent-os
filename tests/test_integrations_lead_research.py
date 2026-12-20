"""Lead research contract tests. Every HTTP request is intercepted before I/O."""
import json

import httpx
import pytest

from app.integrations.adapters import apollo, exa, firecrawl, hunter, serper, tavily
from app.integrations.adapters.base import IntegrationError, NotConfigured

ADAPTERS = [module.ADAPTER for module in (apollo, hunter, serper, firecrawl, tavily, exa)]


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


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda adapter: adapter.key)
def test_metadata_and_configuration(monkeypatch, adapter):
    assert adapter.department == "lead_research"
    tools = adapter.tools()
    assert tools and len({tool["name"] for tool in tools}) == len(tools)
    for tool in tools:
        assert tool["name"].startswith(adapter.key + "_")
        assert tool["description"]
        schema = tool["input_schema"]
        assert schema["type"] == "object" and schema["properties"]
        assert schema.get("required") or schema.get("anyOf")
        assert all(field in schema["properties"] for field in schema.get("required", []))

    for name in adapter.auth:
        monkeypatch.delenv(name, raising=False)
    assert not adapter.configured()
    for tool in tools:
        with pytest.raises(NotConfigured, match=adapter.key):
            adapter.execute(tool["name"], {})
    for name in adapter.auth:
        monkeypatch.setenv(name, "fake-key")
    assert adapter.configured()


@pytest.mark.parametrize((
    "module", "action", "params", "method", "url", "header", "auth_value", "query", "body", "response", "reference",
), [
    pytest.param(
        apollo, "apollo_people_search", {"person_titles": ["CTO", "CIO"], "person_locations": ["India"], "per_page": 5},
        "POST", "https://api.apollo.io/api/v1/mixed_people/api_search", "x-api-key", "fake-key",
        {"person_titles[]": ["CTO", "CIO"], "person_locations[]": ["India"], "per_page": ["5"]}, None,
        {"people": [{"id": "person-id"}], "total_entries": 1}, "person-id", id="apollo-people",
    ),
    pytest.param(
        apollo, "apollo_company_search", {"company_name": "Research", "organization_domains": ["example.com"]},
        "POST", "https://api.apollo.io/api/v1/mixed_companies/search", "x-api-key", "fake-key",
        {"q_organization_name": ["Research"], "q_organization_domains_list[]": ["example.com"]}, None,
        {"organizations": [{"id": "company-id"}]}, "company-id", id="apollo-company",
    ),
    pytest.param(
        hunter, "hunter_email_finder", {"domain": "example.com", "first_name": "Ava", "last_name": "Jones"},
        "GET", "https://api.hunter.io/v2/email-finder", "X-API-KEY", "fake-key",
        {"domain": ["example.com"], "first_name": ["Ava"], "last_name": ["Jones"]}, None,
        {"data": {"email": "ava@example.com", "score": 91}}, "", id="hunter-finder",
    ),
    pytest.param(
        hunter, "hunter_email_verifier", {"email": "ava@example.com"},
        "GET", "https://api.hunter.io/v2/email-verifier", "X-API-KEY", "fake-key", {"email": ["ava@example.com"]}, None,
        {"data": {"email": "ava@example.com", "status": "invalid"}}, "", id="hunter-verifier-invalid-address",
    ),
    pytest.param(
        serper, "serper_search", {"query": "IT services", "country": "IN", "language": "en"},
        "POST", "https://google.serper.dev/search", "X-API-KEY", "fake-key", {},
        {"q": "IT services", "gl": "in", "hl": "en"},
        {"organic": [{"link": "https://example.com"}]}, "", id="serper-search",
    ),
    pytest.param(
        serper, "serper_places", {"query": "IT services near Dewas"},
        "POST", "https://google.serper.dev/places", "X-API-KEY", "fake-key", {},
        {"q": "IT services near Dewas"}, {"places": [{"cid": "123", "placeId": "place-id"}]}, "place-id",
        id="serper-places",
    ),
    pytest.param(
        firecrawl, "firecrawl_scrape", {"url": "https://example.com/company"},
        "POST", "https://api.firecrawl.dev/v2/scrape", "Authorization", "Bearer fake-key", {},
        {"url": "https://example.com/company", "formats": ["markdown"], "timeout": 12000},
        {"success": True, "data": {"markdown": "# Company", "metadata": {"statusCode": 200}}}, "", id="firecrawl-scrape",
    ),
    pytest.param(
        firecrawl, "firecrawl_search", {"query": "IT services", "limit": 3},
        "POST", "https://api.firecrawl.dev/v2/search", "Authorization", "Bearer fake-key", {},
        {"query": "IT services", "limit": 3, "sources": ["web"], "lane": "instant"},
        {"success": True, "data": {"web": []}, "id": "search-id"}, "search-id", id="firecrawl-search",
    ),
    pytest.param(
        tavily, "tavily_search", {"query": "IT services", "max_results": 2},
        "POST", "https://api.tavily.com/search", "Authorization", "Bearer fake-key", {},
        {"query": "IT services", "search_depth": "basic", "max_results": 2},
        {"results": [], "request_id": "tavily-id"}, "tavily-id", id="tavily-search",
    ),
    pytest.param(
        exa, "exa_search", {"query": "IT services", "num_results": 4},
        "POST", "https://api.exa.ai/search", "x-api-key", "fake-key", {},
        {"query": "IT services", "type": "neural", "numResults": 4},
        {"results": [{"id": "https://example.com"}], "requestId": "exa-id"}, "exa-id", id="exa-search",
    ),
])
def test_provider_request_and_response(
    monkeypatch, module, action, params, method, url, header, auth_value, query, body, response, reference,
):
    adapter = module.ADAPTER
    monkeypatch.setenv(adapter.auth[0], "fake-key")
    requests = fake_http(monkeypatch, 200, response)
    result = adapter.execute(action, params)
    assert len(requests) == 1
    request = requests[0]
    assert request.method == method
    assert str(request.url.copy_with(query=None)) == url
    assert request.headers[header] == auth_value
    assert dict((key, request.url.params.get_list(key)) for key in request.url.params) == query
    assert "fake-key" not in str(request.url)
    assert (json.loads(request.content) if request.content else None) == body
    assert result.ok is True
    assert result.provider == adapter.key and result.action == action
    assert result.raw == response and result.reference == reference


@pytest.mark.parametrize(("adapter", "action", "params", "response"), [
    (apollo.ADAPTER, "apollo_people_search", {"person_titles": ["CTO"]}, {"people": []}),
    (serper.ADAPTER, "serper_search", {"query": "business"}, {"organic": []}),
    (hunter.ADAPTER, "hunter_email_finder", {"domain": "example.com", "first_name": "A", "last_name": "B"},
     {"data": {"email": None}}),
    (firecrawl.ADAPTER, "firecrawl_search", {"query": "business"}, {"success": True, "data": {"web": []}}),
])
def test_confirmed_empty_result_has_no_fabricated_reference(monkeypatch, adapter, action, params, response):
    monkeypatch.setenv(adapter.auth[0], "fake-key")
    fake_http(monkeypatch, 200, response)
    result = adapter.execute(action, params)
    assert result.ok and result.reference == "" and result.raw == response


@pytest.mark.parametrize(("adapter", "action", "params", "status", "response", "reason"), [
    (apollo.ADAPTER, "apollo_people_search", {"person_titles": ["CTO"]}, 200, {"total_entries": 7}, "invalid search"),
    (hunter.ADAPTER, "hunter_email_verifier", {"email": "a@example.com"}, 202, {}, "HTTP 202 verification pending"),
    (hunter.ADAPTER, "hunter_email_verifier", {"email": "a@example.com"}, 200, {"data": {}}, "invalid email lookup"),
    (serper.ADAPTER, "serper_places", {"query": "business"}, 200, {"message": "error"}, "invalid search"),
    (firecrawl.ADAPTER, "firecrawl_search", {"query": "business"}, 200, {"success": False}, "did not confirm success"),
    (firecrawl.ADAPTER, "firecrawl_scrape", {"url": "https://example.com"}, 200,
     {"success": True, "data": {"markdown": "Denied", "metadata": {"statusCode": 403}}}, "target returned HTTP 403"),
    (tavily.ADAPTER, "tavily_search", {"query": "business"}, 429, {"detail": "fake-key"}, "HTTP 429"),
    (exa.ADAPTER, "exa_search", {"query": "business"}, 200, {"requestId": "exa-id"}, "invalid search"),
])
def test_provider_errors_are_not_success_or_secret_bearing(monkeypatch, adapter, action, params, status, response, reason):
    monkeypatch.setenv(adapter.auth[0], "fake-key")
    requests = fake_http(monkeypatch, status, response)
    with pytest.raises(IntegrationError, match=reason) as error:
        adapter.execute(action, params)
    assert len(requests) == 1
    assert "fake-key" not in str(error.value)


@pytest.mark.parametrize("url", [
    "file:///tmp/private", "http://localhost", "http://127.0.0.1", "http://[::1]", "https://host.internal",
    "https://user:secret@example.com", "http://169.254.169.254", "https://example.com:8443", "https://example.com\\path",
])
def test_firecrawl_rejects_nonpublic_target_without_http(monkeypatch, url):
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fake-key")
    with pytest.raises(IntegrationError, match="public HTTP or HTTPS URL"):
        firecrawl.ADAPTER.execute("firecrawl_scrape", {"url": url})


def test_apollo_rejects_missing_filters(monkeypatch):
    monkeypatch.setenv("APOLLO_API_KEY", "fake-key")
    with pytest.raises(IntegrationError, match="search filter is required"):
        apollo.ADAPTER.execute("apollo_company_search", {"per_page": 10})
