"""WhatsApp Cloud API. Template or free-form text, one media link."""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Dict, Optional, Union

from .base import ChannelError, OutboundMessage, missing

GRAPH = "https://graph.facebook.com/v21.0"
WABRIDGE = "https://web.wabridge.com/api/createmessage"
MAX_TEXT = 4000


def _wabridge_on() -> bool:
    """True when the WA Bridge (wabridge.com) keys are set; it replaces Meta Cloud."""
    return all(os.environ.get(k) for k in ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY", "WABRIDGE_DEVICE_ID"))


def message_id(tenant_id: Any, to: str, text: str) -> str:
    """Idempotent id: same tenant+recipient+text always maps to the same id."""
    digest = hashlib.sha256(("%s+%s+%s" % (tenant_id, to, text)).encode()).hexdigest()
    return "wa_" + digest


def _validate_phone(to: str) -> str:
    digits = re.sub(r"\D", "", to or "")
    if not 10 <= len(digits) <= 15:
        raise ChannelError("whatsapp recipient phone must be 10-15 digits",
                           code="invalid_phone")
    return digits


def _validate_text(text: str, template: Optional[str] = None) -> None:
    if len(text) > MAX_TEXT:
        raise ChannelError("whatsapp text too long: %d > %d chars" % (len(text), MAX_TEXT),
                           code="whatsapp_too_long")
    if not text.strip() and not template:
        raise ChannelError("whatsapp text is empty", code="empty_text")


class WhatsAppTransport:
    name = "whatsapp"

    def __init__(self, client: Any = None) -> None:
        # client is injectable for tests: post(url, json=, headers=, timeout=) -> response
        self.client = client

    def configured(self) -> bool:
        if _wabridge_on():
            return True
        return not missing("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID")

    def _post(self, url: str, body: Dict[str, Any]) -> Any:
        headers = {"Authorization": "Bearer %s" % os.environ["WHATSAPP_TOKEN"]}
        if self.client is not None:
            return self.client.post(url, json=body, headers=headers, timeout=20)
        import httpx

        return httpx.post(url, json=body, timeout=20, headers=headers)

    def send(self, message: Union[OutboundMessage, Any], to: Optional[str] = None,
             text: Optional[str] = None, template: Optional[str] = None) -> Any:
        """send(OutboundMessage) -> dict (existing pattern), or
        send(tenant_id, to, text, template=None) -> idempotent message_id str."""
        if isinstance(message, OutboundMessage):
            return self._send_message(message)
        return self._send_tenant(message, to or "", text or "", template)

    def _request(self, body: Dict[str, Any]) -> Any:
        """POST one message body; every failure is a ChannelError with a code.

        Shared by both send paths so not_configured / request_failed /
        http_<status> behave identically whichever entry point is used.
        """
        if not self.configured():
            raise ChannelError("whatsapp is not configured", code="not_configured")
        if _wabridge_on():
            return self._request_wabridge(body)
        url = "%s/%s/messages" % (GRAPH, os.environ["WHATSAPP_PHONE_ID"])
        try:
            res = self._post(url, body)
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError("whatsapp request failed: %s" % exc,
                               code="request_failed") from exc
        if res.status_code >= 300:
            data = {}
            try:
                data = res.json() or {}
            except Exception:
                pass
            detail = (data.get("error") or {}).get("message") or ""
            raise ChannelError("whatsapp refused: HTTP %d %s" % (res.status_code, detail),
                               code="http_%d" % res.status_code)
        return res

    def _post_wabridge(self, body: Dict[str, Any]) -> Any:
        if self.client is not None:
            return self.client.post(WABRIDGE, json=body, timeout=20)
        import httpx

        return httpx.post(WABRIDGE, json=body, timeout=20)

    def _request_wabridge(self, body: Dict[str, Any]) -> Any:
        """Translate one Cloud-style body into a WA Bridge /api/createmessage call."""
        kind = body.get("type")
        text = ""
        media = ""
        template_id = os.environ.get("WABRIDGE_TEMPLATE_ID", "") or "1433592652065321"  # account's approved template "reminder"
        if kind == "text":
            text = (body.get("text") or {}).get("body", "")
        elif kind == "template":
            template_id = template_id or (body.get("template") or {}).get("name", "")
        elif kind == "image":
            image = body.get("image") or {}
            media = image.get("link", "")
            text = image.get("caption", "")
        payload = {
            "app-key": os.environ["WABRIDGE_APP_KEY"],
            "auth-key": os.environ["WABRIDGE_AUTH_KEY"],
            "destination_number": body.get("to", ""),
            "template_id": template_id,
            "device_id": os.environ["WABRIDGE_DEVICE_ID"],
            "variables": [],
            "button_variable": [],
            "media": media,
            "message": text,
        }
        try:
            res = self._post_wabridge(payload)
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError("wabridge request failed: %s" % exc,
                               code="request_failed") from exc
        if res.status_code >= 300:
            raise ChannelError("wabridge refused: HTTP %d" % res.status_code,
                               code="http_%d" % res.status_code)
        try:
            data = res.json() or {}
        except Exception:
            data = {}
        if data.get("status") is False:
            raise ChannelError("wabridge refused: %s" % (data.get("message") or data.get("error") or ""),
                               code="wabridge_refused")
        return res

    def _send_tenant(self, tenant_id: Any, to: str, text: str,
                     template: Optional[str] = None) -> str:
        digits = _validate_phone(to)
        _validate_text(text, template)
        if template:
            body: Dict[str, Any] = {"messaging_product": "whatsapp", "to": digits,
                                    "type": "template",
                                    "template": {"name": template, "language": {"code": "en"}}}
        else:
            body = {"messaging_product": "whatsapp", "to": digits,
                    "type": "text", "text": {"body": text}}
        self._request(body)
        return message_id(tenant_id, digits, text)

    def _send_message(self, message: OutboundMessage) -> Dict[str, str]:
        # Same phone/cap/empty rules (and codes) as the tenant path, checked
        # first so validate()'s generic codes never leak through WhatsApp.
        digits = _validate_phone(message.to)
        _validate_text(message.text)
        message.validate()
        if message.media_url:
            body = {"messaging_product": "whatsapp", "to": digits, "type": "image",
                    "image": {"link": message.media_url, "caption": message.text}}
        else:
            body = {"messaging_product": "whatsapp", "to": digits,
                    "type": "text", "text": {"body": message.text}}
        res = self._request(body)
        headers = getattr(res, "headers", None) or {}
        data = {}
        if headers.get("content-type", "").startswith("application/json"):
            try:
                data = res.json() or {}
            except Exception:
                data = {}
        if _wabridge_on():
            info = data.get("data") or {}
            return {"channel": "whatsapp", "id": str(info.get("messageid", ""))}
        ids = data.get("messages") or [{}]
        return {"channel": "whatsapp", "id": str(ids[0].get("id", ""))}
