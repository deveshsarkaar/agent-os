"""Plain SMTP email. Deliberately boring: one recipient, one body, no tracking pixels."""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Dict

from .base import ChannelError, OutboundMessage, missing


class EmailTransport:
    name = "email"

    def configured(self) -> bool:
        return not missing("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM")

    def send(self, message: OutboundMessage) -> Dict[str, str]:
        message.validate()
        if not message.subject.strip():
            raise ChannelError("email needs a subject")
        if not self.configured():
            raise ChannelError("email is not configured")
        mail = EmailMessage()
        mail["From"] = os.environ["SMTP_FROM"]
        mail["To"] = message.to
        mail["Subject"] = message.subject
        mail.set_content(message.text)
        host = os.environ["SMTP_HOST"]
        port = int(os.environ.get("SMTP_PORT", "587"))
        try:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.starttls()
                server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                server.send_message(mail)
        except Exception as exc:  # noqa: BLE001
            raise ChannelError("smtp refused: %s" % exc) from exc
        return {"channel": "email", "id": mail.get("Message-ID", "")}
