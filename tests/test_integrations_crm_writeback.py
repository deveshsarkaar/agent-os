"""The CRM write-back contract: one stage vocabulary across four providers.

The platform writes a lead's progress back to whichever CRM the tenant runs, so
every CRM adapter answers the same question the same way: ``*_update_lead_stage``
takes a canonical stage, the adapter maps it onto the provider's own value from
the tenant's configuration, and the result carries the same shape whatever the
provider returned. A stage the mapping does not cover is refused, never guessed.
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.integrations.adapters import get_adapter
from app.integrations.adapters import _crm_writeback as wb
from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.manifest import adapter_manifest

CRM = ("hubspot", "zoho_crm", "salesforce", "leadsquared")

_CREDENTIALS = {
    "hubspot": {"HUBSPOT_ACCESS_TOKEN": "hubspot-token"},
    "zoho_crm": {"ZOHO_CRM_ACCESS_TOKEN": "zoho-token",
                 "ZOHO_CRM_API_DOMAIN": "https://www.zohoapis.in"},
    "salesforce": {"SALESFORCE_ACCESS_TOKEN": "salesforce-token",
                   "SALESFORCE_INSTANCE_URL": "https://example.my.salesforce.com"},
    "leadsquared": {"LEADSQUARED_ACCESS_KEY": "lsq-key", "LEADSQUARED_SECRET_KEY": "lsq-secret"},
}

#: A complete mapping for each provider, using values that provider really uses.
_MAPS = {
    "hubspot": "new=appointmentscheduled;contacted=qualifiedtobuy;visit_scheduled=presentationscheduled;"
               "visit_done=decisionmakerboughtin;negotiation=contractsent;closed_won=closedwon;"
               "closed_lost=closedlost",
    "zoho_crm": "new=Qualification;contacted=Value Proposition;visit_scheduled=Id. Decision Makers;"
                "visit_done=Perception Analysis;negotiation=Proposal/Price Quote;"
                "closed_won=Closed Won;closed_lost=Closed Lost",
    "salesforce": "new=New;contacted=Working;visit_scheduled=Working - Visit booked;"
                  "visit_done=Working - Visited;negotiation=Working - Negotiation;"
                  "closed_won=Closed - Converted;closed_lost=Closed - Not Converted",
    "leadsquared": "new=Open;contacted=Contacted;visit_scheduled=Visit Scheduled;"
                   "visit_done=Visited;negotiation=Negotiation;closed_won=Won;closed_lost=Lost",
}

_RECORD = {
    "hubspot": "9876543210",
    "zoho_crm": "4123456000000123001",
    "salesforce": "00Q5g00000ABCDE",
    "leadsquared": "1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d",
}

_REPLIES = {
    "hubspot": {"status": 200, "body": {"id": "9876543210"}},
    "zoho_crm": {"status": 200, "body": {"data": [{"code": "SUCCESS", "status": "success",
                                                   "details": {"id": "4123456000000123001"}}]}},
    "salesforce": {"status": 204, "body": None},
    "leadsquared": {"status": 200, "body": {"Status": "Success", "Message": {"AffectedRows": 1}}},
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(_transport, _request):
        pytest.fail("unexpected outbound HTTP request")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny)
    for name in ("HUBSPOT_STAGE_MAP", "ZOHO_CRM_STAGE_MAP", "SALESFORCE_STAGE_MAP",
                 "LEADSQUARED_STAGE_MAP"):
        monkeypatch.delenv(name, raising=False)
    for adapter_key in CRM:
        for name in _CREDENTIALS[adapter_key]:
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def configured(monkeypatch):
    for adapter_key in CRM:
        for name, value in _CREDENTIALS[adapter_key].items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv(wb.STAGE_MAP_ENV[adapter_key], _MAPS[adapter_key])


@pytest.fixture
def respond(monkeypatch):
    seen: list[httpx.Request] = []

    def install(adapter_key):
        def handle(_transport, request):
            seen.append(request)
            reply = _REPLIES[adapter_key]
            kwargs = {"status_code": reply["status"]}
            if reply["body"] is not None:
                kwargs["json"] = reply["body"]
            return httpx.Response(**kwargs)
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
        return seen
    return install


@pytest.mark.parametrize("adapter_key", CRM)
def test_every_crm_adapter_publishes_the_writeback_tool(adapter_key):
    adapter = get_adapter(adapter_key)
    tool = next(t for t in adapter.tools() if t["name"] == wb.update_tool_name(adapter_key))
    schema = tool["input_schema"]
    assert schema["type"] == "object"
    assert "stage" in schema["required"]
    assert schema["properties"]["stage"]["enum"] == list(wb.CANONICAL_STAGES)
    assert adapter_manifest(adapter_key)["approval_class"] in ("write", "paid")
    declared = {t["name"]: t["approval_class"] for t in adapter_manifest(adapter_key)["tools"]}
    assert declared[wb.update_tool_name(adapter_key)] == "write"


@pytest.mark.parametrize("adapter_key", CRM)
def test_the_mapping_is_configuration_and_a_missing_one_is_refused(adapter_key, configured, monkeypatch):
    adapter = get_adapter(adapter_key)
    tool = wb.update_tool_name(adapter_key)
    arguments = {_lead_field(adapter_key): _RECORD[adapter_key], "stage": "visit_done"}
    monkeypatch.delenv(wb.STAGE_MAP_ENV[adapter_key], raising=False)
    with pytest.raises(IntegrationError, match=wb.STAGE_MAP_ENV[adapter_key]):
        adapter.execute(tool, arguments)


@pytest.mark.parametrize("adapter_key", CRM)
def test_missing_credentials_are_not_configured(adapter_key):
    adapter = get_adapter(adapter_key)
    with pytest.raises(NotConfigured, match=adapter_key):
        adapter.execute(wb.update_tool_name(adapter_key),
                        {_lead_field(adapter_key): _RECORD[adapter_key], "stage": "new"})


def test_the_vocabulary_rejects_a_bad_mapping():
    with pytest.raises(wb.StageMapError, match="unknown canonical stage"):
        wb.parse_stage_map("new=New;qualified=Won")
    with pytest.raises(wb.StageMapError, match="unmapped stages"):
        wb.parse_stage_map("new=New")
    with pytest.raises(wb.StageMapError, match="not stage=value"):
        wb.parse_stage_map("new")
    with pytest.raises(wb.StageMapError, match="share one provider value"):
        wb.parse_stage_map(";".join(f"{stage}=Same" for stage in wb.CANONICAL_STAGES))
    assert wb.parse_stage_map("") == {}
    assert wb.parse_stage_map(" " + _MAPS["salesforce"] + " ")["closed_won"] == "Closed - Converted"


@pytest.mark.parametrize("adapter_key", CRM)
def test_a_stage_writeback_returns_the_same_shape_everywhere(adapter_key, configured, respond):
    seen = respond(adapter_key)
    adapter = get_adapter(adapter_key)
    result = adapter.execute(wb.update_tool_name(adapter_key),
                             {_lead_field(adapter_key): _RECORD[adapter_key], "stage": "visit_done"})
    assert result.ok
    assert result.reference == _RECORD[adapter_key]
    assert set(result.raw) == {"lead_id", "stage", "provider_stage", "provider", "response"}
    assert result.raw["stage"] == "visit_done"
    assert result.raw["provider"] == adapter_key
    assert result.raw["provider_stage"] == wb.parse_stage_map(_MAPS[adapter_key])["visit_done"]
    assert len(seen) == 1


def test_salesforce_writes_the_status_and_lists_the_org_values(configured, respond, monkeypatch):
    seen = respond("salesforce")
    adapter = get_adapter("salesforce")
    result = adapter.execute("salesforce_update_lead_stage",
                             {"lead_id": _RECORD["salesforce"], "stage": "negotiation"})
    assert result.raw["provider_stage"] == "Working - Negotiation"
    request = seen[0]
    assert request.method == "PATCH"
    assert request.url.path == "/services/data/v62.0/sobjects/Lead/00Q5g00000ABCDE"
    assert json.loads(request.content) == {"Status": "Working - Negotiation"}

    describe = {"fields": [
        {"name": "LastName"},
        {"name": "Status", "picklistValues": [
            {"value": "New", "active": True},
            {"value": "Working", "active": True},
            {"value": "Old value", "active": False},
        ]},
    ]}
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request",
                        lambda _t, request: httpx.Response(200, json=describe))
    stages = adapter.execute("salesforce_list_lead_stages", {})
    assert stages.raw == {"stages": ["New", "Working"]}


def test_leadsquared_writes_the_status_attribute(configured, respond):
    seen = respond("leadsquared")
    adapter = get_adapter("leadsquared")
    adapter.execute("leadsquared_update_lead_stage",
                    {"lead_id": _RECORD["leadsquared"], "stage": "closed_won"})
    request = seen[0]
    assert request.url.path.endswith("/v2/LeadManagement.svc/Lead.Update")
    assert request.url.params["leadId"] == _RECORD["leadsquared"]
    assert json.loads(request.content) == [{"Attribute": "Status", "Value": "Won"}]


def test_leadsquared_refuses_an_update_it_cannot_confirm(configured, monkeypatch):
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request",
                        lambda _t, request: httpx.Response(
                            200, json={"Status": "Success", "Message": {"AffectedRows": 0}}))
    with pytest.raises(IntegrationError, match="did not confirm the stage change"):
        get_adapter("leadsquared").execute(
            "leadsquared_update_lead_stage",
            {"lead_id": _RECORD["leadsquared"], "stage": "contacted"})


def test_hubspot_writes_the_deal_stage_property(configured, respond):
    seen = respond("hubspot")
    get_adapter("hubspot").execute("hubspot_update_lead_stage",
                                   {"deal_id": _RECORD["hubspot"], "stage": "visit_scheduled"})
    request = seen[0]
    assert request.method == "PATCH"
    assert request.url.path == "/crm/v3/objects/deals/9876543210"
    assert json.loads(request.content) == {"properties": {"dealstage": "presentationscheduled"}}


def test_zoho_writes_the_stage_picklist_value(configured, respond):
    seen = respond("zoho_crm")
    get_adapter("zoho_crm").execute("zoho_crm_update_lead_stage",
                                    {"deal_id": _RECORD["zoho_crm"], "stage": "visit_done"})
    request = seen[0]
    assert request.method == "PUT"
    assert request.url.path == "/crm/v8/Deals"
    body = json.loads(request.content)
    assert body["data"][0] == {"id": _RECORD["zoho_crm"], "Stage": "Perception Analysis"}


def _lead_field(adapter_key: str) -> str:
    return "lead_id" if adapter_key in ("salesforce", "leadsquared") else "deal_id"
