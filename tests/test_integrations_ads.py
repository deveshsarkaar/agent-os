"""Lead-ad and ads-keyword contract tests. Every HTTP request is intercepted before I/O."""

import hashlib
import hmac
import json
import time

import httpx
import pytest

from app.integrations.adapters import google_ads as google_ads_module
from app.integrations.adapters import meta_lead_ads as meta_lead_ads_module
from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.google_ads import ADAPTER as GOOGLE_ADS
from app.integrations.adapters.meta_lead_ads import ADAPTER as META_LEAD_ADS
from app.integrations.adapters.serper import ADAPTER as SERPER
from app.integrations.webhook_security import ReplayGuard

_FAKE = "example-credential-only"
_VERIFY = "example-verify-only"
_ADAPTERS = (META_LEAD_ADS, GOOGLE_ADS, SERPER)
_HASHED = "8E621E3D0368631D263D07A351FA8D34FBA0D17C15FBCDEC11A5F58008D022A0"
_CONVERSION = {
    "operating_account_id": "1234567890",
    "conversion_action_id": "987654321",
    "event_timestamp": "2026-12-31T10:15:00+05:30",
    "transaction_id": "lead-42",
    "gclid": "GCLID_1",
    "conversion_value": 2500,
    "currency": "INR",
}
_WEBHOOK = {
    "object": "page",
    "entry": [{
        "id": "153125381133",
        "time": 1438292065,
        "changes": [
            {"field": "leadgen", "value": {
                "leadgen_id": "123123123123", "page_id": "153125381133",
                "form_id": "9876543210", "adgroup_id": "555", "ad_id": "666", "created_time": 1440120384,
            }},
            {"field": "leadgen", "value": {
                "leadgen_id": "123123123123", "page_id": "153125381133", "form_id": "9876543210",
            }},
            {"field": "feed", "value": {"item": "ignore"}},
        ],
    }],
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny_outbound(_transport, _request):
        pytest.fail("Unexpected outbound HTTP request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_outbound)
    for adapter in _ADAPTERS:
        for name in adapter.auth:
            monkeypatch.delenv(name, raising=False)
    for name in ("META_LEAD_VERIFY_TOKEN", "META_APP_SECRET", "GOOGLE_ADS_LEAD_FORM_KEY"):
        monkeypatch.delenv(name, raising=False)
    # A delivery ledger per test, so one test's leads never dedupe another's.
    monkeypatch.setattr(meta_lead_ads_module, "_DELIVERIES", ReplayGuard())
    monkeypatch.setattr(meta_lead_ads_module, "_SEEN_LEADS", ReplayGuard())
    monkeypatch.setattr(google_ads_module, "_SEEN_LEADS", ReplayGuard())


@pytest.fixture
def respond(monkeypatch):
    def setup(adapter, *replies):
        for name in adapter.auth:
            monkeypatch.setenv(name, _FAKE)
        monkeypatch.setenv("META_LEAD_VERIFY_TOKEN", _VERIFY)
        seen = []

        def handle(_transport, request):
            index = len(seen)
            seen.append(request)
            assert index < len(replies), "Unexpected extra outbound request"
            return httpx.Response(request=request, **replies[index])

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
        return seen

    return setup


@pytest.mark.parametrize("adapter", _ADAPTERS, ids=[adapter.key for adapter in _ADAPTERS])
def test_schema_and_missing_configuration(adapter, monkeypatch):
    tools = adapter.tools()
    assert adapter.department == "lead_research"
    assert tools and len({item["name"] for item in tools}) == len(tools)
    assert not adapter.configured()
    for item in tools:
        assert item["name"].startswith(adapter.key + "_")
        assert item["description"]
        schema = item["input_schema"]
        assert schema["type"] == "object"
        assert set(schema["required"]).issubset(schema["properties"])
        assert all(field["type"] for field in schema["properties"].values())
        json.dumps(schema, allow_nan=False)
        with pytest.raises(NotConfigured, match=adapter.key):
            adapter.execute(item["name"], {})
    for name in adapter.auth:
        monkeypatch.setenv(name, _FAKE)
    assert adapter.configured()


def test_webhook_handshake_echoes_the_challenge_without_http(respond):
    seen = respond(META_LEAD_ADS)
    result = META_LEAD_ADS.execute(
        "meta_lead_ads_verify_webhook",
        {"mode": "subscribe", "verify_token": _VERIFY, "challenge": "1158201444"},
    )
    assert not seen
    assert result.ok and result.reference == "1158201444"
    assert _VERIFY not in repr(result)


@pytest.mark.parametrize("params, reason", [
    ({"mode": "subscribe", "verify_token": "wrong", "challenge": "1"}, "token mismatch"),
    ({"mode": "unsubscribe", "verify_token": _VERIFY, "challenge": "1"}, "unsupported webhook mode"),
    ({"mode": "subscribe", "verify_token": _VERIFY, "challenge": "not-a-number"}, "invalid webhook verification"),
])
def test_webhook_handshake_rejects_mismatches(respond, params, reason):
    seen = respond(META_LEAD_ADS)
    with pytest.raises(IntegrationError, match=reason) as error:
        META_LEAD_ADS.execute("meta_lead_ads_verify_webhook", params)
    assert not seen
    assert _VERIFY not in str(error.value)


def test_parse_webhook_dedupes_and_normalizes_leads(respond):
    seen = respond(META_LEAD_ADS)
    result = META_LEAD_ADS.execute("meta_lead_ads_parse_webhook", {"payload": _WEBHOOK})
    assert not seen
    assert result.ok and result.reference == ""
    assert result.raw == {"count": 1, "leads": [{
        "lead_id": "123123123123",
        "dedupe_key": "meta_lead:123123123123",
        "page_id": "153125381133",
        "form_id": "9876543210",
        "ad_id": "666",
        "adgroup_id": "555",
        "created_time": 1440120384,
    }]}


@pytest.mark.parametrize("payload", [
    {},
    {"object": "instagram", "entry": []},
    {"object": "page", "entry": "nope"},
    {"object": "page", "entry": [{"changes": [{"field": "leadgen", "value": {"leadgen_id": "../x"}}]}]},
    {"object": "page", "entry": [{"changes": [{"field": "leadgen", "value": {}}]}]},
])
def test_parse_webhook_rejects_malformed_payloads(respond, payload):
    seen = respond(META_LEAD_ADS)
    with pytest.raises(IntegrationError, match="meta_lead_ads"):
        META_LEAD_ADS.execute("meta_lead_ads_parse_webhook", {"payload": payload})
    assert not seen


def test_get_lead_returns_named_fields(respond):
    seen = respond(META_LEAD_ADS, {"status_code": 200, "json": {
        "id": "123123123123",
        "created_time": "2026-12-30T08:49:14+0000",
        "form_id": "9876543210",
        "ad_id": "666",
        "is_organic": False,
        "platform": "mobile",
        "field_data": [
            {"name": "full_name", "values": ["Asha Rao"]},
            {"name": "email", "values": ["asha@example.com"]},
            {"name": "selected_dealer", "values": ["99213450", "99213451"]},
        ],
    }})
    result = META_LEAD_ADS.execute("meta_lead_ads_get_lead", {"lead_id": "123123123123"})
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "GET"
    assert request.url.host == "graph.facebook.com"
    assert request.url.path == "/v26.0/123123123123"
    assert request.headers["Authorization"] == f"Bearer {_FAKE}"
    assert "fields" in dict(request.url.params)
    assert _FAKE not in str(request.url)
    assert result.ok and result.reference == "123123123123"
    assert result.raw["dedupe_key"] == "meta_lead:123123123123"
    assert result.raw["fields"] == {
        "full_name": "Asha Rao",
        "email": "asha@example.com",
        "selected_dealer": ["99213450", "99213451"],
    }


@pytest.mark.parametrize("reply", [
    {"status_code": 200, "json": {"id": "999", "field_data": []}},
    {"status_code": 200, "json": {"error": {"message": _FAKE}}},
    {"status_code": 400, "json": {"error": {"message": _FAKE}}},
])
def test_get_lead_never_reports_unconfirmed_success(respond, reply):
    respond(META_LEAD_ADS, reply)
    with pytest.raises(IntegrationError, match="meta_lead_ads") as error:
        META_LEAD_ADS.execute("meta_lead_ads_get_lead", {"lead_id": "123123123123"})
    assert _FAKE not in str(error.value)


def test_google_ads_ingest_sends_one_conversion_to_the_data_manager_api(respond):
    seen = respond(GOOGLE_ADS, {"status_code": 200, "json": {"requestId": "request-1"}})
    result = GOOGLE_ADS.execute("google_ads_ingest_lead_conversion", _CONVERSION)
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert request.url.host == "datamanager.googleapis.com"
    assert request.url.path == "/v1/events:ingest"
    assert request.headers["Authorization"] == f"Bearer {_FAKE}"
    assert _FAKE not in str(request.url)
    assert json.loads(request.content) == {
        "destinations": [{
            "operatingAccount": {"accountType": "GOOGLE_ADS", "accountId": "1234567890"},
            "loginAccount": {"accountType": "GOOGLE_ADS", "accountId": "1234567890"},
            "productDestinationId": "987654321",
        }],
        "encoding": "HEX",
        "events": [{
            "eventTimestamp": "2026-12-31T10:15:00+05:30",
            "eventSource": "WEB",
            "adIdentifiers": {"gclid": "GCLID_1"},
            "transactionId": "lead-42",
            "conversionValue": 2500.0,
            "currency": "INR",
        }],
        "validateOnly": False,
    }
    assert result.ok and result.reference == "request-1"


def test_google_ads_hashed_identifiers_and_dry_run(respond):
    seen = respond(GOOGLE_ADS, {"status_code": 200, "json": {"requestId": "request-2", "fieldWarnings": []}})
    result = GOOGLE_ADS.execute("google_ads_ingest_lead_conversion", {
        "operating_account_id": "1234567890",
        "login_account_id": "0987654321",
        "conversion_action_id": "987654321",
        "event_timestamp": "2026-12-31T04:45:00Z",
        "hashed_email": _HASHED.lower(),
        "event_source": "PHONE",
        "validate_only": True,
    })
    body = json.loads(seen[0].content)
    assert body["destinations"][0]["loginAccount"]["accountId"] == "0987654321"
    assert body["validateOnly"] is True
    assert body["events"][0] == {
        "eventTimestamp": "2026-12-31T04:45:00Z",
        "eventSource": "PHONE",
        "userData": {"userIdentifiers": [{"hashed_email": _HASHED.lower()}]},
    }
    assert result.ok and result.reference == "request-2"


@pytest.mark.parametrize("override", [
    {"operating_account_id": "12345"},
    {"conversion_action_id": "../987654321"},
    {"event_timestamp": "2026-12-31 10:15:00"},
    {"event_timestamp": "2026-12-31T10:15:00"},
    {"gclid": " GCLID_1"},
    {"hashed_email": "not-a-hash"},
    {"conversion_value": -1},
    {"currency": "rupees"},
    {"event_source": "TELEPATHY"},
    {"validate_only": "yes"},
])
def test_google_ads_rejects_invalid_input_without_sending(respond, override):
    seen = respond(GOOGLE_ADS)
    with pytest.raises(IntegrationError, match="google_ads"):
        GOOGLE_ADS.execute("google_ads_ingest_lead_conversion", {**_CONVERSION, **override})
    assert not seen


def test_google_ads_requires_an_identifier(respond):
    seen = respond(GOOGLE_ADS)
    params = {key: value for key, value in _CONVERSION.items() if key != "gclid"}
    with pytest.raises(IntegrationError, match="identifier is required"):
        GOOGLE_ADS.execute("google_ads_ingest_lead_conversion", params)
    assert not seen


@pytest.mark.parametrize("reply", [
    {"status_code": 200, "json": {}},
    {"status_code": 200, "json": {"error": {"message": _FAKE}}},
    {"status_code": 403, "json": {"error": {"message": _FAKE}}},
])
def test_google_ads_never_reports_unconfirmed_success(respond, reply):
    respond(GOOGLE_ADS, reply)
    with pytest.raises(IntegrationError, match="google_ads") as error:
        GOOGLE_ADS.execute("google_ads_ingest_lead_conversion", _CONVERSION)
    assert _FAKE not in str(error.value)


def test_serper_locality_keywords_returns_structured_ideas(respond):
    seen = respond(SERPER, {"status_code": 200, "json": {
        "relatedSearches": [{"query": "flats in Vijay Nagar Indore"}],
        "peopleAlsoAsk": [{"question": "Is Vijay Nagar good to live in?"}],
        "places": [{"title": "Propvance Realty", "address": "Vijay Nagar, Indore"}],
        "organic": [{"title": "3 BHK in Vijay Nagar"}, {"title": ""}],
    }})
    result = SERPER.execute("serper_locality_keywords", {
        "keyword": "3 bhk flats", "locality": "Vijay Nagar Indore", "country": "IN", "language": "en",
    })
    request = seen[0]
    assert request.url.path == "/search"
    assert request.headers["X-API-KEY"] == _FAKE
    assert json.loads(request.content) == {"q": "3 bhk flats in Vijay Nagar Indore", "gl": "in", "hl": "en"}
    assert result.ok and result.reference == ""
    assert result.raw == {
        "query": "3 bhk flats in Vijay Nagar Indore",
        "related_searches": ["flats in Vijay Nagar Indore"],
        "questions": ["Is Vijay Nagar good to live in?"],
        "local_businesses": [{"name": "Propvance Realty", "address": "Vijay Nagar, Indore"}],
        "page_titles": ["3 BHK in Vijay Nagar"],
    }


@pytest.mark.parametrize("params", [
    {"keyword": "  ", "locality": "Indore"},
    {"keyword": "flats", "locality": ""},
    {"keyword": "flats", "locality": "Indore", "country": "IND"},
])
def test_serper_locality_keywords_validates_input(respond, params):
    seen = respond(SERPER)
    with pytest.raises(IntegrationError, match="serper"):
        SERPER.execute("serper_locality_keywords", params)
    assert not seen


def test_serper_locality_keywords_rejects_malformed_response(respond):
    respond(SERPER, {"status_code": 200, "json": {"relatedSearches": "not-a-list"}})
    with pytest.raises(IntegrationError, match="invalid relatedSearches"):
        SERPER.execute("serper_locality_keywords", {"keyword": "flats", "locality": "Indore"})


# -------------------------------------------------- Meta leadgen signed deliveries

_APP_SECRET = "example-app-secret-only"


def _leadgen_body(leadgen_id="123123123123", *, entry_time=None):
    payload = {
        "object": "page",
        "entry": [{
            "id": "153125381133",
            "time": int(time.time()) if entry_time is None else int(entry_time),
            "changes": [{"field": "leadgen", "value": {
                "leadgen_id": leadgen_id,
                "page_id": "153125381133",
                "form_id": "9876543210",
                "ad_id": "666",
                "adgroup_id": "555",
                "created_time": 1440120384,
            }}],
        }],
    }
    return json.dumps(payload, separators=(",", ":"))


def _hub_headers(body, secret=_APP_SECRET):
    digest = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": "sha256=" + digest}


def test_ingest_delivery_verifies_the_signature_and_flags_a_repeat(respond, monkeypatch):
    seen = respond(META_LEAD_ADS)
    monkeypatch.setenv("META_APP_SECRET", _APP_SECRET)
    body = _leadgen_body()
    params = {"raw_body": body, "headers": _hub_headers(body)}
    first = META_LEAD_ADS.execute("meta_lead_ads_ingest_delivery", params)
    assert not seen
    assert first.ok and first.reference == "meta_lead:123123123123"
    assert first.raw["duplicate_delivery"] is False
    assert (first.raw["count"], first.raw["duplicate_count"]) == (1, 0)
    assert first.raw["leads"] == [{
        "lead_id": "123123123123",
        "dedupe_key": "meta_lead:123123123123",
        "page_id": "153125381133",
        "form_id": "9876543210",
        "ad_id": "666",
        "adgroup_id": "555",
        "created_time": 1440120384,
        "duplicate": False,
    }]
    resent = META_LEAD_ADS.execute("meta_lead_ads_ingest_delivery", params)
    assert resent.raw["duplicate_delivery"] is True
    assert resent.raw["count"] == 0 and resent.raw["leads"] == []
    assert _APP_SECRET not in repr(resent)


def test_ingest_delivery_flags_a_lead_seen_in_another_delivery(respond, monkeypatch):
    respond(META_LEAD_ADS)
    monkeypatch.setenv("META_APP_SECRET", _APP_SECRET)
    first_body = _leadgen_body()
    META_LEAD_ADS.execute(
        "meta_lead_ads_ingest_delivery",
        {"raw_body": first_body, "headers": _hub_headers(first_body)},
    )
    second_body = _leadgen_body(entry_time=time.time() - 30)
    assert second_body != first_body
    result = META_LEAD_ADS.execute(
        "meta_lead_ads_ingest_delivery",
        {"raw_body": second_body, "headers": _hub_headers(second_body)},
    )
    assert result.raw["duplicate_delivery"] is False
    assert (result.raw["count"], result.raw["duplicate_count"]) == (0, 1)
    assert result.raw["leads"][0]["duplicate"] is True


@pytest.mark.parametrize(("headers", "reason"), [
    ({}, "missing_signature"),
    ({"X-Hub-Signature-256": "sha256=" + "a" * 64}, "bad_signature"),
    ({"X-Hub-Signature-256": "md5=" + "a" * 32}, "unsupported_signature"),
])
def test_ingest_delivery_rejects_bad_signatures(respond, monkeypatch, headers, reason):
    seen = respond(META_LEAD_ADS)
    monkeypatch.setenv("META_APP_SECRET", _APP_SECRET)
    with pytest.raises(IntegrationError, match=reason) as error:
        META_LEAD_ADS.execute(
            "meta_lead_ads_ingest_delivery",
            {"raw_body": _leadgen_body(), "headers": headers},
        )
    assert not seen
    assert _APP_SECRET not in str(error.value)


def test_ingest_delivery_rejects_a_stale_delivery(respond, monkeypatch):
    respond(META_LEAD_ADS)
    monkeypatch.setenv("META_APP_SECRET", _APP_SECRET)
    body = _leadgen_body(entry_time=time.time() - 8 * 24 * 3600)
    with pytest.raises(IntegrationError, match="stale_timestamp"):
        META_LEAD_ADS.execute(
            "meta_lead_ads_ingest_delivery",
            {"raw_body": body, "headers": _hub_headers(body)},
        )


def test_ingest_delivery_needs_the_app_secret(respond):
    respond(META_LEAD_ADS)
    body = _leadgen_body()
    with pytest.raises(NotConfigured, match="META_APP_SECRET"):
        META_LEAD_ADS.execute(
            "meta_lead_ads_ingest_delivery",
            {"raw_body": body, "headers": _hub_headers(body)},
        )


@pytest.mark.parametrize("params", [
    {"raw_body": "", "headers": {}},
    {"raw_body": "   ", "headers": {}},
    {"raw_body": _leadgen_body(), "headers": "nope"},
    {"headers": _hub_headers("{}")},
])
def test_ingest_delivery_rejects_malformed_requests(respond, monkeypatch, params):
    respond(META_LEAD_ADS)
    monkeypatch.setenv("META_APP_SECRET", _APP_SECRET)
    with pytest.raises(IntegrationError, match="meta_lead_ads"):
        META_LEAD_ADS.execute("meta_lead_ads_ingest_delivery", params)


# ----------------------------------------------------- Google Ads lead-form import

_FORM_KEY = "example-lead-form-key"
_LEAD_FORM = {
    "lead_id": "TeAd8r9XyZ",
    "api_version": "1.0",
    "form_id": 9876543210,
    "campaign_id": 1234567890,
    "google_key": _FORM_KEY,
    "is_test": False,
    "gcl_id": "Cj0KCQjw-lead",
    "adgroup_id": 555,
    "creative_id": 666,
    "lead_source": "LEAD_FORM",
    "lead_submit_time": "2026-12-31T04:30:00Z",
    "user_column_data": [
        {"column_id": "FULL_NAME", "string_value": "Asha Rao", "column_name": "Full Name"},
        {"column_id": "FULL_NAME", "string_value": "Ignored Repeat"},
        {"column_id": "EMAIL", "string_value": "Asha.Rao@Example.com"},
        {"column_id": "PHONE_NUMBER", "string_value": "+91 98765 43210"},
        {"column_id": "CITY", "string_value": "Pune"},
        {"column_id": "REGION", "string_value": "Maharashtra"},
        {"column_id": "PROPERTY_TYPE", "string_value": "Apartment"},
        {"column_id": "PRICE_RANGE", "string_value": "60-80 Lacs"},
        {"column_id": "NUMBER_OF_BEDROOMS", "string_value": "3"},
        {"column_id": "PURCHASE_TIMELINE", "string_value": "Within 3 months"},
        {"column_id": "PREFERRED_CONTACT_TIME", "string_value": "Evenings"},
    ],
    "a_field_google_adds_later": {"ignored": True},
}


@pytest.fixture
def lead_form(monkeypatch):
    def setup(payload=None, key=_FORM_KEY):
        monkeypatch.setenv("GOOGLE_ADS_LEAD_FORM_KEY", _FORM_KEY)
        for name in GOOGLE_ADS.auth:
            monkeypatch.setenv(name, _FAKE)
        return {"google_key": key, "payload": dict(_LEAD_FORM if payload is None else payload)}

    return setup


def test_lead_form_import_maps_google_columns(lead_form):
    result = GOOGLE_ADS.execute("google_ads_ingest_lead_form", lead_form())
    lead = result.raw
    assert result.ok and result.reference == lead["dedupe_key"]
    assert lead["source"] == "Google Ads"
    assert lead["external_lead_id"] == "TeAd8r9XyZ"
    assert lead["name"] == "Asha Rao"
    assert lead["phone"] == "+919876543210"
    assert lead["email"] == "asha.rao@example.com"
    assert lead["city"] == "Pune"
    assert lead["property_type"] == "Apartment"
    assert lead["configuration"] == "3"
    assert (lead["budget_min"], lead["budget_max"]) == (6_000_000, 8_000_000)
    assert lead["message"] == "Within 3 months"
    assert lead["received_at"] == "2026-12-31T04:30:00Z"
    assert lead["dedupe_basis"] == "phone"
    assert lead["is_test"] is False
    assert lead["gcl_id"] == "Cj0KCQjw-lead"
    assert lead["form_id"] == "9876543210"
    assert lead["campaign_id"] == "1234567890"
    assert lead["adgroup_id"] == "555"
    assert lead["lead_source"] == "LEAD_FORM"
    assert lead["extra_columns"] == {"PREFERRED_CONTACT_TIME": "Evenings"}
    assert lead["duplicate"] is False


def test_lead_form_import_flags_a_repeated_lead(lead_form):
    action = "google_ads_ingest_lead_form"
    first = GOOGLE_ADS.execute(action, lead_form())
    again = GOOGLE_ADS.execute(action, lead_form())
    assert first.raw["duplicate"] is False
    assert again.raw["duplicate"] is True
    assert first.raw["dedupe_key"] == again.raw["dedupe_key"]


def test_lead_form_import_keeps_test_leads_marked(lead_form):
    payload = dict(_LEAD_FORM, is_test=True)
    lead = GOOGLE_ADS.execute("google_ads_ingest_lead_form", lead_form(payload)).raw
    assert lead["is_test"] is True


def test_lead_form_import_joins_a_split_name(lead_form):
    payload = dict(_LEAD_FORM, user_column_data=[
        {"column_id": "FIRST_NAME", "string_value": "Asha"},
        {"column_id": "LAST_NAME", "string_value": "Rao"},
        {"column_id": "WORK_EMAIL", "string_value": "asha@corp.example"},
    ])
    lead = GOOGLE_ADS.execute("google_ads_ingest_lead_form", lead_form(payload)).raw
    assert lead["name"] == "Asha Rao"
    assert lead["email"] == "asha@corp.example"
    assert lead["dedupe_basis"] == "email"


@pytest.mark.parametrize(("key", "message"), [
    ("another-form-key", "invalid google_key"),
    ("", "google_key is required"),
])
def test_lead_form_import_rejects_a_wrong_form_key(lead_form, key, message):
    with pytest.raises(IntegrationError, match=message) as error:
        GOOGLE_ADS.execute("google_ads_ingest_lead_form", lead_form(key=key))
    assert _FORM_KEY not in str(error.value)


def test_lead_form_import_needs_the_form_key_configured(monkeypatch):
    for name in GOOGLE_ADS.auth:
        monkeypatch.setenv(name, _FAKE)
    with pytest.raises(NotConfigured, match="GOOGLE_ADS_LEAD_FORM_KEY"):
        GOOGLE_ADS.execute(
            "google_ads_ingest_lead_form",
            {"google_key": _FORM_KEY, "payload": _LEAD_FORM},
        )


@pytest.mark.parametrize("payload", [
    {"user_column_data": "nope"},
    {"user_column_data": [{"string_value": "x"}]},
    {"user_column_data": [{"column_id": "CITY", "string_value": 7}]},
    {"user_column_data": [{"column_id": "CITY", "string_value": "Pune"}]},
    {"lead_id": "TeAd8r9XyZ", "user_column_data": [{"column_id": "CITY", "string_value": "Pune"}]},
])
def test_lead_form_import_refuses_unusable_payloads(lead_form, payload):
    params = {"google_key": _FORM_KEY, "payload": payload}
    with pytest.raises(IntegrationError, match="google_ads"):
        GOOGLE_ADS.execute("google_ads_ingest_lead_form", params)


def test_lead_form_import_refuses_a_non_object_payload(lead_form):
    lead_form()  # configures the credential and form key
    with pytest.raises(IntegrationError, match="payload must be an object"):
        GOOGLE_ADS.execute(
            "google_ads_ingest_lead_form", {"google_key": _FORM_KEY, "payload": ["lead"]}
        )
