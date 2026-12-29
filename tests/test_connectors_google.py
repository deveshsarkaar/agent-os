"""M-PROD-05 Google Calendar+Gmail connector tests.

All Google HTTP is mocked through httpx.MockTransport; no live network.
"""
import base64
import json
import time
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.connectors.google import (SCOPES, GoogleClient, GoogleError,
                                   make_state, token_ref, verify_state)

CONFIRM_BODY = {
    "starts_at": "2027-01-10T10:00:00+05:30",
    "ends_at": "2027-01-10T11:00:00+05:30",
    "attendee_email": "asha@example.com",
    "attendee_name": "Asha",
    "title": "Site visit discussion",
    "description": "Bring the brochure.",
}


class Recorder:
    """Mock Google: records every request, answers like the real APIs."""

    def __init__(self):
        self.requests = []
        self.overrides = {}  # url fragment -> [(status, json), ...]
        self.sleeps = []

    def handle(self, request):
        body = request.content.decode()
        if "application/x-www-form-urlencoded" in request.headers.get(
                "content-type", ""):
            payload = {k: v[0] for k, v in parse_qs(body).items()}
        elif body:
            payload = json.loads(body)
        else:
            payload = {}
        self.requests.append({
            "method": request.method, "url": str(request.url),
            "payload": payload,
            "authorization": request.headers.get("authorization", "")})
        for fragment, queue in self.overrides.items():
            if fragment in str(request.url) and queue:
                status, data = queue.pop(0)
                return httpx.Response(status, json=data)
        url = str(request.url)
        if "oauth2.googleapis.com/token" in url:
            if payload.get("grant_type") == "refresh_token":
                return httpx.Response(200, json={
                    "access_token": "access-" + payload["refresh_token"],
                    "expires_in": 3600, "token_type": "Bearer"})
            return httpx.Response(200, json={
                "access_token": "access-from-code",
                "refresh_token": "refresh-new-1234567890",
                "expires_in": 3600, "token_type": "Bearer"})
        if "/calendars/" in url and url.endswith("/events"):
            return httpx.Response(200, json={"id": payload["id"],
                                             "status": "confirmed"})
        if "messages/send" in url:
            return httpx.Response(200, json={"id": "gmail-msg-1",
                                             "threadId": "thread-1"})
        return httpx.Response(404, json={"error": {"status": "NOT_FOUND"}})

    def count(self, fragment):
        return sum(1 for r in self.requests if fragment in r["url"])

    def find(self, fragment):
        return [r for r in self.requests if fragment in r["url"]]


@pytest.fixture()
def google(monkeypatch):
    recorder = Recorder()

    def factory(*args, **kwargs):
        return GoogleClient(transport=httpx.MockTransport(recorder.handle),
                            sleep=recorder.sleeps.append)

    monkeypatch.setattr("app.meetings.confirm.GoogleClient", factory)
    monkeypatch.setattr("app.connectors.google_routes.GoogleClient", factory)
    return recorder


def make_tenant(client):
    email = "google-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Google Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": "Bearer " + resp.json()["token"]}
    created = client.post("/api/tenants", headers=headers, json={
        "name": "Google Co %s" % uuid.uuid4().hex[:6], "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    tenant_id = created.json()["tenant_id"]
    return {**headers, "X-Tenant-Id": str(tenant_id)}, tenant_id


def app_env(monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "https://example.com/api/connectors/google/callback")
    monkeypatch.setenv("AGENT_OS_ENV_FILE", str(tmp_path / ".env"))
    for name in ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GOOGLE_CALENDAR_ID"):
        monkeypatch.delenv(name, raising=False)


def no_app_env(monkeypatch):
    for name in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET",
                 "GOOGLE_OAUTH_REDIRECT_URI", "GMAIL_CLIENT_ID",
                 "GMAIL_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)


def connect_tenant(monkeypatch, tenant_id, refresh="refresh-tenant-token-1"):
    monkeypatch.setenv(token_ref(tenant_id), refresh)
    return refresh


def start_meeting(client, headers):
    resp = client.post("/api/meetings", headers=headers,
                       json={"topic": "Daily review"})
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def confirm(client, headers, meeting_id, body=None):
    return client.post("/api/meetings/%d/confirm" % meeting_id,
                       headers=headers, json=body or CONFIRM_BODY)


# --------------------------------------------------------------------- OAuth

def test_connect_url_minimal_scopes_and_signed_state(client, monkeypatch,
                                                     tmp_path):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    monkeypatch.delenv(token_ref(tenant_id), raising=False)

    status = client.get("/api/connectors/google/status", headers=headers)
    assert status.json()["status"] == "not_connected"
    assert status.json()["missing_env"] == [token_ref(tenant_id)]

    resp = client.get("/api/connectors/google/connect", headers=headers)
    assert resp.status_code == 200, resp.text
    url = urlparse(resp.json()["authorization_url"])
    assert url.netloc == "accounts.google.com"
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert query["client_id"] == "test-client-id"
    assert query["response_type"] == "code"
    assert query["access_type"] == "offline"
    assert query["prompt"] == "consent"
    assert set(query["scope"].split()) == set(SCOPES)
    assert verify_state(query["state"]) == tenant_id


def test_connect_without_app_credentials_is_honest(client, monkeypatch):
    no_app_env(monkeypatch)
    headers, tenant_id = make_tenant(client)
    monkeypatch.delenv(token_ref(tenant_id), raising=False)
    status = client.get("/api/connectors/google/status", headers=headers)
    assert status.json()["status"] == "not_connected"
    assert "GOOGLE_OAUTH_CLIENT_ID" in status.json()["missing_env"]
    resp = client.get("/api/connectors/google/connect", headers=headers)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "not_connected"


def test_callback_stores_refresh_token_via_env_ref_only(client, monkeypatch,
                                                        tmp_path, google):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    monkeypatch.setenv(token_ref(tenant_id), "placeholder-old-token")
    state = make_state(tenant_id)

    resp = client.get("/api/connectors/google/callback",
                      params={"code": "auth-code-1", "state": state})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "connected", "provider": "google",
                           "token_ref": token_ref(tenant_id)}
    assert "refresh-new-1234567890" not in resp.text
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "%s=refresh-new-1234567890" % token_ref(tenant_id) in env_text
    exchange = google.find("oauth2.googleapis.com/token")[0]["payload"]
    assert exchange["grant_type"] == "authorization_code"
    assert exchange["code"] == "auth-code-1"

    status = client.get("/api/connectors/google/status", headers=headers)
    assert status.json()["status"] == "connected"
    assert "refresh-new-1234567890" not in status.text


def test_callback_rejects_bad_expired_and_reused_state(client, monkeypatch,
                                                       tmp_path, google):
    app_env(monkeypatch, tmp_path)
    _, tenant_id = make_tenant(client)
    monkeypatch.setenv(token_ref(tenant_id), "placeholder-old-token")

    bad = client.get("/api/connectors/google/callback",
                     params={"code": "x", "state": "garbage.signature"})
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "invalid_state"

    expired = make_state(tenant_id, now=int(time.time()) - 10_000)
    resp = client.get("/api/connectors/google/callback",
                      params={"code": "x", "state": expired})
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "invalid_state"

    state = make_state(tenant_id)
    ok = client.get("/api/connectors/google/callback",
                    params={"code": "x", "state": state})
    assert ok.status_code == 200, ok.text
    reused = client.get("/api/connectors/google/callback",
                        params={"code": "x", "state": state})
    assert reused.status_code == 400
    assert reused.json()["detail"]["code"] == "invalid_state"
    assert google.count("oauth2.googleapis.com/token") == 1


def test_callback_without_refresh_token_is_not_connected(client, monkeypatch,
                                                          tmp_path, google):
    app_env(monkeypatch, tmp_path)
    _, tenant_id = make_tenant(client)
    monkeypatch.delenv(token_ref(tenant_id), raising=False)
    google.overrides["oauth2.googleapis.com/token"] = [
        (200, {"access_token": "access-only", "expires_in": 3600})]
    resp = client.get("/api/connectors/google/callback",
                      params={"code": "x", "state": make_state(tenant_id)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "not_connected"


def test_refresh_uses_only_the_tenants_own_token_ref(monkeypatch, tmp_path,
                                                     google):
    app_env(monkeypatch, tmp_path)
    monkeypatch.setenv(token_ref(101), "refresh-tenant-a")
    monkeypatch.setenv(token_ref(202), "refresh-tenant-b")
    client = GoogleClient(transport=httpx.MockTransport(google.handle),
                          sleep=lambda s: None)
    assert client.access_token(202) == "access-refresh-tenant-b"
    payload = google.find("oauth2.googleapis.com/token")[0]["payload"]
    assert payload["grant_type"] == "refresh_token"
    assert payload["refresh_token"] == "refresh-tenant-b"
    with pytest.raises(GoogleError) as exc:
        client.access_token(303)
    assert exc.value.code == "not_connected"


# ------------------------------------------------------------------- confirm

def test_confirm_dry_run_without_credentials_then_real_after_connect(
        client, monkeypatch, tmp_path, google):
    no_app_env(monkeypatch)
    headers, tenant_id = make_tenant(client)
    monkeypatch.delenv(token_ref(tenant_id), raising=False)
    meeting_id = start_meeting(client, headers)

    dry = confirm(client, headers, meeting_id)
    assert dry.status_code == 200, dry.text
    assert dry.json()["status"] == "dry_run"
    assert dry.json()["calendar_event_id"] is None
    assert google.requests == []

    app_env(monkeypatch, tmp_path)
    connect_tenant(monkeypatch, tenant_id)
    real = confirm(client, headers, meeting_id)
    assert real.status_code == 200, real.text
    assert real.json()["status"] == "confirmed"
    assert google.count("/events") == 1
    assert google.count("messages/send") == 1


def test_confirm_calendar_and_gmail_payloads(client, monkeypatch, tmp_path,
                                             google):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    refresh = connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)

    resp = confirm(client, headers, meeting_id)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "confirmed" and body["idempotent"] is False
    assert body["gmail_message_id"] == "gmail-msg-1"

    event_req = google.find("/events")[0]
    assert event_req["authorization"] == "Bearer access-" + refresh
    event = event_req["payload"]
    assert event["id"] == body["calendar_event_id"]
    assert event["summary"] == "Site visit discussion"
    assert event["start"] == {"dateTime": "2027-01-10T10:00:00+05:30"}
    assert event["end"] == {"dateTime": "2027-01-10T11:00:00+05:30"}
    assert event["attendees"] == [{"email": "asha@example.com",
                                   "displayName": "Asha"}]
    assert event["description"] == "Bring the brochure."

    gmail_req = google.find("messages/send")[0]
    assert gmail_req["authorization"] == "Bearer access-" + refresh
    raw = base64.urlsafe_b64decode(gmail_req["payload"]["raw"]).decode()
    assert "To: Asha <asha@example.com>" in raw
    assert "Subject: Meeting confirmed: Site visit discussion" in raw
    assert "2027-01-10T10:00:00+05:30" in raw


def test_reconfirm_is_idempotent_no_duplicate_event_or_email(
        client, monkeypatch, tmp_path, google):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)

    first = confirm(client, headers, meeting_id)
    second = confirm(client, headers, meeting_id)
    assert first.json()["status"] == "confirmed"
    assert second.json()["status"] == "confirmed"
    assert second.json()["idempotent"] is True
    assert second.json()["calendar_event_id"] == \
        first.json()["calendar_event_id"]
    assert second.json()["gmail_message_id"] == "gmail-msg-1"
    assert google.count("/events") == 1
    assert google.count("messages/send") == 1
    assert google.count("oauth2.googleapis.com/token") == 1


def test_gmail_failure_then_reconfirm_does_not_duplicate_event(
        client, monkeypatch, tmp_path, google):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)
    google.overrides["messages/send"] = [
        (400, {"error": {"status": "INVALID_ARGUMENT"}})]

    failed = confirm(client, headers, meeting_id)
    assert failed.status_code == 502
    assert failed.json()["detail"]["code"] == "invalid_request"

    retried = confirm(client, headers, meeting_id)
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "confirmed"
    assert google.count("/events") == 1
    assert google.count("messages/send") == 2


def test_retry_then_success_on_transient_5xx_and_429(client, monkeypatch,
                                                      tmp_path, google):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)
    google.overrides["/events"] = [
        (500, {"error": {"status": "INTERNAL"}}),
        (429, {"error": {"errors": [{"reason": "rateLimitExceeded"}]}})]

    resp = confirm(client, headers, meeting_id)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "confirmed"
    assert google.count("/events") == 3
    assert len(google.sleeps) == 2


def test_error_mapping_auth_quota_invalid(client, monkeypatch, tmp_path,
                                          google):
    app_env(monkeypatch, tmp_path)

    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)
    google.overrides["oauth2.googleapis.com/token"] = [
        (400, {"error": "invalid_grant"})]
    resp = confirm(client, headers, meeting_id)
    assert resp.status_code == 502
    assert resp.json()["detail"]["code"] == "auth_expired"
    assert google.count("/events") == 0

    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)
    google.overrides["messages/send"] = [
        (429, {"error": {"errors": [{"reason": "quotaExceeded"}]}})] * 3
    resp = confirm(client, headers, meeting_id)
    assert resp.status_code == 429
    assert resp.json()["detail"]["code"] == "quota_exceeded"
    assert google.count("messages/send") == 3

    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)
    google.overrides["/events"] = [
        (400, {"error": {"status": "INVALID_ARGUMENT"}})]
    resp = confirm(client, headers, meeting_id)
    assert resp.status_code == 502
    assert resp.json()["detail"]["code"] == "invalid_request"


def test_cross_tenant_isolation(client, monkeypatch, tmp_path, google):
    app_env(monkeypatch, tmp_path)
    headers_a, tenant_a = make_tenant(client)
    headers_b, tenant_b = make_tenant(client)
    connect_tenant(monkeypatch, tenant_a, refresh="refresh-only-a")
    monkeypatch.delenv(token_ref(tenant_b), raising=False)
    meeting_a = start_meeting(client, headers_a)
    meeting_b = start_meeting(client, headers_b)

    # B has no token: dry-run, and A's token is never used for B.
    dry = confirm(client, headers_b, meeting_b)
    assert dry.json()["status"] == "dry_run"
    assert google.requests == []
    status_b = client.get("/api/connectors/google/status", headers=headers_b)
    assert status_b.json()["status"] == "not_connected"

    # B cannot confirm A's meeting at all.
    assert confirm(client, headers_b, meeting_a).status_code == 404

    # Once B connects its own account, only B's token is used.
    connect_tenant(monkeypatch, tenant_b, refresh="refresh-only-b")
    resp = confirm(client, headers_b, meeting_b)
    assert resp.json()["status"] == "confirmed"
    assert google.find("/events")[0]["authorization"] == \
        "Bearer access-refresh-only-b"
    assert all("refresh-only-a" not in json.dumps(r["payload"])
               for r in google.requests)


def test_confirm_validation_and_unknown_meeting(client, monkeypatch,
                                                tmp_path, google):
    app_env(monkeypatch, tmp_path)
    headers, tenant_id = make_tenant(client)
    connect_tenant(monkeypatch, tenant_id)
    meeting_id = start_meeting(client, headers)
    bad = dict(CONFIRM_BODY, ends_at=CONFIRM_BODY["starts_at"])
    assert confirm(client, headers, meeting_id, bad).status_code == 422
    assert confirm(client, headers, 999999999).status_code == 404
    assert google.requests == []
