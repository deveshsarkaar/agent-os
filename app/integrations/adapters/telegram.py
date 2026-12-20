"""Telegram Bot API text messages."""

import re

from .base import Adapter, AdapterResult, IntegrationError


class TelegramAdapter(Adapter):
    key = "telegram"
    department = "outreach"
    auth = ("TELEGRAM_BOT_TOKEN",)
    base_url = "https://api.telegram.org"

    def tools(self) -> list[dict]:
        return [{
            "name": "telegram_send_message",
            "description": "Send one text message to a chat the Telegram bot can access.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "chat_id": {"oneOf": [{"type": "integer"}, {"type": "string", "minLength": 1}],
                                "description": "Numeric chat ID or @username."},
                    "text": {"type": "string", "minLength": 1, "maxLength": 4096},
                },
                "required": ["chat_id", "text"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        token = self.secret("TELEGRAM_BOT_TOKEN")
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise IntegrationError("telegram: invalid configured bot token")
        chat_id, text = params.get("chat_id"), params.get("text")
        if type(chat_id) is not int and (not isinstance(chat_id, str) or not chat_id.strip()):
            raise IntegrationError("telegram: a chat ID or username is required")
        if not isinstance(text, str) or not text.strip() or len(text) > 4096:
            raise IntegrationError("telegram: text must be nonempty and at most 4096 characters")
        # The shared base uses HTTPTransport directly to avoid HTTPX's
        # request-URL logging, since the provider requires the token in the path.
        raw = self.json(self.call("POST", f"/bot{token}/sendMessage", json={"chat_id": chat_id, "text": text}))
        if raw.get("ok") is not True:
            raise IntegrationError("telegram: provider refused the message")
        message = raw.get("result")
        reference = message.get("message_id") if isinstance(message, dict) else None
        if type(reference) is not int or reference < 0:
            raise IntegrationError("telegram: response lacks a message ID")
        return self.result(action, reference, raw)


ADAPTER = TelegramAdapter()
