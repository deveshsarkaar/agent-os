"""M-PROD-08 outreach router tests. All HTTP mocked; no live network."""
import json
import uuid
from urllib.parse import parse_qs

import httpx
import pytest

from app.connectors.google import token_ref
from app.connectors.outreach import OutreachRouter

SECRET = "super-secret-value-123456"


class Recorder:
    def __init__(self):
        self.requests = []
        self.overrides = {}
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
        self.requests.append({"url": str(request.url), "payload": payload})
        for fragment, queue in self.overrides.items():
            if fragment in str(request.url) and queue:
                status, data = queue.pop(0)
                return httpx.Response(status, json=data)
        url = str(request.url)
        if "wabridge" in url:
            return httpx.Response(200, json={
                "status": True, "data": {"messageid": "wa-1"}})
        if "api.telegram.org" in url:
            return httpx.Response(200, json={
                "ok": True, "result": {"message_id": 42}})
        if "oauth2.googleapis.com/token" in url:
            return httpx.Response(200, json={
                "access_token": "access-" + payload["refresh_token"],
                "expires_in": 3600})
        if "messages/send" in url:
            return httpx.Response(200, json={"id": "gmail-1"})
        return httpx.Response(404, json={})

    def count(self, fragment):
        return sum(1 for r in self.requests if fragment in r["url"])


@pytest.fixture()
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(
        "app.connectors.outreach_routes.make_router",
        lambda: OutreachRouter(
            transport=httpx.MockTransport(rec.handle),
            sleep=rec.sleeps.append))
    for name in ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY",
                 "WABRIDGE_DEVICE_ID", "WABRIDGE_TEMPLATE_ID",
                 "WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID",
                 "TELEGRAM_BOT_TOKEN", "GOOGLE_OAUTH_CLIENT_ID",
                 "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REDIRECT_URI",
                 "GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    return rec


def make_tenant(client):
    email = "outreach-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Outreach Co", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": "Bearer " + resp.json()["token"]}
    created = client.post("/api/tenants", headers=headers, json={
        "name": "Outreach Co %s" % uuid.uuid4().hex[:6],
        "pack_key": "real_estate"})
    assert created.status_code == 200, created.text
    tenant_id = created.json()["tenant_id"]
    return {**headers, "X-Tenant-Id": str(tenant_id)}, tenant_id


def send(client, headers, body):
    return client.post("/api/outreach/send", headers=headers, json=body)


def test_status_all_channels_honest(client, recorder):
    headers, _ = make_tenant(client)
    resp = client.get("/api/outreach/status", headers=headers)
    assert resp.status_code == 200, resp.text
    channels = resp.json()["channels"]
    assert channels["whatsapp"]["status"] == "needs_creds"
    assert channels["email"]["status"] == "needs_creds"
    assert channels["telegram"]["status"] == "needs_creds"
    assert channels["instagram_dm"]["status"] == "not_available"
    assert "app review" in channels["instagram_dm"]["reason"]
    assert channels["linkedin"]["status"] == "not_available"
    assert "no official API" in channels["linkedin"]["reason"]
    assert SECRET not in resp.text


def test_status_requires_auth(client, recorder):
    assert client.get("/api/outreach/status").status_code == 401
    assert send(client, {}, {"channel": "telegram", "recipient": "123",
                             "text": "hi"}).status_code == 401


def test_dry_run_without_creds_records(client, recorder):
    headers, _ = make_tenant(client)
    resp = send(client, headers, {
        "channel": "telegram", "recipient": "12345", "text": "hello",
        "idempotency_key": "dry-1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "dry_run"
    assert body["error_code"] == "needs_creds"
    assert recorder.requests == []
    listed = client.get("/api/outreach/sends", headers=headers).json()
    assert listed["sends"][0]["record_id"] == body["record_id"]


def test_whatsapp_send_and_idempotent_duplicate(client, recorder,
                                                monkeypatch):
    headers, tenant_id = make_tenant(client)
    monkeypatch.setenv("WABRIDGE_APP_KEY_TENANT_%d" % tenant_id, SECRET)
    monkeypatch.setenv("WABRIDGE_AUTH_KEY_TENANT_%d" % tenant_id, SECRET)
    monkeypatch.setenv("WABRIDGE_DEVICE_ID_TENANT_%d" % tenant_id, "dev-1")
    body = {"channel": "whatsapp", "recipient": "+91 98765 43210",
            "text": "Site visit kal 11 baje?", "opt_in": True,
            "idempotency_key": "wa-key-1"}
    resp = send(client, headers, body)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "sent"
    assert resp.json()["provider_id"] == "wa-1"
    assert SECRET not in resp.text
    again = send(client, headers, body)
    assert again.json()["duplicate"] is True
    assert again.json()["record_id"] == resp.json()["record_id"]
    assert recorder.count("wabridge") == 1
    conflict = send(client, headers, {**body, "text": "different"})
    assert conflict.status_code == 409


def test_whatsapp_requires_opt_in_and_valid_phone(client, recorder):
    headers, _ = make_tenant(client)
    resp = send(client, headers, {
        "channel": "whatsapp", "recipient": "9876543210", "text": "hi"})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "opt_in_required"
    resp = send(client, headers, {
        "channel": "whatsapp", "recipient": "123", "text": "hi",
        "opt_in": True})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "invalid_phone"


def test_telegram_send_retry_then_success(client, recorder, monkeypatch):
    headers, tenant_id = make_tenant(client)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_TENANT_%d" % tenant_id,
                       "123456:" + SECRET)
    recorder.overrides["api.telegram.org"] = [
        (500, {"ok": False}), (429, {"ok": False})]
    resp = send(client, headers, {
        "channel": "telegram", "recipient": "@mychannel", "text": "hi",
        "idempotency_key": "tg-1"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "sent"
    assert resp.json()["attempts"] == 3
    assert resp.json()["provider_id"] == "42"
    assert SECRET not in resp.text


def test_failure_recorded_not_silent(client, recorder, monkeypatch):
    headers, tenant_id = make_tenant(client)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_TENANT_%d" % tenant_id,
                       "123456:" + SECRET)
    recorder.overrides["api.telegram.org"] = [
        (400, {"ok": False, "description": "bad chat"})]
    resp = send(client, headers, {
        "channel": "telegram", "recipient": "999", "text": "hi",
        "idempotency_key": "tg-fail"})
    assert resp.status_code == 502, resp.text
    assert resp.json()["status"] == "failed"
    assert resp.json()["error_code"] == "http_400"
    assert SECRET not in resp.text
    listed = client.get("/api/outreach/sends", headers=headers).json()
    assert listed["sends"][0]["status"] == "failed"


def test_email_gmail_per_tenant(client, recorder, monkeypatch, tmp_path):
    headers, tenant_id = make_tenant(client)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI",
                       "https://example.com/callback")
    # Another tenant's token must never serve this tenant.
    monkeypatch.setenv(token_ref(tenant_id + 99999), "other-tenant-token")
    resp = send(client, headers, {
        "channel": "email", "recipient": "asha@example.com",
        "subject": "Hello", "text": "Namaste", "idempotency_key": "em-1"})
    assert resp.json()["status"] == "dry_run"
    assert recorder.requests == []
    monkeypatch.setenv(token_ref(tenant_id), "refresh-mine-123456")
    resp = send(client, headers, {
        "channel": "email", "recipient": "asha@example.com",
        "subject": "Hello", "text": "Namaste", "idempotency_key": "em-2"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "sent"
    assert resp.json()["provider_id"] == "gmail-1"
    assert SECRET not in resp.text


def test_not_available_channels_recorded_409(client, recorder):
    headers, _ = make_tenant(client)
    for channel in ("instagram_dm", "linkedin"):
        resp = send(client, headers, {
            "channel": channel, "recipient": "someone", "text": "hi",
            "idempotency_key": "na-" + channel})
        assert resp.status_code == 409, resp.text
        assert resp.json()["status"] == "not_available"
    assert recorder.requests == []


def test_tenant_config_channel_choice(client, recorder, monkeypatch):
    headers, tenant_id = make_tenant(client)
    resp = send(client, headers, {"recipient": "12345", "text": "hi"})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "channel_not_configured"
    monkeypatch.setenv("OUTREACH_CHANNEL_TENANT_%d" % tenant_id, "telegram")
    status = client.get("/api/outreach/status", headers=headers).json()
    assert status["configured_channel"]["channel"] == "telegram"
    resp = send(client, headers, {
        "recipient": "12345", "text": "hi", "idempotency_key": "cfg-1"})
    assert resp.json()["channel"] == "telegram"
    assert resp.json()["status"] == "dry_run"


def test_validation_unknown_channel_and_caps(client, recorder):
    headers, _ = make_tenant(client)
    resp = send(client, headers, {
        "channel": "sms", "recipient": "123", "text": "hi"})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "unknown_channel"
    resp = send(client, headers, {
        "channel": "telegram", "recipient": "not a chat!", "text": "hi"})
    assert resp.json()["detail"]["code"] == "invalid_chat_id"
    resp = send(client, headers, {
        "channel": "telegram", "recipient": "123", "text": "x" * 4097})
    assert resp.json()["detail"]["code"] == "body_too_long"
    resp = send(client, headers, {
        "channel": "email", "recipient": "bad", "subject": "s",
        "text": "hi"})
    assert resp.json()["detail"]["code"] == "invalid_email"
    resp = send(client, headers, {
        "channel": "email", "recipient": "a@example.com", "text": "hi"})
    assert resp.json()["detail"]["code"] == "subject_required"


def test_cross_tenant_records_isolated(client, recorder):
    headers_a, _ = make_tenant(client)
    headers_b, _ = make_tenant(client)
    send(client, headers_a, {
        "channel": "telegram", "recipient": "123", "text": "hi",
        "idempotency_key": "shared-key"})
    listed_b = client.get("/api/outreach/sends", headers=headers_b).json()
    assert listed_b["sends"] == []
    # Same idempotency key in another tenant is its own record.
    resp = send(client, headers_b, {
        "channel": "telegram", "recipient": "123", "text": "hi",
        "idempotency_key": "shared-key"})
    assert resp.json()["duplicate"] is False
