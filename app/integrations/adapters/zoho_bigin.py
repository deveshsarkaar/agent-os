"""Zoho Bigin v2 contacts and pipeline records with a pre-issued access token."""

from datetime import date
from typing import Annotated, Callable, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError

_API_DOMAINS = frozenset(
    f"https://{env}.zohoapis.{region}"
    for env in ("www", "sandbox", "developer")
    for region in ("com", "com.au", "eu", "in", "com.cn", "jp", "ca", "sa")
)

_CONTACT_FIELDS = ("First_Name", "Last_Name", "Email", "Phone")


class _Contact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    last_name: Annotated[
        str, Field(min_length=1, max_length=255, serialization_alias="Last_Name")
    ]
    first_name: str | None = Field(default=None, serialization_alias="First_Name")
    email: EmailStr | None = Field(default=None, serialization_alias="Email")
    phone: str | None = Field(default=None, serialization_alias="Phone")


class _ContactSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    field: Literal["email", "phone", "last_name"] = "email"
    value: Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^()\\]{1,100}$")]
    limit: Annotated[int, Field(ge=1, le=20)] = 5


class _PipelineRecordCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_name: Annotated[
        str, Field(min_length=1, max_length=255, serialization_alias="Deal_Name")
    ]
    sub_pipeline: Annotated[
        str, Field(min_length=1, max_length=120, serialization_alias="Sub_Pipeline")
    ]
    stage: Annotated[
        str, Field(min_length=1, max_length=120, serialization_alias="Stage")
    ]
    amount: Annotated[str, Field(pattern=r"^[0-9]{1,16}(\.[0-9]{1,2})?$")] | None = Field(
        default=None, serialization_alias="Amount"
    )
    closing_date: date | None = Field(default=None, serialization_alias="Closing_Date")
    description: Annotated[str, Field(max_length=2000)] | None = None


class _NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "zoho_bigin_create_contact": (
        _Contact,
        "Create a contact in Zoho Bigin with last name and optional contact information.",
        "_create_contact",
    ),
    "zoho_bigin_find_contact": (
        _ContactSearch,
        "Find contacts by exact email or phone, or by last name prefix; returns IDs.",
        "_find_contact",
    ),
    "zoho_bigin_create_pipeline_record": (
        _PipelineRecordCreate,
        "Create a Bigin pipeline record (a deal) in an existing sub-pipeline and stage.",
        "_create_pipeline_record",
    ),
    "zoho_bigin_list_pipeline_stages": (
        _NoInput,
        "List the sub-pipelines and stage values configured in this Bigin account.",
        "_list_pipeline_stages",
    ),
}

#: The search shortcut Bigin documents for the field, when it has one. A name
#: search has no shortcut and uses the criteria expression instead.
_SEARCH_PARAM = {"email": "email", "phone": "phone"}


class ZohoBiginAdapter(Adapter):
    key = "zoho_bigin"
    department = "sales"
    auth = ("ZOHO_BIGIN_ACCESS_TOKEN", "ZOHO_BIGIN_API_DOMAIN")
    base_url = "https://www.zohoapis.com"

    def tools(self) -> list[dict]:
        tools = []
        for name, (model, description, _handler) in _ACTIONS.items():
            schema = model.model_json_schema()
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

    def _domain(self) -> str:
        # The token response provides api_domain. Do not expose it as tool input.
        domain = self.secret("ZOHO_BIGIN_API_DOMAIN").strip().lower().rstrip("/")
        if domain not in _API_DOMAINS:
            raise IntegrationError(f"{self.key}: unsupported API domain")
        return domain

    def _headers(self) -> dict:
        return {"Authorization": f"Zoho-oauthtoken {self.secret('ZOHO_BIGIN_ACCESS_TOKEN')}"}

    def _write(self, action: str, module: str, record: dict, what: str) -> AdapterResult:
        raw = self.json(
            self.call(
                "POST",
                f"/bigin/v2/{module}",
                base_url=self._domain(),
                headers=self._headers(),
                json={"data": [record], "trigger": []},
            )
        )
        return self.result(action, self._record_id(raw, what), raw)

    def _create_contact(self, action: str, args: _Contact) -> AdapterResult:
        return self._write(
            action, "Contacts", args.model_dump(by_alias=True, exclude_none=True),
            "a new contact",
        )

    def _create_pipeline_record(self, action: str, args: _PipelineRecordCreate) -> AdapterResult:
        record = args.model_dump(by_alias=True, exclude_none=True)
        if "Closing_Date" in record:
            record["Closing_Date"] = args.closing_date.isoformat()
        return self._write(action, "Pipelines", record, "a new pipeline record")

    def _find_contact(self, action: str, args: _ContactSearch) -> AdapterResult:
        shortcut = _SEARCH_PARAM.get(args.field)
        params = (
            {shortcut: args.value}
            if shortcut is not None
            else {"criteria": f"(Last_Name:starts_with:{args.value})"}
        )
        response = self.call(
            "GET",
            "/bigin/v2/Contacts/search",
            base_url=self._domain(),
            headers=self._headers(),
            params={**params, "fields": ",".join(_CONTACT_FIELDS), "per_page": args.limit},
        )
        if response.status_code == 204:
            # Bigin answers 204 when the search matches nothing.
            return self.result(action, None, {"data": []})
        raw = self.json(response)
        records = raw.get("data")
        if not isinstance(records, list):
            raise IntegrationError(f"{self.key}: response lacks contact records")
        first = records[0].get("id") if records and isinstance(records[0], dict) else None
        if first is None:
            return self.result(action, None, raw)
        confirmed = {"data": [{"code": "SUCCESS", "status": "success",
                               "details": {"id": first}}]}
        return self.result(action, self._record_id(confirmed, "the contact"), raw)

    def _list_pipeline_stages(self, action: str, _args: _NoInput) -> AdapterResult:
        raw = self.json(
            self.call("GET", "/bigin/v2/settings/fields", base_url=self._domain(),
                      headers=self._headers(), params={"module": "Pipelines"})
        )
        fields = raw.get("fields")
        if not isinstance(fields, list):
            raise IntegrationError(f"{self.key}: response lacks pipeline fields")
        stages = self._picklist(fields, "Stage")
        if stages is None:
            raise IntegrationError(f"{self.key}: pipeline Stage field is not available")
        return self.result(
            action, None,
            {"stages": stages, "sub_pipelines": self._picklist(fields, "Sub_Pipeline") or []},
        )

    @staticmethod
    def _picklist(fields: list, api_name: str) -> list[dict] | None:
        field = next(
            (item for item in fields
             if isinstance(item, dict) and item.get("api_name") == api_name),
            None,
        )
        if field is None:
            return None
        return [
            {"label": value.get("display_value"), "value": value.get("actual_value")}
            for value in field.get("pick_list_values") or []
            if isinstance(value, dict)
            and isinstance(value.get("actual_value"), str)
            and value["actual_value"].strip()
        ]

    def _record_id(self, raw: dict, what: str) -> str:
        items = raw.get("data")
        if isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict):
            item = items[0]
            details = item.get("details")
            if (
                item.get("code") == "SUCCESS"
                and item.get("status") == "success"
                and isinstance(details, dict)
            ):
                record_id = details.get("id")
                if (
                    isinstance(record_id, str)
                    and record_id.isascii()
                    and record_id.isdigit()
                ):
                    return record_id
        raise IntegrationError(f"{self.key}: response did not confirm {what}")


ADAPTER = ZohoBiginAdapter()
