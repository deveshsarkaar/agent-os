"""Listing-post contract tests for the content adapters. Every effect is intercepted at HTTP transport."""

import json

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.buffer import ADAPTER as BUFFER
from app.integrations.adapters.instagram_graph import ADAPTER as INSTAGRAM
from app.integrations.adapters.linkedin import ADAPTER as LINKEDIN

_FAKE = "example-credential-only"
_ADAPTERS = (INSTAGRAM, LINKEDIN, BUFFER)
_IG_CAROUSEL = {
    "ig_user_id": "456",
    "image_urls": ["https://media.example/one.jpg", "https://media.example/two.jpg"],
    "caption": "New listing",
}
_ARTICLE = {
    "author_urn": "urn:li:organization:789",
    "text": "New listing in Indore",
    "source": "https://listings.example/plot-42",
    "title": "3 BHK plot, Indore",
    "description": "East-facing, 1,800 sq ft",
    "thumbnail_urn": "urn:li:image:C49klciosC89",
}
_BUFFER = {"channel_id": "channel-123", "text": "New listing", "mode": "addToQueue", "scheduling_type": "automatic"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny_outbound(_transport, _request):
        pytest.fail("Unexpected outbound HTTP request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_outbound)
    for adapter in _ADAPTERS:
        for name in adapter.auth:
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def respond(monkeypatch):
    def setup(adapter, *replies):
        for name in adapter.auth:
            monkeypatch.setenv(name, _FAKE)
        seen = []

        def handle(_transport, request):
            index = len(seen)
            seen.append(request)
            assert index < len(replies), "Unexpected extra outbound request"
            return httpx.Response(request=request, **replies[index])

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
        return seen

    return setup


def request_matches(request, method, host, path):
    assert request.method == method
    assert request.url.scheme == "https"
    assert request.url.host == host
    assert request.url.path == path
    assert request.headers["Authorization"] == f"Bearer {_FAKE}"
    assert _FAKE not in str(request.url)
    assert _FAKE.encode() not in request.content


@pytest.mark.parametrize("adapter", _ADAPTERS, ids=[adapter.key for adapter in _ADAPTERS])
def test_schema_and_missing_configuration(adapter, monkeypatch):
    tools = adapter.tools()
    assert adapter.department == "content"
    assert tools and len({item["name"] for item in tools}) == len(tools)
    assert not adapter.configured()
    for item in tools:
        assert item["name"].startswith(adapter.key + "_")
        assert item["description"]
        schema = item["input_schema"]
        assert schema["type"] == "object"
        assert set(schema["required"]).issubset(schema["properties"])
        assert all(field["type"] for field in schema["properties"].values())
        with pytest.raises(NotConfigured, match=adapter.key):
            adapter.execute(item["name"], {})
    for name in adapter.auth:
        monkeypatch.setenv(name, _FAKE)
    assert adapter.configured()


def test_carousel_creates_items_then_one_container(respond):
    seen = respond(
        INSTAGRAM,
        {"status_code": 200, "json": {"id": "111"}},
        {"status_code": 200, "json": {"id": "222"}},
        {"status_code": 200, "json": {"id": "333"}},
    )
    result = INSTAGRAM.execute("instagram_graph_create_carousel", _IG_CAROUSEL)
    assert len(seen) == 3
    request_matches(seen[0], "POST", "graph.facebook.com", "/v26.0/456/media")
    request_matches(seen[1], "POST", "graph.facebook.com", "/v26.0/456/media")
    assert json.loads(seen[0].content) == {
        "image_url": "https://media.example/one.jpg", "is_carousel_item": True,
    }
    assert json.loads(seen[1].content) == {
        "image_url": "https://media.example/two.jpg", "is_carousel_item": True,
    }
    request_matches(seen[2], "POST", "graph.facebook.com", "/v26.0/456/media")
    assert json.loads(seen[2].content) == {
        "media_type": "CAROUSEL", "children": "111,222", "caption": "New listing",
    }
    assert result.ok and result.reference == "333"
    assert result.raw == {"id": "333", "children": ["111", "222"]}


def test_carousel_stops_when_an_item_container_fails(respond):
    seen = respond(INSTAGRAM, {"status_code": 200, "json": {"id": "111"}}, {"status_code": 200, "json": {}})
    with pytest.raises(IntegrationError, match="carousel item container"):
        INSTAGRAM.execute("instagram_graph_create_carousel", _IG_CAROUSEL)
    assert len(seen) == 2


@pytest.mark.parametrize("image_urls", [
    ["https://media.example/one.jpg"],
    [f"https://media.example/{index}.jpg" for index in range(21)],
    ["http://media.example/one.jpg", "https://media.example/two.jpg"],
    ["https://user:secret@media.example/one.jpg", "https://media.example/two.jpg"],
    ["https://media.example/one.jpg", "file:///tmp/two.jpg"],
])
def test_carousel_rejects_invalid_image_sets_without_sending(respond, image_urls):
    seen = respond(INSTAGRAM)
    with pytest.raises(IntegrationError, match="instagram_graph"):
        INSTAGRAM.execute("instagram_graph_create_carousel", {**_IG_CAROUSEL, "image_urls": image_urls})
    assert not seen


def test_linkedin_article_post_carries_the_card(respond):
    seen = respond(LINKEDIN, {"status_code": 201, "headers": {"x-restli-id": "urn:li:share:345"}})
    result = LINKEDIN.execute("linkedin_create_article_post", _ARTICLE)
    request_matches(seen[0], "POST", "api.linkedin.com", "/rest/posts")
    assert seen[0].headers["Linkedin-Version"] == "202611"
    assert json.loads(seen[0].content) == {
        "author": _ARTICLE["author_urn"],
        "commentary": _ARTICLE["text"],
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "content": {"article": {
            "source": _ARTICLE["source"],
            "title": _ARTICLE["title"],
            "description": _ARTICLE["description"],
            "thumbnail": _ARTICLE["thumbnail_urn"],
        }},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    assert result.ok and result.reference == "urn:li:share:345"


def test_linkedin_text_post_sends_no_content_block(respond):
    seen = respond(LINKEDIN, {"status_code": 201, "headers": {"x-restli-id": "urn:li:share:345"}})
    LINKEDIN.execute("linkedin_create_post", {"author_urn": "urn:li:person:AbC_123", "text": "Hello"})
    assert "content" not in json.loads(seen[0].content)


@pytest.mark.parametrize("override", [
    {"source": "http://listings.example/plot-42"},
    {"source": "https://user:secret@listings.example/plot-42"},
    {"title": "   "},
    {"title": "x" * 201},
    {"thumbnail_urn": "https://listings.example/thumb.jpg"},
])
def test_linkedin_article_rejects_invalid_card_without_sending(respond, override):
    seen = respond(LINKEDIN)
    with pytest.raises(IntegrationError, match="linkedin"):
        LINKEDIN.execute("linkedin_create_article_post", {**_ARTICLE, **override})
    assert not seen


def test_buffer_custom_schedule_sends_the_exact_publish_time(respond):
    seen = respond(BUFFER, {"status_code": 200, "json": {
        "data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "post-id"}}},
    }})
    result = BUFFER.execute("buffer_create_update", {
        **_BUFFER, "mode": "customScheduled", "due_at": "2027-01-05T09:30:00+05:30",
    })
    body = json.loads(seen[0].content)
    assert body["variables"]["input"]["dueAt"] == "2027-01-05T09:30:00+05:30"
    assert body["variables"]["input"]["mode"] == "customScheduled"
    assert result.ok and result.reference == "post-id"


def test_buffer_queue_mode_leaves_the_time_to_buffer(respond):
    seen = respond(BUFFER, {"status_code": 200, "json": {
        "data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "post-id"}}},
    }})
    BUFFER.execute("buffer_create_update", _BUFFER)
    body = json.loads(seen[0].content)
    assert "dueAt" not in body["variables"]["input"]
    assert body["variables"]["input"]["mode"] == "addToQueue"


def test_buffer_refuses_a_custom_schedule_without_a_time(respond):
    seen = respond(BUFFER)
    with pytest.raises(IntegrationError, match="buffer: invalid due_at"):
        BUFFER.execute("buffer_create_update", {**_BUFFER, "mode": "customScheduled"})
    assert not seen


def test_buffer_reports_the_provider_refusal(respond):
    seen = respond(BUFFER, {"status_code": 200, "json": {"data": {"createPost": {
        "__typename": "LimitReachedError", "message": "Queue limit reached for this channel",
    }}}})
    with pytest.raises(IntegrationError) as error:
        BUFFER.execute("buffer_create_update", _BUFFER)
    assert "LimitReachedError" in str(error.value)
    assert "Queue limit reached" in str(error.value)
    assert len(seen) == 1


def test_buffer_lists_organizations(respond):
    seen = respond(BUFFER, {"status_code": 200, "json": {"data": {"account": {"organizations": [
        {"id": "org-1", "name": "Devesh Realty"},
        {"id": "org-2", "name": "Palm Grove"},
    ]}}}})
    result = BUFFER.execute("buffer_list_organizations", {})
    assert "organizations" in json.loads(seen[0].content)["query"]
    assert result.ok and result.reference == ""
    assert result.raw["organizations"] == [
        {"organization_id": "org-1", "name": "Devesh Realty"},
        {"organization_id": "org-2", "name": "Palm Grove"},
    ]


def test_buffer_lists_channels_for_one_organization(respond):
    seen = respond(BUFFER, {"status_code": 200, "json": {"data": {"channels": [{
        "id": "channel-123", "name": "deveshrealty", "descriptor": "Instagram Business",
        "displayName": "Devesh Realty", "service": "instagram", "type": "business",
        "hasActiveMemberDevice": True, "isDisconnected": False, "isLocked": False,
        "isQueuePaused": False,
    }]}}})
    result = BUFFER.execute("buffer_list_channels", {"organization_id": "org-1"})
    body = json.loads(seen[0].content)
    assert body["variables"] == {"organizationId": "org-1"}
    assert result.raw["channels"] == [{
        "channel_id": "channel-123", "name": "deveshrealty", "descriptor": "Instagram Business",
        "displayName": "Devesh Realty", "service": "instagram", "type": "business",
        "hasActiveMemberDevice": True, "isDisconnected": False, "isLocked": False,
        "isQueuePaused": False,
    }]


def test_buffer_refuses_a_channel_list_without_an_organization(respond):
    seen = respond(BUFFER)
    with pytest.raises(IntegrationError, match="buffer: organization_id is required"):
        BUFFER.execute("buffer_list_channels", {"organization_id": "  "})
    assert not seen


def test_instagram_image_post_carries_alt_text(respond):
    seen = respond(INSTAGRAM, {"status_code": 200, "json": {"id": "container-1"}})
    result = INSTAGRAM.execute("instagram_graph_create_media", {
        "ig_user_id": "456", "media_type": "IMAGE",
        "media_url": "https://media.example/one.jpg",
        "caption": "New listing",
        "alt_text": "East-facing 3 BHK living room with balcony",
    })
    payload = json.loads(seen[0].content)
    assert payload["image_url"] == "https://media.example/one.jpg"
    assert payload["alt_text"] == "East-facing 3 BHK living room with balcony"
    assert result.reference == "container-1"


@pytest.mark.parametrize("params", [
    {"media_type": "REELS", "alt_text": "A walkthrough"},
    {"media_type": "IMAGE", "alt_text": ""},
    {"media_type": "IMAGE", "alt_text": "x" * 1001},
])
def test_instagram_refuses_alt_text_it_cannot_send(respond, params):
    seen = respond(INSTAGRAM)
    with pytest.raises(IntegrationError, match="instagram_graph"):
        INSTAGRAM.execute("instagram_graph_create_media", {
            "ig_user_id": "456", "media_url": "https://media.example/one.jpg", **params,
        })
    assert not seen


def test_instagram_reports_the_publishing_quota(respond):
    seen = respond(INSTAGRAM, {"status_code": 200, "json": {"data": [{
        "quota_usage": 12, "config": {"quota_total": 100, "quota_duration": 86400},
    }]}})
    result = INSTAGRAM.execute("instagram_graph_get_publishing_limit", {"ig_user_id": "456"})
    request = seen[0]
    request_matches(request, "GET", "graph.facebook.com", "/v26.0/456/content_publishing_limit")
    assert request.url.params["fields"] == "quota_usage,config"
    assert result.ok and result.reference == ""
    assert result.raw == {
        "ig_user_id": "456", "quota_usage": 12, "quota_total": 100, "quota_duration": 86400,
    }


@pytest.mark.parametrize("body", [
    {"data": []},
    {"data": [{"config": {"quota_total": 100}}]},
    {"error": {"message": "quota unavailable"}},
])
def test_instagram_refuses_an_unusable_quota_answer(respond, body):
    respond(INSTAGRAM, {"status_code": 200, "json": body})
    with pytest.raises(IntegrationError, match="instagram_graph: provider did not report a publishing quota"):
        INSTAGRAM.execute("instagram_graph_get_publishing_limit", {"ig_user_id": "456"})


@pytest.mark.parametrize("params", [
    {**_BUFFER, "mode": "shareNow", "due_at": "2026-12-31T18:30:00+05:30"},
    {**_BUFFER, "due_at": "2026-12-31T18:30:00"},
    {**_BUFFER, "due_at": "tomorrow evening"},
    {**_BUFFER, "due_at": ""},
])
def test_buffer_rejects_invalid_due_time_without_sending(respond, params):
    seen = respond(BUFFER)
    with pytest.raises(IntegrationError, match="buffer"):
        BUFFER.execute("buffer_create_update", params)
    assert not seen


@pytest.mark.parametrize(("adapter", "action", "params", "reply"), [
    (INSTAGRAM, "instagram_graph_create_carousel", _IG_CAROUSEL, {"status_code": 200, "json": {"error": _FAKE}}),
    (LINKEDIN, "linkedin_create_article_post", _ARTICLE, {"status_code": 201}),
    (BUFFER, "buffer_create_update", _BUFFER, {"status_code": 200, "json": {"errors": [{"message": _FAKE}]}}),
])
def test_no_fake_success_or_secret_in_error(respond, adapter, action, params, reply):
    seen = respond(adapter, reply)
    with pytest.raises(IntegrationError, match=adapter.key) as error:
        adapter.execute(action, params)
    assert _FAKE not in str(error.value)
    assert len(seen) == 1
