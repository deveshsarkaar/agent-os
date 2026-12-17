"""WhatsApp Cloud API. Template or free-form text, one media link."""
from __future__ import annotations

import os
from typing import Dict

from .base import ChannelError, OutboundMessage, missing

GRAPH = "https://graph.facebook.com/v21.0"


class WhatsAppTransport:
    name = "whatsapp"

    def configured(self) -> bool:
        return not missing("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID")

    def send(self, message: OutboundMessage) -> Dict[str, str]:
        message.validate()
        if not self.configured():
            raise ChannelError("whatsapp is not configured")
        import httpx

        url = "%s/%s/messages" % (GRAPH, os.environ["WHATSAPP_PHONE_ID"])
        if message.media_url:
            body = {"messaging_product": "whatsapp", "to": message.to, "type": "image",
                    "image": {"link": message.media_url, "caption": message.text}}
        else:
            body = {"messaging_product": "whatsapp", "to": message.to,
                    "type": "text", "text": {"body": message.text}}
        res = httpx.post(url, json=body, timeout=20,
                         headers={"Authorization": "Bearer %s" % os.environ["WHATSAPP_TOKEN"]})
        data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
        if res.status_code >= 300:
            detail = (data.get("error") or {}).get("message") or res.status_code
            raise ChannelError("whatsapp refused: %s" % detail)
        ids = data.get("messages") or [{}]
        return {"channel": "whatsapp", "id": str(ids[0].get("id", ""))}
