"""Slack notifications: post a message to a channel and list channels.

Provider notes, from Slack's Web API documentation:

* ``chat.postMessage`` is ``POST https://slack.com/api/chat.postMessage`` with a
  bot token carrying ``chat:write``. It accepts ``channel``, ``text``,
  ``blocks``, ``thread_ts`` and ``unfurl_links``, and answers
  ``{"ok": true, "channel": ..., "ts": ...}``. Failures answer ``200`` with
  ``{"ok": false, "error": "<code>"}``, so the body decides success, not the
  status code.
* ``conversations.list`` is ``GET https://slack.com/api/conversations.list``
  with ``types``, ``limit`` and ``cursor``, needing ``channels:read``; it pages
  with ``response_metadata.next_cursor``.

The token is sent as a bearer header, never in the URL, and a provider error
code is reported only when it matches Slack's documented lowercase codes.
"""

from __future__ import annotations

import re

from .base import Adapter, AdapterResult, IntegrationError

_POST = "slack_post_message"
_LIST = "slack_list_channels"
_ERROR_CODE = re.compile(r"[a-z_]{1,64}")
_MAX_TEXT = 4000
_MAX_BLOCKS = 50


class SlackNotifyAdapter(Adapter):
    key = "slack_notify"
    department = "outreach"
    auth = ("SLACK_BOT_TOKEN",)
    base_url = "https://slack.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": _POST,
                "description": (
                    "Post one message to a Slack channel the bot has joined, "
                    "optionally in a thread and with Block Kit blocks."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "channel": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 80,
                            "description": "Channel ID (C...) or name the bot can post to.",
                        },
                        "text": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": _MAX_TEXT,
                            "description": "Fallback and notification text.",
                        },
                        "blocks": {
                            "type": "array",
                            "maxItems": _MAX_BLOCKS,
                            "items": {"type": "object"},
                            "description": "Optional Block Kit blocks.",
                        },
                        "thread_ts": {
                            "type": "string",
                            "pattern": r"^[0-9]{1,20}\.[0-9]{1,10}$",
                            "description": "Parent message ts to reply in a thread.",
                        },
                        "unfurl_links": {
                            "type": "boolean",
                            "description": "Let Slack expand links in the message.",
                        },
                    },
                    "required": ["channel", "text"],
                    "additionalProperties": False,
                },
            },
            {
                "name": _LIST,
                "description": "List the Slack channels the bot's token can see, one page at a time.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 200,
                            "description": "Channels per page.",
                        },
                        "cursor": {
                            "type": "string",
                            "minLength": 1,
                            "description": "next_cursor from a previous page.",
                        },
                    },
                    "additionalProperties": False,
                },
            },
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        token = self.secret(self.auth[0])
        headers = {"Authorization": f"Bearer {token}"}
        if action == _LIST:
            query: dict[str, object] = {"types": "public_channel", "exclude_archived": "true"}
            limit = params.get("limit")
            if limit is not None:
                if type(limit) is not int or not 1 <= limit <= 200:
                    raise IntegrationError(f"{self.key}: invalid limit")
                query["limit"] = limit
            cursor = params.get("cursor")
            if cursor is not None:
                if not isinstance(cursor, str) or not 1 <= len(cursor) <= 512:
                    raise IntegrationError(f"{self.key}: invalid cursor")
                query["cursor"] = cursor
            payload = self._ok(self.call("GET", "/api/conversations.list", headers=headers, params=query))
            channels = payload.get("channels")
            if not isinstance(channels, list):
                raise IntegrationError(f"{self.key}: invalid channels response")
            return self.result(action, self._cursor(payload), payload)
        channel = params.get("channel")
        if not isinstance(channel, str) or not channel.strip() or len(channel) > 80:
            raise IntegrationError(f"{self.key}: invalid channel")
        text = params.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT:
            raise IntegrationError(f"{self.key}: text must be 1-{_MAX_TEXT} characters")
        body: dict[str, object] = {"channel": channel.strip(), "text": text}
        blocks = params.get("blocks")
        if blocks is not None:
            if not isinstance(blocks, list) or len(blocks) > _MAX_BLOCKS:
                raise IntegrationError(f"{self.key}: invalid blocks")
            if any(not isinstance(block, dict) for block in blocks):
                raise IntegrationError(f"{self.key}: invalid blocks")
            body["blocks"] = blocks
        thread = params.get("thread_ts")
        if thread is not None:
            if not isinstance(thread, str) or not re.fullmatch(r"[0-9]{1,20}\.[0-9]{1,10}", thread):
                raise IntegrationError(f"{self.key}: invalid thread_ts")
            body["thread_ts"] = thread
        unfurl = params.get("unfurl_links")
        if unfurl is not None:
            if type(unfurl) is not bool:
                raise IntegrationError(f"{self.key}: invalid unfurl_links")
            body["unfurl_links"] = unfurl
        payload = self._ok(
            self.call("POST", "/api/chat.postMessage", headers=headers, json=body)
        )
        stamp = payload.get("ts")
        if not isinstance(stamp, str) or not stamp:
            raise IntegrationError(f"{self.key}: response missing message ts")
        return self.result(action, stamp, payload)

    def _ok(self, response) -> dict:
        """Read a Slack Web API body and turn ``ok: false`` into an error."""
        payload = self.json(response)
        if payload.get("ok") is not True:
            code = payload.get("error")
            reason = code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else "unknown error"
            raise IntegrationError(f"{self.key}: provider refused the call ({reason})")
        return payload

    def _cursor(self, payload: dict) -> str:
        meta = payload.get("response_metadata")
        cursor = meta.get("next_cursor") if isinstance(meta, dict) else None
        return cursor if isinstance(cursor, str) else ""


ADAPTER = SlackNotifyAdapter()
