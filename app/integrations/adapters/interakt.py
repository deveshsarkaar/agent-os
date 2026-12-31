"""Interakt WhatsApp template messages."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError

# Interakt authenticates with the API key itself in an HTTP Basic header, and
# the key is the whole credential: there is no username to pair it with.
# https://www.interakt.shop/resource-center/how-to-send-whatsapp-templates-using-apis-webhooks/
AUTH_SCHEME = "Basic"


class _TemplateMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    country_code: Annotated[
        str, Field(pattern=r"^\+[1-9][0-9]{0,3}$", description="Dialling code, e.g. +91.")
    ]
    phone_number: Annotated[
        str, Field(pattern=r"^[1-9][0-9]{5,14}$", description="Subscriber number without the code.")
    ]
    template_name: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,120}$")]
    language_code: Annotated[str, Field(pattern=r"^[a-z]{2}(?:_[A-Z]{2})?$")]
    body_values: Annotated[
        list[Annotated[str, Field(max_length=1024)]],
        Field(max_length=20, description="Values for the template's {{1}}, {{2}} ... body variables, in order."),
    ] = Field(default_factory=list)
    header_values: Annotated[
        list[Annotated[str, Field(max_length=1024)]],
        Field(max_length=5, description="Values for header variables, or the media URL for a media header."),
    ] = Field(default_factory=list)
    campaign_id: Annotated[
        str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}",
                   description="Interakt campaign id, so the send is tracked on the dashboard."),
    ] | None = None
    callback_data: Annotated[
        str, Field(min_length=1, max_length=512,
                   description="Echoed back on the message webhook."),
    ] | None = None
    idempotency_key: Annotated[
        str,
        Field(min_length=1, max_length=255, pattern=r"^[!-~]+$",
              description="Your own key for this request. The adapter sends it as Idempotency-Key, "
                          "so a retried call cannot create a second object."),
    ] | None = None


class InteraktAdapter(Adapter):
    key = "interakt"
    department = "outreach"
    auth = ("INTERAKT_API_KEY",)
    base_url = "https://api.interakt.ai"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "interakt_send_template",
                "description": (
                    "Send an approved Interakt WhatsApp template to one number. A template "
                    "message is billed per message by WhatsApp."
                ),
                "input_schema": _TemplateMessage.model_json_schema(),
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        try:
            message = _TemplateMessage.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid template message input") from None
        template: dict = {
            "name": message.template_name,
            "languageCode": message.language_code,
        }
        if message.body_values:
            template["bodyValues"] = list(message.body_values)
        if message.header_values:
            template["headerValues"] = list(message.header_values)
        payload: dict = {
            "countryCode": message.country_code,
            "phoneNumber": message.phone_number,
            "type": "Template",
            "template": template,
        }
        if message.campaign_id is not None:
            payload["campaignId"] = message.campaign_id
        if message.callback_data is not None:
            payload["callbackData"] = message.callback_data
        raw = self.json(
            self.call(
                "POST",
                "/v1/public/message/",
                json=payload,
                headers={"Authorization": f"{AUTH_SCHEME} {self.secret('INTERAKT_API_KEY')}"},
            )
        )
        reference = raw.get("id")
        if raw.get("result") is not True or not isinstance(reference, str) or not reference.strip():
            raise IntegrationError(f"{self.key}: response did not confirm the message")
        return self.result(action, reference, raw)


ADAPTER = InteraktAdapter()
