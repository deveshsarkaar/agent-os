"""Slack notification tools: request contract and Web API ok/error handling."""

import json
import logging

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.slack_notify import ADAPTER as SLACK

TOKEN = "xoxb-fake-slack-bot-token"


@pytest.fixture(autouse=True)
def fake_http(monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    responses = []
    requests = []

    def handle_request(self, request):
        requests.append(request)
        assert responses, "Unexpected provider HTTP request"
        return responses.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests, responses


def configure(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", TOKEN)
    assert SLACK.configured()


def test_tool_contract():
    assert SLACK.key == "slack_notify"
    assert SLACK.department == "outreach"
    assert SLACK.auth == ("SLACK_BOT_TOKEN",)
    assert SLACK.base_url == "https://slack.com"
    tools = {tool["name"]: tool for tool in SLACK.tools()}
    assert set(tools) == {"slack_post_message", "slack_list_channels"}
    assert tools["slack_post_message"]["input_schema"]["required"] == ["channel", "text"]
    assert tools["slack_list_channels"]["input_schema"].get("required", []) == []


def test_unconfigured_adapter_sends_nothing(fake_http):
    requests, _ = fake_http
    assert not SLACK.configured()
    for tool in SLACK.tools():
        with pytest.raises(NotConfigured, match="^slack_notify: not configured$"):
            SLACK.execute(tool["name"], {})
    assert requests == []


def test_post_message_uses_the_documented_method(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "1767225600.000100"}))
    result = SLACK.execute("slack_post_message", {
        "channel": "C123",
        "text": "New 3BHK lead from 99acres",
        "blocks": [{"type": "section", "text": {"type": "plain_text", "text": "New lead"}}],
        "unfurl_links": False,
    })
    request = requests[0]
    assert request.method == "POST"
    assert request.url.host == "slack.com"
    assert request.url.path == "/api/chat.postMessage"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "channel": "C123",
        "text": "New 3BHK lead from 99acres",
        "blocks": [{"type": "section", "text": {"type": "plain_text", "text": "New lead"}}],
        "unfurl_links": False,
    }
    assert result.ok and result.reference == "1767225600.000100"


def test_slack_answers_errors_with_a_200(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"ok": False, "error": "channel_not_found"}))
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError) as raised:
        SLACK.execute("slack_post_message", {"channel": "C404", "text": "Hello"})
    assert str(raised.value) == "slack_notify: provider refused the call (channel_not_found)"
    assert TOKEN not in caplog.text and TOKEN not in str(raised.value)
    assert len(requests) == 1


def test_an_unexpected_error_shape_is_not_echoed(monkeypatch, fake_http):
    _, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"ok": False, "error": f"token={TOKEN}"}))
    with pytest.raises(IntegrationError) as raised:
        SLACK.execute("slack_post_message", {"channel": "C123", "text": "Hello"})
    assert str(raised.value) == "slack_notify: provider refused the call (unknown error)"


def test_a_post_without_a_ts_is_an_error(monkeypatch, fake_http):
    _, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"ok": True, "channel": "C123"}))
    with pytest.raises(IntegrationError, match="missing message ts"):
        SLACK.execute("slack_post_message", {"channel": "C123", "text": "Hello"})


def test_list_channels_pages_with_a_cursor(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={
        "ok": True,
        "channels": [{"id": "C123", "name": "leads"}],
        "response_metadata": {"next_cursor": "dXNlcjpVMEc5V0ZYTlo"},
    }))
    result = SLACK.execute("slack_list_channels", {"limit": 50})
    request = requests[0]
    assert request.method == "GET"
    assert request.url.path == "/api/conversations.list"
    assert dict(request.url.params) == {"types": "public_channel", "exclude_archived": "true", "limit": "50"}
    assert result.reference == "dXNlcjpVMEc5V0ZYTlo"
    assert result.raw["channels"][0]["name"] == "leads"


@pytest.mark.parametrize("action,params,problem", [
    ("slack_post_message", {"channel": "", "text": "Hello"}, "invalid channel"),
    ("slack_post_message", {"channel": "C123", "text": "   "}, "text must be 1-4000"),
    ("slack_post_message", {"channel": "C123", "text": "Hello", "thread_ts": "not-a-ts"}, "invalid thread_ts"),
    ("slack_post_message", {"channel": "C123", "text": "Hello", "blocks": ["plain"]}, "invalid blocks"),
    ("slack_list_channels", {"limit": 201}, "invalid limit"),
])
def test_input_is_validated_before_transport(monkeypatch, fake_http, action, params, problem):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match=problem):
        SLACK.execute(action, params)
    assert requests == []
