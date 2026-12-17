"""Telegram Bot API. Text, or text with one media link."""
from __future__ import annotations

from typing import Dict

from .base import ChannelError, OutboundMessage, missing

API = "https://api.telegram.org"


class TelegramTransport:
    name = "telegram"

    def configured(self) -> bool:
        return not missing("TELEGRAM_BOT_TOKEN")

    def send(self, message: OutboundMessage) -> Dict[str, str]:
        message.validate()
        if not self.configured():
            raise ChannelError("telegram is not configured")
        import httpx

        token = __import__("os").environ["TELEGRAM_BOT_TOKEN"]
        method = "sendPhoto" if message.media_url else "sendMessage"
        body = {"chat_id": message.to, "caption": message.text} if message.media_url else \
               {"chat_id": message.to, "text": message.text, "disable_web_page_preview": True}
        if message.media_url:
            body["photo"] = message.media_url
        res = httpx.post("%s/bot%s/%s" % (API, token, method), json=body, timeout=20)
        data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
        if res.status_code >= 300 or not data.get("ok", False):
            raise ChannelError("telegram refused: %s" % (data.get("description") or res.status_code))
        return {"channel": "telegram", "id": str((data.get("result") or {}).get("message_id", ""))}
