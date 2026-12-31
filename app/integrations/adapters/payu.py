"""PayU payment links through the OneAPI, authorised with an OAuth token."""

import time
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ._observability import register_secret
from .base import Adapter, AdapterResult, IntegrationError

# Payment links live on the OneAPI host; the OAuth token comes from the accounts
# host. They are not interchangeable.
# https://docs.payu.in/reference/create-payment-link
# https://docs.payu.in/reference/generate-access-token
LINK_BASE_URL = "https://oneapi.payu.in"
TOKEN_BASE_URL = "https://accounts.payu.in"
TOKEN_SCOPE = "create_payment_links"
# A token is valid for `expires_in` seconds (7200 today). Refresh one minute
# early, and never cache one for less than a minute.
_REFRESH_MARGIN_SECONDS = 60

#: Token cache: (client id, client secret) -> (token, monotonic expiry). The
#: credentials are part of the key, so a rotated credential never reuses a token.
_TOKENS: dict[tuple[str, str], tuple[str, float]] = {}

_EMAIL = r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$"
_PHONE = r"^\+?[0-9]{8,15}$"
_TIMESTAMP = r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$"


class _Customer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    email: Annotated[str, Field(max_length=254, pattern=_EMAIL)] | None = None
    phone: Annotated[str, Field(pattern=_PHONE)] | None = None


class _Notify(BaseModel):
    """Which channels PayU may use to deliver the link itself."""

    model_config = ConfigDict(extra="forbid")

    email: bool = False
    sms: bool = False
    whatsapp: bool = False


class _PaymentLink(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount: Annotated[
        float,
        Field(gt=0, le=10_000_000,
              description="Amount in the currency's major unit, e.g. 1499.50 for INR 1499.50."),
    ]
    description: Annotated[
        str, Field(min_length=1, max_length=500, description="What the link is for.")
    ]
    invoice_number: Annotated[
        str,
        Field(pattern=r"^[A-Za-z0-9_-]{1,40}",
              description="Your own reference for this link; it identifies the link afterwards."),
    ]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "INR"
    customer: _Customer | None = None
    notify: _Notify = Field(default_factory=_Notify)
    expiry_date: Annotated[
        str, Field(pattern=_TIMESTAMP, description="Link expiry as YYYY-MM-DD HH:MM:SS.")
    ] | None = None
    idempotency_key: Annotated[
        str,
        Field(min_length=1, max_length=255, pattern=r"^[!-~]+$",
              description="Your own key for this request. The adapter sends it as Idempotency-Key, "
                          "so a retried call cannot create a second object."),
    ] | None = None


class PayuAdapter(Adapter):
    key = "payu"
    department = "sales"
    auth = ("PAYU_CLIENT_ID", "PAYU_CLIENT_SECRET", "PAYU_MERCHANT_ID")
    base_url = LINK_BASE_URL

    def tools(self) -> list[dict]:
        return [
            {
                "name": "payu_create_payment_link",
                "description": (
                    "Create a PayU payment link for a fixed amount. Delivery over email, SMS "
                    "or WhatsApp happens only when the caller asks for it."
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
        merchant_id = self.secret("PAYU_MERCHANT_ID")
        payload: dict = {
            "subAmount": amount,
            "description": link.description,
            "source": "API",
            "invoiceNumber": link.invoice_number,
            "currency": link.currency,
            "viaEmail": link.notify.email,
            "viaSms": link.notify.sms,
            "viaWhatsapp": link.notify.whatsapp,
        }
        if link.customer is not None:
            payload["customer"] = link.customer.model_dump(exclude_none=True)
        if link.expiry_date is not None:
            payload["expiryDate"] = link.expiry_date
        raw = self.json(
            self.call(
                "POST",
                "/payment-links",
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._access_token()}",
                    "merchantId": merchant_id,
                },
            )
        )
        result = raw.get("result")
        status = raw.get("status")
        link_url = result.get("paymentLink") if isinstance(result, dict) else None
        if (
            not isinstance(status, int)
            or isinstance(status, bool)
            or status != 0
            or not isinstance(link_url, str)
            or not link_url.startswith("https://")
        ):
            raise IntegrationError(
                f"{self.key}: response did not confirm a payment link"
            )
        return self.result(action, link.invoice_number, raw)

    def forget_cached_token(self) -> None:
        """Drop the cached token, so the next call exchanges the credentials again."""
        _TOKENS.clear()

    def _access_token(self) -> str:
        """Return a cached OAuth token, fetching one only when it is missing or stale."""
        cache_key = (self.secret("PAYU_CLIENT_ID"), self.secret("PAYU_CLIENT_SECRET"))
        cached = _TOKENS.get(cache_key)
        if cached is not None and cached[1] > time.monotonic():
            return cached[0]
        response = self.call(
            "POST",
            "/oauth/token",
            base_url=TOKEN_BASE_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_id": self.secret("PAYU_CLIENT_ID"),
                "client_secret": self.secret("PAYU_CLIENT_SECRET"),
                "grant_type": "client_credentials",
                "scope": TOKEN_SCOPE,
            },
        )
        raw = self.json(response)
        token = raw.get("access_token")
        expires_in = raw.get("expires_in")
        if not isinstance(token, str) or not token.strip():
            raise IntegrationError(f"{self.key}: token response carried no access token")
        if not isinstance(expires_in, int) or isinstance(expires_in, bool) or expires_in <= 0:
            raise IntegrationError(f"{self.key}: token response carried no expiry")
        # The token is a credential the provider issued: redact it like the
        # configured secret it was derived from.
        register_secret(token)
        _TOKENS[cache_key] = (
            token,
            time.monotonic() + max(_REFRESH_MARGIN_SECONDS, expires_in - _REFRESH_MARGIN_SECONDS),
        )
        return token


ADAPTER = PayuAdapter()
