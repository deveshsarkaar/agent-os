"""MSG91 transactional SMS through the v5 flow API.

Every message is sent from a DLT-approved template, which is what Indian SMS
compliance requires, so the tool takes a template ID plus the template's
variables rather than free text. ``msg91_add_dlt_template`` registers that
template with the DLT template ID and sender ID the carrier checks, so a new
flow can be created without leaving the platform.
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
    sender: Annotated[
        str | None,
        Field(pattern=r"^[A-Za-z0-9]{6}$",
              description="DLT sender ID (header) to send from, when the flow leaves it open."),
    ] = None


class _DltTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    template: Annotated[
        str, Field(min_length=1, max_length=1000,
                   description="The SMS body exactly as registered on the DLT portal.")
    ]
    sender_id: Annotated[
        str, Field(pattern=r"^[A-Za-z0-9]{6}$",
                   description="The 6-character DLT sender ID (header).")
    ]
    template_name: Annotated[str, Field(pattern=r"^[A-Za-z0-9 _-]{1,64}$")]
    dlt_template_id: Annotated[
        str, Field(pattern=r"^[0-9A-Za-z_-]{6,64}$",
                   description="The template ID issued by the DLT portal.")
    ]
    sms_type: Annotated[str, Field(pattern=r"^(NORMAL|UNICODE)$")] = "NORMAL"


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "msg91_send_flow_sms": (
        _FlowSms,
        "Send one DLT-approved SMS template to up to 100 recipients.",
        "_send_flow_sms",
    ),
    "msg91_add_dlt_template": (
        _DltTemplate,
        "Register an SMS template on MSG91 with its DLT template ID and sender ID.",
        "_add_dlt_template",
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
        payload: dict = {
            "template_id": args.template_id,
            "short_url": "0",
            "recipients": recipients,
        }
        if args.sender is not None:
            # The carrier rejects an Indian send whose header does not match the
            # DLT-registered sender, so an explicit sender is passed through.
            payload["sender"] = args.sender
        raw = self.json(self.call(
            "POST",
            "/api/v5/flow",
            headers={
                "authkey": self.secret("MSG91_AUTH_KEY"),
                "accept": "application/json",
            },
            json=payload,
        ))
        if raw.get("type") != "success":
            raise IntegrationError(f"{self.key}: provider refused the SMS")
        reference = raw.get("message")
        if not isinstance(reference, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reference):
            raise IntegrationError(f"{self.key}: response did not confirm a request ID")
        return self.result(action, reference, raw)

    def _add_dlt_template(self, action: str, args: _DltTemplate) -> AdapterResult:
        raw = self.json(self.call(
            "POST",
            "/api/v5/sms/addTemplate",
            headers={
                "authkey": self.secret("MSG91_AUTH_KEY"),
                "accept": "application/json",
            },
            # MSG91 documents this endpoint as multipart/form-data; HTTPX sets
            # the boundary, so the fields are sent as named parts.
            files={
                "template": (None, args.template),
                "sender_id": (None, args.sender_id),
                "template_name": (None, args.template_name),
                "dlt_template_id": (None, args.dlt_template_id),
                "smsType": (None, args.sms_type),
            },
        ))
        data = raw.get("data")
        reference = data.get("template_id") if isinstance(data, dict) else raw.get("template_id")
        if not isinstance(reference, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reference):
            raise IntegrationError(f"{self.key}: response did not confirm a template ID")
        return self.result(action, reference, raw)


ADAPTER = MSG91Adapter()
