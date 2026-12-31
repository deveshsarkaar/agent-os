"""Inbound webhook authentication for the provider adapters.

Every provider that calls us back needs the same three checks before its payload
is trusted: proof the request came from the provider (a signature or a shared
secret), proof it is fresh (a timestamp inside a tolerance window), and proof it
has not been processed before (a replay guard keyed on the provider's own event
identity). This module owns those checks so routes and connectors do not
re-implement them provider by provider.

Raw request bytes are required. Signatures cover the exact body the provider
sent, so a re-serialized dict will not verify. Credentials come from the
environment when not passed explicitly. No credential, signature or payload
value is ever included in an error message or exception text.

Provider notes, from each provider's own documentation:

* WhatsApp Cloud, Meta and Instagram sign the body with the app secret and send
  ``X-Hub-Signature-256: sha256=<hex>``. The event time is ``entry[].time``.
* Telegram sends ``X-Telegram-Bot-Api-Secret-Token`` equal to the ``secret_token``
  set on ``setWebhook``. The update identity is ``update_id``.
* Razorpay sends ``X-Razorpay-Signature`` (HMAC-SHA256 hex of the raw body, no
  prefix) plus ``X-Razorpay-Event-Id``. The event time is ``created_at``.
* Stripe sends ``Stripe-Signature: t=<unix>,v1=<hex>[,v1=<hex>]`` where ``v1`` is
  HMAC-SHA256 of ``"<t>.<body>"``. Stripe's own default tolerance is 300s.
* Google Calendar push notifications carry no signature. The only secret is the
  channel ``token``, echoed as ``X-Goog-Channel-Token``; ``X-Goog-Message-Number``
  increases per channel and is reused on retry, so it gives ordering, not
  freshness.
* Exotel documents HMAC-SHA256 on ``X-Exotel-Signature`` but not the digest
  encoding, so both a bare hex digest and a ``v=<unix>,d=<hex>`` form are
  accepted; the timestamp window applies only when the header carries ``v=``.
* Vapi has no single signature scheme. It sends the legacy shared secret in
  ``X-Vapi-Secret`` (or as a bearer token), or signs with a custom HMAC
  credential whose headers and payload format are configured per credential.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable, Mapping

from .adapters.base import IntegrationError, NotConfigured

__all__ = [
    "ChannelCounter",
    "PROVIDERS",
    "ReplayGuard",
    "WebhookEvent",
    "WebhookRejected",
    "verify_exotel",
    "verify_google_calendar",
    "verify_meta",
    "verify_razorpay",
    "verify_stripe",
    "verify_telegram",
    "verify_vapi",
    "verify_webhook",
]

DEFAULT_TOLERANCE_SECONDS = 300
"""Tolerance for providers that publish no retry horizon of their own."""

_META_PROVIDERS = ("whatsapp_cloud", "meta_graph", "instagram_graph")

_SECRET_ENV = {
    "whatsapp_cloud": "WHATSAPP_APP_SECRET",
    "meta_graph": "META_APP_SECRET",
    "instagram_graph": "INSTAGRAM_APP_SECRET",
    "telegram": "TELEGRAM_WEBHOOK_SECRET",
    "razorpay": "RAZORPAY_WEBHOOK_SECRET",
    "stripe": "STRIPE_WEBHOOK_SECRET",
    "google_calendar": "GOOGLE_CALENDAR_CHANNEL_TOKEN",
    "exotel": "EXOTEL_WEBHOOK_SECRET",
    "vapi": "VAPI_WEBHOOK_SECRET",
}

# A delivery that is older than the provider's own retry horizon cannot be a
# first attempt, but a short window would reject the provider's own retries.
# None means the provider sends no signed timestamp, so only replay applies.
_PROVIDER_TOLERANCE: dict[str, int | None] = {
    "whatsapp_cloud": 7 * 24 * 3600,
    "meta_graph": 7 * 24 * 3600,
    "instagram_graph": 7 * 24 * 3600,
    "razorpay": 24 * 3600,
    "stripe": DEFAULT_TOLERANCE_SECONDS,
    "exotel": DEFAULT_TOLERANCE_SECONDS,
    "telegram": None,
    "google_calendar": None,
    "vapi": DEFAULT_TOLERANCE_SECONDS,
}

PROVIDERS = tuple(_SECRET_ENV)


class WebhookRejected(IntegrationError):
    """A webhook failed authentication, freshness or replay checks.

    ``reason`` is a fixed code, never a value from the request, so it is safe to
    log and to return to the caller.
    """

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(f"{provider}: webhook rejected ({reason})")
        self.provider = provider
        self.reason = reason


@dataclass(frozen=True)
class WebhookEvent:
    """A webhook that passed every check, ready to be processed."""

    provider: str
    event_id: str
    timestamp: int | None
    payload: dict


class ReplayGuard:
    """Bounded, process-local memory of event identities already accepted.

    A single-process deployment is fully covered. Behind several workers or
    hosts, a shared store is required; this guard is the per-process floor.
    """

    def __init__(self, *, ttl_seconds: int = 3600, max_entries: int = 4096,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = max(1, int(ttl_seconds))
        self._max = max(1, int(max_entries))
        self._clock = clock
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def accept(self, key: str) -> bool:
        """Record an event identity; return False when it was already recorded."""
        if not isinstance(key, str) or not key:
            return False
        now = self._clock()
        with self._lock:
            self._expire(now)
            if key in self._seen:
                return False
            self._seen[key] = now + self._ttl
            while len(self._seen) > self._max:
                self._seen.pop(next(iter(self._seen)))
            return True

    def _expire(self, now: float) -> None:
        for key in [key for key, expires in self._seen.items() if expires <= now]:
            self._seen.pop(key, None)


class ChannelCounter:
    """Per-channel message-number ordering for providers without a signature.

    Google reuses a message number when it retries a delivery, so an equal
    number is accepted and only a lower number is a replay.
    """

    def __init__(self, *, max_channels: int = 1024) -> None:
        self._max = max(1, int(max_channels))
        self._last: dict[str, int] = {}
        self._lock = threading.Lock()

    def advance(self, channel: str, number: int) -> bool:
        """Record a message number; return False when it is older than the last."""
        if not isinstance(channel, str) or not channel:
            return False
        if not isinstance(number, int) or isinstance(number, bool):
            return False
        with self._lock:
            last = self._last.get(channel)
            if last is not None and number < last:
                return False
            self._last[channel] = number if last is None else max(last, number)
            while len(self._last) > self._max:
                self._last.pop(next(iter(self._last)))
            return True


_REPLAY = ReplayGuard()
_CHANNELS = ChannelCounter()


def _raw(provider: str, body: object) -> bytes:
    if isinstance(body, (bytes, bytearray, memoryview)):
        return bytes(body)
    raise WebhookRejected(provider, "raw_body_required")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _secret(provider: str, explicit: str | None) -> str:
    value = (explicit or "").strip() or _env(_SECRET_ENV[provider])
    if not value:
        raise NotConfigured(f"{provider}: not configured")
    return value


def _header(headers: Mapping[str, str], name: str) -> str:
    wanted = name.lower()
    for key, value in headers.items():
        if str(key).lower() == wanted:
            return str(value).strip()
    return ""


def _digest(secret: str, payload: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _encoded_digest(secret: str, payload: bytes, encoding: str) -> str:
    raw = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).digest()
    if encoding == "base64":
        return base64.b64encode(raw).decode("ascii")
    if encoding == "hex":
        return raw.hex()
    raise IntegrationError(f"vapi: unsupported signature encoding {encoding!r}")


def _matches(expected: str, provided: str) -> bool:
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _payload(provider: str, body: bytes) -> dict:
    if not body.strip():
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise WebhookRejected(provider, "invalid_payload") from None
    if not isinstance(data, dict):
        raise WebhookRejected(provider, "invalid_payload")
    return data


def _tolerance(provider: str, override: int | None) -> int | None:
    if override is not None:
        return override
    return _PROVIDER_TOLERANCE.get(provider, DEFAULT_TOLERANCE_SECONDS)


def _freshness(provider: str, timestamp: int | None, *, now: float,
               tolerance_seconds: int | None, future_skew_seconds: int = 60) -> int | None:
    if timestamp is None:
        return None
    if tolerance_seconds is None:
        return timestamp
    if now - timestamp > tolerance_seconds:
        raise WebhookRejected(provider, "stale_timestamp")
    if timestamp - now > future_skew_seconds:
        raise WebhookRejected(provider, "future_timestamp")
    return timestamp


def _guard(provider: str, replay: ReplayGuard | None, key: str) -> None:
    if not key:
        raise WebhookRejected(provider, "missing_event_identity")
    guard = replay if replay is not None else _REPLAY
    if not guard.accept(key):
        raise WebhookRejected(provider, "replayed")


def _entry_time(payload: dict) -> int | None:
    entries = payload.get("entry")
    if isinstance(entries, list) and entries and isinstance(entries[0], dict):
        return _as_int(entries[0].get("time"))
    return None


def _telegram_time(payload: dict) -> int | None:
    for key in ("message", "edited_message", "channel_post", "callback_query"):
        section = payload.get(key)
        if isinstance(section, dict):
            stamp = _as_int(section.get("date"))
            if stamp is not None:
                return stamp
    return None


def verify_meta(provider: str, headers: Mapping[str, str], body: object, *,
                secret: str | None = None, now: float | None = None,
                replay: ReplayGuard | None = None,
                tolerance_seconds: int | None = None) -> WebhookEvent:
    """WhatsApp Cloud, Facebook Page and Instagram webhooks (X-Hub-Signature-256)."""
    if provider not in _META_PROVIDERS:
        raise IntegrationError(f"webhook: unknown meta provider {provider!r}")
    raw = _raw(provider, body)
    secret_value = _secret(provider, secret)
    header = _header(headers, "X-Hub-Signature-256")
    if not header:
        raise WebhookRejected(provider, "missing_signature")
    algorithm, _, provided = header.partition("=")
    provided = provided.strip().lower()
    if algorithm.strip().lower() != "sha256" or not provided:
        raise WebhookRejected(provider, "unsupported_signature")
    if not _matches(_digest(secret_value, raw), provided):
        raise WebhookRejected(provider, "bad_signature")
    payload = _payload(provider, raw)
    moment = time.time() if now is None else now
    timestamp = _freshness(provider, _entry_time(payload), now=moment,
                           tolerance_seconds=_tolerance(provider, tolerance_seconds))
    _guard(provider, replay, f"{provider}:{provided}")
    return WebhookEvent(provider, provided, timestamp, payload)


def verify_telegram(headers: Mapping[str, str], body: object, *,
                    secret: str | None = None, now: float | None = None,
                    replay: ReplayGuard | None = None,
                    tolerance_seconds: int | None = None) -> WebhookEvent:
    """Telegram bot updates (X-Telegram-Bot-Api-Secret-Token)."""
    provider = "telegram"
    raw = _raw(provider, body)
    expected = _secret(provider, secret)
    provided = _header(headers, "X-Telegram-Bot-Api-Secret-Token")
    if not provided:
        raise WebhookRejected(provider, "missing_secret_token")
    if not _matches(expected, provided):
        raise WebhookRejected(provider, "bad_secret_token")
    payload = _payload(provider, raw)
    update_id = _as_int(payload.get("update_id"))
    if update_id is None:
        raise WebhookRejected(provider, "invalid_payload")
    moment = time.time() if now is None else now
    timestamp = _freshness(provider, _telegram_time(payload), now=moment,
                           tolerance_seconds=_tolerance(provider, tolerance_seconds))
    _guard(provider, replay, f"{provider}:{update_id}")
    return WebhookEvent(provider, str(update_id), timestamp, payload)


def verify_razorpay(headers: Mapping[str, str], body: object, *,
                    secret: str | None = None, now: float | None = None,
                    replay: ReplayGuard | None = None,
                    tolerance_seconds: int | None = None) -> WebhookEvent:
    """Razorpay webhooks (X-Razorpay-Signature, hex HMAC of the raw body)."""
    provider = "razorpay"
    raw = _raw(provider, body)
    secret_value = _secret(provider, secret)
    provided = _header(headers, "X-Razorpay-Signature").lower()
    if not provided:
        raise WebhookRejected(provider, "missing_signature")
    if not _matches(_digest(secret_value, raw), provided):
        raise WebhookRejected(provider, "bad_signature")
    payload = _payload(provider, raw)
    moment = time.time() if now is None else now
    timestamp = _freshness(provider, _as_int(payload.get("created_at")), now=moment,
                           tolerance_seconds=_tolerance(provider, tolerance_seconds))
    event_id = _header(headers, "X-Razorpay-Event-Id").lower() or provided
    _guard(provider, replay, f"{provider}:{event_id}")
    return WebhookEvent(provider, event_id, timestamp, payload)


def verify_stripe(headers: Mapping[str, str], body: object, *,
                  secret: str | None = None, now: float | None = None,
                  replay: ReplayGuard | None = None,
                  tolerance_seconds: int | None = None) -> WebhookEvent:
    """Stripe webhooks (Stripe-Signature: t=...,v1=...)."""
    provider = "stripe"
    raw = _raw(provider, body)
    secret_value = _secret(provider, secret)
    header = _header(headers, "Stripe-Signature")
    if not header:
        raise WebhookRejected(provider, "missing_signature")
    fields: dict[str, str] = {}
    signatures: list[str] = []
    for part in header.split(","):
        name, separator, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if not separator or not name or not value:
            continue
        if name == "v1":
            signatures.append(value)
        elif name == "t":
            fields[name] = value
    timestamp = _as_int(fields.get("t"))
    if timestamp is None:
        raise WebhookRejected(provider, "missing_timestamp")
    if not signatures:
        raise WebhookRejected(provider, "missing_signature")
    moment = time.time() if now is None else now
    _freshness(provider, timestamp, now=moment,
               tolerance_seconds=_tolerance(provider, tolerance_seconds))
    signed = fields["t"].encode("utf-8") + b"." + raw
    expected = _digest(secret_value, signed)
    if not any(_matches(expected, signature) for signature in signatures):
        raise WebhookRejected(provider, "bad_signature")
    payload = _payload(provider, raw)
    event_id = payload.get("id")
    event_id = event_id if isinstance(event_id, str) and event_id else expected
    _guard(provider, replay, f"{provider}:{event_id}")
    return WebhookEvent(provider, event_id, timestamp, payload)


def verify_google_calendar(headers: Mapping[str, str], body: object, *,
                           secret: str | None = None, now: float | None = None,
                           replay: ReplayGuard | None = None,
                           tolerance_seconds: int | None = None,
                           channels: ChannelCounter | None = None) -> WebhookEvent:
    """Google Calendar push notifications (channel token, message-number ordering)."""
    provider = "google_calendar"
    raw = _raw(provider, body)
    expected = _secret(provider, secret)
    provided = _header(headers, "X-Goog-Channel-Token")
    if not provided:
        raise WebhookRejected(provider, "missing_secret_token")
    if not _matches(expected, provided):
        raise WebhookRejected(provider, "bad_secret_token")
    channel = _header(headers, "X-Goog-Channel-ID")
    if not channel:
        raise WebhookRejected(provider, "missing_channel")
    number = _as_int(_header(headers, "X-Goog-Message-Number"))
    if number is None:
        raise WebhookRejected(provider, "missing_message_number")
    counter = channels if channels is not None else _CHANNELS
    if not counter.advance(channel, number):
        raise WebhookRejected(provider, "replayed")
    payload = _payload(provider, raw)
    return WebhookEvent(provider, f"{channel}:{number}", None, payload)


def verify_exotel(headers: Mapping[str, str], body: object, *,
                  secret: str | None = None, now: float | None = None,
                  replay: ReplayGuard | None = None,
                  tolerance_seconds: int | None = None) -> WebhookEvent:
    """Exotel webhooks (X-Exotel-Signature, HMAC-SHA256 of the raw body)."""
    provider = "exotel"
    raw = _raw(provider, body)
    secret_value = _secret(provider, secret)
    header = _header(headers, "X-Exotel-Signature")
    if not header:
        raise WebhookRejected(provider, "missing_signature")
    provided = header
    timestamp: int | None = None
    if header.lower().startswith("v="):
        parts: dict[str, str] = {}
        for part in header.split(","):
            name, separator, value = part.partition("=")
            if separator:
                parts[name.strip().lower()] = value.strip()
        provided = parts.get("d", "")
        timestamp = _as_int(parts.get("v"))
        if not provided:
            raise WebhookRejected(provider, "unsupported_signature")
    provided = provided.strip().lower()
    if not _matches(_digest(secret_value, raw), provided):
        raise WebhookRejected(provider, "bad_signature")
    moment = time.time() if now is None else now
    timestamp = _freshness(provider, timestamp, now=moment,
                           tolerance_seconds=_tolerance(provider, tolerance_seconds))
    payload = _payload(provider, raw)
    _guard(provider, replay, f"{provider}:{provided}")
    return WebhookEvent(provider, provided, timestamp, payload)


def verify_vapi(headers: Mapping[str, str], body: object, *,
                secret: str | None = None, now: float | None = None,
                replay: ReplayGuard | None = None,
                tolerance_seconds: int | None = None,
                signature_header: str = "x-signature",
                timestamp_header: str = "x-timestamp",
                encoding: str = "hex") -> WebhookEvent:
    """Vapi server events (shared secret, or a configured HMAC credential)."""
    provider = "vapi"
    raw = _raw(provider, body)
    secret_value = _secret(provider, secret)
    moment = time.time() if now is None else now
    signature = _header(headers, signature_header)
    timestamp: int | None = None
    if signature:
        timestamp = _as_int(_header(headers, timestamp_header))
        if timestamp is None:
            raise WebhookRejected(provider, "missing_timestamp")
        _freshness(provider, timestamp, now=moment,
                   tolerance_seconds=_tolerance(provider, tolerance_seconds))
        signed = str(timestamp).encode("utf-8") + b"." + raw
        expected = _encoded_digest(secret_value, signed, encoding)
        if not _matches(expected, signature):
            raise WebhookRejected(provider, "bad_signature")
        event_id = expected
    else:
        provided = _header(headers, "X-Vapi-Secret")
        if not provided:
            authorization = _header(headers, "Authorization")
            prefix = "bearer "
            if authorization.lower().startswith(prefix):
                provided = authorization[len(prefix):].strip()
        if not provided:
            raise WebhookRejected(provider, "missing_secret")
        if not _matches(secret_value, provided):
            raise WebhookRejected(provider, "bad_secret_token")
        event_id = hashlib.sha256(raw).hexdigest()
    payload = _payload(provider, raw)
    _guard(provider, replay, f"{provider}:{event_id}")
    return WebhookEvent(provider, event_id, timestamp, payload)


_DISPATCH: dict[str, Callable[..., WebhookEvent]] = {
    "telegram": verify_telegram,
    "razorpay": verify_razorpay,
    "stripe": verify_stripe,
    "google_calendar": verify_google_calendar,
    "exotel": verify_exotel,
    "vapi": verify_vapi,
}


def verify_webhook(provider: str, headers: Mapping[str, str], body: object,
                   **options) -> WebhookEvent:
    """Verify one inbound webhook for any supported provider.

    Raises WebhookRejected when the request must not be trusted and
    NotConfigured when the provider's secret is absent.
    """
    if provider in _META_PROVIDERS:
        return verify_meta(provider, headers, body, **options)
    handler = _DISPATCH.get(provider)
    if handler is None:
        raise IntegrationError(f"webhook: unknown provider {provider!r}")
    return handler(headers, body, **options)
