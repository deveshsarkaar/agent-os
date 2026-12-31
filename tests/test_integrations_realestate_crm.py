"""Offline provider contract tests for the real-estate CRM, SMS and eSign adapters."""

import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.integrations.adapters import leegality, leadsquared, msg91, salesforce
from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.manifest import build_manifest

_ADAPTERS = (
    salesforce.ADAPTER,
    leadsquared.ADAPTER,
    msg91.ADAPTER,
    leegality.ADAPTER,
)
_LEAD_ID = "00Q5g000001ABCDEAX"
_LSQ_ID = "cc3fef18-960b-4a60-98c0-af2ab61cee80"
_DOCUMENT_ID = "01KJPV67NZQFX5P2JRTSPSFKYY"
_PDF = "JVBERi0xLjQKJeLjz9MKMSAwIG9iago="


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
    monkeypatch.setenv("SALESFORCE_INSTANCE_URL", "https://acme.my.salesforce.com")
    for optional in ("SALESFORCE_API_VERSION", "LEADSQUARED_API_HOST", "LEEGALITY_BASE_URL"):
        monkeypatch.delenv(optional, raising=False)


@pytest.fixture
def mock_response(monkeypatch):
    def install(raw, status=200):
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
        assert set(schema.get("required", [])) <= schema["properties"].keys()
        json.dumps(schema)
        with pytest.raises(NotConfigured, match=adapter.key):
            adapter.execute(tool["name"], {})


@pytest.mark.parametrize("adapter", _ADAPTERS, ids=lambda adapter: adapter.key)
def test_manifest_classes(adapter, credentials):
    manifest = build_manifest(adapter)
    classes = {tool["name"]: tool["approval_class"] for tool in manifest["tools"]}
    if adapter is msg91.ADAPTER:
        assert classes == {
            "msg91_send_flow_sms": "paid",
            "msg91_add_dlt_template": "write",
        }
    elif adapter is leegality.ADAPTER:
        assert classes == {
            "leegality_create_sign_request": "paid",
            "leegality_get_document_status": "read",
        }
    elif adapter is salesforce.ADAPTER:
        assert classes == {
            "salesforce_create_lead": "write",
            "salesforce_update_lead": "write",
            "salesforce_find_leads": "read",
            "salesforce_update_lead_stage": "write",
            "salesforce_list_lead_stages": "read",
        }
    else:
        assert classes == {
            "leadsquared_create_lead": "write",
            "leadsquared_update_lead": "write",
            "leadsquared_get_lead": "read",
            "leadsquared_update_lead_stage": "write",
        }


# --- Salesforce -----------------------------------------------------------


def test_salesforce_create_lead(credentials, mock_response):
    seen = mock_response({"id": _LEAD_ID, "success": True, "errors": []}, status=201)
    result = salesforce.ADAPTER.execute("salesforce_create_lead", {
        "last_name": "Jain",
        "company": "Ghar Leads",
        "first_name": "Devesh",
        "email": "devesh@example.com",
        "phone": "+91 98765 43210",
        "lead_source": "Website",
    })
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == (
        "https://acme.my.salesforce.com/services/data/v62.0/sobjects/Lead"
    )
    assert request.headers["Authorization"] == "Bearer fixture-token"
    payload = json.loads(request.content)
    assert payload == {
        "LastName": "Jain",
        "Company": "Ghar Leads",
        "FirstName": "Devesh",
        "Email": "devesh@example.com",
        "Phone": "+91 98765 43210",
        "LeadSource": "Website",
    }
    assert result.reference == _LEAD_ID
    assert result.provider == "salesforce"


def test_salesforce_create_lead_requires_a_confirmed_id(credentials, mock_response):
    mock_response({"success": False, "errors": [{"statusCode": "REQUIRED_FIELD_MISSING"}]})
    with pytest.raises(IntegrationError, match="did not confirm a record ID"):
        salesforce.ADAPTER.execute("salesforce_create_lead", {
            "last_name": "Jain", "company": "Ghar Leads",
        })


def test_salesforce_update_lead_sends_a_patch(credentials, mock_response):
    seen = mock_response({}, status=204)
    result = salesforce.ADAPTER.execute("salesforce_update_lead", {
        "lead_id": _LEAD_ID,
        "status": "Working - Contacted",
        "city": "Pune",
    })
    (request,) = seen
    assert request.method == "PATCH"
    assert str(request.url).endswith(f"/sobjects/Lead/{_LEAD_ID}")
    assert json.loads(request.content) == {"Status": "Working - Contacted", "City": "Pune"}
    assert result.reference == _LEAD_ID


def test_salesforce_update_lead_needs_one_field(credentials, mock_response):
    mock_response({}, status=204)
    with pytest.raises(IntegrationError, match="invalid input"):
        salesforce.ADAPTER.execute("salesforce_update_lead", {"lead_id": _LEAD_ID})


def test_salesforce_find_leads_queries_soql(credentials, mock_response):
    seen = mock_response({"totalSize": 1, "done": True, "records": [{"Id": _LEAD_ID}]})
    result = salesforce.ADAPTER.execute("salesforce_find_leads", {
        "email": "devesh@example.com", "limit": 3,
    })
    (request,) = seen
    assert request.method == "GET"
    assert str(request.url).startswith("https://acme.my.salesforce.com/services/data/v62.0/query?")
    soql = parse_qs(request.url.query.decode())["q"][0]
    assert soql.startswith("SELECT Id, FirstName, LastName, Company, Email, Phone")
    assert "FROM Lead WHERE Email = 'devesh@example.com'" in soql
    assert soql.endswith("ORDER BY CreatedDate DESC LIMIT 3")
    assert result.reference == _LEAD_ID


def test_salesforce_find_leads_escapes_a_quote(credentials, mock_response):
    seen = mock_response({"totalSize": 0, "done": True, "records": []})
    result = salesforce.ADAPTER.execute("salesforce_find_leads", {
        "email": "o'brien@example.com",
    })
    soql = parse_qs(seen[0].url.query.decode())["q"][0]
    assert "Email = 'o\\'brien@example.com'" in soql
    assert result.reference == ""


def test_salesforce_find_leads_needs_exactly_one_key(credentials, mock_response):
    mock_response({"totalSize": 0, "done": True, "records": []})
    with pytest.raises(IntegrationError, match="invalid input"):
        salesforce.ADAPTER.execute("salesforce_find_leads", {})
    with pytest.raises(IntegrationError, match="invalid input"):
        salesforce.ADAPTER.execute("salesforce_find_leads", {
            "email": "devesh@example.com", "phone": "+91 98765 43210",
        })


def test_salesforce_refuses_a_foreign_instance_url(credentials, monkeypatch, mock_response):
    mock_response({"id": _LEAD_ID, "success": True})
    for bad in ("http://acme.my.salesforce.com", "https://evil.example.com",
                "https://acme.my.salesforce.com/services"):
        monkeypatch.setenv("SALESFORCE_INSTANCE_URL", bad)
        with pytest.raises(IntegrationError, match="unsupported instance URL"):
            salesforce.ADAPTER.execute("salesforce_create_lead", {
                "last_name": "Jain", "company": "Ghar Leads",
            })


def test_salesforce_refuses_an_unsupported_api_version(credentials, monkeypatch, mock_response):
    mock_response({"id": _LEAD_ID, "success": True}, status=201)
    monkeypatch.setenv("SALESFORCE_API_VERSION", "62")
    with pytest.raises(IntegrationError, match="unsupported API version"):
        salesforce.ADAPTER.execute("salesforce_create_lead", {
            "last_name": "Jain", "company": "Ghar Leads",
        })


def test_salesforce_honours_a_pinned_api_version(credentials, monkeypatch, mock_response):
    seen = mock_response({"id": _LEAD_ID, "success": True}, status=201)
    monkeypatch.setenv("SALESFORCE_API_VERSION", "64.0")
    salesforce.ADAPTER.execute("salesforce_create_lead", {
        "last_name": "Jain", "company": "Ghar Leads",
    })
    assert "/services/data/v64.0/sobjects/Lead" in str(seen[0].url)


# --- LeadSquared ----------------------------------------------------------


def test_leadsquared_create_lead_sends_attribute_pairs(credentials, mock_response):
    seen = mock_response({"Status": "Success", "Message": {"Id": _LSQ_ID}})
    result = leadsquared.ADAPTER.execute("leadsquared_create_lead", {
        "first_name": "Devesh",
        "last_name": "Jain",
        "email": "devesh@example.com",
        "phone": "+91-9876543210",
        "city": "Pune",
    })
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == (
        "https://api-in21.leadsquared.com/v2/LeadManagement.svc/Lead.Create"
    )
    assert request.headers["x-LSQ-AccessKey"] == "fixture-token"
    assert request.headers["x-LSQ-SecretKey"] == "fixture-token"
    assert json.loads(request.content) == [
        {"Attribute": "FirstName", "Value": "Devesh"},
        {"Attribute": "LastName", "Value": "Jain"},
        {"Attribute": "EmailAddress", "Value": "devesh@example.com"},
        {"Attribute": "Phone", "Value": "+91-9876543210"},
        {"Attribute": "mx_City", "Value": "Pune"},
    ]
    assert result.reference == _LSQ_ID


def test_leadsquared_create_lead_needs_an_identifier(credentials, mock_response):
    mock_response({"Status": "Success", "Message": {"Id": _LSQ_ID}})
    with pytest.raises(IntegrationError, match="invalid input"):
        leadsquared.ADAPTER.execute("leadsquared_create_lead", {"first_name": "Devesh"})


def test_leadsquared_update_lead_passes_the_lead_id(credentials, mock_response):
    seen = mock_response({"Status": "Success", "Message": {"AffectedRows": 1}})
    result = leadsquared.ADAPTER.execute("leadsquared_update_lead", {
        "lead_id": _LSQ_ID, "source": "Site visit",
    })
    (request,) = seen
    assert request.method == "POST"
    assert request.url.path.endswith("/v2/LeadManagement.svc/Lead.Update")
    assert parse_qs(request.url.query.decode()) == {"leadId": [_LSQ_ID]}
    assert json.loads(request.content) == [{"Attribute": "Source", "Value": "Site visit"}]
    assert result.reference == _LSQ_ID


def test_leadsquared_update_lead_refuses_a_silent_no_op(credentials, mock_response):
    mock_response({"Status": "Success", "Message": {"AffectedRows": 0}})
    with pytest.raises(IntegrationError, match="did not confirm the update"):
        leadsquared.ADAPTER.execute("leadsquared_update_lead", {
            "lead_id": _LSQ_ID, "source": "Site visit",
        })


def test_leadsquared_get_lead_reads_one_record(credentials, mock_response):
    seen = mock_response([{"ProspectID": _LSQ_ID, "FirstName": "Devesh"}])
    result = leadsquared.ADAPTER.execute("leadsquared_get_lead", {"lead_id": _LSQ_ID})
    (request,) = seen
    assert request.method == "GET"
    assert request.url.path.endswith("/v2/LeadManagement.svc/Leads.GetById")
    assert parse_qs(request.url.query.decode()) == {"id": [_LSQ_ID]}
    assert result.reference == _LSQ_ID


def test_leadsquared_get_lead_handles_an_unknown_lead(credentials, mock_response):
    mock_response([])
    result = leadsquared.ADAPTER.execute("leadsquared_get_lead", {"lead_id": _LSQ_ID})
    assert result.reference == ""
    assert result.raw == {"records": []}


def test_leadsquared_host_override_is_validated(credentials, monkeypatch, mock_response):
    seen = mock_response({"Status": "Success", "Message": {"Id": _LSQ_ID}})
    monkeypatch.setenv("LEADSQUARED_API_HOST", "https://api-in10.leadsquared.com")
    leadsquared.ADAPTER.execute("leadsquared_create_lead", {"email": "devesh@example.com"})
    assert str(seen[0].url).startswith("https://api-in10.leadsquared.com/v2/")
    for bad in ("http://api-in10.leadsquared.com", "https://evil.example.com",
                "https://api-in10.leadsquared.com/v2"):
        monkeypatch.setenv("LEADSQUARED_API_HOST", bad)
        with pytest.raises(IntegrationError, match="unsupported API host"):
            leadsquared.ADAPTER.execute(
                "leadsquared_create_lead", {"email": "devesh@example.com"}
            )


# --- MSG91 ----------------------------------------------------------------


def test_msg91_sends_one_flow_template(credentials, mock_response):
    seen = mock_response({"message": "5e1e93cad6fc054d8e759a5b", "type": "success"})
    result = msg91.ADAPTER.execute("msg91_send_flow_sms", {
        "template_id": "65a1b2c3d4e5f6a7b8c9d0e1",
        "recipients": [
            {"mobile": "919876543210", "variables": {"VAR1": "Devesh", "VAR2": "Pune"}},
            {"mobile": "919876543211"},
        ],
    })
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == "https://control.msg91.com/api/v5/flow"
    assert request.headers["authkey"] == "fixture-token"
    assert json.loads(request.content) == {
        "template_id": "65a1b2c3d4e5f6a7b8c9d0e1",
        "short_url": "0",
        "recipients": [
            {"mobiles": "919876543210", "VAR1": "Devesh", "VAR2": "Pune"},
            {"mobiles": "919876543211"},
        ],
    }
    assert result.reference == "5e1e93cad6fc054d8e759a5b"


def test_msg91_refuses_a_provider_error(credentials, mock_response):
    mock_response({"message": "Invalid template", "type": "error"})
    with pytest.raises(IntegrationError, match="provider refused the SMS"):
        msg91.ADAPTER.execute("msg91_send_flow_sms", {
            "template_id": "65a1b2c3d4e5f6a7b8c9d0e1",
            "recipients": [{"mobile": "919876543210"}],
        })


def test_msg91_validates_recipients(credentials, mock_response):
    mock_response({"message": "x", "type": "success"})
    for params in (
        {"template_id": "65a1b2c3d4e5f6a7b8c9d0e1", "recipients": []},
        {"template_id": "65a1b2c3d4e5f6a7b8c9d0e1",
         "recipients": [{"mobile": "0876543210"}]},
        {"template_id": "65a1b2c3d4e5f6a7b8c9d0e1",
         "recipients": [{"mobile": "919876543210", "variables": {"bad key": "x"}}]},
    ):
        with pytest.raises(IntegrationError, match="invalid input"):
            msg91.ADAPTER.execute("msg91_send_flow_sms", params)


# --- Leegality ------------------------------------------------------------


def test_leegality_creates_a_sign_request(credentials, mock_response):
    seen = mock_response({
        "status": 1,
        "messages": [{"code": "simpleWorkFlow.success",
                      "message": "Invitations sent successfully."}],
        "data": {
            "documentId": _DOCUMENT_ID,
            "irn": "GL-2026-001",
            "invitees": [{"name": "Devesh Jain", "signUrl": "https://app1.leegality.com/s/x"}],
        },
    })
    result = leegality.ADAPTER.execute("leegality_create_sign_request", {
        "profile_id": "7WMVrYf",
        "document_name": "Leave and License - Pune",
        "document_base64": _PDF,
        "invitees": [
            {"name": "Devesh Jain", "email": "devesh@example.com", "phone": "9876543210"},
            {"name": "Site Owner", "phone": "9876543211"},
        ],
        "irn": "GL-2026-001",
    })
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == "https://app1.leegality.com/api/v3.0/sign/request"
    assert request.headers["X-Auth-Token"] == "fixture-token"
    assert "Authorization" not in request.headers
    assert json.loads(request.content) == {
        "profileId": "7WMVrYf",
        "file": {"name": "Leave and License - Pune", "file": _PDF},
        "invitees": [
            {"name": "Devesh Jain", "email": "devesh@example.com", "phone": "9876543210"},
            {"name": "Site Owner", "phone": "9876543211"},
        ],
        "irn": "GL-2026-001",
    }
    assert result.reference == _DOCUMENT_ID


def test_leegality_refuses_a_rejected_request(credentials, mock_response):
    mock_response({"status": 0, "messages": [{"code": "workflow.notFound"}], "data": {}})
    with pytest.raises(IntegrationError, match="rejected the signing request"):
        leegality.ADAPTER.execute("leegality_create_sign_request", {
            "profile_id": "7WMVrYf",
            "document_name": "Leave and License",
            "document_base64": _PDF,
            "invitees": [{"name": "Devesh Jain", "email": "devesh@example.com"}],
        })


def test_leegality_needs_a_reachable_invitee(credentials, mock_response):
    mock_response({"status": 1, "data": {"documentId": _DOCUMENT_ID}})
    with pytest.raises(IntegrationError, match="invalid input"):
        leegality.ADAPTER.execute("leegality_create_sign_request", {
            "profile_id": "7WMVrYf",
            "document_name": "Leave and License",
            "document_base64": _PDF,
            "invitees": [{"name": "Devesh Jain"}],
        })


def test_leegality_reads_document_status(credentials, mock_response):
    seen = mock_response({"documentId": _DOCUMENT_ID, "documentStatus": "Sent"})
    result = leegality.ADAPTER.execute(
        "leegality_get_document_status", {"document_id": _DOCUMENT_ID}
    )
    (request,) = seen
    assert request.method == "GET"
    assert request.url.path.endswith("/api/v3.3/document/details")
    assert parse_qs(request.url.query.decode()) == {"documentId": [_DOCUMENT_ID]}
    assert result.reference == _DOCUMENT_ID


def test_leegality_sandbox_base_url_only(credentials, monkeypatch, mock_response):
    seen = mock_response({"documentId": _DOCUMENT_ID, "documentStatus": "Sent"})
    monkeypatch.setenv("LEEGALITY_BASE_URL", "https://sandbox.leegality.com")
    leegality.ADAPTER.execute("leegality_get_document_status", {"document_id": _DOCUMENT_ID})
    assert str(seen[0].url).startswith("https://sandbox.leegality.com/api/v3.3/")
    for bad in ("http://sandbox.leegality.com", "https://evil.example.com"):
        monkeypatch.setenv("LEEGALITY_BASE_URL", bad)
        with pytest.raises(IntegrationError, match="unsupported base URL"):
            leegality.ADAPTER.execute(
                "leegality_get_document_status", {"document_id": _DOCUMENT_ID}
            )
