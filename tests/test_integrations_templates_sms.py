"""WhatsApp template management and the MSG91 DLT template path.

All provider traffic is mocked; nothing here contacts Meta or MSG91.
"""

import json

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.msg91 import ADAPTER as MSG91
from app.integrations.adapters.whatsapp_cloud import ADAPTER as WHATSAPP_CLOUD

WABA = "102290129340398"
TEMPLATE = {
    "id": "594425479261596",
    "name": "visit_reminder",
    "language": "en",
    "category": "UTILITY",
    "status": "APPROVED",
    "quality_score": {"score": "GREEN"},
    "last_updated_time": 1767225600,
    "components": [{"type": "BODY", "text": "Reminder: {{1}} at {{2}}"}],
}
LIST_RESPONSE = {
    "data": [TEMPLATE],
    "paging": {"cursors": {"before": "MAZDZD", "after": "MjQZD"}},
}


@pytest.fixture(autouse=True)
def provider_env(monkeypatch):
    for name in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID", "WHATSAPP_BUSINESS_ACCOUNT_ID",
                 "MSG91_AUTH_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_http(monkeypatch):
    requests = []
    responses = []

    def handle_request(self, request):
        requests.append(request)
        assert responses, "Unexpected provider HTTP request"
        return responses.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests, responses


def configure_whatsapp(monkeypatch, with_account=True):
    monkeypatch.setenv("WHATSAPP_TOKEN", "fake-meta-token")
    monkeypatch.setenv("WHATSAPP_PHONE_ID", "1234567890")
    if with_account:
        monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", WABA)


def test_list_templates_reads_the_documented_edge(monkeypatch, fake_http):
    requests, responses = fake_http
    configure_whatsapp(monkeypatch)
    responses.append(httpx.Response(200, json=LIST_RESPONSE))
    result = WHATSAPP_CLOUD.execute("whatsapp_cloud_list_templates",
                                    {"status": "APPROVED", "limit": 5})
    (request,) = requests
    assert request.method == "GET"
    assert str(request.url).startswith(f"https://graph.facebook.com/v23.0/{WABA}/message_templates?")
    assert "fields=id%2Cname%2Clanguage%2Ccategory%2Cstatus" in str(request.url)
    assert "status=APPROVED" in str(request.url) and "limit=5" in str(request.url)
    assert request.headers["authorization"] == "Bearer fake-meta-token"
    assert result.raw == {
        "count": 1,
        "templates": [{
            "id": "594425479261596",
            "name": "visit_reminder",
            "language": "en",
            "category": "UTILITY",
            "status": "APPROVED",
            "quality_score": "GREEN",
            "rejected_reason": None,
            "updated_at": 1767225600,
        }],
        "next": "MjQZD",
    }


def test_list_templates_takes_no_filters(monkeypatch, fake_http):
    requests, responses = fake_http
    configure_whatsapp(monkeypatch)
    responses.append(httpx.Response(200, json={"data": []}))
    result = WHATSAPP_CLOUD.execute("whatsapp_cloud_list_templates", {})
    assert result.raw == {"count": 0, "templates": [], "next": None}
    assert "status=" not in str(requests[0].url)


@pytest.mark.parametrize("params,message", [
    ({"status": "approved"}, "unsupported template status"),
    ({"name": "Visit Reminder"}, "invalid template name"),
    ({"limit": 0}, "limit must be 1 to 100"),
    ({"limit": True}, "limit must be 1 to 100"),
    ({"after": ""}, "invalid paging cursor"),
])
def test_list_templates_refuses_bad_filters_before_any_request(monkeypatch, fake_http, params, message):
    requests, _ = fake_http
    configure_whatsapp(monkeypatch)
    with pytest.raises(IntegrationError, match=message):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_list_templates", params)
    assert requests == []


def test_template_tools_need_the_business_account_id(monkeypatch, fake_http):
    requests, _ = fake_http
    configure_whatsapp(monkeypatch, with_account=False)
    with pytest.raises(NotConfigured, match="^whatsapp_cloud: not configured$"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_list_templates", {})
    assert requests == []


def test_create_template_posts_the_documented_body(monkeypatch, fake_http):
    requests, responses = fake_http
    configure_whatsapp(monkeypatch)
    responses.append(httpx.Response(200, json={"id": "594425479261596", "status": "PENDING",
                                               "category": "UTILITY"}))
    components = [{"type": "BODY", "text": "Reminder: {{1}} at {{2}}",
                   "example": {"body_text": [["Asha", "11:00 AM"]]}}]
    result = WHATSAPP_CLOUD.execute("whatsapp_cloud_create_template", {
        "name": "visit_reminder", "language": "en", "category": "UTILITY",
        "components": components, "allow_category_change": True,
    })
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == f"https://graph.facebook.com/v23.0/{WABA}/message_templates"
    assert json.loads(request.content) == {
        "name": "visit_reminder", "language": "en", "category": "UTILITY",
        "components": components, "allow_category_change": True,
    }
    assert result.reference == "594425479261596"


@pytest.mark.parametrize("overrides,message", [
    ({"name": "Visit Reminder"}, "lowercase letters"),
    ({"language": "english"}, "language code"),
    ({"category": "PROMO"}, "category must be one of"),
    ({"components": []}, "components must be an array of objects"),
    ({"components": [{"type": "BODY"}, "text"]}, "components must be an array of objects"),
    ({"allow_category_change": "yes"}, "allow_category_change must be a boolean"),
])
def test_create_template_refuses_bad_input_before_any_request(monkeypatch, fake_http, overrides, message):
    requests, _ = fake_http
    configure_whatsapp(monkeypatch)
    params = {"name": "visit_reminder", "language": "en", "category": "UTILITY",
              "components": [{"type": "BODY", "text": "hi"}], **overrides}
    with pytest.raises(IntegrationError, match=message):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_create_template", params)
    assert requests == []


def test_create_template_needs_a_template_id(monkeypatch, fake_http):
    _, responses = fake_http
    configure_whatsapp(monkeypatch)
    responses.append(httpx.Response(200, json={"status": "PENDING"}))
    with pytest.raises(IntegrationError, match="response lacks a template ID"):
        WHATSAPP_CLOUD.execute("whatsapp_cloud_create_template", {
            "name": "visit_reminder", "language": "en", "category": "UTILITY",
            "components": [{"type": "BODY", "text": "hi"}],
        })


def test_a_provider_error_stays_an_integration_error(monkeypatch, fake_http):
    _, responses = fake_http
    configure_whatsapp(monkeypatch)
    responses.append(httpx.Response(400, json={"error": {"message": "sensitive detail"}}))
    with pytest.raises(IntegrationError, match="^whatsapp_cloud: HTTP 400$") as raised:
        WHATSAPP_CLOUD.execute("whatsapp_cloud_list_templates", {})
    assert "sensitive detail" not in str(raised.value)


def test_msg91_add_dlt_template_posts_a_multipart_body(monkeypatch, fake_http):
    requests, responses = fake_http
    monkeypatch.setenv("MSG91_AUTH_KEY", "fake-msg91-key")
    responses.append(httpx.Response(200, json={
        "data": {"msg": "Template created successfully", "template_id": "669a29fbd6fc053066739b42"},
        "status": "success", "hasError": False, "errors": [],
    }))
    result = MSG91.execute("msg91_add_dlt_template", {
        "template": "Aapki visit confirm hai, {#var#} par.",
        "sender_id": "PRPVNC",
        "template_name": "visit_confirm",
        "dlt_template_id": "1707169876543210987",
    })
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://control.msg91.com/api/v5/sms/addTemplate"
    assert request.headers["authkey"] == "fake-msg91-key"
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.read()  # a multipart body is streamed until read
    for field, value in (("template", "Aapki visit confirm hai, {#var#} par."),
                         ("sender_id", "PRPVNC"), ("template_name", "visit_confirm"),
                         ("dlt_template_id", "1707169876543210987"), ("smsType", "NORMAL")):
        assert f'name="{field}"'.encode() in body
        assert value.encode() in body
    assert result.reference == "669a29fbd6fc053066739b42"


@pytest.mark.parametrize("overrides,message", [
    ({"template": ""}, "invalid input"),
    ({"sender_id": "PRPVNCEXTRA"}, "invalid input"),
    ({"dlt_template_id": "abc"}, "invalid input"),
    ({"template_name": "visit/confirm"}, "invalid input"),
    ({"sms_type": "PROMO"}, "invalid input"),
])
def test_msg91_add_dlt_template_refuses_bad_input(monkeypatch, fake_http, overrides, message):
    requests, _ = fake_http
    monkeypatch.setenv("MSG91_AUTH_KEY", "fake-msg91-key")
    params = {"template": "Aapki visit confirm hai.", "sender_id": "PRPVNC",
              "template_name": "visit_confirm", "dlt_template_id": "1707169876543210987",
              **overrides}
    with pytest.raises(IntegrationError, match=message):
        MSG91.execute("msg91_add_dlt_template", params)
    assert requests == []


def test_msg91_add_dlt_template_needs_a_template_id(monkeypatch, fake_http):
    _, responses = fake_http
    monkeypatch.setenv("MSG91_AUTH_KEY", "fake-msg91-key")
    responses.append(httpx.Response(200, json={"status": "success", "data": {}}))
    with pytest.raises(IntegrationError, match="did not confirm a template ID"):
        MSG91.execute("msg91_add_dlt_template", {
            "template": "Aapki visit confirm hai.", "sender_id": "PRPVNC",
            "template_name": "visit_confirm", "dlt_template_id": "1707169876543210987",
        })


def test_msg91_flow_send_passes_the_dlt_sender(monkeypatch, fake_http):
    requests, responses = fake_http
    monkeypatch.setenv("MSG91_AUTH_KEY", "fake-msg91-key")
    responses.append(httpx.Response(200, json={"type": "success", "message": "req_123"}))
    MSG91.execute("msg91_send_flow_sms", {
        "template_id": "tpl_123456",
        "recipients": [{"mobile": "919876543210", "variables": {"VAR1": "Devesh"}}],
        "sender": "PRPVNC",
    })
    (request,) = requests
    payload = json.loads(request.content)
    assert payload["sender"] == "PRPVNC"
    assert payload["recipients"] == [{"mobiles": "919876543210", "VAR1": "Devesh"}]


def test_msg91_flow_send_without_a_sender_is_unchanged(monkeypatch, fake_http):
    requests, responses = fake_http
    monkeypatch.setenv("MSG91_AUTH_KEY", "fake-msg91-key")
    responses.append(httpx.Response(200, json={"type": "success", "message": "req_123"}))
    MSG91.execute("msg91_send_flow_sms", {
        "template_id": "tpl_123456",
        "recipients": [{"mobile": "919876543210", "variables": {"VAR1": "Devesh"}}],
    })
    assert "sender" not in json.loads(requests[0].content)
