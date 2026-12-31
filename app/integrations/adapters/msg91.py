"""MSG91 transactional SMS through the v5 flow API.

Every message is sent from a DLT-approved template, which is what Indian SMS
compliance requires, so the tool takes a template ID plus the template's
variables rather than free text.
"""

import re
from typing import Annotated, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError

_TEMPLATE_ID = r"^[A-Za-z0-9_-]{6,64}$"
_MOBILE = r"^[1-9][0-9]{7,14}$"
_VARIABLE = r"^[A-Za-z][A-Za-z0-9_]{0,31}$"


class _Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    mobile: Annotated[
        str, Field(pattern=_MOBILE, description="Mobile number with country code, digits only.")
    ]
    variables: dict[
        Annotated[str, Field(pattern=_VARIABLE)], Annotated[str, Field(max_length=500)]
    ] = Field(
        default_factory=dict,
        description="Template variables such as {\"VAR1\": \"Devesh\"}; keys are the template's names.",
    )


class _FlowSms(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    template_id: Annotated[str, Field(pattern=_TEMPLATE_ID)]
    recipients: Annotated[list[_Recipient], Field(min_length=1, max_length=100)]


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "msg91_send_flow_sms": (
        _FlowSms,
        "Send one DLT-approved SMS template to up to 100 recipients.",
        "_send_flow_sms",
    ),
}


class MSG91Adapter(Adapter):
    key = "msg91"
    department = "outreach"
    auth = ("MSG91_AUTH_KEY",)
    base_url = "https://control.msg91.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": name,
                "description": description,
                "input_schema": model.model_json_schema(),
            }
            for name, (model, description, _handler) in _ACTIONS.items()
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        model, _description, handler_name = _ACTIONS[action]
        try:
            args = model.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None
        handler: Callable[[str, BaseModel], AdapterResult] = getattr(self, handler_name)
        return handler(action, args)

    def _send_flow_sms(self, action: str, args: _FlowSms) -> AdapterResult:
        recipients = []
        for recipient in args.recipients:
            entry = {"mobiles": recipient.mobile}
            entry.update(recipient.variables)
            recipients.append(entry)
        raw = self.json(self.call(
            "POST",
            "/api/v5/flow",
            headers={
                "authkey": self.secret("MSG91_AUTH_KEY"),
                "accept": "application/json",
            },
            json={
                "template_id": args.template_id,
                "short_url": "0",
                "recipients": recipients,
            },
        ))
        if raw.get("type") != "success":
            raise IntegrationError(f"{self.key}: provider refused the SMS")
        reference = raw.get("message")
        if not isinstance(reference, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reference):
            raise IntegrationError(f"{self.key}: response did not confirm a request ID")
        return self.result(action, reference, raw)


ADAPTER = MSG91Adapter()
