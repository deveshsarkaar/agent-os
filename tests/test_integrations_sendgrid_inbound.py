"""SendGrid Inbound Parse: token check, local normalization, no provider traffic."""

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.sendgrid_inbound import ADAPTER as INBOUND

TOKEN = "fake-inbound-parse-token"


@pytest.fixture(autouse=True)
def no_http(monkeypatch):
    monkeypatch.delenv("SENDGRID_INBOUND_PARSE_TOKEN", raising=False)

    def fail_if_requested(_self, _request):
        pytest.fail("Inbound Parse parsing must never send a request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fail_if_requested)


def configure(monkeypatch):
    monkeypatch.setenv("SENDGRID_INBOUND_PARSE_TOKEN", TOKEN)
    assert INBOUND.configured()


def test_tool_contract():
    assert INBOUND.key == "sendgrid_inbound"
    assert INBOUND.department == "outreach"
    assert INBOUND.auth == ("SENDGRID_INBOUND_PARSE_TOKEN",)
    (tool,) = INBOUND.tools()
    assert tool["name"] == "sendgrid_inbound_parse"
    assert tool["input_schema"]["required"] == ["token"]
    assert tool["input_schema"]["additionalProperties"] is False


def test_unconfigured_adapter_refuses():
    assert not INBOUND.configured()
    with pytest.raises(NotConfigured, match="^sendgrid_inbound: not configured$"):
        INBOUND.execute("sendgrid_inbound_parse", {"token": TOKEN})


def test_parse_normalizes_a_delivery(monkeypatch):
    configure(monkeypatch)
    result = INBOUND.execute("sendgrid_inbound_parse", {
        "token": TOKEN,
        "from_email": "Buyer <buyer@example.test>".split("<")[-1].rstrip(">"),
        "to": "leads@parse.example.test, Agent <agent@example.test>",
        "subject": "3BHK Whitefield",
        "text": "Please share the price sheet.",
        "html": "<p>Please share the price sheet.</p>",
        "envelope": {"from": "buyer@example.test", "to": ["leads@parse.example.test"]},
        "attachment_info": {
            "attachment1": {"filename": "budget.pdf", "type": "application/pdf", "size": 1024},
        },
    })
    assert result.ok and result.reference == ""
    assert result.raw["from"] == "buyer@example.test"
    assert result.raw["to"] == ["leads@parse.example.test", "agent@example.test"]
    assert result.raw["subject"] == "3BHK Whitefield"
    assert result.raw["has_text"] and result.raw["has_html"]
    assert result.raw["attachments"] == [
        {"field": "attachment1", "filename": "budget.pdf", "type": "application/pdf", "size": 1024},
    ]


def test_an_unusable_attachment_size_is_dropped(monkeypatch):
    configure(monkeypatch)
    result = INBOUND.execute("sendgrid_inbound_parse", {
        "token": TOKEN,
        "attachment_info": {"attachment1": {"filename": "plan.pdf", "size": -1}},
    })
    assert result.raw["attachments"] == [
        {"field": "attachment1", "filename": "plan.pdf", "type": None, "size": None},
    ]


def test_parse_falls_back_to_the_envelope_recipients(monkeypatch):
    configure(monkeypatch)
    result = INBOUND.execute("sendgrid_inbound_parse", {
        "token": TOKEN,
        "envelope": {"from": "buyer@example.test", "to": ["leads@parse.example.test"]},
    })
    assert result.raw["from"] == "buyer@example.test"
    assert result.raw["to"] == ["leads@parse.example.test"]
    assert result.raw["attachments"] == [] and not result.raw["has_text"]


@pytest.mark.parametrize("token", ["", "wrong-token", TOKEN + " "])
def test_a_wrong_token_is_refused(monkeypatch, token):
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match="^sendgrid_inbound: invalid webhook token$"):
        INBOUND.execute("sendgrid_inbound_parse", {"token": token})


@pytest.mark.parametrize("params,problem", [
    ({"token": TOKEN, "from_email": "not-an-address"}, "invalid from_email"),
    ({"token": TOKEN, "envelope": {"to": "buyer@example.test"}}, "invalid envelope.to"),
    ({"token": TOKEN, "attachment_info": {"note": {}}}, "invalid attachment field"),
    ({"token": TOKEN, "attachment_info": {"attachment1": "not-an-object"}}, "attachment_info must be an object"),
])
def test_input_is_validated(monkeypatch, params, problem):
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match=problem):
        INBOUND.execute("sendgrid_inbound_parse", params)
