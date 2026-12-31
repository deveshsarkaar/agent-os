"""Unified outreach send layer (M-PROD-08).

One router over the channels that already exist in this codebase, plus
honest capability reporting for the ones that do not:

* ``whatsapp`` — reuses :class:`WhatsAppTransport` (Wabridge live when its
  keys are set, Meta Cloud otherwise). Per-tenant env refs
  (``WABRIDGE_APP_KEY_TENANT_<id>`` etc.) override the deployment-level
  keys; a partially-set tenant ref set is ``needs_creds`` and never mixes
  with deployment keys. Sends require explicit ``opt_in``; a template name
  may be supplied for use outside the 24-hour customer-service window
  (free-form text is only for opted-in recipients inside that window).
* ``email`` — Gmail via the M-PROD-05 Google connector, strictly
  per-tenant refresh token, no shared fallback.
* ``telegram`` — Bot API. Per-tenant ``TELEGRAM_BOT_TOKEN_TENANT_<id>``
  overrides the deployment ``TELEGRAM_BOT_TOKEN``.
* ``instagram_dm`` — ``not_available``: Instagram messaging needs a Meta
  app with ``instagram_manage_messages`` permission (app review), an IG
  professional account and a recipient IGSID inside the 24-hour window.
  The existing Instagram adapter only publishes media; no unofficial
  automation is used.
* ``linkedin`` — ``not_available``: LinkedIn offers no official API to
  send outreach DMs for an organization (the existing adapter only
  publishes posts). No unofficial automation is used.

Every send attempt writes a tenant-scoped record into the existing
``event_outbox`` table (kind ``outreach_send``) — a new tenant table would
have to join ``app.db.RLS_TENANT_TABLES`` outside this ticket's fence.
The record holds channel, recipient, subject, a hash of the body (never
the body itself), status, attempts, provider id and a redacted error.
Missing credentials produce a ``dry_run`` record, never a fake success
and never a silent failure. The demo tenant is always dry-run.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import uuid
from email.message import EmailMessage
from typing import Any, Callable, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import EventOutbox, Tenant
from .base import ChannelError
from .google import GoogleClient, GoogleError, connection_status
from .whatsapp import WABRIDGE, WhatsAppTransport

RECORD_KIND = "outreach_send"
CHANNELS = ("whatsapp", "email", "telegram", "instagram_dm", "linkedin")
MAX_ATTEMPTS = 3
_BACKOFF_SECONDS = (0.5, 1.0)
_CAPS = {"whatsapp": 4000, "telegram": 4096, "email": 20000,
         "instagram_dm": 1000, "linkedin": 2000}
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TELEGRAM_RE = re.compile(r"^(-?\d+|@[A-Za-z0-9_]{5,})$")
_TRANSIENT_CODES = {"request_failed", "google_unavailable", "quota_exceeded"}


class OutreachError(RuntimeError):
    """Validation / availability failure with a machine-readable code."""

    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _tenant_env(tenant_id: int, base: str) -> str:
    return os.environ.get("%s_TENANT_%d" % (base, int(tenant_id)), "").strip()


def _redact(text: str) -> str:
    """Strip any configured secret value or token-looking substring."""
    out = text or ""
    for name, value in os.environ.items():
        if len(value) >= 8 and any(
                hint in name for hint in
                ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH")):
            out = out.replace(value, "[redacted]")
    out = re.sub(r"bot\d+:[A-Za-z0-9_-]+", "bot[redacted]", out)
    out = re.sub(r"Bearer\s+\S+", "Bearer [redacted]", out)
    return out[:500]


def configured_channel(tenant_id: int) -> Dict[str, Any]:
    """Channel chosen by tenant config (env ref), if any."""
    value = _tenant_env(tenant_id, "OUTREACH_CHANNEL").lower()
    if value in CHANNELS:
        return {"channel": value, "source": "tenant_config"}
    return {"channel": None, "source": None}


# ------------------------------------------------------------- capabilities

def _whatsapp_capability(tenant_id: int) -> Dict[str, Any]:
    tenant_keys = [_tenant_env(tenant_id, name) for name in
                   ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY",
                    "WABRIDGE_DEVICE_ID")]
    if any(tenant_keys):
        if all(tenant_keys):
            return {"status": "connected", "provider": "wabridge",
                    "credential_source": "tenant_ref",
                    "reason": "tenant Wabridge credentials configured"}
        return {"status": "needs_creds", "delivery_state": "not_connected",
                "provider": "wabridge",
                "credential_source": "tenant_ref",
                "reason": "tenant Wabridge credentials are incomplete"}
    if WhatsAppTransport().configured():
        provider = "wabridge" if os.environ.get("WABRIDGE_APP_KEY") \
            else "whatsapp_cloud"
        return {"status": "connected", "provider": provider,
                "credential_source": "deployment_env",
                "reason": "deployment WhatsApp credentials configured"}
    return {"status": "needs_creds", "delivery_state": "not_connected",
            "provider": "wabridge", "credential_source": None,
            "reason": "Wabridge/WhatsApp credentials are not configured"}


def _telegram_capability(tenant_id: int) -> Dict[str, Any]:
    if _tenant_env(tenant_id, "TELEGRAM_BOT_TOKEN"):
        return {"status": "connected", "provider": "telegram_bot_api",
                "credential_source": "tenant_ref",
                "reason": "tenant Telegram bot token configured"}
    if os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
        return {"status": "connected", "provider": "telegram_bot_api",
                "credential_source": "deployment_env",
                "reason": "deployment Telegram bot token configured"}
    return {"status": "needs_creds", "provider": "telegram_bot_api",
            "credential_source": None,
            "reason": "Telegram bot token is not configured"}


def _email_capability(tenant_id: int) -> Dict[str, Any]:
    status = connection_status(tenant_id)
    if status["status"] == "connected":
        return {"status": "connected", "provider": "gmail",
                "credential_source": "tenant_ref",
                "reason": "tenant Google account connected"}
    return {"status": "needs_creds", "provider": "gmail",
            "credential_source": None, "reason": status["reason"]}


def channel_status(tenant_id: int) -> Dict[str, Any]:
    """Capability status for every channel; names/reasons only, no values."""
    channels = {
        "whatsapp": _whatsapp_capability(tenant_id),
        "email": _email_capability(tenant_id),
        "telegram": _telegram_capability(tenant_id),
        "instagram_dm": {
            "status": "not_available", "provider": "instagram",
            "credential_source": None,
            "reason": "Instagram DM sending requires a Meta app with "
                      "instagram_manage_messages permission (app review), "
                      "an IG professional account and a recipient inside "
                      "the 24-hour window; not configured, and no "
                      "unofficial automation is used"},
        "linkedin": {
            "status": "not_available", "provider": "linkedin",
            "credential_source": None,
            "reason": "LinkedIn has no official API for sending outreach "
                      "DMs for an organization (Posts API publishing "
                      "only); no unofficial automation is used"},
    }
    return {"tenant_id": tenant_id,
            "configured_channel": configured_channel(tenant_id),
            "channels": channels}


# ------------------------------------------------------------------ records

def _find_record(db: Session, tenant_id: int,
                 idempotency_key: str) -> Optional[EventOutbox]:
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == RECORD_KIND).order_by(EventOutbox.id.desc())).all()
    for row in rows:
        try:
            payload = json.loads(row.payload or "{}")
        except ValueError:
            continue
        if payload.get("idempotency_key") == idempotency_key:
            return row
    return None


def _save(db: Session, tenant_id: int, payload: Dict[str, Any],
          row: Optional[EventOutbox] = None) -> EventOutbox:
    if row is None:
        row = EventOutbox(tenant_id=tenant_id, kind=RECORD_KIND,
                          payload=json.dumps(payload, ensure_ascii=False))
        db.add(row)
    else:
        row.payload = json.dumps(payload, ensure_ascii=False)
    db.commit()
    db.refresh(row)
    return row


def _delivery_state(payload: Dict[str, Any]) -> str:
    """Operator-facing honest state, derived for old records too.

    ``sent`` only when the provider accepted; ``not_connected`` when
    credentials are missing (nothing was attempted); ``dry_run`` for
    the demo tenant; ``failed`` when the provider was reached and
    refused/timed out. There is deliberately no ``queued``: the body
    is never stored (hash only), so nothing here can be auto-retried
    later -- claiming "queued" would be a fake promise. A transient
    failure is ``failed`` + ``retryable: true``; the caller re-sends.
    """
    if payload.get("delivery_state"):
        return str(payload["delivery_state"])
    status = payload.get("status")
    if status == "sent":
        return "sent"
    if payload.get("error_code") == "needs_creds":
        return "not_connected"
    return str(status or "unknown")


def _public(row: EventOutbox, duplicate: bool = False) -> Dict[str, Any]:
    payload = json.loads(row.payload or "{}")
    return {"record_id": row.id, "tenant_id": row.tenant_id,
            "channel": payload.get("channel"),
            "recipient": payload.get("recipient"),
            "subject": payload.get("subject", ""),
            "status": payload.get("status"),
            "delivery_state": _delivery_state(payload),
            "retryable": bool(payload.get("retryable", False)),
            "attempts": payload.get("attempts", 0),
            "provider_id": payload.get("provider_id"),
            "error_code": payload.get("error_code"),
            "error": payload.get("error"),
            "idempotency_key": payload.get("idempotency_key"),
            "duplicate": duplicate,
            "created_at": row.created_at.isoformat()
            if row.created_at else None}


def list_sends(db: Session, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == RECORD_KIND)
        .order_by(EventOutbox.id.desc()).limit(limit)).all()
    return [_public(row) for row in rows]


# ------------------------------------------------------------------ sending

def _validate(channel: str, recipient: str, text: str, subject: str,
              opt_in: bool) -> str:
    recipient = (recipient or "").strip()
    if not recipient:
        raise OutreachError("empty_recipient", "recipient is empty")
    if not (text or "").strip():
        raise OutreachError("empty_body", "message text is empty")
    if len(text) > _CAPS[channel]:
        raise OutreachError(
            "body_too_long",
            "%s text too long: %d > %d chars" % (channel, len(text),
                                                  _CAPS[channel]))
    if channel == "whatsapp":
        digits = re.sub(r"\D", "", recipient)
        if not 10 <= len(digits) <= 15:
            raise OutreachError(
                "invalid_phone",
                "whatsapp recipient phone must be 10-15 digits")
        if not opt_in:
            raise OutreachError(
                "opt_in_required",
                "whatsapp outreach requires recipient opt-in; use an "
                "approved template outside the 24-hour window")
        return digits
    if channel == "email":
        if not _EMAIL_RE.match(recipient):
            raise OutreachError("invalid_email",
                                "email recipient is not a valid address")
        if not (subject or "").strip():
            raise OutreachError("subject_required",
                                "email outreach needs a subject")
        if len(subject) > 200:
            raise OutreachError("subject_too_long",
                                "email subject exceeds 200 chars")
    if channel == "telegram" and not _TELEGRAM_RE.match(recipient):
        raise OutreachError(
            "invalid_chat_id",
            "telegram recipient must be a numeric chat id or @channel")
    return recipient


class OutreachRouter:
    """Send through one adapter; transport/sleep injectable for tests."""

    def __init__(self, transport: Optional[httpx.BaseTransport] = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._transport = transport
        self._sleep = sleep

    # -- adapters ------------------------------------------------------
    def _post_json(self, url: str, body: Dict[str, Any],
                   headers: Optional[Dict[str, str]] = None) -> Any:
        request = httpx.Request("POST", url, json=body, headers=headers or {})
        request.extensions["timeout"] = httpx.Timeout(20.0).as_dict()
        transport = self._transport or httpx.HTTPTransport()
        close = self._transport is None
        try:
            response = transport.handle_request(request)
            response.read()
            return response
        finally:
            if close:
                transport.close()

    def _send_whatsapp(self, tenant_id: int, recipient: str, text: str,
                       template: str) -> str:
        tenant_keys = {name: _tenant_env(tenant_id, name) for name in
                       ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY",
                        "WABRIDGE_DEVICE_ID", "WABRIDGE_TEMPLATE_ID")}
        if any(tenant_keys[name] for name in
               ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY",
                "WABRIDGE_DEVICE_ID")):
            payload = {
                "app-key": tenant_keys["WABRIDGE_APP_KEY"],
                "auth-key": tenant_keys["WABRIDGE_AUTH_KEY"],
                "destination_number": recipient,
                "template_id": tenant_keys["WABRIDGE_TEMPLATE_ID"]
                or template,
                "device_id": tenant_keys["WABRIDGE_DEVICE_ID"],
                "variables": [], "button_variable": [], "media": "",
                "message": text,
            }
            try:
                res = self._post_json(WABRIDGE, payload)
            except Exception as exc:  # noqa: BLE001
                raise ChannelError("wabridge request failed",
                                   code="request_failed") from exc
            if res.status_code >= 300:
                raise ChannelError(
                    "wabridge refused: HTTP %d" % res.status_code,
                    code="http_%d" % res.status_code)
            try:
                data = res.json() or {}
            except ValueError:
                data = {}
            if data.get("status") is False:
                raise ChannelError("wabridge refused the message",
                                   code="wabridge_refused")
            info = data.get("data") or {}
            return str(info.get("messageid", ""))
        client = None
        if self._transport is not None:
            transport = self._transport

            class _Client:
                def post(self, url, json=None, headers=None, timeout=20):
                    request = httpx.Request("POST", url, json=json,
                                            headers=headers or {})
                    response = transport.handle_request(request)
                    response.read()
                    return response

            client = _Client()
        return WhatsAppTransport(client=client).send(
            tenant_id, recipient, text, template or None)

    def _send_telegram(self, tenant_id: int, recipient: str,
                       text: str) -> str:
        token = _tenant_env(tenant_id, "TELEGRAM_BOT_TOKEN") or \
            os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        try:
            res = self._post_json(
                "https://api.telegram.org/bot%s/sendMessage" % token,
                {"chat_id": recipient, "text": text,
                 "disable_web_page_preview": True})
        except Exception as exc:  # noqa: BLE001
            raise ChannelError("telegram request failed",
                               code="request_failed") from exc
        try:
            data = res.json() or {}
        except ValueError:
            data = {}
        if res.status_code >= 300 or not data.get("ok", False):
            raise ChannelError(
                "telegram refused: HTTP %d" % res.status_code,
                code="http_%d" % res.status_code)
        return str((data.get("result") or {}).get("message_id", ""))

    def _send_email(self, tenant_id: int, recipient: str, text: str,
                    subject: str) -> str:
        mail = EmailMessage()
        mail["To"] = recipient
        mail["Subject"] = subject
        mail.set_content(text)
        raw = base64.urlsafe_b64encode(mail.as_bytes()).decode()
        client = GoogleClient(transport=self._transport,
                              sleep=self._sleep)
        access = client.access_token(tenant_id)
        sent = client.send_gmail(access, raw)
        return str(sent.get("id", ""))

    def _dispatch(self, channel: str, tenant_id: int, recipient: str,
                  text: str, subject: str, template: str) -> str:
        if channel == "whatsapp":
            return self._send_whatsapp(tenant_id, recipient, text, template)
        if channel == "telegram":
            return self._send_telegram(tenant_id, recipient, text)
        if channel == "email":
            return self._send_email(tenant_id, recipient, text, subject)
        raise OutreachError("not_available",
                            "%s sending is not available" % channel,
                            status=409)

    # -- main entry ----------------------------------------------------
    def send(self, db: Session, tenant_id: int, *, channel: str = "",
             recipient: str, text: str, subject: str = "",
             template: str = "", opt_in: bool = False,
             idempotency_key: str = "") -> Dict[str, Any]:
        channel = (channel or "").strip().lower()
        if not channel:
            channel = configured_channel(tenant_id)["channel"] or ""
            if not channel:
                raise OutreachError(
                    "channel_not_configured",
                    "no channel in request and no tenant outreach "
                    "channel configured")
        if channel not in CHANNELS:
            raise OutreachError("unknown_channel",
                                "unknown channel: %s" % channel)
        recipient = _validate(channel, recipient, text, subject, opt_in)
        key = (idempotency_key or "").strip() or uuid.uuid4().hex
        if len(key) > 120:
            raise OutreachError("invalid_idempotency_key",
                                "idempotency_key exceeds 120 chars")
        body_hash = hashlib.sha256(
            ("%s|%s|%s|%s" % (channel, recipient, subject, text))
            .encode()).hexdigest()
        existing = _find_record(db, tenant_id, key)
        if existing is not None:
            payload = json.loads(existing.payload or "{}")
            if payload.get("body_hash") != body_hash:
                raise OutreachError(
                    "idempotency_conflict",
                    "idempotency_key already used for a different message",
                    status=409)
            return _public(existing, duplicate=True)

        capability = channel_status(tenant_id)["channels"][channel]
        tenant = db.get(Tenant, tenant_id)
        is_demo = tenant is not None and \
            tenant.slug == settings.demo_tenant_slug
        payload: Dict[str, Any] = {
            "idempotency_key": key, "channel": channel,
            "recipient": recipient, "subject": subject,
            "body_hash": body_hash, "body_length": len(text),
            "status": "queued", "attempts": 0, "provider_id": None,
            "error_code": None, "error": None,
        }
        if capability["status"] == "not_available":
            payload.update(status="not_available",
                           delivery_state="not_available", retryable=False,
                           error_code="not_available",
                           error=capability["reason"])
            row = _save(db, tenant_id, payload)
            result = _public(row)
            result["http_status"] = 409
            return result
        if capability["status"] == "needs_creds" or is_demo:
            payload.update(
                status="dry_run",
                delivery_state="dry_run" if is_demo else "not_connected",
                retryable=False,
                error_code="demo_tenant" if is_demo else "needs_creds",
                error="demo tenant sends are dry-run only" if is_demo
                else capability["reason"])
            return _public(_save(db, tenant_id, payload))

        row = _save(db, tenant_id, payload)
        last_error: Optional[Exception] = None
        attempts = 0
        # Gmail's client already retries internally; other channels retry
        # here, bounded, on transient failures only.
        max_attempts = 1 if channel == "email" else MAX_ATTEMPTS
        for attempt in range(max_attempts):
            attempts += 1
            try:
                provider_id = self._dispatch(
                    channel, tenant_id, recipient, text, subject, template)
                payload.update(status="sent", delivery_state="sent",
                               retryable=False, attempts=attempts,
                               provider_id=provider_id or None,
                               error_code=None, error=None)
                return _public(_save(db, tenant_id, payload, row))
            except (ChannelError, GoogleError) as exc:
                last_error = exc
                code = getattr(exc, "code", None) or "send_failed"
                transient = code in _TRANSIENT_CODES or \
                    code in ("http_429",) or \
                    (code.startswith("http_5"))
                if transient and attempt + 1 < max_attempts:
                    self._sleep(_BACKOFF_SECONDS[attempt])
                    continue
                break
            except Exception as exc:  # noqa: BLE001 - never silent
                last_error = exc
                break
        code = getattr(last_error, "code", None) or "send_failed"
        # WhatsApp/provider down: honest "failed", never fake "sent"
        # and never "queued" (body is not stored, so no auto-retry
        # exists). Transient codes are retryable by the caller.
        retryable = code in _TRANSIENT_CODES or code == "http_429" \
            or code.startswith("http_5")
        payload.update(status="failed", delivery_state="failed",
                       retryable=retryable, attempts=attempts,
                       error_code=code,
                       error=_redact(str(last_error)))
        result = _public(_save(db, tenant_id, payload, row))
        result["http_status"] = 502
        return result
