"""Content adapter contract tests. Every provider effect is intercepted at HTTP transport."""

import json

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.buffer import ADAPTER as BUFFER
from app.integrations.adapters.heygen import ADAPTER as HEYGEN
from app.integrations.adapters.instagram_graph import ADAPTER as INSTAGRAM
from app.integrations.adapters.linkedin import ADAPTER as LINKEDIN
from app.integrations.adapters.meta_graph import ADAPTER as META
from app.integrations.adapters.youtube_data import ADAPTER as YOUTUBE

_FAKE = "example-credential-only"
_ADAPTERS = (META, INSTAGRAM, LINKEDIN, YOUTUBE, BUFFER, HEYGEN)
_PAGE = {"page_id": "123", "message": "Hello world"}
_IG_IMAGE = {"ig_user_id": "456", "media_type": "IMAGE", "media_url": "https://media.example/image.jpg"}
_LINKEDIN = {"author_urn": "urn:li:organization:789", "text": "Hi LinkedIn"}
_VIDEO = {"title": "Hello YouTube", "content_type": "video/mp4", "content_length": 2048, "made_for_kids": False}
_BUFFER = {"channel_id": "channel-123", "text": "Hi Buffer", "mode": "shareNext", "scheduling_type": "notification"}
_HEYGEN = {"avatar_id": "avatar-1", "voice_id": "voice-1", "script": "Hello from a recorded script"}
_SESSION = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=example-session"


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


def request_matches(request, method, host, path, credential="Authorization"):
    assert request.method == method
    assert request.url.scheme == "https"
    assert request.url.host == host
    assert request.url.path == path
    expected = f"Bearer {_FAKE}" if credential == "Authorization" else _FAKE
    assert request.headers[credential] == expected
    assert _FAKE not in str(request.url)
    assert _FAKE.encode() not in request.content


@pytest.mark.parametrize("adapter", _ADAPTERS, ids=[a.key for a in _ADAPTERS])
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


def test_page_post(respond):
    seen = respond(META, {"status_code": 200, "json": {"id": "123_456"}})
    result = META.execute("meta_graph_publish_page_post", {**_PAGE, "link": "https://www.example.com/offer"})
    request_matches(seen[0], "POST", "graph.facebook.com", "/v26.0/123/feed")
    assert json.loads(seen[0].content) == {
        "message": "Hello world", "link": "https://www.example.com/offer", "published": True,
    }
    assert result.ok and result.reference == "123_456" and result.provider == META.key


def test_instagram_image_lifecycle(respond):
    seen = respond(
        INSTAGRAM,
        {"status_code": 200, "json": {"id": "111"}},
        {"status_code": 200, "json": {"id": "111", "status_code": "FINISHED"}},
        {"status_code": 200, "json": {"id": "222"}},
    )
    created = INSTAGRAM.execute("instagram_graph_create_media", {**_IG_IMAGE, "caption": "Image caption"})
    assert created.ok and created.reference == "111"
    assert len(seen) == 1
    request_matches(seen[0], "POST", "graph.facebook.com", "/v26.0/456/media")
    assert json.loads(seen[0].content) == {"image_url": _IG_IMAGE["media_url"], "caption": "Image caption"}
    status = INSTAGRAM.execute("instagram_graph_get_media_status", {"creation_id": created.reference})
    request_matches(seen[1], "GET", "graph.facebook.com", "/v26.0/111")
    assert dict(seen[1].url.params) == {"fields": "status_code"}
    assert status.ok and status.reference == "111" and status.raw["status_code"] == "FINISHED"
    published = INSTAGRAM.execute("instagram_graph_publish_media", {"ig_user_id": "456", "creation_id": "111"})
    request_matches(seen[2], "POST", "graph.facebook.com", "/v26.0/456/media_publish")
    assert json.loads(seen[2].content) == {"creation_id": "111"}
    assert published.ok and published.reference == "222"


def test_instagram_pending_is_a_status_read_not_publication(respond):
    seen = respond(INSTAGRAM, {"status_code": 200, "json": {"status_code": "IN_PROGRESS"}})
    result = INSTAGRAM.execute("instagram_graph_get_media_status", {"creation_id": "111"})
    assert len(seen) == 1
    request_matches(seen[0], "GET", "graph.facebook.com", "/v26.0/111")
    assert result.ok and result.reference == "" and result.raw == {"status_code": "IN_PROGRESS"}


def test_instagram_reel_creation_does_not_publish(respond):
    seen = respond(INSTAGRAM, {"status_code": 200, "json": {"id": "111"}})
    result = INSTAGRAM.execute("instagram_graph_create_media", {
        "ig_user_id": "456", "media_type": "REELS", "media_url": "https://media.example/short.mp4",
    })
    assert len(seen) == 1
    request_matches(seen[0], "POST", "graph.facebook.com", "/v26.0/456/media")
    assert json.loads(seen[0].content) == {"media_type": "REELS", "video_url": "https://media.example/short.mp4"}
    assert result.reference == "111"


@pytest.mark.parametrize("author", ["urn:li:organization:789", "urn:li:person:AbC_123"])
def test_linkedin_post_header_reference(respond, author):
    seen = respond(LINKEDIN, {"status_code": 201, "headers": {"x-restli-id": "urn:li:ugcPost:345"}})
    result = LINKEDIN.execute("linkedin_create_post", {**_LINKEDIN, "author_urn": author})
    request_matches(seen[0], "POST", "api.linkedin.com", "/rest/posts")
    assert seen[0].headers["Linkedin-Version"] == "202611"
    assert seen[0].headers["X-Restli-Protocol-Version"] == "2.0.0"
    assert json.loads(seen[0].content) == {
        "author": author,
        "commentary": "Hi LinkedIn",
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    assert result.ok and result.reference == "urn:li:ugcPost:345"


def test_youtube_resumable_init_only(respond):
    seen = respond(YOUTUBE, {"status_code": 200, "headers": {"Location": _SESSION}})
    result = YOUTUBE.execute("youtube_data_init_upload", {**_VIDEO, "description": "Description", "category_id": "22"})
    assert len(seen) == 1
    request_matches(seen[0], "POST", "www.googleapis.com", "/upload/youtube/v3/videos")
    assert dict(seen[0].url.params) == {"uploadType": "resumable", "part": "snippet,status"}
    assert seen[0].headers["X-Upload-Content-Length"] == "2048"
    assert seen[0].headers["X-Upload-Content-Type"] == "video/mp4"
    assert json.loads(seen[0].content) == {
        "snippet": {"title": "Hello YouTube", "description": "Description", "categoryId": "22"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }
    assert result.ok and result.reference == "" and result.raw["upload_url"] == _SESSION
    assert "example-session" not in repr(result)


def test_buffer_post_uses_graphql_variables(respond):
    seen = respond(BUFFER, {"status_code": 200, "json": {
        "data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "post-id"}}},
    }})
    text = 'Text with "quotes" and { braces }'
    result = BUFFER.execute("buffer_create_update", {**_BUFFER, "text": text, "save_to_draft": True})
    request_matches(seen[0], "POST", "api.buffer.com", "/")
    body = json.loads(seen[0].content)
    assert "createPost(input: $input)" in body["query"] and text not in body["query"]
    assert body["variables"]["input"] == {
        "channelId": "channel-123", "text": text, "mode": "shareNext", "schedulingType": "notification",
        "assets": [], "needsApproval": False, "saveToDraft": True,
    }
    assert result.ok and result.reference == "post-id"


def test_heygen_create_avatar_job(respond):
    seen = respond(HEYGEN, {"status_code": 200, "json": {"data": {"video_id": "v_example", "status": "waiting"}}})
    payload = {**_HEYGEN, "title": "My avatar", "aspect_ratio": "9:16"}
    result = HEYGEN.execute("heygen_create_avatar_video", {**payload, "idempotency_key": "retry-key-123"})
    request_matches(seen[0], "POST", "api.heygen.com", "/v3/videos", "x-api-key")
    assert seen[0].headers["Idempotency-Key"] == "retry-key-123"
    assert json.loads(seen[0].content) == {"type": "avatar", **payload}
    assert result.ok and result.reference == "v_example" and result.raw["data"]["status"] == "waiting"


@pytest.mark.parametrize(("adapter", "action", "params", "reply"), [
    (META, "meta_graph_publish_page_post", _PAGE, {"status_code": 200, "json": {"success": True}}),
    (INSTAGRAM, "instagram_graph_create_media", _IG_IMAGE, {"status_code": 200, "json": {"id": "111", "error": "bad"}}),
    (LINKEDIN, "linkedin_create_post", _LINKEDIN, {"status_code": 201}),
    (YOUTUBE, "youtube_data_init_upload", _VIDEO, {"status_code": 200, "headers": {"Location": "https://elsewhere.example"}}),
    (YOUTUBE, "youtube_data_init_upload", _VIDEO, {"status_code": 200}),
    (BUFFER, "buffer_create_update", _BUFFER, {"status_code": 200, "json": {"errors": [{"message": _FAKE}]}}),
    (BUFFER, "buffer_create_update", _BUFFER, {"status_code": 200, "json": {"data": {
        "createPost": {"__typename": "InvalidInputError", "message": _FAKE},
    }}}),
    (HEYGEN, "heygen_create_avatar_video", _HEYGEN, {"status_code": 200, "json": {"data": {"status": "waiting"}}}),
    (HEYGEN, "heygen_create_avatar_video", _HEYGEN, {"status_code": 429, "json": {"message": _FAKE}}),
])
def test_no_fake_success_or_secret_in_error(respond, adapter, action, params, reply):
    seen = respond(adapter, reply)
    with pytest.raises(IntegrationError, match=adapter.key) as error:
        adapter.execute(action, params)
    assert _FAKE not in str(error.value)
    assert len(seen) == 1


@pytest.mark.parametrize(("adapter", "action", "params"), [
    (META, "meta_graph_publish_page_post", {**_PAGE, "page_id": "../123"}),
    (INSTAGRAM, "instagram_graph_create_media", {**_IG_IMAGE, "media_url": "file:///tmp/picture.jpg"}),
    (INSTAGRAM, "instagram_graph_get_media_status", {"creation_id": "123?access_token=extra"}),
    (LINKEDIN, "linkedin_create_post", {**_LINKEDIN, "author_urn": "urn:li:organization:wrong"}),
    (YOUTUBE, "youtube_data_init_upload", {**_VIDEO, "content_length": True}),
    (BUFFER, "buffer_create_update", {**_BUFFER, "scheduling_type": "unexpected"}),
    (HEYGEN, "heygen_create_avatar_video", {**_HEYGEN, "idempotency_key": "invalid\r\nheader"}),
])
def test_invalid_input_does_not_send(respond, adapter, action, params):
    seen = respond(adapter)
    with pytest.raises(IntegrationError, match=adapter.key):
        adapter.execute(action, params)
    assert not seen
