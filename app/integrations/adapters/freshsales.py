"""Freshworks CRM (Freshsales) contacts and deals with a user API key."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Callable, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    model_validator,
)

from .base import Adapter, AdapterResult, IntegrationError

#: Every account is served from its own bundle alias, so the key is only ever
#: sent to a Freshworks-hosted host and never to a caller-supplied URL.
_HOST = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:myfreshworks|freshworks)\.com$"
)
_API = "/crm/sales/api"
_DEAL_STAGE_KEYS = ("deal_stages", "deal_stage", "stages")


class _ContactCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    last_name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    email: EmailStr | None = None
    mobile_number: Annotated[str, Field(min_length=3, max_length=32)] | None = None
    job_title: Annotated[str, Field(min_length=1, max_length=120)] | None = None

    @model_validator(mode="after")
    def _contactable(self) -> "_ContactCreate":
        # Freshsales refuses a contact carrying no email, mobile number or
        # Twitter handle; catch that before the request instead of after it.
        if self.email is None and self.mobile_number is None:
            raise ValueError("email or mobile_number is required")
        return self


class _ContactLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    field: Literal["email", "mobile_number", "name"] = "email"
    value: Annotated[str, Field(min_length=1, max_length=254)]


class _DealCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=255)]
    amount: Annotated[float, Field(gt=0, le=1_000_000_000_000)]
    expected_close: date | None = None
    deal_stage_id: Annotated[int, Field(ge=1)] | None = None
    contact_id: Annotated[int, Field(ge=1)] | None = None


class _NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "freshsales_create_contact": (
        _ContactCreate,
        "Create a Freshsales contact from an email address or a mobile number.",
        "_create_contact",
    ),
    "freshsales_find_contact": (
        _ContactLookup,
        "Find contacts by exact email, mobile number or name; returns their IDs.",
        "_find_contact",
    ),
    "freshsales_create_deal": (
        _DealCreate,
        "Create a deal with an amount and, optionally, a stage, close date and contact.",
        "_create_deal",
    ),
    "freshsales_list_deal_stages": (
        _NoInput,
        "List the deal stages configured in this Freshsales account, with pipeline IDs.",
        "_list_deal_stages",
    ),
}


class FreshsalesAdapter(Adapter):
    key = "freshsales"
    department = "sales"
    auth = ("FRESHSALES_API_KEY", "FRESHSALES_HOST")
    base_url = "https://myfreshworks.com"

    def tools(self) -> list[dict]:
        tools = []
        for name, (model, description, _handler) in _ACTIONS.items():
            schema = model.model_json_schema()
            # A tool with no inputs still publishes an explicit empty
            # required list, so callers never have to special-case it.
            schema.setdefault("required", [])
            tools.append({"name": name, "description": description, "input_schema": schema})
        return tools

    def _execute(self, action: str, params: dict) -> AdapterResult:
        model, _description, handler_name = _ACTIONS[action]
        try:
            args = model.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None
        handler: Callable[[str, BaseModel], AdapterResult] = getattr(self, handler_name)
        return handler(action, args)

    def _base(self) -> str:
        # The bundle alias identifies the account; it is a host, not a URL, so a
        # credential cannot be redirected at an arbitrary destination.
        host = self.secret("FRESHSALES_HOST").strip().lower().rstrip("/")
        if _HOST.fullmatch(host) is None:
            raise IntegrationError(f"{self.key}: unsupported host")
        return f"https://{host}"

    def _headers(self) -> dict:
        return {"Authorization": f"Token token={self.secret('FRESHSALES_API_KEY')}"}

    def _create_contact(self, action: str, args: _ContactCreate) -> AdapterResult:
        record: dict = {}
        if args.mobile_number is not None:
            record["mobile_number"] = args.mobile_number
        if args.first_name is not None:
            record["first_name"] = args.first_name
        if args.last_name is not None:
            record["last_name"] = args.last_name
        if args.job_title is not None:
            record["job_title"] = args.job_title
        if args.email is not None:
            record["emails"] = [{"value": str(args.email), "is_primary": True}]
        raw = self.json(
            self.call("POST", f"{_API}/contacts", base_url=self._base(),
                      headers=self._headers(), json={"contact": record})
        )
        return self.result(action, self._record_id(raw, "contact", "a new contact"), raw)

    def _find_contact(self, action: str, args: _ContactLookup) -> AdapterResult:
        raw = self.json(
            self.call("GET", f"{_API}/lookup", base_url=self._base(),
                      headers=self._headers(),
                      params={"q": args.value, "f": args.field, "entities": "contact"})
        )
        records = self._contact_records(raw)
        first = records[0].get("id") if records else None
        if first is None:
            return self.result(action, None, raw)
        return self.result(action, str(first), raw)

    def _create_deal(self, action: str, args: _DealCreate) -> AdapterResult:
        record: dict = {"name": args.name, "amount": round(args.amount, 2)}
        if args.expected_close is not None:
            record["expected_close"] = args.expected_close.isoformat()
        if args.deal_stage_id is not None:
            record["deal_stage_id"] = args.deal_stage_id
        if args.contact_id is not None:
            record["contacts"] = [{"id": args.contact_id}]
        raw = self.json(
            self.call("POST", f"{_API}/deals", base_url=self._base(),
                      headers=self._headers(), json={"deal": record})
        )
        return self.result(action, self._record_id(raw, "deal", "a new deal"), raw)

    def _list_deal_stages(self, action: str, _args: _NoInput) -> AdapterResult:
        raw = self.json(
            self.call("GET", f"{_API}/selector/deal_stages", base_url=self._base(),
                      headers=self._headers())
        )
        stages = self._stages(raw)
        return self.result(action, None, {"deal_stages": stages})

    @staticmethod
    def _contact_records(raw: dict) -> list[dict]:
        contacts = raw.get("contacts")
        if isinstance(contacts, dict):
            contacts = contacts.get("contacts")
        if not isinstance(contacts, list):
            raise IntegrationError("freshsales: response lacks contact records")
        return [item for item in contacts if isinstance(item, dict)]

    @staticmethod
    def _stages(raw: dict) -> list[dict]:
        for name in _DEAL_STAGE_KEYS:
            value = raw.get(name)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
            if isinstance(value, dict) and isinstance(value.get("deal_stages"), list):
                return [item for item in value["deal_stages"] if isinstance(item, dict)]
        raise IntegrationError("freshsales: response lacks deal stages")

    def _record_id(self, raw: dict, wrapper: str, what: str) -> str:
        item = raw.get(wrapper)
        record_id = item.get("id") if isinstance(item, dict) else None
        if isinstance(record_id, bool) or not isinstance(record_id, (int, str)):
            raise IntegrationError(f"{self.key}: response did not confirm {what}")
        text = str(record_id).strip()
        if not text.isascii() or not text.isdigit():
            raise IntegrationError(f"{self.key}: response did not confirm {what}")
        return text


ADAPTER = FreshsalesAdapter()
