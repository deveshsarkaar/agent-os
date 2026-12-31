"""Google Business Profile review tools: request contract, mocked provider traffic."""

import logging

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.google_business import ADAPTER as GBP

TOKEN = "fake-gbp-access-token"
ACCOUNT = "1045678901"
LOCATION = "7654321098765432109"
REVIEW = "AbCdEfGhIjKlMnOpQrStUvWxYz1234567890"


@pytest.fixture(autouse=True)
def fake_http(monkeypatch):
    monkeypatch.delenv("GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN", raising=False)
    responses = []
    requests = []

    def handle_request(self, request):
        requests.append(request)
        assert responses, "Unexpected provider HTTP request"
        return responses.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests, responses


def configure(monkeypatch):
    monkeypatch.setenv("GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN", TOKEN)
    assert GBP.configured()


def test_tool_contract():
    assert GBP.key == "google_business"
    assert GBP.department == "content"
    assert GBP.auth == ("GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN",)
    assert GBP.base_url == "https://mybusiness.googleapis.com"
    tools = {tool["name"]: tool for tool in GBP.tools()}
    assert set(tools) == {
        "google_business_list_reviews",
        "google_business_get_review",
        "google_business_reply_to_review",
        "google_business_delete_reply",
    }
    assert tools["google_business_list_reviews"]["input_schema"]["required"] == ["account_id", "location_id"]
    assert tools["google_business_get_review"]["input_schema"]["required"] == [
        "account_id", "location_id", "review_id",
    ]
    assert tools["google_business_reply_to_review"]["input_schema"]["required"] == [
        "account_id", "location_id", "review_id", "comment",
    ]
    assert tools["google_business_delete_reply"]["input_schema"]["required"] == [
        "account_id", "location_id", "review_id",
    ]
    for tool in tools.values():
        assert tool["input_schema"]["additionalProperties"] is False


def test_unconfigured_adapter_sends_nothing(fake_http):
    requests, _ = fake_http
    assert not GBP.configured()
    for tool in GBP.tools():
        with pytest.raises(NotConfigured, match="^google_business: not configured$"):
            GBP.execute(tool["name"], {})
    assert requests == []


def test_list_reviews_reads_the_documented_path(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={
        "reviews": [{"reviewId": REVIEW, "starRating": "FOUR"}],
        "averageRating": 4.0,
        "totalReviewCount": 1,
        "nextPageToken": "next-page",
    }))
    result = GBP.execute("google_business_list_reviews", {
        "account_id": ACCOUNT, "location_id": LOCATION, "page_size": 50, "order_by": "rating desc",
    })
    request = requests[0]
    assert request.method == "GET"
    assert request.url.host == "mybusiness.googleapis.com"
    assert request.url.path == f"/v4/accounts/{ACCOUNT}/locations/{LOCATION}/reviews"
    assert dict(request.url.params) == {"pageSize": "50", "orderBy": "rating desc"}
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert result.ok and result.reference == "next-page"
    assert result.raw["totalReviewCount"] == 1


def test_list_reviews_without_a_next_page_has_no_reference(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"reviews": [], "totalReviewCount": 0}))
    result = GBP.execute("google_business_list_reviews", {"account_id": ACCOUNT, "location_id": LOCATION})
    assert result.ok and result.reference == ""
    assert dict(requests[0].url.params) == {}


def test_reply_puts_a_review_reply(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"comment": "Thank you", "updateTime": "2026-12-31T04:00:00Z"}))
    result = GBP.execute("google_business_reply_to_review", {
        "account_id": ACCOUNT, "location_id": LOCATION, "review_id": REVIEW,
        "comment": "Thank you for the visit.",
    })
    request = requests[0]
    assert request.method == "PUT"
    assert request.url.path == f"/v4/accounts/{ACCOUNT}/locations/{LOCATION}/reviews/{REVIEW}/reply"
    assert request.content == b'{"comment":"Thank you for the visit."}'
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert result.ok and result.reference == "2026-12-31T04:00:00Z"


def test_get_review_reads_the_documented_path(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={
        "reviewId": REVIEW,
        "starRating": "FIVE",
        "comment": "Sold our flat in a week.",
        "reviewReply": {"comment": "Thank you!", "updateTime": "2026-12-30T09:00:00Z"},
    }))
    result = GBP.execute("google_business_get_review", {
        "account_id": ACCOUNT, "location_id": LOCATION, "review_id": REVIEW,
    })
    request = requests[0]
    assert request.method == "GET"
    assert request.url.path == f"/v4/accounts/{ACCOUNT}/locations/{LOCATION}/reviews/{REVIEW}"
    assert dict(request.url.params) == {}
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert result.ok and result.reference == REVIEW
    assert result.raw["reviewReply"]["comment"] == "Thank you!"


@pytest.mark.parametrize("body,problem", [
    ({"reviewId": "someone-elses-review"}, "provider answered about another review"),
    ({"starRating": "FIVE"}, "response did not confirm the review"),
])
def test_get_review_refuses_an_answer_about_another_review(monkeypatch, fake_http, body, problem):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json=body))
    with pytest.raises(IntegrationError, match=problem):
        GBP.execute("google_business_get_review", {
            "account_id": ACCOUNT, "location_id": LOCATION, "review_id": REVIEW,
        })
    assert len(requests) == 1


def test_delete_reply_deletes_the_documented_path(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={}))
    result = GBP.execute("google_business_delete_reply", {
        "account_id": ACCOUNT, "location_id": LOCATION, "review_id": REVIEW,
    })
    request = requests[0]
    assert request.method == "DELETE"
    assert request.url.path == f"/v4/accounts/{ACCOUNT}/locations/{LOCATION}/reviews/{REVIEW}/reply"
    assert request.content == b""
    assert result.ok and result.reference == REVIEW
    assert result.raw == {"review_id": REVIEW, "reply": "deleted"}


@pytest.mark.parametrize("reply", [
    {"status_code": 200, "json": {"error": {"message": "review not found"}}},
    {"status_code": 200, "content": b"<html>sign in</html>"},
])
def test_delete_reply_refuses_an_unconfirmed_answer(monkeypatch, fake_http, reply):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(**reply))
    with pytest.raises(IntegrationError, match="google_business"):
        GBP.execute("google_business_delete_reply", {
            "account_id": ACCOUNT, "location_id": LOCATION, "review_id": REVIEW,
        })
    assert len(requests) == 1


@pytest.mark.parametrize("action,params,problem", [
    ("google_business_list_reviews", {"account_id": "../etc", "location_id": LOCATION}, "invalid or missing account_id"),
    ("google_business_list_reviews", {"account_id": ACCOUNT, "location_id": "a/b"}, "invalid or missing location_id"),
    ("google_business_list_reviews", {"account_id": ACCOUNT, "location_id": LOCATION, "page_size": 51}, "invalid page_size"),
    ("google_business_list_reviews", {"account_id": ACCOUNT, "location_id": LOCATION, "order_by": "starRating"}, "invalid order_by"),
    ("google_business_reply_to_review", {"account_id": ACCOUNT, "location_id": LOCATION,
                             "review_id": REVIEW, "comment": "   "}, "comment must be 1-4096"),
    ("google_business_get_review", {"account_id": ACCOUNT, "location_id": LOCATION,
                                    "review_id": "../reviews"}, "invalid or missing review_id"),
    ("google_business_delete_reply", {"account_id": ACCOUNT, "location_id": LOCATION,
                                       "review_id": "a/b"}, "invalid or missing review_id"),
])
def test_input_is_validated_before_transport(monkeypatch, fake_http, action, params, problem):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match=problem):
        GBP.execute(action, params)
    assert requests == []


def test_provider_error_keeps_the_credential_out_of_the_message(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(403, json={"error": {"message": f"bad token {TOKEN}"}}))
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError) as raised:
        GBP.execute("google_business_list_reviews", {"account_id": ACCOUNT, "location_id": LOCATION})
    assert str(raised.value) == "google_business: HTTP 403"
    assert TOKEN not in caplog.text and TOKEN not in str(raised.value)
    assert len(requests) == 1
