"""WhatsApp Cloud API transport for text or an image with a caption.

An optional ``meta["idempotency_key"]`` deduplicates acknowledged sends while
cached in this process, including across transport instances. Concurrent duplicates share one attempt.
Keyed sends must also carry ``meta["tenant_id"]`` from trusted, resolved tenant
context; neither value is sent to Meta. Use a distinct key for each intended
send. Without a key, each call sends independently.

The receipt cache is bounded and not durable. A restart, eviction, or a failure
before a receipt is recorded (such as a read timeout after Meta accepted the
request) can lead to another send on a later attempt. An ID acknowledges Meta
accepted the request; it does not confirm delivery. The connector never retries
or decides whether a message is approved for sending.
"""
from __future__ import annotations

import json
import os
from collections import OrderedDict
from concurrent.futures import Future
from hashlib import sha256
from threading import Lock
from typing import Dict

import httpx

from .base import ChannelError, OutboundMessage, missing

GRAPH = "https://graph.facebook.com/v21.0"
_RECEIPT_LIMIT = 1024
_receipts: OrderedDict[bytes, tuple[bytes, str]] = OrderedDict()
_in_flight: dict[bytes, tuple[bytes, Future[str]]] = {}
_receipt_lock = Lock()


def _digest(value: object) -> bytes:
    return sha256(json.dumps(value, sort_keys=True).encode()).digest()


class WhatsAppTransport:
    name = "whatsapp"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._post = client.post if client is not None else httpx.post

    def configured(self) -> bool:
        return not missing("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID")

    def send(self, message: OutboundMessage) -> Dict[str, str]:
        message.validate()
        phone_id = os.environ.get("WHATSAPP_PHONE_ID")
        token = os.environ.get("WHATSAPP_TOKEN")
        if not phone_id or not token:
            raise ChannelError("whatsapp is not configured")

        body = {"messaging_product": "whatsapp", "to": message.to}
        if message.media_url:
            body.update(type="image", image={"link": message.media_url, "caption": message.text})
        else:
            body.update(type="text", text={"body": message.text})

        send_key = message.meta.get("idempotency_key")
        if send_key is None:
            message_id = self._send(phone_id, token, body)
        else:
            if not isinstance(send_key, str) or not send_key.strip():
                raise ChannelError("whatsapp idempotency key must be a non-empty string")
            tenant = message.meta.get("tenant_id")
            if not isinstance(tenant, str) or not tenant.strip():
                raise ChannelError("whatsapp idempotency requires a tenant")
            key = _digest((phone_id, tenant, send_key))
            message_id = self._send_once(key, phone_id, token, body)
        return {"channel": self.name, "id": message_id}

    def _send_once(self, key: bytes, phone_id: str, token: str, body: dict) -> str:
        fingerprint = _digest(body)
        with _receipt_lock:
            if key in _receipts:
                saved_fingerprint, message_id = _receipts[key]
                if saved_fingerprint != fingerprint:
                    raise ChannelError("whatsapp idempotency key reused for a different message")
                _receipts.move_to_end(key)
                return message_id
            pending = _in_flight.get(key)
            if pending is None:
                receipt = Future()
                _in_flight[key] = (fingerprint, receipt)
            else:
                pending_fingerprint, receipt = pending
                if pending_fingerprint != fingerprint:
                    raise ChannelError("whatsapp idempotency key reused for a different message")

        if pending is not None:
            return receipt.result()

        try:
            message_id = self._send(phone_id, token, body)
            with _receipt_lock:
                _receipts[key] = (fingerprint, message_id)
                if len(_receipts) > _RECEIPT_LIMIT:
                    _receipts.popitem(last=False)
            receipt.set_result(message_id)
            return message_id
        except BaseException as exc:
            receipt.set_exception(exc)
            raise
        finally:
            with _receipt_lock:
                del _in_flight[key]

    def _send(self, phone_id: str, token: str, body: dict) -> str:
        try:
            response = self._post(
                f"{GRAPH}/{phone_id}/messages",
                json=body,
                timeout=20,
                follow_redirects=False,
                headers={"Authorization": f"Bearer {token}"},
            )
        except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
            raise ChannelError("whatsapp request failed") from None

        if not response.is_success:
            raise ChannelError(f"whatsapp refused: HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError:
            raise ChannelError("whatsapp returned invalid JSON") from None
        if isinstance(data, dict) and "error" in data:
            raise ChannelError("whatsapp returned a provider error")
        messages = data.get("messages") if isinstance(data, dict) else None
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            message_id = messages[0].get("id")
            if isinstance(message_id, str) and message_id.strip():
                return message_id
        raise ChannelError("whatsapp response did not contain a message ID")
