"""Shared shape for every outbound channel.

A transport only moves a message. It never decides who to message, never writes copy, and never
retries on its own: the orchestrator owns retries so the dashboard can show them.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol


class ChannelError(RuntimeError):
    """Raised when a channel refuses a message. The message is never silently dropped.

    ``code`` is an optional machine-readable reason (e.g. ``invalid_phone``,
    ``http_401``) so callers can branch without parsing the message text.
    It defaults to None, keeping existing ``ChannelError("...")`` raises
    working unchanged.
    """

    def __init__(self, message: str, code: Optional[str] = None) -> None:
        super().__init__(message)
        self.code: Optional[str] = code


@dataclass
class OutboundMessage:
    to: str
    text: str
    subject: str = ""
    media_url: str = ""
    meta: Dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.to.strip():
            raise ChannelError("recipient is empty", code="empty_recipient")
        if not self.text.strip():
            raise ChannelError("body is empty", code="empty_body")
        if len(self.text) > 4000:
            raise ChannelError("body too long for one message", code="body_too_long")


class Transport(Protocol):
    name: str

    def configured(self) -> bool: ...
    def send(self, message: OutboundMessage) -> Dict[str, str]: ...


def get_transport(channel: str) -> Transport:
    from .email import EmailTransport
    from .telegram import TelegramTransport
    from .whatsapp import WhatsAppTransport

    table = {"telegram": TelegramTransport, "whatsapp": WhatsAppTransport,
             "email": EmailTransport}
    if channel not in table:
        raise ChannelError("unknown channel: %s" % channel, code="unknown_channel")
    return table[channel]()


def missing(*names: str) -> List[str]:
    return [n for n in names if not os.environ.get(n)]
