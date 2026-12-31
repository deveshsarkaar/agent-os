"""Zoho CRM v8 leads and deals with a pre-issued access token."""

from datetime import date
from typing import Annotated, Callable, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from ._crm_writeback import StageValue, resolve_stage, stage_map, writeback_result
from .base import Adapter, AdapterResult, IntegrationError


_API_DOMAINS = frozenset(
    f"https://{env}.zohoapis.{region}"
    for env in ("www", "sandbox", "developer")
    for region in ("com", "com.au", "eu", "in", "com.cn", "jp", "ca", "sa")
)

_DEAL_FIELDS = ("Deal_Name", "Stage", "Amount", "Pipeline", "Closing_Date")


class _Lead(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    last_name: Annotated[
        str, Field(min_length=1, max_length=255, serialization_alias="Last_Name")
    ]
    first_name: str | None = Field(default=None, serialization_alias="First_Name")
    company: str | None = Field(default=None, serialization_alias="Company")
    email: EmailStr | None = Field(default=None, serialization_alias="Email")
    phone: str | None = Field(default=None, serialization_alias="Phone")


class _DealStage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_id: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,29}$")]
    stage: Annotated[str, Field(min_length=1, max_length=120)]


class _StageWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_id: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,29}$")]
    stage: StageValue


class _DealSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    field: Literal["Deal_Name", "Phone", "Email", "Account_Name"] = "Deal_Name"
    operator: Literal["equals", "contains", "starts_with"] = "equals"
    value: Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^()\\]{1,100}$")]
    limit: Annotated[int, Field(ge=1, le=20)] = 5


class _DealCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_name: Annotated[str, Field(min_length=1, max_length=120, serialization_alias="Deal_Name")]
    stage: Annotated[str, Field(min_length=1, max_length=120)] | None = Field(
        default=None, serialization_alias="Stage"
    )
    amount: Annotated[str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")] | None = Field(
        default=None, serialization_alias="Amount"
    )
    closing_date: date | None = Field(default=None, serialization_alias="Closing_Date")
    pipeline: Annotated[str, Field(min_length=1, max_length=120)] | None = Field(
        default=None, serialization_alias="Pipeline"
    )
    description: Annotated[str, Field(max_length=2000)] | None = Field(
        default=None, serialization_alias="Description"
    )


class _NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "zoho_crm_create_lead": (
        _Lead,
        "Create a lead in Zoho CRM with last name and optional contact information.",
        "_create_lead",
    ),
    "zoho_crm_update_deal_stage": (
        _DealStage,
        "Move an existing deal to another pipeline stage by its exact Zoho picklist value.",
        "_update_deal_stage",
    ),
    "zoho_crm_update_lead_stage": (
        _StageWrite,
        "Write one canonical pipeline stage back to a Zoho CRM deal.",
        "_update_lead_stage",
    ),
    "zoho_crm_find_deal": (
        _DealSearch,
        "Find deals by name, phone, email or account name; returns IDs and stages.",
        "_find_deal",
    ),
    "zoho_crm_create_deal": (
        _DealCreate,
        "Create a deal with an optional stage, amount, closing date and pipeline.",
        "_create_deal",
    ),
    "zoho_crm_list_deal_stages": (
        _NoInput,
        "List the deal stage picklist values configured in this Zoho CRM org.",
        "_list_deal_stages",
    ),
}


class ZohoCRMAdapter(Adapter):
    key = "zoho_crm"
    department = "sales"
    auth = ("ZOHO_CRM_ACCESS_TOKEN", "ZOHO_CRM_API_DOMAIN")
    base_url = "https://www.zohoapis.com"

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

    def _domain(self) -> str:
        # The token response provides api_domain. Do not expose it as tool input.
        domain = self.secret("ZOHO_CRM_API_DOMAIN").strip().lower().rstrip("/")
        if domain not in _API_DOMAINS:
            raise IntegrationError(f"{self.key}: unsupported API domain")
        return domain

    def _headers(self) -> dict:
        return {"Authorization": f"Zoho-oauthtoken {self.secret('ZOHO_CRM_ACCESS_TOKEN')}"}

    def _write(self, action: str, module: str, record: dict, what: str,
               method: str = "POST") -> AdapterResult:
        raw = self.json(
            self.call(
                method,
                f"/crm/v8/{module}",
                base_url=self._domain(),
                headers=self._headers(),
                json={
                    "data": [record],
                    "trigger": [],
                    "skip_feature_execution": [{"name": "cadences"}],
                },
            )
        )
        return self.result(action, self._record_id(raw, what), raw)

    def _create_lead(self, action: str, args: _Lead) -> AdapterResult:
        return self._write(action, "Leads", args.model_dump(by_alias=True, exclude_none=True),
                           "a new lead")

    def _update_deal_stage(self, action: str, args: _DealStage) -> AdapterResult:
        return self._write(action, "Deals", {"id": args.deal_id, "Stage": args.stage},
                           "the deal stage change", method="PUT")

    def _create_deal(self, action: str, args: _DealCreate) -> AdapterResult:
        record = args.model_dump(by_alias=True, exclude_none=True)
        if "Closing_Date" in record:
            record["Closing_Date"] = args.closing_date.isoformat()
        return self._write(action, "Deals", record, "a new deal")

    def _find_deal(self, action: str, args: _DealSearch) -> AdapterResult:
        response = self.call(
            "GET",
            "/crm/v8/Deals/search",
            base_url=self._domain(),
            headers=self._headers(),
            params={
                "criteria": f"({args.field}:{args.operator}:{args.value})",
                "fields": ",".join(_DEAL_FIELDS),
                "per_page": args.limit,
            },
        )
        if response.status_code == 204:
            # Zoho answers 204 when the criteria match nothing.
            return self.result(action, None, {"data": []})
        raw = self.json(response)
        records = raw.get("data")
        if not isinstance(records, list):
            raise IntegrationError(f"{self.key}: response lacks deal records")
        first = records[0].get("id") if records and isinstance(records[0], dict) else None
        if first is None:
            return self.result(action, None, raw)
        confirmed = {"data": [{"code": "SUCCESS", "status": "success",
                               "details": {"id": first}}]}
        return self.result(action, self._record_id(confirmed, "the deal"), raw)

    def _update_lead_stage(self, action: str, args: _StageWrite) -> AdapterResult:
        value = resolve_stage(self.key, stage_map(self.key), args.stage)
        written = self._write(action, "Deals", {"id": args.deal_id, "Stage": value},
                              "the deal stage change", method="PUT")
        return writeback_result(self.key, action, args.deal_id, args.stage, value,
                                {"record": written.reference})

    def _list_deal_stages(self, action: str, _args: _NoInput) -> AdapterResult:
        raw = self.json(
            self.call("GET", "/crm/v8/settings/fields", base_url=self._domain(),
                      headers=self._headers(), params={"module": "Deals"})
        )
        fields = raw.get("fields")
        if not isinstance(fields, list):
            raise IntegrationError(f"{self.key}: response lacks deal fields")
        stage = next(
            (field for field in fields
             if isinstance(field, dict) and field.get("api_name") == "Stage"),
            None,
        )
        if stage is None:
            raise IntegrationError(f"{self.key}: deal Stage field is not available")
        stages = [
            {"label": value.get("display_value"), "value": value.get("actual_value")}
            for value in stage.get("pick_list_values") or []
            if isinstance(value, dict)
            and isinstance(value.get("actual_value"), str)
            and value["actual_value"].strip()
        ]
        return self.result(action, None, {"stages": stages})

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


ADAPTER = ZohoCRMAdapter()
