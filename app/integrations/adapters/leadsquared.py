"""LeadSquared Sales CRM leads with account API keys (LeadManagement v2).

The access key and secret key travel in the ``x-LSQ-AccessKey`` and
``x-LSQ-SecretKey`` headers, which is the only authentication the provider
accepts for these APIs. ``LEADSQUARED_API_HOST`` optionally selects the
account's regional host and defaults to the documented API host.
"""

import os
import re
from typing import Annotated, Callable
from urllib.parse import urlsplit

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    model_validator,
)

from ._crm_writeback import StageValue, resolve_stage, stage_map, writeback_result
from .base import Adapter, AdapterResult, IntegrationError

_LEAD_ID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_PHONE = r"^[+]?[0-9][0-9 ()-]{5,24}$"
_DEFAULT_HOST = "https://api-in21.leadsquared.com"

# The lead fields this adapter sets, by LeadSquared schema name. Custom fields
# are supported by the provider but their schema names are account-specific,
# so they are deliberately not guessable here.
_FIELDS = (
    ("first_name", "FirstName", 120),
    ("last_name", "LastName", 120),
    ("email", "EmailAddress", 120),
    ("phone", "Phone", 32),
    ("company", "Company", 200),
    ("city", "mx_City", 120),
    ("source", "Source", 120),
    ("notes", "Notes", 2000),
)


class _LeadFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: Annotated[str, Field(max_length=120)] | None = None
    last_name: Annotated[str, Field(max_length=120)] | None = None
    email: EmailStr | None = None
    phone: Annotated[str, Field(pattern=_PHONE)] | None = None
    company: Annotated[str, Field(max_length=200)] | None = None
    city: Annotated[str, Field(max_length=120)] | None = None
    source: Annotated[str, Field(max_length=120)] | None = None
    notes: Annotated[str, Field(max_length=2000)] | None = None


class _LeadCreate(_LeadFields):
    @model_validator(mode="after")
    def _identify_the_lead(self) -> "_LeadCreate":
        if self.email is None and self.phone is None:
            raise ValueError("provide an email or a phone")
        return self


class _LeadUpdate(_LeadFields):
    lead_id: Annotated[str, Field(pattern=_LEAD_ID)]

    @model_validator(mode="after")
    def _at_least_one_field(self) -> "_LeadUpdate":
        supplied = self.model_dump(exclude_none=True, exclude={"lead_id"})
        if not supplied:
            raise ValueError("provide at least one lead field to update")
        return self


class _LeadLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lead_id: Annotated[str, Field(pattern=_LEAD_ID)]


class _StageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lead_id: Annotated[str, Field(pattern=_LEAD_ID)]
    stage: StageValue


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "leadsquared_create_lead": (
        _LeadCreate,
        "Create a LeadSquared lead with an email or phone and optional contact fields.",
        "_create_lead",
    ),
    "leadsquared_update_lead": (
        _LeadUpdate,
        "Update supplied fields on an existing LeadSquared lead by lead ID.",
        "_update_lead",
    ),
    "leadsquared_get_lead": (
        _LeadLookup,
        "Read one LeadSquared lead by lead ID.",
        "_get_lead",
    ),
    "leadsquared_update_lead_stage": (
        _StageUpdate,
        "Write one canonical pipeline stage back to a LeadSquared lead's Status.",
        "_update_lead_stage",
    ),
}


class LeadSquaredAdapter(Adapter):
    key = "leadsquared"
    department = "sales"
    auth = ("LEADSQUARED_ACCESS_KEY", "LEADSQUARED_SECRET_KEY")
    base_url = _DEFAULT_HOST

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

    def _host(self) -> str:
        """The account's regional HTTPS host, defaulting to the documented one."""
        host = os.getenv("LEADSQUARED_API_HOST", "").strip().lower().rstrip("/")
        if not host:
            return _DEFAULT_HOST
        parsed = urlsplit(host)
        if (
            parsed.scheme != "https"
            or parsed.path or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None
            or not (parsed.hostname or "").endswith(".leadsquared.com")
        ):
            raise IntegrationError(f"{self.key}: unsupported API host")
        return host

    def _headers(self) -> dict:
        return {
            "x-LSQ-AccessKey": self.secret("LEADSQUARED_ACCESS_KEY"),
            "x-LSQ-SecretKey": self.secret("LEADSQUARED_SECRET_KEY"),
        }

    def _attributes(self, args: BaseModel) -> list[dict]:
        supplied = args.model_dump(exclude_none=True, exclude={"lead_id"})
        return [
            {"Attribute": name, "Value": str(supplied[field])}
            for field, name, _length in _FIELDS
            if field in supplied
        ]

    def _create_lead(self, action: str, args: _LeadCreate) -> AdapterResult:
        raw = self.json(self.call(
            "POST",
            "/v2/LeadManagement.svc/Lead.Create",
            base_url=self._host(),
            headers=self._headers(),
            json=self._attributes(args),
        ))
        return self.result(action, self._lead_id(raw), raw)

    def _update_lead(self, action: str, args: _LeadUpdate) -> AdapterResult:
        raw = self.json(self.call(
            "POST",
            "/v2/LeadManagement.svc/Lead.Update",
            base_url=self._host(),
            headers=self._headers(),
            params={"leadId": args.lead_id},
            json=self._attributes(args),
        ))
        if raw.get("Status") != "Success":
            raise IntegrationError(f"{self.key}: provider did not confirm the update")
        message = raw.get("Message")
        affected = message.get("AffectedRows") if isinstance(message, dict) else None
        if type(affected) is not int or affected < 1:
            raise IntegrationError(f"{self.key}: provider did not confirm the update")
        return self.result(action, args.lead_id, raw)

    def _get_lead(self, action: str, args: _LeadLookup) -> AdapterResult:
        response = self.call(
            "GET",
            "/v2/LeadManagement.svc/Leads.GetById",
            base_url=self._host(),
            headers=self._headers(),
            params={"id": args.lead_id},
        )
        records = self._json_list(response)
        first = records[0] if records else None
        if not isinstance(first, dict):
            return self.result(action, None, {"records": []})
        lead_id = first.get("ProspectID")
        if not isinstance(lead_id, str) or not re.fullmatch(_LEAD_ID, lead_id):
            raise IntegrationError(f"{self.key}: response lacks a lead ID")
        return self.result(action, lead_id, first)

    def _update_lead_stage(self, action: str, args: _StageUpdate) -> AdapterResult:
        value = resolve_stage(self.key, stage_map(self.key), args.stage)
        raw = self.json(self.call(
            "POST",
            "/v2/LeadManagement.svc/Lead.Update",
            base_url=self._host(),
            headers=self._headers(),
            params={"leadId": args.lead_id},
            json=[{"Attribute": "Status", "Value": value}],
        ))
        if raw.get("Status") != "Success":
            raise IntegrationError(f"{self.key}: provider did not confirm the stage change")
        message = raw.get("Message")
        affected = message.get("AffectedRows") if isinstance(message, dict) else None
        if type(affected) is not int or affected < 1:
            raise IntegrationError(f"{self.key}: provider did not confirm the stage change")
        return writeback_result(self.key, action, args.lead_id, args.stage, value, raw)

    def _lead_id(self, raw: dict) -> str:
        if raw.get("Status") != "Success":
            raise IntegrationError(f"{self.key}: provider did not confirm the lead")
        message = raw.get("Message")
        lead_id = message.get("Id") if isinstance(message, dict) else None
        if not isinstance(lead_id, str) or not re.fullmatch(_LEAD_ID, lead_id):
            raise IntegrationError(f"{self.key}: response did not confirm a lead ID")
        return lead_id

    def _json_list(self, response: httpx.Response) -> list:
        try:
            data = response.json()
        except (ValueError, UnicodeError):
            raise IntegrationError(f"{self.key}: invalid JSON response") from None
        if not isinstance(data, list):
            raise IntegrationError(f"{self.key}: expected a JSON array")
        return data


ADAPTER = LeadSquaredAdapter()
