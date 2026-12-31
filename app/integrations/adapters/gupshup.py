"""Gupshup WhatsApp template messages."""

import json
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError

# The message payload is one urlencoded form field holding JSON, and the API key
# travels in its own `apikey` header rather than an Authorization header.
# https://docs.gupshup.io/docs/template-messages
SUBMITTED = "submitted"


class _Media(BaseModel):
    """The header media a template of type image, video or document needs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: Annotated[str, Field(pattern=r"^(image|video|document)$")]
    link: Annotated[str, Field(pattern=r"^https://")]


class _TemplateMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    destination: Annotated[
        str, Field(pattern=r"^[1-9][0-9]{7,14}$",
                   description="Recipient number in E.164 without the plus, e.g. 919876543210."),
    ]
    template_id: Annotated[
        str, Field(pattern=r"^[0-9a-fA-F-]{36}$", description="Gupshup template id (UUID).")
    ]
    params: Annotated[
        list[Annotated[str, Field(max_length=1024)]],
        Field(max_length=30, description="Template placeholders in the order they occur."),
    ] = Field(default_factory=list)
    media: _Media | None = None
    idempotency_key: Annotated[
        str,
        Field(min_length=1, max_length=255, pattern=r"^[!-~]+$",
              description="Your own key for this request. The adapter sends it as Idempotency-Key, "
                          "so a retried call cannot create a second object."),
    ] | None = None


class GupshupAdapter(Adapter):
    key = "gupshup"
    department = "outreach"
    auth = ("GUPSHUP_API_KEY", "GUPSHUP_APP_NAME", "GUPSHUP_SOURCE_NUMBER")
    base_url = "https://api.gupshup.io"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "gupshup_send_template",
                "description": (
                    "Send an approved Gupshup WhatsApp template to one number. A template "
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
        source = self.secret("GUPSHUP_SOURCE_NUMBER")
        if not re.fullmatch(r"[1-9][0-9]{7,14}", source):
            raise IntegrationError(f"{self.key}: invalid configured source number")
        app_name = self.secret("GUPSHUP_APP_NAME")
        form = {
            "channel": "whatsapp",
            "source": source,
            "destination": message.destination,
            "src.name": app_name,
            "template": json.dumps({"id": message.template_id, "params": list(message.params)}),
        }
        if message.media is not None:
            form["message"] = json.dumps(
                {"type": message.media.type, message.media.type: {"link": message.media.link}}
            )
        raw = self.json(
            self.call(
                "POST",
                "/wa/api/v1/template/msg",
                data=form,
                headers={
                    "apikey": self.secret("GUPSHUP_API_KEY"),
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        )
        reference = raw.get("messageId")
        if raw.get("status") != SUBMITTED or not isinstance(reference, str) or not reference.strip():
            raise IntegrationError(f"{self.key}: response did not confirm the message")
        return self.result(action, reference, raw)


ADAPTER = GupshupAdapter()
