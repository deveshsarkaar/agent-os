"""Pipedrive API v2 person and deal creation."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError


class _Person(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1)]
    email: EmailStr | None = None
    phone: Annotated[str, Field(min_length=1)] | None = None
    org_id: Annotated[int, Field(strict=True, gt=0)] | None = None


class _Deal(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )

    title: Annotated[str, Field(min_length=1)]
    person_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    org_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    stage_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    value: Annotated[float, Field(strict=True, ge=0)] | None = None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None


_ACTIONS = {
    "pipedrive_create_person": (
        _Person,
        "Create a person in Pipedrive with optional email and phone.",
    ),
    "pipedrive_create_deal": (
        _Deal,
        "Create a Pipedrive deal; specify currency when supplying a value.",
    ),
}


class PipedriveAdapter(Adapter):
    key = "pipedrive"
    department = "sales"
    auth = ("PIPEDRIVE_API_TOKEN",)
    base_url = "https://api.pipedrive.com"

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
        try:
            args = _ACTIONS[action][0].model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None
        payload = args.model_dump(exclude_none=True)
        if isinstance(args, _Person):
            path = "/api/v2/persons"
            for field, api_field in (("email", "emails"), ("phone", "phones")):
                if field in payload:
                    payload[api_field] = [
                        {"value": payload.pop(field), "primary": True}
                    ]
        else:
            path = "/api/v2/deals"
            if args.value is not None and args.currency is None:
                raise IntegrationError(
                    f"{self.key}: currency is required when supplying a deal value"
                )
        raw = self.json(
            self.call(
                "POST",
                path,
                headers={"x-api-token": self.secret("PIPEDRIVE_API_TOKEN")},
                json=payload,
            )
        )
        data = raw.get("data")
        record_id = data.get("id") if isinstance(data, dict) else None
        if (
            raw.get("success") is not True
            or type(record_id) is not int
            or record_id <= 0
        ):
            raise IntegrationError(f"{self.key}: response did not confirm a new record")
        return self.result(action, str(record_id), raw)


ADAPTER = PipedriveAdapter()
