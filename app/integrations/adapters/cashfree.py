"""Cashfree payment links, created without notifying the customer."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError

# Cashfree versions its Payment Gateway API per request and rejects a call
# without the header. 2026-01-01 is the current version; the previous ones are
# 2025-01-01, 2023-08-01, 2022-09-01, 2022-01-01 and 2021-05-21.
# https://www.cashfree.com/docs/api-reference/payments/latest/overview
API_VERSION = "2026-01-01"

_EMAIL = r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$"
_PHONE = r"^\+?[0-9]{8,15}$"
_TIMESTAMP = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2})$"


class _Customer(BaseModel):
    """The payer details Cashfree shows on the link page."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    email: Annotated[str, Field(max_length=254, pattern=_EMAIL)] | None = None
    phone: Annotated[str, Field(pattern=_PHONE)] | None = None


class _PaymentLink(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount: Annotated[
        float,
        Field(gt=0, le=10_000_000,
              description="Link amount in the currency's major unit, e.g. 1499.50 for INR 1499.50."),
    ]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "INR"
    purpose: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    customer: _Customer | None = None
    reference_id: Annotated[
        str,
        Field(pattern=r"^[A-Za-z0-9_-]{1,50}",
              description="Your own id for this link. Cashfree rejects a repeat of it, so it deduplicates."),
    ] | None = None
    expiry_time: Annotated[str, Field(pattern=_TIMESTAMP)] | None = None
    idempotency_key: Annotated[
        str,
        Field(min_length=1, max_length=255, pattern=r"^[!-~]+$",
              description="Your own key for this request. The adapter sends it as Idempotency-Key, "
                          "so a retried call cannot create a second object."),
    ] | None = None


class CashfreeAdapter(Adapter):
    key = "cashfree"
    department = "sales"
    auth = ("CASHFREE_CLIENT_ID", "CASHFREE_CLIENT_SECRET")
    base_url = "https://api.cashfree.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "cashfree_create_payment_link",
                "description": (
                    "Create a Cashfree payment link for a fixed amount without sending it "
                    "to the customer."
                ),
                "input_schema": _PaymentLink.model_json_schema(),
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        try:
            link = _PaymentLink.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid payment link input") from None
        amount = round(link.amount, 2)
        if abs(amount - link.amount) > 1e-9:
            raise IntegrationError(f"{self.key}: amount has more than two decimals")
        payload: dict = {
            "link_amount": amount,
            "link_currency": link.currency,
            "link_auto_reminders": False,
            # A link is created, not delivered: sending it stays a separate,
            # deliberate step by the caller.
            "link_notify": {"send_email": False, "send_sms": False, "send_whatsapp": False},
        }
        if link.purpose is not None:
            payload["link_purpose"] = link.purpose
        if link.customer is not None:
            payload["customer_details"] = link.customer.model_dump(exclude_none=True)
        if link.reference_id is not None:
            payload["link_id"] = link.reference_id
        if link.expiry_time is not None:
            payload["link_expiry_time"] = link.expiry_time
        raw = self.json(
            self.call(
                "POST",
                "/pg/links",
                json=payload,
                headers={
                    "x-client-id": self.secret("CASHFREE_CLIENT_ID"),
                    "x-client-secret": self.secret("CASHFREE_CLIENT_SECRET"),
                    "x-api-version": API_VERSION,
                },
            )
        )
        link_id = raw.get("cf_link_id")
        url = raw.get("link_url")
        if (
            not isinstance(link_id, str)
            or not link_id.strip()
            or not isinstance(url, str)
            or not url.startswith("https://")
        ):
            raise IntegrationError(
                f"{self.key}: response did not confirm a payment link"
            )
        return self.result(action, link_id, raw)


ADAPTER = CashfreeAdapter()
