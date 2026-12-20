"""Create Razorpay Standard Payment Links without notifying customers."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError


class _PaymentLink(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount: Annotated[
        int,
        Field(strict=True, gt=0, description="Amount in the smallest currency unit."),
    ]
    currency: Annotated[
        str, Field(pattern=r"^[A-Z]{3}$", description="Three-letter ISO currency code.")
    ]
    description: Annotated[str, Field(min_length=1, max_length=2048)] | None = None
    reference_id: Annotated[str, Field(min_length=1, max_length=40)] | None = None
    expire_by: (
        Annotated[
            int, Field(strict=True, gt=0, description="Expiration time, Unix seconds.")
        ]
        | None
    ) = None


class RazorpayAdapter(Adapter):
    key = "razorpay"
    department = "sales"
    auth = ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET")
    base_url = "https://api.razorpay.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "razorpay_create_payment_link",
                "description": "Create a Razorpay Standard Payment Link without sending it to a customer.",
                "input_schema": _PaymentLink.model_json_schema(),
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        try:
            link = _PaymentLink.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid payment link input") from None
        payload = link.model_dump(exclude_none=True)
        payload.update(notify={"sms": False, "email": False}, reminder_enable=False)
        raw = self.json(
            self.call(
                "POST",
                "/v1/payment_links",
                json=payload,
                auth=(
                    self.secret("RAZORPAY_KEY_ID"),
                    self.secret("RAZORPAY_KEY_SECRET"),
                ),
            )
        )
        link_id = raw.get("id")
        url = raw.get("short_url")
        if (
            raw.get("status") != "created"
            or not isinstance(link_id, str)
            or not link_id.startswith("plink_")
            or not isinstance(url, str)
            or not url.startswith("https://")
        ):
            raise IntegrationError(
                f"{self.key}: response did not confirm a payment link"
            )
        return self.result(action, link_id, raw)


ADAPTER = RazorpayAdapter()
