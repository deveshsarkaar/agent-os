"""Salesforce CRM leads over the versioned REST API with a pre-issued token.

The credential is an OAuth access token plus the org's instance URL, so the
adapter never mints or refreshes a token itself. ``SALESFORCE_API_VERSION``
optionally pins the REST version and defaults to a supported release.
"""

import os
import re
from typing import Annotated, Callable
from urllib.parse import urlsplit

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

_RECORD_ID = r"^[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?$"
_PHONE = r"^[0-9+][0-9 ()-]{5,39}$"
_DEFAULT_API_VERSION = "62.0"
_LEAD_FIELDS = (
    "Id, FirstName, LastName, Company, Email, Phone, Status, LeadSource, CreatedDate"
)


class _LeadFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(
        default=None, max_length=40, serialization_alias="FirstName"
    )
    email: EmailStr | None = Field(default=None, serialization_alias="Email")
    phone: str | None = Field(default=None, pattern=_PHONE, serialization_alias="Phone")
    lead_source: str | None = Field(
        default=None, max_length=40, serialization_alias="LeadSource"
    )
    status: str | None = Field(default=None, max_length=40, serialization_alias="Status")
    description: str | None = Field(
        default=None, max_length=32000, serialization_alias="Description"
    )
    city: str | None = Field(default=None, max_length=40, serialization_alias="City")
    state: str | None = Field(default=None, max_length=80, serialization_alias="State")
    postal_code: str | None = Field(
        default=None, max_length=20, serialization_alias="PostalCode"
    )
    country: str | None = Field(default=None, max_length=80, serialization_alias="Country")


class _LeadCreate(_LeadFields):
    last_name: str = Field(min_length=1, max_length=80, serialization_alias="LastName")
    company: str = Field(min_length=1, max_length=255, serialization_alias="Company")


class _LeadUpdate(_LeadFields):
    lead_id: Annotated[str, Field(pattern=_RECORD_ID)]
    last_name: str | None = Field(
        default=None, min_length=1, max_length=80, serialization_alias="LastName"
    )
    company: str | None = Field(
        default=None, min_length=1, max_length=255, serialization_alias="Company"
    )

    @model_validator(mode="after")
    def _at_least_one_field(self) -> "_LeadUpdate":
        supplied = self.model_dump(exclude_none=True, exclude={"lead_id"})
        if not supplied:
            raise ValueError("provide at least one lead field to update")
        return self


class _LeadSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=_PHONE)
    limit: Annotated[int, Field(ge=1, le=20)] = 5

    @model_validator(mode="after")
    def _one_lookup_key(self) -> "_LeadSearch":
        if (self.email is None) == (self.phone is None):
            raise ValueError("provide exactly one of email or phone")
        return self


class _StageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lead_id: Annotated[str, Field(pattern=_RECORD_ID)]
    stage: StageValue


class _NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "salesforce_create_lead": (
        _LeadCreate,
        "Create a Salesforce lead with last name, company and optional contact fields.",
        "_create_lead",
    ),
    "salesforce_update_lead": (
        _LeadUpdate,
        "Update supplied fields on an existing Salesforce lead by its record ID.",
        "_update_lead",
    ),
    "salesforce_find_leads": (
        _LeadSearch,
        "Find leads by exact email or phone and return their IDs and statuses.",
        "_find_leads",
    ),
    "salesforce_update_lead_stage": (
        _StageUpdate,
        "Write one canonical pipeline stage back to a Salesforce lead's Status.",
        "_update_lead_stage",
    ),
    "salesforce_list_lead_stages": (
        _NoInput,
        "List the lead Status values this Salesforce org accepts.",
        "_list_lead_stages",
    ),
}


class SalesforceAdapter(Adapter):
    key = "salesforce"
    department = "sales"
    auth = ("SALESFORCE_ACCESS_TOKEN", "SALESFORCE_INSTANCE_URL")
    base_url = "https://login.salesforce.com"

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

    def _instance(self) -> str:
        """The org's own HTTPS instance URL, never a value a caller supplies."""
        instance = self.secret("SALESFORCE_INSTANCE_URL").strip().lower().rstrip("/")
        parsed = urlsplit(instance)
        host = parsed.hostname or ""
        if (
            parsed.scheme != "https"
            or not host
            or parsed.path or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None
            or not host.endswith((".my.salesforce.com", ".salesforce.com", ".force.com"))
        ):
            raise IntegrationError(f"{self.key}: unsupported instance URL")
        return instance

    def _version(self) -> str:
        version = os.getenv("SALESFORCE_API_VERSION", _DEFAULT_API_VERSION).strip()
        if not re.fullmatch(r"[0-9]{2}\.[0-9]", version):
            raise IntegrationError(f"{self.key}: unsupported API version")
        return version

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.secret('SALESFORCE_ACCESS_TOKEN')}"}

    def _create_lead(self, action: str, args: _LeadCreate) -> AdapterResult:
        raw = self.json(self.call(
            "POST",
            f"/services/data/v{self._version()}/sobjects/Lead",
            base_url=self._instance(),
            headers=self._headers(),
            json=args.model_dump(by_alias=True, exclude_none=True),
        ))
        return self.result(action, self._record_id(raw), raw)

    def _update_lead(self, action: str, args: _LeadUpdate) -> AdapterResult:
        body = args.model_dump(by_alias=True, exclude_none=True, exclude={"lead_id"})
        self.call(
            "PATCH",
            f"/services/data/v{self._version()}/sobjects/Lead/{args.lead_id}",
            base_url=self._instance(),
            headers=self._headers(),
            json=body,
        )
        # Salesforce answers a successful update with 204 and no body, so the
        # lead ID the caller supplied is the only reference there is.
        return self.result(action, args.lead_id, {"id": args.lead_id, "updated": True})

    def _find_leads(self, action: str, args: _LeadSearch) -> AdapterResult:
        if args.email is not None:
            clause = f"Email = {self._soql_literal(str(args.email))}"
        else:
            clause = f"Phone = {self._soql_literal(str(args.phone))}"
        soql = (
            f"SELECT {_LEAD_FIELDS} FROM Lead WHERE {clause} "
            f"ORDER BY CreatedDate DESC LIMIT {args.limit}"
        )
        raw = self.json(self.call(
            "GET",
            f"/services/data/v{self._version()}/query",
            base_url=self._instance(),
            headers=self._headers(),
            params={"q": soql},
        ))
        records = raw.get("records")
        if not isinstance(records, list):
            raise IntegrationError(f"{self.key}: response lacks lead records")
        first = records[0].get("Id") if records and isinstance(records[0], dict) else None
        if first is None:
            return self.result(action, None, raw)
        return self.result(action, self._record_id({"success": True, "id": first}), raw)

    def _update_lead_stage(self, action: str, args: _StageUpdate) -> AdapterResult:
        value = resolve_stage(self.key, stage_map(self.key), args.stage)
        self.call(
            "PATCH",
            f"/services/data/v{self._version()}/sobjects/Lead/{args.lead_id}",
            base_url=self._instance(),
            headers=self._headers(),
            json={"Status": value},
        )
        # A successful PATCH answers 204 with no body, so the lead ID is the
        # only reference there is; the canonical stage and the provider value
        # are echoed so the caller can audit what was written.
        return writeback_result(self.key, action, args.lead_id, args.stage, value,
                                {"status": "written"})

    def _list_lead_stages(self, action: str, _args: _NoInput) -> AdapterResult:
        raw = self.json(self.call(
            "GET",
            f"/services/data/v{self._version()}/sobjects/Lead/describe",
            base_url=self._instance(),
            headers=self._headers(),
        ))
        fields = raw.get("fields")
        if not isinstance(fields, list):
            raise IntegrationError(f"{self.key}: response lacks the lead describe")
        status = next((field for field in fields
                       if isinstance(field, dict) and field.get("name") == "Status"), None)
        if status is None:
            raise IntegrationError(f"{self.key}: org has no lead Status field")
        values = [entry.get("value") for entry in status.get("picklistValues") or []
                  if isinstance(entry, dict) and entry.get("active") is not False
                  and isinstance(entry.get("value"), str)]
        return self.result(action, None, {"stages": values})

    def _soql_literal(self, value: str) -> str:
        """Quote one SOQL string literal, refusing a backslash that could escape it."""
        if "\\" in value or "\n" in value or "\r" in value:
            raise IntegrationError(f"{self.key}: unsupported search value")
        return "'" + value.replace("'", "\\'") + "'"

    def _record_id(self, raw: dict) -> str:
        record_id = raw.get("id")
        if (
            raw.get("success") is not True
            or not isinstance(record_id, str)
            or not re.fullmatch(_RECORD_ID, record_id)
        ):
            raise IntegrationError(f"{self.key}: response did not confirm a record ID")
        return record_id


ADAPTER = SalesforceAdapter()
