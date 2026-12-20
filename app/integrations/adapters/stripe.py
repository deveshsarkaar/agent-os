"""Create Stripe Payment Links for pre-existing Stripe Prices."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError


class _LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    price_id: Annotated[
        str,
        Field(
            pattern=r"^price_[A-Za-z0-9]+$", description="An existing Stripe Price ID."
        ),
    ]
    quantity: Annotated[int, Field(strict=True, gt=0)]


class _PaymentLink(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    line_items: Annotated[list[_LineItem], Field(min_length=1, max_length=20)]
    idempotency_key: (
        Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[!-~]+$")] | None
    ) = None


class StripeAdapter(Adapter):
    key = "stripe"
    department = "sales"
    auth = ("STRIPE_SECRET_KEY",)
    base_url = "https://api.stripe.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "stripe_create_payment_link",
                "description": "Create a Stripe Payment Link from existing Prices without sending it to a customer.",
                "input_schema": _PaymentLink.model_json_schema(),
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        try:
            link = _PaymentLink.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid payment link input") from None
        headers = {"Authorization": f"Bearer {self.secret('STRIPE_SECRET_KEY')}"}
        if link.idempotency_key is not None:
            headers["Idempotency-Key"] = link.idempotency_key
        data = {}
        for index, item in enumerate(link.line_items):
            data[f"line_items[{index}][price]"] = item.price_id
            data[f"line_items[{index}][quantity]"] = str(item.quantity)
        raw = self.json(
            self.call("POST", "/v1/payment_links", headers=headers, data=data)
        )
        link_id = raw.get("id")
        url = raw.get("url")
        if (
            raw.get("object") != "payment_link"
            or not isinstance(link_id, str)
            or not link_id.startswith("plink_")
            or not isinstance(url, str)
            or not url.startswith("https://")
        ):
            raise IntegrationError(
                f"{self.key}: response did not confirm a payment link"
            )
        return self.result(action, link_id, raw)


ADAPTER = StripeAdapter()
