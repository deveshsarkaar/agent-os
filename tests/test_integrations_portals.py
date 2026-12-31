"""Real-estate portal lead ingest: token, field mapping and dedupe."""

import hashlib
import importlib

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS, get_adapter
from app.integrations.adapters._portals import (
    normalize_phone,
    parse_budget,
    parse_received_at,
)
from app.integrations.adapters.base import IntegrationError, NotConfigured

_TOKENS = {
    "ninety_nine_acres": ("NINETY_NINE_ACRES_WEBHOOK_TOKEN", "fake-99-token"),
    "magicbricks": ("MAGICBRICKS_WEBHOOK_TOKEN", "fake-mb-token"),
    "housing_com": ("HOUSING_COM_WEBHOOK_TOKEN", "fake-housing-token"),
    "nobroker": ("NOBROKER_WEBHOOK_TOKEN", "fake-nobroker-token"),
}
_ACTIONS = {
    "ninety_nine_acres": "ninety_nine_acres_ingest_lead",
    "magicbricks": "magicbricks_ingest_lead",
    "housing_com": "housing_com_ingest_lead",
    "nobroker": "nobroker_ingest_lead",
}
_NINETY_NINE_ACRES = {
    "lead_id": "99A-88213",
    "name": "Rohit Sharma",
    "mobile": "09876543210",
    "email": "Rohit.Sharma@Example.com",
    "project": "Godrej Woods",
    "property_type": "Apartment",
    "bhk": "3 BHK",
    "locality": "Sector 43",
    "city": "Noida",
    "budget": "85 Lacs - 1.1 Cr",
    "notes": "Wants a site visit this weekend",
    "lead_date": 1767200400000,
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(_request):
        pytest.fail("Portal ingest must not send HTTP requests")

    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda _self, request: unexpected(request)
    )
    for name, _token in _TOKENS.values():
        monkeypatch.delenv(name, raising=False)


def _adapter(monkeypatch, key):
    name, token = _TOKENS[key]
    monkeypatch.setenv(name, token)
    return importlib.import_module(f"app.integrations.adapters.{key}").ADAPTER, token


@pytest.mark.parametrize("key", _TOKENS)
def test_metadata_and_registry(key):
    adapter = importlib.import_module(f"app.integrations.adapters.{key}").ADAPTER
    assert adapter.key == key
    assert adapter.department == "lead_research"
    assert adapter in ALL_ADAPTERS and get_adapter(key) is adapter
    assert adapter.auth == (_TOKENS[key][0],)
    assert adapter.base_url.startswith("https://")
    tools = adapter.tools()
    assert [tool["name"] for tool in tools] == [_ACTIONS[key]]
    schema = tools[0]["input_schema"]
    assert schema["type"] == "object"
    assert schema["required"] == ["token"]
    assert set(schema["properties"]) == {"token", "payload", "query", "received_at"}
    assert schema["additionalProperties"] is False


@pytest.mark.parametrize("key", _TOKENS)
def test_unconfigured_adapter_never_ingests(key):
    adapter = importlib.import_module(f"app.integrations.adapters.{key}").ADAPTER
    assert not adapter.configured()
    with pytest.raises(NotConfigured, match=key):
        adapter.execute(_ACTIONS[key], {"token": "anything"})


@pytest.mark.parametrize("key", _TOKENS)
def test_wrong_token_is_rejected_without_echo(monkeypatch, key):
    adapter, token = _adapter(monkeypatch, key)
    with pytest.raises(IntegrationError) as failure:
        adapter.execute(
            _ACTIONS[key],
            {"token": "not-the-token", "payload": {"name": "x", "mobile": "9876543210"}},
        )
    assert str(failure.value) == f"{key}: invalid webhook token"
    assert "not-the-token" not in str(failure.value)
    assert token not in str(failure.value)


def test_ninety_nine_acres_payload_maps_to_canonical_lead(monkeypatch):
    adapter, token = _adapter(monkeypatch, "ninety_nine_acres")
    result = adapter.execute(
        _ACTIONS["ninety_nine_acres"],
        {"token": token, "payload": _NINETY_NINE_ACRES},
    )
    lead = result.raw
    assert result.ok and result.provider == "ninety_nine_acres"
    assert result.action == "ninety_nine_acres_ingest_lead"
    assert result.reference == lead["dedupe_key"]
    assert lead["source"] == "99acres"
    assert lead["external_lead_id"] == "99A-88213"
    assert lead["name"] == "Rohit Sharma"
    assert lead["phone"] == "+919876543210"
    assert lead["email"] == "rohit.sharma@example.com"
    assert lead["property_ref"] == "Godrej Woods"
    assert lead["property_type"] == "Apartment"
    assert lead["configuration"] == "3 BHK"
    assert lead["locality"] == "Sector 43"
    assert lead["city"] == "Noida"
    assert (lead["budget_min"], lead["budget_max"]) == (8_500_000, 11_000_000)
    assert lead["message"] == "Wants a site visit this weekend"
    assert lead["received_at"] == "2025-12-31T17:00:00Z"
    assert lead["dedupe_basis"] == "phone"


def test_dedupe_is_stable_per_buyer_and_property(monkeypatch):
    adapter, token = _adapter(monkeypatch, "ninety_nine_acres")
    action = _ACTIONS["ninety_nine_acres"]
    first = adapter.execute(action, {"token": token, "payload": _NINETY_NINE_ACRES})
    again = adapter.execute(action, {"token": token, "payload": _NINETY_NINE_ACRES})
    other_property = dict(_NINETY_NINE_ACRES, project="Godrej Golf Links")
    other_buyer = dict(_NINETY_NINE_ACRES, mobile="+91 90000 00001")
    assert first.raw["dedupe_key"] == again.raw["dedupe_key"]
    assert first.raw["dedupe_key"] != adapter.execute(
        action, {"token": token, "payload": other_property}
    ).raw["dedupe_key"]
    assert first.raw["dedupe_key"] != adapter.execute(
        action, {"token": token, "payload": other_buyer}
    ).raw["dedupe_key"]
    expected = hashlib.sha256(
        "99acres|phone|+919876543210|godrej-woods".encode()
    ).hexdigest()
    assert first.raw["dedupe_key"] == expected


def test_dedupe_falls_back_to_email_then_external_id(monkeypatch):
    adapter, token = _adapter(monkeypatch, "housing_com")
    action = _ACTIONS["housing_com"]
    email_only = adapter.execute(
        action,
        {"token": token, "payload": {"email": "buyer@example.com", "property": "Palm Grove"}},
    )
    assert email_only.raw["dedupe_basis"] == "email"
    assert email_only.raw["phone"] is None
    id_only = adapter.execute(
        action,
        {"token": token, "payload": {"lead_id": "H-77", "property": "Palm Grove"}},
    )
    assert id_only.raw["dedupe_basis"] == "external_id"
    assert id_only.raw["dedupe_key"] != email_only.raw["dedupe_key"]


def test_payload_without_contact_details_is_refused(monkeypatch):
    adapter, token = _adapter(monkeypatch, "housing_com")
    with pytest.raises(IntegrationError, match="no contactable lead"):
        adapter.execute(
            _ACTIONS["housing_com"],
            {"token": token, "payload": {"name": "Anonymous", "project": "Palm Grove"}},
        )


def test_magicbricks_query_string_delivery(monkeypatch):
    adapter, token = _adapter(monkeypatch, "magicbricks")
    result = adapter.execute(
        _ACTIONS["magicbricks"],
        {
            "token": token,
            "query": {
                "name": "Neha Gupta",
                "mobile": "9812345678",
                "project": "ATS Pristine",
                "message": "Interested in a 2 BHK",
                "city": "Gurugram",
                "query_id": "MB-55120",
            },
        },
    )
    lead = result.raw
    assert lead["source"] == "MagicBricks"
    assert lead["name"] == "Neha Gupta"
    assert lead["phone"] == "+919812345678"
    assert lead["property_ref"] == "ATS Pristine"
    assert lead["external_lead_id"] == "MB-55120"
    assert lead["city"] == "Gurugram"


def test_housing_com_reads_nested_payload_and_any_key_case(monkeypatch):
    adapter, token = _adapter(monkeypatch, "housing_com")
    result = adapter.execute(
        _ACTIONS["housing_com"],
        {
            "token": token,
            "payload": {
                "data": {
                    "Full_Name": "Arun Mehta",
                    "Mobile_Number": "+91 99100 22334",
                    "Project_Name": "Lodha Amara",
                    "Budget": "1.2 Cr",
                    "Created_At": "2026-12-30T09:15:00+05:30",
                }
            },
        },
    )
    lead = result.raw
    assert lead["name"] == "Arun Mehta"
    assert lead["phone"] == "+919910022334"
    assert lead["property_ref"] == "Lodha Amara"
    assert (lead["budget_min"], lead["budget_max"]) == (12_000_000, 12_000_000)
    assert lead["received_at"] == "2026-12-30T03:45:00Z"


def test_nobroker_partner_delivery_reads_buyer_and_requirement(monkeypatch):
    adapter, token = _adapter(monkeypatch, "nobroker")
    result = adapter.execute(
        _ACTIONS["nobroker"],
        {
            "token": token,
            "payload": {
                "source": "nobroker",
                "product": "new_project_listing",
                "lead_id": "NB_88213004",
                "submitted_at": "2026-12-30T17:45:22+05:30",
                "buyer": {
                    "name": "Manoj Desai",
                    "mobile": "+91-76000-11223",
                    "email": "Manoj.D@Example.com",
                    "city": "Bangalore",
                    "nobroker_verified": True,
                },
                "requirement": {
                    "bhk": "2BHK",
                    "budget_max": 7500000,
                    "area_preference": "Sarjapur Road",
                    "purpose": "End use",
                },
                "nobroker_intent_tag": "high_intent",
            },
        },
    )
    lead = result.raw
    assert lead["source"] == "NoBroker"
    assert lead["external_lead_id"] == "NB_88213004"
    assert lead["name"] == "Manoj Desai"
    assert lead["phone"] == "+917600011223"
    assert lead["email"] == "manoj.d@example.com"
    assert lead["configuration"] == "2BHK"
    assert lead["locality"] == "Sarjapur Road"
    assert lead["city"] == "Bangalore"
    assert (lead["budget_min"], lead["budget_max"]) == (None, 7_500_000)
    assert lead["received_at"] == "2026-12-30T12:15:22Z"
    assert result.reference == lead["dedupe_key"]


def test_nobroker_flat_delivery_still_maps(monkeypatch):
    adapter, token = _adapter(monkeypatch, "nobroker")
    result = adapter.execute(
        _ACTIONS["nobroker"],
        {
            "token": token,
            "payload": {
                "Name": "Asha Rao",
                "Mobile": "098111 22233",
                "Property": "Prestige Lakeside",
                "Budget": "85 Lacs - 1.1 Cr",
                "Message": "Wants a site visit",
            },
        },
    )
    lead = result.raw
    assert lead["phone"] == "+919811122233"
    assert lead["property_ref"] == "Prestige Lakeside"
    assert (lead["budget_min"], lead["budget_max"]) == (8_500_000, 11_000_000)


def test_explicit_received_at_wins_and_is_validated(monkeypatch):
    adapter, token = _adapter(monkeypatch, "magicbricks")
    action = _ACTIONS["magicbricks"]
    result = adapter.execute(
        action,
        {
            "token": token,
            "payload": {"name": "Kiran", "mobile": "9900011122"},
            "received_at": "2026-12-31T02:30:00Z",
        },
    )
    assert result.raw["received_at"] == "2026-12-31T02:30:00Z"
    with pytest.raises(IntegrationError, match="invalid received_at"):
        adapter.execute(
            action,
            {
                "token": token,
                "payload": {"name": "Kiran", "mobile": "9900011122"},
                "received_at": "yesterday",
            },
        )


def test_non_object_payload_is_refused(monkeypatch):
    adapter, token = _adapter(monkeypatch, "magicbricks")
    with pytest.raises(IntegrationError, match="payload must be an object"):
        adapter.execute(
            _ACTIONS["magicbricks"], {"token": token, "payload": ["name", "mobile"]}
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9876543210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("+91 98765 43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+1 (202) 555-0101", "+12025550101"),
        ("98765", None),
        ("", None),
        (None, None),
        ("not a number", None),
    ],
)
def test_phone_normalization(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("4500000", (4_500_000, 4_500_000)),
        ("45,00,000", (4_500_000, 4_500_000)),
        ("50 Lacs", (5_000_000, 5_000_000)),
        ("1.2 Cr", (12_000_000, 12_000_000)),
        ("50-60 Lacs", (5_000_000, 6_000_000)),
        ("4500000 to 6000000", (4_500_000, 6_000_000)),
        ("", (None, None)),
        (None, (None, None)),
    ],
)
def test_budget_parsing(raw, expected):
    assert parse_budget(raw) == expected


def test_received_at_parsing_accepts_epoch_and_local_formats():
    assert parse_received_at(1767200400) == "2025-12-31T17:00:00Z"
    assert parse_received_at(1767200400000) == "2025-12-31T17:00:00Z"
    assert parse_received_at("31/12/2026 10:00:00") == "2026-12-31T10:00:00Z"
    assert parse_received_at("2026-12-31") == "2026-12-31T00:00:00Z"
    assert parse_received_at(None).endswith("Z")
