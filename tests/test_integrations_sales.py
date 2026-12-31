"""Offline provider contract tests for the Sales integration adapters."""

import base64
from datetime import datetime
import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.integrations.adapters import (
    freshsales,
    hubspot,
    pipedrive,
    razorpay,
    stripe,
    zoho_bigin,
    zoho_crm,
)
from app.integrations.adapters.base import IntegrationError, NotConfigured


_ADAPTERS = (
    hubspot.ADAPTER,
    zoho_crm.ADAPTER,
    zoho_bigin.ADAPTER,
    freshsales.ADAPTER,
    pipedrive.ADAPTER,
    razorpay.ADAPTER,
    stripe.ADAPTER,
)


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    def blocked(self, request):
        pytest.fail(f"Unexpected network request: {request.method} {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)


@pytest.fixture
def credentials(monkeypatch):
    for adapter in _ADAPTERS:
        for name in adapter.auth:
            monkeypatch.setenv(name, "fixture-token")
    monkeypatch.setenv("ZOHO_CRM_API_DOMAIN", "https://sandbox.zohoapis.in")
    monkeypatch.setenv("ZOHO_BIGIN_API_DOMAIN", "https://sandbox.zohoapis.in")
    monkeypatch.setenv("FRESHSALES_HOST", "acme.myfreshworks.com")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "fixture-id")


@pytest.fixture
def mock_response(monkeypatch):
    def install(raw, status=201):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(status, json=raw)

        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            httpx.HTTPTransport,
            "handle_request",
            lambda self, request: transport.handle_request(request),
        )
        return requests

    return install


@pytest.mark.parametrize("adapter", _ADAPTERS, ids=lambda adapter: adapter.key)
def test_tools_and_missing_configuration(adapter, monkeypatch):
    for name in adapter.auth:
        monkeypatch.delenv(name, raising=False)
    tools = adapter.tools()
    assert tools and len({entry["name"] for entry in tools}) == len(tools)
    assert not adapter.configured()
    for tool in tools:
        assert tool["name"].startswith(adapter.key + "_")
        assert tool["description"]
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        assert set(schema["required"]) <= schema["properties"].keys()
        json.dumps(schema)
        with pytest.raises(NotConfigured, match=adapter.key):
            adapter.execute(tool["name"], {})


def test_hubspot_create_contact(credentials, mock_response):
    raw = {"id": "10", "properties": {"email": "user@example.org"}}
    requests = mock_response(raw)
    action = "hubspot_create_contact"
    result = hubspot.ADAPTER.execute(
        action, {"email": "user@example.org", "first_name": "Asha"}
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.hubapi.com/crm/v3/objects/contacts"
    assert request.headers["Authorization"] == "Bearer fixture-token"
    assert json.loads(request.content) == {
        "properties": {"email": "user@example.org", "firstname": "Asha"}
    }
    assert (
        result.ok,
        result.provider,
        result.action,
        result.reference,
        result.raw,
    ) == (True, "hubspot", action, "10", raw)


def test_hubspot_update_contact_preserves_omitted_fields(credentials, mock_response):
    requests = mock_response({"id": "10"}, status=200)
    result = hubspot.ADAPTER.execute(
        "hubspot_update_contact", {"contact_id": "10", "company": "Northwind"}
    )
    (request,) = requests
    assert request.method == "PATCH"
    assert str(request.url) == "https://api.hubapi.com/crm/v3/objects/contacts/10"
    assert request.headers["Authorization"] == "Bearer fixture-token"
    assert json.loads(request.content) == {"properties": {"company": "Northwind"}}
    assert result.reference == "10"


def test_hubspot_deal_note(credentials, mock_response):
    requests = mock_response({"id": "25"})
    result = hubspot.ADAPTER.execute(
        "hubspot_create_deal_note", {"deal_id": "15", "body": "Proposal reviewed"}
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.hubapi.com/crm/v3/objects/notes"
    assert request.headers["Authorization"] == "Bearer fixture-token"
    payload = json.loads(request.content)
    assert payload["properties"]["hs_note_body"] == "Proposal reviewed"
    timestamp = payload["properties"]["hs_timestamp"]
    assert (
        timestamp.endswith("Z") and datetime.fromisoformat(timestamp).tzinfo is not None
    )
    assert payload["associations"] == [
        {
            "to": {"id": 15},
            "types": [
                {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 214}
            ],
        },
    ]
    assert result.reference == "25"


def test_zoho_create_lead_uses_configured_region_and_skips_automations(
    credentials, mock_response
):
    requests = mock_response(
        {"data": [{"status": "success", "code": "SUCCESS", "details": {"id": "70"}}]}
    )
    result = zoho_crm.ADAPTER.execute(
        "zoho_crm_create_lead", {"last_name": "Patel", "company": "Northwind"}
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://sandbox.zohoapis.in/crm/v8/Leads"
    assert request.headers["Authorization"] == "Zoho-oauthtoken fixture-token"
    assert json.loads(request.content) == {
        "data": [{"Last_Name": "Patel", "Company": "Northwind"}],
        "trigger": [],
        "skip_feature_execution": [{"name": "cadences"}],
    }
    assert result.reference == "70"


@pytest.mark.parametrize(
    "domain",
    [
        "http://www.zohoapis.in",
        "https://www.zohoapis.in.example.org",
        "https://www.zohoapis.in@elsewhere.example.org",
    ],
)
def test_zoho_rejects_untrusted_regional_destination(credentials, monkeypatch, domain):
    monkeypatch.setenv("ZOHO_CRM_API_DOMAIN", domain)
    with pytest.raises(IntegrationError, match="unsupported API domain"):
        zoho_crm.ADAPTER.execute("zoho_crm_create_lead", {"last_name": "Patel"})


def test_pipedrive_create_person(credentials, mock_response):
    requests = mock_response({"success": True, "data": {"id": 42}})
    result = pipedrive.ADAPTER.execute(
        "pipedrive_create_person",
        {"name": "Asha Patel", "email": "user@example.org", "phone": "+12025550123"},
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.pipedrive.com/api/v2/persons"
    assert request.headers["x-api-token"] == "fixture-token"
    assert json.loads(request.content) == {
        "name": "Asha Patel",
        "emails": [{"value": "user@example.org", "primary": True}],
        "phones": [{"value": "+12025550123", "primary": True}],
    }
    assert result.reference == "42"


def test_pipedrive_create_deal(credentials, mock_response):
    requests = mock_response({"success": True, "data": {"id": 44}})
    result = pipedrive.ADAPTER.execute(
        "pipedrive_create_deal",
        {"title": "Proposal", "person_id": 42, "value": 100.50, "currency": "INR"},
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.pipedrive.com/api/v2/deals"
    assert request.headers["x-api-token"] == "fixture-token"
    assert json.loads(request.content) == {
        "title": "Proposal",
        "person_id": 42,
        "value": 100.50,
        "currency": "INR",
    }
    assert result.reference == "44"


def test_razorpay_create_link_without_notification(credentials, mock_response):
    raw = {
        "id": "plink_fixture",
        "status": "created",
        "short_url": "https://rzp.io/i/fixture",
    }
    requests = mock_response(raw, status=200)
    result = razorpay.ADAPTER.execute(
        "razorpay_create_payment_link",
        {"amount": 12500, "currency": "INR", "reference_id": "order-123"},
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.razorpay.com/v1/payment_links"
    scheme, encoded = request.headers["Authorization"].split()
    assert (
        scheme == "Basic" and base64.b64decode(encoded) == b"fixture-id:fixture-token"
    )
    assert json.loads(request.content) == {
        "amount": 12500,
        "currency": "INR",
        "reference_id": "order-123",
        "notify": {"sms": False, "email": False},
        "reminder_enable": False,
    }
    assert result.reference == "plink_fixture" and result.raw == raw


def test_stripe_create_link_from_existing_prices(credentials, mock_response):
    raw = {
        "id": "plink_fixture",
        "object": "payment_link",
        "url": "https://buy.stripe.com/test_fixture",
    }
    requests = mock_response(raw, status=200)
    result = stripe.ADAPTER.execute(
        "stripe_create_payment_link",
        {
            "line_items": [
                {"price_id": "price_Alpha", "quantity": 2},
                {"price_id": "price_Beta", "quantity": 1},
            ],
            "idempotency_key": "order-123",
        },
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.stripe.com/v1/payment_links"
    assert request.headers["Authorization"] == "Bearer fixture-token"
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert request.headers["Idempotency-Key"] == "order-123"
    assert parse_qs(request.content.decode()) == {
        "line_items[0][price]": ["price_Alpha"],
        "line_items[0][quantity]": ["2"],
        "line_items[1][price]": ["price_Beta"],
        "line_items[1][quantity]": ["1"],
    }
    assert result.reference == "plink_fixture" and result.raw == raw


@pytest.mark.parametrize(
    "adapter, action, params",
    [
        (hubspot.ADAPTER, "hubspot_update_contact", {"contact_id": "../notes"}),
        (
            pipedrive.ADAPTER,
            "pipedrive_create_deal",
            {"title": "Missing currency", "value": 10},
        ),
        (
            razorpay.ADAPTER,
            "razorpay_create_payment_link",
            {"amount": 1.5, "currency": "INR"},
        ),
        (
            stripe.ADAPTER,
            "stripe_create_payment_link",
            {"line_items": [{"price_id": "price_Alpha", "quantity": 0}]},
        ),
    ],
)
def test_invalid_provider_input_fails_before_request(
    credentials, adapter, action, params
):
    with pytest.raises(IntegrationError, match=adapter.key):
        adapter.execute(action, params)


@pytest.mark.parametrize(
    "adapter, action, params, raw",
    [
        (
            hubspot.ADAPTER,
            "hubspot_create_contact",
            {"email": "user@example.org"},
            {"id": "2", "status": "error"},
        ),
        (
            zoho_crm.ADAPTER,
            "zoho_crm_create_lead",
            {"last_name": "Patel"},
            {
                "data": [
                    {
                        "status": "error",
                        "code": "DUPLICATE_DATA",
                        "details": {"id": "1"},
                    }
                ]
            },
        ),
        (
            pipedrive.ADAPTER,
            "pipedrive_create_person",
            {"name": "Asha"},
            {"success": False, "data": {"id": 1}},
        ),
        (
            razorpay.ADAPTER,
            "razorpay_create_payment_link",
            {"amount": 100, "currency": "INR"},
            {"id": "plink_fixture", "status": "created"},
        ),
        (
            stripe.ADAPTER,
            "stripe_create_payment_link",
            {"line_items": [{"price_id": "price_Alpha", "quantity": 1}]},
            {"id": "plink_fixture", "object": "payment_link"},
        ),
    ],
)
def test_2xx_without_provider_confirmation_is_not_success(
    credentials, mock_response, adapter, action, params, raw
):
    requests = mock_response(raw, status=207)
    with pytest.raises(IntegrationError, match=adapter.key):
        adapter.execute(action, params)
    assert len(requests) == 1


def test_http_errors_expose_provider_and_status_not_response_body(
    credentials, mock_response
):
    requests = mock_response({"message": "private upstream data"}, status=401)
    with pytest.raises(IntegrationError, match=r"^stripe: HTTP 401$"):
        stripe.ADAPTER.execute(
            "stripe_create_payment_link",
            {"line_items": [{"price_id": "price_Alpha", "quantity": 1}]},
        )
    assert len(requests) == 1


# --- Deal stage sync (Ticket 4) -------------------------------------------------

_PIPELINES = {
    "results": [
        {
            "id": "701",
            "label": "Sales Pipeline",
            "stages": [
                {"id": "101", "label": "Appointment Scheduled"},
                {"id": "102", "label": "Visit Done"},
            ],
        },
        {
            "id": "702",
            "label": "Rentals",
            "stages": [{"id": "201", "label": "Visit Done"}],
        },
    ]
}


@pytest.fixture
def mock_sequence(monkeypatch):
    """Answer a fixed list of (status, json) responses, in order."""

    def install(*responses):
        requests = []
        remaining = list(responses)

        def handler(request):
            requests.append(request)
            assert remaining, "Unexpected provider HTTP request"
            status, raw = remaining.pop(0)
            return httpx.Response(status, json=raw) if raw is not None else httpx.Response(status)

        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            httpx.HTTPTransport,
            "handle_request",
            lambda self, request: transport.handle_request(request),
        )
        return requests

    return install


def test_hubspot_update_deal_stage_by_id(credentials, mock_sequence):
    requests = mock_sequence((200, {"id": "15", "properties": {"dealstage": "102"}}))
    result = hubspot.ADAPTER.execute(
        "hubspot_update_deal_stage", {"deal_id": "15", "stage_id": "102"}
    )
    (request,) = requests
    assert request.method == "PATCH"
    assert str(request.url) == "https://api.hubapi.com/crm/v3/objects/deals/15"
    assert request.headers["Authorization"] == "Bearer fixture-token"
    assert json.loads(request.content) == {"properties": {"dealstage": "102"}}
    assert result.reference == "15"


def test_hubspot_update_deal_stage_by_label_resolves_the_pipeline_stage(
    credentials, mock_sequence
):
    requests = mock_sequence((200, _PIPELINES), (200, {"id": "15"}))
    result = hubspot.ADAPTER.execute(
        "hubspot_update_deal_stage",
        {"deal_id": "15", "stage_label": "visit done", "pipeline_id": "702"},
    )
    lookup, patch = requests
    assert lookup.method == "GET"
    assert str(lookup.url) == "https://api.hubapi.com/crm/v3/pipelines/deals?pipelineId=702"
    assert json.loads(patch.content) == {"properties": {"dealstage": "201"}}
    assert result.reference == "15"


def test_hubspot_ambiguous_stage_label_is_refused(credentials, mock_sequence):
    requests = mock_sequence((200, _PIPELINES))
    with pytest.raises(IntegrationError, match="stage label matches no single pipeline stage"):
        hubspot.ADAPTER.execute(
            "hubspot_update_deal_stage", {"deal_id": "15", "stage_label": "Visit Done"}
        )
    assert len(requests) == 1


@pytest.mark.parametrize("params", [
    {"deal_id": "15"},
    {"deal_id": "15", "stage_id": "102", "stage_label": "Visit Done"},
    {"deal_id": "../notes", "stage_id": "102"},
])
def test_hubspot_deal_stage_refuses_invalid_input(credentials, monkeypatch, params):
    with pytest.raises(IntegrationError, match="invalid input for hubspot_update_deal_stage"):
        hubspot.ADAPTER.execute("hubspot_update_deal_stage", params)


def test_hubspot_find_deal_returns_the_first_match(credentials, mock_sequence):
    raw = {"total": 1, "results": [{"id": "15", "properties": {"dealname": "Asha - 3BHK"}}]}
    requests = mock_sequence((200, raw))
    result = hubspot.ADAPTER.execute("hubspot_find_deal", {"query": "Asha"})
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.hubapi.com/crm/v3/objects/deals/search"
    assert json.loads(request.content) == {
        "query": "Asha",
        "limit": 5,
        "properties": ["dealname", "dealstage", "pipeline", "amount", "closedate"],
    }
    assert result.reference == "15" and result.raw == raw


def test_hubspot_find_deal_with_no_match_has_no_reference(credentials, mock_sequence):
    requests = mock_sequence((200, {"total": 0, "results": []}))
    result = hubspot.ADAPTER.execute(
        "hubspot_find_deal", {"query": "nothing", "pipeline_id": "701"}
    )
    (request,) = requests
    assert json.loads(request.content)["filterGroups"] == [
        {"filters": [{"propertyName": "pipeline", "operator": "EQ", "value": "701"}]}
    ]
    assert result.reference == ""


def test_hubspot_create_deal(credentials, mock_sequence):
    requests = mock_sequence((201, {"id": "88"}))
    result = hubspot.ADAPTER.execute("hubspot_create_deal", {
        "dealname": "Asha - Palm Grove 3BHK",
        "stage_id": "101",
        "pipeline_id": "701",
        "amount": "5500000.00",
        "close_date": "2027-02-01",
    })
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.hubapi.com/crm/v3/objects/deals"
    assert json.loads(request.content) == {"properties": {
        "dealname": "Asha - Palm Grove 3BHK",
        "dealstage": "101",
        "pipeline": "701",
        "amount": "5500000.00",
        "closedate": "2027-02-01",
    }}
    assert result.reference == "88"


def test_zoho_update_deal_stage(credentials, mock_sequence):
    requests = mock_sequence(
        (200, {"data": [{"status": "success", "code": "SUCCESS", "details": {"id": "70"}}]})
    )
    result = zoho_crm.ADAPTER.execute(
        "zoho_crm_update_deal_stage", {"deal_id": "70", "stage": "Site Visit Done"}
    )
    (request,) = requests
    assert request.method == "PUT"
    assert str(request.url) == "https://sandbox.zohoapis.in/crm/v8/Deals"
    assert request.headers["Authorization"] == "Zoho-oauthtoken fixture-token"
    assert json.loads(request.content) == {
        "data": [{"id": "70", "Stage": "Site Visit Done"}],
        "trigger": [],
        "skip_feature_execution": [{"name": "cadences"}],
    }
    assert result.reference == "70"


def test_zoho_find_deal_builds_a_criteria_search(credentials, mock_sequence):
    raw = {"data": [{"id": "70", "Deal_Name": "Asha - 3BHK", "Stage": "Qualification"}]}
    requests = mock_sequence((200, raw))
    result = zoho_crm.ADAPTER.execute(
        "zoho_crm_find_deal", {"field": "Phone", "operator": "contains", "value": "9876543210"}
    )
    (request,) = requests
    assert request.method == "GET"
    assert str(request.url).startswith("https://sandbox.zohoapis.in/crm/v8/Deals/search?")
    assert dict(request.url.params) == {
        "criteria": "(Phone:contains:9876543210)",
        "fields": "Deal_Name,Stage,Amount,Pipeline,Closing_Date",
        "per_page": "5",
    }
    assert result.reference == "70" and result.raw == raw


def test_zoho_find_deal_treats_204_as_no_match(credentials, mock_sequence):
    requests = mock_sequence((204, None))
    result = zoho_crm.ADAPTER.execute("zoho_crm_find_deal", {"value": "nothing"})
    assert len(requests) == 1
    assert result.reference == "" and result.raw == {"data": []}


@pytest.mark.parametrize("value", ["(Phone:equals:1)", "x)y", "back\\slash"])
def test_zoho_find_deal_refuses_criteria_injection(credentials, value):
    with pytest.raises(IntegrationError, match="invalid input for zoho_crm_find_deal"):
        zoho_crm.ADAPTER.execute("zoho_crm_find_deal", {"value": value})


def test_zoho_create_deal(credentials, mock_sequence):
    requests = mock_sequence(
        (200, {"data": [{"status": "success", "code": "SUCCESS", "details": {"id": "71"}}]})
    )
    result = zoho_crm.ADAPTER.execute("zoho_crm_create_deal", {
        "deal_name": "Asha - Palm Grove 3BHK",
        "stage": "Qualification",
        "amount": "5500000",
        "closing_date": "2027-02-01",
    })
    (request,) = requests
    assert request.method == "POST"
    assert json.loads(request.content)["data"] == [{
        "Deal_Name": "Asha - Palm Grove 3BHK",
        "Stage": "Qualification",
        "Amount": "5500000",
        "Closing_Date": "2027-02-01",
    }]
    assert result.reference == "71"


def test_zoho_list_deal_stages(credentials, mock_sequence):
    requests = mock_sequence((200, {"fields": [
        {"api_name": "Deal_Name", "data_type": "text"},
        {"api_name": "Stage", "data_type": "picklist", "pick_list_values": [
            {"display_value": "Qualification", "actual_value": "Qualification"},
            {"display_value": "Site Visit Done", "actual_value": "Visit Done"},
            {"display_value": "Closed Lost", "actual_value": "Closed Lost"},
        ]},
    ]}))
    result = zoho_crm.ADAPTER.execute("zoho_crm_list_deal_stages", {})
    (request,) = requests
    assert str(request.url) == "https://sandbox.zohoapis.in/crm/v8/settings/fields?module=Deals"
    assert result.raw["stages"] == [
        {"label": "Qualification", "value": "Qualification"},
        {"label": "Site Visit Done", "value": "Visit Done"},
        {"label": "Closed Lost", "value": "Closed Lost"},
    ]
    assert result.reference == ""


def test_zoho_deal_stage_sync_never_fakes_success(credentials, mock_sequence):
    mock_sequence((200, {"data": [{"status": "error", "code": "INVALID_DATA",
                                   "details": {"id": "70"}}]}))
    with pytest.raises(IntegrationError, match="did not confirm the deal stage change"):
        zoho_crm.ADAPTER.execute(
            "zoho_crm_update_deal_stage", {"deal_id": "70", "stage": "Nope"}
        )


def test_freshsales_create_contact_posts_a_primary_email(credentials, mock_response):
    requests = mock_response({"contact": {"id": 42}}, status=201)
    result = freshsales.ADAPTER.execute(
        "freshsales_create_contact",
        {"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com"},
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://acme.myfreshworks.com/crm/sales/api/contacts"
    assert request.headers["Authorization"] == "Token token=fixture-token"
    assert json.loads(request.content) == {
        "contact": {
            "first_name": "Asha",
            "last_name": "Rao",
            "emails": [{"value": "asha@example.com", "is_primary": True}],
        }
    }
    assert result.reference == "42"


def test_freshsales_contact_needs_an_email_or_a_mobile(credentials):
    with pytest.raises(IntegrationError, match="invalid input for freshsales_create_contact"):
        freshsales.ADAPTER.execute("freshsales_create_contact", {"first_name": "Asha"})


@pytest.mark.parametrize(
    "host",
    [
        "acme.myfreshworks.com.evil.example",
        "https://acme.myfreshworks.com",
        "acme.myfreshworks.com/path",
        "evil.example",
    ],
)
def test_freshsales_rejects_an_untrusted_host(credentials, monkeypatch, host):
    monkeypatch.setenv("FRESHSALES_HOST", host)
    with pytest.raises(IntegrationError, match="unsupported host"):
        freshsales.ADAPTER.execute(
            "freshsales_create_contact", {"mobile_number": "+919876543210"}
        )


def test_freshsales_find_contact_uses_the_lookup_search(credentials, mock_sequence):
    raw = {"contacts": [{"id": 42, "display_name": "Asha Rao"}], "meta": {"total": 1}}
    requests = mock_sequence((200, raw))
    result = freshsales.ADAPTER.execute(
        "freshsales_find_contact", {"field": "mobile_number", "value": "+919876543210"}
    )
    (request,) = requests
    assert str(request.url).startswith("https://acme.myfreshworks.com/crm/sales/api/lookup?")
    assert dict(request.url.params) == {
        "q": "+919876543210",
        "f": "mobile_number",
        "entities": "contact",
    }
    assert result.reference == "42" and result.raw == raw


def test_freshsales_find_contact_with_no_match_has_no_reference(credentials, mock_sequence):
    requests = mock_sequence((200, {"contacts": [], "meta": {"total": 0}}))
    result = freshsales.ADAPTER.execute("freshsales_find_contact", {"value": "nobody@example.com"})
    assert len(requests) == 1
    assert result.reference == ""


def test_freshsales_create_deal_links_the_contact_and_stage(credentials, mock_sequence):
    requests = mock_sequence((201, {"deal": {"id": 7}}))
    result = freshsales.ADAPTER.execute(
        "freshsales_create_deal",
        {
            "name": "Asha - 3BHK Whitefield",
            "amount": 7500000,
            "expected_close": "2027-01-31",
            "deal_stage_id": 3,
            "contact_id": 42,
        },
    )
    (request,) = requests
    assert str(request.url) == "https://acme.myfreshworks.com/crm/sales/api/deals"
    assert json.loads(request.content) == {
        "deal": {
            "name": "Asha - 3BHK Whitefield",
            "amount": 7500000.0,
            "expected_close": "2027-01-31",
            "deal_stage_id": 3,
            "contacts": [{"id": 42}],
        }
    }
    assert result.reference == "7"


def test_freshsales_lists_the_deal_stages(credentials, mock_sequence):
    stages = [{"id": 3, "name": "Qualification", "deal_pipeline_id": 1}]
    requests = mock_sequence((200, {"deal_stages": stages}))
    result = freshsales.ADAPTER.execute("freshsales_list_deal_stages", {})
    (request,) = requests
    assert str(request.url) == "https://acme.myfreshworks.com/crm/sales/api/selector/deal_stages"
    assert result.raw == {"deal_stages": stages}


def test_zoho_bigin_create_contact_uses_the_bigin_api(credentials, mock_response):
    requests = mock_response(
        {"data": [{"status": "success", "code": "SUCCESS", "details": {"id": "70"}}]}
    )
    result = zoho_bigin.ADAPTER.execute(
        "zoho_bigin_create_contact", {"last_name": "Patel", "email": "patel@example.com"}
    )
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://sandbox.zohoapis.in/bigin/v2/Contacts"
    assert request.headers["Authorization"] == "Zoho-oauthtoken fixture-token"
    assert json.loads(request.content) == {
        "data": [{"Last_Name": "Patel", "Email": "patel@example.com"}],
        "trigger": [],
    }
    assert result.reference == "70"


@pytest.mark.parametrize(
    "domain",
    [
        "http://www.zohoapis.in",
        "https://www.zohoapis.in.example.org",
        "https://evil.example",
    ],
)
def test_zoho_bigin_rejects_an_untrusted_domain(credentials, monkeypatch, domain):
    monkeypatch.setenv("ZOHO_BIGIN_API_DOMAIN", domain)
    with pytest.raises(IntegrationError, match="unsupported API domain"):
        zoho_bigin.ADAPTER.execute("zoho_bigin_create_contact", {"last_name": "Patel"})


def test_zoho_bigin_create_pipeline_record(credentials, mock_sequence):
    requests = mock_sequence(
        (201, {"data": [{"status": "success", "code": "SUCCESS", "details": {"id": "71"}}]})
    )
    result = zoho_bigin.ADAPTER.execute(
        "zoho_bigin_create_pipeline_record",
        {
            "deal_name": "Asha - 3BHK",
            "sub_pipeline": "Sales Pipeline Standard",
            "stage": "Needs Analysis",
            "amount": "7500000",
            "closing_date": "2027-01-31",
        },
    )
    (request,) = requests
    assert str(request.url) == "https://sandbox.zohoapis.in/bigin/v2/Pipelines"
    assert json.loads(request.content) == {
        "data": [
            {
                "Deal_Name": "Asha - 3BHK",
                "Sub_Pipeline": "Sales Pipeline Standard",
                "Stage": "Needs Analysis",
                "Amount": "7500000",
                "Closing_Date": "2027-01-31",
            }
        ],
        "trigger": [],
    }
    assert result.reference == "71"


def test_zoho_bigin_find_contact_uses_the_email_shortcut(credentials, mock_sequence):
    raw = {"data": [{"id": "70", "Last_Name": "Patel"}]}
    requests = mock_sequence((200, raw))
    result = zoho_bigin.ADAPTER.execute(
        "zoho_bigin_find_contact", {"field": "email", "value": "patel@example.com"}
    )
    (request,) = requests
    assert str(request.url).startswith("https://sandbox.zohoapis.in/bigin/v2/Contacts/search?")
    assert dict(request.url.params) == {
        "email": "patel@example.com",
        "fields": "First_Name,Last_Name,Email,Phone",
        "per_page": "5",
    }
    assert result.reference == "70" and result.raw == raw


def test_zoho_bigin_find_contact_treats_204_as_no_match(credentials, mock_sequence):
    requests = mock_sequence((204, None))
    result = zoho_bigin.ADAPTER.execute("zoho_bigin_find_contact", {"value": "nothing"})
    assert len(requests) == 1
    assert result.reference == "" and result.raw == {"data": []}


@pytest.mark.parametrize("value", ["(Email:equals:1)", "x)y", "back\\slash"])
def test_zoho_bigin_find_contact_refuses_criteria_injection(credentials, value):
    with pytest.raises(IntegrationError, match="invalid input for zoho_bigin_find_contact"):
        zoho_bigin.ADAPTER.execute("zoho_bigin_find_contact", {"value": value})


def test_zoho_bigin_lists_stages_and_sub_pipelines(credentials, mock_sequence):
    fields = [
        {"api_name": "Deal_Name"},
        {
            "api_name": "Sub_Pipeline",
            "pick_list_values": [{"display_value": "Standard", "actual_value": "Standard"}],
        },
        {
            "api_name": "Stage",
            "pick_list_values": [
                {"display_value": "Qualification", "actual_value": "Qualification"},
                {"display_value": "Closed Won", "actual_value": "Closed Won"},
            ],
        },
    ]
    requests = mock_sequence((200, {"fields": fields}))
    result = zoho_bigin.ADAPTER.execute("zoho_bigin_list_pipeline_stages", {})
    (request,) = requests
    assert str(request.url) == (
        "https://sandbox.zohoapis.in/bigin/v2/settings/fields?module=Pipelines"
    )
    assert result.raw == {
        "stages": [
            {"label": "Qualification", "value": "Qualification"},
            {"label": "Closed Won", "value": "Closed Won"},
        ],
        "sub_pipelines": [{"label": "Standard", "value": "Standard"}],
    }
