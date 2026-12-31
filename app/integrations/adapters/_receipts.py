"""Delivery receipts for the WhatsApp message adapters.

A WhatsApp provider reports what happened to a message it accepted through a
status callback posted to the webhook URL the account configured. This module
turns that callback into one receipt shape, so the platform can tell a delivered
site-visit confirmation from a failed one without learning each provider's
envelope.

The envelope is WhatsApp Cloud's documented ``messages`` webhook: an
``entry[].changes[]`` item with ``field: "messages"`` carries a ``statuses``
array, and each item holds the message id, the status, the trigger timestamp and
the recipient. A failed message adds ``errors[]`` with the provider's error
code. ``biz_opaque_callback_data`` is echoed on every status for a message whose
send set it, which is how a receipt is tied back to the visit it belongs to.

Wabridge, the other WhatsApp provider here, publishes no status callback: its
send API answers with a message id only. Receipts therefore come from the Cloud
adapter, and the Wabridge section of ``docs/INTEGRATIONS.md`` says so instead of
pretending otherwise.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: States a receipt may report. ``failed`` covers both a message the provider
#: could not send and one it could not deliver.
RECEIPT_STATES = ("sent", "delivered", "read", "failed")

#: Statuses the Cloud API documents that are not a receipt for a message this
#: platform sends: ``played`` means a voice message was listened to.
IGNORED_STATES = ("played",)

_MESSAGE_ID = re.compile(r"[A-Za-z0-9._:=-]{1,256}")
_RECIPIENT = re.compile(r"[0-9]{6,20}")
_TRACKING = re.compile(r"[\x20-\x7e]{1,512}")

#: A status callback is small; anything larger is not one, and reading it would
#: only waste memory.
MAX_BODY_BYTES = 1_000_000


class ReceiptError(ValueError):
    """A status callback is malformed or names a value this module refuses."""


@dataclass(frozen=True)
class DeliveryReceipt:
    """One provider status for one sent message."""

    provider: str
    message_id: str
    state: str
    recipient: str | None
    occurred_at: int | None
    tracking_id: str | None
    error_code: int | None

    def as_dict(self) -> dict:
        return {
            "provider": self.provider,
            "message_id": self.message_id,
            "state": self.state,
            "recipient": self.recipient,
            "occurred_at": self.occurred_at,
            "tracking_id": self.tracking_id,
            "error_code": self.error_code,
        }


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def validate_tracking_id(value: object) -> str | None:
    """The reference a send echoes back on every status for that message.

    The provider copies the string into its callbacks and into its own logs, so
    it is limited to printable ASCII and the provider's 512-character maximum.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not _TRACKING.fullmatch(value):
        raise ReceiptError("tracking_id must be 1 to 512 printable characters")
    return value


def _status(provider: str, status: object) -> DeliveryReceipt | None:
    if not isinstance(status, dict):
        raise ReceiptError("payload has an invalid status object")
    state = status.get("status")
    if state in IGNORED_STATES:
        return None
    if state not in RECEIPT_STATES:
        raise ReceiptError("payload has an unknown message status")
    message_id = status.get("id")
    if not isinstance(message_id, str) or not _MESSAGE_ID.fullmatch(message_id):
        raise ReceiptError("status is missing a message id")
    recipient = status.get("recipient_id")
    if not isinstance(recipient, str) or not _RECIPIENT.fullmatch(recipient):
        # Group ids and business-scoped user ids are not phone numbers; the
        # message id still identifies the receipt.
        recipient = None
    tracking = status.get("biz_opaque_callback_data")
    tracking_id = tracking if isinstance(tracking, str) and _TRACKING.fullmatch(tracking) else None
    errors = status.get("errors")
    error_code = None
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        error_code = _int_or_none(errors[0].get("code"))
    return DeliveryReceipt(
        provider=provider,
        message_id=message_id,
        state=state,
        recipient=recipient,
        occurred_at=_int_or_none(status.get("timestamp")),
        tracking_id=tracking_id,
        error_code=error_code,
    )


def parse_whatsapp_statuses(payload: object, *, provider: str = "whatsapp_cloud"
                            ) -> list[DeliveryReceipt]:
    """Normalize a WhatsApp Cloud status callback into delivery receipts.

    A callback that carries no statuses (an inbound message, or a template
    quality update on the same subscription) yields an empty list. Anything that
    is not this envelope at all, or that names a status this module does not
    know, is refused rather than guessed at. Repeated statuses inside one
    callback are collapsed.
    """
    if not isinstance(payload, dict):
        raise ReceiptError("payload must be a JSON object")
    if payload.get("object") != "whatsapp_business_account":
        raise ReceiptError("payload is not a WhatsApp Business Account callback")
    entries = payload.get("entry")
    if not isinstance(entries, list):
        raise ReceiptError("payload has no entry array")
    receipts: list[DeliveryReceipt] = []
    seen: set[tuple[str, str, int | None]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ReceiptError("payload has an invalid entry")
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            raise ReceiptError("payload has an invalid changes array")
        for change in changes:
            if not isinstance(change, dict):
                raise ReceiptError("payload has an invalid change")
            value = change.get("value")
            if not isinstance(value, dict):
                raise ReceiptError("payload has an invalid change value")
            statuses = value.get("statuses", [])
            if not isinstance(statuses, list):
                raise ReceiptError("payload has an invalid statuses array")
            for status in statuses:
                receipt = _status(provider, status)
                if receipt is None:
                    continue
                key = (receipt.message_id, receipt.state, receipt.occurred_at)
                if key in seen:
                    continue
                seen.add(key)
                receipts.append(receipt)
    return receipts
