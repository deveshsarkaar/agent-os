"""Webhook authentication contract tests: signatures, freshness, replay.

Every secret here is a fixture. No network is used: these are pure functions
over headers, raw bodies and a clock.
"""
import base64
import hashlib
import hmac
import json

import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.webhook_security import (
    PROVIDERS,
    ChannelCounter,
    ReplayGuard,
    WebhookRejected,
    verify_exotel,
    verify_google_calendar,
    verify_meta,
    verify_razorpay,
    verify_stripe,
    verify_telegram,
    verify_vapi,
    verify_webhook,
)

_SECRET = "fixture-secret-not-real"
_NOW = 1_767_225_600  # 2026-01-01T00:00:00Z


def _hmac(secret: str, payload: bytes) -> str:
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def _guard() -> ReplayGuard:
    return ReplayGuard()


def _body(**extra) -> bytes:
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "1", "time": _NOW - 10}]}
    payload.update(extra)
    return json.dumps(payload).encode()


# --- meta family -----------------------------------------------------------

@pytest.mark.parametrize("provider", ["whatsapp_cloud", "meta_graph", "instagram_graph"])
def test_meta_accepts_a_correctly_signed_body(provider):
    body = _body()
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    event = verify_meta(provider, headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.provider == provider
    assert event.event_id == _hmac(_SECRET, body)
    assert event.timestamp == _NOW - 10
    assert event.payload["object"] == "whatsapp_business_account"


def test_meta_rejects_a_tampered_body():
    body = _body()
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    tampered = body.replace(b"whatsapp_business_account", b"whatsapp_business_account2")
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", headers, tampered, secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "bad_signature"


def test_meta_rejects_a_missing_signature():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", {}, _body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "missing_signature"


def test_meta_rejects_a_non_sha256_scheme():
    body = _body()
    headers = {"X-Hub-Signature-256": "sha1=" + _hmac(_SECRET, body)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("meta_graph", headers, body, secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "unsupported_signature"


def test_meta_signature_header_lookup_is_case_insensitive():
    body = _body()
    headers = {"x-hub-signature-256": "sha256=" + _hmac(_SECRET, body).upper()}
    event = verify_meta("instagram_graph", headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id


def test_meta_rejects_a_replayed_delivery():
    body = _body()
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    guard = _guard()
    verify_meta("whatsapp_cloud", headers, body, secret=_SECRET, now=_NOW, replay=guard)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", headers, body, secret=_SECRET, now=_NOW, replay=guard)
    assert excinfo.value.reason == "replayed"


def test_meta_rejects_a_delivery_older_than_the_retry_horizon():
    body = _body(entry=[{"id": "1", "time": _NOW - 8 * 24 * 3600}])
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "stale_timestamp"


def test_meta_rejects_a_future_dated_delivery():
    body = _body(entry=[{"id": "1", "time": _NOW + 3600}])
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "future_timestamp"


def test_meta_requires_raw_bytes():
    body = _body()
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", headers, json.loads(body), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "raw_body_required"


def test_meta_reads_the_app_secret_from_the_environment(monkeypatch):
    monkeypatch.setenv("WHATSAPP_APP_SECRET", _SECRET)
    body = _body()
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    assert verify_meta("whatsapp_cloud", headers, body, now=_NOW, replay=_guard()).event_id


def test_meta_raises_not_configured_without_a_secret(monkeypatch):
    monkeypatch.delenv("META_APP_SECRET", raising=False)
    with pytest.raises(NotConfigured):
        verify_meta("meta_graph", {"X-Hub-Signature-256": "sha256=abc"}, _body(), now=_NOW)


def test_meta_unknown_provider_is_an_integration_error():
    with pytest.raises(IntegrationError):
        verify_meta("not_a_provider", {}, _body(), secret=_SECRET)


def test_rejection_text_never_contains_the_secret():
    body = _body()
    headers = {"X-Hub-Signature-256": "sha256=" + "0" * 64}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_meta("whatsapp_cloud", headers, body, secret=_SECRET, now=_NOW)
    assert _SECRET not in str(excinfo.value)


# --- telegram --------------------------------------------------------------

def _telegram_body(update_id=9001, date=_NOW - 5):
    return json.dumps({"update_id": update_id, "message": {"date": date, "text": "hi"}}).encode()


def test_telegram_accepts_the_configured_secret_token():
    body = _telegram_body()
    headers = {"X-Telegram-Bot-Api-Secret-Token": _SECRET}
    event = verify_telegram(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id == "9001"
    assert event.timestamp == _NOW - 5


def test_telegram_rejects_a_wrong_secret_token():
    headers = {"X-Telegram-Bot-Api-Secret-Token": "wrong"}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_telegram(headers, _telegram_body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "bad_secret_token"


def test_telegram_rejects_a_missing_secret_token():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_telegram({}, _telegram_body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "missing_secret_token"


def test_telegram_rejects_a_repeated_update_id():
    headers = {"X-Telegram-Bot-Api-Secret-Token": _SECRET}
    guard = _guard()
    verify_telegram(headers, _telegram_body(), secret=_SECRET, now=_NOW, replay=guard)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_telegram(headers, _telegram_body(), secret=_SECRET, now=_NOW, replay=guard)
    assert excinfo.value.reason == "replayed"


def test_telegram_rejects_an_update_without_an_id():
    headers = {"X-Telegram-Bot-Api-Secret-Token": _SECRET}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_telegram(headers, b'{"message": {}}', secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "invalid_payload"


# --- razorpay --------------------------------------------------------------

def _razorpay_body(created_at=_NOW - 30):
    return json.dumps({"event": "payment.captured", "created_at": created_at,
                       "payload": {"payment": {"entity": {"id": "pay_1"}}}}).encode()


def test_razorpay_accepts_a_hex_signature_and_uses_the_event_id_header():
    body = _razorpay_body()
    headers = {"X-Razorpay-Signature": _hmac(_SECRET, body), "X-Razorpay-Event-Id": "evt_ABC"}
    event = verify_razorpay(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id == "evt_abc"
    assert event.timestamp == _NOW - 30


def test_razorpay_falls_back_to_the_signature_as_identity():
    body = _razorpay_body()
    headers = {"X-Razorpay-Signature": _hmac(_SECRET, body)}
    event = verify_razorpay(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id == _hmac(_SECRET, body)


def test_razorpay_rejects_a_bad_signature():
    headers = {"X-Razorpay-Signature": "deadbeef"}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_razorpay(headers, _razorpay_body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "bad_signature"


def test_razorpay_rejects_a_delivery_past_the_retry_horizon():
    body = _razorpay_body(created_at=_NOW - 2 * 24 * 3600)
    headers = {"X-Razorpay-Signature": _hmac(_SECRET, body)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_razorpay(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "stale_timestamp"


def test_razorpay_rejects_a_replayed_event():
    body = _razorpay_body()
    headers = {"X-Razorpay-Signature": _hmac(_SECRET, body), "X-Razorpay-Event-Id": "evt_1"}
    guard = _guard()
    verify_razorpay(headers, body, secret=_SECRET, now=_NOW, replay=guard)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_razorpay(headers, body, secret=_SECRET, now=_NOW, replay=guard)
    assert excinfo.value.reason == "replayed"


# --- stripe ----------------------------------------------------------------

def _stripe_body(event_id="evt_1"):
    return json.dumps({"id": event_id, "type": "checkout.session.completed"}).encode()


def _stripe_header(body, timestamp=_NOW - 10, secret=_SECRET):
    signed = str(timestamp).encode() + b"." + body
    return {"Stripe-Signature": f"t={timestamp},v1={_hmac(secret, signed)}"}


def test_stripe_accepts_a_valid_signature():
    body = _stripe_body()
    event = verify_stripe(_stripe_header(body), body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id == "evt_1"
    assert event.timestamp == _NOW - 10


def test_stripe_accepts_any_matching_v1_signature():
    body = _stripe_body()
    good = _stripe_header(body)["Stripe-Signature"]
    headers = {"Stripe-Signature": "v1=" + "0" * 64 + "," + good}
    assert verify_stripe(headers, body, secret=_SECRET, now=_NOW, replay=_guard()).event_id == "evt_1"


def test_stripe_rejects_a_signature_outside_the_tolerance():
    body = _stripe_body()
    headers = _stripe_header(body, timestamp=_NOW - 301)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_stripe(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "stale_timestamp"


def test_stripe_rejects_a_body_signed_with_another_secret():
    body = _stripe_body()
    headers = _stripe_header(body, secret="other-secret")
    with pytest.raises(WebhookRejected) as excinfo:
        verify_stripe(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "bad_signature"


def test_stripe_rejects_a_header_without_a_timestamp():
    body = _stripe_body()
    headers = {"Stripe-Signature": "v1=" + _hmac(_SECRET, body)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_stripe(headers, body, secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "missing_timestamp"


def test_stripe_rejects_a_header_without_a_signature():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_stripe({"Stripe-Signature": f"t={_NOW}"}, _stripe_body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "missing_signature"


def test_stripe_rejects_a_replayed_event():
    body = _stripe_body()
    headers = _stripe_header(body)
    guard = _guard()
    verify_stripe(headers, body, secret=_SECRET, now=_NOW, replay=guard)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_stripe(headers, body, secret=_SECRET, now=_NOW, replay=guard)
    assert excinfo.value.reason == "replayed"


def test_stripe_tolerance_can_be_overridden():
    body = _stripe_body()
    headers = _stripe_header(body, timestamp=_NOW - 600)
    assert verify_stripe(headers, body, secret=_SECRET, now=_NOW, replay=_guard(),
                         tolerance_seconds=3600).event_id == "evt_1"


# --- google calendar -------------------------------------------------------

def _google_headers(number=7, token=_SECRET, channel="chan-1"):
    return {"X-Goog-Channel-Token": token, "X-Goog-Channel-ID": channel,
            "X-Goog-Message-Number": str(number), "X-Goog-Resource-State": "exists"}


def test_google_calendar_accepts_the_channel_token():
    event = verify_google_calendar(_google_headers(), b'{"resourceId": "r1"}',
                                   secret=_SECRET, channels=ChannelCounter())
    assert event.event_id == "chan-1:7"
    assert event.timestamp is None


def test_google_calendar_rejects_a_wrong_channel_token():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_google_calendar(_google_headers(token="wrong"), b"{}",
                               secret=_SECRET, channels=ChannelCounter())
    assert excinfo.value.reason == "bad_secret_token"


def test_google_calendar_rejects_a_missing_channel_token():
    headers = _google_headers()
    headers.pop("X-Goog-Channel-Token")
    with pytest.raises(WebhookRejected) as excinfo:
        verify_google_calendar(headers, b"{}", secret=_SECRET, channels=ChannelCounter())
    assert excinfo.value.reason == "missing_secret_token"


def test_google_calendar_rejects_an_older_message_number():
    counter = ChannelCounter()
    verify_google_calendar(_google_headers(number=9), b"{}", secret=_SECRET, channels=counter)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_google_calendar(_google_headers(number=8), b"{}", secret=_SECRET, channels=counter)
    assert excinfo.value.reason == "replayed"


def test_google_calendar_allows_a_retry_with_the_same_message_number():
    counter = ChannelCounter()
    verify_google_calendar(_google_headers(number=9), b"{}", secret=_SECRET, channels=counter)
    assert verify_google_calendar(_google_headers(number=9), b"{}",
                                  secret=_SECRET, channels=counter).event_id == "chan-1:9"


def test_google_calendar_tracks_channels_separately():
    counter = ChannelCounter()
    verify_google_calendar(_google_headers(number=9, channel="a"), b"{}",
                           secret=_SECRET, channels=counter)
    assert verify_google_calendar(_google_headers(number=2, channel="b"), b"{}",
                                  secret=_SECRET, channels=counter).event_id == "b:2"


def test_google_calendar_rejects_a_missing_message_number():
    headers = _google_headers()
    headers.pop("X-Goog-Message-Number")
    with pytest.raises(WebhookRejected) as excinfo:
        verify_google_calendar(headers, b"{}", secret=_SECRET, channels=ChannelCounter())
    assert excinfo.value.reason == "missing_message_number"


# --- exotel ----------------------------------------------------------------

def test_exotel_accepts_a_bare_hex_signature():
    body = b'{"CallSid": "abc", "Status": "completed"}'
    headers = {"X-Exotel-Signature": _hmac(_SECRET, body)}
    event = verify_exotel(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id == _hmac(_SECRET, body)
    assert event.timestamp is None


def test_exotel_accepts_the_timestamped_form_and_enforces_the_window():
    body = b'{"CallSid": "abc"}'
    header = f"v={_NOW - 5},d={_hmac(_SECRET, body)}"
    event = verify_exotel({"X-Exotel-Signature": header}, body,
                          secret=_SECRET, now=_NOW, replay=_guard())
    assert event.timestamp == _NOW - 5

    stale = f"v={_NOW - 400},d={_hmac(_SECRET, body)}"
    with pytest.raises(WebhookRejected) as excinfo:
        verify_exotel({"X-Exotel-Signature": stale}, body,
                      secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "stale_timestamp"


def test_exotel_rejects_a_bad_signature():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_exotel({"X-Exotel-Signature": "00"}, b"{}", secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "bad_signature"


def test_exotel_rejects_a_missing_signature():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_exotel({}, b"{}", secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "missing_signature"


# --- vapi ------------------------------------------------------------------

def _vapi_body():
    return json.dumps({"message": {"type": "status-update", "call": {"id": "c1"}}}).encode()


def test_vapi_accepts_the_legacy_shared_secret_header():
    event = verify_vapi({"X-Vapi-Secret": _SECRET}, _vapi_body(),
                        secret=_SECRET, now=_NOW, replay=_guard())
    assert event.event_id == hashlib.sha256(_vapi_body()).hexdigest()


def test_vapi_accepts_a_bearer_token():
    headers = {"Authorization": "Bearer " + _SECRET}
    assert verify_vapi(headers, _vapi_body(), secret=_SECRET, now=_NOW, replay=_guard()).event_id


def test_vapi_rejects_a_wrong_shared_secret():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_vapi({"X-Vapi-Secret": "nope"}, _vapi_body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "bad_secret_token"


def test_vapi_rejects_a_missing_credential():
    with pytest.raises(WebhookRejected) as excinfo:
        verify_vapi({}, _vapi_body(), secret=_SECRET, now=_NOW)
    assert excinfo.value.reason == "missing_secret"


def test_vapi_accepts_a_configured_hmac_credential():
    body = _vapi_body()
    timestamp = _NOW - 5
    signed = str(timestamp).encode() + b"." + body
    headers = {"x-signature": _hmac(_SECRET, signed), "x-timestamp": str(timestamp)}
    event = verify_vapi(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert event.timestamp == timestamp


def test_vapi_supports_a_base64_encoded_hmac_credential():
    body = _vapi_body()
    timestamp = _NOW - 5
    signed = str(timestamp).encode() + b"." + body
    digest = hmac.new(_SECRET.encode(), signed, hashlib.sha256).digest()
    headers = {"x-signature": base64.b64encode(digest).decode(), "x-timestamp": str(timestamp)}
    assert verify_vapi(headers, body, secret=_SECRET, now=_NOW, replay=_guard(),
                       encoding="base64").event_id


def test_vapi_rejects_a_stale_hmac_timestamp():
    body = _vapi_body()
    timestamp = _NOW - 400
    signed = str(timestamp).encode() + b"." + body
    headers = {"x-signature": _hmac(_SECRET, signed), "x-timestamp": str(timestamp)}
    with pytest.raises(WebhookRejected) as excinfo:
        verify_vapi(headers, body, secret=_SECRET, now=_NOW, replay=_guard())
    assert excinfo.value.reason == "stale_timestamp"


def test_vapi_rejects_a_replayed_event():
    body = _vapi_body()
    headers = {"X-Vapi-Secret": _SECRET}
    guard = _guard()
    verify_vapi(headers, body, secret=_SECRET, now=_NOW, replay=guard)
    with pytest.raises(WebhookRejected) as excinfo:
        verify_vapi(headers, body, secret=_SECRET, now=_NOW, replay=guard)
    assert excinfo.value.reason == "replayed"


def test_vapi_rejects_an_unsupported_encoding():
    body = _vapi_body()
    timestamp = _NOW - 5
    headers = {"x-signature": "abc", "x-timestamp": str(timestamp)}
    with pytest.raises(IntegrationError):
        verify_vapi(headers, body, secret=_SECRET, now=_NOW, replay=_guard(), encoding="rot13")


# --- replay guard and dispatcher -------------------------------------------

def test_replay_guard_expires_entries():
    ticks = [0.0]
    guard = ReplayGuard(ttl_seconds=10, clock=lambda: ticks[0])
    assert guard.accept("k") is True
    assert guard.accept("k") is False
    ticks[0] = 11.0
    assert guard.accept("k") is True


def test_replay_guard_stays_bounded():
    guard = ReplayGuard(max_entries=2, ttl_seconds=10_000, clock=lambda: 0.0)
    assert guard.accept("a") and guard.accept("b")
    assert guard.accept("c")
    assert guard.accept("a") is True  # "a" was evicted, not remembered


def test_replay_guard_rejects_an_empty_key():
    assert ReplayGuard().accept("") is False


def test_channel_counter_rejects_a_non_integer_number():
    assert ChannelCounter().advance("chan", "7") is False


@pytest.mark.parametrize("provider", PROVIDERS)
def test_every_supported_provider_is_routed(provider):
    body = _telegram_body() if provider == "telegram" else _body()
    if provider in ("whatsapp_cloud", "meta_graph", "instagram_graph"):
        headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    elif provider == "telegram":
        headers = {"X-Telegram-Bot-Api-Secret-Token": _SECRET}
    elif provider == "razorpay":
        headers = {"X-Razorpay-Signature": _hmac(_SECRET, body)}
    elif provider == "stripe":
        headers = _stripe_header(body)
    elif provider == "google_calendar":
        headers = _google_headers()
    elif provider == "exotel":
        headers = {"X-Exotel-Signature": _hmac(_SECRET, body)}
    else:
        headers = {"X-Vapi-Secret": _SECRET}
    options = {"secret": _SECRET, "now": _NOW, "replay": _guard()}
    if provider == "google_calendar":
        options["channels"] = ChannelCounter()
    event = verify_webhook(provider, headers, body, **options)
    assert event.provider == provider
    assert event.event_id


def test_unknown_provider_is_rejected():
    with pytest.raises(IntegrationError):
        verify_webhook("carrier_pigeon", {}, b"{}", secret=_SECRET)


def test_verify_webhook_passes_provider_options_through():
    body = _body(entry=[{"id": "1", "time": _NOW - 8 * 24 * 3600}])
    headers = {"X-Hub-Signature-256": "sha256=" + _hmac(_SECRET, body)}
    event = verify_webhook("whatsapp_cloud", headers, body, secret=_SECRET, now=_NOW,
                           replay=_guard(), tolerance_seconds=30 * 24 * 3600)
    assert event.timestamp == _NOW - 8 * 24 * 3600
