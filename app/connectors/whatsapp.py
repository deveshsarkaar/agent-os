"""WhatsApp Cloud API. Template or free-form text, one media link."""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Dict, Optional, Union

from .base import ChannelError, OutboundMessage, missing

GRAPH = "https://graph.facebook.com/v21.0"
MAX_TEXT = 4000


def message_id(tenant_id: Any, to: str, text: str) -> str:
    """Idempotent id: same tenant+recipient+text always maps to the same id."""
    digest = hashlib.sha256(("%s+%s+%s" % (tenant_id, to, text)).encode()).hexdigest()
    return "wa_" + digest


def _validate_phone(to: str) -> str:
    digits = re.sub(r"\D", "", to or "")
    if not 10 <= len(digits) <= 15:
        raise ChannelError("whatsapp recipient phone must be 10-15 digits")
    return digits


class WhatsAppTransport:
    name = "whatsapp"

    def __init__(self, client: Any = None) -> None:
        # client is injectable for tests: post(url, json=, headers=, timeout=) -> response
        self.client = client

    def configured(self) -> bool:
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

    def _send_tenant(self, tenant_id: Any, to: str, text: str,
                     template: Optional[str] = None) -> str:
        digits = _validate_phone(to)
        if len(text) > MAX_TEXT:
            raise ChannelError("whatsapp text too long: %d > %d chars" % (len(text), MAX_TEXT))
        if not text.strip() and not template:
            raise ChannelError("whatsapp text is empty")
        if not self.configured():
            raise ChannelError("whatsapp is not configured")
        if template:
            body: Dict[str, Any] = {"messaging_product": "whatsapp", "to": digits,
                                    "type": "template",
                                    "template": {"name": template, "language": {"code": "en"}}}
        else:
            body = {"messaging_product": "whatsapp", "to": digits,
                    "type": "text", "text": {"body": text}}
        url = "%s/%s/messages" % (GRAPH, os.environ["WHATSAPP_PHONE_ID"])
        try:
            res = self._post(url, body)
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError("whatsapp request failed: %s" % exc) from exc
        if res.status_code >= 300:
            data = {}
            try:
                data = res.json()
            except Exception:
                pass
            detail = (data.get("error") or {}).get("message") or ""
            raise ChannelError("whatsapp refused: HTTP %d %s" % (res.status_code, detail))
        return message_id(tenant_id, digits, text)

    def _send_message(self, message: OutboundMessage) -> Dict[str, str]:
        message.validate()
        _validate_phone(message.to)
        if not self.configured():
            raise ChannelError("whatsapp is not configured")
        url = "%s/%s/messages" % (GRAPH, os.environ["WHATSAPP_PHONE_ID"])
        if message.media_url:
            body = {"messaging_product": "whatsapp", "to": message.to, "type": "image",
                    "image": {"link": message.media_url, "caption": message.text}}
        else:
            body = {"messaging_product": "whatsapp", "to": message.to,
                    "type": "text", "text": {"body": message.text}}
        res = self._post(url, body)
        data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
        if res.status_code >= 300:
            detail = (data.get("error") or {}).get("message") or res.status_code
            raise ChannelError("whatsapp refused: HTTP %s %s" % (res.status_code, detail))
        ids = data.get("messages") or [{}]
        return {"channel": "whatsapp", "id": str(ids[0].get("id", ""))}
