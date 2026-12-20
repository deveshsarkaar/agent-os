"""HubSpot CRM v3 contacts and deal notes, using a private app token."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError


class _ContactFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(default=None, serialization_alias="firstname")
    last_name: str | None = Field(default=None, serialization_alias="lastname")
    phone: str | None = None
    company: str | None = None


class _CreateContact(_ContactFields):
    email: EmailStr


class _UpdateContact(_ContactFields):
    contact_id: Annotated[str, Field(pattern=r"^[1-9][0-9]*$")]
    email: EmailStr | None = None


class _DealNote(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_id: Annotated[str, Field(pattern=r"^[1-9][0-9]*$", max_length=30)]
    body: Annotated[str, Field(min_length=1, max_length=65536)]


_ACTIONS = {
    "hubspot_create_contact": (
        _CreateContact,
        "Create a HubSpot contact with a unique email.",
    ),
    "hubspot_update_contact": (
        _UpdateContact,
        "Update supplied fields on an existing HubSpot contact by CRM ID.",
    ),
    "hubspot_create_deal_note": (
        _DealNote,
        "Add a note to an existing HubSpot deal by CRM ID.",
    ),
}


class HubSpotAdapter(Adapter):
    key = "hubspot"
    department = "sales"
    auth = ("HUBSPOT_ACCESS_TOKEN",)
    base_url = "https://api.hubapi.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": name,
                "description": description,
                "input_schema": model.model_json_schema(),
            }
            for name, (model, description) in _ACTIONS.items()
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        model = _ACTIONS[action][0]
        try:
            args = model.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None

        headers = {"Authorization": f"Bearer {self.secret('HUBSPOT_ACCESS_TOKEN')}"}
        if isinstance(args, _DealNote):
            response = self.call(
                "POST",
                "/crm/v3/objects/notes",
                headers=headers,
                json={
                    "properties": {
                        "hs_timestamp": datetime.now(UTC)
                        .isoformat(timespec="milliseconds")
                        .replace("+00:00", "Z"),
                        "hs_note_body": args.body,
                    },
                    "associations": [
                        {
                            "to": {"id": int(args.deal_id)},
                            "types": [
                                {
                                    "associationCategory": "HUBSPOT_DEFINED",
                                    "associationTypeId": 214,
                                }
                            ],
                        }
                    ],
                },
            )
        else:
            properties = args.model_dump(
                by_alias=True, exclude={"contact_id"}, exclude_none=True
            )
            if not properties:
                raise IntegrationError(
                    f"{self.key}: provide at least one contact field to update"
                )
            path = "/crm/v3/objects/contacts"
            method = "POST"
            if isinstance(args, _UpdateContact):
                path = f"{path}/{args.contact_id}"
                method = "PATCH"
            response = self.call(
                method, path, headers=headers, json={"properties": properties}
            )

        raw = self.json(response)
        record_id = raw.get("id")
        if (
            raw.get("status") == "error"
            or not isinstance(record_id, str)
            or not record_id.isascii()
            or not record_id.isdigit()
        ):
            raise IntegrationError(f"{self.key}: response did not confirm a record ID")
        return self.result(action, record_id, raw)


ADAPTER = HubSpotAdapter()
