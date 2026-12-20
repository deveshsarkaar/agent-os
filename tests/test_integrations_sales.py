"""Offline provider contract tests for the Sales integration adapters."""

import base64
from datetime import datetime
import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.integrations.adapters import hubspot, pipedrive, razorpay, stripe, zoho_crm
from app.integrations.adapters.base import IntegrationError, NotConfigured


_ADAPTERS = (
    hubspot.ADAPTER,
    zoho_crm.ADAPTER,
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
